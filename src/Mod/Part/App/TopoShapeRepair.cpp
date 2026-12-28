// SPDX-License-Identifier: LGPL-2.1-or-later

#include "TopoShapeRepair.h"

#include <algorithm>
#include <cassert>
#include <cmath>
#include <cstdlib>
#include <deque>
#include <exception>
#include <functional>
#include <iterator>
#include <limits>
#include <array>
#include <map>
#include <memory>
#include <mutex>
#include <numbers>
#include <numeric>
#include <optional>
#include <set>
#include <string>
#include <tuple>
#include <unordered_map>
#include <unordered_set>
#include <utility>
#include <vector>

#include <Bnd_Box.hxx>
#include <BRep_Builder.hxx>
#include <BRep_CurveRepresentation.hxx>
#include <BRep_GCurve.hxx>
#include <BRep_TEdge.hxx>
#include <BRep_TVertex.hxx>
#include <BRepTools_ReShape.hxx>
#include <BRep_Tool.hxx>
#include <BRepAdaptor_Curve.hxx>
#include <BRepAdaptor_Curve2d.hxx>
#include <BRepAdaptor_Surface.hxx>
#include <BRepAlgoAPI_Common.hxx>
#include <BRepAlgoAPI_Cut.hxx>
#include <BRepBndLib.hxx>
#include <BRepBuilderAPI_MakeVertex.hxx>
#include <BRepCheck_Analyzer.hxx>
#include <BRepExtrema_DistShapeShape.hxx>
#include <BRepPrimAPI_MakeBox.hxx>
#include <BRepTools.hxx>
#include <BRepTopAdaptor_FClass2d.hxx>
#include <ChFi3d.hxx>
#include <ElCLib.hxx>
#include <ElSLib.hxx>
#include <GCPnts_AbscissaPoint.hxx>
#include <Extrema_LocateExtPC.hxx>
#include <Geom2d_BSplineCurve.hxx>
#include <Geom2d_Curve.hxx>
#include <Geom2d_Line.hxx>
#include <Geom2d_TrimmedCurve.hxx>
#include <GeomAPI.hxx>
#include <GeomAdaptor_Curve.hxx>
#include <Geom_Circle.hxx>
#include <Geom_Curve.hxx>
#include <Geom_Line.hxx>
#include <Geom_TrimmedCurve.hxx>
#include <GeomAbs_CurveType.hxx>
#include <GeomAbs_SurfaceType.hxx>
#include <Geom_Surface.hxx>
#include <GProp_GProps.hxx>
#include <gp.hxx>
#include <gp_Circ.hxx>
#include <gp_Cylinder.hxx>
#include <gp_Dir.hxx>
#include <gp_Dir2d.hxx>
#include <gp_Lin.hxx>
#include <gp_Pln.hxx>
#include <gp_Pnt.hxx>
#include <gp_Pnt2d.hxx>
#include <gp_Vec2d.hxx>
#include <gp_Vec.hxx>
#include <NCollection_Array1.hxx>
#include <Precision.hxx>
#include <Standard_Failure.hxx>
#include <TopAbs_ShapeEnum.hxx>
#include <TopAbs_State.hxx>
#include <TopExp.hxx>
#include <TopExp_Explorer.hxx>
#include <TopLoc_Location.hxx>
#include <TopoDS.hxx>
#include <TopoDS_Builder.hxx>
#include <TopoDS_Compound.hxx>
#include <TopoDS_Edge.hxx>
#include <TopoDS_Face.hxx>
#include <TopoDS_Iterator.hxx>
#include <TopoDS_Shell.hxx>
#include <TopoDS_Solid.hxx>
#include <TopoDS_Vertex.hxx>
#include <TopoDS_Wire.hxx>
#include <TopTools_IndexedDataMapOfShapeListOfShape.hxx>
#include <BRepBuilderAPI_MakeShape.hxx>
#include <BRepGProp.hxx>
#include <BRepLib.hxx>
#include <BRepAlgoAPI_BooleanOperation.hxx>
#include <BRepBuilderAPI_MakeEdge.hxx>
#include <BRepTools_History.hxx>
#include <BRepTools_WireExplorer.hxx>
#include <BRepClass_FaceClassifier.hxx>
#include <GeomAPI_ProjectPointOnSurf.hxx>
#include <gp_Elips.hxx>
#include <ShapeAnalysis_Curve.hxx>
#include <ShapeBuild_ReShape.hxx>
#include <ShapeFix_Edge.hxx>
#include <TopTools_ShapeMapHasher.hxx>
#include <TopTools_IndexedMapOfShape.hxx>
#include <TopTools_ListOfShape.hxx>
#include <TopTools_MapOfShape.hxx>

#include <App/Application.h>
#include <App/ElementMap.h>
#include <Base/Console.h>
#include <Base/Exception.h>
#include <Base/Parameter.h>

#include "Geometry.h"
#include "KernelBudget.h"
#include "MassProperties.h"
#include "TopoShape.h"

FC_LOG_LEVEL_INIT("TopoShape", true, true)  // NOLINT

namespace Part
{

namespace
{

// The largest relative difference of two faces' areas that are the same face, and of their
// centres, relative to the face's size (the square root of its area)
constexpr double relativeTolerance = 1e-9;
// The least distance of the centres: findSubShapesWithSharedVertex()'s default tolerance
constexpr double tolerance = 1e-7;

// What tells a face apart when its vertices don't: its kind of surface, area and centre. The
// surface itself can't be compared: the repair builds new ones, which Geometry::isSame() tells
// apart by their parametrization (findSubShapesWithSharedVertex() skips it for planes too).
struct FaceKey
{
    Base::Type surface;
    double area = 0.0;
    gp_Pnt centre;

    explicit FaceKey(const TopoShape& face)
    {
        std::unique_ptr<Geometry> geometry(Geometry::fromShape(face.getShape(), true));
        if (geometry) {
            surface = geometry->getTypeId();
        }
        GProp_GProps props;
        MassProperties::surfaceProperties(face.getShape(), props);
        area = props.Mass();
        centre = props.CentreOfMass();
    }

    bool same(const FaceKey& other) const
    {
        return !surface.isBad() && surface == other.surface
            && std::abs(area - other.area) <= relativeTolerance * std::max(area, 1.0)
            && centre.Distance(other.centre)
            <= std::max(tolerance, relativeTolerance * std::sqrt(area));
    }
};

// The index of the one element of \a shape of \a type that has the type, geometry and vertices of
// \a element, or 0 when none or several have
int theOneLike(const TopoShape& shape, const TopoShape& element, TopAbs_ShapeEnum type)
{
    std::vector<std::string> names;
    shape.findSubShapesWithSharedVertex(element, &names);
    if (names.size() != 1) {
        return 0;
    }
    return std::stoi(names.front().substr(TopoShape::shapeName(type).size()));
}

// The elements of a type of a shape and their boundaries (the edges of a face, the vertices of an
// edge), by index
struct Bounds
{
    // the boundary of each element (from 1)
    std::vector<std::set<int>> of;
    // the elements at each element of a boundary
    std::map<int, std::vector<int>> at;

    Bounds(const TopoShape& shape, TopAbs_ShapeEnum type, TopAbs_ShapeEnum boundary)
        : of(shape.countSubShapes(type) + 1)
    {
        for (int index = 1; index < static_cast<int>(of.size()); ++index) {
            for (TopExp_Explorer it(shape.getSubShape(type, index), boundary); it.More();
                 it.Next()) {
                of[index].insert(shape.findShape(it.Current()));
            }
            for (const int element : of[index]) {
                at[element].push_back(index);
            }
        }
    }
};

bool isDegenerated(const TopoDS_Shape& shape)
{
    return shape.ShapeType() == TopAbs_EDGE && BRep_Tool::Degenerated(TopoDS::Edge(shape));
}

// Whether two elements that are bounded alike are the same one. A zero-length edge (a pole of a
// sphere, a cone's tip) has no curve, so findSubShapesWithSharedVertex() finds neither it nor a
// face that has one: such an edge is another one at the same vertex, such a face the one on the
// same surface (ops#1552).
bool alikeInItself(const TopoShape& one, const TopoShape& other, TopAbs_ShapeEnum type)
{
    if (type == TopAbs_EDGE
        && (isDegenerated(one.getShape()) || isDegenerated(other.getShape()))) {
        return isDegenerated(one.getShape()) && isDegenerated(other.getShape());
    }
    if (type == TopAbs_FACE) {
        for (TopExp_Explorer it(one.getShape(), TopAbs_EDGE); it.More(); it.Next()) {
            if (isDegenerated(it.Current())) {
                std::unique_ptr<Geometry> first(Geometry::fromShape(one.getShape(), true));
                std::unique_ptr<Geometry> second(Geometry::fromShape(other.getShape(), true));
                return first && second && first->isSame(*second, tolerance, tolerance);
            }
        }
    }
    return one.findSubShapesWithSharedVertex(other).size() == 1;
}

// theOneLike() for the element \a index of \a shape whose boundary all has a match in \a other
// (\a matches, by index): the one element of \a other bounded by exactly the elements they match
// that has the element's geometry and vertices too, or 0. theOneLike() compares the element with
// every element at its first vertex, looking for that vertex among all of them, and splits a
// face's wires for each face it compares: on a solid with many holes most faces touch one with
// hundreds of edges, and the cost grows with the square of the holes (ops#190: 100 pockets, 408
// faces, 15 s).
int theOneBoundedAlike(
    const TopoShape& other,
    const Bounds& otherBounds,
    const TopoShape& shape,
    const Bounds& shapeBounds,
    TopAbs_ShapeEnum type,
    int index,
    const std::map<int, int>& matches
)
{
    std::set<int> bounding;
    for (const int element : shapeBounds.of[index]) {
        const auto match = matches.find(element);
        if (match == matches.end()) {
            return 0;
        }
        bounding.insert(match->second);
    }
    if (bounding.empty()) {
        return 0;
    }
    const auto candidates = otherBounds.at.find(*bounding.begin());
    if (candidates == otherBounds.at.end()) {
        return 0;
    }
    const auto element = shape.getSubTopoShape(type, index);
    int found = 0;
    for (const int j : candidates->second) {
        if (otherBounds.of[j] == bounding
            && alikeInItself(other.getSubTopoShape(type, j), element, type)) {
            if (found) {
                return 0;
            }
            found = j;
        }
    }
    return found;
}

// theOneLike() of every vertex of both shapes, checked from both sides, with the points sorted: one
// by one it takes the square of the vertices, and a Boolean's tool can have thousands (ops#1552)
std::map<int, int> vertexMatches(const TopoShape& before, const TopoShape& after)
{
    using Point = std::pair<gp_Pnt, int>;
    auto pointsOf = [](const TopoShape& shape) {
        std::vector<Point> points;
        int index = 0;
        for (const auto& vertex : shape.getSubShapes(TopAbs_VERTEX)) {
            points.emplace_back(BRep_Tool::Pnt(TopoDS::Vertex(vertex)), ++index);
        }
        std::sort(points.begin(), points.end(), [](const Point& a, const Point& b) {
            return a.first.X() < b.first.X();
        });
        return points;
    };
    // the one point within the tolerance, or 0 when none or several are
    auto theOneAt = [](const std::vector<Point>& points, const gp_Pnt& place) {
        int found = 0;
        auto it = std::lower_bound(
            points.begin(),
            points.end(),
            place.X() - tolerance,
            [](const Point& point, double x) { return point.first.X() < x; }
        );
        for (; it != points.end() && it->first.X() <= place.X() + tolerance; ++it) {
            if (it->first.SquareDistance(place) <= tolerance * tolerance) {
                if (found) {
                    return 0;
                }
                found = it->second;
            }
        }
        return found;
    };
    const auto pointsBefore = pointsOf(before);
    const auto pointsAfter = pointsOf(after);
    std::map<int, gp_Pnt> placeBefore;
    for (const auto& [place, index] : pointsBefore) {
        placeBefore.emplace(index, place);
    }
    std::map<int, int> found;
    for (const auto& [place, index] : pointsAfter) {
        const int match = theOneAt(pointsBefore, place);
        if (match > 0 && theOneAt(pointsAfter, placeBefore.at(match)) == index) {
            found[index] = match;
        }
    }
    return found;
}

// The element of \a before that each element of \a after of \a type is, by index: one-to-one
// matches only, checked from both sides (an element of \a before that two elements of \a after
// match is neither's, and an element of \a after that matches one of \a before which matches
// another of \a after too is not that one's). \a bounds are the matches of the type below
// (vertices for edges, edges for faces): an element whose boundary all matched is compared only
// with the elements that boundary bounds.
std::map<int, int> matchesOf(
    const TopoShape& before,
    const TopoShape& after,
    TopAbs_ShapeEnum type,
    const std::map<int, int>& bounds
)
{
    if (type == TopAbs_VERTEX) {
        return vertexMatches(before, after);
    }
    const auto count = static_cast<int>(after.countSubShapes(type));
    std::map<int, int> found;
    const auto boundary = type == TopAbs_FACE ? TopAbs_EDGE : TopAbs_VERTEX;
    const Bounds inBefore(before, type, boundary);
    const Bounds inAfter(after, type, boundary);
    std::map<int, int> boundsBack;
    for (const auto& [i, j] : bounds) {
        boundsBack[j] = i;
    }
    for (int i = 1; i <= count; ++i) {
        const int bounded = theOneBoundedAlike(before, inBefore, after, inAfter, type, i, bounds);
        if (bounded > 0
            && theOneBoundedAlike(after, inAfter, before, inBefore, type, bounded, boundsBack) == i) {
            found[i] = bounded;
            continue;
        }
        const int j = theOneLike(before, after.getSubTopoShape(type, i), type);
        if (j > 0 && theOneLike(after, before.getSubTopoShape(type, j), type) == i) {
            found[i] = j;
        }
    }
    if (type == TopAbs_FACE) {
        // A face the repair split an edge of has another vertex: the same kind of surface, area
        // and centre, again one to one among the faces left over on both sides
        std::set<int> matched;
        for (const auto& [i, j] : found) {
            matched.insert(j);
        }
        std::map<int, FaceKey> leftBefore;
        for (int j = 1; j <= static_cast<int>(before.countSubShapes(type)); ++j) {
            if (!matched.count(j)) {
                leftBefore.emplace(j, FaceKey(before.getSubTopoShape(type, j)));
            }
        }
        std::map<int, FaceKey> leftAfter;
        for (int i = 1; i <= count; ++i) {
            if (!found.count(i)) {
                leftAfter.emplace(i, FaceKey(after.getSubTopoShape(type, i)));
            }
        }
        auto sameAs = [](const FaceKey& key, const std::map<int, FaceKey>& keys) {
            std::vector<int> same;
            for (const auto& [index, other] : keys) {
                if (key.same(other)) {
                    same.push_back(index);
                }
            }
            return same;
        };
        for (const auto& [i, key] : leftAfter) {
            const auto same = sameAs(key, leftBefore);
            if (same.size() == 1 && sameAs(leftBefore.at(same.front()), leftAfter).size() == 1) {
                found[i] = same.front();
            }
        }
    }
    std::map<int, int> uses;
    for (const auto& [i, j] : found) {
        ++uses[j];
    }
    for (auto it = found.begin(); it != found.end();) {
        it = uses[it->second] > 1 ? found.erase(it) : std::next(it);
    }
    return found;
}

using Names = std::vector<std::pair<Data::MappedName, Data::ElementIDRefs>>;

// An element of the repaired shape: its own names and, if it matched, those of \a before's
// element it is
struct Renamed
{
    Data::IndexedName element;
    Names own;
    Names moved;
    /// Their second names (Data::ElementMap::addAlias())
    std::vector<Data::MappedName> ownAliases;
    std::vector<Data::MappedName> movedAliases;
    bool keep = false;
};

// Gives the elements of \a shape (repaired by fix()) the names of the elements of \a before they
// are. A matched element whose names fix() already gave an element left unmatched keeps fix()'s
// names: a name on two elements would rename the second one silently (PR 157's review).
void renameAsBefore(TopoShape& shape, const TopoShape& before)
{
    std::vector<Renamed> elements;
    std::map<int, int> below;
    for (const auto type : {TopAbs_VERTEX, TopAbs_EDGE, TopAbs_FACE}) {
        const auto& typeName = TopoShape::shapeName(type);
        const auto matches = matchesOf(before, shape, type, below);
        below = matches;
        const auto count = static_cast<int>(shape.countSubShapes(type));
        for (int i = 1; i <= count; ++i) {
            Renamed renamed;
            renamed.element = Data::IndexedName::fromConst(typeName.c_str(), i);
            renamed.own = shape.getElementMappedNames(renamed.element);
            renamed.ownAliases = shape.getElementAliases(renamed.element);
            const auto match = matches.find(i);
            if (match != matches.end()) {
                renamed.moved = before.getElementMappedNames(
                    Data::IndexedName::fromConst(typeName.c_str(), match->second));
                renamed.movedAliases = before.getElementAliases(
                    Data::IndexedName::fromConst(typeName.c_str(), match->second));
                // an element of before without names gives none: the element keeps its own
                renamed.keep = !renamed.moved.empty();
            }
            elements.push_back(std::move(renamed));
        }
    }
    // Which elements keep their own names, until no moved name clashes with one of them
    std::set<Data::IndexedName> ownNames;
    for (const auto& renamed : elements) {
        if (!renamed.keep) {
            ownNames.insert(renamed.element);
        }
    }
    for (bool changed = true; changed;) {
        changed = false;
        for (auto& renamed : elements) {
            if (!renamed.keep) {
                continue;
            }
            const bool clash =
                std::any_of(renamed.moved.begin(), renamed.moved.end(), [&](const auto& name) {
                    const auto holder = shape.getIndexedName(name.first);
                    return holder && holder != renamed.element && ownNames.count(holder);
                });
            if (clash) {
                renamed.keep = false;
                ownNames.insert(renamed.element);
                changed = true;
            }
        }
    }
    // A new map: the old one may be shared, e.g. with the shape this one is a copy of. In the
    // element's order, so its first name stays first.
    const auto fixed = shape.resetElementMap(std::make_shared<Data::ElementMap>());
    try {
        for (const auto& renamed : elements) {
            for (const auto& [name, sids] : renamed.keep ? renamed.moved : renamed.own) {
                shape.setElementName(renamed.element, name, shape.Tag, &sids);
            }
            for (const auto& alias : renamed.keep ? renamed.movedAliases : renamed.ownAliases) {
                shape.addElementAlias(renamed.element, alias);
            }
        }
    }
    catch (...) {
        shape.resetElementMap(fixed);
        throw;
    }
}

void warnKept(const char* why)
{
    FC_WARN("Repaired shape: keeping the repair's names, renaming failed: " << why);
}

}  // namespace

bool fixKeepingNames(TopoShape& shape, const TopoShape& before)
{
    assert(&shape != &before);
    if (!shape.fix()) {
        return false;
    }
    if (shape.getHistoryAlgorithm() != App::HistoryAlgorithm::V2 || !shape.hasElementMap()
        || !before.hasElementMap()) {
        return true;
    }
    // The repair succeeded: a failure to rename keeps the names fix() gave, never fails it
    try {
        renameAsBefore(shape, before);
    }
    catch (const Standard_Failure& e) {
        warnKept(e.GetMessageString());
    }
    catch (const Base::Exception& e) {
        warnKept(e.what());
    }
    catch (const std::exception& e) {
        warnKept(e.what());
    }
    catch (...) {
        warnKept("unknown exception");
    }
    return true;
}

namespace
{

// ops#1471: two boundary edges of a face that touch at one point within Precision::Confusion()
struct Touch
{
    int first = 0;  // indices in the shape's edge map
    int second = 0;
    double onFirst = 0.0;
    double onSecond = 0.0;
    double gap = 0.0;
    gp_Pnt point;
    TopoDS_Face face;  // the plane it lies in
};

// Whether \a edge runs clear of \a other a short way off \a param on both sides: the touch is one
// isolated point, not a stretch the two edges run along within the tolerance
// How far along the edges leavesAtOnce() looks at most, and so how far apart the solutions of a
// touch's distance may spread
constexpr double touchSpread = 0.1;

// How far a touch's vertex may reach to take in where its edges meet: where they cross twice a
// depth d below Precision::Confusion(), about sqrt(2 r d) for a radius r (3.2e-6 at d=1e-12,
// r=5, the most a test measures: three times that); also the bound on the tolerance the cut
// gives the vertex
constexpr double touchReach = 1e-5;

bool leavesAtOnce(const TopoDS_Edge& edge, double param, const TopoDS_Edge& other)
{
    const BRepAdaptor_Curve curve(edge);
    const double length = GCPnts_AbscissaPoint::Length(curve);
    const double step = std::min(0.05 * length, touchSpread);
    if (!(step > 10.0 * Precision::Confusion())) {
        return false;
    }
    for (const double along : {-step, step}) {
        GCPnts_AbscissaPoint at(curve, along, param);
        if (!at.IsDone()) {
            return false;
        }
        const double u = at.Parameter();
        if (u < curve.FirstParameter() || u > curve.LastParameter()) {
            continue;
        }
        BRepExtrema_DistShapeShape distance(BRepBuilderAPI_MakeVertex(curve.Value(u)).Vertex(), other);
        if (!distance.IsDone() || distance.Value() <= 10.0 * Precision::Confusion()) {
            return false;
        }
    }
    return true;
}

// Whether \a point is clear of \a edge's end vertices: a touch at an end is a corner, not a touch
bool clearOfEnds(const TopoDS_Edge& edge, const gp_Pnt& point)
{
    for (TopExp_Explorer it(edge, TopAbs_VERTEX); it.More(); it.Next()) {
        const TopoDS_Vertex& vertex = TopoDS::Vertex(it.Current());
        const double reach = std::max(BRep_Tool::Tolerance(vertex), 10.0 * Precision::Confusion());
        if (BRep_Tool::Pnt(vertex).Distance(point) <= reach) {
            return false;
        }
    }
    return true;
}

// Whether \a first and \a second share a vertex: edges that meet at a corner (every neighbour in a
// wire) are never a touch, and the extrema would only find the corner
bool shareVertex(const TopoDS_Edge& first, const TopoDS_Edge& second)
{
    TopTools_IndexedMapOfShape ends;
    TopExp::MapShapes(first, TopAbs_VERTEX, ends);
    for (TopExp_Explorer it(second, TopAbs_VERTEX); it.More(); it.Next()) {
        if (ends.Contains(it.Current())) {
            return true;
        }
    }
    return false;
}

// The touch of two edges of a face, if they come within \a within of each other at one isolated
// point inside both
std::optional<Touch> touchOf(const TopoDS_Edge& first, const TopoDS_Edge& second, double within)
{
    BRepExtrema_DistShapeShape distance(first, second);
    if (!distance.IsDone() || distance.NbSolution() < 1 || distance.Value() > within) {
        return std::nullopt;
    }
    // At a tangency the solutions spread along the edges where they lie within the tolerance of
    // each other (about sqrt(2 r tolerance)), and where one edge dips into the other by less than
    // the tolerance they cross twice (dz=-1e-12 in TestFilletTouch, ops#1471): the touch is the
    // middle of the solutions, its reach (the vertex's tolerance) takes them all in. Solutions
    // further apart than touchReach are a second contact or a stretch the edges run along
    gp_XYZ sum(0.0, 0.0, 0.0);
    for (int i = 1; i <= distance.NbSolution(); ++i) {
        if (distance.SupportTypeShape1(i) != BRepExtrema_IsOnEdge
            || distance.SupportTypeShape2(i) != BRepExtrema_IsOnEdge) {
            return std::nullopt;
        }
        sum += distance.PointOnShape1(i).XYZ() + distance.PointOnShape2(i).XYZ();
    }
    Touch touch;
    touch.point = gp_Pnt(sum / (2.0 * distance.NbSolution()));
    for (int i = 1; i <= distance.NbSolution(); ++i) {
        touch.gap = std::max(
            {touch.gap,
             distance.PointOnShape1(i).Distance(touch.point),
             distance.PointOnShape2(i).Distance(touch.point)}
        );
    }
    if (touch.gap > touchReach) {
        return std::nullopt;
    }
    const TopoDS_Vertex middle = BRepBuilderAPI_MakeVertex(touch.point).Vertex();
    for (const auto& [edge, param] :
         {std::pair<const TopoDS_Edge*, double*>(&first, &touch.onFirst),
          std::pair<const TopoDS_Edge*, double*>(&second, &touch.onSecond)}) {
        BRepExtrema_DistShapeShape onEdge(middle, *edge);
        if (!onEdge.IsDone() || onEdge.NbSolution() < 1
            || onEdge.SupportTypeShape2(1) != BRepExtrema_IsOnEdge) {
            return std::nullopt;
        }
        onEdge.ParOnEdgeS2(1, *param);
    }
    if (!clearOfEnds(first, touch.point) || !clearOfEnds(second, touch.point)
        || !leavesAtOnce(first, touch.onFirst, second)
        || !leavesAtOnce(second, touch.onSecond, first)) {
        return std::nullopt;
    }
    return touch;
}

// How near a touch of the base's is to one of the result's for the two to be the same touch
constexpr double touchMatch = 1e-6;

// How far apart the base's two edges may be for a touch of the base's: looser than the result's
// Precision::Confusion(), so that a base touch just outside it, which the dress-up's copy and rebuild
// can move just inside, is still the base's
constexpr double baseTouchWithin = 10.0 * Precision::Confusion();

// The touches in the planar faces of \a shape, edges within \a within of each other. \a edges is
// the shape's edge map, which the touches index. With \a at, only the faces whose box holds one
// of its points are searched
std::vector<Touch> touchesIn(
    const TopoDS_Shape& shape,
    const TopTools_IndexedMapOfShape& edges,
    double within,
    const std::vector<gp_Pnt>* at = nullptr
)
{
    std::vector<Touch> touches;
    std::set<std::pair<int, int>> pairs;  // a pair found in one face isn't searched again in another
    TopTools_IndexedMapOfShape faces;
    TopExp::MapShapes(shape, TopAbs_FACE, faces);
    for (int f = 1; f <= faces.Extent(); ++f) {
        const TopoDS_Face& face = TopoDS::Face(faces(f));
        if (at) {
            Bnd_Box box;
            BRepBndLib::Add(face, box);
            box.Enlarge(touchMatch);
            if (std::none_of(at->begin(), at->end(), [&box](const gp_Pnt& p) {
                    return !box.IsOut(p);
                })) {
                continue;
            }
        }
        if (BRepAdaptor_Surface(face, false).GetType() != GeomAbs_Plane) {
            continue;
        }
        std::vector<int> inFace;
        std::vector<Bnd_Box> boxes;
        TopTools_IndexedMapOfShape faceEdges;
        TopExp::MapShapes(face, TopAbs_EDGE, faceEdges);
        for (int e = 1; e <= faceEdges.Extent(); ++e) {
            const TopoDS_Edge& edge = TopoDS::Edge(faceEdges(e));
            if (BRep_Tool::Degenerated(edge) || BRep_Tool::IsClosed(edge, face)) {
                continue;
            }
            Bnd_Box box;
            BRepBndLib::Add(edge, box);
            box.Enlarge(within);
            inFace.push_back(edges.FindIndex(edge));
            boxes.push_back(box);
        }
        for (std::size_t i = 0; i < inFace.size(); ++i) {
            for (std::size_t j = i + 1; j < inFace.size(); ++j) {
                const int a = std::min(inFace[i], inFace[j]);
                const int b = std::max(inFace[i], inFace[j]);
                if (a < 1 || boxes[i].IsOut(boxes[j]) || !pairs.insert({a, b}).second) {
                    continue;
                }
                const TopoDS_Edge& first = TopoDS::Edge(edges(a));
                const TopoDS_Edge& second = TopoDS::Edge(edges(b));
                if (shareVertex(first, second)) {
                    continue;
                }
                if (auto touch = touchOf(first, second, within)) {
                    touch->first = a;
                    touch->second = b;
                    touch->face = face;
                    touches.push_back(*touch);
                }
            }
        }
    }
    return touches;
}

// \a edge cut at \a cuts (parameters, sorted, each with its vertex) into pieces in the edge's
// direction. Each piece keeps the edge's curves on every face (EmptyCopied() shares them). The
// pieces are built in the edge's own frame and placed with its location, so that a cut's vertex,
// given in the shape's frame, is the same vertex in every edge it cuts
std::vector<TopoDS_Edge> cutEdge(
    const TopoDS_Edge& edge,
    const std::vector<std::pair<double, TopoDS_Vertex>>& cuts
)
{
    const TopoDS_Edge forward = TopoDS::Edge(edge.Oriented(TopAbs_FORWARD));
    const TopLoc_Location location = forward.Location();
    const TopoDS_Edge local = TopoDS::Edge(forward.Located(TopLoc_Location()));
    TopoDS_Vertex start;
    TopoDS_Vertex end;
    TopExp::Vertices(local, start, end);
    double first = 0.0;
    double last = 0.0;
    BRep_Tool::Range(local, first, last);
    BRep_Builder builder;
    auto piece = [&](const TopoDS_Vertex& from, double at, const TopoDS_Vertex& to, double upTo) {
        TopoDS_Edge part = TopoDS::Edge(local.EmptyCopied());
        const TopoDS_Vertex head = TopoDS::Vertex(from.Oriented(TopAbs_FORWARD));
        const TopoDS_Vertex tail = TopoDS::Vertex(to.Oriented(TopAbs_REVERSED));
        builder.Add(part, head);
        builder.Add(part, tail);
        builder.Range(part, at, upTo);
        // The edge's own end vertices keep their parameters on its curves, which the piece shares:
        // only a cut's new vertex gets them, so a split that is rejected leaves the shape as it was
        if (!head.IsSame(start)) {
            builder.UpdateVertex(head, at, part, BRep_Tool::Tolerance(head));
        }
        if (!tail.IsSame(end)) {
            builder.UpdateVertex(tail, upTo, part, BRep_Tool::Tolerance(tail));
        }
        return TopoDS::Edge(part.Located(location));
    };
    std::vector<TopoDS_Edge> pieces;
    TopoDS_Vertex from = start;
    double at = first;
    for (const auto& [param, vertex] : cuts) {
        const TopoDS_Vertex inFrame = TopoDS::Vertex(vertex.Located(location.Inverted()));
        pieces.push_back(piece(from, at, inFrame, param));
        from = inFrame;
        at = param;
    }
    pieces.push_back(piece(from, at, end, last));
    return pieces;
}

// The cut's history, with a cut edge's pieces in their order along the edge: the pieces of one
// edge are twins, named `<k>of<n>` in the order the mapper gives them (ops#1060)
struct CutHistory: MapperHistory
{
    const TouchCut& touchCut;
    explicit CutHistory(const TouchCut& touchCut)
        : MapperHistory(touchCut.reshape)
        , touchCut(touchCut)
    {}
    const std::vector<TopoDS_Shape>& modified(const TopoDS_Shape& s) const override
    {
        for (const auto& [edge, pieces] : touchCut.cut) {
            if (edge.IsSame(s)) {
                _res = pieces;
                return _res;
            }
        }
        return MapperHistory::modified(s);
    }
};

void warnSplitKept(const char* why)
{
    FC_WARN("Dress-up result with touching edges split: keeping the split's names, renaming failed: "
            << why);
}

int countOf(const TopoDS_Shape& shape, TopAbs_ShapeEnum type)
{
    TopTools_IndexedMapOfShape found;
    TopExp::MapShapes(shape, type, found);
    return found.Extent();
}

}  // namespace

std::vector<TopoDS_Shape> TouchCut::image(const TopoDS_Shape& s) const
{
    for (const auto& [edge, pieces] : cut) {
        if (edge.IsSame(s)) {
            return pieces;
        }
    }
    if (!reshape.IsNull()) {
        const Handle(BRepTools_History) history = reshape->History();
        if (!history.IsNull()) {
            if (history->IsRemoved(s)) {
                return {};
            }
            const TopTools_ListOfShape& now = history->Modified(s);
            if (!now.IsEmpty()) {
                return {now.begin(), now.end()};
            }
        }
    }
    return {s};
}

namespace
{
// A piece of an edge cut at a touch gets its curve on the touch's plane anew, projected from its 3D
// curve (exact for a curve in the plane). OCCT's curve on the plane of a blend's contact can lie off
// the 3D curve by more than the touch's vertex reaches across the tangency: 5.6e-7 on a twisted lid's
// band, where in the plane it crossed a tangent circle three times over 6.8e-4 and BRepCheck found
// the face's wires intersecting. Left as it is where the 3D curve leaves the plane by more than the
// edge's tolerance. The plane is the placed face's; its (u, v) are the unplaced surface's because a
// placement is rigid (no scale), as FreeCAD's are
void curveOnPlane(const TopoDS_Edge& piece, const TopoDS_Face& face)
{
    const BRepAdaptor_Surface surface(face, false);
    if (surface.GetType() != GeomAbs_Plane) {
        return;
    }
    double first = 0.0;
    double last = 0.0;
    const Handle(Geom_Curve) curve = BRep_Tool::Curve(piece, first, last);
    if (curve.IsNull()) {
        return;
    }
    const gp_Pln plane = surface.Plane();
    const double tolerance = BRep_Tool::Tolerance(piece);
    constexpr int samples = 16;
    for (int i = 0; i <= samples; ++i) {
        if (plane.Distance(curve->Value(first + (last - first) * i / samples)) > tolerance) {
            return;
        }
    }
    BRep_Builder().UpdateEdge(piece, GeomAPI::To2d(curve, plane), face, tolerance);
}
}  // namespace

TouchCut cutTouches(const TopoDS_Shape& shape, const TopoDS_Shape& base, bool checkValid)
{
    TouchCut none;
    if (shape.IsNull() || base.IsNull()) {
        return none;
    }
    const auto warnNotSplit = [](const char* why) {
        FC_WARN("Dress-up result whose touching edges can't be split: " << why);
    };
    KernelBudget::stopIfPastDeadline("The search for a dress-up's touching edges");
    TopTools_IndexedMapOfShape edges;
    std::vector<Touch> touches;
    try {
        TopExp::MapShapes(shape, TopAbs_EDGE, edges);
        touches = touchesIn(shape, edges, Precision::Confusion());
        if (!touches.empty()) {
            // A touch the base already has is left alone: the dress-ups run on a copy of the base
            // (FilletFallback::makerInput()), so the base's are told by where they are
            std::vector<gp_Pnt> points;
            for (const auto& touch : touches) {
                points.push_back(touch.point);
            }
            TopTools_IndexedMapOfShape baseEdges;
            TopExp::MapShapes(base, TopAbs_EDGE, baseEdges);
            const std::vector<Touch> before = touchesIn(base, baseEdges, baseTouchWithin, &points);
            touches.erase(
                std::remove_if(
                    touches.begin(),
                    touches.end(),
                    [&before](const Touch& touch) {
                        return std::any_of(before.begin(), before.end(), [&touch](const Touch& old) {
                            return old.point.Distance(touch.point) <= touchMatch;
                        });
                    }
                ),
                touches.end()
            );
        }
    }
    catch (const Standard_Failure& e) {
        warnNotSplit(e.GetMessageString());
        return none;
    }
    catch (const std::exception& e) {
        warnNotSplit(e.what());
        return none;
    }
    if (touches.empty()) {
        return none;
    }
    TouchCut made;
    try {
        // Each touch's vertex, in the shape's frame, with a tolerance covering the gap and both edges
        // (a vertex's tolerance is never below its edges'); the cuts of each edge, along it
        BRep_Builder builder;
        std::map<int, std::vector<std::pair<double, TopoDS_Vertex>>> cuts;
        std::map<int, std::vector<TopoDS_Face>> planes;
        const auto taken = [&cuts](int edge, double param, const gp_Pnt& point) {
            auto found = cuts.find(edge);
            return found != cuts.end()
                && std::any_of(found->second.begin(), found->second.end(), [&](const auto& cut) {
                       return BRep_Tool::Pnt(cut.second).Distance(point) <= 10.0 * Precision::Confusion()
                           || cut.first == param;
                   });
        };
        for (const auto& touch : touches) {
            // Two touches at one point of an edge: the first stands
            if (taken(touch.first, touch.onFirst, touch.point)
                || taken(touch.second, touch.onSecond, touch.point)) {
                continue;
            }
            const double tolerance = std::max(
                {Precision::Confusion(),
                 touch.gap,
                 BRep_Tool::Tolerance(TopoDS::Edge(edges(touch.first))),
                 BRep_Tool::Tolerance(TopoDS::Edge(edges(touch.second)))}
            );
            TopoDS_Vertex vertex;
            builder.MakeVertex(vertex, touch.point, tolerance);
            cuts[touch.first].emplace_back(touch.onFirst, vertex);
            cuts[touch.second].emplace_back(touch.onSecond, vertex);
            planes[touch.first].push_back(touch.face);
            planes[touch.second].push_back(touch.face);
            ++made.count;
        }
        made.reshape = new ShapeBuild_ReShape();
        // An edge is replaced where it lies: one TShape at two locations (placed copies) is two edges
        made.reshape->ModeConsiderLocation() = Standard_True;
        BRep_Builder wires;
        for (auto& [index, at] : cuts) {
            std::sort(at.begin(), at.end(), [](const auto& a, const auto& b) {
                return a.first < b.first;
            });
            const TopoDS_Edge& edge = TopoDS::Edge(edges(index));
            const std::vector<TopoDS_Edge> pieces = cutEdge(edge, at);
            for (const auto& piece : pieces) {
                for (const auto& plane : planes[index]) {
                    curveOnPlane(piece, plane);
                }
            }
            TopoDS_Wire wire;
            wires.MakeWire(wire);
            for (const auto& piece : pieces) {
                wires.Add(wire, piece);
            }
            made.reshape->Replace(edge.Oriented(TopAbs_FORWARD), wire);
            made.cut.emplace_back(edge, std::vector<TopoDS_Shape>(pieces.begin(), pieces.end()));
        }
        made.shape = made.reshape->Apply(shape);
        if (made.shape.IsNull() || (checkValid && !BRepCheck_Analyzer(made.shape).IsValid())
            || countOf(made.shape, TopAbs_FACE) != countOf(shape, TopAbs_FACE)
            || countOf(made.shape, TopAbs_EDGE) != countOf(shape, TopAbs_EDGE) + 2 * made.count
            || countOf(made.shape, TopAbs_VERTEX) != countOf(shape, TopAbs_VERTEX) + made.count) {
            FC_LOG("Dress-up result whose touching edges can't be split: kept as it is");
            return none;
        }
    }
    catch (const Standard_Failure& e) {
        warnNotSplit(e.GetMessageString());
        return none;
    }
    catch (const std::exception& e) {
        warnNotSplit(e.what());
        return none;
    }
    catch (...) {
        warnNotSplit("unknown exception");
        return none;
    }
    return made;
}

int splitTouches(TopoShape& shape, const TopoShape& base)
{
    if (shape.isNull() || base.isNull()) {
        return 0;
    }
    const TouchCut touchCut = cutTouches(shape.getShape(), base.getShape());
    if (!touchCut.count) {
        return 0;
    }
    const auto warnNotSplit = [](const char* why) {
        FC_WARN("Dress-up result whose touching edges can't be split: " << why);
    };
    TopoShape joined(shape.Tag, shape.Hasher, shape.getHistoryAlgorithm());
    try {
        joined.makeShapeWithElementMap(touchCut.shape, CutHistory(touchCut), {shape});
    }
    catch (const Standard_Failure& e) {
        warnNotSplit(e.GetMessageString());
        return 0;
    }
    catch (const Base::Exception& e) {
        warnNotSplit(e.what());
        return 0;
    }
    catch (const std::exception& e) {
        warnNotSplit(e.what());
        return 0;
    }
    catch (...) {
        warnNotSplit("unknown exception");
        return 0;
    }
    // The split stands: a failure to rename keeps the names the history gave, never drops the split
    if (joined.getHistoryAlgorithm() == App::HistoryAlgorithm::V2 && joined.hasElementMap()
        && shape.hasElementMap()) {
        try {
            renameAsBefore(joined, shape);
        }
        catch (const Standard_Failure& e) {
            warnSplitKept(e.GetMessageString());
        }
        catch (const Base::Exception& e) {
            warnSplitKept(e.what());
        }
        catch (const std::exception& e) {
            warnSplitKept(e.what());
        }
        catch (...) {
            warnSplitKept("unknown exception");
        }
    }
    shape = joined;
    return touchCut.count;
}

namespace
{

// The largest relative change of a face's area that checkDressUp() accepts from a repair
constexpr double repairAreaTolerance = 1e-6;

// The areas of the shape's faces, smallest first. On the calling thread, after the repair: on a
// part of thousands of B-spline faces they take minutes, so the feature's limit is checked at each
// face (kernel-4's "meas minute": a 2000-edge fillet with a limit of 60 s ran for 225 s here)
std::vector<double> faceAreas(const TopoShape& shape)
{
    std::vector<double> areas;
    for (TopExp_Explorer it(shape.getShape(), TopAbs_FACE); it.More(); it.Next()) {
        KernelBudget::stopIfPastDeadline("The check of the dress-up's repair");
        areas.push_back(MassProperties::area(it.Current()));
    }
    std::sort(areas.begin(), areas.end());
    return areas;
}

bool sameArea(double a, double b)
{
    return std::abs(a - b) <= repairAreaTolerance * std::max(a, b);
}

/* Why the repair of a dress-up's result changes its surface, or null. Each face is compared,
 * not the total: a wrong repair adds two small faces (ShapeFix splitting the self-intersecting
 * face of two overlapping rounds), which a tolerance on a large part's total area let through. An
 * invalid base passes its defects on, and their repair may remove faces and area (a fin, ops#12),
 * never add them. */
const char* repairChangesSurface(const TopoShape& before, const TopoShape& after, bool validBase)
{
    const auto areasBefore = faceAreas(before);
    const auto areasAfter = faceAreas(after);
    if (!validBase) {
        const auto sum = [](const std::vector<double>& areas) {
            return std::accumulate(areas.begin(), areas.end(), 0.0);
        };
        if (areasAfter.size() > areasBefore.size()) {
            return "adds faces";
        }
        if (sum(areasAfter) > (1 + repairAreaTolerance) * sum(areasBefore)) {
            return "adds area";
        }
        return nullptr;
    }
    if (areasAfter.size() != areasBefore.size()) {
        return "changes the number of faces";
    }
    for (size_t i = 0; i < areasBefore.size(); ++i) {
        if (!sameArea(areasBefore[i], areasAfter[i])) {
            return "changes the area of a face";
        }
    }
    return nullptr;
}

// Whether the shape is solids only: a solid, or compounds of solids
bool onlySolids(const TopoDS_Shape& shape)
{
    if (shape.IsNull()) {
        return false;
    }
    switch (shape.ShapeType()) {
        case TopAbs_SOLID:
            return true;
        case TopAbs_COMPOUND:
        case TopAbs_COMPSOLID:
            for (TopoDS_Iterator it(shape); it.More(); it.Next()) {
                if (!onlySolids(it.Value())) {
                    return false;
                }
            }
            return true;
        default:
            return false;
    }
}

// The faces outside the shape's solids, in loose shells or on their own
TopoDS_Compound facesOutsideSolids(const TopoDS_Shape& shape)
{
    TopoDS_Compound faces;
    BRep_Builder builder;
    builder.MakeCompound(faces);
    for (TopExp_Explorer it(shape, TopAbs_FACE, TopAbs_SOLID); it.More(); it.Next()) {
        builder.Add(faces, it.Current());
    }
    return faces;
}

int faceCount(const TopoDS_Shape& shape)
{
    int count = 0;
    for (TopExp_Explorer it(shape, TopAbs_FACE); it.More(); it.Next()) {
        ++count;
    }
    return count;
}

// Whether the faces close up, enclosing a volume: every edge of theirs (but degenerate ones)
// bounds two of them. A seam counts twice, so a lone closed face counts as closed.
bool closesUp(const TopoDS_Shape& faces)
{
    TopTools_IndexedDataMapOfShapeListOfShape edgeFaces;
    TopExp::MapShapesAndAncestors(faces, TopAbs_EDGE, TopAbs_FACE, edgeFaces);
    if (edgeFaces.IsEmpty()) {
        return false;
    }
    for (int i = 1; i <= edgeFaces.Extent(); ++i) {
        if (!BRep_Tool::Degenerated(TopoDS::Edge(edgeFaces.FindKey(i)))
            && edgeFaces(i).Extent() < 2) {
            return false;
        }
    }
    return true;
}

// The faces in sets connected through shared edges
std::vector<TopoDS_Compound> connectedFaces(const TopoDS_Shape& faces)
{
    TopTools_IndexedMapOfShape all;
    TopExp::MapShapes(faces, TopAbs_FACE, all);
    TopTools_IndexedDataMapOfShapeListOfShape edgeFaces;
    TopExp::MapShapesAndAncestors(faces, TopAbs_EDGE, TopAbs_FACE, edgeFaces);
    std::vector<TopoDS_Compound> sets;
    std::vector<bool> seen(all.Extent() + 1, false);
    BRep_Builder builder;
    for (int start = 1; start <= all.Extent(); ++start) {
        if (seen[start]) {
            continue;
        }
        TopoDS_Compound set;
        builder.MakeCompound(set);
        std::vector<int> todo {start};
        seen[start] = true;
        while (!todo.empty()) {
            const auto& face = all(todo.back());
            todo.pop_back();
            builder.Add(set, face);
            for (TopExp_Explorer it(face, TopAbs_EDGE); it.More(); it.Next()) {
                for (const auto& other : edgeFaces.FindFromKey(it.Current())) {
                    const int index = all.FindIndex(other);
                    if (index > 0 && !seen[index]) {
                        seen[index] = true;
                        todo.push_back(index);
                    }
                }
            }
        }
        sets.push_back(set);
    }
    return sets;
}

// The shape's solids, with their names: the solid itself if there is one
TopoShape solidsOf(const TopoShape& shape)
{
    auto solids = shape.getSubTopoShapes(TopAbs_SOLID);
    if (solids.size() == 1) {
        return solids.front();
    }
    TopoShape res(shape.Tag, shape.Hasher, shape.getHistoryAlgorithm());
    res.makeElementCompound(solids);
    return res;
}

}  // namespace

bool enclosesOutsideSolids(const TopoDS_Shape& shape)
{
    // Each shell on its own and each set of connected faces: a closed shell beside an open fin
    // must not pass as open with it
    for (TopExp_Explorer it(shape, TopAbs_SHELL, TopAbs_SOLID); it.More(); it.Next()) {
        if (closesUp(it.Current())) {
            return true;
        }
    }
    const auto sets = connectedFaces(facesOutsideSolids(shape));
    return std::any_of(sets.begin(), sets.end(), [](const auto& faces) {
        return closesUp(faces);
    });
}

namespace
{

// Whether a solid of the shape has a shell that doesn't close up. BRepCheck accepts such a solid:
// a dress-up at the limit on the fin cube (ops#12) keeps the fin as a second shell of its solid,
// and a later Boolean then gives a wrong volume (ops#303). A shell oriented INTERNAL holds faces
// inside the solid on purpose, and is no defect
bool hasOpenShellInASolid(const TopoDS_Shape& shape)
{
    for (TopExp_Explorer solid(shape, TopAbs_SOLID); solid.More(); solid.Next()) {
        for (TopoDS_Iterator it(solid.Current()); it.More(); it.Next()) {
            const TopoDS_Shape& shell = it.Value();
            if (shell.ShapeType() == TopAbs_SHELL && shell.Orientation() != TopAbs_INTERNAL
                && !closesUp(shell)) {
                return true;
            }
        }
    }
    return false;
}

// Each closed shell of the shape's solids, with the volume it bounds: negative for a void
std::vector<std::pair<TopoDS_Shape, double>> closedShells(const TopoDS_Shape& shape)
{
    std::vector<std::pair<TopoDS_Shape, double>> shells;
    for (TopExp_Explorer solid(shape, TopAbs_SOLID); solid.More(); solid.Next()) {
        for (TopoDS_Iterator it(solid.Current()); it.More(); it.Next()) {
            const TopoDS_Shape& shell = it.Value();
            if (shell.ShapeType() == TopAbs_SHELL
                && (shell.Orientation() == TopAbs_FORWARD || shell.Orientation() == TopAbs_REVERSED)
                && closesUp(shell)) {
                shells.emplace_back(shell, MassProperties::volume(shell));
            }
        }
    }
    return shells;
}

// The space a void's shell encloses, as a solid of positive volume
TopoDS_Solid voidSpace(const TopoDS_Shape& shell)
{
    BRep_Builder builder;
    TopoDS_Solid solid;
    builder.MakeSolid(solid);
    builder.Add(solid, shell.Reversed());
    return solid;
}

// A solid, or a void's space, with its bounding box
struct Space
{
    TopoDS_Shape solid;
    Bnd_Box box;
};

Space spaceOf(const TopoDS_Shape& solid)
{
    Space space {solid, {}};
    BRepBndLib::Add(solid, space.box);
    return space;
}

// The volume two solids share, or nothing if the Boolean fails. Not on warnings: a void's space
// and the solid around it share their faces, which warns on a sphere's
std::optional<double> sharedVolume(const Space& a, const Space& b)
{
    if (a.box.IsOut(b.box)) {
        return 0.0;
    }
    try {
        BRepAlgoAPI_Common common(a.solid, b.solid);
        if (!common.IsDone() || common.HasErrors()) {
            return std::nullopt;
        }
        return MassProperties::volume(common.Shape());
    }
    catch (const Standard_Failure&) {
        return std::nullopt;
    }
}

// The volume a space shares with the solids, or nothing if a Boolean fails
std::optional<double> sharedVolume(const Space& space, const std::vector<Space>& solids)
{
    double total = 0.0;
    for (const auto& solid : solids) {
        const auto shared = sharedVolume(space, solid);
        if (!shared) {
            return std::nullopt;
        }
        total += *shared;
    }
    return total;
}

std::vector<Space> solidSpaces(const TopoDS_Shape& shape)
{
    std::vector<Space> spaces;
    for (TopExp_Explorer solid(shape, TopAbs_SOLID); solid.More(); solid.Next()) {
        spaces.push_back(spaceOf(solid.Current()));
    }
    return spaces;
}

/* Why the dress-up's result lost a closed shell of the base's solids, or null. OCCT's fillet and
 * chamfer rebuild a solid they change from its outer shell, and keep its other shells only where
 * they bound the rebuilt solid (ops#303): a second outer shell goes, and its material with it; a
 * void goes also where the material around it stays (a chamfer cutting into it), which fills it.
 * A void that goes with the material around it, or one outside it (an invalid base), rightly
 * goes. */
const char* droppedShell(const TopoDS_Shape& shape, const TopoDS_Shape& base)
{
    // Only a solid with more shells than its outer one has one to lose
    int most = 0;
    for (TopExp_Explorer solid(base, TopAbs_SOLID); solid.More(); solid.Next()) {
        int shells = 0;
        for (TopoDS_Iterator it(solid.Current()); it.More(); it.Next()) {
            ++shells;
        }
        most = std::max(most, shells);
    }
    if (most < 2) {
        return nullptr;
    }
    const auto before = closedShells(base);
    const auto after = closedShells(shape);
    const auto count = [](const auto& shells, bool material) {
        return std::count_if(shells.begin(), shells.end(), [&](const auto& shell) {
            return material ? shell.second > 0 : shell.second < 0;
        });
    };
    if (count(after, true) < count(before, true)) {
        return "drops a shell of the base's solids that bounds material";
    }
    if (count(after, false) >= count(before, false)) {
        return nullptr;
    }
    // A void the result lost is one no void of the result overlaps: a void the dress-up changes
    // (an edge of it rounded) stays one. A lost void's space must hold no more material of the
    // result than of the base (another solid of a compound may lie in it), which a sample of points
    // on a sphere or a cylinder misses (PR 341 reviews). Bounding boxes spare most Booleans
    std::vector<Space> keptVoids;
    for (const auto& [shell, volume] : after) {
        if (volume < 0) {
            keptVoids.push_back(spaceOf(voidSpace(shell)));
        }
    }
    std::optional<std::vector<Space>> resultSolids;
    std::optional<std::vector<Space>> baseSolids;
    for (const auto& [shell, volume] : before) {
        if (volume >= 0) {
            continue;
        }
        const double threshold = 1e-6 * -volume;
        const Space space = spaceOf(voidSpace(shell));
        const bool kept = std::any_of(keptVoids.begin(), keptVoids.end(), [&](const auto& other) {
            const auto shared = sharedVolume(space, other);
            return shared && *shared > threshold;
        });
        if (kept) {
            continue;
        }
        if (!resultSolids) {
            resultSolids = solidSpaces(shape);
            baseSolids = solidSpaces(base);
        }
        const auto filled = sharedVolume(space, *resultSolids);
        const auto had = sharedVolume(space, *baseSolids);
        if (!filled || !had) {
            return "loses a void of the base whose space can't be checked";
        }
        if (*filled - *had > threshold) {
            return "fills a void of the base";
        }
    }
    return nullptr;
}

// The members of the shape's compounds that are faces, wires, edges or vertices, outside every
// shell
void collectLooseParts(const TopoShape& shape, std::vector<TopoShape>& parts)
{
    if (shape.getShape().ShapeType() != TopAbs_COMPOUND) {
        return;
    }
    for (const auto& member : shape.getSubTopoShapes()) {
        switch (member.getShape().ShapeType()) {
            case TopAbs_COMPOUND:
                collectLooseParts(member, parts);
                break;
            case TopAbs_FACE:
            case TopAbs_WIRE:
            case TopAbs_EDGE:
            case TopAbs_VERTEX:
                parts.push_back(member);
                break;
            default:
                break;
        }
    }
}

/* Puts the base's loose parts into the dress-up's result: OCCT's fillet and chamfer keep only the
 * solids and shells of their input, and drop its loose faces, wires, edges and vertices, which
 * they leave alone (ops#303). False if the result has loose parts of its own: they would come
 * from the maker's copy of the base, so which of the base's they are can't be told. */
bool keepLooseParts(TopoShape& shape, const TopoShape& base)
{
    std::vector<TopoShape> parts;
    collectLooseParts(base, parts);
    if (parts.empty()) {
        return true;
    }
    std::vector<TopoShape> kept;
    collectLooseParts(shape, kept);
    if (!kept.empty()) {
        FC_WARN("Dress-up result with " << kept.size() << " shapes outside its shells, beside the "
                                        << "base's " << parts.size());
        return false;
    }
    std::vector<TopoShape> members;
    if (shape.getShape().ShapeType() == TopAbs_COMPOUND) {
        members = shape.getSubTopoShapes();
    }
    else {
        members.push_back(shape);
    }
    members.insert(members.end(), parts.begin(), parts.end());
    TopoShape res(shape.Tag, shape.Hasher, shape.getHistoryAlgorithm());
    res.makeElementCompound(members);
    shape = res;
    return true;
}

// checkDressUp() for what OCCT kept of the base: its solids and shells
bool checkResult(TopoShape& shape, const TopoShape& base)
{
    // An invalid base passes its defects on, also into a result BRepCheck accepts: there it is
    // repaired as an invalid one. A valid base keeps the check as before, since a solid may hold an
    // open shell on purpose (internal faces). The base's check is a full BRepCheck, so it runs
    // only for a result that has such a shell
    if (shape.isValid() && (!hasOpenShellInASolid(shape.getShape()) || base.isValid())) {
        return true;
    }
    const auto solids = base.countSubShapes(TopAbs_SOLID);
    const auto found = shape.countSubShapes(TopAbs_SOLID);
    if (found != solids) {
        FC_WARN("Invalid dress-up result with " << found << " solids from " << solids);
        return false;
    }
    // The result needs the repair: too late for it, the feature fails (kernel safety S1)
    KernelBudget::stopIfPastDeadline("The repair of the dress-up's result");
    TopoShape repaired(shape.Tag, shape.Hasher, shape.getHistoryAlgorithm());
    repaired.makeElementCopy(shape);
    if (!fixKeepingNames(repaired, shape)) {
        FC_WARN("Invalid dress-up result that the repair can't make valid");
        return false;
    }
    if (repaired.countSubShapes(TopAbs_SOLID) != solids) {
        FC_WARN("Invalid dress-up result whose repair loses solids");
        return false;
    }
    // ShapeFix may move faces out of the solid into an open shell beside it (the fin of an
    // invalid base, ops#12): a valid compound whose volume counts the loose faces, wrong
    // downstream. Judged on the result, not the base: OCCT drops a base's loose faces. The solids
    // of a solids-only result are the repair if the base is invalid, unless the faces dropped
    // enclose a volume; on a valid base nothing may move out. A result with faces outside its
    // solids (a shell's) keeps them, and the repair may move no more out.
    const auto outside = facesOutsideSolids(repaired.getShape());
    if (onlySolids(shape.getShape())) {
        if (!onlySolids(repaired.getShape())) {
            if (base.isValid()) {
                FC_WARN("Invalid dress-up result whose repair leaves shapes outside its solids");
                return false;
            }
            if (enclosesOutsideSolids(repaired.getShape())) {
                FC_WARN("Invalid dress-up result whose repair leaves a closed shell outside its solids");
                return false;
            }
            repaired = solidsOf(repaired);
        }
    }
    else if (faceCount(outside) > faceCount(facesOutsideSolids(shape.getShape()))) {
        FC_WARN("Invalid dress-up result whose repair moves faces out of its solids");
        return false;
    }
    if (const char* why = repairChangesSurface(shape, repaired, base.isValid())) {
        FC_WARN("Invalid dress-up result whose repair " << why);
        return false;
    }
    shape = repaired;
    return true;
}

// The angle within which an edge continues another at a vertex: OCCT's fillet and chamfer carry
// on along such an edge
constexpr double chainAngle = 0.01;
// The least thickness of a piece of material the result has that the base didn't, its volume
// over its area: below it the piece is the Boolean's numerical noise
constexpr double leastThickness = 1e-6;
// How far the Boolean's region reaches beyond the changed faces, relative to its least extent and
// least: its sides stay clear of the faces in it
constexpr double regionMargin = 0.05;
constexpr double leastMargin = 0.01;
// How near a concave edge, beyond its tolerance, a piece of the material the result adds must come
// to be that edge's: the material a concave edge's dress-up adds lies in its corner and holds it
constexpr double edgeReach = 1e-4;

gp_Vec tangentAt(const TopoDS_Edge& edge, const TopoDS_Vertex& vertex)
{
    BRepAdaptor_Curve curve(edge);
    gp_Pnt point;
    gp_Vec tangent;
    curve.D1(BRep_Tool::Parameter(vertex, edge), point, tangent);
    return tangent;
}

// The edges OCCT dresses up for the given ones: those, and every edge that continues one of them
// tangentially at a vertex, which OCCT carries the fillet or chamfer on along
TopTools_IndexedMapOfShape chainOf(const TopoDS_Shape& base, const std::vector<TopoShape>& edges)
{
    TopTools_IndexedDataMapOfShapeListOfShape edgesAt;
    TopExp::MapShapesAndAncestors(base, TopAbs_VERTEX, TopAbs_EDGE, edgesAt);
    TopTools_IndexedMapOfShape chain;
    for (const auto& edge : edges) {
        if (!edge.isNull() && edge.getShape().ShapeType() == TopAbs_EDGE) {
            chain.Add(edge.getShape());
        }
    }
    for (int i = 1; i <= chain.Extent(); ++i) {
        const TopoDS_Edge edge = TopoDS::Edge(chain(i));
        for (TopExp_Explorer it(edge, TopAbs_VERTEX); it.More(); it.Next()) {
            const TopoDS_Vertex& vertex = TopoDS::Vertex(it.Current());
            const int index = edgesAt.FindIndex(vertex);
            if (index == 0 || BRep_Tool::Degenerated(edge)) {
                continue;
            }
            const gp_Vec tangent = tangentAt(edge, vertex);
            for (const auto& other : edgesAt(index)) {
                const TopoDS_Edge& next = TopoDS::Edge(other);
                if (chain.Contains(next) || BRep_Tool::Degenerated(next)) {
                    continue;
                }
                const gp_Vec along = tangentAt(next, vertex);
                if (tangent.Magnitude() > gp::Resolution() && along.Magnitude() > gp::Resolution()
                    && tangent.IsParallel(along, chainAngle)) {
                    chain.Add(next);
                }
            }
        }
    }
    return chain;
}

// The faces of the base that hold a vertex of the edges
TopTools_IndexedMapOfShape facesAt(
    const TopTools_IndexedDataMapOfShapeListOfShape& facesAtVertices,
    const TopTools_IndexedMapOfShape& edges
)
{
    TopTools_IndexedMapOfShape faces;
    for (int i = 1; i <= edges.Extent(); ++i) {
        for (TopExp_Explorer it(edges(i), TopAbs_VERTEX); it.More(); it.Next()) {
            const int index = facesAtVertices.FindIndex(it.Current());
            if (index == 0) {
                continue;
            }
            for (const auto& face : facesAtVertices(index)) {
                faces.Add(face);
            }
        }
    }
    return faces;
}

std::vector<gp_Pnt> vertexPoints(const TopoDS_Shape& face)
{
    TopTools_IndexedMapOfShape vertices;
    TopExp::MapShapes(face, TopAbs_VERTEX, vertices);
    std::vector<gp_Pnt> points;
    points.reserve(vertices.Extent());
    for (int i = 1; i <= vertices.Extent(); ++i) {
        points.push_back(BRep_Tool::Pnt(TopoDS::Vertex(vertices(i))));
    }
    return points;
}

bool samePoints(const std::vector<gp_Pnt>& a, const std::vector<gp_Pnt>& b)
{
    return a.size() == b.size() && std::all_of(a.begin(), a.end(), [&](const gp_Pnt& p) {
               return std::any_of(b.begin(), b.end(), [&](const gp_Pnt& q) {
                   return p.Distance(q) <= Precision::Confusion();
               });
           });
}

const Geom_Surface* surfaceOf(const TopoDS_Shape& face)
{
    TopLoc_Location location;
    return BRep_Tool::Surface(TopoDS::Face(face), location).get();
}

// The faces that don't come through the dress-up unchanged, of the base and of the result
struct Changes
{
    // A face of the base other than the given ones changed: the check runs
    bool away = false;
    // Where those, and the result's faces that aren't on the surface of a given one, lie: every
    // recess the result fills has a changed face there (its walls, its floor)
    Bnd_Box region;
    // The base's faces the result changed, the given ones included
    TopTools_IndexedMapOfShape changed;
};

/* The faces of the base the result changed: the result has no face on its surface with its
 * vertices. OCCT's maker runs on a copy of the base that shares its geometry (ops#345) and keeps
 * the faces it leaves alone, and so do the exact construction's Booleans; a repaired result,
 * whose geometry is copied, changes all of them. The given faces, those at the dressed edges,
 * change in an ordinary dress-up: they don't count, nor do the result's faces on their surfaces,
 * which may span the whole base (a plate's top face) while they change only at the edges. */
Changes changesOf(
    const TopoDS_Shape& shape,
    const TopoDS_Shape& base,
    const TopTools_IndexedMapOfShape& changing
)
{
    std::unordered_map<const Geom_Surface*, std::vector<int>> onSurface;
    TopTools_IndexedMapOfShape resultFaces;
    TopExp::MapShapes(shape, TopAbs_FACE, resultFaces);
    for (int i = 1; i <= resultFaces.Extent(); ++i) {
        onSurface[surfaceOf(resultFaces(i))].push_back(i);
    }
    std::vector<bool> kept(resultFaces.Extent() + 1, false);
    std::unordered_set<const Geom_Surface*> changingSurfaces;
    Changes changes;
    TopTools_IndexedMapOfShape baseFaces;
    TopExp::MapShapes(base, TopAbs_FACE, baseFaces);
    for (int i = 1; i <= baseFaces.Extent(); ++i) {
        const TopoDS_Shape& face = baseFaces(i);
        const Geom_Surface* surface = surfaceOf(face);
        if (changing.Contains(face)) {
            changingSurfaces.insert(surface);
        }
        const auto candidates = onSurface.find(surface);
        if (candidates != onSurface.end()) {
            const auto points = vertexPoints(face);
            const auto match = std::find_if(
                candidates->second.begin(),
                candidates->second.end(),
                [&](int index) { return samePoints(points, vertexPoints(resultFaces(index))); }
            );
            if (match != candidates->second.end()) {
                kept[*match] = true;
                continue;
            }
        }
        changes.changed.Add(face);
        if (!changing.Contains(face)) {
            changes.away = true;
            BRepBndLib::Add(face, changes.region, false);
        }
    }
    for (int i = 1; i <= resultFaces.Extent(); ++i) {
        if (!kept[i] && changingSurfaces.count(surfaceOf(resultFaces(i))) == 0) {
            BRepBndLib::Add(resultFaces(i), changes.region, false);
        }
    }
    return changes;
}

TopoDS_Compound solidsIn(const TopoDS_Shape& shape)
{
    BRep_Builder builder;
    TopoDS_Compound solids;
    builder.MakeCompound(solids);
    for (TopExp_Explorer it(shape, TopAbs_SOLID); it.More(); it.Next()) {
        builder.Add(solids, it.Current());
    }
    return solids;
}

// The edges of the chain between two faces that aren't convex: a concave edge's dress-up adds
// material in its corner (ChFi3d's own test, which the fillet uses). An edge without exactly two
// faces (a seam, a free or a non-manifold edge) counts as concave too: the lenient side, where
// material on the faces at it passes
TopTools_IndexedMapOfShape concaveEdges(const TopoDS_Shape& base, const TopTools_IndexedMapOfShape& chain)
{
    TopTools_IndexedDataMapOfShapeListOfShape facesOfEdges;
    TopExp::MapShapesAndAncestors(base, TopAbs_EDGE, TopAbs_FACE, facesOfEdges);
    TopTools_IndexedMapOfShape concave;
    for (int i = 1; i <= chain.Extent(); ++i) {
        const TopoDS_Edge& edge = TopoDS::Edge(chain(i));
        const int index = facesOfEdges.FindIndex(edge);
        TopTools_IndexedMapOfShape faces;
        if (index != 0) {
            for (const auto& face : facesOfEdges(index)) {
                faces.Add(face);
            }
        }
        if (faces.Extent() != 2
            || ChFi3d::DefineConnectType(
                   edge,
                   TopoDS::Face(faces(1)),
                   TopoDS::Face(faces(2)),
                   std::sin(Precision::Angular()),
                   false
               ) != ChFiDS_Convex) {
            concave.Add(edge);
        }
    }
    return concave;
}

// The selected edge nearest to the piece, by its name in the base
std::string nearestEdge(
    const TopoShape& base,
    const std::vector<TopoShape>& edges,
    const TopoDS_Shape& piece
)
{
    std::string name;
    double least = 0.0;
    for (const auto& edge : edges) {
        BRepExtrema_DistShapeShape distance(piece, edge.getShape());
        if (!distance.IsDone()) {
            continue;
        }
        const int index = base.findShape(edge.getShape());
        if (index != 0 && (name.empty() || distance.Value() < least)) {
            least = distance.Value();
            name = TopoShape::shapeName(TopAbs_EDGE) + std::to_string(index);
        }
    }
    return name.empty() ? std::string("an edge") : name;
}

/* Adds the faces of the base that the result changed and that meet one of the faces across a
 * smooth edge, and so on. A concave edge's band runs on onto a face tangent to one at the edge (a
 * floor that ends in a round) and trims it, and the material it adds lies on that face too (PR 346
 * review, H1). A face the dress-up leaves alone holds none of it, and the growth stops there: else
 * it would run on over the base, through a round the band doesn't reach, to a smooth recess another
 * edge's band fills (PR 346 round 2). A recess's walls meet its floor and the face it opens on at
 * sharp edges, so they stay out. A filled recess's faces change too, so the growth still reaches a
 * smooth one in a face it holds; the material filling it lies apart from the concave edges, which
 * whatItAdds() checks (PR 346 round 3). */
void addSmoothNeighbours(
    const TopoDS_Shape& base,
    const TopTools_IndexedMapOfShape& changed,
    TopTools_IndexedMapOfShape& faces
)
{
    TopTools_IndexedDataMapOfShapeListOfShape facesOfEdges;
    TopExp::MapShapesAndAncestors(base, TopAbs_EDGE, TopAbs_FACE, facesOfEdges);
    for (int i = 1; i <= faces.Extent(); ++i) {
        const TopoDS_Face face = TopoDS::Face(faces(i));
        for (TopExp_Explorer it(face, TopAbs_EDGE); it.More(); it.Next()) {
            const TopoDS_Edge& edge = TopoDS::Edge(it.Current());
            const int index = facesOfEdges.FindIndex(edge);
            if (index == 0 || BRep_Tool::Degenerated(edge)) {
                continue;
            }
            for (const auto& other : facesOfEdges(index)) {
                if (!other.IsSame(face) && !faces.Contains(other) && changed.Contains(other)
                    && ChFi3d::IsTangentFaces(edge, face, TopoDS::Face(other))) {
                    faces.Add(other);
                }
            }
        }
    }
}

// The plane of a plane face, its normal out of the material
bool outwardPlane(const TopoDS_Face& face, gp_Pln& plane, gp_Dir& normal)
{
    BRepAdaptor_Surface surface(face, Standard_False);
    if (surface.GetType() != GeomAbs_Plane) {
        return false;
    }
    plane = surface.Plane();
    normal = plane.Axis().Direction();
    if (face.Orientation() == TopAbs_REVERSED) {
        normal.Reverse();
    }
    return true;
}

/* Adds the changed faces of the base that lie in the plane of a straight concave edge's end face
 * (a plane at one of its vertices, normal to it), facing the other way, and meet one of the faces
 * across an edge. A concave round ends flat in that plane, and where it reaches past its faces
 * (rolled on over a tangent edge onto the next face, Case Base #47, ops#640) its flat end lands on
 * such a floor beside the face it reaches: Onshape's #47 lands 1.345 of it on one (z 3.075). The
 * material it adds lies on that floor; a recess it filled would still show on the recess's walls */
void addFloorsAtEnds(
    const TopoDS_Shape& base,
    const TopTools_IndexedMapOfShape& concave,
    const TopTools_IndexedMapOfShape& changed,
    TopTools_IndexedMapOfShape& faces
)
{
    TopTools_IndexedDataMapOfShapeListOfShape facesOfVertices;
    TopExp::MapShapesAndAncestors(base, TopAbs_VERTEX, TopAbs_FACE, facesOfVertices);
    TopTools_IndexedDataMapOfShapeListOfShape facesOfEdges;
    TopExp::MapShapesAndAncestors(base, TopAbs_EDGE, TopAbs_FACE, facesOfEdges);
    std::vector<std::pair<gp_Pln, gp_Dir>> ends;
    for (int i = 1; i <= concave.Extent(); ++i) {
        BRepAdaptor_Curve curve(TopoDS::Edge(concave(i)));
        if (curve.GetType() != GeomAbs_Line) {
            continue;
        }
        const gp_Dir along = curve.Line().Direction();
        for (TopExp_Explorer it(concave(i), TopAbs_VERTEX); it.More(); it.Next()) {
            const int index = facesOfVertices.FindIndex(it.Current());
            if (index == 0) {
                continue;
            }
            for (const auto& face : facesOfVertices(index)) {
                gp_Pln plane;
                gp_Dir normal;
                if (outwardPlane(TopoDS::Face(face), plane, normal)
                    && normal.IsParallel(along, Precision::Angular())) {
                    ends.emplace_back(plane, normal);
                }
            }
        }
    }
    if (ends.empty()) {
        return;
    }
    const int count = faces.Extent();
    for (int i = 1; i <= count; ++i) {
        const TopoDS_Face face = TopoDS::Face(faces(i));
        for (TopExp_Explorer it(face, TopAbs_EDGE); it.More(); it.Next()) {
            const int index = facesOfEdges.FindIndex(it.Current());
            if (index == 0) {
                continue;
            }
            for (const auto& other : facesOfEdges(index)) {
                gp_Pln plane;
                gp_Dir normal;
                if (other.IsSame(face) || faces.Contains(other) || !changed.Contains(other)
                    || !outwardPlane(TopoDS::Face(other), plane, normal)) {
                    continue;
                }
                for (const auto& [end, outward] : ends) {
                    if (normal.IsOpposite(outward, Precision::Angular())
                        && end.Distance(plane.Location()) <= Precision::Confusion()) {
                        faces.Add(other);
                        break;
                    }
                }
            }
        }
    }
}

Bnd_Box boundsOf(const TopoDS_Shape& shape)
{
    Bnd_Box bounds;
    BRepBndLib::Add(shape, bounds, false);
    return bounds;
}

bool holds(const Bnd_Box& outer, const Bnd_Box& inner)
{
    if (inner.IsVoid()) {
        return true;
    }
    double a[6];
    double b[6];
    outer.Get(a[0], a[1], a[2], a[3], a[4], a[5]);
    inner.Get(b[0], b[1], b[2], b[3], b[4], b[5]);
    return a[0] <= b[0] && a[1] <= b[1] && a[2] <= b[2] && b[3] <= a[3] && b[4] <= a[4]
        && b[5] <= a[5];
}

// Whether the piece reaches one of the edges. If the distance can't be computed, it counts as
// reaching it: the faces the piece lies on still decide
bool reachesAny(const TopoDS_Shape& piece, const TopTools_IndexedMapOfShape& edges)
{
    const Bnd_Box bounds = boundsOf(piece);
    for (int i = 1; i <= edges.Extent(); ++i) {
        const TopoDS_Edge& edge = TopoDS::Edge(edges(i));
        const double reach = edgeReach + BRep_Tool::Tolerance(edge);
        Bnd_Box around = boundsOf(edge);
        around.Enlarge(reach);
        if (around.IsOut(bounds)) {
            continue;
        }
        BRepExtrema_DistShapeShape distance(piece, edge);
        if (!distance.IsDone() || distance.Value() <= reach) {
            return true;
        }
    }
    return false;
}

// The solids of the shape whose bounds meet the box
TopoDS_Compound solidsMeeting(const TopoDS_Shape& shape, const Bnd_Box& box)
{
    BRep_Builder builder;
    TopoDS_Compound solids;
    builder.MakeCompound(solids);
    for (TopExp_Explorer it(shape, TopAbs_SOLID); it.More(); it.Next()) {
        if (!box.IsOut(boundsOf(it.Current()))) {
            builder.Add(solids, it.Current());
        }
    }
    return solids;
}

// The solids of the base that hold a dressed edge: OCCT changes no other
TopoDS_Compound dressedSolids(const TopoDS_Shape& base, const TopTools_IndexedMapOfShape& chain)
{
    BRep_Builder builder;
    TopoDS_Compound solids;
    builder.MakeCompound(solids);
    for (TopExp_Explorer it(base, TopAbs_SOLID); it.More(); it.Next()) {
        TopTools_IndexedMapOfShape edges;
        TopExp::MapShapes(it.Current(), TopAbs_EDGE, edges);
        for (int i = 1; i <= chain.Extent(); ++i) {
            if (edges.Contains(chain(i))) {
                builder.Add(solids, it.Current());
                break;
            }
        }
    }
    return solids;
}

// Sets up a non-destructive Boolean: one with the default would raise the shapes' tolerances in
// place
template<class Boolean>
bool runBoolean(Boolean& boolean, const TopoDS_Shape& object, const TopoDS_Shape& tool)
{
    TopTools_ListOfShape objects;
    TopTools_ListOfShape tools;
    objects.Append(object);
    tools.Append(tool);
    boolean.SetArguments(objects);
    boolean.SetTools(tools);
    boolean.SetNonDestructive(Standard_True);
    boolean.Build();
    return boolean.IsDone() && !boolean.HasErrors();
}

// The adaptive volume of a cut's pieces, or nothing where one of them is more than \a most: the
// Boolean failed silently (or the cut takes that much)
std::optional<double> volumeOfPieces(const TopoDS_Shape& pieces, double most)
{
    double sum = 0.0;
    for (TopExp_Explorer it(pieces, TopAbs_SOLID); it.More(); it.Next()) {
        const double piece = std::abs(MassProperties::volume(it.Current(), true));
        if (piece > most) {
            return std::nullopt;
        }
        sum += piece;
    }
    return sum;
}

// Where the cut of a result by its base handed back a piece of more than half of the result (a
// Boolean that failed silently, or a fill that large), whether the volumes show that the result
// adds nothing: V(result - base) = V(result) - V(base) + V(base - result). False where the cut is
// plausible, where the volumes can't be measured, and where they show material added: the pieces
// of the cut are then judged as they are.
// The cut the other way can fail as the first did, and hand back most of the base (ops#1471,
// F045): both are then made again with a fuzzy value. Where the volumes of all their pieces agree,
// \a again is that cut of the result by the base, whose pieces are to be judged instead
bool addsNothingByVolumes(
    const TopoDS_Shape& added,
    const TopoDS_Shape& object,
    const TopoDS_Shape& tool,
    std::unique_ptr<BRepAlgoAPI_Cut>& again
)
{
    // By the face counts first, which cost nothing: a cut that handed back the result holds its
    // faces, and what a dress-up really adds has a few. The volumes are integrated adaptively
    // (seconds to minutes on a free-form body) only for a piece that large
    TopTools_IndexedMapOfShape objectFaces;
    TopExp::MapShapes(object, TopAbs_FACE, objectFaces);
    bool suspect = false;
    for (TopExp_Explorer it(added, TopAbs_SOLID); it.More() && !suspect; it.Next()) {
        TopTools_IndexedMapOfShape faces;
        TopExp::MapShapes(it.Current(), TopAbs_FACE, faces);
        suspect = 2 * faces.Extent() > objectFaces.Extent();
    }
    if (!suspect) {
        return false;
    }
    const double whole = std::abs(MassProperties::volume(object, true));
    if (volumeOfPieces(added, whole / 2)) {
        return false;
    }
    BRepAlgoAPI_Cut cut;
    if (!runBoolean(cut, tool, object)) {
        return false;
    }
    const double before = std::abs(MassProperties::volume(tool, true));
    // The bound covers the adaptive integration of the whole solids (1e-6 of them) and of the
    // removed slivers (1e-3)
    if (const auto removed = volumeOfPieces(cut.Shape(), whole / 2)) {
        return std::abs(whole - before + *removed) <= 1e-6 * whole + 1e-3 * *removed;
    }
    for (const double fuzzy : {1e-5, 1e-4}) {
        BRepAlgoAPI_Cut back;
        back.SetFuzzyValue(fuzzy);
        auto forward = std::make_unique<BRepAlgoAPI_Cut>();
        forward->SetFuzzyValue(fuzzy);
        if (!runBoolean(back, tool, object) || !runBoolean(*forward, object, tool)) {
            continue;
        }
        const auto removed = volumeOfPieces(back.Shape(), whole / 2);
        const auto gained = volumeOfPieces(forward->Shape(), whole / 2);
        if (removed && gained && *removed + *gained > 0.0
            && std::abs(whole - before + *removed - *gained)
                <= 1e-6 * whole + 1e-3 * (*removed + *gained)) {
            again = std::move(forward);
            return false;
        }
    }
    return false;
}

// The images of a shape in a Boolean's result: none if it was deleted, the shape itself if it
// came through unchanged
void addImages(
    BRepAlgoAPI_BooleanOperation& boolean,
    const TopoDS_Shape& shape,
    TopTools_ListOfShape& images
)
{
    if (boolean.IsDeleted(shape)) {
        return;
    }
    const TopTools_ListOfShape& modified = boolean.Modified(shape);
    if (modified.IsEmpty()) {
        images.Append(shape);
    }
    for (const auto& image : modified) {
        images.Append(image);
    }
}

// What the dress-up changed, found before the Boolean
struct Prepared
{
    // The result's solids to check, and the base's solids they're compared with
    TopoDS_Compound checked;
    TopoDS_Compound against;
    // Where the result can have material the base didn't
    Bnd_Box region;
    TopTools_IndexedMapOfShape concave;
    // The base's faces the material a concave edge adds may lie on
    TopTools_IndexedMapOfShape allowed;
    // How far from its edges the dress-up reaches (reachOf()), or negative if unknown: the bound
    // for material on a face beside the strip's face (facesBeside())
    double reach = -1.0;
};

// Whether the result changed the base away from its edges (the gate), and where
std::optional<Prepared> prepare(
    const TopoDS_Compound& result,
    const TopoDS_Compound& before,
    const std::vector<TopoShape>& edges
)
{
    const auto chain = chainOf(before, edges);
    const TopoDS_Compound dressed = dressedSolids(before, chain);
    if (!TopoDS_Iterator(dressed).More()) {
        // None of the edges is a solid's: they are those of a shell or a face of the base beside
        // its solids (a compound of a solid and an open shell), which the check doesn't cover
        FC_WARN(
            "Dress-up result not checked for a filled recess: no solid of the base holds its edges"
        );
        return std::nullopt;
    }
    // The result's solids where the dressed ones were: OCCT keeps the others as they were
    Bnd_Box dressedBounds = boundsOf(dressed);
    dressedBounds.Enlarge(Precision::Confusion());
    const TopoDS_Compound images = solidsMeeting(result, dressedBounds);
    TopTools_IndexedDataMapOfShapeListOfShape facesAtVertices;
    TopExp::MapShapesAndAncestors(dressed, TopAbs_VERTEX, TopAbs_FACE, facesAtVertices);
    const Changes changes = changesOf(images, dressed, facesAt(facesAtVertices, chain));
    if (!changes.away) {
        return std::nullopt;
    }
    Prepared prepared;
    // A concave edge adds material in its corner, on the faces at it and on the changed ones
    // joining them smoothly
    prepared.concave = concaveEdges(dressed, chain);
    if (prepared.concave.Extent() > 0) {
        prepared.allowed = facesAt(facesAtVertices, prepared.concave);
        addSmoothNeighbours(dressed, changes.changed, prepared.allowed);
        addFloorsAtEnds(dressed, prepared.concave, changes.changed, prepared.allowed);
    }
    // Every recess the result fills has a changed face in the region, so the Boolean runs on what
    // lies there (PR 346 review, M1). Its sides keep clear of the faces in it. It holds the concave
    // edges too, so the material their dress-up adds still reaches them once cut down to it
    prepared.region = changes.region;
    for (int i = 1; i <= prepared.concave.Extent(); ++i) {
        BRepBndLib::Add(prepared.concave(i), prepared.region, false);
    }
    double x0 = 0.0;
    double y0 = 0.0;
    double z0 = 0.0;
    double x1 = 0.0;
    double y1 = 0.0;
    double z1 = 0.0;
    prepared.region.Get(x0, y0, z0, x1, y1, z1);
    prepared.region.Enlarge(regionMargin * std::min({x1 - x0, y1 - y0, z1 - z0}) + leastMargin);
    prepared.checked = solidsMeeting(images, prepared.region);
    prepared.against = solidsMeeting(before, prepared.region);
    if (!TopoDS_Iterator(prepared.checked).More()) {
        return std::nullopt;
    }
    return prepared;
}

// The farthest of the face's points from the shape: its vertices, and a grid of points on it
double farthestFrom(const TopoDS_Face& face, const TopoDS_Shape& shape)
{
    double farthest = 0.0;
    auto at = [&](const gp_Pnt& point) {
        BRepExtrema_DistShapeShape distance(BRepBuilderAPI_MakeVertex(point).Vertex(), shape);
        // A distance that can't be computed counts as out of reach
        farthest = std::max(
            farthest,
            distance.IsDone() ? distance.Value() : std::numeric_limits<double>::infinity()
        );
    };
    for (TopExp_Explorer it(face, TopAbs_VERTEX); it.More(); it.Next()) {
        at(BRep_Tool::Pnt(TopoDS::Vertex(it.Current())));
    }
    BRepAdaptor_Surface surface(face);
    BRepTopAdaptor_FClass2d classifier(face, Precision::Confusion());
    constexpr int samples = 5;
    for (int i = 0; i < samples; ++i) {
        for (int j = 0; j < samples; ++j) {
            const double u = surface.FirstUParameter()
                + (i + 0.5) / samples * (surface.LastUParameter() - surface.FirstUParameter());
            const double v = surface.FirstVParameter()
                + (j + 0.5) / samples * (surface.LastVParameter() - surface.FirstVParameter());
            if (classifier.Perform(gp_Pnt2d(u, v)) == TopAbs_IN) {
                at(surface.Value(u, v));
            }
        }
    }
    return farthest;
}

// The base faces that meet a face at a concave edge across a concave edge of that face's outer
// wire: Onshape clips a concave dress-up whose strip runs off its face by the surface of the face
// it reaches first, so the material it adds may lie on such a face (the native replica's Case
// Base #46: a ring's outer wall over a ledge, and the ledge's underside), within the dress-up's
// reach. A face beyond a convex edge (a well behind a ring) is not one: nothing is added there
TopTools_IndexedMapOfShape facesBeside(
    const TopoDS_Shape& base,
    const TopTools_IndexedMapOfShape& concave,
    const TopTools_IndexedMapOfShape& allowed
)
{
    TopTools_IndexedDataMapOfShapeListOfShape edgeFaces;
    TopExp::MapShapesAndAncestors(base, TopAbs_EDGE, TopAbs_FACE, edgeFaces);
    TopTools_IndexedMapOfShape beside;
    for (int i = 1; i <= concave.Extent(); ++i) {
        const auto* faces = edgeFaces.Seek(concave(i));
        if (!faces) {
            continue;
        }
        for (const auto& shape : *faces) {
            const TopoDS_Face& face = TopoDS::Face(shape);
            const TopoDS_Wire outer = BRepTools::OuterWire(face);
            for (TopExp_Explorer it(outer, TopAbs_EDGE); it.More(); it.Next()) {
                const TopoDS_Edge& edge = TopoDS::Edge(it.Current());
                const auto* across = edgeFaces.Seek(edge);
                if (!across || concave.Contains(edge) || BRep_Tool::IsClosed(edge, face)) {
                    continue;
                }
                for (const auto& wall : *across) {
                    if (wall.IsSame(face) || allowed.Contains(wall)
                        || ChFi3d::DefineConnectType(
                               edge,
                               face,
                               TopoDS::Face(wall),
                               std::sin(Precision::Angular()),
                               false
                           ) != ChFiDS_Concave) {
                        continue;
                    }
                    beside.Add(wall);
                }
            }
        }
    }
    return beside;
}

// The material the result has that the base didn't, and why it is wrong, or an empty string
std::string whatItAdds(const Prepared& prepared, const TopoShape& base, const std::vector<TopoShape>& edges)
{
    const auto& [checked, against, region, concave, allowed, reach] = prepared;
    // Both cut down to the region, unless it holds them whole. If that fails, the Boolean runs
    // on the whole solids
    TopoDS_Shape object = checked;
    TopoDS_Shape tool = against;
    std::unique_ptr<BRepAlgoAPI_Common> toolInRegion;
    if (!holds(region, boundsOf(checked)) || !holds(region, boundsOf(against))) {
        double x0 = 0.0;
        double y0 = 0.0;
        double z0 = 0.0;
        double x1 = 0.0;
        double y1 = 0.0;
        double z1 = 0.0;
        region.Get(x0, y0, z0, x1, y1, z1);
        const TopoDS_Shape box = BRepPrimAPI_MakeBox(gp_Pnt(x0, y0, z0), gp_Pnt(x1, y1, z1)).Shape();
        BRepAlgoAPI_Common objectInRegion;
        toolInRegion = std::make_unique<BRepAlgoAPI_Common>();
        if (runBoolean(objectInRegion, checked, box) && runBoolean(*toolInRegion, against, box)) {
            object = objectInRegion.Shape();
            tool = toolInRegion->Shape();
        }
        else {
            toolInRegion.reset();
        }
    }
    BRepAlgoAPI_Cut exact;
    if (!runBoolean(exact, object, tool)) {
        return "changes faces away from its edges in a way that can't be checked";
    }
    // OCCT's cut of a result and a base that agree almost everywhere can fail silently and hand
    // back the result itself (Case Base #103 on the replica: 1.8e5 mm3 "added" by a round that
    // removes 14.4). Where a piece is more than half of the result, the volumes decide whether
    // the result adds anything
    std::unique_ptr<BRepAlgoAPI_Cut> again;
    if (addsNothingByVolumes(exact.Shape(), object, tool, again)) {
        return {};
    }
    BRepAlgoAPI_Cut& cut = again ? *again : exact;
    // A concave edge adds material in its corner, on the allowed faces: a piece of it that lies on
    // any other face of the base fills what that face bounded, and so does one that doesn't reach a
    // concave edge, whatever faces it lies on (a smooth recess whose faces the growth allowed, PR 346
    // round 3; a repaired result, all of whose faces changed)
    TopTools_IndexedMapOfShape walls;
    // Each wall image's base faces
    TopTools_IndexedDataMapOfShapeListOfShape wallOf;
    TopTools_IndexedMapOfShape beside;
    TopoDS_Compound concaveEdges;
    if (concave.Extent() > 0 && reach > 0) {
        beside = facesBeside(against, concave, allowed);
        BRep_Builder builder;
        builder.MakeCompound(concaveEdges);
        for (int i = 1; i <= concave.Extent(); ++i) {
            builder.Add(concaveEdges, concave(i));
        }
    }
    if (concave.Extent() > 0) {
        TopTools_IndexedMapOfShape baseFaces;
        TopExp::MapShapes(against, TopAbs_FACE, baseFaces);
        for (int i = 1; i <= baseFaces.Extent(); ++i) {
            const TopoDS_Shape& face = baseFaces(i);
            if (allowed.Contains(face)) {
                continue;
            }
            TopTools_ListOfShape parts;
            if (toolInRegion) {
                addImages(*toolInRegion, face, parts);
            }
            else {
                parts.Append(face);
            }
            TopTools_ListOfShape images;
            for (const auto& part : parts) {
                addImages(cut, part, images);
            }
            for (const auto& image : images) {
                walls.Add(image);
                if (!wallOf.Contains(image)) {
                    wallOf.Add(image, TopTools_ListOfShape());
                }
                wallOf.ChangeFromKey(image).Append(face);
            }
        }
    }
    for (TopExp_Explorer it(cut.Shape(), TopAbs_SOLID); it.More(); it.Next()) {
        const TopoDS_Shape& piece = it.Current();
        if (std::abs(MassProperties::volume(piece))
            <= leastThickness * MassProperties::area(piece)) {
            continue;
        }
        bool wrong = concave.Extent() == 0 || !reachesAny(piece, concave);
        // A piece on a face beside a face at a concave edge (facesBeside), within the dress-up's
        // reach of the concave edges, is the dress-up clipped there. A recess filled whole
        // reaches past it (a blind pocket deeper than the reach, an undercut wider than it); one
        // filled whole within the reach would pass (debt: the reach is the check's only bound)
        auto clippedBy = [&](const TopoDS_Shape& onWall) {
            const auto* sources = wallOf.Seek(onWall);
            if (!sources || sources->IsEmpty()) {
                return false;
            }
            for (const auto& source : *sources) {
                if (!beside.Contains(source)) {
                    return false;
                }
            }
            return farthestFrom(TopoDS::Face(onWall), concaveEdges) <= reach;
        };
        for (TopExp_Explorer face(piece, TopAbs_FACE); !wrong && face.More(); face.Next()) {
            wrong = walls.Contains(face.Current()) && !clippedBy(face.Current());
        }
        if (wrong) {
            return "fills a recess of the base next to " + nearestEdge(base, edges, piece)
                + ": its new face covers the recess's opening";
        }
    }
    return {};
}

// How near a face of the result, beyond the face's tolerance, a point of the base out of the
// dress-up's reach must lie (lostMaterial())
constexpr double boundaryGap = 1e-4;
// The points per edge where its faces' angle is taken, and per direction of a face's parameters
// where it is sampled
constexpr int bendSamples = 4;
constexpr int faceSamples = 3;
// Below it, cos(a / 2) leaves the reach unknown: the chain holds nearly a knife's edge
constexpr double leastHalfCosine = 0.01;

// The face's outward normal at the edge's parameter, or a null vector where it has none
gp_Vec normalAt(const TopoDS_Edge& edge, const TopoDS_Face& face, double parameter)
{
    const gp_Pnt2d uv = BRepAdaptor_Curve2d(edge, face).Value(parameter);
    gp_Pnt point;
    gp_Vec du;
    gp_Vec dv;
    BRepAdaptor_Surface(face).D1(uv.X(), uv.Y(), point, du, dv);
    gp_Vec normal = du.Crossed(dv);
    if (normal.Magnitude() <= gp::Resolution()) {
        return {};
    }
    if (face.Orientation() == TopAbs_REVERSED) {
        normal.Reverse();
    }
    return normal;
}

// How far from its chain a dress-up of the size changes the base (lostMaterial()), or a negative
// value if that can't be bounded
double reachOf(const TopoDS_Shape& base, const TopTools_IndexedMapOfShape& chain, double size)
{
    TopTools_IndexedDataMapOfShapeListOfShape facesOfEdges;
    TopExp::MapShapesAndAncestors(base, TopAbs_EDGE, TopAbs_FACE, facesOfEdges);
    double largest = 0.0;
    double tolerance = 0.0;
    for (int i = 1; i <= chain.Extent(); ++i) {
        const TopoDS_Edge& edge = TopoDS::Edge(chain(i));
        const int index = facesOfEdges.FindIndex(edge);
        if (index == 0 || BRep_Tool::Degenerated(edge)) {
            return -1.0;
        }
        TopTools_IndexedMapOfShape faces;
        for (const auto& face : facesOfEdges(index)) {
            faces.Add(face);
        }
        tolerance = std::max(tolerance, BRep_Tool::Tolerance(edge));
        // A seam: its face is smooth across it
        if (faces.Extent() == 1 && BRep_Tool::IsClosed(edge, TopoDS::Face(faces(1)))) {
            continue;
        }
        if (faces.Extent() != 2) {
            return -1.0;
        }
        double first = 0.0;
        double last = 0.0;
        BRep_Tool::Range(edge, first, last);
        for (int k = 0; k <= bendSamples; ++k) {
            const double parameter = first + (last - first) * k / bendSamples;
            const gp_Vec one = normalAt(edge, TopoDS::Face(faces(1)), parameter);
            const gp_Vec other = normalAt(edge, TopoDS::Face(faces(2)), parameter);
            if (one.Magnitude() <= gp::Resolution() || other.Magnitude() <= gp::Resolution()) {
                return -1.0;
            }
            largest = std::max(largest, one.Angle(other));
        }
    }
    const double halfCosine = std::cos(largest / 2);
    if (halfCosine < leastHalfCosine) {
        return -1.0;
    }
    return size * (1.0 + 1.0 / halfCosine) + tolerance;
}

// Where every chain edge lies between two planes, the band's far side: within the size times
// max(1, tan(a / 2)) of its edge (a fillet's tangent line, a chamfer's distance along a face),
// with a margin for the corners' blends (ops#612). A negative value elsewhere, or where the
// reach is unknown
double bandOf(const TopoDS_Shape& base, const TopTools_IndexedMapOfShape& chain, double size)
{
    // Room for a corner's blend or setback beyond the strips
    constexpr double cornerMargin = 1.1;
    TopTools_IndexedDataMapOfShapeListOfShape facesOfEdges;
    TopExp::MapShapesAndAncestors(base, TopAbs_EDGE, TopAbs_FACE, facesOfEdges);
    double largest = 0.0;
    double tolerance = 0.0;
    for (int i = 1; i <= chain.Extent(); ++i) {
        const TopoDS_Edge& edge = TopoDS::Edge(chain(i));
        const int index = facesOfEdges.FindIndex(edge);
        if (index == 0 || BRep_Tool::Degenerated(edge)) {
            return -1.0;
        }
        TopTools_IndexedMapOfShape faces;
        for (const auto& face : facesOfEdges(index)) {
            faces.Add(face);
        }
        if (faces.Extent() != 2) {
            return -1.0;
        }
        for (int k = 1; k <= 2; ++k) {
            if (BRepAdaptor_Surface(TopoDS::Face(faces(k)), false).GetType() != GeomAbs_Plane) {
                return -1.0;
            }
        }
        double first = 0.0;
        double last = 0.0;
        BRep_Tool::Range(edge, first, last);
        // Planes: one oriented normal each
        const gp_Vec one = normalAt(edge, TopoDS::Face(faces(1)), (first + last) / 2);
        const gp_Vec other = normalAt(edge, TopoDS::Face(faces(2)), (first + last) / 2);
        if (one.Magnitude() <= gp::Resolution() || other.Magnitude() <= gp::Resolution()) {
            return -1.0;
        }
        largest = std::max(largest, one.Angle(other));
        tolerance = std::max(tolerance, BRep_Tool::Tolerance(edge));
    }
    const double halfCosine = std::cos(largest / 2);
    if (halfCosine < leastHalfCosine) {
        return -1.0;
    }
    return cornerMargin * size * std::max(1.0, std::tan(largest / 2)) + tolerance;
}

// Points inside the face, on a grid of its parameters
std::vector<gp_Pnt> samplesOf(const TopoDS_Face& face)
{
    double u0 = 0.0;
    double u1 = 0.0;
    double v0 = 0.0;
    double v1 = 0.0;
    BRepTools::UVBounds(face, u0, u1, v0, v1);
    const BRepAdaptor_Surface surface(face);
    BRepTopAdaptor_FClass2d inside(face, Precision::PConfusion());
    std::vector<gp_Pnt> points;
    for (int i = 0; i < faceSamples; ++i) {
        for (int j = 0; j < faceSamples; ++j) {
            const double u = u0 + (u1 - u0) * (i + 0.5) / faceSamples;
            const double v = v0 + (v1 - v0) * (j + 0.5) / faceSamples;
            if (inside.Perform(gp_Pnt2d(u, v)) == TopAbs_IN) {
                points.push_back(surface.Value(u, v));
            }
        }
    }
    return points;
}

// The faces of the shape, each with its bounds enlarged by how near a point must lie to it
std::vector<std::pair<TopoDS_Face, Bnd_Box>> boundedFaces(const TopoDS_Shape& shape)
{
    std::vector<std::pair<TopoDS_Face, Bnd_Box>> faces;
    for (TopExp_Explorer it(shape, TopAbs_FACE); it.More(); it.Next()) {
        const TopoDS_Face& face = TopoDS::Face(it.Current());
        Bnd_Box bounds = boundsOf(face);
        bounds.Enlarge(boundaryGap + BRep_Tool::Tolerance(face));
        faces.emplace_back(face, bounds);
    }
    return faces;
}

// Whether the point lies on one of the faces. If a distance can't be computed, it counts as
// lying there: the check passes
bool liesOnAny(const gp_Pnt& point, const std::vector<std::pair<TopoDS_Face, Bnd_Box>>& faces)
{
    const TopoDS_Vertex vertex = BRepBuilderAPI_MakeVertex(point);
    for (const auto& [face, bounds] : faces) {
        if (bounds.IsOut(point)) {
            continue;
        }
        BRepExtrema_DistShapeShape distance(vertex, face);
        if (!distance.IsDone() || distance.Value() <= boundaryGap + BRep_Tool::Tolerance(face)) {
            return true;
        }
    }
    return false;
}

// The surfaces a round of constant radius along lines and circles between planes and cylinders,
// and the faces it ends on, are made of (bridgedRecess())
bool isAnalytic(GeomAbs_SurfaceType type)
{
    return type == GeomAbs_Plane || type == GeomAbs_Cylinder || type == GeomAbs_Cone
        || type == GeomAbs_Sphere || type == GeomAbs_Torus;
}

// Whether OCCT builds the chain's round from analytic surfaces: each edge a line or a circle
// between a plane and a plane or a cylinder, and the edges meeting only tangentially (no corner).
// The arcs too small for the radius, whose round is a B-spline, go to smallArcs
bool roundsAnalytically(
    const TopoDS_Shape& base,
    const TopTools_IndexedMapOfShape& chain,
    double radius,
    TopTools_IndexedMapOfShape& smallArcs
)
{
    TopTools_IndexedDataMapOfShapeListOfShape facesOfEdges;
    TopExp::MapShapesAndAncestors(base, TopAbs_EDGE, TopAbs_FACE, facesOfEdges);
    for (int i = 1; i <= chain.Extent(); ++i) {
        const TopoDS_Edge& edge = TopoDS::Edge(chain(i));
        const int index = facesOfEdges.FindIndex(edge);
        if (index == 0 || BRep_Tool::Degenerated(edge)) {
            return false;
        }
        const GeomAbs_CurveType curve = BRepAdaptor_Curve(edge).GetType();
        if (curve != GeomAbs_Line && curve != GeomAbs_Circle) {
            return false;
        }
        TopTools_IndexedMapOfShape faces;
        for (const auto& face : facesOfEdges(index)) {
            faces.Add(face);
        }
        if (faces.Extent() != 2) {
            return false;
        }
        int planes = 0;
        for (int k = 1; k <= 2; ++k) {
            const GeomAbs_SurfaceType type = BRepAdaptor_Surface(TopoDS::Face(faces(k))).GetType();
            if (type != GeomAbs_Plane && type != GeomAbs_Cylinder) {
                return false;
            }
            planes += type == GeomAbs_Plane ? 1 : 0;
        }
        if (planes == 0) {
            return false;
        }
        // An arc smaller than the radius, where the ball rolls on the side of the wall's axis
        // (above a convex arc, as a rim's small rounded corner, or below a concave one), has no
        // torus: the ball's centre circle would have a negative radius. OCCT's round there is a
        // B-spline, and right (ops#968): bridgedRecess() excuses the faces over it. An arc equal to
        // the radius gives a sphere.
        if (curve == GeomAbs_Circle) {
            const BRepAdaptor_Curve arc(edge);
            const gp_Circ circle = arc.Circle();
            if (circle.Radius() < radius - Precision::Confusion()) {
                const double middle = (arc.FirstParameter() + arc.LastParameter()) / 2.0;
                const gp_Vec radial(circle.Location(), arc.Value(middle));
                const bool convex = ChFi3d::DefineConnectType(
                                        edge,
                                        TopoDS::Face(faces(1)),
                                        TopoDS::Face(faces(2)),
                                        std::sin(Precision::Angular()),
                                        false
                                    )
                    == ChFiDS_Convex;
                for (int k = 1; k <= 2; ++k) {
                    const TopoDS_Face& face = TopoDS::Face(faces(k));
                    if (BRepAdaptor_Surface(face).GetType() != GeomAbs_Cylinder) {
                        continue;
                    }
                    // The ball lies inside a convex edge's solid, outside a concave one's
                    const gp_Vec normal = normalAt(edge, face, middle);
                    if (normal.Magnitude() <= gp::Resolution()) {
                        return false;
                    }
                    if ((convex ? -1.0 : 1.0) * normal.Dot(radial) < 0.0) {
                        smallArcs.Add(edge);
                    }
                }
            }
        }
        // A band running on across a smooth edge onto the next face (a floor ending in a round)
        // leaves OCCT's analytic cases: its round there is a B-spline, and right. A smooth edge
        // to a face of a chain edge that meets this one at a vertex (a rim's wall and its rounded
        // corner, the next edge of the loop) is no such edge: the band runs on along the chain
        // there, not off it (ops#932). A face of a chain edge elsewhere doesn't count (review
        // pri931-r3, SplitRoundSelection: the band runs off onto a round another pick borders).
        TopTools_IndexedMapOfShape alongFaces;
        for (int j = 1; j <= chain.Extent(); ++j) {
            const TopoDS_Edge& other = TopoDS::Edge(chain(j));
            const int at = facesOfEdges.FindIndex(other);
            if (j == i || at == 0) {
                continue;
            }
            bool meets = false;
            for (TopExp_Explorer a(edge, TopAbs_VERTEX); a.More() && !meets; a.Next()) {
                for (TopExp_Explorer b(other, TopAbs_VERTEX); b.More() && !meets; b.Next()) {
                    meets = a.Current().IsSame(b.Current());
                }
            }
            if (meets) {
                for (const auto& face : facesOfEdges(at)) {
                    alongFaces.Add(face);
                }
            }
        }
        for (int k = 1; k <= 2; ++k) {
            const TopoDS_Face& face = TopoDS::Face(faces(k));
            for (TopExp_Explorer it(face, TopAbs_EDGE); it.More(); it.Next()) {
                const TopoDS_Edge& next = TopoDS::Edge(it.Current());
                const int at = facesOfEdges.FindIndex(next);
                if (at == 0 || chain.Contains(next) || BRep_Tool::Degenerated(next)) {
                    continue;
                }
                for (const auto& other : facesOfEdges(at)) {
                    if (!other.IsSame(face) && !alongFaces.Contains(other)
                        && ChFi3d::IsTangentFaces(next, face, TopoDS::Face(other))) {
                        return false;
                    }
                }
            }
        }
        for (TopExp_Explorer it(edge, TopAbs_VERTEX); it.More(); it.Next()) {
            const TopoDS_Vertex& vertex = TopoDS::Vertex(it.Current());
            const gp_Vec tangent = tangentAt(edge, vertex);
            for (int j = 1; j <= chain.Extent(); ++j) {
                const TopoDS_Edge& other = TopoDS::Edge(chain(j));
                if (j == i
                    || (!TopExp::FirstVertex(other).IsSame(vertex)
                        && !TopExp::LastVertex(other).IsSame(vertex))) {
                    continue;
                }
                const gp_Vec along = tangentAt(other, vertex);
                if (tangent.Magnitude() <= gp::Resolution() || along.Magnitude() <= gp::Resolution()
                    || !tangent.IsParallel(along, chainAngle)) {
                    return false;
                }
            }
        }
    }
    return true;
}

// The face at the chain whose hole or pocket the piece bridges, by its name in the base: the one
// with an inner wire nearest to it, else the face nearest to it
std::string recessFace(
    const TopoShape& base,
    const TopTools_IndexedMapOfShape& chain,
    const TopoDS_Shape& piece
)
{
    TopTools_IndexedDataMapOfShapeListOfShape facesOfEdges;
    TopExp::MapShapesAndAncestors(base.getShape(), TopAbs_EDGE, TopAbs_FACE, facesOfEdges);
    TopTools_IndexedMapOfShape faces;
    for (int i = 1; i <= chain.Extent(); ++i) {
        const int index = facesOfEdges.FindIndex(chain(i));
        if (index != 0) {
            for (const auto& face : facesOfEdges(index)) {
                faces.Add(face);
            }
        }
    }
    TopoDS_Shape nearest;
    double least = 0.0;
    bool byWire = false;
    for (int i = 1; i <= faces.Extent(); ++i) {
        const TopoDS_Face& face = TopoDS::Face(faces(i));
        const TopoDS_Wire outer = BRepTools::OuterWire(face);
        for (TopExp_Explorer it(face, TopAbs_WIRE); it.More(); it.Next()) {
            const bool inner = !it.Current().IsSame(outer);
            if (byWire && !inner) {
                continue;
            }
            BRepExtrema_DistShapeShape distance(piece, inner ? it.Current() : face);
            if (!distance.IsDone()) {
                continue;
            }
            if (inner && !byWire) {
                byWire = true;
                nearest.Nullify();
            }
            if (nearest.IsNull() || distance.Value() < least) {
                nearest = face;
                least = distance.Value();
            }
        }
    }
    const int index = nearest.IsNull() ? 0 : base.findShape(nearest);
    return index == 0 ? std::string("a face next to its edges")
                      : TopoShape::shapeName(TopAbs_FACE) + std::to_string(index);
}

}  // namespace

bool checkDressUp(TopoShape& shape, const TopoShape& base, LooseParts looseParts)
{
    if (!checkResult(shape, base)) {
        return false;
    }
    // After the repair, which may close a shell that closesUp() would not count
    if (const char* why = droppedShell(shape.getShape(), base.getShape())) {
        FC_WARN("Dress-up result that " << why);
        return false;
    }
    return looseParts == LooseParts::drop || keepLooseParts(shape, base);
}

std::string filledPocket(
    const TopoShape& shape,
    const TopoShape& base,
    const std::vector<TopoShape>& edges,
    double size
)
{
    const TopoDS_Compound result = solidsIn(shape.getShape());
    const TopoDS_Compound before = solidsIn(base.getShape());
    if (edges.empty() || !TopoDS_Iterator(result).More() || !TopoDS_Iterator(before).More()) {
        return {};
    }
    // If the analysis before the Boolean throws, the check is skipped with a warning: it decides
    // only whether the Boolean runs (PR 346 review, L1)
    std::optional<Prepared> prepared;
    try {
        prepared = prepare(result, before, edges);
    }
    catch (const Standard_Failure& e) {
        FC_WARN("Dress-up result not checked for a filled recess: " << e.GetMessageString());
        return {};
    }
    if (!prepared) {
        return {};
    }
    if (size > 0) {
        try {
            prepared->reach = reachOf(before, chainOf(before, edges), size);
        }
        catch (const Standard_Failure&) {
            prepared->reach = -1.0;
        }
    }
    std::string why;
    try {
        FC_LOG("Dress-up result that changes faces away from its edges: checking what it adds");
        why = whatItAdds(*prepared, base, edges);
    }
    catch (const Standard_Failure&) {
        why = "changes faces away from its edges in a way that can't be checked";
    }
    if (why.empty()) {
        return {};
    }
    // A Boolean with an invalid base finds material that isn't there (the fin cube's inner face,
    // ops#12): such a base's defects pass on, as in checkDressUp(). Checked only for a result
    // that would fail: on a large base it costs more than the Boolean in the region
    try {
        if (!BRepCheck_Analyzer(prepared->against).IsValid()) {
            return {};
        }
    }
    catch (const Standard_Failure& e) {
        FC_WARN("Dress-up result not checked for a filled recess: " << e.GetMessageString());
        return {};
    }
    return why;
}

std::string lostMaterial(
    const TopoShape& shape,
    const TopoShape& base,
    const std::vector<TopoShape>& edges,
    double size
)
{
    const TopoDS_Compound result = solidsIn(shape.getShape());
    const TopoDS_Compound before = solidsIn(base.getShape());
    if (edges.empty() || !(size > 0.0) || !TopoDS_Iterator(result).More()
        || !TopoDS_Iterator(before).More()) {
        return {};
    }
    // As filledPocket() does: if the analysis throws, the check is skipped with a warning
    try {
        const auto chain = chainOf(before, edges);
        const TopoDS_Compound dressed = dressedSolids(before, chain);
        if (!TopoDS_Iterator(dressed).More()) {
            return {};
        }
        // The gate: only a result that changed a face away from its edges can have lost a part
        Bnd_Box dressedBounds = boundsOf(dressed);
        dressedBounds.Enlarge(Precision::Confusion());
        const TopoDS_Compound images = solidsMeeting(result, dressedBounds);
        TopTools_IndexedDataMapOfShapeListOfShape facesAtVertices;
        TopExp::MapShapesAndAncestors(dressed, TopAbs_VERTEX, TopAbs_FACE, facesAtVertices);
        const Changes changes = changesOf(images, dressed, facesAt(facesAtVertices, chain));
        if (!changes.away) {
            return {};
        }
        double reach = reachOf(dressed, chain, size);
        if (reach < 0.0) {
            FC_LOG("Dress-up result not checked for a lost part of the base: its reach is unknown");
            return {};
        }
        // Between planes the band's far side is known: a part dropped within the reach shows
        // (ops#612)
        const double band = bandOf(dressed, chain, size);
        if (band >= 0.0) {
            reach = std::min(reach, band);
        }
        BRep_Builder builder;
        TopoDS_Compound chainEdges;
        builder.MakeCompound(chainEdges);
        for (int i = 1; i <= chain.Extent(); ++i) {
            builder.Add(chainEdges, chain(i));
        }
        const auto resultFaces = boundedFaces(images);
        for (int i = 1; i <= changes.changed.Extent(); ++i) {
            const TopoDS_Face& face = TopoDS::Face(changes.changed(i));
            for (const gp_Pnt& point : samplesOf(face)) {
                const TopoDS_Vertex vertex = BRepBuilderAPI_MakeVertex(point);
                BRepExtrema_DistShapeShape distance(vertex, chainEdges);
                if (!distance.IsDone() || distance.Value() <= reach
                    || liesOnAny(point, resultFaces)) {
                    continue;
                }
                // A base that isn't valid passes its defects on, as in filledPocket(): the
                // repair drops a fin inside a solid, or a void outside it. Checked only for a
                // result that would fail
                if (!BRepCheck_Analyzer(dressed).IsValid()) {
                    return {};
                }
                const int index = base.findShape(face);
                const std::string name = index == 0
                    ? std::string("a face")
                    : TopoShape::shapeName(TopAbs_FACE) + std::to_string(index);
                return "drops a part of the base: " + name + " is gone far from "
                    + nearestEdge(base, edges, vertex) + ", beyond the band's reach";
            }
        }
    }
    catch (const Standard_Failure& e) {
        FC_WARN(
            "Dress-up result not checked for a lost part of the base: " << e.GetMessageString()
        );
    }
    return {};
}

double distanceAngleReach(
    const TopoShape& base,
    const std::vector<TopoShape>& edges,
    double size,
    double angle
)
{
    // Below it, the other face's distance is unknown: opening + angle is nearly pi
    constexpr double leastSine = 0.01;
    const TopoDS_Compound before = solidsIn(base.getShape());
    if (edges.empty() || !(size > 0.0) || !(angle > 0.0) || !(angle < std::numbers::pi)
        || !TopoDS_Iterator(before).More()) {
        return -1.0;
    }
    try {
        const auto chain = chainOf(before, edges);
        if (chain.Extent() == 0) {
            return -1.0;
        }
        TopTools_IndexedDataMapOfShapeListOfShape facesOfEdges;
        TopExp::MapShapesAndAncestors(before, TopAbs_EDGE, TopAbs_FACE, facesOfEdges);
        double reach = size;
        for (int i = 1; i <= chain.Extent(); ++i) {
            const TopoDS_Edge& edge = TopoDS::Edge(chain(i));
            const int index = facesOfEdges.FindIndex(edge);
            if (index == 0 || BRep_Tool::Degenerated(edge)) {
                return -1.0;
            }
            TopTools_IndexedMapOfShape faces;
            for (const auto& face : facesOfEdges(index)) {
                faces.Add(face);
            }
            if (faces.Extent() == 1 && BRep_Tool::IsClosed(edge, TopoDS::Face(faces(1)))) {
                continue;
            }
            if (faces.Extent() != 2) {
                return -1.0;
            }
            double first = 0.0;
            double last = 0.0;
            BRep_Tool::Range(edge, first, last);
            for (int k = 0; k <= bendSamples; ++k) {
                const double parameter = first + (last - first) * k / bendSamples;
                const gp_Vec one = normalAt(edge, TopoDS::Face(faces(1)), parameter);
                const gp_Vec other = normalAt(edge, TopoDS::Face(faces(2)), parameter);
                if (one.Magnitude() <= gp::Resolution() || other.Magnitude() <= gp::Resolution()) {
                    return -1.0;
                }
                // Convex or concave isn't told here: the smaller sine, the farther reach
                const double a = one.Angle(other);
                const double sine = std::min(
                    std::abs(std::sin(a - angle)),
                    std::abs(std::sin(a + angle))
                );
                if (sine < leastSine) {
                    return -1.0;
                }
                reach = std::max(reach, size * std::sin(angle) / sine);
            }
        }
        return reach;
    }
    catch (const Standard_Failure&) {
        return -1.0;
    }
}

std::string bridgedRecess(
    const TopoShape& shape,
    const TopoShape& base,
    const std::vector<TopoShape>& edges,
    double radius,
    double leastRadius,
    const std::vector<double>& edgeRadii
)
{
    const TopoDS_Compound result = solidsIn(shape.getShape());
    const TopoDS_Compound before = solidsIn(base.getShape());
    if (!(radius > 0.0) || edges.empty() || !TopoDS_Iterator(result).More()
        || !TopoDS_Iterator(before).More()) {
        return {};
    }
    // As filledPocket() does: if the analysis throws, the check is skipped with a warning
    try {
        const auto chain = chainOf(before, edges);
        TopTools_IndexedMapOfShape smallArcs;
        if (chain.Extent() == 0
            || !roundsAnalytically(
                before, chain, leastRadius < 0.0 ? radius : leastRadius, smallArcs
            )) {
            return {};
        }
        // OCCT's bridge lies in the band, within the round's reach of its edges (lostMaterial())
        const double reach = reachOf(before, chain, radius);
        if (reach < 0.0) {
            return {};
        }
        BRep_Builder builder;
        TopoDS_Compound chainEdges;
        builder.MakeCompound(chainEdges);
        for (int i = 1; i <= chain.Extent(); ++i) {
            builder.Add(chainEdges, chain(i));
        }
        const auto inReach = [&](const TopoDS_Shape& face) {
            BRepExtrema_DistShapeShape distance(face, chainEdges);
            return !distance.IsDone() || distance.Value() <= reach;
        };
        // OCCT's round over an arc too small for it is a B-spline, and right (ops#968). At a corner
        // of angle theta between the chain's neighbouring edges, which meet the arc tangentially
        // (roundsAnalytically()), theta is pi less the arc's turn. The round's far vertex lies where
        // the faces' lines offset by R meet, sqrt(((R - r) / tan(theta / 2))^2 + R^2) from the arc,
        // with r the arc's radius and R its own edge's radius. A face is that round only if all its
        // vertices lie within one arc's own bound: never the whole fillet's reach, which a larger
        // radius or a sharper edge elsewhere widens (review pr516-r4, T1 and T2). The pieces of one
        // arc split by a vertex are one corner
        std::vector<double> chainRadii(chain.Extent() + 1, -1.0);
        for (int i = 1; i <= chain.Extent(); ++i) {
            for (size_t k = 0; k < edges.size(); ++k) {
                if (edges[k].isNull() || !edges[k].getShape().IsSame(chain(i))) {
                    continue;
                }
                const double own = edgeRadii.size() == edges.size() ? edgeRadii[k] : radius;
                chainRadii[i] = chainRadii[i] < 0.0 ? own : std::min(chainRadii[i], own);
            }
        }
        // An edge OCCT carries the round on along takes the radius of the picked edge it continues
        // (the smallest, if several: a smaller bound only refuses)
        for (bool changed = true; changed;) {
            changed = false;
            for (int i = 1; i <= chain.Extent(); ++i) {
                for (int j = 1; j <= chain.Extent(); ++j) {
                    if (chainRadii[j] < 0.0 || (chainRadii[i] >= 0.0 && chainRadii[i] <= chainRadii[j])) {
                        continue;
                    }
                    bool meets = false;
                    for (TopExp_Explorer a(chain(i), TopAbs_VERTEX); a.More() && !meets; a.Next()) {
                        for (TopExp_Explorer b(chain(j), TopAbs_VERTEX); b.More() && !meets; b.Next()) {
                            meets = a.Current().IsSame(b.Current());
                        }
                    }
                    if (meets) {
                        chainRadii[i] = chainRadii[j];
                        changed = true;
                    }
                }
            }
        }
        struct Corner
        {
            gp_Circ circle;
            double turn = 0.0;
            double radius = -1.0;
            double tolerance = 0.0;
            TopoDS_Compound arcs;
            double bound = -1.0;
        };
        std::vector<Corner> corners;
        // Below this corner angle the offset lines meet too far out to bound anything
        constexpr double leastCorner = 10.0 * std::numbers::pi / 180.0;
        for (int i = 1; i <= smallArcs.Extent(); ++i) {
            const TopoDS_Edge& arc = TopoDS::Edge(smallArcs(i));
            const BRepAdaptor_Curve curve(arc);
            const gp_Circ circle = curve.Circle();
            const int at = chain.FindIndex(arc);
            const double own = at != 0 && chainRadii[at] >= 0.0
                ? chainRadii[at]
                : (leastRadius < 0.0 ? radius : leastRadius);
            const double tolerance = BRep_Tool::Tolerance(arc) + Precision::Confusion();
            auto corner = std::find_if(corners.begin(), corners.end(), [&](const Corner& c) {
                return c.circle.Location().Distance(circle.Location()) <= tolerance + c.tolerance
                    && std::abs(c.circle.Radius() - circle.Radius()) <= tolerance + c.tolerance
                    && c.circle.Axis().IsParallel(circle.Axis(), Precision::Angular());
            });
            if (corner == corners.end()) {
                corners.emplace_back();
                corner = std::prev(corners.end());
                corner->circle = circle;
                builder.MakeCompound(corner->arcs);
            }
            corner->turn += std::abs(curve.LastParameter() - curve.FirstParameter());
            corner->radius = corner->radius < 0.0 ? own : std::min(corner->radius, own);
            corner->tolerance = std::max(corner->tolerance, tolerance);
            builder.Add(corner->arcs, arc);
        }
        for (auto& corner : corners) {
            const double theta = std::numbers::pi - corner.turn;
            const double r = corner.circle.Radius();
            const double R = corner.radius;
            if (theta >= leastCorner && R > r) {
                const double along = (R - r) / std::tan(theta / 2.0);
                corner.bound = std::sqrt(along * along + R * R);
            }
        }
        const auto overSmallArc = [&](const TopoDS_Shape& face) {
            for (const auto& corner : corners) {
                if (corner.bound < 0.0) {
                    continue;
                }
                bool within = true;
                for (TopExp_Explorer it(face, TopAbs_VERTEX); it.More() && within; it.Next()) {
                    const TopoDS_Vertex& vertex = TopoDS::Vertex(it.Current());
                    BRepExtrema_DistShapeShape distance(vertex, corner.arcs);
                    within = distance.IsDone()
                        && distance.Value() <= corner.bound * (1.0 + 1e-6) + corner.tolerance
                                + BRep_Tool::Tolerance(vertex);
                }
                if (within) {
                    return true;
                }
            }
            return false;
        };
        // A face of the base that isn't analytic there can't be told from the bridge once a repair
        // has copied the geometry (PR review r1, T1): the check doesn't run
        std::unordered_set<const Geom_Surface*> baseSurfaces;
        for (TopExp_Explorer it(before, TopAbs_FACE); it.More(); it.Next()) {
            baseSurfaces.insert(surfaceOf(it.Current()));
            if (!isAnalytic(BRepAdaptor_Surface(TopoDS::Face(it.Current())).GetType())
                && inReach(it.Current())) {
                return {};
            }
        }
        for (TopExp_Explorer it(result, TopAbs_FACE); it.More(); it.Next()) {
            const TopoDS_Face& face = TopoDS::Face(it.Current());
            if (baseSurfaces.count(surfaceOf(face)) != 0
                || isAnalytic(BRepAdaptor_Surface(face).GetType()) || !inReach(face)
                || overSmallArc(face)) {
                continue;
            }
            return "'s band crosses a hole or pocket on " + recessFace(base, chain, face)
                + "; a round that rolls through it is not built yet";
        }
    }
    catch (const Standard_Failure& e) {
        FC_WARN("Fillet result not checked for a bridged hole: " << e.GetMessageString());
    }
    return {};
}

// ---------------------------------------------------------------------------------------------
// healSliverCorners(): the corners a Boolean leaves open beside a sliver (ops#640, FSLC rb50/51)

namespace
{

/// An edge or a vertex this close to its surfaces or curves is not read further
constexpr double healed = 1e-7;

/// A plane or a cylinder, in the shape's coordinates
struct RuledSurface
{
    bool isPlane = true;
    gp_Pln plane;
    gp_Cylinder cylinder;
};

std::optional<RuledSurface> ruledSurfaceOf(const TopoDS_Face& face)
{
    BRepAdaptor_Surface surface(face, false);
    RuledSurface ruled;
    if (surface.GetType() == GeomAbs_Plane) {
        ruled.plane = surface.Plane();
        return ruled;
    }
    if (surface.GetType() == GeomAbs_Cylinder) {
        ruled.isPlane = false;
        ruled.cylinder = surface.Cylinder();
        return ruled;
    }
    return std::nullopt;
}

/// Whether lines along the direction lie in the surface
bool rules(const RuledSurface& surface, const gp_Dir& direction)
{
    const double angular = 1e-9;
    if (surface.isPlane) {
        return std::abs(direction.Dot(surface.plane.Axis().Direction())) < angular;
    }
    return direction.IsParallel(surface.cylinder.Axis().Direction(), angular);
}

/// The point's nearest point on the surface; none on a cylinder's axis
std::optional<gp_Pnt> projectedOn(const RuledSurface& surface, const gp_Pnt& point)
{
    if (surface.isPlane) {
        const gp_Dir normal = surface.plane.Axis().Direction();
        const double height = gp_Vec(surface.plane.Location(), point).Dot(gp_Vec(normal));
        return point.Translated(gp_Vec(normal) * -height);
    }
    const gp_Ax1 axis = surface.cylinder.Axis();
    const gp_Vec along(axis.Direction());
    const gp_Vec arm(axis.Location(), point);
    const gp_Vec radial = arm - along * arm.Dot(along);
    const double length = radial.Magnitude();
    if (length < 1e-12) {
        return std::nullopt;
    }
    return point.Translated(radial * (surface.cylinder.Radius() / length - 1.0));
}

double distanceTo(const RuledSurface& surface, const gp_Pnt& point)
{
    const auto on = projectedOn(surface, point);
    return on ? on->Distance(point) : surface.cylinder.Radius();
}

/// Whether every representation of the edge is a curve (in space or on a surface) or a
/// regularity: an edge with a polygon would keep a stale one
bool hasCurvesOnly(const TopoDS_Edge& edge)
{
    const auto* tedge = static_cast<const BRep_TEdge*>(edge.TShape().get());
    for (const auto& rep : tedge->Curves()) {
        if (!rep->IsCurve3D() && !rep->IsCurveOnSurface() && !rep->IsRegularity()) {
            return false;
        }
    }
    return true;
}

/// What the heal changed, to put back
class HealRecord
{
public:
    void keep(const TopoDS_Edge& edge)
    {
        const TopoDS_TShape* key = edge.TShape().get();
        if (edges.count(key)) {
            return;
        }
        EdgeState state;
        state.edge = Handle(BRep_TEdge)::DownCast(edge.TShape());
        state.tolerance = state.edge->Tolerance();
        for (const auto& rep : state.edge->Curves()) {
            Handle(BRep_GCurve) curve = Handle(BRep_GCurve)::DownCast(rep);
            if (curve.IsNull()) {
                continue;
            }
            RepState kept;
            kept.rep = curve;
            if (curve->IsCurve3D()) {
                kept.curve = curve->Curve3D();
            }
            else if (curve->IsCurveOnSurface()) {
                kept.pcurve = curve->PCurve();
            }
            curve->Range(kept.first, kept.last);
            state.reps.push_back(kept);
        }
        edges.emplace(key, state);
        order.push_back(edge);
    }

    void keep(const TopoDS_Vertex& vertex)
    {
        const TopoDS_TShape* key = vertex.TShape().get();
        if (vertices.count(key)) {
            return;
        }
        VertexState state;
        state.vertex = Handle(BRep_TVertex)::DownCast(vertex.TShape());
        state.point = state.vertex->Pnt();
        state.tolerance = state.vertex->Tolerance();
        vertices.emplace(key, state);
    }

    void undo()
    {
        for (auto& [key, state] : edges) {
            (void)key;
            for (auto& kept : state.reps) {
                if (kept.rep->IsCurve3D()) {
                    kept.rep->Curve3D(kept.curve);
                }
                else if (kept.rep->IsCurveOnSurface()) {
                    kept.rep->PCurve(kept.pcurve);
                }
                kept.rep->SetRange(kept.first, kept.last);
            }
            state.edge->Tolerance(state.tolerance);
        }
        for (auto& [key, state] : vertices) {
            (void)key;
            state.vertex->Pnt(state.point);
            state.vertex->Tolerance(state.tolerance);
        }
    }

    /// The edges changed, in the order they were first changed
    const std::vector<TopoDS_Edge>& changedEdges() const
    {
        return order;
    }

    /// Takes over what another record kept; what this one kept before stands
    void adopt(const HealRecord& other)
    {
        for (const auto& edge : other.order) {
            const TopoDS_TShape* key = edge.TShape().get();
            if (edges.emplace(key, other.edges.at(key)).second) {
                order.push_back(edge);
            }
        }
        for (const auto& [key, state] : other.vertices) {
            vertices.emplace(key, state);
        }
    }

    bool empty() const
    {
        return edges.empty() && vertices.empty();
    }

private:
    struct RepState
    {
        Handle(BRep_GCurve) rep;
        Handle(Geom_Curve) curve;
        Handle(Geom2d_Curve) pcurve;
        double first = 0.0;
        double last = 0.0;
    };
    struct EdgeState
    {
        Handle(BRep_TEdge) edge;
        double tolerance = 0.0;
        std::vector<RepState> reps;
    };
    struct VertexState
    {
        Handle(BRep_TVertex) vertex;
        gp_Pnt point;
        double tolerance = 0.0;
    };
    std::unordered_map<const TopoDS_TShape*, EdgeState> edges;
    std::unordered_map<const TopoDS_TShape*, VertexState> vertices;
    std::vector<TopoDS_Edge> order;
};

/// The edge's curve in space as a line in the shape's coordinates, if it is one
std::optional<gp_Lin> lineOf(const TopoDS_Edge& edge)
{
    TopLoc_Location location;
    double first = 0.0;
    double last = 0.0;
    Handle(Geom_Curve) curve = BRep_Tool::Curve(edge, location, first, last);
    while (!curve.IsNull() && curve->IsKind(STANDARD_TYPE(Geom_TrimmedCurve))) {
        curve = Handle(Geom_TrimmedCurve)::DownCast(curve)->BasisCurve();
    }
    Handle(Geom_Line) line = Handle(Geom_Line)::DownCast(curve);
    if (line.IsNull()) {
        return std::nullopt;
    }
    return line->Lin().Transformed(location.Transformation());
}

/// The edge's representation on the face's surface; null if it has none, or two (a seam)
Handle(BRep_GCurve) curveOnFace(const TopoDS_Edge& edge, const TopoDS_Face& face, bool& seam)
{
    seam = false;
    TopLoc_Location location;
    const Handle(Geom_Surface)& surface = BRep_Tool::Surface(face, location);
    const TopLoc_Location local = location.Predivided(edge.Location());
    const auto* tedge = static_cast<const BRep_TEdge*>(edge.TShape().get());
    for (const auto& rep : tedge->Curves()) {
        if (rep->IsCurveOnSurface(surface, local)) {
            if (rep->IsCurveOnClosedSurface()) {
                seam = true;
                return {};
            }
            return Handle(BRep_GCurve)::DownCast(rep);
        }
    }
    return {};
}

/// How far the straight edge between the two faces stands off their surfaces, if the heal reads
/// it: a line along both surfaces, off one of them by more than `healed` and within its tolerance
struct StandingOff
{
    gp_Lin line;
    RuledSurface first;
    RuledSurface second;
};

std::optional<StandingOff> standingOff(
    const TopoDS_Edge& edge,
    const TopoDS_Face& first,
    const TopoDS_Face& second
)
{
    if (BRep_Tool::Degenerated(edge)) {
        return std::nullopt;
    }
    const auto line = lineOf(edge);
    if (!line) {
        return std::nullopt;
    }
    const auto one = ruledSurfaceOf(first);
    const auto two = ruledSurfaceOf(second);
    if (!one || !two || !rules(*one, line->Direction()) || !rules(*two, line->Direction())) {
        return std::nullopt;
    }
    const double off
        = std::max(distanceTo(*one, line->Location()), distanceTo(*two, line->Location()));
    if (off <= healed || off > BRep_Tool::Tolerance(edge)) {
        return std::nullopt;
    }
    return StandingOff {*line, *one, *two};
}

/// The line of the surface in the face's parameters that the line in space follows, with the
/// line's parameter; on a cylinder, in the turn of \a like
Handle(Geom2d_Line) lineOn(const RuledSurface& surface, const gp_Lin& line, const gp_Pnt2d& like)
{
    double u = 0.0;
    double v = 0.0;
    const gp_Vec along(line.Direction());
    if (surface.isPlane) {
        ElSLib::Parameters(surface.plane, line.Location(), u, v);
        const gp_Ax3& position = surface.plane.Position();
        return new Geom2d_Line(
            gp_Pnt2d(u, v),
            gp_Dir2d(along.Dot(gp_Vec(position.XDirection())), along.Dot(gp_Vec(position.YDirection())))
        );
    }
    ElSLib::Parameters(surface.cylinder, line.Location(), u, v);
    u += 2 * std::numbers::pi * std::round((like.X() - u) / (2 * std::numbers::pi));
    const double rise = along.Dot(gp_Vec(surface.cylinder.Axis().Direction()));
    return new Geom2d_Line(gp_Pnt2d(u, v), gp_Dir2d(0.0, rise > 0 ? 1.0 : -1.0));
}

/// Moves the edge onto its two surfaces' intersection: the line in space and its line on each
/// face. False, with nothing changed, if there is none within the edge's vertices' tolerances
bool moveOntoIntersection(
    const TopoDS_Edge& edge,
    const TopoDS_Face& firstFace,
    const TopoDS_Face& secondFace,
    const StandingOff& off,
    HealRecord& record
)
{
    // The surfaces' common line beside the edge's: projected in turn onto each (both are ruled
    // along the edge, so the point stays in the section across it)
    gp_Pnt point = off.line.Location();
    bool met = false;
    for (int turn = 0; turn < 200 && !met; ++turn) {
        const auto onFirst = projectedOn(off.first, point);
        if (!onFirst) {
            return false;
        }
        const auto onSecond = projectedOn(off.second, *onFirst);
        if (!onSecond) {
            return false;
        }
        point = *onSecond;
        met = distanceTo(off.first, point) < 1e-12;
    }
    if (!met) {
        return false;  // tangent or apart: no corner to move to
    }
    double reach = BRep_Tool::Tolerance(edge);
    for (TopoDS_Iterator it(edge); it.More(); it.Next()) {
        reach = std::min(reach, BRep_Tool::Tolerance(TopoDS::Vertex(it.Value())));
    }
    if (point.Distance(off.line.Location()) > reach) {
        return false;
    }

    // Along a cylinder's axis, else along both planes
    gp_Dir direction = off.line.Direction();
    if (!off.first.isPlane || !off.second.isPlane) {
        const gp_Dir axis
            = (off.first.isPlane ? off.second : off.first).cylinder.Axis().Direction();
        direction = axis.Dot(direction) > 0 ? axis : axis.Reversed();
    }
    else {
        gp_Vec cross = gp_Vec(off.first.plane.Axis().Direction())
                           .Crossed(gp_Vec(off.second.plane.Axis().Direction()));
        if (cross.Magnitude() < 1e-9) {
            return false;
        }
        direction = cross.Dot(gp_Vec(direction)) > 0 ? gp_Dir(cross) : gp_Dir(cross.Reversed());
    }
    if (!rules(off.first, direction) || !rules(off.second, direction)) {
        return false;
    }
    const gp_Lin moved(point, direction);

    TopLoc_Location location;
    double first = 0.0;
    double last = 0.0;
    BRep_Tool::Curve(edge, location, first, last);
    const double middle = (first + last) / 2;

    const TopoDS_Face* faces[2] = {&firstFace, &secondFace};
    const RuledSurface* surfaces[2] = {&off.first, &off.second};
    Handle(BRep_GCurve) reps[2];
    Handle(Geom2d_Line) lines[2];
    for (int k = 0; k < 2; ++k) {
        bool seam = false;
        reps[k] = curveOnFace(edge, *faces[k], seam);
        if (reps[k].IsNull() && !seam && surfaces[k]->isPlane) {
            continue;  // on a plane an edge needs no curve of its own: none to move
        }
        if (reps[k].IsNull() || reps[k]->PCurve().IsNull()) {
            return false;
        }
        lines[k] = lineOn(*surfaces[k], moved, reps[k]->PCurve()->Value(middle));
        // The line on the face is the line in space, at the edge's own parameters
        BRepAdaptor_Surface surface(*faces[k], false);
        for (double t : {first, middle, last}) {
            const gp_Pnt2d uv = lines[k]->Value(t);
            if (surface.Value(uv.X(), uv.Y()).Distance(ElCLib::Value(t, moved)) > 1e-9) {
                return false;
            }
        }
    }
    if (!reps[0].IsNull() && reps[0] == reps[1]) {
        return false;
    }

    record.keep(edge);
    auto* tedge = static_cast<BRep_TEdge*>(edge.TShape().get());
    const gp_Lin local = moved.Transformed(location.Inverted().Transformation());
    for (const auto& rep : tedge->Curves()) {
        if (rep->IsCurve3D()) {
            rep->Curve3D(new Geom_Line(local));
        }
    }
    for (int k = 0; k < 2; ++k) {
        if (reps[k].IsNull()) {
            continue;
        }
        reps[k]->PCurve(lines[k]);
        reps[k]->SetRange(first, last);  // its end points follow
    }
    // The edge is on both surfaces now: its tolerance is what its faces need
    const double needs = std::max(
        {Precision::Confusion(), BRep_Tool::Tolerance(firstFace), BRep_Tool::Tolerance(secondFace)}
    );
    if (needs < tedge->Tolerance()) {
        tedge->Tolerance(needs);
    }
    tedge->Modified(true);
    return true;
}

/// An edge's curve at one of its ends
struct CurveEnd
{
    TopoDS_Edge edge;
    Handle(Geom_Curve) curve;
    TopLoc_Location location;
    bool atFirst = true;
    double parameter = 0.0;
};

/// The point's nearest point on the curve beside the parameter, which follows; false if none
bool projectOn(const Handle(Geom_Curve)& curve, const gp_Pnt& point, double& parameter, gp_Pnt& on)
{
    Handle(Geom_Curve) basis = curve;
    while (basis->IsKind(STANDARD_TYPE(Geom_TrimmedCurve))) {
        basis = Handle(Geom_TrimmedCurve)::DownCast(basis)->BasisCurve();
    }
    if (basis->IsKind(STANDARD_TYPE(Geom_Line))) {
        parameter = ElCLib::Parameter(Handle(Geom_Line)::DownCast(basis)->Lin(), point);
    }
    else if (basis->IsKind(STANDARD_TYPE(Geom_Circle))) {
        const gp_Circ circle = Handle(Geom_Circle)::DownCast(basis)->Circ();
        if (point.Distance(circle.Location()) < 1e-12) {
            return false;
        }
        const double turn = ElCLib::Parameter(circle, point);
        parameter = turn + 2 * std::numbers::pi * std::round((parameter - turn) / (2 * std::numbers::pi));
    }
    else {
        GeomAdaptor_Curve adaptor(curve);
        Extrema_LocateExtPC locate(point, adaptor, parameter, 1e-12);
        if (!locate.IsDone()) {
            return false;
        }
        parameter = locate.Point().Parameter();
    }
    on = curve->Value(parameter);
    return true;
}

/// The curve, defined at the parameter: itself, or, where it is trimmed short of it, its basis
/// trimmed as far (a Boolean trims an edge's curves on its faces to its range). Null if the curve
/// ends before the parameter
template<typename Curve, typename Trimmed>
Handle(Curve) reaching(const Handle(Curve)& curve, double parameter)
{
    if (curve->IsPeriodic()
        || (parameter >= curve->FirstParameter() && parameter <= curve->LastParameter())) {
        return curve;
    }
    Handle(Trimmed) trimmed = Handle(Trimmed)::DownCast(curve);
    if (trimmed.IsNull()) {
        return {};
    }
    const Handle(Curve) basis = trimmed->BasisCurve();
    if (!basis->IsPeriodic()
        && (parameter < basis->FirstParameter() || parameter > basis->LastParameter())) {
        return {};
    }
    const double from = std::min(trimmed->FirstParameter(), parameter);
    const double to = std::max(trimmed->LastParameter(), parameter);
    if (basis->IsPeriodic() && to - from > basis->Period()) {
        return {};  // more than a turn: the trim would wrap
    }
    return new Trimmed(basis, from, to);
}

/// Ends the edge at the parameter (its first end or its last). False, with nothing changed, if
/// one of its curves ends before it or the edge would be empty
bool endAt(const CurveEnd& end, HealRecord& record)
{
    double first = 0.0;
    double last = 0.0;
    BRep_Tool::Range(end.edge, first, last);
    (end.atFirst ? first : last) = end.parameter;
    if (!(first < last)) {
        return false;
    }
    auto* tedge = static_cast<BRep_TEdge*>(end.edge.TShape().get());
    std::vector<std::pair<Handle(BRep_GCurve), Handle(Standard_Transient)>> reached;
    for (const auto& rep : tedge->Curves()) {
        Handle(BRep_GCurve) curve = Handle(BRep_GCurve)::DownCast(rep);
        if (curve.IsNull()) {
            continue;
        }
        if (curve->IsCurve3D()) {
            if (curve->Curve3D().IsNull()) {
                continue;
            }
            const auto reaches
                = reaching<Geom_Curve, Geom_TrimmedCurve>(curve->Curve3D(), end.parameter);
            if (reaches.IsNull()) {
                return false;
            }
            reached.emplace_back(curve, reaches);
        }
        else if (curve->IsCurveOnClosedSurface()) {
            // a seam's two curves: as they are, or not at all
            if (reaching<Geom2d_Curve, Geom2d_TrimmedCurve>(curve->PCurve(), end.parameter)
                    != curve->PCurve()
                || reaching<Geom2d_Curve, Geom2d_TrimmedCurve>(curve->PCurve2(), end.parameter)
                    != curve->PCurve2()) {
                return false;
            }
            reached.emplace_back(curve, curve->PCurve());
        }
        else if (curve->IsCurveOnSurface()) {
            const auto reaches
                = reaching<Geom2d_Curve, Geom2d_TrimmedCurve>(curve->PCurve(), end.parameter);
            if (reaches.IsNull()) {
                return false;
            }
            reached.emplace_back(curve, reaches);
        }
    }
    record.keep(end.edge);
    for (const auto& [curve, reaches] : reached) {
        if (curve->IsCurve3D()) {
            if (reaches != curve->Curve3D()) {
                curve->Curve3D(Handle(Geom_Curve)::DownCast(reaches));
            }
        }
        else if (!curve->IsCurveOnClosedSurface() && reaches != curve->PCurve()) {
            curve->PCurve(Handle(Geom2d_Curve)::DownCast(reaches));
        }
        curve->SetRange(first, last);
    }
    tedge->Modified(true);
    return true;
}

/// Moves the vertex to where the curves of its edges on the moved edges' faces cross, and ends
/// each of them there; any other edge of the vertex whose curve passes there ends there too, and
/// one whose curve doesn't (the sliver's own line) stays under the vertex's tolerance. False,
/// with nothing changed, if the first have no common point within `healed`, the point is beyond
/// the vertex's tolerance, one of them can't end there (an input's edge, a closed edge, a curve
/// that ends before the point), or the vertex would need more tolerance than it has
bool moveToCrossing(
    const TopoDS_Vertex& vertex,
    const TopTools_ListOfShape& edgesAt,
    const TopTools_IndexedDataMapOfShapeListOfShape& facesOf,
    const std::unordered_set<const TopoDS_TShape*>& moved,
    const std::unordered_set<const TopoDS_TShape*>& inputs,
    HealRecord& record
)
{
    // The faces of the moved edges here: their edges at the vertex must meet
    TopTools_IndexedMapOfShape walls;
    for (const auto& shape : edgesAt) {
        if (moved.count(shape.TShape().get()) && facesOf.Contains(shape)) {
            for (const auto& face : facesOf.FindFromKey(shape)) {
                walls.Add(face);
            }
        }
    }

    std::vector<CurveEnd> ends;    // of the walls' edges
    std::vector<CurveEnd> others;  // of the rest, which may end here
    std::vector<TopoDS_Edge> fixed;  // of the rest, which stay as they are
    for (const auto& shape : edgesAt) {
        const TopoDS_Edge edge = TopoDS::Edge(shape.Oriented(TopAbs_FORWARD));
        bool onWall = false;
        if (facesOf.Contains(edge)) {
            for (const auto& face : facesOf.FindFromKey(edge)) {
                onWall = onWall || walls.Contains(face);
            }
        }
        TopoDS_Vertex from;
        TopoDS_Vertex to;
        TopExp::Vertices(edge, from, to);
        const bool free = !inputs.count(edge.TShape().get()) && !BRep_Tool::Degenerated(edge)
            && hasCurvesOnly(edge) && BRep_Tool::SameParameter(edge) && BRep_Tool::SameRange(edge)
            && !from.IsNull() && !to.IsNull() && !from.IsSame(to)
            && (from.IsSame(vertex) || to.IsSame(vertex));  // not a vertex inside the edge
        CurveEnd end;
        end.edge = edge;
        double first = 0.0;
        double last = 0.0;
        if (free) {
            end.curve = BRep_Tool::Curve(edge, end.location, first, last);
        }
        if (!free || end.curve.IsNull()) {
            if (onWall) {
                return false;
            }
            fixed.push_back(edge);
            continue;
        }
        end.atFirst = from.IsSame(vertex);
        end.parameter = end.atFirst ? first : last;
        (onWall ? ends : others).push_back(end);
    }
    if (ends.size() < 2) {
        return false;
    }

    // Projected in turn onto each curve, in the curve's own coordinates
    const gp_Pnt start = BRep_Tool::Pnt(vertex);
    gp_Pnt point = start;
    auto project = [](CurveEnd& end, const gp_Pnt& from, gp_Pnt& on) {
        const gp_Trsf place = end.location.Transformation();
        gp_Pnt local;
        if (!projectOn(end.curve, from.Transformed(place.Inverted()), end.parameter, local)) {
            return false;
        }
        on = local.Transformed(place);
        return true;
    };
    double apart = std::numeric_limits<double>::max();
    for (int turn = 0; turn < 200; ++turn) {
        double worst = 0.0;
        for (auto& end : ends) {
            gp_Pnt on;
            if (!project(end, point, on)) {
                return false;
            }
            worst = std::max(worst, on.Distance(point));
            point = on;
        }
        apart = worst;
        if (worst < 1e-12) {
            break;
        }
    }
    // The last point is on the last curve: what the others still need
    double needs = 0.0;
    for (auto& end : ends) {
        gp_Pnt on;
        if (!project(end, point, on)) {
            return false;
        }
        needs = std::max(needs, on.Distance(point));
    }
    const double tolerance = BRep_Tool::Tolerance(vertex);
    if (apart > healed || needs > healed || point.Distance(start) > tolerance) {
        return false;
    }

    // What the vertex must still cover: its edges' tolerances, and the ends that stay
    double covers = std::max(Precision::Confusion(), 2 * needs);
    auto endOf = [&vertex](const TopoDS_Edge& edge) {
        BRepAdaptor_Curve curve(edge);
        TopoDS_Vertex from;
        TopoDS_Vertex to;
        TopExp::Vertices(edge, from, to);
        // a closed edge has both ends here: the farther one counts
        return std::make_pair(
            from.IsSame(vertex) ? curve.Value(curve.FirstParameter())
                                : curve.Value(curve.LastParameter()),
            to.IsSame(vertex) ? curve.Value(curve.LastParameter())
                              : curve.Value(curve.FirstParameter())
        );
    };
    std::vector<CurveEnd> joining;
    for (auto& end : others) {
        gp_Pnt on;
        CurveEnd there = end;
        if (project(there, point, on) && on.Distance(point) <= healed) {
            joining.push_back(there);
        }
        else {
            fixed.push_back(end.edge);
        }
    }
    for (const auto& edge : fixed) {
        if (BRep_Tool::Degenerated(edge)) {
            return false;
        }
        const auto [one, two] = endOf(edge);
        covers = std::max({covers, 1.01 * one.Distance(point), 1.01 * two.Distance(point)});
    }
    if (covers > tolerance) {
        return false;
    }

    // The walls' edges must all end here; then the vertex moves, and the rest follow if they can
    HealRecord trial;
    try {
        for (const auto& end : ends) {
            if (!endAt(end, trial)) {
                trial.undo();
                return false;
            }
        }
        for (const auto& end : joining) {
            if (!endAt(end, trial)) {
                const auto [one, two] = endOf(end.edge);
                covers = std::max(
                    {covers, 1.01 * one.Distance(point), 1.01 * two.Distance(point)}
                );
                if (covers > tolerance) {
                    trial.undo();
                    return false;
                }
            }
        }
    }
    catch (...) {
        trial.undo();  // the caller's record doesn't know these yet
        throw;
    }
    record.adopt(trial);
    record.keep(vertex);
    for (const auto& shape : edgesAt) {
        covers = std::max(covers, BRep_Tool::Tolerance(TopoDS::Edge(shape)));
    }
    auto* tvertex = static_cast<BRep_TVertex*>(vertex.TShape().get());
    tvertex->Pnt(point.Transformed(vertex.Location().Inverted().Transformation()));
    // Down to what its edges still need, never up
    if (covers < tvertex->Tolerance()) {
        tvertex->Tolerance(covers);
    }
    tvertex->Modified(true);
    return true;
}

std::string healSliverCornersMode()
{
#ifdef _MSC_VER
    char* value = nullptr;
    std::size_t size = 0;
    if (_dupenv_s(&value, &size, "FREECAD_CH_HEAL_SLIVER_CORNERS") != 0 || !value) {
        return {};
    }
    std::string text(value);
    std::free(value);
    return text;
#else
    const char* value = std::getenv("FREECAD_CH_HEAL_SLIVER_CORNERS");
    return value ? std::string(value) : std::string();
#endif
}

}  // namespace

bool healSliverCornersEnabled()
{
    const std::string mode = healSliverCornersMode();
    if (mode == "on" || mode == "1") {
        return true;
    }
    if (mode == "off" || mode == "0") {
        return false;
    }
    return App::GetApplication()
        .GetParameterGroupByPath("User parameter:BaseApp/Preferences/Mod/Part/Boolean")
        ->GetBool("HealSliverCorners", true);
}

SliverHeal healSliverCorners(
    const TopoDS_Shape& result,
    const std::vector<TopoShape>& inputs,
    const std::function<bool(const TopoDS_Shape&)>& check
)
{
    SliverHeal heal;
    if (result.IsNull()) {
        return heal;
    }
    HealRecord record;
    try {
        TopTools_IndexedDataMapOfShapeListOfShape facesOf;
        TopExp::MapShapesAndUniqueAncestors(result, TopAbs_EDGE, TopAbs_FACE, facesOf);

        // The edges standing off their surfaces; most results have none, and are read no further
        struct Candidate
        {
            TopoDS_Edge edge;
            TopoDS_Face first;
            TopoDS_Face second;
            StandingOff off;
        };
        std::vector<Candidate> candidates;
        for (int i = 1; i <= facesOf.Extent(); ++i) {
            const TopTools_ListOfShape& faces = facesOf(i);
            if (faces.Extent() != 2) {
                continue;
            }
            const TopoDS_Edge edge = TopoDS::Edge(facesOf.FindKey(i).Oriented(TopAbs_FORWARD));
            const TopoDS_Face first = TopoDS::Face(faces.First());
            const TopoDS_Face second = TopoDS::Face(faces.Last());
            if (auto off = standingOff(edge, first, second)) {
                candidates.push_back({edge, first, second, *off});
            }
        }
        if (candidates.empty()) {
            return heal;
        }

        // An input's edges and vertices are the inputs' own: never changed
        std::unordered_set<const TopoDS_TShape*> old;
        for (const auto& input : inputs) {
            for (TopAbs_ShapeEnum type : {TopAbs_EDGE, TopAbs_VERTEX}) {
                for (TopExp_Explorer it(input.getShape(), type); it.More(); it.Next()) {
                    old.insert(it.Current().TShape().get());
                }
            }
        }

        // Nor is a sub-shape the result uses at two places (one shape under two locations, as a
        // prism's top and bottom): a change to one would change the other
        {
            std::unordered_map<const TopoDS_TShape*, TopLoc_Location> placed;
            for (TopAbs_ShapeEnum type : {TopAbs_EDGE, TopAbs_VERTEX}) {
                for (TopExp_Explorer it(result, type); it.More(); it.Next()) {
                    const TopoDS_Shape& shape = it.Current();
                    const auto found = placed.emplace(shape.TShape().get(), shape.Location());
                    if (!found.second && found.first->second != shape.Location()) {
                        old.insert(shape.TShape().get());
                    }
                }
            }
        }

        std::vector<TopoDS_Edge> moved;
        for (const auto& candidate : candidates) {
            if (old.count(candidate.edge.TShape().get()) || !hasCurvesOnly(candidate.edge)) {
                continue;
            }
            if (moveOntoIntersection(
                    candidate.edge,
                    candidate.first,
                    candidate.second,
                    candidate.off,
                    record
                )) {
                moved.push_back(candidate.edge);
                ++heal.edges;
            }
        }
        if (moved.empty()) {
            return heal;
        }

        std::unordered_set<const TopoDS_TShape*> movedShapes;
        for (const auto& edge : moved) {
            movedShapes.insert(edge.TShape().get());
        }
        TopTools_IndexedDataMapOfShapeListOfShape edgesOf;
        TopExp::MapShapesAndUniqueAncestors(result, TopAbs_VERTEX, TopAbs_EDGE, edgesOf);
        std::vector<TopoDS_Vertex> movedVertices;
        std::unordered_set<const TopoDS_TShape*> seen;
        for (const auto& edge : moved) {
            for (TopoDS_Iterator it(edge); it.More(); it.Next()) {
                const TopoDS_Vertex vertex = TopoDS::Vertex(it.Value());
                if (!seen.insert(vertex.TShape().get()).second
                    || old.count(vertex.TShape().get()) || !edgesOf.Contains(vertex)) {
                    continue;
                }
                if (moveToCrossing(
                        vertex,
                        edgesOf.FindFromKey(vertex),
                        facesOf,
                        movedShapes,
                        old,
                        record
                    )) {
                    ++heal.vertices;
                    movedVertices.push_back(vertex);
                }
            }
        }

        // The faces of the changed edges, and every face at a moved vertex (its tolerance went
        // down under edges that stayed), must still check; else everything goes back
        BRep_Builder builder;
        TopoDS_Compound touched;
        builder.MakeCompound(touched);
        TopTools_IndexedMapOfShape added;
        auto touch = [&](const TopoDS_Shape& edge) {
            if (!facesOf.Contains(edge)) {
                return;
            }
            for (const auto& face : facesOf.FindFromKey(edge)) {
                if (!added.Contains(face)) {
                    added.Add(face);
                    builder.Add(touched, face);
                }
            }
        };
        for (const auto& edge : record.changedEdges()) {
            touch(edge);
        }
        for (const auto& vertex : movedVertices) {
            for (const auto& edge : edgesOf.FindFromKey(vertex)) {
                touch(edge);
            }
        }
        const bool valid = check ? check(touched) : KernelBudget::checkValid(touched);
        if (!valid) {
            record.undo();
            heal = SliverHeal();
            heal.undone = true;
            FC_LOG("sliver corners: the healed faces fail the check; the Boolean's result stands");
            return heal;
        }
    }
    catch (const Standard_Failure& e) {
        record.undo();
        heal = SliverHeal();
        heal.undone = true;
        FC_WARN("sliver corners: " << e.GetMessageString() << "; the Boolean's result stands");
        return heal;
    }
    FC_LOG("sliver corners: " << heal.edges << " edges moved onto their faces, " << heal.vertices
                              << " vertices to their corners");
    return heal;
}

// ---------------------------------------------------------------------------------------------
// removeSpotFaces(): the corner triangle a fuse leaves where its inputs miss by a hair (ops#1223 E1)

namespace
{

std::string spotFacesEnvironment()
{
#ifdef _MSC_VER
    char* value = nullptr;
    std::size_t size = 0;
    if (_dupenv_s(&value, &size, "FREECAD_CH_REMOVE_SPOT_FACES") != 0 || !value) {
        return {};
    }
    std::string text(value);
    std::free(value);
    return text;
#else
    const char* value = std::getenv("FREECAD_CH_REMOVE_SPOT_FACES");
    return value ? std::string(value) : std::string();
#endif
}

/// The sub-shape's own children, as its TShape holds them (relative, not cumulated)
std::vector<TopoDS_Shape> childrenOf(const TopoDS_Shape& parent)
{
    std::vector<TopoDS_Shape> list;
    for (TopoDS_Iterator it(parent, false, false); it.More(); it.Next()) {
        list.push_back(it.Value());
    }
    return list;
}

/// What a spot face's removal changed, to put back
class SpotRecord
{
public:
    /// Gives the sub-shape's TShape these children, keeping the ones it had
    void setChildren(const TopoDS_Shape& parent, const std::vector<TopoDS_Shape>& children)
    {
        const TopoDS_TShape* key = parent.TShape().get();
        if (!lists.count(key)) {
            lists.emplace(key, Kept {parent, childrenOf(parent)});
            order.push_back(key);
        }
        replace(parent, children);
    }

    /// Grows a new vertex's tolerance to at least \a tolerance, keeping what it had
    void growTolerance(const TopoDS_Vertex& vertex, double tolerance)
    {
        heal.keep(vertex);
        Handle(BRep_TVertex) tvertex = Handle(BRep_TVertex)::DownCast(vertex.TShape());
        if (tvertex->Tolerance() < tolerance) {
            tvertex->Tolerance(tolerance);
            tvertex->Modified(true);
        }
    }

    void undo()
    {
        for (auto it = order.rbegin(); it != order.rend(); ++it) {
            const Kept& kept = lists.at(*it);
            replace(kept.parent, kept.children);
        }
        heal.undo();
        lists.clear();
        order.clear();
        heal = HealRecord();
    }

    /// The curves, ranges and tolerances changed (endAt() writes here)
    HealRecord heal;

private:
    struct Kept
    {
        TopoDS_Shape parent;
        std::vector<TopoDS_Shape> children;
    };

    /// The TShape's list, through a bare occurrence: the builder places what it adds relative to
    /// the occurrence it is given, and refuses a frozen one (both flags go back after)
    static void replace(const TopoDS_Shape& parent, const std::vector<TopoDS_Shape>& children)
    {
        TopoDS_Shape bare = parent;
        bare.Location(TopLoc_Location(), false);
        bare.Orientation(TopAbs_FORWARD);
        const bool wasFree = bare.Free();
        const bool wasLocked = bare.Locked();
        bare.Free(true);
        bare.Locked(false);
        TopoDS_Builder builder;
        for (const auto& child : childrenOf(bare)) {
            builder.Remove(bare, child);
        }
        for (const auto& child : children) {
            builder.Add(bare, child);
        }
        bare.Free(wasFree);
        bare.Locked(wasLocked);
        bare.Modified(true);
    }

    std::unordered_map<const TopoDS_TShape*, Kept> lists;
    std::vector<const TopoDS_TShape*> order;
};

double edgeLength(const TopoDS_Edge& edge)
{
    if (BRep_Tool::Degenerated(edge)) {
        return 0.0;
    }
    BRepAdaptor_Curve curve(edge);
    return GCPnts_AbscissaPoint::Length(curve);
}

/// Whether every vertex of the face lies within `reach` of the first and every edge is at most
/// `reach` long: the cheap test every face of a fuse's result is put to
bool isTiny(const TopoDS_Face& face, double reach)
{
    std::optional<gp_Pnt> first;
    for (TopExp_Explorer it(face, TopAbs_VERTEX); it.More(); it.Next()) {
        const gp_Pnt point = BRep_Tool::Pnt(TopoDS::Vertex(it.Current()));
        if (!first) {
            first = point;
        }
        else if (first->Distance(point) > reach) {
            return false;
        }
    }
    if (!first) {
        return false;
    }
    for (TopExp_Explorer it(face, TopAbs_EDGE); it.More(); it.Next()) {
        if (edgeLength(TopoDS::Edge(it.Current())) > reach) {
            return false;
        }
    }
    return true;
}

/// A spot face to remove and every sub-shape its removal edits
struct SpotPlan
{
    TopoDS_Face face;
    TopoDS_Shell shell;
    TopoDS_Vertex target;                      ///< kept, unmoved: the old vertex if there is one
    std::vector<TopoDS_Vertex> merged;         ///< the two new vertices that go into it
    std::vector<TopoDS_Edge> edges;            ///< the face's three edges, which go
    std::vector<TopoDS_Wire> wires;            ///< the neighbours' wires that lose them
    std::vector<TopoDS_Edge> redirected;       ///< the other edges at the merged vertices
    std::vector<TopoDS_Face> touched;          ///< the faces whose boundary changes
};

}  // namespace

SpotFaceMode spotFacesMode()
{
    const std::string mode = spotFacesEnvironment();
    if (mode == "on" || mode == "1") {
        return SpotFaceMode::Remove;
    }
    if (mode == "off" || mode == "0") {
        return SpotFaceMode::Off;
    }
    if (mode == "log") {
        return SpotFaceMode::LogOnly;
    }
    return App::GetApplication()
               .GetParameterGroupByPath("User parameter:BaseApp/Preferences/Mod/Part/Boolean")
               ->GetBool("RemoveSpotFaces", true)
        ? SpotFaceMode::Remove
        : SpotFaceMode::Off;
}

SpotFaces removeSpotFaces(
    const TopoDS_Shape& result,
    const std::vector<TopoShape>& inputs,
    bool logOnly,
    const std::function<bool(const TopoDS_Shape&)>& check
)
{
    SpotFaces spots;
    if (result.IsNull()) {
        return spots;
    }
    const double reach = 4 * spotFaceSize;

    // Faces small in every direction; most results have none, and are read no further
    std::vector<TopoDS_Face> tiny;
    {
        TopTools_IndexedMapOfShape faces;
        TopExp::MapShapes(result, TopAbs_FACE, faces);
        for (int i = 1; i <= faces.Extent(); ++i) {
            const TopoDS_Face& face = TopoDS::Face(faces(i));
            if (isTiny(face, reach)) {
                tiny.push_back(face);
            }
        }
    }
    if (tiny.empty()) {
        return spots;
    }

    // An input's sub-shapes are the inputs' own (the makers are non-destructive): never edited,
    // and an input's face is never removed. Nor is a sub-shape the result uses at two places
    std::unordered_set<const TopoDS_TShape*> old;
    for (const auto& input : inputs) {
        for (TopAbs_ShapeEnum type :
             {TopAbs_SHELL, TopAbs_FACE, TopAbs_WIRE, TopAbs_EDGE, TopAbs_VERTEX}) {
            for (TopExp_Explorer it(input.getShape(), type); it.More(); it.Next()) {
                old.insert(it.Current().TShape().get());
            }
        }
    }
    std::unordered_set<const TopoDS_TShape*> twice;
    {
        std::unordered_map<const TopoDS_TShape*, TopLoc_Location> placed;
        for (TopAbs_ShapeEnum type :
             {TopAbs_SHELL, TopAbs_FACE, TopAbs_WIRE, TopAbs_EDGE, TopAbs_VERTEX}) {
            for (TopExp_Explorer it(result, type); it.More(); it.Next()) {
                const TopoDS_Shape& shape = it.Current();
                const auto found = placed.emplace(shape.TShape().get(), shape.Location());
                if (!found.second && found.first->second != shape.Location()) {
                    twice.insert(shape.TShape().get());
                }
            }
        }
    }
    auto editable = [&](const TopoDS_Shape& shape) {
        return !old.count(shape.TShape().get()) && !twice.count(shape.TShape().get());
    };

    // Vertices of more than one tiny face: a cluster of spots is kept whole
    std::unordered_map<const TopoDS_TShape*, int> tinyAt;
    for (const auto& face : tiny) {
        TopTools_IndexedMapOfShape vertices;
        TopExp::MapShapes(face, TopAbs_VERTEX, vertices);
        for (int i = 1; i <= vertices.Extent(); ++i) {
            ++tinyAt[vertices(i).TShape().get()];
        }
    }

    TopTools_IndexedDataMapOfShapeListOfShape facesOf;
    TopExp::MapShapesAndUniqueAncestors(result, TopAbs_EDGE, TopAbs_FACE, facesOf);
    TopTools_IndexedDataMapOfShapeListOfShape edgesOf;
    TopExp::MapShapesAndUniqueAncestors(result, TopAbs_VERTEX, TopAbs_EDGE, edgesOf);
    TopTools_IndexedDataMapOfShapeListOfShape shellsOf;
    TopExp::MapShapesAndUniqueAncestors(result, TopAbs_FACE, TopAbs_SHELL, shellsOf);

    // Every condition, read before anything is edited; the reason a face stays, else the plan
    auto plan = [&](const TopoDS_Face& face, SpotPlan& out) -> const char* {
        if (!editable(face)) {
            return "an input's face";
        }
        if (BRepAdaptor_Surface(face, false).GetType() != GeomAbs_Plane) {
            return "not a plane";
        }
        int wireCount = 0;
        for (TopExp_Explorer it(face, TopAbs_WIRE); it.More(); it.Next()) {
            ++wireCount;
        }
        if (wireCount != 1) {
            return "not one wire";
        }
        std::vector<TopoDS_Edge> edges;
        for (TopExp_Explorer it(face, TopAbs_EDGE); it.More(); it.Next()) {
            edges.push_back(TopoDS::Edge(it.Current()));
        }
        if (edges.size() != 3) {
            return "not three edges";
        }
        std::vector<TopoDS_Vertex> vertices;
        auto addVertex = [&vertices](const TopoDS_Vertex& vertex) {
            for (const auto& known : vertices) {
                if (known.IsSame(vertex)) {
                    return;
                }
            }
            vertices.push_back(vertex);
        };
        std::vector<TopoDS_Face> neighbours;
        for (const auto& edge : edges) {
            if (BRep_Tool::Degenerated(edge) || BRep_Tool::IsClosed(edge, face)) {
                return "a degenerated or seam edge";
            }
            TopoDS_Vertex first, last;
            TopExp::Vertices(edge, first, last);
            if (first.IsNull() || last.IsNull() || first.IsSame(last)) {
                return "a closed edge";
            }
            addVertex(first);
            addVertex(last);
            const TopTools_ListOfShape& owners = facesOf.FindFromKey(edge);
            if (owners.Extent() != 2) {
                return "an edge not between two faces";
            }
            const TopoDS_Face other = TopoDS::Face(
                owners.First().IsSame(face) ? owners.Last() : owners.First()
            );
            if (other.IsSame(face)) {
                return "an edge on the face twice";
            }
            for (const auto& known : neighbours) {
                if (known.IsSame(other)) {
                    return "two edges on one neighbour";
                }
            }
            neighbours.push_back(other);
        }
        if (vertices.size() != 3) {
            return "not three vertices";
        }
        for (const auto& vertex : vertices) {
            if (tinyAt[vertex.TShape().get()] > 1) {
                return "beside another tiny face";
            }
        }

        // The kept vertex: the one old vertex, else the corner across the longest edge
        std::vector<TopoDS_Vertex> oldOnes;
        for (const auto& vertex : vertices) {
            if (old.count(vertex.TShape().get())) {
                oldOnes.push_back(vertex);
            }
        }
        if (oldOnes.size() > 1) {
            return "two old vertices";
        }
        std::vector<double> lengths;
        for (const auto& edge : edges) {
            lengths.push_back(edgeLength(edge));
        }
        const double longest = *std::max_element(lengths.begin(), lengths.end());
        TopoDS_Vertex target;
        if (!oldOnes.empty()) {
            target = oldOnes.front();
            if (longest > spotFaceSize * std::numbers::sqrt2) {
                return "too large";
            }
            for (std::size_t k = 0; k < edges.size(); ++k) {
                TopoDS_Vertex first, last;
                TopExp::Vertices(edges[k], first, last);
                if ((first.IsSame(target) || last.IsSame(target)) && lengths[k] > spotFaceSize) {
                    return "too large";
                }
            }
        }
        else {
            if (longest > spotFaceSize) {
                return "too large";
            }
            const auto at = std::max_element(lengths.begin(), lengths.end()) - lengths.begin();
            TopoDS_Vertex first, last;
            TopExp::Vertices(edges[at], first, last);
            for (const auto& vertex : vertices) {
                if (!vertex.IsSame(first) && !vertex.IsSame(last)) {
                    target = vertex;
                }
            }
        }
        if (twice.count(target.TShape().get())) {
            return "the kept vertex is used at two places";
        }

        // Its shell, the neighbours' wires and the edges that move onto the kept vertex: all new
        if (!shellsOf.Contains(face) || shellsOf.FindFromKey(face).Extent() != 1) {
            return "not in one shell";
        }
        const TopoDS_Shell shell = TopoDS::Shell(shellsOf.FindFromKey(face).First());
        if (!editable(shell)) {
            return "an input's shell";
        }
        std::vector<TopoDS_Wire> wires;
        for (std::size_t k = 0; k < neighbours.size(); ++k) {
            const TopoDS_Face& neighbour = neighbours[k];
            if (!editable(neighbour) || !shellsOf.Contains(neighbour)
                || shellsOf.FindFromKey(neighbour).Extent() != 1
                || !shellsOf.FindFromKey(neighbour).First().IsSame(shell)) {
                return "a neighbour that is an input's, or in another shell";
            }
            TopoDS_Wire holder;
            for (TopExp_Explorer w(neighbour, TopAbs_WIRE); w.More() && holder.IsNull(); w.Next()) {
                for (TopExp_Explorer e(w.Current(), TopAbs_EDGE); e.More(); e.Next()) {
                    if (e.Current().IsSame(edges[k])) {
                        holder = TopoDS::Wire(w.Current());
                        break;
                    }
                }
            }
            if (holder.IsNull() || !editable(holder)) {
                return "a neighbour's wire that is an input's";
            }
            wires.push_back(holder);
        }
        std::vector<TopoDS_Vertex> merged;
        for (const auto& vertex : vertices) {
            if (!vertex.IsSame(target)) {
                merged.push_back(vertex);
            }
        }
        auto isSpotEdge = [&edges](const TopoDS_Shape& edge) {
            return std::any_of(edges.begin(), edges.end(), [&edge](const TopoDS_Edge& own) {
                return own.IsSame(edge);
            });
        };
        std::vector<TopoDS_Edge> redirected;
        for (const auto& vertex : merged) {
            int others = 0;
            for (const auto& shape : edgesOf.FindFromKey(vertex)) {
                if (isSpotEdge(shape)) {
                    continue;
                }
                const TopoDS_Edge edge = TopoDS::Edge(shape);
                ++others;
                if (!editable(edge) || BRep_Tool::Degenerated(edge) || !hasCurvesOnly(edge)) {
                    return "an edge at a merged vertex that can't be edited";
                }
                TopoDS_Vertex first, last;
                TopExp::Vertices(edge, first, last);
                for (const auto& end : {first, last}) {
                    if (end.IsSame(vertex)) {
                        continue;
                    }
                    if (std::any_of(vertices.begin(), vertices.end(), [&end](const auto& v) {
                            return v.IsSame(end);
                        })) {
                        return "an edge that would close on the kept vertex";
                    }
                }
                if (std::none_of(redirected.begin(), redirected.end(), [&edge](const auto& e) {
                        return e.IsSame(edge);
                    })) {
                    redirected.push_back(edge);
                }
            }
            if (others == 0) {
                return "a merged vertex with no other edge";
            }
        }

        out.face = face;
        out.shell = shell;
        out.target = target;
        out.merged = merged;
        out.edges = edges;
        out.wires = wires;
        out.redirected = redirected;
        out.touched = neighbours;
        for (const auto& edge : redirected) {
            for (const auto& owner : facesOf.FindFromKey(edge)) {
                if (std::none_of(out.touched.begin(), out.touched.end(), [&owner](const auto& f) {
                        return f.IsSame(owner);
                    })) {
                    out.touched.push_back(TopoDS::Face(owner));
                }
            }
        }
        return nullptr;
    };

    TopTools_IndexedMapOfShape allVertices;
    TopExp::MapShapes(result, TopAbs_VERTEX, allVertices);

    for (const auto& face : tiny) {
        SpotPlan spot;
        const char* why = nullptr;
        try {
            why = plan(face, spot);
        }
        catch (const Standard_Failure& e) {
            FC_WARN("spot faces: " << e.GetMessageString() << "; the face stays");
            ++spots.kept;
            continue;
        }
        if (why) {
            FC_LOG("spot faces: a tiny face stays: " << why);
            ++spots.kept;
            continue;
        }
        if (logOnly) {
            FC_MSG("spot faces: would remove a spot face (log only)");
            ++spots.kept;
            continue;
        }

        SpotRecord record;
        try {
            // What the touched faces measure before: each may move by at most the spot's size
            // along its boundary
            std::vector<double> areas;
            std::vector<double> perimeters;
            for (const auto& touched : spot.touched) {
                areas.push_back(MassProperties::area(touched));
                double perimeter = 0.0;
                for (TopExp_Explorer it(touched, TopAbs_EDGE); it.More(); it.Next()) {
                    perimeter += edgeLength(TopoDS::Edge(it.Current()));
                }
                perimeters.push_back(perimeter);
            }

            // The reach each moved edge needs at the kept vertex, from its curve in space and on
            // each face; a gap past the spot's size is not this spot's. An edge whose own curve
            // passes through the kept vertex (a box's edge split at the spot) is lengthened to
            // end there exactly, and needs none
            const gp_Pnt kept = BRep_Tool::Pnt(spot.target);
            std::vector<double> needed;
            std::vector<CurveEnd> lengthened;
            for (const auto& edge : spot.redirected) {
                double need = 0.0;
                for (const auto& child : childrenOf(edge)) {
                    if (std::none_of(spot.merged.begin(), spot.merged.end(), [&child](auto& v) {
                            return v.TShape() == child.TShape();
                        })) {
                        continue;
                    }
                    BRepAdaptor_Curve curve(edge);
                    const bool atFirst = child.Orientation() == TopAbs_FORWARD;
                    double at = atFirst ? curve.FirstParameter() : curve.LastParameter();
                    const double gap = curve.Value(at).Distance(kept);
                    if (gap > spotFaceSize * std::numbers::sqrt2 * 1.01) {
                        throw Standard_Failure(
                            "an edge ends farther from the kept vertex than the spot"
                        );
                    }
                    CurveEnd end;
                    end.edge = edge;
                    end.atFirst = atFirst;
                    double first = 0.0;
                    double last = 0.0;
                    end.curve = BRep_Tool::Curve(edge, end.location, first, last);
                    gp_Pnt on;
                    end.parameter = at;
                    const gp_Pnt local = kept.Transformed(end.location.Transformation().Inverted());
                    if (gap > Precision::Confusion() && !end.curve.IsNull()
                        && projectOn(end.curve, local, end.parameter, on)
                        && on.Distance(local) <= Precision::Confusion()
                        && (atFirst ? end.parameter < at : end.parameter > at)) {
                        lengthened.push_back(end);
                        at = end.parameter;
                    }
                    else {
                        need = std::max(need, gap);
                    }
                    for (const auto& owner : facesOf.FindFromKey(edge)) {
                        BRepAdaptor_Curve onFace(edge, TopoDS::Face(owner));
                        need = std::max(need, onFace.Value(at).Distance(kept));
                    }
                }
                if (need > spotFaceSize * std::numbers::sqrt2 * 1.01) {
                    throw Standard_Failure("an edge ends farther from the kept vertex than the spot");
                }
                needed.push_back(need);
            }

            // The kept vertex covers those ends; the edges keep their tolerance (a booleans'
            // vertex holds its edges' ends within its own). Nothing else may lie in its reach,
            // or the next boolean would merge it there
            double reachTolerance = BRep_Tool::Tolerance(spot.target);
            for (const double need : needed) {
                reachTolerance = std::max(reachTolerance, need * 1.001 + 1e-9);
            }
            for (int i = 1; i <= allVertices.Extent(); ++i) {
                const TopoDS_Vertex& other = TopoDS::Vertex(allVertices(i));
                if (other.TShape() == spot.target.TShape()
                    || std::any_of(spot.merged.begin(), spot.merged.end(), [&other](auto& v) {
                           return v.TShape() == other.TShape();
                       })) {
                    continue;
                }
                if (BRep_Tool::Pnt(other).Distance(kept)
                    <= reachTolerance + BRep_Tool::Tolerance(other)) {
                    throw Standard_Failure("another vertex lies within the kept vertex's reach");
                }
            }
            const bool oldTarget = old.count(spot.target.TShape().get()) > 0;
            if (oldTarget && twice.count(spot.target.TShape().get())) {
                throw Standard_Failure("the kept vertex is an input's, placed twice");
            }

            // The face out of its shell, its edges out of the neighbours' wires, the merged
            // vertices replaced by the kept one in every other edge
            auto without = [](const TopoDS_Shape& parent, const std::vector<TopoDS_Shape>& gone) {
                std::vector<TopoDS_Shape> left;
                for (const auto& child : childrenOf(parent)) {
                    if (std::none_of(gone.begin(), gone.end(), [&child](const auto& g) {
                            return g.TShape() == child.TShape();
                        })) {
                        left.push_back(child);
                    }
                }
                return left;
            };
            record.setChildren(spot.shell, without(spot.shell, {spot.face}));
            std::vector<TopoDS_Shape> spotEdges(spot.edges.begin(), spot.edges.end());
            for (const auto& wire : spot.wires) {
                record.setChildren(wire, without(wire, spotEdges));
            }
            for (std::size_t k = 0; k < spot.redirected.size(); ++k) {
                const TopoDS_Edge& edge = spot.redirected[k];
                std::vector<TopoDS_Shape> children;
                for (const auto& child : childrenOf(edge)) {
                    const bool merges = std::any_of(
                        spot.merged.begin(),
                        spot.merged.end(),
                        [&child](const auto& v) { return v.TShape() == child.TShape(); }
                    );
                    if (!merges) {
                        children.push_back(child);
                        continue;
                    }
                    TopoDS_Shape replacement = spot.target;
                    replacement.Location(edge.Location().Inverted() * spot.target.Location(), false);
                    replacement.Orientation(child.Orientation());
                    children.push_back(replacement);
                }
                record.setChildren(edge, children);
            }
            for (const auto& end : lengthened) {
                if (!endAt(end, record.heal)) {
                    throw Standard_Failure("an edge can't be lengthened to the kept vertex");
                }
            }

            // The kept vertex's reach: a new vertex grows in place; an input's stays as it is,
            // and a new one at the same point stands in for it (the touched faces are checked
            // with it here, and the result gets it after naming: withSpotCorners())
            BRep_Builder builder;
            TopoDS_Compound touched;
            builder.MakeCompound(touched);
            for (const auto& face : spot.touched) {
                builder.Add(touched, face);
            }
            TopoDS_Vertex standIn;
            TopoDS_Shape checked = touched;
            if (oldTarget) {
                standIn = TopoDS::Vertex(spot.target.EmptyCopied());
                Handle(BRep_TVertex)::DownCast(standIn.TShape())->Tolerance(reachTolerance);
                BRepTools_ReShape reshape;
                reshape.Replace(spot.target, standIn);
                checked = reshape.Apply(touched);
            }
            else {
                record.growTolerance(spot.target, reachTolerance);
            }

            // Kept only if the touched faces check and measure as before
            bool keep = check ? check(checked) : KernelBudget::checkValid(checked);
            std::size_t k = 0;
            for (TopoDS_Iterator it(checked); keep && it.More(); it.Next(), ++k) {
                const double moved = std::abs(MassProperties::area(it.Value()) - areas.at(k));
                keep = moved <= spotFaceSize * perimeters.at(k);
            }
            if (!keep) {
                record.undo();
                spots.undone = true;
                ++spots.kept;
                FC_LOG("spot faces: the touched faces fail the check; the spot stays");
                continue;
            }
            if (oldTarget) {
                spots.corners.emplace_back(spot.target, standIn);
            }
            ++spots.removed;
        }
        catch (const Standard_Failure& e) {
            record.undo();
            spots.undone = true;
            ++spots.kept;
            FC_WARN("spot faces: " << e.GetMessageString() << "; the spot stays");
        }
    }
    if (spots.removed) {
        FC_LOG("spot faces: " << spots.removed << " removed, " << spots.kept << " kept");
    }
    return spots;
}

TopoDS_Shape withSpotCorners(const TopoDS_Shape& shape, const SpotFaces& spots)
{
    if (spots.corners.empty() || shape.IsNull()) {
        return shape;
    }
    BRepTools_ReShape reshape;
    for (const auto& [input, standIn] : spots.corners) {
        reshape.Replace(input, standIn);
    }
    return reshape.Apply(shape);
}

// mergeTolerantSlivers(): the faces Onshape's Boolean never makes between two sides that cross
// within a few micrometres (ops#1082, the crossing class; notes/sliver-merge-1082.md)
namespace
{

constexpr double sliverGateWidth = 0.0064;    // area <= 0.0064 x half the perimeter: the cap gate
constexpr double sliverCrossingWidth = 0.00626;  // the bulge, every radius 0.05 to 20 (RB215, RB216)
constexpr double sliverNormalAngle = 0.01;    // rad, the props rule's (hx1)
constexpr int sliverSamples = 33;             // points per side for the width
constexpr double sliverWallHeight = 0.02;     // the lowest wall banked beside a merge (RB208)
constexpr double sliverMargin = 1.05;         // every tolerance: the real deviation times this
constexpr double stripWidth = 0.0100;         // a strip's width g (RB135; +1e-7)
constexpr double stripGateWidth = 0.0101;     // area <= 0.0101 x half the perimeter: the strip gate
constexpr double stripLeastLength = 0.1;      // the shortest strip merged (this note's own, row Q7)

struct ShapeKeyHasher
{
    std::size_t operator()(const TopoDS_Shape& shape) const noexcept
    {
        return TopTools_ShapeMapHasher {}(shape);
    }
};
struct ShapeKeyEqual
{
    bool operator()(const TopoDS_Shape& a, const TopoDS_Shape& b) const noexcept
    {
        return a.IsSame(b);
    }
};
/// The operands each sub-shape of the Boolean's result is an image of
using Owners = std::unordered_map<TopoDS_Shape, std::vector<int>, ShapeKeyHasher, ShapeKeyEqual>;

void addOwner(Owners& owners, const TopoDS_Shape& shape, int operand)
{
    auto& list = owners[shape];
    if (std::find(list.begin(), list.end(), operand) == list.end()) {
        list.push_back(operand);
    }
}

void collectOwners(
    const std::vector<TopoShape>& inputs,
    BRepBuilderAPI_MakeShape& maker,
    TopAbs_ShapeEnum type,
    Owners& owners
)
{
    for (std::size_t k = 0; k < inputs.size(); ++k) {
        TopTools_IndexedMapOfShape shapes;
        TopExp::MapShapes(inputs[k].getShape(), type, shapes);
        for (int i = 1; i <= shapes.Extent(); ++i) {
            const TopoDS_Shape& shape = shapes(i);
            if (maker.IsDeleted(shape)) {
                continue;
            }
            const TopTools_ListOfShape& images = maker.Modified(shape);
            if (images.IsEmpty()) {
                addOwner(owners, shape, static_cast<int>(k));
            }
            for (const TopoDS_Shape& image : images) {
                addOwner(owners, image, static_cast<int>(k));
            }
        }
    }
}

/// Whether two edges are pieces of one curve: one line, circle or ellipse, or one curve object
bool sameCurve(const TopoDS_Edge& a, const TopoDS_Edge& b)
{
    BRepAdaptor_Curve ca(a);
    BRepAdaptor_Curve cb(b);
    if (ca.GetType() != cb.GetType()) {
        return false;
    }
    const double tol = 1e-7;
    switch (ca.GetType()) {
        case GeomAbs_Line: {
            const gp_Lin la = ca.Line();
            const gp_Lin lb = cb.Line();
            return la.Direction().IsParallel(lb.Direction(), 1e-9)
                && la.Distance(lb.Location()) < tol;
        }
        case GeomAbs_Circle: {
            const gp_Circ ka = ca.Circle();
            const gp_Circ kb = cb.Circle();
            return ka.Location().Distance(kb.Location()) < tol
                && std::abs(ka.Radius() - kb.Radius()) < tol
                && ka.Axis().Direction().IsParallel(kb.Axis().Direction(), 1e-9);
        }
        case GeomAbs_Ellipse: {
            const gp_Elips ea = ca.Ellipse();
            const gp_Elips eb = cb.Ellipse();
            return ea.Location().Distance(eb.Location()) < tol
                && std::abs(ea.MajorRadius() - eb.MajorRadius()) < tol
                && std::abs(ea.MinorRadius() - eb.MinorRadius()) < tol
                && ea.Axis().Direction().IsParallel(eb.Axis().Direction(), 1e-9)
                && ea.XAxis().Direction().IsParallel(eb.XAxis().Direction(), 1e-9);
        }
        default: {
            TopLoc_Location la;
            TopLoc_Location lb;
            double f = 0.0;
            double l = 0.0;
            const Handle(Geom_Curve) ga = BRep_Tool::Curve(a, la, f, l);
            const Handle(Geom_Curve) gb = BRep_Tool::Curve(b, lb, f, l);
            return !ga.IsNull() && ga == gb && la.IsEqual(lb);
        }
    }
}

bool oneCurve(const std::vector<TopoDS_Edge>& side)
{
    for (std::size_t k = 1; k < side.size(); ++k) {
        if (!sameCurve(side[0], side[k])) {
            return false;
        }
    }
    return true;
}

double sideLength(const std::vector<TopoDS_Edge>& side)
{
    double length = 0.0;
    for (const TopoDS_Edge& edge : side) {
        length += edgeLength(edge);
    }
    return length;
}

/// Points inside each edge of a side, about \a count in all
std::vector<gp_Pnt> sidePoints(const std::vector<TopoDS_Edge>& side, int count)
{
    std::vector<gp_Pnt> points;
    const int each = std::max(3, count / static_cast<int>(side.size()));
    for (const TopoDS_Edge& edge : side) {
        BRepAdaptor_Curve curve(edge);
        const double f = curve.FirstParameter();
        const double l = curve.LastParameter();
        for (int k = 1; k < each; ++k) {
            points.push_back(curve.Value(f + (l - f) * k / each));
        }
    }
    return points;
}

double distanceToSide(const gp_Pnt& point, const std::vector<TopoDS_Edge>& side)
{
    double best = std::numeric_limits<double>::max();
    ShapeAnalysis_Curve analysis;
    for (const TopoDS_Edge& edge : side) {
        BRepAdaptor_Curve curve(edge);
        gp_Pnt projected;
        double parameter = 0.0;
        best = std::min(
            best,
            analysis.Project(curve, point, Precision::Confusion(), projected, parameter, true)
        );
    }
    return best;
}

/** The largest distance from a point of \a from to \a to: sampled, then refined about the widest
 * sample, since the samples alone miss a cap's apex by up to 6e-6 at radius 5 (rule 4: the
 * constants are brackets 1e-5 wide) */
double widestFrom(const std::vector<TopoDS_Edge>& from, const std::vector<TopoDS_Edge>& to)
{
    double width = 0.0;
    const int each = std::max(3, sliverSamples / static_cast<int>(from.size()));
    for (const TopoDS_Edge& edge : from) {
        BRepAdaptor_Curve curve(edge);
        const double f = curve.FirstParameter();
        const double l = curve.LastParameter();
        const double step = (l - f) / each;
        auto at = [&](double t) {
            return distanceToSide(curve.Value(t), to);
        };
        int best = 1;
        double widest = -1.0;
        for (int k = 1; k < each; ++k) {
            const double d = at(f + step * k);
            if (d > widest) {
                widest = d;
                best = k;
            }
        }
        double lo = f + step * (best - 1);
        double hi = f + step * (best + 1);
        for (int i = 0; i < 60; ++i) {
            const double m1 = lo + (hi - lo) / 3.0;
            const double m2 = hi - (hi - lo) / 3.0;
            if (at(m1) < at(m2)) {
                lo = m1;
            }
            else {
                hi = m2;
            }
        }
        width = std::max({width, widest, at(0.5 * (lo + hi))});
    }
    return width;
}

/// The largest distance between two sides, measured both ways
double sideWidth(const std::vector<TopoDS_Edge>& a, const std::vector<TopoDS_Edge>& b)
{
    return std::max(widestFrom(a, b), widestFrom(b, a));
}

/// The outward normal of a face where a point projects onto its surface, and the distance
bool normalNear(const TopoDS_Face& face, const gp_Pnt& point, gp_Dir& normal, double& distance)
{
    const Handle(Geom_Surface) surface = BRep_Tool::Surface(face);
    if (surface.IsNull()) {
        return false;
    }
    GeomAPI_ProjectPointOnSurf projection(point, surface);
    if (!projection.IsDone() || projection.NbPoints() == 0) {
        return false;
    }
    double u = 0.0;
    double v = 0.0;
    projection.LowerDistanceParameters(u, v);
    distance = projection.LowerDistance();
    gp_Pnt at;
    gp_Vec du;
    gp_Vec dv;
    surface->D1(u, v, at, du, dv);
    const gp_Vec cross = du.Crossed(dv);
    if (cross.Magnitude() < 1e-12) {
        return false;
    }
    normal = gp_Dir(cross);
    if (face.Orientation() == TopAbs_REVERSED) {
        normal.Reverse();
    }
    return true;
}

/// The point halfway along a side
gp_Pnt middlePoint(const std::vector<TopoDS_Edge>& side)
{
    double half = sideLength(side) / 2.0;
    for (std::size_t k = 0; k < side.size(); ++k) {
        const double length = edgeLength(side[k]);
        if (half <= length || k + 1 == side.size()) {
            BRepAdaptor_Curve curve(side[k]);
            const double f = curve.FirstParameter();
            const double l = curve.LastParameter();
            const double t = length > 0.0 ? std::min(1.0, half / length) : 0.5;
            return curve.Value(f + (l - f) * t);
        }
        half -= length;
    }
    return {};
}

/** Whether a face is a wall standing on a plane of normal \a up: a plane parallel to it, a
 * cylinder about it, or a surface of extrusion along it, within the normal angle (rule 5) */
bool isWallOf(const TopoDS_Face& face, const gp_Dir& up)
{
    BRepAdaptor_Surface surface(face, false);
    switch (surface.GetType()) {
        case GeomAbs_Plane:
            return std::abs(surface.Plane().Axis().Direction().Dot(up))
                <= std::sin(sliverNormalAngle);
        case GeomAbs_Cylinder:
            return surface.Cylinder().Axis().Direction().IsParallel(up, sliverNormalAngle);
        case GeomAbs_SurfaceOfExtrusion:
            return surface.Direction().IsParallel(up, sliverNormalAngle);
        default:
            return false;
    }
}

/// Whether two faces lie on one surface: one plane, one cylinder, or one surface object
bool sameSurface(const TopoDS_Face& a, const TopoDS_Face& b)
{
    BRepAdaptor_Surface sa(a, false);
    BRepAdaptor_Surface sb(b, false);
    if (sa.GetType() != sb.GetType()) {
        return false;
    }
    const double tol = 1e-7;
    switch (sa.GetType()) {
        case GeomAbs_Plane: {
            const gp_Pln pa = sa.Plane();
            const gp_Pln pb = sb.Plane();
            return pa.Axis().Direction().IsParallel(pb.Axis().Direction(), 1e-9)
                && pa.Distance(pb.Location()) < tol;
        }
        case GeomAbs_Cylinder: {
            const gp_Cylinder ca = sa.Cylinder();
            const gp_Cylinder cb = sb.Cylinder();
            return std::abs(ca.Radius() - cb.Radius()) < tol
                && ca.Axis().Direction().IsParallel(cb.Axis().Direction(), 1e-9)
                && gp_Lin(ca.Axis()).Distance(cb.Location()) < tol;
        }
        default: {
            TopLoc_Location la;
            TopLoc_Location lb;
            const Handle(Geom_Surface) ga = BRep_Tool::Surface(a, la);
            const Handle(Geom_Surface) gb = BRep_Tool::Surface(b, lb);
            return !ga.IsNull() && ga == gb && la.IsEqual(lb);
        }
    }
}

/** \a wall and the faces that continue it on the same surface across an edge: the wall as its
 * surface, for the height (rule 5; the Boolean runs before Refine) */
std::vector<TopoDS_Face> wallFaces(
    const TopoDS_Face& wall,
    const TopTools_IndexedDataMapOfShapeListOfShape& facesOfEdge
)
{
    std::vector<TopoDS_Face> found {wall};
    for (std::size_t k = 0; k < found.size() && found.size() < 64; ++k) {
        for (TopExp_Explorer it(found[k], TopAbs_EDGE); it.More(); it.Next()) {
            const TopTools_ListOfShape* faces = facesOfEdge.Seek(it.Current());
            if (!faces) {
                continue;
            }
            for (const TopoDS_Shape& other : *faces) {
                const TopoDS_Face& face = TopoDS::Face(other);
                const bool known = std::any_of(found.begin(), found.end(), [&](const TopoDS_Face& f) {
                    return f.IsSame(face);
                });
                if (!known && sameSurface(wall, face)) {
                    found.push_back(face);
                }
            }
        }
    }
    return found;
}

/** Whether a wall rises at least \a height from \a foot, up or down along \a up, on its surface:
 * inside the wall or a face continuing it (rule 5) */
bool risesFrom(
    const TopoDS_Face& wall,
    const gp_Pnt& foot,
    const gp_Dir& up,
    double height,
    const TopTools_IndexedDataMapOfShapeListOfShape& facesOfEdge
)
{
    const std::vector<TopoDS_Face> faces = wallFaces(wall, facesOfEdge);
    constexpr int steps = 16;
    for (double sign : {1.0, -1.0}) {
        bool inside = true;
        for (int k = 1; k <= steps && inside; ++k) {
            const gp_Pnt point = foot.Translated(gp_Vec(up) * (sign * height * k / steps));
            inside = std::any_of(faces.begin(), faces.end(), [&](const TopoDS_Face& face) {
                BRepClass_FaceClassifier classifier(face, point, Precision::Confusion());
                const TopAbs_State state = classifier.State();
                return state == TopAbs_IN || state == TopAbs_ON;
            });
        }
        if (inside) {
            return true;
        }
    }
    return false;
}

/** The crossing class's width limit: 0.00626, or the parameter MergeSliverCrossingWidth, or
 * FREECAD_CH_SLIVER_CROSSING_WIDTH, so the harness can replay at another value. One constant for
 * every radius: RB215 and RB216 show that a table by radius is unsafe between its rows, and
 * 0.00626 is safe from radius 0.05 to 20 (notes/sliver-merge-1082.md section 2, rule 4) */
double crossingWidth()
{
#ifdef _MSC_VER
    char* value = nullptr;
    std::size_t size = 0;
    if (_dupenv_s(&value, &size, "FREECAD_CH_SLIVER_CROSSING_WIDTH") == 0 && value) {
        const double width = std::atof(value);
        std::free(value);
        if (width > 0.0) {
            return width;
        }
    }
#else
    if (const char* value = std::getenv("FREECAD_CH_SLIVER_CROSSING_WIDTH")) {
        const double width = std::atof(value);
        if (width > 0.0) {
            return width;
        }
    }
#endif
    const double width
        = App::GetApplication()
              .GetParameterGroupByPath("User parameter:BaseApp/Preferences/Mod/Part/Boolean")
              ->GetFloat("MergeSliverCrossingWidth", sliverCrossingWidth);
    return width > 0.0 ? width : sliverCrossingWidth;
}

/** The radius the crossing constant is read at: a cap's (one straight side, the other a circle),
 * or 0 for a lens (no straight side, or a side that is not a circle) */
double capRadius(const std::vector<TopoDS_Edge>& a, const std::vector<TopoDS_Edge>& b)
{
    const GeomAbs_CurveType ta = BRepAdaptor_Curve(a.front()).GetType();
    const GeomAbs_CurveType tb = BRepAdaptor_Curve(b.front()).GetType();
    if (ta == GeomAbs_Line && tb == GeomAbs_Circle) {
        return BRepAdaptor_Curve(b.front()).Circle().Radius();
    }
    if (tb == GeomAbs_Line && ta == GeomAbs_Circle) {
        return BRepAdaptor_Curve(a.front()).Circle().Radius();
    }
    return 0.0;
}

/** Whether rule 4's table by radius is used (the parameter MergeSliverCrossingTable, default
 * true); off, every cap takes the floor, so the harness can see what rests on the table */
bool crossingTableUsed()
{
    return App::GetApplication()
        .GetParameterGroupByPath("User parameter:BaseApp/Preferences/Mod/Part/Boolean")
        ->GetBool("MergeSliverCrossingTable", true);
}

/** The crossing constant c(R) at a cap's radius (0: a lens), or a negative value for a radius
 * under 0.05, which is not banked and is left alone. Rule 4 and section 17: RB215's scan used as
 * data, the largest bulge Onshape drops at each banked radius, never interpolated. A radius within
 * 1e-7 of a table radius takes its value, any other the lower of its two neighbours; under 0.2
 * and from 4.8 up, and for a lens, the floor (0.00626 or the parameter). The radii are decimal
 * literals: a grid built as i x 0.05 misses its own entries */
double crossingConstant(double radius)
{
    static constexpr std::pair<double, double> table[] = {
        {0.2, 0.00626},
        {0.25, 0.00634},
        {0.3, 0.00653},
        {0.35, 0.00678},
        {0.4, 0.00704},
        {0.45, 0.00679},
        {0.5, 0.00661},
        {0.55, 0.00648},
        {0.6, 0.00639},
        {0.65, 0.00633},
        {0.7, 0.00629},
        {0.75, 0.00627},
        {0.8, 0.00626},
        {0.85, 0.00627},
        {0.9, 0.00628},
        {0.95, 0.00631},
        {0.97, 0.00632},
        {0.99, 0.00634},
        {1.0, 0.00634},
        {1.02, 0.00636},
        {1.05, 0.00638},
        {1.1, 0.00643},
        {1.15, 0.00647},
        {1.2, 0.00652},
        {1.25, 0.00647},
        {1.3, 0.00643},
        {1.35, 0.00639},
        {1.4, 0.00636},
        {1.45, 0.00633},
        {1.5, 0.00631},
        {1.55, 0.00630},
        {1.6, 0.00628},
        {1.65, 0.00627},
        {1.7, 0.00627},
        {1.75, 0.00626},
        {1.8, 0.00626},
        {1.85, 0.00626},
        {1.9, 0.00627},
        {1.95, 0.00627},
        {2.0, 0.00628},
        {2.05, 0.00629},
        {2.1, 0.00630},
        {2.15, 0.00631},
        {2.2, 0.00633},
        {2.25, 0.00634},
        {2.3, 0.00636},
        {2.35, 0.00638},
        {2.4, 0.00639},
        {2.45, 0.00637},
        {2.5, 0.00636},
        {2.55, 0.00634},
        {2.6, 0.00633},
        {2.65, 0.00632},
        {2.7, 0.00631},
        {2.75, 0.00630},
        {2.8, 0.00629},
        {2.85, 0.00628},
        {2.9, 0.00628},
        {2.95, 0.00627},
        {3.0, 0.00627},
        {3.05, 0.00626},
        {3.1, 0.00626},
        {3.15, 0.00626},
        {3.2, 0.00626},
        {3.25, 0.00626},
        {3.3, 0.00626},
        {3.35, 0.00627},
        {3.4, 0.00627},
        {3.45, 0.00627},
        {3.5, 0.00628},
        {3.55, 0.00628},
        {3.6, 0.00628},
        {3.65, 0.00629},
        {3.7, 0.00630},
        {3.75, 0.00630},
        {3.8, 0.00631},
        {3.85, 0.00632},
        {3.9, 0.00633},
        {3.95, 0.00633},
        {4.0, 0.00634},
        {4.05, 0.00633},
        {4.1, 0.00632},
        {4.15, 0.00631},
        {4.2, 0.00631},
        {4.25, 0.00630},
        {4.3, 0.00630},
        {4.35, 0.00629},
        {4.4, 0.00629},
        {4.45, 0.00628},
        {4.5, 0.00628},
        {4.55, 0.00627},
        {4.6, 0.00627},
        {4.65, 0.00627},
        {4.7, 0.00627},
        {4.75, 0.00627}
    };
    const double floor = crossingWidth();
    if (radius <= 0.0) {
        return floor;
    }
    if (radius < 0.05) {
        return -1.0;
    }
    if (radius < 0.2 || radius >= 4.8 || !crossingTableUsed()) {
        return floor;
    }
    const std::size_t count = std::size(table);
    for (std::size_t k = 0; k < count; ++k) {
        if (std::abs(radius - table[k].first) <= 1e-7) {
            return std::max(floor, table[k].second);
        }
        if (radius < table[k].first) {
            const double lower = k == 0 ? table[k].second : std::min(table[k - 1].second, table[k].second);
            return std::max(floor, lower);
        }
    }
    return floor;
}

/// The one face other than \a face across every edge of a side; null if there isn't one
TopoDS_Face faceAcross(
    const std::vector<TopoDS_Edge>& side,
    const TopoDS_Face& face,
    const TopTools_IndexedDataMapOfShapeListOfShape& facesOf
)
{
    TopoDS_Face across;
    for (const TopoDS_Edge& edge : side) {
        const TopTools_ListOfShape* faces = facesOf.Seek(edge);
        if (!faces || faces->Extent() != 2) {
            return {};
        }
        for (const TopoDS_Shape& other : *faces) {
            if (other.IsSame(face)) {
                continue;
            }
            if (!across.IsNull() && !across.IsSame(other)) {
                return {};
            }
            across = TopoDS::Face(other);
        }
    }
    return across;
}

TopoDS_Vertex commonVertex(const TopoDS_Edge& a, const TopoDS_Edge& b)
{
    TopoDS_Vertex vertex;
    TopExp::CommonVertex(a, b, vertex);
    return vertex;
}

/// The vertices two sides share: where they cross
std::vector<TopoDS_Vertex> crossings(const std::vector<TopoDS_Edge>& a, const std::vector<TopoDS_Edge>& b)
{
    TopTools_IndexedMapOfShape inA;
    TopTools_IndexedMapOfShape inB;
    for (const TopoDS_Edge& edge : a) {
        TopExp::MapShapes(edge, TopAbs_VERTEX, inA);
    }
    for (const TopoDS_Edge& edge : b) {
        TopExp::MapShapes(edge, TopAbs_VERTEX, inB);
    }
    std::vector<TopoDS_Vertex> shared;
    for (int i = 1; i <= inA.Extent(); ++i) {
        if (inB.Contains(inA(i))) {
            shared.push_back(TopoDS::Vertex(inA(i)));
        }
    }
    return shared;
}

/// A new edge with the same curves, tolerance and vertices: changed without changing \a edge
TopoDS_Edge copiedEdge(const TopoDS_Edge& edge)
{
    const TopoDS_Edge forward = TopoDS::Edge(edge.Oriented(TopAbs_FORWARD));
    TopoDS_Edge copy = TopoDS::Edge(forward.EmptyCopied());
    BRep_Builder builder;
    // The vertices as placed by the edge's location: Add stores them relative to the copy's
    // location, the edge's, so they come back the same (IsSame) through the copy
    for (TopoDS_Iterator it(forward, false, true); it.More(); it.Next()) {
        builder.Add(copy, it.Value());
    }
    return copy;
}

struct SliverCandidate
{
    TopoDS_Face face;
    std::vector<TopoDS_Edge> kept;   ///< the side that stays, as the joint
    std::vector<TopoDS_Edge> other;  ///< the side that goes
    TopoDS_Face keptAcross;          ///< the face across the kept side
    TopoDS_Face otherAcross;         ///< the face across the other side: it takes the joint
    std::vector<TopoDS_Vertex> ends; ///< the end vertices: where the sides cross
    double width = 0.0;
};

using JointRuns = std::vector<std::pair<std::vector<TopoDS_Edge>, std::vector<TopoDS_Edge>>>;

/** \a face rebuilt on its own surface: each run of edges in \a runs replaced by its joint,
 * oriented to run between the same two vertices, and each other edge \a swaps names by its one
 * replacement. Null if a run is not whole in the face or its joint does not chain */
TopoDS_Face faceWithJoints(
    const TopoDS_Face& face,
    const JointRuns& runs,
    const TopTools_DataMapOfShapeListOfShape& swaps,
    std::string& why
)
{
    const TopoDS_Face forward = TopoDS::Face(face.Oriented(TopAbs_FORWARD));
    // The runs and joints are placed as the result's explorer gives them: a face placed by a
    // location of its own would take them twice. A Boolean's new faces have none; refuse the rest
    if (!forward.Location().IsIdentity()) {
        why = "a wall with a location of its own";
        return {};
    }
    TopLoc_Location location;
    const Handle(Geom_Surface) surface = BRep_Tool::Surface(forward, location);
    BRep_Builder builder;
    TopoDS_Face rebuilt;
    builder.MakeFace(rebuilt, surface, location, BRep_Tool::Tolerance(forward));
    int found = 0;
    for (TopoDS_Iterator wires(forward, false, true); wires.More(); wires.Next()) {
        if (wires.Value().ShapeType() != TopAbs_WIRE) {
            builder.Add(rebuilt, wires.Value());
            continue;
        }
        const TopoDS_Wire& wire = TopoDS::Wire(wires.Value());
        std::vector<TopoDS_Edge> stored;
        for (TopoDS_Iterator edges(wire, false, true); edges.More(); edges.Next()) {
            stored.push_back(TopoDS::Edge(edges.Value()));
        }
        TopoDS_Wire next;
        builder.MakeWire(next);
        std::vector<bool> used(stored.size(), false);
        for (const auto& [run, joint] : runs) {
            // The run's edges as this wire stores them, and where the run starts in its direction
            std::vector<TopoDS_Edge> inWire;
            for (std::size_t k = 0; k < stored.size(); ++k) {
                for (const TopoDS_Edge& edge : run) {
                    if (stored[k].IsSame(edge)) {
                        inWire.push_back(stored[k]);
                        used[k] = true;
                    }
                }
            }
            if (inWire.empty()) {
                continue;
            }
            if (inWire.size() != run.size()) {
                why = "a side not whole in its wall's wire";
                return {};
            }
            ++found;
            TopoDS_Vertex start;
            for (const TopoDS_Edge& edge : inWire) {
                const TopoDS_Vertex first = TopExp::FirstVertex(edge, true);
                bool follows = false;
                for (const TopoDS_Edge& other : inWire) {
                    if (!other.IsSame(edge) && TopExp::LastVertex(other, true).IsSame(first)) {
                        follows = true;
                    }
                }
                if (!follows) {
                    start = first;
                }
            }
            if (start.IsNull()) {
                why = "a side with no start in its wall's wire";
                return {};
            }
            TopoDS_Vertex at = start;
            std::vector<bool> placed(joint.size(), false);
            for (std::size_t n = 0; n < joint.size(); ++n) {
                bool chained = false;
                for (std::size_t k = 0; k < joint.size() && !chained; ++k) {
                    if (placed[k]) {
                        continue;
                    }
                    TopoDS_Vertex first;
                    TopoDS_Vertex last;
                    TopExp::Vertices(joint[k], first, last);
                    if (first.IsSame(at)) {
                        builder.Add(next, joint[k].Oriented(TopAbs_FORWARD));
                        at = last;
                        placed[k] = chained = true;
                    }
                    else if (last.IsSame(at)) {
                        builder.Add(next, joint[k].Oriented(TopAbs_REVERSED));
                        at = first;
                        placed[k] = chained = true;
                    }
                }
                if (!chained) {
                    why = "a joint that does not chain from the side's start";
                    return {};
                }
            }
        }
        for (std::size_t k = 0; k < stored.size(); ++k) {
            if (used[k]) {
                continue;
            }
            const TopTools_ListOfShape* swap = swaps.Seek(stored[k]);
            if (swap && swap->Extent() == 1 && swap->First().ShapeType() == TopAbs_EDGE) {
                builder.Add(next, swap->First().Oriented(stored[k].Orientation()));
            }
            else {
                builder.Add(next, stored[k]);
            }
        }
        next.Closed(BRep_Tool::IsClosed(next));
        next.Orientation(wire.Orientation());
        builder.Add(rebuilt, next);
    }
    if (found != static_cast<int>(runs.size())) {
        why = "a side not found in its wall";
        return {};
    }
    return rebuilt;
}

/** Each joint's curve on \a face moved by whole periods to meet its neighbours' at their shared
 * vertices. A curve projected onto a periodic surface lands in the surface's first period; a wall's
 * own curves may lie in another, and the wire is then open on the surface though closed in space */
void alignJointCurves(const TopoDS_Face& face, const std::vector<TopoDS_Edge>& jointEdges)
{
    const Handle(Geom_Surface) surface = BRep_Tool::Surface(face);
    if (surface.IsNull() || (!surface->IsUPeriodic() && !surface->IsVPeriodic())) {
        return;
    }
    const double uPeriod = surface->IsUPeriodic() ? surface->UPeriod() : 0.0;
    const double vPeriod = surface->IsVPeriodic() ? surface->VPeriod() : 0.0;
    auto jointIndex = [&](const TopoDS_Edge& edge) {
        for (std::size_t k = 0; k < jointEdges.size(); ++k) {
            if (jointEdges[k].IsSame(edge)) {
                return static_cast<int>(k);
            }
        }
        return -1;
    };
    // The wall's own edges first, then joints already placed: a run of several joints is placed
    // from its ends inwards
    std::vector<bool> placed(jointEdges.size(), false);
    for (std::size_t pass = 0; pass < jointEdges.size(); ++pass) {
        bool progress = false;
        for (std::size_t k = 0; k < jointEdges.size(); ++k) {
            if (placed[k]) {
                continue;
            }
            const TopoDS_Edge& edge = jointEdges[k];
            double first = 0.0;
            double last = 0.0;
            const Handle(Geom2d_Curve) curve = BRep_Tool::CurveOnSurface(edge, face, first, last);
            if (curve.IsNull()) {
                placed[k] = progress = true;
                continue;
            }
            TopoDS_Vertex ends[2];
            TopExp::Vertices(edge, ends[0], ends[1]);
            bool found = false;
            gp_Vec2d shift;
            for (const TopoDS_Vertex& vertex : ends) {
                for (TopExp_Explorer it(face, TopAbs_EDGE); it.More() && !found; it.Next()) {
                    const TopoDS_Edge& other = TopoDS::Edge(it.Current());
                    const int index = jointIndex(other);
                    if (other.IsSame(edge) || (index >= 0 && !placed[index])
                        || BRep_Tool::IsClosed(other, face)) {
                        continue;
                    }
                    TopoDS_Vertex a;
                    TopoDS_Vertex b;
                    TopExp::Vertices(other, a, b);
                    if (!a.IsSame(vertex) && !b.IsSame(vertex)) {
                        continue;
                    }
                    double otherFirst = 0.0;
                    double otherLast = 0.0;
                    const Handle(Geom2d_Curve) otherCurve
                        = BRep_Tool::CurveOnSurface(other, face, otherFirst, otherLast);
                    if (otherCurve.IsNull()) {
                        continue;
                    }
                    const gp_Pnt2d there = otherCurve->Value(BRep_Tool::Parameter(vertex, other, face));
                    const gp_Pnt2d here = curve->Value(BRep_Tool::Parameter(vertex, edge, face));
                    const double du = uPeriod > 0.0
                        ? std::round((there.X() - here.X()) / uPeriod) * uPeriod
                        : 0.0;
                    const double dv = vPeriod > 0.0
                        ? std::round((there.Y() - here.Y()) / vPeriod) * vPeriod
                        : 0.0;
                    shift = gp_Vec2d(du, dv);
                    found = true;
                }
                if (found) {
                    break;
                }
            }
            if (!found) {
                continue;
            }
            if (shift.SquareMagnitude() > 0.0) {
                const Handle(Geom2d_Curve) moved = Handle(Geom2d_Curve)::DownCast(curve->Translated(shift));
                BRep_Builder builder;
                builder.UpdateEdge(edge, moved, face, BRep_Tool::Tolerance(edge));
                builder.Range(edge, face, first, last);
            }
            placed[k] = progress = true;
        }
        if (!progress) {
            break;
        }
    }
}

double faceArea(const TopoDS_Shape& face)
{
    GProp_GProps props;
    BRepGProp::SurfaceProperties(face, props);
    return props.Mass();
}

int countSolids(const TopoDS_Shape& shape)
{
    int count = 0;
    for (TopExp_Explorer it(shape, TopAbs_SOLID); it.More(); it.Next()) {
        ++count;
    }
    return count;
}

std::string mergeTolerantSliversMode()
{
#ifdef _MSC_VER
    char* value = nullptr;
    std::size_t size = 0;
    if (_dupenv_s(&value, &size, "FREECAD_CH_MERGE_SLIVERS") != 0 || !value) {
        return {};
    }
    std::string text(value);
    std::free(value);
    return text;
#else
    const char* value = std::getenv("FREECAD_CH_MERGE_SLIVERS");
    return value ? std::string(value) : std::string();
#endif
}

/** A narrow face of \a result that the crossing class merges, or the reason it doesn't (an empty
 * \a why: the face is a candidate) */
SliverCandidate crossingCandidate(
    const TopoDS_Face& face,
    const Owners& faceOwners,
    const Owners& edgeOwners,
    const TopTools_IndexedMapOfShape& inputVertices,
    const TopTools_IndexedDataMapOfShapeListOfShape& facesOfEdge,
    const TopTools_IndexedDataMapOfShapeListOfShape& facesOfVertex,
    std::string& why
)
{
    SliverCandidate candidate;
    // The cap gate: narrow on average (the strip gate let wider faces through)
    double perimeter = 0.0;
    for (TopExp_Explorer it(face, TopAbs_EDGE); it.More(); it.Next()) {
        perimeter += edgeLength(TopoDS::Edge(it.Current()));
    }
    if (perimeter <= 0.0 || 2.0 * faceArea(face) / perimeter > sliverGateWidth) {
        why = "wider than a cap";
        return candidate;
    }
    const auto owner = faceOwners.find(face);
    if (owner == faceOwners.end() || owner->second.size() != 1) {
        why = "not a piece of one input face";
        return candidate;
    }
    const int operand = owner->second.front();
    int wires = 0;
    TopoDS_Wire wire;
    for (TopoDS_Iterator it(face); it.More(); it.Next()) {
        if (it.Value().ShapeType() == TopAbs_WIRE) {
            ++wires;
            wire = TopoDS::Wire(it.Value());
        }
    }
    if (wires != 1) {
        why = "a face with a hole";
        return candidate;
    }
    std::vector<TopoDS_Edge> ring;
    for (BRepTools_WireExplorer it(wire, face); it.More(); it.Next()) {
        ring.push_back(it.Current());
    }
    // Old (0): its own operand's edges only; imprinted (1): another's only. A section edge (an image
    // of no input edge) is never an imprinted side: no banked merge has one (rule 3, RB206)
    std::vector<int> kind;
    for (const TopoDS_Edge& edge : ring) {
        const auto found = edgeOwners.find(edge);
        if (found == edgeOwners.end()) {
            why = "section side";
            return candidate;
        }
        const auto& list = found->second;
        const bool own = std::find(list.begin(), list.end(), operand) != list.end();
        if (own && list.size() > 1) {
            why = "an edge of both operands";
            return candidate;
        }
        kind.push_back(own ? 0 : 1);
    }
    const std::size_t n = ring.size();
    std::size_t changes = 0;
    std::size_t begin = 0;
    for (std::size_t k = 0; k < n; ++k) {
        if (kind[k] != kind[(k + n - 1) % n]) {
            ++changes;
            begin = k;
        }
    }
    if (changes != 2) {
        why = changes == 0 ? "no old and imprinted side" : "more than two sides";
        return candidate;
    }
    std::vector<TopoDS_Edge> oldSide;
    std::vector<TopoDS_Edge> newSide;
    for (std::size_t k = 0; k < n; ++k) {
        const std::size_t at = (begin + k) % n;
        (kind[at] == 0 ? oldSide : newSide).push_back(ring[at]);
    }
    if (!oneCurve(oldSide) || !oneCurve(newSide)) {
        why = "a side of two curves";
        return candidate;
    }
    for (const auto* side : {&oldSide, &newSide}) {
        for (std::size_t k = 0; k + 1 < side->size(); ++k) {
            const TopoDS_Vertex vertex = commonVertex((*side)[k], (*side)[k + 1]);
            const TopTools_ListOfShape* at = vertex.IsNull() ? nullptr : facesOfVertex.Seek(vertex);
            if (!at || at->Extent() != 2) {
                why = "a third face at a side's vertex";
                return candidate;
            }
        }
    }
    const std::vector<TopoDS_Vertex> crossing = crossings(oldSide, newSide);
    if (crossing.size() != 2) {
        why = "sides that do not cross at two vertices";
        return candidate;
    }
    const TopoDS_Face oldAcross = faceAcross(oldSide, face, facesOfEdge);
    const TopoDS_Face newAcross = faceAcross(newSide, face, facesOfEdge);
    if (oldAcross.IsNull() || newAcross.IsNull() || oldAcross.IsSame(newAcross)) {
        why = "not one face across each side";
        return candidate;
    }
    const double width = sideWidth(oldSide, newSide);
    const double constant = crossingConstant(capRadius(oldSide, newSide));
    if (constant < 0.0) {
        why = "cap radius under 0.05";
        return candidate;
    }
    if (width > constant + 1e-7) {
        why = "cap over its constant";
        return candidate;
    }
    // The faces across are walls of the face, standing on its plane (rule 5)
    const gp_Dir up = BRepAdaptor_Surface(face, false).Plane().Axis().Direction();
    if (!isWallOf(oldAcross, up) || !isWallOf(newAcross, up)) {
        why = "a face across that is not a wall";
        return candidate;
    }
    // They agree at the middle of the shorter side only: a banked dropped cap's walls differ by
    // 0.055 rad at its quarter points (RB205). Each side lies on the other's wall within the width
    const auto& along = sideLength(oldSide) <= sideLength(newSide) ? oldSide : newSide;
    const gp_Pnt middle = middlePoint(along);
    gp_Dir a;
    gp_Dir b;
    double da = 0.0;
    double db = 0.0;
    if (!normalNear(oldAcross, middle, a, da) || !normalNear(newAcross, middle, b, db)
        || a.Angle(b) > sliverNormalAngle) {
        why = "faces across that do not agree";
        return candidate;
    }
    const std::pair<const std::vector<TopoDS_Edge>*, const TopoDS_Face*> reaches[] = {
        {&oldSide, &newAcross},
        {&newSide, &oldAcross}
    };
    for (const auto& [side, across] : reaches) {
        gp_Dir normal;
        double distance = 0.0;
        if (!normalNear(*across, middlePoint(*side), normal, distance) || distance > width + 1e-7) {
            why = "faces across that do not agree";
            return candidate;
        }
    }
    // Each wall rises at least max(0.02, 2.5 w) from its side at the middle, on its surface (RB208;
    // less 1e-7, so that RB208's wall of exactly 0.02 passes in doubles)
    const double least = std::max(sliverWallHeight, 2.5 * width) - 1e-7;
    if (!risesFrom(oldAcross, middlePoint(oldSide), up, least, facesOfEdge)
        || !risesFrom(newAcross, middlePoint(newSide), up, least, facesOfEdge)) {
        why = "a short neighbour";
        return candidate;
    }
    for (const TopoDS_Vertex& vertex : crossing) {
        if (inputVertices.Contains(vertex)) {
            why = "an input's own crossing vertex";
            return candidate;
        }
    }
    // The imprinted side stays as the joint: Onshape reports the wall's line (RB112, RB205) and the
    // wall's spline (RB212), each the imprinted side
    candidate.face = face;
    candidate.ends = crossing;
    candidate.width = width;
    candidate.kept = newSide;
    candidate.other = oldSide;
    candidate.keptAcross = newAcross;
    candidate.otherAcross = oldAcross;
    why.clear();
    return candidate;
}

/// A strip of the strip class with square ends (rule 2): the face, its two sides and two ends
struct StripCandidate
{
    TopoDS_Face face;
    TopoDS_Edge old;       ///< A, the old side
    TopoDS_Edge imprinted; ///< B, the imprinted side
    TopoDS_Edge ends[2];   ///< the square end edges
    TopoDS_Face oldAcross;
    TopoDS_Face imprintedAcross;
    double width = 0.0;
    /// The side whose wall alone is tilted (0 A, 1 B), or -1 (ops#1215): beside a tilted wall
    /// each wall's curve of the joint is its own side's curve, not a projection
    int tiltedSide = -1;
    /// The walls passed the widened test (a tilt above 0.01 rad), not wallsAgree
    bool widened = false;
};

/// A strip joint's sides and their walls, whose curves it takes beside a tilted wall (ops#1215)
struct JointSides
{
    bool use = false;      ///< take the sides' curves
    bool widened = false;  ///< a strip whose walls passed the widened test
    TopoDS_Edge side[2];                ///< A and B, forward
    TopoDS_Face across[2];              ///< the walls across them, before the merge
    bool reversed[2] = {false, false};  ///< the side runs against the joint
};

/** Gives \a joint, on \a face (rebuilt from \a across, the same surface), the curve of \a side on
 * \a across: the straight segment between its ends in the surface's parameters, laid linearly
 * on the joint's range. False when \a face is not on \a across's surface or the side's curve
 * there is not a line; the caller projects instead */
bool takeSideCurve(
    const TopoDS_Edge& joint,
    const TopoDS_Face& face,
    const TopoDS_Edge& side,
    const TopoDS_Face& across,
    bool reversed
)
{
    TopLoc_Location atFace;
    TopLoc_Location atAcross;
    if (BRep_Tool::Surface(face, atFace) != BRep_Tool::Surface(across, atAcross)
        || !atFace.IsEqual(atAcross)) {
        return false;
    }
    if (BRepAdaptor_Curve2d(side, across).GetType() != GeomAbs_Line) {
        return false;
    }
    double first = 0.0;
    double last = 0.0;
    const Handle(Geom2d_Curve) curve = BRep_Tool::CurveOnSurface(side, across, first, last);
    if (curve.IsNull()) {
        return false;
    }
    gp_Pnt2d from = curve->Value(first);
    gp_Pnt2d to = curve->Value(last);
    if (reversed) {
        std::swap(from, to);
    }
    double start = 0.0;
    double end = 0.0;
    BRep_Tool::Range(joint, start, end);
    NCollection_Array1<gp_Pnt2d> poles(1, 2);
    poles(1) = from;
    poles(2) = to;
    NCollection_Array1<double> knots(1, 2);
    knots(1) = start;
    knots(2) = end;
    NCollection_Array1<int> mults(1, 2);
    mults(1) = 2;
    mults(2) = 2;
    BRep_Builder().UpdateEdge(
        joint,
        new Geom2d_BSplineCurve(poles, knots, mults, 1),
        face,
        BRep_Tool::Tolerance(joint)
    );
    return true;
}

/// Why a face is not strip-shaped at all, so the crossing class looks at it instead
const char* const notAStrip = "not a strip";

bool isLine(const TopoDS_Edge& edge)
{
    return BRepAdaptor_Curve(edge).GetType() == GeomAbs_Line;
}

/** The distance between two straight edges taken as lines, or -1 when they are not parallel to
 * 1e-7 over their length */
double lineGap(const TopoDS_Edge& a, const TopoDS_Edge& b)
{
    const gp_Lin la = BRepAdaptor_Curve(a).Line();
    const gp_Lin lb = BRepAdaptor_Curve(b).Line();
    double least = std::numeric_limits<double>::max();
    double most = 0.0;
    for (const auto& [edge, line] : {std::pair {a, lb}, std::pair {b, la}}) {
        TopoDS_Vertex first;
        TopoDS_Vertex last;
        TopExp::Vertices(edge, first, last);
        for (const TopoDS_Vertex& vertex : {first, last}) {
            const double distance = line.Distance(BRep_Tool::Pnt(vertex));
            least = std::min(least, distance);
            most = std::max(most, distance);
        }
    }
    return most - least <= 1e-7 ? (least + most) / 2.0 : -1.0;
}

/** Whether \a arc is a circular arc tangent to the straight edge \a side where they meet: the arc
 * of a run-out end (rule 2) */
bool tangentArc(const TopoDS_Edge& arc, const TopoDS_Edge& side)
{
    if (BRepAdaptor_Curve(arc).GetType() != GeomAbs_Circle) {
        return false;
    }
    const TopoDS_Vertex vertex = commonVertex(arc, side);
    if (vertex.IsNull()) {
        return false;
    }
    const gp_Vec a = tangentAt(arc, vertex);
    const gp_Vec b = tangentAt(side, vertex);
    if (a.Magnitude() < 1e-12 || b.Magnitude() < 1e-12) {
        return false;
    }
    const double angle = a.Angle(b);
    return std::min(angle, M_PI - angle) <= sliverNormalAngle;
}

/** The strip class's walls (rules 5): each face across a wall standing on \a face, their normals
 * agreeing at \a shorterMiddle, each side within \a gap of the other wall, each wall high enough.
 * Empty when they pass, else the reason */
std::string wallsAgree(
    const TopoDS_Face& face,
    const TopoDS_Face& oldAcross,
    const TopoDS_Face& imprintedAcross,
    const gp_Pnt& oldMiddle,
    const gp_Pnt& imprintedMiddle,
    const gp_Pnt& shorterMiddle,
    double gap,
    const TopTools_IndexedDataMapOfShapeListOfShape& facesOfEdge
)
{
    const gp_Dir up = BRepAdaptor_Surface(face, false).Plane().Axis().Direction();
    if (!isWallOf(oldAcross, up) || !isWallOf(imprintedAcross, up)) {
        return "a face across that is not a wall";
    }
    // The walls agree (parallel planes: the middle is any point); a fin top's face the other way
    gp_Dir a;
    gp_Dir b;
    double da = 0.0;
    double db = 0.0;
    if (!normalNear(oldAcross, shorterMiddle, a, da)
        || !normalNear(imprintedAcross, shorterMiddle, b, db) || a.Angle(b) > sliverNormalAngle) {
        return "faces across that do not agree";
    }
    const std::pair<gp_Pnt, const TopoDS_Face*> reaches[] = {
        {oldMiddle, &imprintedAcross},
        {imprintedMiddle, &oldAcross}
    };
    for (const auto& [point, across] : reaches) {
        gp_Dir normal;
        double distance = 0.0;
        if (!normalNear(*across, point, normal, distance) || distance > gap + 1e-7) {
            return "faces across that do not agree";
        }
    }
    const double least = std::max(sliverWallHeight, 2.5 * gap) - 1e-7;
    if (!risesFrom(oldAcross, oldMiddle, up, least, facesOfEdge)
        || !risesFrom(imprintedAcross, imprintedMiddle, up, least, facesOfEdge)) {
        return "a short neighbour";
    }
    return {};
}

/** The largest tilt from F's normal a square strip's wall may have (ops#1215): the vertical
 * walls' 0.01 rad, or the parameter MergeSliverStripTilt (rad), or FREECAD_CH_SLIVER_STRIP_TILT,
 * so the harness and the kit can replay a tilt the oracle banks
 * (notes/sliver-tilted-wall-1215.md section 2) */
double stripWallTilt()
{
#ifdef _MSC_VER
    char* value = nullptr;
    std::size_t size = 0;
    if (_dupenv_s(&value, &size, "FREECAD_CH_SLIVER_STRIP_TILT") == 0 && value) {
        const double tilt = std::atof(value);
        std::free(value);
        if (tilt > 0.0) {
            return std::min(tilt, 1.2);
        }
    }
#else
    if (const char* value = std::getenv("FREECAD_CH_SLIVER_STRIP_TILT")) {
        const double tilt = std::atof(value);
        if (tilt > 0.0) {
            return std::min(tilt, 1.2);
        }
    }
#endif
    const double tilt
        = App::GetApplication()
              .GetParameterGroupByPath("User parameter:BaseApp/Preferences/Mod/Part/Boolean")
              ->GetFloat("MergeSliverStripTilt", sliverNormalAngle);
    return tilt > 0.0 ? std::min(tilt, 1.2) : sliverNormalAngle;
}

/** Whether a wall of any surface extends at least \a height from \a foot, up or down along \a
 * up, walking up its own surface: each step goes up the wall's steepest direction and is projected
 * back onto it, and must stay inside the wall (or a face continuing it), gain its share of the
 * height, and keep the wall's tilt within \a tilt. On a vertical wall this is risesFrom's line
 * (notes/sliver-tilted-wall-1215.md section 2) */
bool risesOnSurface(
    const TopoDS_Face& wall,
    const gp_Pnt& foot,
    const gp_Dir& up,
    double height,
    double tilt,
    const TopTools_IndexedDataMapOfShapeListOfShape& facesOfEdge
)
{
    const std::vector<TopoDS_Face> faces = wallFaces(wall, facesOfEdge);
    const Handle(Geom_Surface) surface = BRep_Tool::Surface(wall);
    if (surface.IsNull()) {
        return false;
    }
    constexpr int steps = 16;
    const double step = height / steps;
    for (double sign : {1.0, -1.0}) {
        const gp_Vec rise = gp_Vec(up) * sign;
        gp_Pnt at = foot;
        bool inside = true;
        for (int k = 1; k <= steps && inside; ++k) {
            gp_Dir normal;
            double distance = 0.0;
            if (!normalNear(wall, at, normal, distance)
                || std::abs(normal.Dot(up)) > std::sin(tilt)) {
                inside = false;  // no normal, or the wall rolls past the tilt within the height
                break;
            }
            // up the wall: the rise less its part along the normal
            gp_Vec along = rise - gp_Vec(normal) * rise.Dot(gp_Vec(normal));
            const double climb = along.Dot(rise);
            if (along.Magnitude() < 1e-9 || climb < 0.1) {
                inside = false;  // the wall is about flat here: no wall
                break;
            }
            along *= step / climb;
            GeomAPI_ProjectPointOnSurf projection(at.Translated(along), surface);
            if (!projection.IsDone() || projection.NbPoints() == 0) {
                inside = false;
                break;
            }
            at = projection.NearestPoint();
            if (gp_Vec(foot, at).Dot(rise) < 0.9 * step * k) {
                inside = false;
                break;
            }
            inside = std::any_of(faces.begin(), faces.end(), [&](const TopoDS_Face& face) {
                BRepClass_FaceClassifier classifier(face, at, Precision::Confusion());
                const TopAbs_State state = classifier.State();
                return state == TopAbs_IN || state == TopAbs_ON;
            });
        }
        if (inside) {
            return true;
        }
    }
    return false;
}

/** The square strip's walls (rule 5 as notes/sliver-tilted-wall-1215.md section 2 widens it).
 * While stripWallTilt() is the vertical walls' 0.01 rad, or both walls are of the banked vertical
 * kinds, this is wallsAgree unchanged. Otherwise each wall is any surface whose outward normal
 * tilts from F's plane by at most the tilt at five points of its own side (ends, quarters,
 * middle), the normals' parts in F's plane point the same way at the sides' middles, each side
 * lies within \a gap of the other wall, and each wall extends high enough on its own surface
 * within the tilt.
 * Only one wall may be tilted (more than 0.01 rad at one of its points): \a tiltedSide is set to
 * its side (0 A, 1 B), else left at -1; \a widened says the widened test passed them. Empty when
 * they pass, else the reason */
std::string stripWallsAgree(
    const TopoDS_Face& face,
    const TopoDS_Face& oldAcross,
    const TopoDS_Face& imprintedAcross,
    const TopoDS_Edge& old,
    const TopoDS_Edge& imprinted,
    const gp_Pnt& oldMiddle,
    const gp_Pnt& imprintedMiddle,
    const gp_Pnt& shorterMiddle,
    double gap,
    const TopTools_IndexedDataMapOfShapeListOfShape& facesOfEdge,
    int& tiltedSide,
    bool& widened
)
{
    tiltedSide = -1;
    widened = false;
    const gp_Dir up = BRepAdaptor_Surface(face, false).Plane().Axis().Direction();
    const double tilt = stripWallTilt();
    if (tilt <= sliverNormalAngle || (isWallOf(oldAcross, up) && isWallOf(imprintedAcross, up))) {
        return wallsAgree(
            face,
            oldAcross,
            imprintedAcross,
            oldMiddle,
            imprintedMiddle,
            shorterMiddle,
            gap,
            facesOfEdge
        );
    }
    const TopoDS_Face* walls[2] = {&oldAcross, &imprintedAcross};
    const TopoDS_Edge* sides[2] = {&old, &imprinted};
    const gp_Pnt middles[2] = {oldMiddle, imprintedMiddle};
    gp_Vec inPlane[2];
    bool tilted[2] = {false, false};
    for (int k = 0; k < 2; ++k) {
        BRepAdaptor_Curve curve(*sides[k]);
        const double first = curve.FirstParameter();
        const double last = curve.LastParameter();
        for (const double share : {0.0, 0.25, 0.5, 0.75, 1.0}) {
            gp_Dir normal;
            double distance = 0.0;
            const gp_Pnt point = curve.Value(first + (last - first) * share);
            if (!normalNear(*walls[k], point, normal, distance)
                || std::abs(normal.Dot(up)) > std::sin(tilt)) {
                return "a face across that is not a wall";
            }
            tilted[k] = tilted[k] || std::abs(normal.Dot(up)) > std::sin(sliverNormalAngle);
        }
        gp_Dir normal;
        double distance = 0.0;
        if (!normalNear(*walls[k], middles[k], normal, distance)) {
            return "a face across that is not a wall";
        }
        inPlane[k] = gp_Vec(normal) - gp_Vec(up) * normal.Dot(up);
        if (inPlane[k].Magnitude() < 1e-9) {
            return "a face across that is not a wall";
        }
    }
    if (inPlane[0].Angle(inPlane[1]) > sliverNormalAngle) {
        return "faces across that do not agree";
    }
    // Beside two tilted walls Onshape's form is not banked (RB310 has one): the strip stays
    if (tilted[0] && tilted[1]) {
        return "two tilted faces across";
    }
    const std::pair<gp_Pnt, const TopoDS_Face*> reaches[] = {
        {oldMiddle, &imprintedAcross},
        {imprintedMiddle, &oldAcross}
    };
    for (const auto& [point, across] : reaches) {
        gp_Dir normal;
        double distance = 0.0;
        if (!normalNear(*across, point, normal, distance) || distance > gap + 1e-7) {
            return "faces across that do not agree";
        }
    }
    const double least = std::max(sliverWallHeight, 2.5 * gap) - 1e-7;
    if (!risesOnSurface(oldAcross, oldMiddle, up, least, tilt, facesOfEdge)
        || !risesOnSurface(imprintedAcross, imprintedMiddle, up, least, tilt, facesOfEdge)) {
        return "a short neighbour";
    }
    tiltedSide = tilted[0] ? 0 : (tilted[1] ? 1 : -1);
    widened = true;
    return {};
}

/** A narrow face of \a result that the strip class with square ends merges (RB135), or the reason
 * it doesn't: notAStrip when the face is not two parallel lines joined by two short edges */
StripCandidate stripCandidate(
    const TopoDS_Face& face,
    const Owners& faceOwners,
    const Owners& edgeOwners,
    const TopTools_IndexedDataMapOfShapeListOfShape& facesOfEdge,
    bool common,
    std::string& why
)
{
    StripCandidate candidate;
    int wires = 0;
    TopoDS_Wire wire;
    for (TopoDS_Iterator it(face); it.More(); it.Next()) {
        if (it.Value().ShapeType() == TopAbs_WIRE) {
            ++wires;
            wire = TopoDS::Wire(it.Value());
        }
    }
    std::vector<TopoDS_Edge> ring;
    if (wires == 1) {
        for (BRepTools_WireExplorer it(wire, face); it.More(); it.Next()) {
            ring.push_back(it.Current());
        }
    }
    if (ring.size() != 4) {
        why = notAStrip;
        return candidate;
    }
    // The long pair: two parallel lines, the other two edges no longer than the width
    int pair = -1;
    double gap = -1.0;
    for (int k = 0; k < 2; ++k) {
        if (!isLine(ring[k]) || !isLine(ring[k + 2])) {
            continue;
        }
        const double g = lineGap(ring[k], ring[k + 2]);
        if (g < 0.0) {
            continue;
        }
        if (pair < 0
            || std::min(edgeLength(ring[k]), edgeLength(ring[k + 2]))
                > std::min(edgeLength(ring[pair]), edgeLength(ring[pair + 2]))) {
            pair = k;
            gap = g;
        }
    }
    if (pair < 0) {
        why = notAStrip;
        return candidate;
    }
    const TopoDS_Edge& one = ring[pair];
    const TopoDS_Edge& two = ring[pair + 2];
    const TopoDS_Edge ends[2] = {ring[pair + 1], ring[(pair + 3) % 4]};
    if (std::min(edgeLength(one), edgeLength(two)) < gap * 10.0) {
        why = notAStrip;  // not long and narrow: no strip
        return candidate;
    }
    const auto owner = faceOwners.find(face);
    if (owner == faceOwners.end() || owner->second.size() != 1) {
        why = "not a piece of one input face";
        return candidate;
    }
    const int operand = owner->second.front();
    // One old side, one imprinted side (rule 3)
    int kinds[2] = {0, 0};
    for (int k = 0; k < 2; ++k) {
        const auto found = edgeOwners.find(k == 0 ? one : two);
        if (found == edgeOwners.end()) {
            why = "section side";
            return candidate;
        }
        const auto& list = found->second;
        const bool own = std::find(list.begin(), list.end(), operand) != list.end();
        if (own && list.size() > 1) {
            why = "an edge of both operands";
            return candidate;
        }
        kinds[k] = own ? 0 : 1;
    }
    if (kinds[0] == kinds[1]) {
        why = "no old and imprinted side";
        return candidate;
    }
    const TopoDS_Edge& old = kinds[0] == 0 ? one : two;
    const TopoDS_Edge& imprinted = kinds[0] == 0 ? two : one;
    if (std::min(edgeLength(one), edgeLength(two)) < stripLeastLength) {
        why = "short strip";
        return candidate;
    }
    if (gap > stripWidth + 1e-7) {
        why = "strip over its constant";
        return candidate;
    }
    int squareEnds = 0;
    int runOutEnds = 0;
    for (const TopoDS_Edge& end : ends) {
        if (isLine(end) && edgeLength(end) <= stripWidth + 1e-7) {
            ++squareEnds;
        }
        else if (tangentArc(end, imprinted)) {
            ++runOutEnds;
        }
    }
    if (squareEnds == 1 && runOutEnds == 1) {
        why = "mixed ends";  // one square, one run-out end: not banked (rule 2, case 29)
        return candidate;
    }
    if (squareEnds != 2) {
        why = "end not square";
        return candidate;
    }
    if (common) {
        why = "common strip";
        return candidate;
    }
    const TopoDS_Face oldAcross = faceAcross({old}, face, facesOfEdge);
    const TopoDS_Face imprintedAcross = faceAcross({imprinted}, face, facesOfEdge);
    if (oldAcross.IsNull() || imprintedAcross.IsNull() || oldAcross.IsSame(imprintedAcross)
        || faceAcross({ends[0]}, face, facesOfEdge).IsNull()
        || faceAcross({ends[1]}, face, facesOfEdge).IsNull()) {
        why = "not one face across each side";
        return candidate;
    }
    const gp_Pnt oldMiddle = middlePoint({old});
    const gp_Pnt imprintedMiddle = middlePoint({imprinted});
    int tiltedSide = -1;
    bool widened = false;
    why = stripWallsAgree(
        face,
        oldAcross,
        imprintedAcross,
        old,
        imprinted,
        oldMiddle,
        imprintedMiddle,
        edgeLength(old) <= edgeLength(imprinted) ? oldMiddle : imprintedMiddle,
        gap,
        facesOfEdge,
        tiltedSide,
        widened
    );
    if (!why.empty()) {
        return candidate;
    }
    candidate.face = face;
    candidate.old = old;
    candidate.imprinted = imprinted;
    candidate.ends[0] = ends[0];
    candidate.ends[1] = ends[1];
    candidate.oldAcross = oldAcross;
    candidate.imprintedAcross = imprintedAcross;
    candidate.width = gap;
    candidate.tiltedSide = tiltedSide;
    candidate.widened = widened;
    why.clear();
    return candidate;
}

/// The four corner vertices of a strip
std::vector<TopoDS_Vertex> stripCorners(const StripCandidate& strip)
{
    std::vector<TopoDS_Vertex> corners;
    for (const TopoDS_Edge& end : strip.ends) {
        TopoDS_Vertex first;
        TopoDS_Vertex last;
        TopExp::Vertices(end, first, last);
        corners.push_back(first);
        corners.push_back(last);
    }
    return corners;
}

/// Whether two shapes lists share a shape
bool shareAny(const std::vector<TopoDS_Shape>& a, const std::vector<TopoDS_Shape>& b)
{
    for (const TopoDS_Shape& x : a) {
        for (const TopoDS_Shape& y : b) {
            if (x.IsSame(y)) {
                return true;
            }
        }
    }
    return false;
}

/// One end of a neck, where its imprinted side B stops (rule 2)
struct NeckEnd
{
    TopoDS_Vertex v;       ///< B's vertex
    TopoDS_Edge square;    ///< the end edge of a square end, else null
    TopoDS_Vertex corner;  ///< A's vertex the end meets: a square end's, or a foot at A's end
    double param = 0.0;    ///< on A (taken forward): the foot or the corner
    gp_Pnt foot;           ///< the point on A that v merges with
};

/** A strip-class region inside a wider face, with at least one open end (RB207's neck): the
 * stretch of A between the two ends' feet, and B */
struct NeckCandidate
{
    TopoDS_Face face;
    TopoDS_Edge old;        ///< A
    TopoDS_Edge imprinted;  ///< B
    NeckEnd ends[2];        ///< at B's first and last vertex, B taken forward
    TopoDS_Face oldAcross;
    TopoDS_Face imprintedAcross;
    double width = 0.0;
    double low() const
    {
        return std::min(ends[0].param, ends[1].param);
    }
    double high() const
    {
        return std::max(ends[0].param, ends[1].param);
    }
};

constexpr double stripPairWidth = 0.0104;  // the largest strip constant (RB211): pairs are found within it

/// The straight edges of a face's outer wire, with their boxes grown for the pair search
std::vector<std::pair<TopoDS_Edge, Bnd_Box>> outerLines(const TopoDS_Face& face)
{
    std::vector<std::pair<TopoDS_Edge, Bnd_Box>> lines;
    const TopoDS_Wire outer = BRepTools::OuterWire(face);
    if (outer.IsNull()) {
        return lines;
    }
    for (TopExp_Explorer it(outer, TopAbs_EDGE); it.More(); it.Next()) {
        const TopoDS_Edge& edge = TopoDS::Edge(it.Current());
        if (BRep_Tool::Degenerated(edge) || !isLine(edge)) {
            continue;
        }
        Bnd_Box box;
        BRepBndLib::Add(edge, box);
        box.Enlarge(stripPairWidth + 1e-4);
        lines.emplace_back(edge, box);
    }
    return lines;
}

/** Whether a planar face's outer wire has two straight edges parallel within the pair width: the
 * cheap gate before a neck search, which reads no history */
bool hasLinePair(const TopoDS_Face& face)
{
    const auto lines = outerLines(face);
    for (std::size_t i = 0; i < lines.size(); ++i) {
        for (std::size_t j = i + 1; j < lines.size(); ++j) {
            if (lines[i].second.IsOut(lines[j].second)) {
                continue;
            }
            const double gap = lineGap(lines[i].first, lines[j].first);
            if (gap > 0.0 && gap <= stripPairWidth + 1e-7) {
                return true;
            }
        }
    }
    return false;
}

/** The necks of a planar face: pairs of a straight imprinted edge B and a straight old edge A of
 * its outer wire, parallel within the pair width and facing over F's own region, where B's ends are
 * square or open and at least one is open (rule 2; section 3, "by pairs"). Pairs left alone are
 * counted in \a left with their reason */
std::vector<NeckCandidate> neckCandidates(
    const TopoDS_Face& face,
    const Owners& faceOwners,
    const Owners& edgeOwners,
    const TopTools_IndexedDataMapOfShapeListOfShape& facesOfEdge,
    bool common,
    std::map<std::string, int>& left
)
{
    std::vector<NeckCandidate> necks;
    const auto owner = faceOwners.find(face);
    if (owner == faceOwners.end() || owner->second.size() != 1) {
        return necks;
    }
    const int operand = owner->second.front();
    const TopoDS_Face forward = TopoDS::Face(face.Oriented(TopAbs_FORWARD));
    const TopoDS_Wire outer = BRepTools::OuterWire(forward);
    if (outer.IsNull()) {
        return necks;
    }
    std::vector<TopoDS_Edge> ring;
    for (BRepTools_WireExplorer it(outer, forward); it.More(); it.Next()) {
        ring.push_back(it.Current());
    }
    if (ring.size() < 5) {
        return necks;  // four edges or fewer: the whole-face strip, or no neck
    }
    // 0 old, 1 imprinted, -1 neither (a section edge, or an edge of both operands)
    auto kindOf = [&](const TopoDS_Edge& edge) {
        const auto found = edgeOwners.find(edge);
        if (found == edgeOwners.end()) {
            return -1;
        }
        const auto& list = found->second;
        const bool own = std::find(list.begin(), list.end(), operand) != list.end();
        if (own) {
            return list.size() == 1 ? 0 : -1;
        }
        return 1;
    };
    const auto lines = outerLines(forward);
    // The edge before or after \a edge in the ring that meets it at \a vertex
    auto beside = [&](const TopoDS_Edge& edge, const TopoDS_Vertex& vertex) {
        const std::size_t n = ring.size();
        for (std::size_t k = 0; k < n; ++k) {
            if (!ring[k].IsSame(edge)) {
                continue;
            }
            for (const std::size_t j : {(k + n - 1) % n, (k + 1) % n}) {
                TopoDS_Vertex first;
                TopoDS_Vertex last;
                TopExp::Vertices(ring[j], first, last);
                if (!ring[j].IsSame(edge) && (first.IsSame(vertex) || last.IsSame(vertex))) {
                    return ring[j];
                }
            }
        }
        return TopoDS_Edge();
    };
    for (const auto& [imprinted, boxB] : lines) {
        if (kindOf(imprinted) != 1) {
            continue;
        }
        for (const auto& [old, boxA] : lines) {
            if (old.IsSame(imprinted) || boxA.IsOut(boxB) || kindOf(old) != 0) {
                continue;
            }
            const double gap = lineGap(old, imprinted);
            if (gap <= 0.0 || gap > stripPairWidth + 1e-7) {
                continue;
            }
            const TopoDS_Edge a = TopoDS::Edge(old.Oriented(TopAbs_FORWARD));
            const TopoDS_Edge b = TopoDS::Edge(imprinted.Oriented(TopAbs_FORWARD));
            BRepAdaptor_Curve curveA(a);
            const gp_Lin lineA = curveA.Line();
            const double a0 = curveA.FirstParameter();
            const double a1 = curveA.LastParameter();
            TopoDS_Vertex bv[2];
            TopExp::Vertices(b, bv[0], bv[1]);
            const double b0 = ElCLib::Parameter(lineA, BRep_Tool::Pnt(bv[0]));
            const double b1 = ElCLib::Parameter(lineA, BRep_Tool::Pnt(bv[1]));
            const double facing = std::min(a1, std::max(b0, b1)) - std::max(a0, std::min(b0, b1));
            if (facing <= 0.0) {
                continue;
            }
            // F lies between them: the point halfway across, at the middle of what they face
            const double middle = (std::min(a1, std::max(b0, b1)) + std::max(a0, std::min(b0, b1))) / 2;
            const gp_Pnt onA = ElCLib::Value(middle, lineA);
            const gp_Lin lineB = BRepAdaptor_Curve(b).Line();
            const gp_Pnt onB = ElCLib::Value(ElCLib::Parameter(lineB, onA), lineB);
            const gp_Pnt between((onA.XYZ() + onB.XYZ()) / 2.0);
            if (BRepClass_FaceClassifier(forward, between, gap / 4.0).State() != TopAbs_IN) {
                continue;
            }
            const gp_Vec towardB(onA, onB);
            if (towardB.Magnitude() < 1e-12) {
                continue;
            }
            // Each end of B: square, open, or neither
            NeckCandidate neck;
            int open = 0;
            int runOut = 0;
            std::string why;
            TopoDS_Vertex aEnds[2];
            TopExp::Vertices(a, aEnds[0], aEnds[1]);
            for (int k = 0; k < 2 && why.empty(); ++k) {
                NeckEnd& end = neck.ends[k];
                end.v = bv[k];
                const TopoDS_Edge next = beside(imprinted, bv[k]);
                if (next.IsNull()) {
                    why = "not a neck";
                    break;
                }
                TopoDS_Vertex first;
                TopoDS_Vertex last;
                TopExp::Vertices(next, first, last);
                const TopoDS_Vertex beyond = first.IsSame(bv[k]) ? last : first;
                const int atA = beyond.IsSame(aEnds[0]) ? 0 : (beyond.IsSame(aEnds[1]) ? 1 : -1);
                if (atA >= 0) {
                    if (isLine(next) && edgeLength(next) <= stripWidth + 1e-7) {
                        end.square = next;
                        end.corner = aEnds[atA];
                        end.param = atA == 0 ? a0 : a1;
                        end.foot = BRep_Tool::Pnt(aEnds[atA]);
                    }
                    else if (tangentArc(next, imprinted)) {
                        ++runOut;
                    }
                    else {
                        why = "end not square";
                    }
                    continue;
                }
                const gp_Pnt at = BRep_Tool::Pnt(bv[k]);
                const gp_Vec away(at, BRep_Tool::Pnt(beyond));
                const gp_Vec along = lineB.Direction();
                if (!isLine(next) || away.Magnitude() < 1e-12
                    || std::abs(away.Normalized().Dot(along)) > std::sin(sliverNormalAngle)
                    || away.Dot(towardB) <= 0.0) {
                    // An arc bending towards A runs out (RB211); one bending away is a rounded
                    // corner (row Q8)
                    if (tangentArc(next, imprinted) && away.Dot(towardB) < 0.0) {
                        ++runOut;
                    }
                    else {
                        why = "open end not square";
                    }
                    continue;
                }
                end.param = ElCLib::Parameter(lineA, at);
                if (end.param < a0 - 1e-7 || end.param > a1 + 1e-7) {
                    why = "A stops first";
                    continue;
                }
                if (std::abs(end.param - a0) <= 1e-7 || std::abs(end.param - a1) <= 1e-7) {
                    const int index = std::abs(end.param - a0) <= 1e-7 ? 0 : 1;
                    end.corner = aEnds[index];
                    end.param = index == 0 ? a0 : a1;
                    end.foot = BRep_Tool::Pnt(aEnds[index]);
                }
                else {
                    end.foot = ElCLib::Value(end.param, lineA);
                }
                ++open;
            }
            if (why == "not a neck" || (why.empty() && open == 0)) {
                continue;  // both square: the whole-face strip's (stripCandidate), or no end found
            }
            if (why.empty() && runOut > 0) {
                why = "mixed ends";
            }
            if (why.empty() && common) {
                why = "common strip";
            }
            if (why.empty() && gap > stripWidth + 1e-7) {
                why = "strip over its constant";
            }
            if (why.empty() && neck.high() - neck.low() < stripLeastLength) {
                why = "short strip";
            }
            if (why.empty()) {
                neck.oldAcross = faceAcross({old}, face, facesOfEdge);
                neck.imprintedAcross = faceAcross({imprinted}, face, facesOfEdge);
                bool across = !neck.oldAcross.IsNull() && !neck.imprintedAcross.IsNull()
                    && !neck.oldAcross.IsSame(neck.imprintedAcross);
                for (const NeckEnd& end : neck.ends) {
                    across = across
                        && (end.square.IsNull() || !faceAcross({end.square}, face, facesOfEdge).IsNull());
                }
                if (!across) {
                    why = "not one face across each side";
                }
            }
            if (why.empty()) {
                // In a neck, "A" is the stretch of the old edge inside S
                const double half = (neck.low() + neck.high()) / 2.0;
                const gp_Pnt oldMiddle = ElCLib::Value(half, lineA);
                const gp_Pnt imprintedMiddle = ElCLib::Value(ElCLib::Parameter(lineB, oldMiddle), lineB);
                why = wallsAgree(
                    face,
                    neck.oldAcross,
                    neck.imprintedAcross,
                    oldMiddle,
                    imprintedMiddle,
                    imprintedMiddle,
                    gap,
                    facesOfEdge
                );
            }
            if (!why.empty()) {
                ++left[why];
                continue;
            }
            neck.face = face;
            neck.old = old;
            neck.imprinted = imprinted;
            neck.width = gap;
            necks.push_back(neck);
        }
    }
    return necks;
}

}  // namespace

bool mergeTolerantSliversEnabled()
{
    const std::string mode = mergeTolerantSliversMode();
    if (mode == "on" || mode == "1") {
        return true;
    }
    if (mode == "off" || mode == "0") {
        return false;
    }
    return App::GetApplication()
        .GetParameterGroupByPath("User parameter:BaseApp/Preferences/Mod/Part/Boolean")
        ->GetBool("MergeTolerantSlivers", false);
}

namespace
{
std::mutex sliverMergeEventsMutex;
std::deque<SliverMergeEvent> sliverMergeEvents;
// A body's recompute after an edit: one per merging Boolean. An event that fell out is a miss,
// and a miss leaves the check as it is without the events
constexpr std::size_t sliverMergeEventsKept = 64;
}  // namespace

void recordSliverMerge(
    const SliverMerge& merge,
    const TopoDS_Shape& booleanResult,
    const TopoDS_Shape& finalResult
)
{
    if (merge.shape.IsNull() || booleanResult.IsNull() || finalResult.IsNull()) {
        return;
    }
    SliverMergeEvent event;
    // The Boolean's faces the merge replaced or removed, oriented as in their solids
    TopTools_MapOfShape seen;
    for (TopExp_Explorer it(booleanResult, TopAbs_FACE); it.More(); it.Next()) {
        if (merge.images.IsBound(it.Current()) && seen.Add(it.Current())) {
            event.originals.push_back(it.Current());
        }
    }
    TopTools_MapOfShape images;
    for (TopTools_DataMapOfShapeListOfShape::Iterator it(merge.images); it.More(); it.Next()) {
        if (it.Key().ShapeType() != TopAbs_FACE) {
            continue;
        }
        for (const TopoDS_Shape& image : it.Value()) {
            images.Add(image);
        }
    }
    TopTools_MapOfShape found;
    for (TopExp_Explorer it(finalResult, TopAbs_FACE); it.More(); it.Next()) {
        if (images.Contains(it.Current()) && found.Add(it.Current())) {
            event.merged.push_back(it.Current());
        }
    }
    if (event.originals.empty() || event.merged.empty() || found.Extent() != images.Extent()) {
        return;
    }
    std::lock_guard<std::mutex> lock(sliverMergeEventsMutex);
    sliverMergeEvents.push_back(std::move(event));
    while (sliverMergeEvents.size() > sliverMergeEventsKept) {
        sliverMergeEvents.pop_front();
    }
}

std::vector<SliverMergeEvent> recentSliverMerges()
{
    std::lock_guard<std::mutex> lock(sliverMergeEventsMutex);
    return {sliverMergeEvents.begin(), sliverMergeEvents.end()};
}

SliverMerge mergeTolerantSlivers(
    const TopoDS_Shape& result,
    const std::vector<TopoShape>& inputs,
    BRepBuilderAPI_MakeShape& maker,
    const std::function<bool(const TopoDS_Shape&)>& check
)
{
    SliverMerge merge;
    if (result.IsNull()) {
        return merge;
    }
    // Vertices whose tolerance the merge may raise, with what it was, to put back on an undo
    std::vector<std::pair<TopoDS_Vertex, double>> raised;
    // Newest first: a vertex two joints share was recorded twice, its first value last
    auto putBack = [&raised]() {
        for (auto it = raised.rbegin(); it != raised.rend(); ++it) {
            Handle(BRep_TVertex)::DownCast(it->first.TShape())->Tolerance(it->second);
        }
    };
    try {
        // The gate: planar, few edges, narrow on average. Every other face pays this pass only
        std::vector<TopoDS_Face> narrow;
        std::vector<TopoDS_Face> pairFaces;  // planar faces with a pair of close parallel lines
        TopTools_IndexedMapOfShape faces;
        TopExp::MapShapes(result, TopAbs_FACE, faces);
        for (int i = 1; i <= faces.Extent(); ++i) {
            const TopoDS_Face& face = TopoDS::Face(faces(i));
            if (BRepAdaptor_Surface(face, false).GetType() != GeomAbs_Plane) {
                continue;
            }
            // A neck hides in a wide face (RB207): found by pairs of lines, whatever the face's size
            if (hasLinePair(face)) {
                pairFaces.push_back(face);
            }
            int edges = 0;
            double perimeter = 0.0;
            for (TopExp_Explorer it(face, TopAbs_EDGE); it.More() && edges <= 16; it.Next()) {
                ++edges;
                perimeter += edgeLength(TopoDS::Edge(it.Current()));
            }
            if (edges > 16 || perimeter <= 0.0) {
                continue;
            }
            if (2.0 * faceArea(face) / perimeter <= stripGateWidth) {
                narrow.push_back(face);
            }
        }
        if (narrow.empty() && pairFaces.empty()) {
            return merge;
        }

        Owners edgeOwners;
        Owners faceOwners;
        collectOwners(inputs, maker, TopAbs_EDGE, edgeOwners);
        collectOwners(inputs, maker, TopAbs_FACE, faceOwners);
        TopTools_IndexedMapOfShape inputVertices;
        for (const TopoShape& input : inputs) {
            TopExp::MapShapes(input.getShape(), TopAbs_VERTEX, inputVertices);
        }
        TopTools_IndexedDataMapOfShapeListOfShape facesOfEdge;
        TopTools_IndexedDataMapOfShapeListOfShape facesOfVertex;
        TopExp::MapShapesAndUniqueAncestors(result, TopAbs_EDGE, TopAbs_FACE, facesOfEdge);
        TopExp::MapShapesAndUniqueAncestors(result, TopAbs_VERTEX, TopAbs_FACE, facesOfVertex);

        // A Common takes the crossing class only (RB210: a strip there becomes a plain box)
        const auto* boolean = dynamic_cast<const BRepAlgoAPI_BooleanOperation*>(&maker);
        const bool common = boolean && boolean->Operation() == BOPAlgo_COMMON;
        std::vector<SliverCandidate> candidates;
        std::vector<StripCandidate> strips;
        for (const TopoDS_Face& face : narrow) {
            std::string why;
            StripCandidate strip
                = stripCandidate(face, faceOwners, edgeOwners, facesOfEdge, common, why);
            if (why.empty()) {
                strips.push_back(strip);
                continue;
            }
            if (why != notAStrip) {
                ++merge.left[why];
                continue;
            }
            why.clear();
            SliverCandidate candidate = crossingCandidate(
                face,
                faceOwners,
                edgeOwners,
                inputVertices,
                facesOfEdge,
                facesOfVertex,
                why
            );
            if (why.empty()) {
                candidates.push_back(candidate);
            }
            else {
                ++merge.left[why];
            }
        }

        std::vector<NeckCandidate> necks;
        for (const TopoDS_Face& face : pairFaces) {
            const std::vector<NeckCandidate> found
                = neckCandidates(face, faceOwners, edgeOwners, facesOfEdge, common, merge.left);
            necks.insert(necks.end(), found.begin(), found.end());
        }

        // No shared ends: two candidates meeting at an end vertex are both left alone, since the
        // two merges would move one vertex to two places (rule 6, case 16). One merge per face: a
        // candidate across from another, or sharing its joint, stays too
        std::vector<SliverCandidate> chosen;
        for (std::size_t k = 0; k < candidates.size(); ++k) {
            const SliverCandidate& candidate = candidates[k];
            bool shared = false;
            bool clash = false;
            for (std::size_t j = 0; j < candidates.size(); ++j) {
                if (j == k) {
                    continue;
                }
                clash = clash || candidates[j].keptAcross.IsSame(candidate.face)
                    || candidates[j].otherAcross.IsSame(candidate.face);
                for (const TopoDS_Vertex& end : candidate.ends) {
                    for (const TopoDS_Vertex& other : candidates[j].ends) {
                        shared = shared || end.IsSame(other);
                    }
                }
            }
            for (const SliverCandidate& taken : chosen) {
                for (const TopoDS_Edge& edge : candidate.kept) {
                    for (const TopoDS_Edge& other : taken.kept) {
                        clash = clash || edge.IsSame(other);
                    }
                }
            }
            if (shared) {
                ++merge.left["shared end"];
                continue;
            }
            if (clash) {
                ++merge.left["a sliver beside another"];
                continue;
            }
            chosen.push_back(candidate);
        }
        // The strips: no shared corner with another candidate (rule 6), and no face shared with
        // another candidate's (one merge per face); a crossing candidate beside a strip stays too
        auto stripShapes = [](const StripCandidate& strip) {
            return std::vector<TopoDS_Shape> {
                strip.face,
                strip.oldAcross,
                strip.imprintedAcross
            };
        };
        auto crossingShapes = [](const SliverCandidate& candidate) {
            return std::vector<TopoDS_Shape> {
                candidate.face,
                candidate.keptAcross,
                candidate.otherAcross
            };
        };
        auto corners = [](const StripCandidate& strip) {
            const std::vector<TopoDS_Vertex> vertices = stripCorners(strip);
            return std::vector<TopoDS_Shape>(vertices.begin(), vertices.end());
        };
        std::vector<StripCandidate> chosenStrips;
        for (std::size_t k = 0; k < strips.size(); ++k) {
            bool shared = false;
            bool clash = false;
            for (std::size_t j = 0; j < strips.size(); ++j) {
                if (j != k) {
                    shared = shared || shareAny(corners(strips[k]), corners(strips[j]));
                    clash = clash || shareAny(stripShapes(strips[k]), stripShapes(strips[j]));
                }
            }
            for (const SliverCandidate& candidate : candidates) {
                const std::vector<TopoDS_Shape> ends(candidate.ends.begin(), candidate.ends.end());
                shared = shared || shareAny(corners(strips[k]), ends);
                clash = clash || shareAny(stripShapes(strips[k]), crossingShapes(candidate));
            }
            if (shared) {
                ++merge.left["shared end"];
            }
            else if (clash) {
                ++merge.left["a sliver beside another"];
            }
            else {
                chosenStrips.push_back(strips[k]);
            }
        }
        chosen.erase(
            std::remove_if(
                chosen.begin(),
                chosen.end(),
                [&](const SliverCandidate& candidate) {
                    const std::vector<TopoDS_Shape> ends(candidate.ends.begin(), candidate.ends.end());
                    for (const StripCandidate& strip : strips) {
                        if (shareAny(corners(strip), ends)) {
                            ++merge.left["shared end"];
                            return true;
                        }
                        if (shareAny(stripShapes(strip), crossingShapes(candidate))) {
                            ++merge.left["a sliver beside another"];
                            return true;
                        }
                    }
                    return false;
                }
            ),
            chosen.end()
        );
        // The necks: no shared end (a vertex, or a foot at one point) with another candidate, no B
        // and no overlapping stretch of A shared with another neck, no face shared with a strip or
        // a crossing candidate (rule 6; one merge per face). Necks of one face on one A may stay
        auto neckEnds = [](const NeckCandidate& neck) {
            std::vector<TopoDS_Shape> ends;
            for (const NeckEnd& end : neck.ends) {
                ends.push_back(end.v);
                if (!end.corner.IsNull()) {
                    ends.push_back(end.corner);
                }
            }
            return ends;
        };
        auto neckShapes = [](const NeckCandidate& neck) {
            return std::vector<TopoDS_Shape> {neck.face, neck.oldAcross, neck.imprintedAcross};
        };
        std::vector<NeckCandidate> chosenNecks;
        for (std::size_t k = 0; k < necks.size(); ++k) {
            const NeckCandidate& neck = necks[k];
            bool shared = false;
            bool clash = false;
            for (std::size_t j = 0; j < necks.size(); ++j) {
                if (j == k) {
                    continue;
                }
                const NeckCandidate& other = necks[j];
                shared = shared || shareAny(neckEnds(neck), neckEnds(other));
                for (const NeckEnd& end : neck.ends) {
                    for (const NeckEnd& otherEnd : other.ends) {
                        shared = shared || end.foot.Distance(otherEnd.foot) <= 1e-7;
                    }
                }
                clash = clash || other.imprinted.IsSame(neck.imprinted)
                    || (other.old.IsSame(neck.old) && other.low() < neck.high()
                        && neck.low() < other.high());
            }
            for (const StripCandidate& strip : strips) {
                shared = shared || shareAny(neckEnds(neck), corners(strip));
                clash = clash || shareAny(neckShapes(neck), stripShapes(strip));
            }
            for (const SliverCandidate& candidate : candidates) {
                const std::vector<TopoDS_Shape> ends(candidate.ends.begin(), candidate.ends.end());
                shared = shared || shareAny(neckEnds(neck), ends);
                clash = clash || shareAny(neckShapes(neck), crossingShapes(candidate));
            }
            if (shared) {
                ++merge.left["shared end"];
            }
            else if (clash) {
                ++merge.left["a sliver beside another"];
            }
            else {
                chosenNecks.push_back(neck);
            }
        }
        // ... and the strips and crossing candidates beside a neck stay too
        auto besideANeck = [&](const std::vector<TopoDS_Shape>& ends, const std::vector<TopoDS_Shape>& shapes) {
            for (const NeckCandidate& neck : necks) {
                if (shareAny(neckEnds(neck), ends)) {
                    ++merge.left["shared end"];
                    return true;
                }
                if (shareAny(neckShapes(neck), shapes)) {
                    ++merge.left["a sliver beside another"];
                    return true;
                }
            }
            return false;
        };
        chosenStrips.erase(
            std::remove_if(
                chosenStrips.begin(),
                chosenStrips.end(),
                [&](const StripCandidate& strip) { return besideANeck(corners(strip), stripShapes(strip)); }
            ),
            chosenStrips.end()
        );
        chosen.erase(
            std::remove_if(
                chosen.begin(),
                chosen.end(),
                [&](const SliverCandidate& candidate) {
                    const std::vector<TopoDS_Shape> ends(candidate.ends.begin(), candidate.ends.end());
                    return besideANeck(ends, crossingShapes(candidate));
                }
            ),
            chosen.end()
        );
        if (chosen.empty() && chosenStrips.empty() && chosenNecks.empty()) {
            for (const auto& [why, count] : merge.left) {
                FC_LOG("Boolean: " << count << " narrow faces left: " << why);
            }
            return merge;
        }

        // The joints are new edges: nothing of the result or the inputs changes in place
        Handle(BRepTools_ReShape) reshape = new BRepTools_ReShape;
        TopTools_DataMapOfShapeListOfShape images;
        TopTools_DataMapOfShapeListOfShape swaps;
        std::vector<std::pair<TopoDS_Face, JointRuns>> takers;
        std::vector<std::vector<TopoDS_Edge>> joints;
        double removedArea = 0.0;
        double jointArea = 0.0;
        double before = 0.0;
        TopTools_IndexedMapOfShape neighbours;
        for (const SliverCandidate& candidate : chosen) {
            std::vector<TopoDS_Edge> joint;
            TopTools_ListOfShape jointList;
            for (const TopoDS_Edge& edge : candidate.kept) {
                joint.push_back(copiedEdge(edge));
                jointList.Append(joint.back());
                TopTools_ListOfShape one;
                one.Append(joint.back());
                images.Bind(edge, one);
                swaps.Bind(edge, one);
                reshape->Replace(edge.Oriented(TopAbs_FORWARD), joint.back());
                jointArea += candidate.width * edgeLength(edge);
            }
            // The old side goes. The joint is named from the kept side alone: with both sides as
            // its sources, from two operands, it would take neither name and a reference to the
            // kept edge would break (review r1, T1). A reference to the old side breaks loudly
            for (const TopoDS_Edge& edge : candidate.other) {
                images.Bind(edge, TopTools_ListOfShape());
            }
            for (std::size_t k = 0; k + 1 < candidate.other.size(); ++k) {
                const TopoDS_Vertex inner = commonVertex(candidate.other[k], candidate.other[k + 1]);
                if (!inner.IsNull() && !images.IsBound(inner)) {
                    images.Bind(inner, TopTools_ListOfShape());
                }
            }
            images.Bind(candidate.face, TopTools_ListOfShape());
            reshape->Remove(candidate.face);
            removedArea += faceArea(candidate.face);
            joints.push_back(joint);
            auto taker = std::find_if(takers.begin(), takers.end(), [&](const auto& entry) {
                return entry.first.IsSame(candidate.otherAcross);
            });
            if (taker == takers.end()) {
                takers.push_back({candidate.otherAcross, {}});
                taker = std::prev(takers.end());
            }
            taker->second.push_back({candidate.other, joint});
            for (const TopoDS_Face& neighbour : {candidate.keptAcross, candidate.otherAcross}) {
                if (!neighbours.Contains(neighbour)) {
                    neighbours.Add(neighbour);
                    before += faceArea(neighbour);
                }
            }
        }
        TopTools_IndexedMapOfShape rebuiltFaces;
        for (const auto& [face, runs] : takers) {
            std::string why;
            const TopoDS_Face rebuilt = faceWithJoints(face, runs, swaps, why);
            if (rebuilt.IsNull()) {
                merge = SliverMerge();
                merge.undone = true;
                FC_WARN(
                    "Boolean: " << chosen.size()
                                << " tolerant slivers kept: a joint does not close its face (" << why
                                << ")"
                );
                return merge;
            }
            // Each joint on the face it now bounds: a curve there, a tolerance that reaches it
            for (const auto& [run, joint] : runs) {
                for (const TopoDS_Edge& edge : joint) {
                    TopoDS_Vertex first;
                    TopoDS_Vertex last;
                    TopExp::Vertices(edge, first, last);
                    for (const TopoDS_Vertex& vertex : {first, last}) {
                        raised.emplace_back(vertex, BRep_Tool::Tolerance(vertex));
                    }
                    ShapeFix_Edge().FixAddPCurve(edge, rebuilt, false, sliverCrossingWidth);
                    double reach = BRep_Tool::Tolerance(edge);
                    for (const gp_Pnt& point : sidePoints({edge}, sliverSamples)) {
                        gp_Dir normal;
                        double distance = 0.0;
                        if (normalNear(rebuilt, point, normal, distance)) {
                            reach = std::max(reach, distance * sliverMargin);
                        }
                    }
                    BRep_Builder().UpdateEdge(edge, reach);
                    BRepLib::SameParameter(edge, reach);
                    // A vertex's tolerance is at least that of every edge ending at it (N3)
                    const double edgeTolerance = BRep_Tool::Tolerance(edge);
                    for (const TopoDS_Vertex& vertex : {first, last}) {
                        if (BRep_Tool::Tolerance(vertex) < edgeTolerance) {
                            BRep_Builder().UpdateVertex(vertex, edgeTolerance);
                        }
                    }
                }
            }
            std::vector<TopoDS_Edge> faceJoints;
            for (const auto& [run, joint] : runs) {
                faceJoints.insert(faceJoints.end(), joint.begin(), joint.end());
            }
            alignJointCurves(rebuilt, faceJoints);
            TopTools_ListOfShape list;
            list.Append(rebuilt);
            images.Bind(face, list);
            rebuiltFaces.Add(rebuilt);
            reshape->Replace(face.Oriented(TopAbs_FORWARD), rebuilt);
        }
        // The strips (RB135's dropped form): the face goes, its ends collapse to a vertex at their
        // middles, and its two sides become one edge on the midline between the walls. The walls
        // and the end faces keep their surfaces; every edge ending at a corner ends at the new
        // vertex, its curve unchanged. Beside a tilted wall (ops#1215; RB310's midline form) each
        // wall's curve of the joint is its own side's: a projection of the midline onto a tilted
        // wall lies off its foot and would leave the wall's wire open
        std::vector<TopoDS_Edge> middles;
        std::vector<double> middleWidths;
        std::vector<JointSides> middleSides;
        std::vector<TopoDS_Vertex> stripVertices;
        TopTools_IndexedMapOfShape cornerFaces;
        for (const StripCandidate& strip : chosenStrips) {
            TopoDS_Vertex merged[2];
            TopoDS_Vertex corner[2][2];
            for (int k = 0; k < 2; ++k) {
                TopExp::Vertices(strip.ends[k], corner[k][0], corner[k][1]);
                const gp_Pnt p = BRep_Tool::Pnt(corner[k][0]);
                const gp_Pnt q = BRep_Tool::Pnt(corner[k][1]);
                const double tolerance = sliverMargin * p.Distance(q) / 2.0
                    + std::max(BRep_Tool::Tolerance(corner[k][0]), BRep_Tool::Tolerance(corner[k][1]));
                BRep_Builder().MakeVertex(
                    merged[k],
                    gp_Pnt((p.XYZ() + q.XYZ()) / 2.0),
                    tolerance
                );
                TopTools_ListOfShape one;
                one.Append(merged[k]);
                for (const TopoDS_Vertex& vertex : corner[k]) {
                    reshape->Replace(vertex.Oriented(TopAbs_FORWARD), merged[k].Oriented(TopAbs_FORWARD));
                    images.Bind(vertex, one);
                    if (const TopTools_ListOfShape* at = facesOfVertex.Seek(vertex)) {
                        for (const TopoDS_Shape& face : *at) {
                            if (!face.IsSame(strip.face)) {
                                cornerFaces.Add(face);
                            }
                        }
                    }
                }
                stripVertices.push_back(merged[k]);
            }
            auto endOf = [&](const TopoDS_Vertex& vertex) {
                for (int k = 0; k < 2; ++k) {
                    if (vertex.IsSame(corner[k][0]) || vertex.IsSame(corner[k][1])) {
                        return k;
                    }
                }
                return -1;
            };
            const TopoDS_Edge old = TopoDS::Edge(strip.old.Oriented(TopAbs_FORWARD));
            const TopoDS_Edge imprinted = TopoDS::Edge(strip.imprinted.Oriented(TopAbs_FORWARD));
            const int start = endOf(TopExp::FirstVertex(old));
            const int imprintedStart = endOf(TopExp::FirstVertex(imprinted));
            if (start < 0 || imprintedStart < 0) {
                throw Standard_Failure("a strip side that does not end at its ends");
            }
            TopoDS_Edge middle = BRepBuilderAPI_MakeEdge(merged[start], merged[1 - start]).Edge();
            BRep_Builder().UpdateEdge(middle, sliverMargin * strip.width / 2.0);
            TopTools_ListOfShape one;
            one.Append(middle);
            reshape->Replace(old, middle);
            reshape->Replace(
                imprinted,
                imprintedStart == start ? middle : TopoDS::Edge(middle.Reversed())
            );
            images.Bind(strip.old, one);
            images.Bind(strip.imprinted, one);
            for (const TopoDS_Edge& end : strip.ends) {
                reshape->Remove(end.Oriented(TopAbs_FORWARD));
                images.Bind(end, TopTools_ListOfShape());
            }
            reshape->Remove(strip.face);
            images.Bind(strip.face, TopTools_ListOfShape());
            removedArea += faceArea(strip.face);
            jointArea += strip.width * edgeLength(middle);
            middles.push_back(middle);
            middleWidths.push_back(strip.width);
            JointSides sides;
            sides.use = strip.tiltedSide >= 0;
            sides.widened = strip.widened;
            sides.side[0] = old;
            sides.side[1] = imprinted;
            sides.across[0] = strip.oldAcross;
            sides.across[1] = strip.imprintedAcross;
            sides.reversed[1] = imprintedStart != start;
            middleSides.push_back(sides);
        }
        // The necks (RB207's dropped form): each end's v and its foot on A (or A's corner) become one
        // vertex at their middle. A is cut at the feet; its stretch inside S and B become one edge on
        // the midline between the walls. F loses S: what is left is one face or several, each an
        // image of P. Every other edge that ended at v ends at the new vertex, its curve unchanged
        int extraFaces = 0;
        {
            BRep_Builder builder;
            auto addNeighbour = [&](const TopoDS_Shape& face) {
                if (!neighbours.Contains(face)) {
                    neighbours.Add(face);
                    before += faceArea(face);
                }
            };
            std::vector<std::array<TopoDS_Vertex, 2>> mergedOf(chosenNecks.size());
            for (std::size_t n = 0; n < chosenNecks.size(); ++n) {
                const NeckCandidate& neck = chosenNecks[n];
                for (int k = 0; k < 2; ++k) {
                    const NeckEnd& end = neck.ends[k];
                    const gp_Pnt p = BRep_Tool::Pnt(end.v);
                    double tolerance = BRep_Tool::Tolerance(end.v);
                    if (!end.corner.IsNull()) {
                        tolerance = std::max(tolerance, BRep_Tool::Tolerance(end.corner));
                    }
                    tolerance += sliverMargin * p.Distance(end.foot) / 2.0;
                    TopoDS_Vertex merged;
                    builder.MakeVertex(merged, gp_Pnt((p.XYZ() + end.foot.XYZ()) / 2.0), tolerance);
                    TopTools_ListOfShape one;
                    one.Append(merged);
                    for (const TopoDS_Vertex& vertex : {end.v, end.corner}) {
                        if (vertex.IsNull()) {
                            continue;
                        }
                        reshape->Replace(vertex.Oriented(TopAbs_FORWARD), merged.Oriented(TopAbs_FORWARD));
                        images.Bind(vertex, one);
                        if (const TopTools_ListOfShape* at = facesOfVertex.Seek(vertex)) {
                            for (const TopoDS_Shape& face : *at) {
                                addNeighbour(face);
                            }
                        }
                    }
                    if (!end.square.IsNull()) {
                        reshape->Remove(end.square.Oriented(TopAbs_FORWARD));
                        images.Bind(end.square, TopTools_ListOfShape());
                    }
                    mergedOf[n][k] = merged;
                    stripVertices.push_back(merged);
                }
                for (const TopoDS_Face& face : {neck.face, neck.oldAcross, neck.imprintedAcross}) {
                    addNeighbour(face);
                }
                const double area = neck.width * (neck.high() - neck.low());
                before -= area;  // F's area counts S, which goes
                removedArea += area;
                jointArea += area;
            }
            // Each A: its pieces outside S (-1) and the middles (their neck's index), in A's
            // direction
            std::vector<std::pair<TopoDS_Edge, std::vector<std::pair<TopoDS_Edge, int>>>> sequences;
            std::vector<bool> cut(chosenNecks.size(), false);
            for (std::size_t n = 0; n < chosenNecks.size(); ++n) {
                if (cut[n]) {
                    continue;
                }
                std::vector<std::size_t> onA;
                for (std::size_t j = n; j < chosenNecks.size(); ++j) {
                    if (chosenNecks[j].old.IsSame(chosenNecks[n].old)) {
                        onA.push_back(j);
                        cut[j] = true;
                    }
                }
                std::sort(onA.begin(), onA.end(), [&](std::size_t x, std::size_t y) {
                    return chosenNecks[x].low() < chosenNecks[y].low();
                });
                const TopoDS_Edge a = TopoDS::Edge(chosenNecks[n].old.Oriented(TopAbs_FORWARD));
                BRepAdaptor_Curve curve(a);
                TopoDS_Vertex first;
                TopoDS_Vertex last;
                TopExp::Vertices(a, first, last);
                auto pieceOf = [&](const TopoDS_Vertex& from, const TopoDS_Vertex& to, double p, double q) {
                    TopoDS_Edge piece = TopoDS::Edge(a.EmptyCopied());
                    builder.Add(piece, from.Oriented(TopAbs_FORWARD));
                    builder.Add(piece, to.Oriented(TopAbs_REVERSED));
                    builder.Range(piece, p, q);
                    return piece;
                };
                TopoDS_Compound replacement;
                builder.MakeCompound(replacement);
                TopTools_ListOfShape all;
                std::vector<std::pair<TopoDS_Edge, int>> sequence;
                double cursor = curve.FirstParameter();
                TopoDS_Vertex from = first;
                for (const std::size_t j : onA) {
                    const NeckCandidate& neck = chosenNecks[j];
                    const int lowEnd = neck.ends[0].param <= neck.ends[1].param ? 0 : 1;
                    const TopoDS_Vertex low = mergedOf[j][lowEnd];
                    const TopoDS_Vertex high = mergedOf[j][1 - lowEnd];
                    if (neck.low() > cursor + 1e-9) {
                        const TopoDS_Edge piece = pieceOf(from, low, cursor, neck.low());
                        builder.Add(replacement, piece);
                        all.Append(piece);
                        sequence.emplace_back(piece, -1);
                    }
                    TopoDS_Edge middle = BRepBuilderAPI_MakeEdge(low, high).Edge();
                    builder.UpdateEdge(middle, sliverMargin * neck.width / 2.0);
                    builder.Add(replacement, middle);
                    all.Append(middle);
                    sequence.emplace_back(middle, static_cast<int>(j));
                    reshape->Replace(
                        neck.imprinted.Oriented(TopAbs_FORWARD),
                        lowEnd == 0 ? middle : TopoDS::Edge(middle.Reversed())
                    );
                    TopTools_ListOfShape one;
                    one.Append(middle);
                    images.Bind(neck.imprinted, one);
                    middles.push_back(middle);
                    middleWidths.push_back(neck.width);
                    middleSides.emplace_back();
                    cursor = neck.high();
                    from = high;
                }
                if (cursor < curve.LastParameter() - 1e-9) {
                    const TopoDS_Edge piece = pieceOf(from, last, cursor, curve.LastParameter());
                    builder.Add(replacement, piece);
                    all.Append(piece);
                    sequence.emplace_back(piece, -1);
                }
                reshape->Replace(a, replacement);
                images.Bind(a, all);
                sequences.emplace_back(a, sequence);
            }
            // The vertex a merge put in place of \a vertex, or null
            auto vertexNow = [&](const TopoDS_Shape& vertex) {
                if (const TopTools_ListOfShape* list = images.Seek(vertex)) {
                    if (list->Extent() == 1 && list->First().ShapeType() == TopAbs_VERTEX) {
                        return TopoDS::Vertex(list->First());
                    }
                }
                return TopoDS_Vertex();
            };
            // An edge of F as the merge leaves it: the same, or one copy with the merged vertex
            // that every face sharing it takes
            auto edgeNow = [&](const TopoDS_Edge& edge) {
                if (const TopTools_ListOfShape* list = images.Seek(edge)) {
                    if (list->Extent() != 1 || list->First().ShapeType() != TopAbs_EDGE) {
                        throw Standard_Failure("a neck's face has an edge changed otherwise");
                    }
                    return TopoDS::Edge(list->First().Oriented(edge.Orientation()));
                }
                const TopoDS_Edge forward = TopoDS::Edge(edge.Oriented(TopAbs_FORWARD));
                bool moved = false;
                for (TopoDS_Iterator it(forward, false, true); it.More(); it.Next()) {
                    moved = moved || !vertexNow(it.Value()).IsNull();
                }
                if (!moved) {
                    return edge;
                }
                TopoDS_Edge copy = TopoDS::Edge(forward.EmptyCopied());
                for (TopoDS_Iterator it(forward, false, true); it.More(); it.Next()) {
                    const TopoDS_Vertex now = vertexNow(it.Value());
                    builder.Add(copy, now.IsNull() ? it.Value() : now.Oriented(it.Value().Orientation()));
                }
                reshape->Replace(forward, copy);
                TopTools_ListOfShape one;
                one.Append(copy);
                images.Bind(edge, one);
                return TopoDS::Edge(copy.Oriented(edge.Orientation()));
            };
            std::vector<TopoDS_Face> split;
            for (const NeckCandidate& neck : chosenNecks) {
                if (std::any_of(split.begin(), split.end(), [&](const TopoDS_Face& face) {
                        return face.IsSame(neck.face);
                    })) {
                    continue;
                }
                split.push_back(neck.face);
                const TopoDS_Face face = TopoDS::Face(neck.face.Oriented(TopAbs_FORWARD));
                const TopoDS_Wire outer = BRepTools::OuterWire(face);
                // F's outer wire as the merge leaves it, with a gap where S was: each neck's middle
                // (on A), its B and its square ends
                enum class Gap { None, Middle, Side, Square };
                struct Item
                {
                    TopoDS_Edge edge;
                    int neck = -1;
                    Gap gap = Gap::None;
                };
                std::vector<Item> items;
                for (BRepTools_WireExplorer it(outer, face); it.More(); it.Next()) {
                    const TopoDS_Edge& edge = it.Current();
                    bool dropped = false;
                    for (std::size_t j = 0; j < chosenNecks.size() && !dropped; ++j) {
                        const NeckCandidate& other = chosenNecks[j];
                        const int index = static_cast<int>(j);
                        if (other.imprinted.IsSame(edge)) {
                            items.push_back({TopoDS_Edge(), index, Gap::Side});
                            dropped = true;
                        }
                        else if (other.ends[0].square.IsSame(edge) || other.ends[1].square.IsSame(edge)) {
                            items.push_back({TopoDS_Edge(), index, Gap::Square});
                            dropped = true;
                        }
                    }
                    if (dropped) {
                        continue;
                    }
                    const auto found = std::find_if(sequences.begin(), sequences.end(), [&](const auto& entry) {
                        return entry.first.IsSame(edge);
                    });
                    if (found == sequences.end()) {
                        items.push_back({edgeNow(edge), -1, Gap::None});
                        continue;
                    }
                    std::vector<std::pair<TopoDS_Edge, int>> pieces = found->second;
                    if (edge.Orientation() == TopAbs_REVERSED) {
                        std::reverse(pieces.begin(), pieces.end());
                    }
                    for (const auto& [piece, neckIndex] : pieces) {
                        // A middle of another face's neck on the same A is an edge of F like
                        // any other (review n1b: necks of the top and the front on one edge)
                        if (neckIndex >= 0 && chosenNecks[neckIndex].face.IsSame(neck.face)) {
                            items.push_back({TopoDS_Edge(), neckIndex, Gap::Middle});
                        }
                        else {
                            items.push_back(
                                {TopoDS::Edge(piece.Oriented(edge.Orientation())), -1, Gap::None}
                            );
                        }
                    }
                }
                // Each piece: walk the wire; at a neck's middle cross S to just past its B, and at
                // its B to just past its middle (a square end is S's end, walked over). Several
                // necks of one face, on one A or on several, each close their own pieces
                const std::size_t count = items.size();
                auto findGap = [&](int neck, Gap gap) {
                    for (std::size_t k = 0; k < count; ++k) {
                        if (items[k].neck == neck && items[k].gap == gap) {
                            return k;
                        }
                    }
                    throw Standard_Failure("a neck's side not in its face's outer wire");
                };
                std::vector<bool> used(count, false);
                std::vector<std::vector<TopoDS_Edge>> runs;
                for (std::size_t start = 0; start < count; ++start) {
                    if (items[start].gap != Gap::None || used[start]) {
                        continue;
                    }
                    std::vector<TopoDS_Edge> run;
                    std::size_t k = start;
                    for (std::size_t steps = 0;; ++steps) {
                        if (steps > 4 * count) {
                            throw Standard_Failure("a neck leaves its face open");
                        }
                        const Item& item = items[k];
                        if (item.gap == Gap::None) {
                            if (used[k]) {
                                if (k != start) {
                                    throw Standard_Failure("a neck leaves its face open");
                                }
                                break;
                            }
                            used[k] = true;
                            run.push_back(item.edge);
                            k = (k + 1) % count;
                        }
                        else if (item.gap == Gap::Square) {
                            k = (k + 1) % count;
                        }
                        else {
                            k = (findGap(item.neck, item.gap == Gap::Middle ? Gap::Side : Gap::Middle) + 1)
                                % count;
                        }
                    }
                    runs.push_back(run);
                }
                std::vector<TopoDS_Face> pieces;
                for (const std::vector<TopoDS_Edge>& run : runs) {
                    if (!TopExp::FirstVertex(run.front(), true).IsSame(TopExp::LastVertex(run.back(), true))) {
                        throw Standard_Failure("a neck leaves its face open");
                    }
                    TopoDS_Wire wire;
                    builder.MakeWire(wire);
                    for (const TopoDS_Edge& edge : run) {
                        builder.Add(wire, edge);
                    }
                    wire.Closed(true);
                    TopoDS_Face piece = TopoDS::Face(face.EmptyCopied());
                    builder.Add(piece, wire);
                    pieces.push_back(piece);
                }
                if (pieces.empty()) {
                    throw Standard_Failure("a neck takes its whole face");
                }
                // F's holes go to the piece they lie in
                for (TopoDS_Iterator it(face); it.More(); it.Next()) {
                    if (it.Value().ShapeType() != TopAbs_WIRE || it.Value().IsSame(outer)) {
                        continue;
                    }
                    TopExp_Explorer vertex(it.Value(), TopAbs_VERTEX);
                    if (!vertex.More()) {
                        continue;
                    }
                    const gp_Pnt point = BRep_Tool::Pnt(TopoDS::Vertex(vertex.Current()));
                    const auto inside = std::find_if(pieces.begin(), pieces.end(), [&](const TopoDS_Face& piece) {
                        return BRepClass_FaceClassifier(piece, point, Precision::Confusion()).State()
                            == TopAbs_IN;
                    });
                    if (inside == pieces.end()) {
                        throw Standard_Failure("a hole of a neck's face in no piece");
                    }
                    builder.Add(*inside, it.Value());
                }
                TopoDS_Compound replacement;
                builder.MakeCompound(replacement);
                TopTools_ListOfShape list;
                for (const TopoDS_Face& piece : pieces) {
                    builder.Add(replacement, piece);
                    list.Append(piece);
                }
                reshape->Replace(face, replacement);
                images.Bind(face, list);
                extraFaces += static_cast<int>(pieces.size()) - 1;
            }
        }
        for (int i = 1; i <= cornerFaces.Extent(); ++i) {
            if (!neighbours.Contains(cornerFaces(i))) {
                neighbours.Add(cornerFaces(i));
                before += faceArea(cornerFaces(i));
            }
        }
        const TopoDS_Shape merged = reshape->Apply(result);

        // The faces now beside each joint: its taker and what the kept side's face became
        TopTools_IndexedDataMapOfShapeListOfShape facesNow;
        if (!merged.IsNull()) {
            TopExp::MapShapesAndUniqueAncestors(merged, TopAbs_EDGE, TopAbs_FACE, facesNow);
        }
        bool valid = !merged.IsNull() && countSolids(merged) == countSolids(result);
        TopTools_IndexedMapOfShape changedByStrips;
        if (valid && !middles.empty()) {
            TopTools_IndexedDataMapOfShapeListOfShape facesOfVertexNow;
            TopExp::MapShapesAndUniqueAncestors(merged, TopAbs_VERTEX, TopAbs_FACE, facesOfVertexNow);
            for (std::size_t k = 0; k < middles.size() && valid; ++k) {
                const TopTools_ListOfShape* beside = facesNow.Seek(middles[k]);
                if (!beside || beside->Extent() != 2) {
                    valid = false;
                    break;
                }
                double reach = BRep_Tool::Tolerance(middles[k]);
                for (const TopoDS_Shape& wall : *beside) {
                    const TopoDS_Face face = TopoDS::Face(wall);
                    const JointSides& sides = middleSides[k];
                    bool taken = false;
                    for (int i = 0; i < 2 && sides.use && !taken; ++i) {
                        taken = takeSideCurve(
                            middles[k],
                            face,
                            sides.side[i],
                            sides.across[i],
                            sides.reversed[i]
                        );
                    }
                    if (!taken) {
                        ShapeFix_Edge()
                            .FixAddPCurve(middles[k], face, false, sliverMargin * middleWidths[k]);
                    }
                    for (const gp_Pnt& point : sidePoints({middles[k]}, sliverSamples)) {
                        gp_Dir normal;
                        double distance = 0.0;
                        if (normalNear(face, point, normal, distance)) {
                            reach = std::max(reach, distance * sliverMargin);
                        }
                    }
                }
                BRep_Builder().UpdateEdge(middles[k], reach);
                BRepLib::SameParameter(middles[k], reach);
                const double edgeTolerance = BRep_Tool::Tolerance(middles[k]);
                // A joint of a strip whose walls passed the widened test that SameParameter left
                // wider than 0.6 w is undone: on a free-form wall the projection has no other bound
                // (ops#1215)
                if (middleSides[k].widened && edgeTolerance > 0.6 * middleWidths[k] + 1e-7) {
                    valid = false;
                    break;
                }
                TopoDS_Vertex first;
                TopoDS_Vertex last;
                TopExp::Vertices(middles[k], first, last);
                for (const TopoDS_Vertex& vertex : {first, last}) {
                    if (BRep_Tool::Tolerance(vertex) < edgeTolerance) {
                        BRep_Builder().UpdateVertex(vertex, edgeTolerance);
                    }
                }
            }
            for (const TopoDS_Vertex& vertex : stripVertices) {
                if (const TopTools_ListOfShape* at = facesOfVertexNow.Seek(vertex)) {
                    for (const TopoDS_Shape& face : *at) {
                        changedByStrips.Add(face);
                    }
                }
            }
        }
        // What the reshape rebuilt around the strips (an edge or face whose vertex was replaced)
        // is named as modified by it
        if (valid && (!chosenStrips.empty() || !chosenNecks.empty())) {
            const Handle(BRepTools_History) history = reshape->History();
            for (const TopAbs_ShapeEnum type : {TopAbs_FACE, TopAbs_EDGE, TopAbs_VERTEX}) {
                TopTools_IndexedMapOfShape shapes;
                TopExp::MapShapes(result, type, shapes);
                for (int i = 1; i <= shapes.Extent(); ++i) {
                    const TopoDS_Shape& shape = shapes(i);
                    if (images.IsBound(shape) || (!history->HasModified() && !history->HasRemoved())) {
                        continue;
                    }
                    if (history->IsRemoved(shape)) {
                        images.Bind(shape, TopTools_ListOfShape());
                    }
                    else if (!history->Modified(shape).IsEmpty()) {
                        images.Bind(shape, history->Modified(shape));
                    }
                }
            }
        }
        TopTools_IndexedMapOfShape changed;
        for (std::size_t k = 0; k < chosen.size() && valid; ++k) {
            for (const TopoDS_Edge& edge : joints[k]) {
                const TopTools_ListOfShape* beside = facesNow.Seek(edge);
                if (!beside || beside->Extent() != 2) {
                    valid = false;
                    break;
                }
                for (const TopoDS_Shape& face : *beside) {
                    changed.Add(face);
                    if (!rebuiltFaces.Contains(face) && !images.IsBound(chosen[k].keptAcross)) {
                        TopTools_ListOfShape list;
                        list.Append(face);
                        images.Bind(chosen[k].keptAcross, list);
                    }
                }
            }
        }
        for (int i = 1; i <= changedByStrips.Extent(); ++i) {
            changed.Add(changedByStrips(i));
        }
        double after = 0.0;
        for (int i = 1; i <= changed.Extent() && valid; ++i) {
            after += faceArea(changed(i));
            valid = check ? check(changed(i)) : KernelBudget::checkValid(changed(i));
        }
        valid = valid && changed.Extent() == neighbours.Extent() + extraFaces;
        const double drop = before + removedArea - after;
        valid = valid && drop <= removedArea + jointArea + 1e-9
            && drop >= removedArea - jointArea - 1e-9;
        if (!valid) {
            putBack();
            merge = SliverMerge();
            merge.undone = true;
            FC_WARN(
                "Boolean: " << chosen.size() + chosenStrips.size() + chosenNecks.size()
                            << " tolerant slivers kept: the merge failed its check"
            );
            return merge;
        }
        merge.shape = merged;
        merge.images = images;
        merge.merged = static_cast<int>(chosen.size() + chosenStrips.size() + chosenNecks.size());
        FC_LOG("Boolean: " << merge.merged << " tolerant slivers merged");
    }
    catch (const Standard_Failure& e) {
        putBack();
        merge = SliverMerge();
        merge.undone = true;
        FC_WARN("Boolean: tolerant slivers kept: the merge failed: " << e.GetMessageString());
    }
    for (const auto& [why, count] : merge.left) {
        FC_LOG("Boolean: " << count << " narrow faces left: " << why);
    }
    return merge;
}

}  // namespace Part
