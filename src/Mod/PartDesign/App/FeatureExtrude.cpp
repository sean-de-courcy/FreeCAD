// SPDX-License-Identifier: LGPL-2.1-or-later

/***************************************************************************
 *   Copyright (c) 2020 Werner Mayer <wmayer[at]users.sourceforge.net>     *
 *                                                                         *
 *   This file is part of the FreeCAD CAx development system.              *
 *                                                                         *
 *   This library is free software; you can redistribute it and/or         *
 *   modify it under the terms of the GNU Library General Public           *
 *   License as published by the Free Software Foundation; either          *
 *   version 2 of the License, or (at your option) any later version.      *
 *                                                                         *
 *   This library  is distributed in the hope that it will be useful,      *
 *   but WITHOUT ANY WARRANTY; without even the implied warranty of        *
 *   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the         *
 *   GNU Library General Public License for more details.                  *
 *                                                                         *
 *   You should have received a copy of the GNU Library General Public     *
 *   License along with this library; see the file COPYING.LIB. If not,    *
 *   write to the Free Software Foundation, Inc., 59 Temple Place,         *
 *   Suite 330, Boston, MA  02111-1307, USA                                *
 *                                                                         *
 ***************************************************************************/

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <limits>
#include <numeric>
#include <map>
#include <chrono>
#include <functional>
#include <numbers>
#include <optional>
#include <string>
#include <utility>
#include <vector>
#include <Mod/Part/App/FCBRepAlgoAPI_Fuse.h>
#include <BRep_Builder.hxx>
#include <BRep_Tool.hxx>
#include <BRepAdaptor_Curve.hxx>
#include <BRepAdaptor_Surface.hxx>
#include <BRepClass3d_SolidClassifier.hxx>
#include <BRepBuilderAPI_MakeVertex.hxx>
#include <BRepBuilderAPI_MakeEdge.hxx>
#include <BRepCheck_Analyzer.hxx>
#include <BRepTools_History.hxx>
#include <BRepTools_ReShape.hxx>
#include <ElCLib.hxx>
#include <GCPnts_AbscissaPoint.hxx>
#include <GeomAPI_ProjectPointOnCurve.hxx>
#include <Geom_TrimmedCurve.hxx>
#include <gp_Circ.hxx>
#include <gp_Elips.hxx>
#include <TopTools_IndexedDataMapOfShapeListOfShape.hxx>
#include <BRepClass_FaceClassifier.hxx>
#include <BRepAlgoAPI_Common.hxx>
#include <BRepAlgoAPI_Cut.hxx>
#include <BRepAlgoAPI_Section.hxx>
#include <BRepBuilderAPI_MakeFace.hxx>
#include <gp_Pnt2d.hxx>
#include <BRepBndLib.hxx>
#include <BRepExtrema_DistShapeShape.hxx>
#include <BRepGProp.hxx>
#include <BRepGProp_Face.hxx>
#include <BRepIntCurveSurface_Inter.hxx>
#include <IntCurvesFace_ShapeIntersector.hxx>
#include <BRepProj_Projection.hxx>
#include <BRepTools.hxx>
#include <BRepFeat_MakePrism.hxx>
#include <BRepPrimAPI_MakeCylinder.hxx>
#include <BRepPrimAPI_MakePrism.hxx>
#include <BRepPrimAPI_MakeBox.hxx>
#include <BRepBuilderAPI_Transform.hxx>
#include <ShapeFix_Shape.hxx>
#include <ShapeBuild_ReShape.hxx>
#include <ElSLib.hxx>
#include <Bnd_Box.hxx>
#include <gp.hxx>
#include <gp_Dir.hxx>
#include <gp_Lin.hxx>
#include <GProp_GProps.hxx>
#include <TopoDS.hxx>
#include <gp_Ax2.hxx>
#include <gp_Ax3.hxx>
#include <gp_Pln.hxx>
#include <Precision.hxx>
#include <TopExp.hxx>
#include <TopExp_Explorer.hxx>
#include <TopTools_IndexedMapOfShape.hxx>
#include <TopTools_ListOfShape.hxx>
#include <ShapeAnalysis_ShapeTolerance.hxx>
#include <ShapeFix_ShapeTolerance.hxx>
#include <gp_Cylinder.hxx>
#include <gp_Trsf.hxx>
#include <TopLoc_Location.hxx>
#include <TopoDS_Compound.hxx>
#include <TopoDS_Face.hxx>
#include <TopoDS_Shape.hxx>
#include <TopoDS_Wire.hxx>

#include <App/Datums.h>
#include <App/Document.h>
#include <App/ElementNamingUtils.h>
#include <App/ElementSolver.h>
#include <App/ElementSolverBatch.h>
#include <App/ObjectIdentifier.h>
#include <Base/Converter.h>
#include <Base/Tools.h>
#include <Mod/Part/App/DatumFeature.h>
#include <Mod/Part/App/FilletFallback.h>
#include <Mod/Part/App/FuzzyHelper.h>
#include <Mod/Part/App/ExtrusionHelper.h>
#include <Mod/Part/App/KernelBudget.h>
#include <Mod/Part/App/MassProperties.h>
#include <Mod/Part/App/Tools.h>
#include "Mod/Part/App/TopoShapeOpCode.h"
#include <Mod/Part/App/PartFeature.h>
#include <Mod/Part/App/PrismUntilPick.h>

#include "Body.h"
#include "FeatureExtrude.h"
#include "FeaturePad.h"
#include "FeaturePocket.h"
#include "ResultCheck.h"
#include "StudioList.h"
#include "StudioOwner.h"

FC_LOG_LEVEL_INIT("PartDesign", true, true)

using namespace PartDesign;

namespace PartDesign
{
// FeatureSketchBased.cpp: whether an extrusion along `dir` up to `upToFace` goes the other way
bool upToFaceBehind(const TopoShape& upToFace, const TopoShape& profile, const gp_Dir& dir);
// Below: an own up-to reference must lie on the instance's base (ops#963 A; FeatureHole.cpp too)
void requireOwnOnBase(const TopoDS_Shape& reference, const TopoDS_Shape& base);
// FeatureTransformed.cpp (ops#901): checkResult()'s shell test on the shells holding a new face,
// and whether checkResult() runs on the feature's result
bool newShellsSound(const TopoDS_Shape& result, const TopoDS_Shape& base, bool firstSolidOnly);
bool resultWillBeChecked(const PartDesign::Feature& feature);
// FreeCAD-CH ops#1208: why a fuse is retried in sectors (fuseInSectors, sectorRetryReason below;
// the same values in FeatureTransformed.cpp)
namespace SectorRetry
{
constexpr int None = 0;        // not retried
constexpr int Shell = 1;       // checkResult()'s shell test refuses the one fuse
constexpr int Shrank = 2;      // checkResult()'s volume rule refuses it
constexpr int Lost = 3;        // a valid solid without part of the column (ops#1101)
constexpr int Unverified = 4;  // a pattern's copy-by-copy step that fails the design's checks
}  // namespace SectorRetry
}  // namespace PartDesign

const char* FeatureExtrude::SideTypesEnums[] = {"One side", "Two sides", "Symmetric", nullptr};

PROPERTY_SOURCE(PartDesign::FeatureExtrude, PartDesign::ProfileBased)

App::PropertyQuantityConstraint::Constraints FeatureExtrude::signedLengthConstraint
    = {-std::numeric_limits<double>::max(), std::numeric_limits<double>::max(), 1.0};
double FeatureExtrude::maxAngle = 90 - Base::toDegrees<double>(Precision::Angular());
App::PropertyAngle::Constraints FeatureExtrude::floatAngle = {-maxAngle, maxAngle, 1.0};

namespace
{
// ops#1149 (design: the ops repo's notes/extrude-join-profile-edges-1149.md): a sketch curve
// drawn in pieces (one ellipse as two arcs, a side as two collinear lines) reaches the prism as
// one edge per piece, so the prism makes one wall per piece; Onshape makes one wall of one curve
// however it is drawn. Here the profile's pieces that go on along one curve are joined into one
// edge before the prism. A joint is a vertex with exactly two different edges of one wire; what
// ends there in the sketch outside the profile (construction lines) is not looked at.
bool onOneCurve(const TopoDS_Edge& carrier, const TopoDS_Edge& piece)
{
    const double tolerance = Precision::Confusion();
    TopLoc_Location carrierLocation;
    TopLoc_Location pieceLocation;
    double first = 0;
    double last = 0;
    const Handle(Geom_Curve) carrierCurve = BRep_Tool::Curve(carrier, carrierLocation, first, last);
    const Handle(Geom_Curve) pieceCurve = BRep_Tool::Curve(piece, pieceLocation, first, last);
    if (carrierCurve.IsNull() || pieceCurve.IsNull()) {
        return false;
    }
    if (carrierCurve == pieceCurve && carrierLocation.IsEqual(pieceLocation)) {
        return true;  // pieces the arrangement cut from one sketch curve
    }
    const BRepAdaptor_Curve a(carrier);
    const BRepAdaptor_Curve b(piece);
    if (a.GetType() != b.GetType()) {
        return false;
    }
    const double middle = 0.5 * (b.FirstParameter() + b.LastParameter());
    const std::array<gp_Pnt, 3> points {
        b.Value(b.FirstParameter()),
        b.Value(middle),
        b.Value(b.LastParameter())
    };
    switch (a.GetType()) {
        case GeomAbs_Line: {
            const gp_Lin line = a.Line();
            return std::all_of(points.begin(), points.end(), [&](const gp_Pnt& p) {
                return line.Distance(p) <= tolerance;
            });
        }
        case GeomAbs_Circle: {
            const gp_Circ ca = a.Circle();
            const gp_Circ cb = b.Circle();
            return ca.Location().Distance(cb.Location()) <= tolerance
                && std::fabs(ca.Radius() - cb.Radius()) <= tolerance
                && ca.Axis().IsParallel(cb.Axis(), Precision::Angular());
        }
        case GeomAbs_Ellipse: {
            const gp_Elips ea = a.Ellipse();
            const gp_Elips eb = b.Ellipse();
            if (ea.Location().Distance(eb.Location()) > tolerance
                || std::fabs(ea.MajorRadius() - eb.MajorRadius()) > tolerance
                || std::fabs(ea.MinorRadius() - eb.MinorRadius()) > tolerance
                || !ea.Axis().IsParallel(eb.Axis(), Precision::Angular())) {
                return false;
            }
            // the major axes may point opposite ways: the points decide
            return std::all_of(points.begin(), points.end(), [&](const gp_Pnt& p) {
                return p.Distance(ElCLib::Value(ElCLib::Parameter(ea, p), ea)) <= tolerance;
            });
        }
        default:
            return false;  // two B-splines, parabola or hyperbola arcs: never one curve
    }
}

// The tangent at `vertex` pointing out of `edge` (null where `vertex` doesn't end it once)
gp_Vec outOf(const TopoDS_Edge& edge, const TopoDS_Vertex& vertex)
{
    TopoDS_Vertex start;
    TopoDS_Vertex end;
    TopExp::Vertices(edge, start, end);
    if (start.IsSame(end)) {
        return {};
    }
    const BRepAdaptor_Curve curve(edge);
    gp_Pnt point;
    gp_Vec tangent;
    if (vertex.IsSame(end)) {
        curve.D1(curve.LastParameter(), point, tangent);
        return tangent;
    }
    if (vertex.IsSame(start)) {
        curve.D1(curve.FirstParameter(), point, tangent);
        return tangent.Reversed();
    }
    return {};
}

double lengthOf(const TopoDS_Edge& edge)
{
    const BRepAdaptor_Curve curve(edge);
    return GCPnts_AbscissaPoint::Length(curve, 1e-10);
}

// The sketch geometry id a profile edge's first name starts with (`g13;...`), or -1
long geometryIdOf(const std::string& name)
{
    std::size_t at = 0;
    while (at + 1 < name.size() && (name[at] == '_' || name[at] == ';')) {
        ++at;
    }
    if (at >= name.size() || name[at] != 'g') {
        return -1;
    }
    char* end = nullptr;
    const long id = std::strtol(name.c_str() + at + 1, &end, 10);
    return end != name.c_str() + at + 1 && (*end == ';' || *end == '\0') ? id : -1;
}

}  // namespace

namespace PartDesign
{
// Pad and Pocket here; Revolution and Groove in FeatureRevolved.cpp (ops#1152)
TopoShape joinProfileEdgesOnOneCurve(const TopoShape& profile)
{
    const TopoDS_Shape& shape = profile.getShape();
    if (shape.IsNull()) {
        return profile;
    }
    TopTools_IndexedDataMapOfShapeListOfShape vertexEdges;
    TopExp::MapShapesAndUniqueAncestors(shape, TopAbs_VERTEX, TopAbs_EDGE, vertexEdges);
    TopTools_IndexedDataMapOfShapeListOfShape edgeWires;
    TopExp::MapShapesAndUniqueAncestors(shape, TopAbs_EDGE, TopAbs_WIRE, edgeWires);
    const int count = edgeWires.Extent();
    std::vector<int> parent(count + 1);
    std::iota(parent.begin(), parent.end(), 0);
    std::function<int(int)> root = [&](int i) {
        return parent[i] == i ? i : parent[i] = root(parent[i]);
    };
    bool any = false;
    for (int i = 1; i <= vertexEdges.Extent(); ++i) {
        const TopTools_ListOfShape& edges = vertexEdges(i);
        if (edges.Extent() != 2 || edges.First().IsSame(edges.Last())) {
            continue;
        }
        const TopoDS_Edge& a = TopoDS::Edge(edges.First());
        const TopoDS_Edge& b = TopoDS::Edge(edges.Last());
        const TopTools_ListOfShape& wa = edgeWires.FindFromKey(a);
        const TopTools_ListOfShape& wb = edgeWires.FindFromKey(b);
        if (wa.Extent() != 1 || wb.Extent() != 1 || !wa.First().IsSame(wb.First())) {
            continue;
        }
        if (!onOneCurve(a, b) && !onOneCurve(b, a)) {
            continue;
        }
        const TopoDS_Vertex& vertex = TopoDS::Vertex(vertexEdges.FindKey(i));
        const gp_Vec leaving = outOf(a, vertex);
        const gp_Vec entering = outOf(b, vertex).Reversed();
        if (leaving.Magnitude() < gp::Resolution() || entering.Magnitude() < gp::Resolution()
            || leaving.Normalized().Dot(entering.Normalized()) < 1.0 - 1e-9) {
            continue;  // not going on past the joint
        }
        parent[root(edgeWires.FindIndex(a))] = root(edgeWires.FindIndex(b));
        any = true;
    }
    if (!any) {
        return profile;
    }
    std::map<int, std::vector<int>> chains;
    for (int i = 1; i <= count; ++i) {
        chains[root(i)].push_back(i);
    }
    BRepTools_ReShape reshape;
    std::vector<std::pair<TopoDS_Shape, TopoDS_Shape>> joins;  // piece, joined edge
    std::vector<std::pair<TopoDS_Shape, std::vector<TopoDS_Shape>>> joined;  // edge, its pieces
    for (const auto& [key, members] : chains) {
        if (members.size() < 2) {
            continue;
        }
        std::vector<TopoDS_Edge> pieces;
        double sum = 0;
        std::size_t longest = 0;
        double longestLength = -1;
        for (int index : members) {
            pieces.push_back(TopoDS::Edge(edgeWires.FindKey(index).Oriented(TopAbs_FORWARD)));
            const double length = lengthOf(pieces.back());
            sum += length;
            if (length > longestLength) {
                longestLength = length;
                longest = pieces.size() - 1;
            }
        }
        const TopoDS_Edge& carrier = pieces[longest];
        if (!std::all_of(pieces.begin(), pieces.end(), [&](const TopoDS_Edge& piece) {
                return onOneCurve(carrier, piece);
            })) {
            continue;
        }
        // the chain's ends: the vertices only one of its pieces holds
        TopTools_IndexedDataMapOfShapeListOfShape chainVertices;
        for (const TopoDS_Edge& piece : pieces) {
            TopExp::MapShapesAndAncestors(piece, TopAbs_VERTEX, TopAbs_EDGE, chainVertices);
        }
        std::vector<TopoDS_Vertex> ends;
        for (int i = 1; i <= chainVertices.Extent(); ++i) {
            if (chainVertices(i).Extent() == 1) {
                ends.push_back(TopoDS::Vertex(chainVertices.FindKey(i)));
            }
        }
        double first = 0;
        double last = 0;
        Handle(Geom_Curve) curve = BRep_Tool::Curve(carrier, first, last);
        while (auto trimmed = Handle(Geom_TrimmedCurve)::DownCast(curve)) {
            curve = trimmed->BasisCurve();
        }
        if (curve.IsNull()) {
            continue;
        }
        // the length tells the chain from the rest of a closed curve; the point inside, a half
        // from the other half
        const double bound = 1e-6 * sum + Precision::Confusion();
        // a point inside the carrier, which the joined edge must pass
        const BRepAdaptor_Curve carrierCurve(carrier);
        const gp_Pnt inside
            = carrierCurve.Value(0.5 * (carrierCurve.FirstParameter() + carrierCurve.LastParameter()));
        auto passes = [&](const TopoDS_Edge& edge) {
            BRepExtrema_DistShapeShape distance(BRepBuilderAPI_MakeVertex(inside).Vertex(), edge);
            return distance.IsDone() && distance.Value() <= 1e-6
                && std::fabs(lengthOf(edge) - sum) <= bound;
        };
        TopoDS_Edge whole;
        if (ends.empty()) {
            // A whole closed curve. Its one vertex is the start vertex of the piece of the oldest
            // sketch geometry, on that piece's own curve: a vertex the sketch has, which stays where
            // it is when another joint slides. (The carrier's parameter 0 moved across the part
            // with the longest piece, and at equal halves float noise chose it: ops#1149 review r1.)
            std::size_t oldest = pieces.size();
            long lowest = std::numeric_limits<long>::max();
            for (std::size_t k = 0; k < pieces.size(); ++k) {
                const int index = profile.findShape(pieces[k]);
                if (index <= 0) {
                    continue;
                }
                for (const auto& name : profile.getElementMappedNames(
                         Data::IndexedName::fromConst("Edge", index))) {
                    const long id = geometryIdOf(name.first.toString());
                    if (id >= 0 && id < lowest) {
                        lowest = id;
                        oldest = k;
                    }
                }
            }
            if (oldest == pieces.size()) {
                oldest = 0;  // no sketch geometry id (pieces the regions cut): the first, by index
            }
            double from = 0;
            double to = 0;
            Handle(Geom_Curve) own = BRep_Tool::Curve(pieces[oldest], from, to);
            while (auto trimmed = Handle(Geom_TrimmedCurve)::DownCast(own)) {
                own = trimmed->BasisCurve();
            }
            if (own.IsNull() || !own->IsPeriodic()) {
                continue;  // a closed curve that isn't periodic is joined only at its own vertex
            }
            const TopoDS_Vertex start = TopExp::FirstVertex(pieces[oldest], false);
            const double at = BRep_Tool::Parameter(start, pieces[oldest]);
            BRepBuilderAPI_MakeEdge maker(own, start, start, at, at + own->Period());
            if (maker.IsDone() && passes(maker.Edge())) {
                whole = maker.Edge();
                curve = own;  // the joined edge's way along the curve is found on it below
            }
        }
        else if (ends.size() == 2) {
            for (int turn = 0; turn < 2 && whole.IsNull(); ++turn) {
                BRepBuilderAPI_MakeEdge maker(curve, ends[turn], ends[1 - turn]);
                if (maker.IsDone() && passes(maker.Edge())) {
                    whole = maker.Edge();
                }
            }
        }
        if (whole.IsNull()) {
            continue;
        }
        // the joined edge put in place of the first piece, the same way along the curve
        const TopoDS_Edge& piece = pieces.front();
        const BRepAdaptor_Curve pieceCurve(piece);
        gp_Pnt point;
        gp_Vec tangent;
        pieceCurve.D1(0.5 * (pieceCurve.FirstParameter() + pieceCurve.LastParameter()), point, tangent);
        GeomAPI_ProjectPointOnCurve projection(point, curve);
        if (projection.NbPoints() == 0) {
            continue;
        }
        gp_Pnt onWhole;
        gp_Vec wholeTangent;
        curve->D1(projection.LowerDistanceParameter(), onWhole, wholeTangent);
        const bool sameWay = wholeTangent.Dot(tangent) > 0;
        reshape.Replace(piece, sameWay ? whole : TopoDS::Edge(whole.Reversed()));
        std::vector<TopoDS_Shape> sources;
        for (std::size_t k = 0; k < pieces.size(); ++k) {
            if (k > 0) {
                reshape.Remove(pieces[k]);
            }
            joins.emplace_back(pieces[k], whole);
            sources.push_back(pieces[k]);
        }
        joined.emplace_back(whole, sources);
    }
    if (joins.empty()) {
        return profile;
    }
    const TopoDS_Shape result = reshape.Apply(shape);
    auto area = [](const TopoDS_Shape& s) {
        GProp_GProps props;
        BRepGProp::SurfaceProperties(s, props);
        return props.Mass();
    };
    auto faces = [](const TopoDS_Shape& s) {
        TopTools_IndexedMapOfShape map;
        TopExp::MapShapes(s, TopAbs_FACE, map);
        return map.Extent();
    };
    if (result.IsNull() || faces(result) != faces(shape) || !BRepCheck_Analyzer(result).IsValid()
        || std::fabs(area(result) - area(shape)) > 1e-9 * std::fabs(area(shape)) + 1e-9) {
        FC_LOG("profile edges on one curve left as drawn: the joined profile didn't check");
        return profile;
    }
    Handle(BRepTools_History) history = reshape.History();
    for (const auto& [piece, whole] : joins) {
        const TopTools_ListOfShape& made = history->Modified(piece);
        if (std::none_of(made.begin(), made.end(), [&](const TopoDS_Shape& s) {
                return s.IsSame(whole);
            })) {
            history->AddModified(piece, whole);
        }
    }
    TopoShape out(profile.Tag, profile.Hasher, profile.getHistoryAlgorithm());
    out.makeShapeWithElementMap(result, Part::MapperHistory(history), {profile});
    // The joined edge's name: the join's own, made from its pieces' names (below)
    for (const auto& [whole, sources] : joined) {
        const int index = out.findShape(whole);
        if (index <= 0) {
            continue;
        }
        const Data::IndexedName element = Data::IndexedName::fromConst("Edge", index);
        auto names = out.getElementMappedNames(element);
        if (names.size() < 2) {
            continue;
        }
        // The join's own name, made from the pieces' names sorted by value (bytes), whatever the
        // drawing order or map order: a list of names is a set, sorted by value (I-N1, ops#19;
        // two pieces of one split curve share a geometry id, so an order by id left them in map
        // order, ops#1149 Tier F). The prism names the wall and rims from it. A reference made on
        // the joined wall or rim then names every piece; when an edit parts the pieces again its
        // name is no single piece's, so it is re-derived (right, or loud) instead of resolving
        // silently to the oldest piece alone (ops#1149 review r1, c840's option (B)).
        std::sort(names.begin(), names.end(), [](const auto& a, const auto& b) {
            return a.first.toString() < b.first.toString();
        });
        std::vector<Data::MappedName> parts;
        Data::ElementIDRefs sids;
        for (const auto& [name, ids] : names) {
            parts.push_back(name);
            sids += ids;
        }
        // A generated name whose linked names are every piece's, rooted at no single piece, so
        // that no piece's own name is an earlier state of it
        Data::DecodedMappedSection section;
        for (const auto& name : parts) {
            section.linkedNames.push_back(name.toString());
        }
        section.iterationTag = std::to_string(out.Tag);
        section.opCode = Data::NameAncestry::profileJoinOpCode;  // its own: no other maker's
        section.index = "0";
        section.elementType = 'E';
        section.duplicateCount = "0";
        section.mapperFlags = {Data::MAPPER_FLAG_GENERATED};
        const Data::MappedName join(Data::MappedName::makeEncodedSection(section));
        // in place of the pieces' names: the join's is the joined edge's only name
        out.setElementName(element, join, out.Tag, &sids, true);
    }
    return out;
}
}  // namespace PartDesign

namespace
{

// What an extrusion up to `face` reaches, as generateSingleExtrusionSide(), getUpToFace() and
// makeElementPrismUntil() decide it, for the reference solver's equivalence probe (ops#7,
// Task 2 PR 5; the plan's Q3 (a)). Two candidates are equivalent only if the extrusion decides
// the same with either: the direction after getUpToFace()'s test of the line from the
// profile's centre against the face, a plane, and the face's limits removed, so that the
// unlimited plane is what the prism reaches. Then the result is that plane (the point where
// the profile's centre line meets it, and its normal turned towards the direction). Any other
// case (a curved or concave face, limits kept, a face the extrusion refuses) gives nothing.
// All shapes in the feature's coordinates.
std::optional<Base::Placement> upToFaceReached(TopoShape face, const TopoShape& profile, gp_Dir dir)
{
    if (upToFaceBehind(face, profile, dir)) {
        dir.Reverse();
    }
    if (face.shapeType(true) != TopAbs_FACE) {
        if (!face.hasSubShape(TopAbs_FACE)) {
            return std::nullopt;
        }
        face = face.getSubTopoShape(TopAbs_FACE, 1);
    }
    const TopoDS_Face& topoFace = TopoDS::Face(face.getShape());
    BRepAdaptor_Surface adapt(topoFace);
    if (adapt.GetType() != GeomAbs_Plane) {
        return std::nullopt;
    }
    gp_Pln plane = adapt.Plane();
    gp_Dir normal = plane.Axis().Direction();
    if (dir.IsNormal(normal, Precision::Confusion())) {
        return std::nullopt;
    }
    if (ProfileBased::touchesFace(profile.getShape(), topoFace)) {
        return std::nullopt;
    }
    // OCCT's default integration can put the centre far off on a profile bounded by a long
    // curved B-spline (ops#428)
    gp_Pnt pCog;
    Part::MassProperties::centreOfMass(profile.getShape(), pCog);
    if (Part::Tools::isConcave(topoFace, pCog, dir) || !face.hasSubShape(TopAbs_WIRE)) {
        return std::nullopt;
    }
    bool removeLimits = false;
    for (auto& sketchFace : profile.getSubTopoShapes(TopAbs_FACE)) {
        TopoShape outerWire = sketchFace.splitWires();
        BRepProj_Projection projection(TopoDS::Wire(outerWire.getShape()), topoFace, dir);
        if (!projection.More() || !projection.Current().Closed()) {
            removeLimits = true;
            break;
        }
    }
    if (!removeLimits) {
        std::vector<TopoShape> wires;
        face.splitWires(&wires);
        for (auto& wire : wires) {
            BRepProj_Projection projection(TopoDS::Wire(wire.getShape()), profile.getShape(), -dir);
            if (projection.More()) {
                removeLimits = true;
                break;
            }
        }
    }
    if (!removeLimits) {
        return std::nullopt;
    }
    if (normal.Dot(dir) < 0) {
        normal.Reverse();
    }
    double t = gp_Vec(pCog, plane.Location()).Dot(gp_Vec(normal)) / dir.Dot(normal);
    gp_Pnt reached = pCog.Translated(t * gp_Vec(dir));
    return Base::Placement(
        Base::Vector3d(reached.X(), reached.Y(), reached.Z()),
        Base::Rotation(Base::Vector3d(0, 0, 1), Base::Vector3d(normal.X(), normal.Y(), normal.Z()))
    );
}

// Whether a side extruded up to a face from `profile` (in a plane with normal `normal`) went the
// way `dir` points (ops#73). getUpToFace() reverses a side whose face it doesn't find ahead, and
// the prism then goes to the face on whichever side it lies. One side, that pads backwards to
// the face; but a reversed side of a two-sided extrusion lands on the other side, and the XOR of
// the sides cancels the overlap. The prism lies on one side of the profile's plane, so the
// position of its centre of mass decides.
bool sideGoesAlong(
    const TopoShape& prism,
    const TopoShape& profile,
    const gp_Dir& normal,
    const gp_Dir& dir
)
{
    gp_Pnt prismCog;
    gp_Pnt profileCog;
    if (prism.isNull() || !Part::MassProperties::centreOfMass(prism.getShape(), prismCog)
        || !Part::MassProperties::centreOfMass(profile.getShape(), profileCog)) {
        return true;
    }
    double along = gp_Vec(profileCog, prismCog).Dot(gp_Vec(normal));
    return along * normal.Dot(dir) > -Precision::Confusion();
}

// Whether `prism` reaches the side of the plane through `profile` (normal `normal`) that `dir`
// points to, or at least the plane itself (ops#73). The one-prism path of a two-sided extrusion
// starts the up-to side at the other side's end, so a face between the sketch plane and that end
// would otherwise give a cut-down result where the two-prism path reports the side as unable to
// reach its face.
bool sideReachesPlane(
    const TopoShape& prism,
    const TopoShape& profile,
    const gp_Dir& normal,
    const gp_Dir& dir
)
{
    gp_Pnt profileCog;
    if (prism.isNull() || !Part::MassProperties::centreOfMass(profile.getShape(), profileCog)) {
        return true;
    }
    gp_Dir sideNormal = normal.Dot(dir) < 0 ? normal.Reversed() : normal;
    // In a frame whose Z axis is the plane's normal on dir's side, the prism's highest Z is how far
    // it reaches past the plane.
    gp_Trsf toPlane;
    toPlane.SetTransformation(gp_Ax3(profileCog, sideNormal));
    Bnd_Box box;
    BRepBndLib::AddOptimal(prism.getShape().Moved(TopLoc_Location(toPlane)), box, false, false);
    if (box.IsVoid()) {
        return true;
    }
    return box.CornerMax().Z() > -Precision::Confusion();
}

// The extrusion that made the far piece or element named `name`, for the reference solver
// (ops#524, PLAN decision 182, N2): the feature its projection's tag names (Data::projectionTag()),
// when that is `geo` or a feature before it on its BaseFeature chain; `geo` itself without a name.
// A later feature (a Pocket, a dress-up, a primitive as the Tip) passes the Pad's pieces on with
// their names, and has no up-to faces or sweep of its own.
const FeatureExtrude* makerOf(const App::GeoFeature* geo, const char* name)
{
    if (!name || !name[0]) {
        return dynamic_cast<const FeatureExtrude*>(geo);
    }
    const long tag = Data::projectionTag(name);
    if (tag <= 0) {
        return nullptr;
    }
    // The chain is short; the bound only guards against a cycle
    const App::DocumentObject* feature = geo;
    for (int steps = 0; feature && steps < 10000; ++steps) {
        if (feature->getID() == tag) {
            return dynamic_cast<const FeatureExtrude*>(feature);
        }
        const auto partDesign = dynamic_cast<const PartDesign::Feature*>(feature);
        // FreeCAD-CH ops#654 S2: a studio step's pieces carry its naming tag, its owner's ID: the
        // owner made them
        if (partDesign && partDesign->StudioOwner.getValue() && partDesign->namingTag() == tag) {
            return dynamic_cast<const FeatureExtrude*>(partDesign->StudioOwner.getValue());
        }
        feature = partDesign ? partDesign->getBaseObject(true) : nullptr;
    }
    return nullptr;
}

// Whether `geo`'s shape may be read with its current placement for the piece made by `extrude`:
// each shape was made under the placement it has now (ops#522's window, review prA1b-r1, for the
// extrusion; ops#524 for a later feature).
bool madeUnderPlacements(const App::GeoFeature* geo, const FeatureExtrude* extrude)
{
    if (!extrude->shapeMadeUnderPlacement()) {
        return false;
    }
    if (geo == extrude) {
        return true;
    }
    const auto later = dynamic_cast<const PartDesign::Feature*>(geo);
    return later && !placedAheadOfShape(later);
}

// The direction a Pad or Pocket swept its profile along, for the reference solver (PR 366 round
// 6): Direction holds the one computeDirection() last used, in the body's frame. Turned into the
// target's own frame, without its placement, where its elements' fingerprints are measured. The
// target is the extrusion, or a later feature passing its pieces on (ops#524, N2).
bool sweepDirection(const App::GeoFeature* geo, const char* name, Base::Vector3d& direction)
{
    const auto extrude = makerOf(geo, name);
    if (!extrude || (extrude != geo && !madeUnderPlacements(geo, extrude))) {
        return false;
    }
    direction = geo->Placement.getValue().getRotation().inverse().multVec(
        extrude->Direction.getValue()
    );
    return direction.Length() > Precision::Confusion();
}

const bool sweepDirectionRegistered = (App::setElementSweepDirectionFunction(&sweepDirection), true);

// What the up-to hooks below read: the extrusion that made the piece, its up-to objects with the
// face each names (none: all of its faces), its direction and the target's placement (the point's
// frame). False when it can't be told (upToFaces()).
struct UpToContext
{
    const FeatureExtrude* extrude = nullptr;
    std::vector<std::pair<const App::DocumentObject*, std::string>> refs;
    Base::Vector3d along;
    Base::Placement placement;
};

bool upToContext(const App::GeoFeature* geo, const char* name, UpToContext& context)
{
    const auto extrude = makerOf(geo, name);
    if (!extrude || std::strcmp(extrude->SideType.getValueAsString(), "One side") != 0
        || !madeUnderPlacements(geo, extrude)) {
        return false;
    }
    context.extrude = extrude;
    const std::string method = extrude->Type.getValueAsString();
    if (method == "UpToFace") {
        const auto& subs = extrude->UpToFace.getSubValues();
        if (subs.size() > 1) {
            return false;
        }
        context.refs.emplace_back(extrude->UpToFace.getValue(), subs.empty() ? std::string() : subs[0]);
    }
    else if (method == "UpToShape") {
        for (const auto& [ref, subs] : extrude->UpToShape.getSubListValues()) {
            if (subs.empty() || (subs.size() == 1 && subs[0].empty())) {
                context.refs.emplace_back(ref, std::string());
            }
            for (const auto& sub : subs) {
                if (!sub.empty()) {
                    context.refs.emplace_back(ref, sub);
                }
            }
        }
    }
    context.along = extrude->Direction.getValue();
    context.placement = geo->Placement.getValue();
    if (context.refs.empty() || context.along.Length() <= Precision::Confusion()) {
        return false;
    }
    for (const auto& ref : context.refs) {
        if (!ref.first || !ref.first->getNameInDocument() || ref.first->isDerivedFrom<App::Plane>()
            || ref.first->isDerivedFrom<Part::Datum>()) {
            return false;
        }
    }
    return true;
}

// An up-to object's faces (the one it names, or all) in its own frame, and the line through `at`
// (the target's point carried to the body's frame) along the sweep, in that frame too
bool upToFacesOf(
    const UpToContext& context,
    const App::DocumentObject* ref,
    const std::string& sub,
    const Base::Vector3d& at,
    std::vector<TopoShape>& faces,
    gp_Lin& line
)
{
    // The owner's placement, as Part::Feature::getTopoShape() applies it (Transform)
    Base::Matrix4D matrix;
    ref->getSubObject(nullptr, nullptr, &matrix);
    const Base::Placement inverse = Base::Placement(matrix).inverse();
    const TopoShape shape = Part::Feature::getTopoShape(
        ref,
        Part::ShapeOption::NeedSubElement | Part::ShapeOption::ResolveLink,
        sub.empty() ? nullptr : sub.c_str()
    );
    if (shape.isNull() || !shape.hasSubShape(TopAbs_FACE)) {
        return false;
    }
    Base::Vector3d origin;
    Base::Vector3d direction;
    inverse.multVec(at, origin);
    inverse.getRotation().multVec(context.along, direction);
    line = gp_Lin(gp_Pnt(origin.x, origin.y, origin.z), gp_Dir(direction.x, direction.y, direction.z));
    faces = shape.getSubTopoShapes(TopAbs_FACE);
    return true;
}

// Where `line` meets `face` nearest its origin, inside the face or on its boundary, with the
// state there; none when it doesn't
std::optional<std::pair<gp_Pnt2d, TopAbs_State>> meeting(const TopoDS_Face& face, const gp_Lin& line)
{
    BRepIntCurveSurface_Inter hits;
    hits.Init(face, line, Precision::Confusion());
    std::optional<std::pair<gp_Pnt2d, TopAbs_State>> nearest;
    double distance = 0.0;
    for (; hits.More(); hits.Next()) {
        if ((hits.State() == TopAbs_IN || hits.State() == TopAbs_ON)
            && (!nearest || std::abs(hits.W()) < distance)) {
            nearest = std::make_pair(gp_Pnt2d(hits.U(), hits.V()), hits.State());
            distance = std::abs(hits.W());
        }
    }
    return nearest;
}

// The up-to faces under a far piece's point, for the reference solver (ops#522, PLAN decision
// 168; App::ElementUpToFacesFunction): the faces of the one-sided Pad's or Pocket's UpToFace or
// UpToShape that made the piece (makerOf(): the target, or a feature before it, ops#524), as
// generateSingleExtrusionSide() takes them, that the line through the point along the sweep
// meets, inside them or on their boundary. The point comes in the target's own frame and goes to
// the frame the up-to shapes are taken in (with their placements) by the target's current
// placement, so it moves with a profile moved by placement; then into each face owner's own frame,
// where the face's box, area, normal, outer wire and the foot (where the line meets it, ops#524)
// are measured, so a plate moved by its owner's placement is the same plate. With `all`, every
// up-to face too (its normal and foot: none). A datum plane or another unbounded face, UpToFirst
// and UpToLast (the base's faces), an empty shape list (the base), two sides, a face whose normal
// can't be taken at the point, and a shape not made under the current Placement (between a
// recompute's positionByPrevious() and its new shape: review prA1b-r1; a later feature's too,
// ops#524) can't be told.
bool upToFaces(
    const App::GeoFeature* geo,
    const char* name,
    const Base::Vector3d& point,
    std::vector<Data::ElementFingerprint::UpToFace>& faces,
    std::vector<Data::ElementFingerprint::UpToFace>* all
)
{
    faces.clear();
    if (all) {
        all->clear();
    }
    UpToContext context;
    if (!upToContext(geo, name, context)) {
        return false;
    }
    Base::Vector3d at;
    context.placement.multVec(point, at);
    try {
        for (const auto& [ref, sub] : context.refs) {
            std::vector<TopoShape> shapeFaces;
            gp_Lin line;
            if (!upToFacesOf(context, ref, sub, at, shapeFaces, line)) {
                return false;
            }
            for (const auto& face : shapeFaces) {
                const TopoDS_Face& topoFace = TopoDS::Face(face.getShape());
                Bnd_Box box;
                BRepBndLib::AddOptimal(topoFace, box, false, false);
                if (box.IsVoid() || box.IsOpen()) {
                    return false;
                }
                box.SetGap(0.0);
                double x0 {}, y0 {}, z0 {}, x1 {}, y1 {}, z1 {};
                box.Get(x0, y0, z0, x1, y1, z1);
                const std::array<double, 6> corners {x0, y0, z0, x1, y1, z1};
                if (std::any_of(corners.begin(), corners.end(), [](double v) {
                        return Precision::IsInfinite(v);
                    })) {
                    return false;
                }
                GProp_GProps props;
                BRepGProp::SurfaceProperties(topoFace, props);
                const TopoDS_Wire outer = BRepTools::OuterWire(topoFace);
                GProp_GProps wireProps;
                if (outer.IsNull()) {
                    return false;
                }
                BRepGProp::LinearProperties(outer, wireProps);
                if (wireProps.Mass() <= Precision::Confusion()) {
                    return false;
                }
                const gp_Pnt wire = wireProps.CentreOfMass();
                Data::ElementFingerprint::UpToFace upTo;
                upTo.owner = ref->getNameInDocument();
                upTo.boxMin = Base::Vector3d(x0, y0, z0);
                upTo.boxMax = Base::Vector3d(x1, y1, z1);
                upTo.area = props.Mass();
                upTo.wireCentre = Base::Vector3d(wire.X(), wire.Y(), wire.Z());
                if (all) {
                    all->push_back(upTo);
                }
                // The meeting nearest to the point
                const auto met = meeting(topoFace, line);
                if (!met) {
                    continue;
                }
                BRepAdaptor_Surface surface(topoFace);
                gp_Pnt on;
                gp_Vec du;
                gp_Vec dv;
                surface.D1(met->first.X(), met->first.Y(), on, du, dv);
                const gp_Vec normal = du.Crossed(dv);
                if (normal.Magnitude() <= gp::Resolution()) {
                    return false;
                }
                upTo.normal = Base::Vector3d(normal.X(), normal.Y(), normal.Z()).Normalize();
                upTo.foot = Base::Vector3d(on.X(), on.Y(), on.Z());
                faces.push_back(std::move(upTo));
            }
        }
    }
    catch (const Standard_Failure&) {
        return false;
    }
    catch (const Base::Exception&) {
        return false;
    }
    return true;
}

const bool upToFacesRegistered = (App::setElementUpToFacesFunction(&upToFaces), true);

// Whether a lone far piece slid within its up-to face, for the reference solver (ops#524, PLAN
// decisions 182 and 199 (3); App::ElementUpToPathFunction). In the saved face's owner's own frame:
// the line along the sweep through the piece's point now (carried as upToFaces() carries it) meets
// exactly one of that owner's up-to faces, inside it and not on its boundary, and so does the line
// through the saved foot, on the same face; then the path stays on the face when no boundary edge
// of it (its holes' included) meets the strip that the segment between the two meetings spans
// along the sweep: an exact section, no sampling. A piece moved along the sweep alone stays at its
// place. A seam edge met, and nothing else, can't be told (the path may go round a periodic face
// through it); nor can the rest that isn't one meeting inside the face at each end.
std::optional<bool> upToPath(
    const App::GeoFeature* geo,
    const char* name,
    const Data::ElementFingerprint::UpToFace& saved,
    const Base::Vector3d& point
)
{
    UpToContext context;
    if (!saved.foot || !upToContext(geo, name, context)) {
        return std::nullopt;
    }
    Base::Vector3d at;
    context.placement.multVec(point, at);
    try {
        std::optional<TopoDS_Face> under;
        gp_Pnt now;
        gp_Dir along;
        for (const auto& [ref, sub] : context.refs) {
            if (saved.owner != ref->getNameInDocument()) {
                continue;
            }
            std::vector<TopoShape> shapeFaces;
            gp_Lin line;
            if (!upToFacesOf(context, ref, sub, at, shapeFaces, line)) {
                return std::nullopt;
            }
            along = line.Direction();
            for (const auto& face : shapeFaces) {
                const TopoDS_Face& topoFace = TopoDS::Face(face.getShape());
                const auto met = meeting(topoFace, line);
                if (!met) {
                    continue;
                }
                if (under || met->second != TopAbs_IN) {
                    return std::nullopt;  // two faces, or on the boundary
                }
                under = topoFace;
                now = BRepAdaptor_Surface(topoFace).Value(met->first.X(), met->first.Y());
            }
        }
        if (!under) {
            return std::nullopt;
        }
        const gp_Pnt foot(saved.foot->x, saved.foot->y, saved.foot->z);
        const auto old = meeting(*under, gp_Lin(foot, along));
        if (!old || old->second != TopAbs_IN) {
            return std::nullopt;
        }
        const gp_Pnt from = BRepAdaptor_Surface(*under).Value(old->first.X(), old->first.Y());
        // The segment's part across the sweep; none: the piece stayed where it was, seen along it
        gp_Vec across(from, now);
        across -= gp_Vec(along) * across.Dot(gp_Vec(along));
        const double length = across.Magnitude();
        if (length <= Precision::Confusion()) {
            return true;
        }
        // The strip: from `from` across to `now`, and far along the sweep both ways, past the face
        Bnd_Box box;
        BRepBndLib::AddOptimal(*under, box, false, false);
        if (box.IsVoid() || box.IsOpen()) {
            return std::nullopt;
        }
        const double reach = std::sqrt(box.SquareExtent())
            + from.Distance(box.CornerMin()) + from.Distance(box.CornerMax()) + 1.0;
        const gp_Dir x(across);
        const gp_Ax3 frame(from, x.Crossed(along), x);  // its Y axis is the sweep
        BRepBuilderAPI_MakeFace strip(gp_Pln(frame), 0.0, length, -reach, reach);
        if (!strip.IsDone()) {
            return std::nullopt;
        }
        // Whether the strip meets any of `edges`; empty when the section fails
        auto meets = [&](const TopoDS_Compound& edges) -> std::optional<bool> {
            BRepAlgoAPI_Section section(strip.Face(), edges, false);
            section.Build();
            if (!section.IsDone()) {
                return std::nullopt;
            }
            const TopoDS_Shape& met = section.Shape();
            return TopExp_Explorer(met, TopAbs_VERTEX).More()
                || TopExp_Explorer(met, TopAbs_EDGE).More();
        };
        TopoDS_Compound boundary;
        TopoDS_Compound seams;
        BRep_Builder builder;
        builder.MakeCompound(boundary);
        builder.MakeCompound(seams);
        bool anySeam = false;
        for (TopExp_Explorer edges(*under, TopAbs_EDGE); edges.More(); edges.Next()) {
            const TopoDS_Edge& edge = TopoDS::Edge(edges.Current());
            const bool seam = BRep_Tool::IsClosed(edge, *under);
            builder.Add(seam ? seams : boundary, edge);
            anySeam = anySeam || seam;
        }
        const auto crosses = meets(boundary);
        if (!crosses || *crosses) {
            return crosses ? std::optional<bool>(false) : std::nullopt;
        }
        if (anySeam) {
            const auto throughSeam = meets(seams);
            if (!throughSeam || *throughSeam) {
                return std::nullopt;
            }
        }
        return true;
    }
    catch (const Standard_Failure&) {
        return std::nullopt;
    }
    catch (const Base::Exception&) {
        return std::nullopt;
    }
}

const bool upToPathRegistered = (App::setElementUpToPathFunction(&upToPath), true);
}  // namespace

FeatureExtrude::FeatureExtrude()
{
    // The reference solver (ops#7, Task 2 PR 5): the pieces of a split UpToFace are equivalent
    // when the extrusion reaches the same with each (upToFaceReached()). Only side 1 of a
    // one-sided or symmetric extrusion from the profile plane is probed; elsewhere, and for
    // UpToFace2, no candidates are equivalent.
    UpToFace.setElementPolicy(App::PropertyLinkBase::ElementPolicy::Equivalent);
    UpToFace.setEquivalenceProbe(
        [this](int index, const std::string& sub) -> std::optional<Base::Placement> {
            const std::string side = SideType.getValueAsString();
            if (index != 0 || std::strcmp(Type.getValueAsString(), "UpToFace") != 0
                || (side != "One side" && side != "Symmetric")
                || std::strcmp(StartType.getValueAsString(), "Profile plane") != 0) {
                return std::nullopt;
            }
            try {
                App::DocumentObject* ref = UpToFace.getValue();
                if (!ref || ref->isDerivedFrom<App::Plane>()) {
                    return std::nullopt;
                }
                TopoShape profile = getTopoShapeVerifiedFace();
                // buildExtrusion()'s direction, without computeDirection()'s property writes
                Base::Vector3d sketchVector = getProfileNormal();
                Base::Vector3d direction = sketchVector;
                if (UseCustomVector.getValue()) {
                    const Base::Vector3d& custom = Direction.getValue();
                    if (std::fabs(custom.x) >= Precision::Confusion()
                        || std::fabs(custom.y) >= Precision::Confusion()
                        || std::fabs(custom.z) >= Precision::Confusion()) {
                        direction = custom;
                    }
                }
                else if (ReferenceAxis.getValue()) {
                    Base::Vector3d base;
                    Base::Vector3d axis;
                    getAxis(
                        ReferenceAxis.getValue(),
                        ReferenceAxis.getSubValues(),
                        base,
                        axis,
                        ForbiddenAxis::NotPerpendicularWithNormal
                    );
                    direction = sweepsAgainstNormal() ? -axis : axis;
                }
                auto invObjLoc = getLocation().Inverted();
                gp_Dir dir(direction.x, direction.y, direction.z);
                dir.Transform(invObjLoc.Transformation());
                if (Reversed.getValue()) {
                    dir.Reverse();
                }
                profile.move(invObjLoc);
                TopoShape face = Part::Feature::getTopoShape(
                    ref,
                    Part::ShapeOption::NeedSubElement | Part::ShapeOption::ResolveLink
                        | Part::ShapeOption::Transform,
                    sub.c_str()
                );
                face.move(invObjLoc);
                return upToFaceReached(face, profile, dir);
            }
            catch (Base::Exception&) {
            }
            catch (Standard_Failure&) {
            }
            return std::nullopt;
        }
    );
}

short FeatureExtrude::mustExecute() const
{
    if (Placement.isTouched() || SideType.isTouched() || Type.isTouched() || Type2.isTouched()
        || Length.isTouched() || Length2.isTouched() || TaperAngle.isTouched()
        || TaperAngle2.isTouched() || UseCustomVector.isTouched() || Direction.isTouched()
        || ReferenceAxis.isTouched() || AlongSketchNormal.isTouched() || Offset.isTouched()
        || Offset2.isTouched() || StartType.isTouched() || StartOffset.isTouched()
        || StartReference.isTouched() || UpToFace.isTouched() || UpToFace2.isTouched()
        || UpToShape.isTouched() || UpToShape2.isTouched()) {
        return 1;
    }
    return ProfileBased::mustExecute();
}

Base::Vector3d FeatureExtrude::computeDirection(const Base::Vector3d& sketchVector, bool inverse)
{
    Base::Vector3d extrudeDirection;

    if (!UseCustomVector.getValue()) {
        if (!ReferenceAxis.getValue()) {
            // use sketch's normal vector for direction
            extrudeDirection = sketchVector;
            AlongSketchNormal.setReadOnly(true);
        }
        else {
            // update Direction from ReferenceAxis
            App::DocumentObject* pcReferenceAxis = ReferenceAxis.getValue();
            const std::vector<std::string>& subReferenceAxis = ReferenceAxis.getSubValues();
            Base::Vector3d base;
            Base::Vector3d dir;
            getAxis(pcReferenceAxis, subReferenceAxis, base, dir, ForbiddenAxis::NotPerpendicularWithNormal);
            // The class's direction, not the Operation's: a Pad can cut and a Pocket can add
            // (FreeCAD-CH ops#640), and each keeps the side it sweeps to
            extrudeDirection = inverse ? -dir : dir;
        }
    }
    else {
        // use the given vector
        // if null vector, use sketchVector
        if ((fabs(Direction.getValue().x) < Precision::Confusion())
            && (fabs(Direction.getValue().y) < Precision::Confusion())
            && (fabs(Direction.getValue().z) < Precision::Confusion())) {
            Direction.setValue(sketchVector);
        }
        extrudeDirection = Direction.getValue();
    }

    // disable options of UseCustomVector
    Direction.setReadOnly(!UseCustomVector.getValue());
    ReferenceAxis.setReadOnly(UseCustomVector.getValue());
    // UseCustomVector allows AlongSketchNormal but !UseCustomVector does not forbid it
    if (UseCustomVector.getValue()) {
        AlongSketchNormal.setReadOnly(false);
    }

    // explicitly set the Direction so that the dialog shows also the used direction
    // if the sketch's normal vector was used
    Direction.setValue(extrudeDirection);
    return extrudeDirection;
}

bool FeatureExtrude::hasTaperedAngle() const
{
    return fabs(TaperAngle.getValue()) > Base::toRadians(Precision::Angular())
        || fabs(TaperAngle2.getValue()) > Base::toRadians(Precision::Angular());
}

void FeatureExtrude::onChanged(const App::Property* prop)
{
    if (prop == &Midplane && !isRestoring() && !migratingDeprecatedProperties) {
        // Deprecation notice: Midplane property is deprecated and has been replaced by SideType in
        // FreeCAD 1.1 when FeatureExtrude was refactored.
        const char* impliedSideType = Midplane.getValue() ? "Symmetric" : "One side";

        // Scripts routinely assign every property, so only scream when the write actually
        // asks for something SideType is not already saying.
        if (SideType.getValueAsString() != std::string(impliedSideType)) {
            App::DocumentObject* obj = Profile.getValue();
            auto baseName = obj ? obj->getNameInDocument() : "";
            Base::Console().warning(
                "The 'Midplane' property being set for the extrusion of %s is deprecated and has "
                "been replaced by the 'SideType' property in FeatureExtrude; assuming "
                "SideType='%s'. Please update your script, this property will be removed in a"
                " future version.\n",
                baseName,
                impliedSideType
            );
            SideType.setValue(impliedSideType);
        }
    }
    ProfileBased::onChanged(prop);
}

TopoShape FeatureExtrude::makeShellFromUpToShape(TopoShape shape, TopoShape sketchshape, gp_Dir& dir)
{

    // Find nearest/furthest face
    std::vector<Part::cutTopoShapeFaces> cfaces = Part::findAllFacesCutBy(shape, sketchshape, dir);
    if (cfaces.empty()) {
        dir = -dir;
        cfaces = Part::findAllFacesCutBy(shape, sketchshape, dir);
    }

    if (cfaces.empty()) {
        return shape;
    }

    struct Part::cutTopoShapeFaces* nearFace {};
    struct Part::cutTopoShapeFaces* farFace {};
    nearFace = farFace = &cfaces.front();
    for (auto& face : cfaces) {
        if (face.distsq > farFace->distsq) {
            farFace = &face;
        }
        else if (face.distsq < nearFace->distsq) {
            nearFace = &face;
        }
    }

    if (nearFace != farFace) {
        std::vector<TopoShape> faceList;
        for (auto& face : shape.getSubTopoShapes(TopAbs_FACE)) {
            if (!(face == farFace->face)) {
                // don't use the last face so the shell is open
                // and OCC works better
                faceList.push_back(face);
            }
        }
        return shape.makeElementCompound(faceList);
    }
    return shape;
}

void FeatureExtrude::updateProperties()
{
    std::string sideTypeVal = SideType.getValueAsString();
    std::string methodSide1 = Type.getValueAsString();
    std::string methodSide2 = Type2.getValueAsString();

    bool isLength1Enabled = false;
    bool isTaper1Visible = false;
    bool isUpToFace1Enabled = false;
    bool isUpToShape1Enabled = false;
    bool isOffset1Enabled = false;

    bool isType2Enabled = false;
    bool isLength2Enabled = false;
    bool isTaper2Visible = false;
    bool isUpToFace2Enabled = false;
    bool isUpToShape2Enabled = false;
    bool isOffset2Enabled = false;

    bool currentAlongSketchNormalEnabled = false;

    auto configureSideProperties = [&](const std::string& method,
                                       bool& lengthEnabled,
                                       bool& taperVisible,
                                       bool& upToFaceEnabled,
                                       bool& upToShapeEnabled,
                                       bool& localAlongSketchNormal,
                                       bool& localOffset) {
        if (method == "Length") {
            lengthEnabled = true;
            taperVisible = true;
            localAlongSketchNormal = true;
        }
        else if (method == "UpToFace" || method == "UpToVertex") {
            // up to a vertex: UpToFace holds the vertex (ops#640 rank 22)
            upToFaceEnabled = true;
            localOffset = true;
        }
        else if (method == "UpToShape") {
            upToShapeEnabled = true;
            localOffset = true;
        }
        else if (method == "UpToLast" || method == "UpToFirst") {
            localOffset = true;
        }
        else if (method == "ThroughAll") {
            taperVisible = true;
        }
    };

    if (sideTypeVal == "One side") {
        bool side1ASN = false;
        configureSideProperties(
            methodSide1,
            isLength1Enabled,
            isTaper1Visible,
            isUpToFace1Enabled,
            isUpToShape1Enabled,
            side1ASN,
            isOffset1Enabled
        );
        currentAlongSketchNormalEnabled = side1ASN;
    }
    else if (sideTypeVal == "Two sides") {
        isType2Enabled = true;

        bool side1ASN = false;
        configureSideProperties(
            methodSide1,
            isLength1Enabled,
            isTaper1Visible,
            isUpToFace1Enabled,
            isUpToShape1Enabled,
            side1ASN,
            isOffset1Enabled
        );

        bool side2ASN = false;
        configureSideProperties(
            methodSide2,
            isLength2Enabled,
            isTaper2Visible,
            isUpToFace2Enabled,
            isUpToShape2Enabled,
            side2ASN,
            isOffset2Enabled
        );

        currentAlongSketchNormalEnabled = side1ASN || side2ASN;  // Enable if either side needs it
    }
    else if (sideTypeVal == "Symmetric") {
        bool symASN = false;
        configureSideProperties(
            methodSide1,
            isLength1Enabled,
            isTaper1Visible,
            isUpToFace1Enabled,
            isUpToShape1Enabled,
            symASN,
            isOffset1Enabled
        );
        currentAlongSketchNormalEnabled = symASN;
    }

    Length.setReadOnly(!isLength1Enabled);
    TaperAngle.setReadOnly(!isTaper1Visible);
    UpToFace.setReadOnly(!isUpToFace1Enabled);
    UpToShape.setReadOnly(!isUpToShape1Enabled);
    Offset.setReadOnly(!isOffset1Enabled);

    Type2.setReadOnly(!isType2Enabled);
    Length2.setReadOnly(!isLength2Enabled);
    TaperAngle2.setReadOnly(!isTaper2Visible);
    UpToFace2.setReadOnly(!isUpToFace2Enabled);
    UpToShape2.setReadOnly(!isUpToShape2Enabled);
    Offset2.setReadOnly(!isOffset2Enabled);

    const bool isStartOffsetEnabled = std::strcmp(StartType.getValueAsString(), "Profile plane") != 0;
    StartOffset.setReadOnly(!isStartOffsetEnabled);
    StartReference.setReadOnly(std::strcmp(StartType.getValueAsString(), "Reference") != 0);

    AlongSketchNormal.setReadOnly(!currentAlongSketchNormalEnabled);
}

void FeatureExtrude::setupObject()
{
    ProfileBased::setupObject();
}

double FeatureExtrude::getStartOffset() const
{
    const char* startType = StartType.getValueAsString();
    if (std::strcmp(startType, "Profile plane") == 0) {
        return 0.0;
    }

    gp_Dir dir = Base::convertTo<gp_Dir>(Direction.getValue());
    if (Reversed.getValue()) {
        dir.Reverse();
    }
    if (std::strcmp(startType, "Offset") == 0) {
        return StartOffset.getValue();
    }

    TopLoc_Location identity;
    return getStartReferenceOffset(
        getTopoShapeVerifiedFace(),
        StartReference,
        dir,
        StartOffset.getValue(),
        identity
    );
}

void FeatureExtrude::noteReachesNothing()
{
    // Onshape's words (hands-on check R7, ops#640): an info, the feature stays valid
    static const std::string text = "Selected tools and targets do not intersect";
    // A sibling says it in its own words: "doesn't touch <part>" (warnIfMissing, ops#325)
    if (SiblingOf.getValue()) {
        return;
    }
    if (auto doc = getDocument()) {
        const char* previous = doc->getWarningDescription(this);
        doc->setWarning(this, previous && *previous ? std::string(previous) + "\n" + text : text);
    }
}

namespace
{
// Whether the boxes of a Remove's or an Intersect's tool and of its base are apart (ops#640 H3)
bool boxesApart(const TopoShape& tool, const TopoShape& base)
{
    Bnd_Box toolBox;
    Bnd_Box baseBox;
    BRepBndLib::Add(tool.getShape(), toolBox, /*useTriangulation=*/false);
    BRepBndLib::Add(base.getShape(), baseBox, /*useTriangulation=*/false);
    toolBox.Enlarge(Precision::Confusion());
    return toolBox.IsOut(baseBox);
}

double volumeOf(const TopoShape& shape)
{
    GProp_GProps props;
    BRepGProp::VolumeProperties(shape.getShape(), props);
    return props.Mass();
}

/// A raw boolean that leaves its inputs as they are (fx1167 4): OCCT's default may raise the
/// tolerances of an input's edges and vertices in place, and a tool made from the base shares
/// them with the base, so a later route would read a changed base
template<typename Op>
TopoDS_Shape keepingInputs(const TopoDS_Shape& object, const TopoDS_Shape& tool)
{
    Op op;
    TopTools_ListOfShape objects;
    TopTools_ListOfShape tools;
    objects.Append(object);
    tools.Append(tool);
    op.SetArguments(objects);
    op.SetTools(tools);
    op.SetNonDestructive(Standard_True);
    op.Build();
    if (!op.IsDone()) {
        return {};
    }
    return op.Shape();
}

/// FreeCAD-CH ops#1167 (notes/uptonext-onshape-rule-1167.md 3 (b) 3): whether two tools are the same
/// solid: equal volumes and nothing of \a rule outside \a today (containment with equal volume is
/// equality). Equal volume alone is not: three steps can match a blind prism's volume. A cut that
/// fails says "not the same"
bool sameSolid(const TopoShape& today, const TopoShape& rule)
{
    if (today.isNull() || rule.isNull()) {
        return false;
    }
    const double was = volumeOf(today);
    const double tol = std::max(1e-6, 1e-6 * std::abs(was));
    if (std::abs(volumeOf(rule) - was) > tol) {
        return false;
    }
    try {
        const TopoDS_Shape beyond =
            keepingInputs<BRepAlgoAPI_Cut>(rule.getShape(), today.getShape());
        if (beyond.IsNull()) {
            return false;
        }
        return std::abs(volumeOf(TopoShape(beyond))) <= tol;
    }
    catch (const Standard_Failure&) {
        return false;
    }
}

// Whether a Remove's tool missed its base (ops#640 H3), the cut done: judged by volume, not by
// contact, so a tool that only shares a face with the base (a sketch on the top face, the cut
// pointing out of the part: hands-on check R5) counts as a miss. The tolerance scales with the
// tool (a real cut removes a fair part of it) plus the base's own rounding
bool cutMissed(const TopoShape& tool, const TopoShape& base, const TopoShape& result)
{
    if (result.isNull() || !result.hasSubShape(TopAbs_SOLID)) {
        return false;
    }
    const double baseVolume = volumeOf(base);
    const double removed = baseVolume - volumeOf(result);
    const double tolerance = 1e-6 * std::fabs(volumeOf(tool)) + 1e-9 * std::fabs(baseVolume);
    return std::fabs(removed) <= tolerance;
}

// Whether a cut removed nothing of what its tool holds (ops#1168): the miss of cutMissed judged
// against the tool alone, the retry's trigger. On a large base cutMissed's rounding term outweighs a
// small tool's whole volume, so it calls a right small cut (a hole r 1 in a 4000 mm block) a miss,
// and the retry refused every right rung of it (review r1 L1). Where the base's volume noise is
// above this tolerance a dropped cut is not retried and stays as today (the design's accepted risk
// 3). Check b keeps cutMissed: a rung it refuses only makes a dropped cut fail loudly, while a
// tolerance under the noise would let a rung that removes nothing through (fix reviews F2, G2; a
// measure near the tool was read wrong on model T's dropped cut itself)
bool cutRemovedNothing(const TopoShape& tool, const TopoShape& base, const TopoShape& result)
{
    if (result.isNull() || !result.hasSubShape(TopAbs_SOLID)) {
        return false;
    }
    const double removed = volumeOf(base) - volumeOf(result);
    return std::fabs(removed) <= 1e-6 * std::fabs(volumeOf(tool));
}

// The point an end up to a vertex goes to (FreeCAD-CH ops#640 rank 22), in global coordinates:
// the linked vertex (of a part, a sketch or a datum point), or a coordinate system's point
gp_Pnt upToVertexPoint(const App::PropertyLinkSub& link)
{
    App::DocumentObject* ref = link.getValue();
    if (!ref) {
        throw Base::ValueError(QT_TRANSLATE_NOOP("Exception", "Select the vertex to extrude up to"));
    }
    const auto& subs = link.getSubValues();
    if (subs.size() > 1) {
        throw Base::ValueError(
            QT_TRANSLATE_NOOP("Exception", "The vertex link names several elements; select one vertex")
        );
    }
    const std::string sub = subs.empty() ? std::string() : subs.front();
    // A coordinate system's or an origin's point, linked through the system (the field's pick)
    App::DocumentObject* element = ref;
    if (!sub.empty() && ref->getDocument()) {
        if (auto named = ref->getDocument()->getObject(sub.c_str())) {
            element = named;
        }
    }
    if (auto point = freecad_cast<App::Point*>(element)) {
        return Base::convertTo<gp_Pnt>(point->getBasePoint());
    }
    const TopoShape shape = Part::Feature::getTopoShape(
        ref,
        Part::ShapeOption::NeedSubElement | Part::ShapeOption::ResolveLink
            | Part::ShapeOption::Transform,
        sub.empty() ? nullptr : sub.c_str()
    );
    if (shape.isNull() || shape.hasSubShape(TopAbs_EDGE)
        || shape.countSubShapes(TopAbs_VERTEX) != 1) {
        throw Base::ValueError(
            QT_TRANSLATE_NOOP("Exception", "Up to vertex: the reference isn't a vertex or a point")
        );
    }
    return BRep_Tool::Pnt(TopoDS::Vertex(shape.getSubShape(TopAbs_VERTEX, 1)));
}

// The plane (a point and its normal, in global coordinates) of the face a side goes up to, where
// that side is better built blind when the plane is parallel to the profile plane (FreeCAD-CH
// ops#751; the caller tests that in the frame it builds in): the face is planar, and the profile
// holds an edge that is neither a line nor a circle (an ellipse, a spline). A straight extrusion
// ends on a plane parallel to its profile whatever the face's extent (the up-to prism takes the
// whole plane of a face smaller than the profile too), so the blind side reaching it is the same
// solid. BRepFeat's prism returns such an edge's end on the face as an approximated intersection
// curve, in pieces (the replica's #161: two B-splines where Onshape has one ellipse, so a later
// feature finds two edges, and two faces, for one). Nothing for any other reference (a datum, a
// curved face) or profile (lines and circles end exact either way, and keep their names)
std::optional<gp_Ax1> upToPlaneForBlindSide(
    const App::PropertyLinkSub& link,
    const TopoShape& profile
)
{
    App::DocumentObject* ref = link.getValue();
    const auto& subs = link.getSubValues();
    if (!ref || subs.size() != 1 || subs.front().empty() || profile.isNull()) {
        return std::nullopt;
    }
    bool approximated = false;
    for (TopExp_Explorer it(profile.getShape(), TopAbs_EDGE); it.More(); it.Next()) {
        const TopoDS_Edge& edge = TopoDS::Edge(it.Current());
        if (BRep_Tool::Degenerated(edge)) {
            continue;
        }
        const GeomAbs_CurveType type = BRepAdaptor_Curve(edge).GetType();
        if (type != GeomAbs_Line && type != GeomAbs_Circle) {
            approximated = true;
            break;
        }
    }
    if (!approximated) {
        return std::nullopt;
    }
    TopoShape shape;
    try {
        // A studio owner's face: as the part has it just before the owner, as the side
        // itself reads it (ProfileBased::getUpToFaceFromLinkSub(), ops#848)
        std::string why;
        shape = studioElementAt(
            freecad_cast<App::DocumentObject*>(link.getContainer()),
            ref,
            subs.front(),
            &why
        );
        if (!why.empty()) {
            return std::nullopt;
        }
        if (shape.isNull()) {
            shape = Part::Feature::getTopoShape(
                ref,
                Part::ShapeOption::NeedSubElement | Part::ShapeOption::ResolveLink
                    | Part::ShapeOption::Transform,
                subs.front().c_str()
            );
        }
    }
    catch (const Base::Exception&) {
        return std::nullopt;
    }
    catch (const Standard_Failure&) {
        return std::nullopt;
    }
    if (shape.isNull() || shape.countSubShapes(TopAbs_FACE) != 1) {
        return std::nullopt;
    }
    const BRepAdaptor_Surface surface(TopoDS::Face(shape.getSubShape(TopAbs_FACE, 1)));
    if (surface.GetType() != GeomAbs_Plane) {
        return std::nullopt;
    }
    return surface.Plane().Axis();
}

// Set while a studio owner builds one region of its profile (ops#654 S2), so that the region's
// own side is built as today's, against the one part it meets
thread_local bool ownerRegionRunning = false;

// Set while a Body feature's "Up to next" builds today's tool to compare with the rule's (ops#1167),
// so that build is today's
thread_local bool bodyUpToNextRunning = false;

/* FreeCAD-CH ops#654 T3 (notes/patterns-design.md 3.3, Reapply): set while a pattern with Reapply
 * on re-runs this extrusion at one of its instances. The run is the seed's own, in the feature's
 * frame, against the instance's surroundings carried back onto the seed by the inverse instance
 * transform: the base at that instance and the fixed references (the up-to face, shape or vertex:
 * Onshape re-intersects the same face per instance, O6). The profile, its support face and the
 * direction stay. The tool the run makes, moved by the instance transform, is the instance
 * re-solved where it is (a rigid motion or a mirror carries the whole construction). The run
 * writes nothing of the feature: its tool goes here */
struct ReapplyRun
{
    gp_Trsf toSeed;         ///< the instance's surroundings onto the seed's, in the feature's frame
    TopoShape base;         ///< the base at the instance, carried onto the seed (feature's frame)
    std::string partLabel;  ///< the pattern's part, for messages
    TopoShape tool;         ///< the tool made (out)
    /// FreeCAD-CH ops#963 A (notes/reapply-own-upto-963.md): the up-to references one of the
    /// pattern's originals made, as ReapplyOwn bits (FeatureTransformed.cpp decides them). At the
    /// instance such a reference is the instance's own copy, which carried back onto the seed is
    /// the seed's reference itself: it is read unmoved (toSeed not applied), and it must lie on the
    /// base carried back (else the instance's copy isn't there)
    unsigned own = 0;
};
thread_local ReapplyRun* reapplyRun = nullptr;

/// ReapplyRun::own's bits, one per up-to property (FeatureTransformed.cpp has the same values)
enum ReapplyOwn : unsigned
{
    OwnUpToFace = 1,
    OwnUpToFace2 = 2,
    OwnUpToShape = 4,
    OwnUpToShape2 = 8,
};

/// Whether prop, one of feature's up-to properties, holds a reference that the pattern re-running
/// feature made itself (ops#963 A)
bool reapplyOwn(const FeatureExtrude& feature, const App::Property& prop)
{
    if (!reapplyRun || !reapplyRun->own) {
        return false;
    }
    const unsigned bit = &prop == &feature.UpToFace ? OwnUpToFace
        : &prop == &feature.UpToFace2               ? OwnUpToFace2
        : &prop == &feature.UpToShape               ? OwnUpToShape
        : &prop == &feature.UpToShape2              ? OwnUpToShape2
                                                    : 0u;
    return (reapplyRun->own & bit) != 0;
}

/// ops#963 A: an own reference at a pattern's instance must lie on the instance's base carried back
/// (PartDesign::requireOwnOnBase below)
void requireOwnOnRunBase(const TopoDS_Shape& reference)
{
    PartDesign::requireOwnOnBase(reference, reapplyRun->base.getShape());
}

/// Why ownerUpToNext() refused a region (FreeCAD-CH ops#1167): a Body feature fails only on
/// NothingAhead, and keeps today's result on the others
enum class UpToNextRefusal
{
    None,
    NotPlanar,
    Mixed,         ///< the region starts partly inside the part and partly outside it
    NothingAhead,  ///< part of the region meets nothing ahead: a real share of the far cap
    Sliver,        ///< as NothingAhead, by a share of the far cap no larger than the area tolerance
    Joined,        ///< as NothingAhead by the cut's pieces, but the part stops every line of sight
};

/// A Mixed region's pieces, from the run that refused it (FreeCAD-CH ops#1191,
/// notes/uptonext-multiregion-1191.md 5): what a Body feature's check of today's route compares
struct MixedPieces
{
    std::vector<TopoShape> gap;       ///< the sweep's pieces outside the part that start on the region
    std::vector<TopoShape> material;  ///< those inside it
    bool gapColumnar = false;  ///< every gap piece lies over its own start (nothing runs sideways)
    bool materialColumnar = false;
    bool gapReachesFarEnd = false;  ///< the air part meets nothing ahead, by the pieces
};

/** A studio owner's "Up to next" for one region against the one part it meets (FreeCAD-CH ops#654
 * S2, notes/onshape-facts.md O8h), and a Body feature's (ops#1167, notes/uptonext-onshape-rule-1167.md):
 * the region's sweep ahead (reach long) split by the part, keeping the pieces that start on the
 * region. Starting outside the part they are the gap up to where the part begins, so a stepped
 * bottom gives a stepped tool; starting inside it, the material up to where it ends. Then every
 * connected piece of the rest of the sweep that does not reach its far end joins them (ops#1167):
 * what stands before the boundary that closes the whole region goes with the tool (free-standing
 * bars a cut runs past, a void the cut re-enters). A region that starts partly inside and partly
 * outside, or part of which meets nothing ahead, fails the whole feature (the loud choice;
 * unverified on Onshape); \a why, when given, says which */
TopoShape ownerUpToNext(
    const FeatureExtrude& owner,
    const TopoShape& region,
    const TopoShape& part,
    const gp_Dir& dir,
    double reach,
    const std::string& which,
    UpToNextRefusal* why = nullptr,
    MixedPieces* mixed = nullptr
)
{
    auto refuse = [&](UpToNextRefusal reason, const std::string& text) {
        if (why) {
            *why = reason;
        }
        throw Base::ValueError(text);
    };
    const double tol = Precision::Confusion() * 10;
    TopoDS_Face start = TopoDS::Face(region.getShape());
    BRepAdaptor_Surface startSurface(start);
    if (startSurface.GetType() != GeomAbs_Plane) {
        refuse(UpToNextRefusal::NotPlanar, which + " is not planar");
    }
    const gp_Pln plane = startSurface.Plane();
    GProp_GProps startProps;
    BRepGProp::SurfaceProperties(start, startProps);
    const double startArea = startProps.Mass();
    auto alongMax = [&](const TopoDS_Shape& shape, double sign = 1.0) {
        double most = -std::numeric_limits<double>::max();
        for (TopExp_Explorer it(shape, TopAbs_VERTEX); it.More(); it.Next()) {
            gp_Pnt p = BRep_Tool::Pnt(TopoDS::Vertex(it.Current()));
            most = std::max(most, sign * gp_Vec(p.XYZ()).Dot(gp_Vec(dir)));
        }
        return sign * most;
    };
    // The nearest the start comes along dir: the sweep's far end lies reach beyond it
    const double s0 = alongMax(start, -1.0);
    // The area of solid's faces lying on the region's plane moved by shift along dir: its share
    // of the start (shift 0) or of the sweep's far cap (shift reach)
    auto areaOnPlane = [&](const TopoDS_Shape& solid, double shift) {
        const gp_Pln onPlane = plane.Translated(shift * gp_Vec(dir));
        double area = 0.0;
        for (TopExp_Explorer it(solid, TopAbs_FACE); it.More(); it.Next()) {
            const TopoDS_Face& face = TopoDS::Face(it.Current());
            BRepAdaptor_Surface surface(face);
            if (surface.GetType() != GeomAbs_Plane) {
                continue;
            }
            const gp_Pln facePlane = surface.Plane();
            if (!facePlane.Axis().IsParallel(onPlane.Axis(), Precision::Angular())
                || onPlane.Distance(facePlane.Location()) > tol) {
                continue;
            }
            GProp_GProps props;
            BRepGProp::SurfaceProperties(face, props);
            area += props.Mass();
        }
        return area;
    };
    auto areaOnStart = [&](const TopoDS_Shape& solid) {
        return areaOnPlane(solid, 0.0);
    };

    TopoShape probe = owner.makeTopoShape();
    probe.makeElementPrism(region, reach * gp_Vec(dir));
    TopoShape outside = owner.makeTopoShape();
    outside.makeElementCut({probe, part});
    TopoShape inside = owner.makeTopoShape();
    inside.makeElementBoolean(Part::OpCodes::Common, {probe, part});

    auto startingPieces = [&](const TopoShape& shape, double& area) {
        std::vector<TopoShape> pieces;
        area = 0.0;
        if (shape.isNull()) {
            return pieces;
        }
        for (const TopoShape& solid : shape.getSubTopoShapes(TopAbs_SOLID)) {
            const double share = areaOnStart(solid.getShape());
            if (share > tol) {
                area += share;
                pieces.push_back(solid);
            }
        }
        return pieces;
    };
    double outsideArea = 0.0;
    double insideArea = 0.0;
    std::vector<TopoShape> gap = startingPieces(outside, outsideArea);
    std::vector<TopoShape> material = startingPieces(inside, insideArea);
    const double areaTol = std::max(1e-6, startArea * 1e-6);
    std::vector<TopoShape> pieces;
    if (std::abs(outsideArea - startArea) <= areaTol && insideArea <= areaTol) {
        pieces = std::move(gap);
    }
    else if (std::abs(insideArea - startArea) <= areaTol && outsideArea <= areaTol) {
        pieces = std::move(material);
    }
    else {
        if (mixed) {
            // ops#1191 (notes/uptonext-multiregion-1191.md 5, skeptic 2): a piece certifies a
            // point-by-point end only where it lies over its own start; one that runs sideways
            // past it (air over a low step, a slot open to the gap) joins what each point alone
            // would not reach
            auto columnar = [&](const std::vector<TopoShape>& set) {
                try {
                    for (const TopoShape& piece : set) {
                        BRep_Builder builder;
                        TopoDS_Compound starts;
                        builder.MakeCompound(starts);
                        for (TopExp_Explorer it(piece.getShape(), TopAbs_FACE); it.More(); it.Next()) {
                            if (areaOnStart(it.Current()) > tol) {
                                builder.Add(starts, it.Current());
                            }
                        }
                        BRepPrimAPI_MakePrism over(starts, reach * gp_Vec(dir));
                        if (!over.IsDone()) {
                            return false;
                        }
                        const TopoDS_Shape past =
                            keepingInputs<BRepAlgoAPI_Cut>(piece.getShape(), over.Shape());
                        const double size = std::abs(volumeOf(piece));
                        if (past.IsNull()
                            || std::abs(volumeOf(TopoShape(past))) > std::max(1e-6, 1e-6 * size)) {
                            return false;
                        }
                    }
                    return true;
                }
                catch (const Standard_Failure&) {
                    return false;
                }
            };
            mixed->gapColumnar = columnar(gap);
            mixed->materialColumnar = columnar(material);
            for (const TopoShape& piece : gap) {
                if (alongMax(piece.getShape()) >= s0 + reach - tol * 100) {
                    mixed->gapReachesFarEnd = true;
                }
            }
            mixed->gap = gap;
            mixed->material = material;
        }
        refuse(
            UpToNextRefusal::Mixed,
            which + " starts partly inside the part and partly outside it"
        );
    }
    // The far end is tested by vertices: every solid that reaches it holds part of the end cap
    auto reachesFarEnd = [&](const TopoDS_Shape& solid) {
        return alongMax(solid) >= s0 + reach - tol * 100;
    };
    double farShare = 0.0;
    bool farReached = false;
    std::vector<TopoDS_Shape> reaching;
    for (const TopoShape& piece : pieces) {
        if (reachesFarEnd(piece.getShape())) {
            farReached = true;
            farShare += areaOnPlane(piece.getShape(), reach);
            reaching.push_back(piece.getShape());
        }
    }
    // ops#1167 (fx1167 4, a team studio's up-to-next Pad): a piece that starts on the region and
    // reaches the far cap says only that the cut left the two connected. Where the part stops
    // every line of sight from that cap back to the region, the connection runs past the part
    // (a gap winding round it, or the cut's pieces joined through the part's tolerances), and the
    // region does meet something ahead. A line that sees nothing lies in a reaching piece at
    // every level, so the cap is narrowed to the points that do at the part's levels (its
    // vertices' and the midpoints between them, at most 64): a superset of the open share. Lines
    // from a grid on what is left (kept the part's tolerance from each face's boundary), or on
    // the whole cap when nothing is left that takes one, must each pass through material (not
    // graze a face or an edge). Between levels a curved face can narrow the open share past
    // what the levels show, so a grid can miss a narrow one there: then the region reads
    // Joined, and a Body feature builds today's result, integration's. A kernel failure leaves
    // the refusal standing
    auto everySightStopped = [&]() -> bool {
        try {
            const gp_Dir normal = plane.Axis().Direction();
            const double across = gp_Vec(dir).Dot(gp_Vec(normal));
            if (std::abs(across) < Precision::Angular()) {
                return false;
            }
            const gp_Pln farPlane = plane.Translated(reach * gp_Vec(dir));
            BRep_Builder builder;
            TopoDS_Compound cap;
            builder.MakeCompound(cap);
            for (const TopoDS_Shape& solid : reaching) {
                for (TopExp_Explorer it(solid, TopAbs_FACE); it.More(); it.Next()) {
                    const TopoDS_Face& face = TopoDS::Face(it.Current());
                    BRepAdaptor_Surface surface(face);
                    if (surface.GetType() == GeomAbs_Plane
                        && surface.Plane().Axis().IsParallel(farPlane.Axis(), Precision::Angular())
                        && farPlane.Distance(surface.Plane().Location()) <= tol) {
                        builder.Add(cap, face);
                    }
                }
            }
            // the levels, as shifts of the region's plane along dir
            std::vector<double> at;
            if (!inside.isNull()) {
                for (TopExp_Explorer it(inside.getShape(), TopAbs_VERTEX); it.More(); it.Next()) {
                    const gp_Pnt p = BRep_Tool::Pnt(TopoDS::Vertex(it.Current()));
                    at.push_back(gp_Vec(plane.Location(), p).Dot(gp_Vec(normal)) / across);
                }
            }
            std::sort(at.begin(), at.end());
            std::vector<double> all;
            for (std::size_t k = 0; k < at.size(); ++k) {
                if (k > 0 && at[k] - at[k - 1] > tol * 100) {
                    all.push_back(0.5 * (at[k - 1] + at[k]));
                }
                if (all.empty() || at[k] - all.back() > tol * 100) {
                    all.push_back(at[k]);
                }
            }
            all.erase(
                std::remove_if(
                    all.begin(),
                    all.end(),
                    [&](double h) { return h <= tol * 100 || h >= reach - tol * 100; }
                ),
                all.end()
            );
            // fewer levels give a larger superset: still sound, and the booleans stay bounded
            const std::size_t most = 64;
            std::vector<double> levels;
            for (std::size_t k = 0; k < all.size(); ++k) {
                if (all.size() <= most || k * most / all.size() != (k + 1) * most / all.size()) {
                    levels.push_back(all[k]);
                }
            }
            TopoDS_Shape candidate = cap;
            for (double h : levels) {
                if (!TopExp_Explorer(candidate, TopAbs_FACE).More()) {
                    break;
                }
                if (Part::KernelBudget::pastDeadline()) {
                    return false;
                }
                gp_Trsf down;
                down.SetTranslation((h - reach) * gp_Vec(dir));
                const TopoDS_Shape moved = candidate.Moved(TopLoc_Location(down));
                TopoDS_Compound kept;
                builder.MakeCompound(kept);
                for (const TopoDS_Shape& solid : reaching) {
                    const TopoDS_Shape common = keepingInputs<BRepAlgoAPI_Common>(solid, moved);
                    if (common.IsNull()) {
                        return false;
                    }
                    for (TopExp_Explorer it(common, TopAbs_FACE); it.More(); it.Next()) {
                        builder.Add(kept, it.Current());
                    }
                }
                candidate = kept.Moved(TopLoc_Location(down.Inverted()));
            }
            // a face's points nearer its boundary than the part's tolerance (twice its largest,
            // at most a hundredth of the region's size) are its tolerance's noise
            ShapeAnalysis_ShapeTolerance partTolerance;
            const double margin = std::max(
                tol,
                std::min(
                    2.0 * partTolerance.Tolerance(part.getShape(), 1),
                    1e-2 * std::sqrt(startArea)
                )
            );
            // calls `use` on a grid of the face's points kept the margin from its boundary (on
            // its centre of mass when the grid has none) until it returns false
            auto eachPoint = [&](const TopoDS_Face& face, const std::function<bool(gp_Pnt)>& use) {
                double u0 = 0.0;
                double u1 = 0.0;
                double v0 = 0.0;
                double v1 = 0.0;
                BRepTools::UVBounds(face, u0, u1, v0, v1);
                BRepAdaptor_Surface surface(face);
                auto interior = [&](double u, double v) {
                    BRepClass_FaceClassifier classify(face, gp_Pnt2d(u, v), margin);
                    return classify.State() == TopAbs_IN;
                };
                int found = 0;
                for (int steps : {7, 25}) {
                    for (int i = 0; i < steps; ++i) {
                        for (int j = 0; j < steps; ++j) {
                            const double u = u0 + (i + 0.5) / steps * (u1 - u0);
                            const double v = v0 + (j + 0.5) / steps * (v1 - v0);
                            if (interior(u, v)) {
                                ++found;
                                if (!use(surface.Value(u, v))) {
                                    return found;
                                }
                            }
                        }
                    }
                    if (found > 0) {
                        return found;
                    }
                }
                GProp_GProps props;
                BRepGProp::SurfaceProperties(face, props);
                double u = 0.0;
                double v = 0.0;
                ElSLib::Parameters(surface.Plane(), props.CentreOfMass(), u, v);
                if (interior(u, v)) {
                    ++found;
                    use(surface.Value(u, v));
                }
                return found;
            };
            IntCurvesFace_ShapeIntersector hits;
            hits.Load(part.getShape(), tol);
            BRepClass3d_SolidClassifier inPart(part.getShape());
            auto stopped = [&](const gp_Pnt& from) {
                const gp_Lin line(from, dir.Reversed());
                // back to just short of the region's plane (a part face on that plane is where
                // the region starts, not something ahead of it)
                hits.Perform(line, tol * 100, reach - tol * 100);
                if (!hits.IsDone() || hits.NbPnt() < 1) {
                    return false;
                }
                std::vector<double> w;
                for (int k = 1; k <= hits.NbPnt(); ++k) {
                    w.push_back(hits.WParameter(k));
                }
                // material that runs down to the region's plane ends there
                w.push_back(reach);
                std::sort(w.begin(), w.end());
                for (std::size_t k = 0; k + 1 < w.size(); ++k) {
                    if (w[k + 1] - w[k] > tol * 100) {
                        inPart.Perform(ElCLib::Value(0.5 * (w[k] + w[k + 1]), line), tol);
                        if (inPart.State() == TopAbs_IN) {
                            return true;
                        }
                    }
                }
                return false;
            };
            int samples = 0;
            bool allStopped = true;
            auto castFrom = [&](const TopoDS_Shape& faces) {
                for (TopExp_Explorer it(faces, TopAbs_FACE); it.More() && allStopped; it.Next()) {
                    samples += eachPoint(TopoDS::Face(it.Current()), [&](gp_Pnt p) {
                        allStopped = stopped(p);
                        return allStopped;
                    });
                }
            };
            castFrom(candidate);
            if (allStopped && samples == 0) {
                castFrom(cap);
            }
            return allStopped && samples > 0;
        }
        catch (const Standard_Failure&) {
            return false;
        }
    };
    if (farReached && everySightStopped()) {
        refuse(UpToNextRefusal::Joined, which + ": part of it meets nothing ahead");
    }
    if (farReached) {
        // ops#1167 (second skeptic, case 5): a share of the far cap no larger than the area
        // tolerance is a sliver past a side (external geometry's noise), told apart for a Body
        refuse(
            farShare > areaTol ? UpToNextRefusal::NothingAhead : UpToNextRefusal::Sliver,
            which + ": part of it meets nothing ahead"
        );
    }
    // ops#1167: the rest of the sweep, not split by the part, falls into connected pieces; those
    // short of the far end lie wholly before the boundary that closes the region, and go with the
    // tool. None: the tool, its shape and its names, as before
    {
        std::vector<TopoShape> shapes {probe};
        shapes.insert(shapes.end(), pieces.begin(), pieces.end());
        TopoShape rest = owner.makeTopoShape();
        rest.makeElementCut(shapes);
        if (!rest.isNull()) {
            // a sliver of the boolean's own rounding is no piece
            const double least = std::max(1e-9, 1e-9 * std::abs(volumeOf(probe)));
            for (const TopoShape& solid : rest.getSubTopoShapes(TopAbs_SOLID)) {
                if (!reachesFarEnd(solid.getShape()) && std::abs(volumeOf(solid)) > least) {
                    pieces.push_back(solid);
                }
            }
        }
    }
    if (pieces.size() == 1) {
        return pieces.front();
    }
    TopoShape tool = owner.makeTopoShape();
    tool.makeElementFuse(pieces, Part::OpCodes::Extrude);
    return tool;
}

// FreeCAD-CH ops#1310 (notes/uptonext-contact-inset-1310.md): a region's straight side tangent to a
// part cylinder along the line through a point where another part face (a horn elbow) touches it.
// The region's cut leaves the gap under the elbow joined to the air above through the sweep's side
// wall, so the rule reads Joined, though every point of the region meets the elbow. Moved into the
// region by kContactInset the side no longer touches the contact and the cut splits right (designed
// model and the studio, both sides). The tool is built from that inset region, checked against
// the part (no overlap; rays stop at its far face), and its wall put back on the exact side.
// Whether the region is closed at the contact rests on the inset run alone: a slit narrower than
// about the inset builds closed (debt, ops#1315).

/// The inset of a tangent side, below the rule's tolerance (1e-6) in effect: from 1e-6 the cut
/// splits on every model measured, at 3e-7 it does not (q12, q17)
constexpr double kContactInset = 1e-6;

/// A straight side of the region whose sweep is tangent to a part cylinder whose axis runs along
/// the sweep, with the contact line on the side's segment and on the cylinder's face
struct ContactSide
{
    TopoDS_Edge edge;
    gp_Pnt point;   // a point of the side's line
    gp_Dir along;   // the side's direction
    gp_Dir inward;  // in the start plane, into the region
};

std::vector<ContactSide> tangentContactSides(
    const TopoDS_Face& start,
    const gp_Pln& plane,
    const TopoShape& part,
    const gp_Dir& dir,
    double reach
)
{
    const double tau = Precision::Confusion();  // skeptic 10: fixed, not tuned to a model
    std::vector<ContactSide> sides;
    const gp_Dir normal = plane.Axis().Direction();
    std::vector<TopoDS_Face> cylinders;
    for (TopExp_Explorer it(part.getShape(), TopAbs_FACE); it.More(); it.Next()) {
        BRepAdaptor_Surface surface(TopoDS::Face(it.Current()));
        if (surface.GetType() == GeomAbs_Cylinder
            && surface.Cylinder().Axis().Direction().IsParallel(dir, Precision::Angular())) {
            cylinders.push_back(TopoDS::Face(it.Current()));
        }
    }
    if (cylinders.empty()) {
        return sides;
    }
    TopTools_IndexedMapOfShape edges;
    TopExp::MapShapes(start, TopAbs_EDGE, edges);
    for (int k = 1; k <= edges.Extent(); ++k) {
        const TopoDS_Edge& edge = TopoDS::Edge(edges(k));
        BRepAdaptor_Curve curve(edge);
        if (curve.GetType() != GeomAbs_Line) {
            continue;
        }
        const gp_Dir along = curve.Line().Direction();
        const gp_Vec cross = gp_Vec(along).Crossed(gp_Vec(dir));
        if (cross.Magnitude() < Precision::Angular()) {
            continue;
        }
        const gp_Dir across(cross);  // normal of the side's swept plane
        const gp_Pnt mid = curve.Value(0.5 * (curve.FirstParameter() + curve.LastParameter()));
        // into the region, in the start plane
        gp_Dir inward(gp_Vec(normal).Crossed(gp_Vec(along)));
        const double probeStep = std::max(
            1e-4,
            1e-3 * GCPnts_AbscissaPoint::Length(curve)
        );
        {
            BRepClass_FaceClassifier inside(
                start,
                mid.Translated(probeStep * gp_Vec(inward)),
                Precision::Confusion()
            );
            if (inside.State() != TopAbs_IN) {
                inward.Reverse();
            }
        }
        for (const TopoDS_Face& face : cylinders) {
            BRepAdaptor_Surface surface(face);
            const gp_Cylinder cylinder = surface.Cylinder();
            const gp_Vec toAxis(mid, cylinder.Location());
            const double offset = toAxis.Dot(gp_Vec(across));
            if (std::abs(std::abs(offset) - cylinder.Radius()) > tau) {
                continue;
            }
            // the contact line: the axis moved onto the swept plane, met on the start plane
            const gp_Pnt onPlane = cylinder.Location().Translated(-offset * gp_Vec(across));
            const gp_Lin ruling(onPlane, dir);
            const double back = gp_Vec(ruling.Location(), plane.Location()).Dot(gp_Vec(normal))
                / gp_Vec(dir).Dot(gp_Vec(normal));
            const gp_Pnt foot = ElCLib::Value(back, ruling);
            BRepExtrema_DistShapeShape toSide(BRepBuilderAPI_MakeVertex(foot).Vertex(), edge);
            if (!toSide.IsDone() || toSide.Value() > tau) {
                continue;
            }
            const TopoDS_Edge line =
                BRepBuilderAPI_MakeEdge(foot, foot.Translated(reach * gp_Vec(dir))).Edge();
            BRepExtrema_DistShapeShape toFace(line, face);
            if (!toFace.IsDone() || toFace.Value() > tau) {
                continue;
            }
            sides.push_back({edge, mid, along, inward});
            break;
        }
    }
    return sides;
}

/// \a region with \a sides moved into it by \a inset, carrying \a region's element names: an edge
/// that is the same or a piece of one of \a region's takes its name, a moved side the side's, a
/// new corner the corner it replaces. Null when the topology doesn't match one to one
TopoShape insetRegion(
    const TopoShape& region,
    const gp_Pln& plane,
    const std::vector<ContactSide>& sides,
    double inset
)
{
    const TopoDS_Face start = TopoDS::Face(region.getShape());
    Bnd_Box box;
    BRepBndLib::Add(start, box);
    const double big = 4.0 * std::sqrt(box.SquareExtent()) + 1.0;
    const gp_Dir normal = plane.Axis().Direction();
    TopoDS_Shape face = start;
    for (const ContactSide& side : sides) {
        gp_Dir x = side.along;
        if (gp_Vec(normal).Crossed(gp_Vec(x)).Dot(gp_Vec(side.inward)) < 0.0) {
            x.Reverse();
        }
        const gp_Pnt corner = side.point.Translated(
            inset * gp_Vec(side.inward) - big * gp_Vec(x) - big * gp_Vec(normal)
        );
        BRepPrimAPI_MakeBox keep(gp_Ax2(corner, normal, x), 2.0 * big, big, 2.0 * big);
        const TopoDS_Shape common = keepingInputs<BRepAlgoAPI_Common>(face, keep.Shape());
        if (common.IsNull()) {
            return {};
        }
        TopExp_Explorer faces(common, TopAbs_FACE);
        if (!faces.More()) {
            return {};
        }
        face = faces.Current();
        faces.Next();
        if (faces.More()) {
            return {};
        }
    }
    // review r1 T1: only the band along each side goes; a curve bulging past a side's line would
    // lose its column silently
    {
        GProp_GProps before;
        GProp_GProps after;
        BRepGProp::SurfaceProperties(start, before);
        BRepGProp::SurfaceProperties(face, after);
        double band = 0.0;
        for (const ContactSide& side : sides) {
            band += inset * GCPnts_AbscissaPoint::Length(BRepAdaptor_Curve(side.edge));
        }
        double perimeter = 0.0;
        for (TopExp_Explorer it(start, TopAbs_EDGE); it.More(); it.Next()) {
            perimeter += GCPnts_AbscissaPoint::Length(BRepAdaptor_Curve(TopoDS::Edge(it.Current())));
        }
        if (before.Mass() - after.Mass() > band + Precision::Confusion() * perimeter
            || after.Mass() > before.Mass() + Precision::Confusion() * perimeter) {
            return {};
        }
    }
    TopTools_IndexedMapOfShape oldEdges;
    TopTools_IndexedMapOfShape newEdges;
    TopTools_IndexedMapOfShape oldVertices;
    TopTools_IndexedMapOfShape newVertices;
    TopExp::MapShapes(start, TopAbs_EDGE, oldEdges);
    TopExp::MapShapes(face, TopAbs_EDGE, newEdges);
    TopExp::MapShapes(start, TopAbs_VERTEX, oldVertices);
    TopExp::MapShapes(face, TopAbs_VERTEX, newVertices);
    if (oldEdges.Extent() != newEdges.Extent() || oldVertices.Extent() != newVertices.Extent()) {
        return {};
    }
    // each new edge's counterpart
    std::vector<int> edgeOf(newEdges.Extent() + 1, 0);
    std::vector<bool> taken(oldEdges.Extent() + 1, false);
    for (int i = 1; i <= newEdges.Extent(); ++i) {
        const TopoDS_Edge& e = TopoDS::Edge(newEdges(i));
        int found = oldEdges.FindIndex(e);
        if (found == 0) {
            BRepAdaptor_Curve c(e);
            const gp_Pnt m = c.Value(0.5 * (c.FirstParameter() + c.LastParameter()));
            const TopoDS_Vertex mv = BRepBuilderAPI_MakeVertex(m).Vertex();
            for (int j = 1; j <= oldEdges.Extent() && found == 0; ++j) {
                BRepExtrema_DistShapeShape on(mv, oldEdges(j));
                if (on.IsDone() && on.Value() <= Precision::Confusion()) {
                    found = j;
                }
            }
            for (std::size_t s = 0; s < sides.size() && found == 0; ++s) {
                // the moved side: on its line moved by the inset
                const gp_Lin moved(
                    sides[s].point.Translated(inset * gp_Vec(sides[s].inward)),
                    sides[s].along
                );
                if (moved.Distance(m) <= Precision::Confusion()) {
                    found = oldEdges.FindIndex(sides[s].edge);
                }
            }
        }
        if (found == 0 || taken[found]) {
            return {};
        }
        taken[found] = true;
        edgeOf[i] = found;
    }
    std::vector<int> vertexOf(newVertices.Extent() + 1, 0);
    std::vector<bool> cornerTaken(oldVertices.Extent() + 1, false);
    for (int i = 1; i <= newVertices.Extent(); ++i) {
        int found = oldVertices.FindIndex(newVertices(i));
        if (found == 0) {
            // the corner both its edges' counterparts share
            std::vector<int> around;
            for (int k = 1; k <= newEdges.Extent(); ++k) {
                TopoDS_Vertex a;
                TopoDS_Vertex b;
                TopExp::Vertices(TopoDS::Edge(newEdges(k)), a, b);
                if (a.IsSame(newVertices(i)) || b.IsSame(newVertices(i))) {
                    around.push_back(edgeOf[k]);
                }
            }
            if (around.size() != 2) {
                return {};
            }
            TopoDS_Vertex shared;
            if (!TopExp::CommonVertex(
                    TopoDS::Edge(oldEdges(around[0])),
                    TopoDS::Edge(oldEdges(around[1])),
                    shared
                )) {
                return {};
            }
            found = oldVertices.FindIndex(shared);
        }
        if (found == 0 || cornerTaken[found]) {
            return {};  // review r1 T5: two corners can't share one name
        }
        cornerTaken[found] = true;
        vertexOf[i] = found;
    }
    TopoShape out(face);
    out.Tag = region.Tag;
    out.Hasher = region.Hasher;
    auto copy = [&](const char* type, int to, int from) {
        const auto names = region.getElementMappedNames(Data::IndexedName::fromConst(type, from));
        if (!names.empty()) {
            out.setElementName(
                Data::IndexedName::fromConst(type, to),
                names.front().first,
                region.Tag,
                &names.front().second,
                true
            );
        }
    };
    copy("Face", 1, 1);
    for (int i = 1; i <= newEdges.Extent(); ++i) {
        copy("Edge", i, edgeOf[i]);
    }
    for (int i = 1; i <= newVertices.Extent(); ++i) {
        copy("Vertex", i, vertexOf[i]);
    }
    return out;
}

/// \a tool, built from the inset region, with its faces on the moved sides put back on the exact
/// sides (their edges and corners with them, the tolerances raised to the move), each element's
/// name following it through the reshape and fix histories (a unique nearest within the move as
/// the fallback). Null when the result isn't valid or its topology changed
TopoShape onExactSides(
    const TopoShape& tool,
    const gp_Pln& plane,
    const std::vector<ContactSide>& sides,
    const gp_Dir& dir,
    double inset,
    std::string& failed
)
{
    BRepTools_ReShape reshape;
    int moved = 0;
    for (const ContactSide& side : sides) {
        const gp_Dir across(gp_Vec(side.along).Crossed(gp_Vec(dir)));
        const gp_Pln wall(side.point.Translated(inset * gp_Vec(side.inward)), across);
        gp_Trsf back;
        back.SetTranslation(-inset * gp_Vec(side.inward));
        for (TopExp_Explorer it(tool.getShape(), TopAbs_FACE); it.More(); it.Next()) {
            const TopoDS_Face& face = TopoDS::Face(it.Current());
            BRepAdaptor_Surface surface(face);
            if (surface.GetType() != GeomAbs_Plane
                || !surface.Plane().Axis().IsParallel(wall.Axis(), Precision::Angular())
                || wall.Distance(surface.Plane().Location()) > Precision::Confusion()) {
                continue;
            }
            BRepBuilderAPI_Transform copy(face, back, /*copy=*/Standard_True);
            const TopoDS_Shape put = copy.Shape();
            TopTools_IndexedMapOfShape from;
            TopTools_IndexedMapOfShape to;
            TopExp::MapShapes(face, from);
            TopExp::MapShapes(put, to);
            if (from.Extent() != to.Extent()) {
                failed = "the put-back face's topology changed";
                return {};
            }
            for (int k = 1; k <= from.Extent(); ++k) {
                if (from(k).ShapeType() == TopAbs_FACE || from(k).ShapeType() == TopAbs_EDGE
                    || from(k).ShapeType() == TopAbs_VERTEX) {
                    reshape.Replace(from(k).Oriented(TopAbs_FORWARD), to(k).Oriented(TopAbs_FORWARD));
                }
            }
            ++moved;
        }
    }
    (void)plane;
    if (moved == 0) {
        failed = "no wall on a moved side";
        return {};
    }
    TopoDS_Shape out = reshape.Apply(tool.getShape());
    ShapeFix_Shape fix(out);
    fix.SetPrecision(Precision::Confusion());
    fix.SetMaxTolerance(4.0 * inset);
    fix.Perform();
    out = fix.Shape();
    // review r1 T4: each element followed through the reshape and the fix (their histories, not
    // the index: the fix reorders), then checked moved by at most the inset, its tolerance raised
    // by at most the move; the element names go along the same map
    const Handle(ShapeBuild_ReShape) fixed = fix.Context();
    const Handle(BRepTools_History) movedBy = reshape.History();
    const Handle(BRepTools_History) mended = fixed.IsNull() ? Handle(BRepTools_History)() : fixed->History();
    // a shape's one image in a history: itself when untouched, null when removed or split
    auto image = [](const Handle(BRepTools_History)& history, const TopoDS_Shape& shape) {
        if (history.IsNull() || shape.IsNull()) {
            return shape;
        }
        const TopTools_ListOfShape& modified = history->Modified(shape);
        if (modified.Extent() == 1) {
            return modified.First();
        }
        if (modified.IsEmpty() && !history->IsRemoved(shape)) {
            return shape;
        }
        return TopoDS_Shape();
    };
    const double moveReach = 4.0 * inset + Precision::Confusion();
    std::vector<std::pair<const char*, std::vector<int>>> follow;
    // faces, edges and corners by the histories; wires, shells and solids by their members
    std::map<TopAbs_ShapeEnum, std::pair<TopTools_IndexedMapOfShape, TopTools_IndexedMapOfShape>> maps;
    std::map<TopAbs_ShapeEnum, std::vector<int>> mapped;
    const std::map<TopAbs_ShapeEnum, TopAbs_ShapeEnum> memberOf {
        {TopAbs_WIRE, TopAbs_EDGE},
        {TopAbs_SHELL, TopAbs_FACE},
        {TopAbs_SOLID, TopAbs_SHELL}
    };
    for (auto [type, name] : {std::pair {TopAbs_VERTEX, "Vertex"},
                              std::pair {TopAbs_EDGE, "Edge"},
                              std::pair {TopAbs_FACE, "Face"},
                              std::pair {TopAbs_WIRE, "Wire"},
                              std::pair {TopAbs_SHELL, "Shell"},
                              std::pair {TopAbs_SOLID, "Solid"}}) {
        TopTools_IndexedMapOfShape& from = maps[type].first;
        TopTools_IndexedMapOfShape& to = maps[type].second;
        TopExp::MapShapes(tool.getShape(), type, from);
        TopExp::MapShapes(out, type, to);
        if (from.Extent() != to.Extent()) {
            failed = "the put-back changed the topology";
            return {};
        }
        std::vector<int> map(from.Extent() + 1, 0);
        std::vector<bool> taken(to.Extent() + 1, false);
        for (int k = 1; k <= from.Extent(); ++k) {
            int j = 0;
            auto member = memberOf.find(type);
            if (member == memberOf.end()) {
                const TopoDS_Shape now = image(mended, image(movedBy, from(k)));
                j = now.IsNull() ? 0 : to.FindIndex(now);
                if (j == 0 || taken[j]) {
                    // the fix may rebuild an element without a history entry: then the one free
                    // element of the type within the move, or none (two that close: refuse)
                    j = 0;
                    gp_Pnt at;
                    if (type == TopAbs_VERTEX) {
                        at = BRep_Tool::Pnt(TopoDS::Vertex(from(k)));
                    }
                    else if (type == TopAbs_EDGE) {
                        BRepAdaptor_Curve curve(TopoDS::Edge(from(k)));
                        at = curve.Value(0.5 * (curve.FirstParameter() + curve.LastParameter()));
                    }
                    else {
                        GProp_GProps props;
                        BRepGProp::SurfaceProperties(from(k), props);
                        at = props.CentreOfMass();
                    }
                    const TopoDS_Vertex probe = BRepBuilderAPI_MakeVertex(at).Vertex();
                    const double reachOf = moveReach + (type == TopAbs_EDGE ? BRep_Tool::Tolerance(TopoDS::Edge(from(k))) : 0.0);
                    double best = std::numeric_limits<double>::max();
                    double next = std::numeric_limits<double>::max();
                    for (int c = 1; c <= to.Extent(); ++c) {
                        if (taken[c]) {
                            continue;
                        }
                        BRepExtrema_DistShapeShape d(probe, to(c));
                        if (!d.IsDone()) {
                            continue;
                        }
                        if (d.Value() < best) {
                            next = best;
                            best = d.Value();
                            j = c;
                        }
                        else if (d.Value() < next) {
                            next = d.Value();
                        }
                    }
                    if (best > reachOf || next <= std::max(10.0 * best, moveReach)) {
                        j = 0;
                    }
                }
            }
            else {
                // the one new container holding exactly the images of the old one's members
                const auto& [oldMembers, newMembers] = maps[member->second];
                const std::vector<int>& memberMap = mapped[member->second];
                std::vector<int> want;
                for (TopExp_Explorer it(from(k), member->second); it.More(); it.Next()) {
                    want.push_back(memberMap[oldMembers.FindIndex(it.Current())]);
                }
                std::sort(want.begin(), want.end());
                for (int c = 1; c <= to.Extent() && j == 0; ++c) {
                    std::vector<int> have;
                    for (TopExp_Explorer it(to(c), member->second); it.More(); it.Next()) {
                        have.push_back(newMembers.FindIndex(it.Current()));
                    }
                    std::sort(have.begin(), have.end());
                    if (have == want) {
                        j = c;
                    }
                }
            }
            if (j == 0 || taken[j]) {
                char text[200];
                const TopoDS_Shape step = image(movedBy, from(k));
                std::snprintf(
                    text,
                    sizeof(text),
                    " (%d of %d: moved %d removed %d, mended %d removed %d, taken %d)",
                    k,
                    from.Extent(),
                    movedBy.IsNull() ? -1 : movedBy->Modified(from(k)).Extent(),
                    movedBy.IsNull() ? -1 : int(movedBy->IsRemoved(from(k))),
                    (mended.IsNull() || step.IsNull()) ? -1 : mended->Modified(step).Extent(),
                    (mended.IsNull() || step.IsNull()) ? -1 : int(mended->IsRemoved(step)),
                    j > 0 ? 1 : 0
                );
                failed = std::string("the put-back lost track of a ") + name + text;
                return {};
            }
            taken[j] = true;
            map[k] = j;
            if (type == TopAbs_FACE) {
                if (BRepAdaptor_Surface(TopoDS::Face(from(k))).GetType()
                        != BRepAdaptor_Surface(TopoDS::Face(to(j))).GetType()
                    || BRep_Tool::Tolerance(TopoDS::Face(to(j)))
                        > BRep_Tool::Tolerance(TopoDS::Face(from(k))) + moveReach) {
                    failed = "the put-back changed a face past the move";
                    return {};
                }
            }
            else if (type == TopAbs_EDGE) {
                // by distance, not curve type or parameter: the fix may rebuild a curve
                BRepAdaptor_Curve curve(TopoDS::Edge(from(k)));
                const gp_Pnt mid = curve.Value(0.5 * (curve.FirstParameter() + curve.LastParameter()));
                BRepExtrema_DistShapeShape onNew(BRepBuilderAPI_MakeVertex(mid).Vertex(), to(j));
                const double was = BRep_Tool::Tolerance(TopoDS::Edge(from(k)));
                const double now = BRep_Tool::Tolerance(TopoDS::Edge(to(j)));
                if (!onNew.IsDone() || onNew.Value() > moveReach + was || now > was + moveReach) {
                    char text[160];
                    std::snprintf(
                        text,
                        sizeof(text),
                        " (%.3g off, tolerance %.3g to %.3g)",
                        onNew.IsDone() ? onNew.Value() : -1.0,
                        was,
                        now
                    );
                    failed = std::string("the put-back moved an edge past the move") + text;
                    return {};
                }
            }
            else if (type == TopAbs_VERTEX) {
                const TopoDS_Vertex& va = TopoDS::Vertex(from(k));
                const TopoDS_Vertex& vb = TopoDS::Vertex(to(j));
                if (BRep_Tool::Pnt(va).Distance(BRep_Tool::Pnt(vb)) > moveReach + BRep_Tool::Tolerance(va)
                    || BRep_Tool::Tolerance(vb) > BRep_Tool::Tolerance(va) + moveReach) {
                    failed = "the put-back moved a corner past the move";
                    return {};
                }
            }
        }
        mapped[type] = map;
        follow.emplace_back(name, std::move(map));
    }
    if (!Part::KernelBudget::checkValid(out)) {
        failed = "the put-back tool is not valid";
        return {};
    }
    ShapeAnalysis_ShapeTolerance tolerance;
    const double was = tolerance.Tolerance(tool.getShape(), 1);
    const double now = tolerance.Tolerance(out, 1);
    // the move adds at most about the inset to a tolerance (the moved edges lie within 1.22 x the
    // inset of the part, q17-q18: the move itself plus the section curve's deviation)
    if (now > was + 4.0 * inset) {
        char text[96];
        std::snprintf(text, sizeof(text), " (%.3g to %.3g)", was, now);
        failed = std::string("the put-back raised the tolerance past the move") + text;
        return {};
    }
    TopoShape result(out);
    result.Tag = tool.Tag;
    result.Hasher = tool.Hasher;
    for (const auto& [name, map] : follow) {
        for (std::size_t k = 1; k < map.size(); ++k) {
            const auto names = tool.getElementMappedNames(Data::IndexedName::fromConst(name, static_cast<int>(k)));
            if (!names.empty()) {
                result.setElementName(
                    Data::IndexedName::fromConst(name, map[k]),
                    names.front().first,
                    tool.Tag,
                    &names.front().second,
                    true
                );
            }
        }
    }
    return result;
}

/// Checks of the inset tool against the part (skeptic 4, 6; skeptic 1 only as below): no overlap
/// with the part; rays from the region (a grid, and next to each moved side) stop at the tool's
/// far face exactly where they first meet the part; the moved walls' far edges lie within 1.5 x the inset of the part (a
/// sanity check of the section curves, loud only: it can't tell a slit from contact, since the
/// edges are the tool's own intersection with the part). Empty when all hold, else what failed
std::string contactToolFails(
    const TopoShape& tool,
    const TopoShape& region,
    const TopoShape& inset,
    const TopoShape& part,
    const gp_Pln& plane,
    const std::vector<ContactSide>& sides,
    const gp_Dir& dir,
    double reach,
    double d
)
{
    try {
        if (tool.isNull() || tool.countSubShapes(TopAbs_SOLID) != 1
            || !Part::KernelBudget::checkValid(tool.getShape())) {
            return "the inset tool is not one valid solid";
        }
        const double size = std::abs(volumeOf(tool));
        const TopoDS_Shape overlap = keepingInputs<BRepAlgoAPI_Common>(tool.getShape(), part.getShape());
        if (overlap.IsNull() || std::abs(volumeOf(TopoShape(overlap))) > 1e-6 * size) {
            return "the inset tool overlaps the part";
        }
        // rays
        const TopoDS_Face exact = TopoDS::Face(region.getShape());
        const TopoDS_Face moved = TopoDS::Face(inset.getShape());
        IntCurvesFace_ShapeIntersector partHits;
        partHits.Load(part.getShape(), Precision::Confusion());
        IntCurvesFace_ShapeIntersector toolHits;
        toolHits.Load(tool.getShape(), Precision::Confusion());
        BRepClass3d_SolidClassifier inPart(part.getShape());
        const double eps = 1e-6;
        auto firstMaterial = [&](const gp_Pnt& from) {
            const gp_Lin line(from, dir);
            partHits.Perform(line, eps, reach);
            std::vector<double> w;
            for (int k = 1; partHits.IsDone() && k <= partHits.NbPnt(); ++k) {
                w.push_back(partHits.WParameter(k));
            }
            std::sort(w.begin(), w.end());
            for (double h : w) {
                inPart.Perform(ElCLib::Value(h + 100 * eps, line), Precision::Confusion());
                if (inPart.State() == TopAbs_IN) {
                    return h;
                }
            }
            return -1.0;
        };
        auto toolTop = [&](const gp_Pnt& from) {
            const gp_Lin line(from, dir);
            toolHits.Perform(line, -eps, reach);
            double top = -1.0;
            for (int k = 1; toolHits.IsDone() && k <= toolHits.NbPnt(); ++k) {
                top = std::max(top, toolHits.WParameter(k));
            }
            return top;
        };
        std::vector<gp_Pnt> points;
        {
            double u0 = 0.0;
            double u1 = 0.0;
            double v0 = 0.0;
            double v1 = 0.0;
            BRepTools::UVBounds(exact, u0, u1, v0, v1);
            BRepAdaptor_Surface surface(exact);
            for (int i = 0; i < 7; ++i) {
                for (int j = 0; j < 7; ++j) {
                    points.push_back(surface.Value(
                        u0 + (i + 0.5) / 7 * (u1 - u0),
                        v0 + (j + 0.5) / 7 * (v1 - v0)
                    ));
                }
            }
        }
        GProp_GProps startProps;
        BRepGProp::SurfaceProperties(exact, startProps);
        const double scale = std::sqrt(startProps.Mass());
        for (const ContactSide& side : sides) {
            BRepAdaptor_Curve curve(side.edge);
            for (double off : {1e-3 * scale, 1e-2 * scale}) {
                for (int j = 0; j < 15; ++j) {
                    const double t = curve.FirstParameter()
                        + (j + 0.5) / 15 * (curve.LastParameter() - curve.FirstParameter());
                    points.push_back(curve.Value(t).Translated(off * gp_Vec(side.inward)));
                }
            }
        }
        int samples = 0;
        for (const gp_Pnt& p : points) {
            BRepClass_FaceClassifier in(moved, p, Precision::Confusion());
            if (in.State() != TopAbs_IN) {
                continue;
            }
            const double hm = firstMaterial(p);
            const double ht = toolTop(p);
            if (hm < 0.0 || ht < 0.0) {
                return "a ray from the region meets no part or no tool";
            }
            if (std::abs(hm - ht) > 1e-6 + 1e-9 * reach) {
                return "a ray from the region meets the part off the tool's far face";
            }
            ++samples;
        }
        if (samples < 25) {
            return "too few rays from the region";
        }
        // each moved wall's far edges lie on the part (within 1.5 x the inset)
        int closures = 0;
        for (const ContactSide& side : sides) {
            const gp_Dir across(gp_Vec(side.along).Crossed(gp_Vec(dir)));
            const gp_Pln wall(side.point.Translated(d * gp_Vec(side.inward)), across);
            for (TopExp_Explorer it(tool.getShape(), TopAbs_FACE); it.More(); it.Next()) {
                const TopoDS_Face& face = TopoDS::Face(it.Current());
                BRepAdaptor_Surface surface(face);
                if (surface.GetType() != GeomAbs_Plane
                    || !surface.Plane().Axis().IsParallel(wall.Axis(), Precision::Angular())
                    || wall.Distance(surface.Plane().Location()) > Precision::Confusion()) {
                    continue;
                }
                for (TopExp_Explorer e(face, TopAbs_EDGE); e.More(); e.Next()) {
                    BRepAdaptor_Curve curve(TopoDS::Edge(e.Current()));
                    const double c0 = curve.FirstParameter();
                    const double c1 = curve.LastParameter();
                    const gp_Pnt a = curve.Value(c0);
                    const gp_Pnt b = curve.Value(c1);
                    const gp_Pnt m = curve.Value(0.5 * (c0 + c1));
                    if (plane.Distance(a) <= Precision::Confusion()
                        && plane.Distance(b) <= Precision::Confusion()
                        && plane.Distance(m) <= Precision::Confusion()) {
                        continue;  // on the start plane
                    }
                    if (curve.GetType() == GeomAbs_Line
                        && curve.Line().Direction().IsParallel(dir, Precision::Angular())) {
                        continue;  // the wall's ends
                    }
                    // a station of the edge, moved back by the inset, lies within 1.5 x the inset
                    // of the part. The edge is the tool's own intersection with the part, so this
                    // reads the move plus the curve's deviation (up to 1.22 x the inset, q17) at
                    // any slit width for which a tool exists: it fails only on a loose section
                    // curve, never on a slit. A slit narrower than the inset (Onshape refuses from
                    // 1e-7, RB290-291; measured closed at 2e-7 and 5e-7) builds closed: debt,
                    // ops#1315 (review r3 F1)
                    for (int k = 0; k <= 33; ++k) {
                        const gp_Pnt p =
                            curve.Value(c0 + (c1 - c0) * k / 33).Translated(-d * gp_Vec(side.inward));
                        BRepExtrema_DistShapeShape reachIt(
                            BRepBuilderAPI_MakeVertex(p).Vertex(),
                            part.getShape()
                        );
                        if (!reachIt.IsDone() || reachIt.Value() > 1.5 * d) {
                            return "the part leaves an opening at a moved side";
                        }
                        ++closures;
                    }
                }
            }
        }
        if (closures == 0) {
            return "no closing edge on a moved side";
        }
        return {};
    }
    catch (const Standard_Failure& e) {
        return std::string("the kernel failed: ") + e.GetMessageString();
    }
}

/// FreeCAD-CH ops#1310: the region's tool by the inset route, or null (with a log line) where it
/// doesn't apply or any check fails; the region then keeps its reading. \a profile's other regions
/// must have no edge on a moved side's line (skeptic 5)
TopoShape upToNextAtContact(
    const FeatureExtrude& owner,
    const TopoShape& region,
    const TopoShape& profile,
    const TopoShape& part,
    const gp_Dir& dir,
    double reach,
    const std::string& which
)
{
    {
        std::string value;
#ifdef _MSC_VER
        char* raw = nullptr;
        std::size_t size = 0;
        if (_dupenv_s(&raw, &size, "FREECAD_CH_CONTACT_INSET") == 0 && raw) {
            value = raw;
            std::free(raw);
        }
#else
        if (const char* raw = std::getenv("FREECAD_CH_CONTACT_INSET")) {
            value = raw;
        }
#endif
        if (value == "off") {
            return {};
        }
    }
    auto refuse = [&](const std::string& why) {
        Base::Console().log("%s: the tangent-contact route refused: %s (ops#1310)\n", which.c_str(), why.c_str());
        return TopoShape();
    };
    try {
        const TopoDS_Face start = TopoDS::Face(region.getShape());
        BRepAdaptor_Surface startSurface(start);
        if (startSurface.GetType() != GeomAbs_Plane) {
            return {};
        }
        const gp_Pln plane = startSurface.Plane();
        const std::vector<ContactSide> sides = tangentContactSides(start, plane, part, dir, reach);
        if (sides.empty()) {
            return {};
        }
        for (const ContactSide& side : sides) {
            const gp_Lin line(side.point, side.along);
            // review r1 T6: any other face of the profile, its shared edges too
            for (TopExp_Explorer f(profile.getShape(), TopAbs_FACE); f.More(); f.Next()) {
                if (f.Current().IsSame(start)) {
                    continue;
                }
            for (TopExp_Explorer it(f.Current(), TopAbs_EDGE); it.More(); it.Next()) {
                const TopoDS_Edge& edge = TopoDS::Edge(it.Current());
                BRepAdaptor_Curve curve(edge);
                if (curve.GetType() == GeomAbs_Line
                    && curve.Line().Direction().IsParallel(side.along, Precision::Angular())
                    && line.Distance(curve.Value(curve.FirstParameter())) <= Precision::Confusion()) {
                    return refuse("another region has an edge on the tangent side's line");
                }
            }
            }
        }
        const TopoShape inset = insetRegion(region, plane, sides, kContactInset);
        if (inset.isNull()) {
            return refuse("the inset region's topology doesn't match the region's");
        }
        UpToNextRefusal why = UpToNextRefusal::None;
        TopoShape tool;
        try {
            // without the booleans' auto fuzzy: scaled by the probe's reach (here ~7e-5 for a
            // ~750 mm sweep) it is wider than the inset and joins the cut again (fx1310 2, q20-q24).
            // The checks below verify the result
            struct FuzzyOff
            {
                double was = Part::FuzzyHelper::getBooleanFuzzy();
                FuzzyOff()
                {
                    Part::FuzzyHelper::setBooleanFuzzy(0.0);
                }
                ~FuzzyOff()
                {
                    Part::FuzzyHelper::setBooleanFuzzy(was);
                }
            } fuzzyOff;
            tool = ownerUpToNext(owner, inset, part, dir, reach, which, &why);
        }
        catch (const Base::ValueError& e) {
            return refuse(std::string("the inset region is refused too: ") + e.what());
        }
        const std::string failed =
            contactToolFails(tool, region, inset, part, plane, sides, dir, reach, kContactInset);
        if (!failed.empty()) {
            return refuse(failed);
        }
        std::string putFailed;
        TopoShape exact = onExactSides(tool, plane, sides, dir, kContactInset, putFailed);
        if (exact.isNull()) {
            return refuse(putFailed);
        }
        Base::Console().log(
            "%s: built by the tangent-contact route, %d side(s) (ops#1310)\n",
            which.c_str(),
            static_cast<int>(sides.size())
        );
        return exact;
    }
    catch (const Standard_Failure& e) {
        if (Part::KernelBudget::pastDeadline()) {
            throw;
        }
        return refuse(std::string("the kernel failed: ") + e.GetMessageString());
    }
    catch (const Base::Exception& e) {
        if (Part::KernelBudget::pastDeadline()) {
            throw;
        }
        return refuse(e.what());
    }
}

/** A studio owner's "Up to next" (UpToFirst) or "Up to last", Onshape's rule (FreeCAD-CH ops#654
 * S2, notes/onshape-facts.md O8): each region (face) of the profile goes against the one in-scope
 * part its sweep ahead meets, by side(region, that part's shape); the tool is the regions' prisms
 * fused. A region that meets no part ahead, or two (touching ones too, O8e), fails the whole
 * feature: no partial result, one error naming the region. Shapes are in the owner's own frame
 * (invObjLoc applied), as its profile is */
/// FreeCAD-CH ops#1195 (notes/join-check-1195.md 2 D): \a tool with its tolerances at the
/// profile's (Precision::Confusion()), on a copy of its topology with its names, kept only if
/// valid; else \a tool as built. An Up to next or Up to last tool is cut from a prism of reach,
/// twice the scope's diagonal, and comes out at ~2.2e-6 x that size (2.2e-5 at 10 mm, 8.8e-3 at
/// 4 m) though its geometry is exact: so large a tolerance makes the join check's fuse
/// (studioSolidsJoin) leave a tool lying on a part's face, its side g inside that face (g from
/// ~3e-7 up to it), a solid apart, and the owner is refused as touching no part
TopoShape atProfileTolerance(const TopoShape& tool)
{
    if (tool.isNull()) {
        return tool;
    }
    TopoShape limited = Part::FilletFallback::makerInputs({tool}).front();
    ShapeFix_ShapeTolerance().SetTolerance(limited.getShape(), Precision::Confusion());
    if (!Part::KernelBudget::checkValid(limited.getShape())) {
        return tool;
    }
    return limited;
}

template<typename Side>
TopoShape ownerUpToPerRegion(
    const FeatureExtrude& owner,
    const TopoShape& profile,
    const std::string& method,
    const gp_Dir& dir,
    const TopLoc_Location& invObjLoc,
    Side side
)
{
    const std::string mode = method == "UpToFirst" ? "Up to next" : "Up to last";
    // The in-scope parts at the owner's place: the document's frame to its container's, then
    // its own
    const Base::Placement container =
        owner.globalPlacement() * owner.Placement.getValue().inverse();
    std::vector<std::pair<std::string, TopoShape>> parts;
    Bnd_Box all;
    BRepBndLib::Add(profile.getShape(), all);
    auto label = [](const Body* part) {
        return std::string("'") + part->Label.getValue() + "'";
    };
    if (reapplyRun) {
        // A pattern's instance (ops#654 T3): the pattern's part at the instance, in this frame
        if (!reapplyRun->base.isNull()) {
            BRepBndLib::Add(reapplyRun->base.getShape(), all);
            parts.emplace_back(reapplyRun->partLabel, reapplyRun->base);
        }
    }
    else {
        for (auto part : studioScopeOf(&owner)) {
            TopoShape shape = studioBaseAt(&owner, part);
            if (shape.isNull()) {
                continue;
            }
            shape.transformShape(container.inverse().toMatrix(), false, true);
            shape.move(invObjLoc);
            BRepBndLib::Add(shape.getShape(), all);
            parts.emplace_back(label(part), shape);
        }
    }
    all.SetGap(0.0);
    const double reach = 2.02 * std::sqrt(all.SquareExtent());

    // ops#1195: the probe's Common runs with OCCT's default, whose met answers the route keeps (a
    // non-destructive one finds nothing at a gap of 3e-7..4e-7 where the default meets the part),
    // but that default raises its arguments' tolerances in place, and a part shares its TShapes
    // with its last feature's stored Shape. So the probe and the region's tool run on a copy of
    // the part's topology with its names, made once per part when first needed, as
    // makeElementPrismUntil() does: they see what they saw before, the stored Shape is kept
    std::vector<TopoShape> probed(parts.size());
    std::vector<TopoShape> prisms;
    int index = 0;
    for (const TopoShape& region : profile.getSubTopoShapes(TopAbs_FACE)) {
        ++index;
        // The region's sweep ahead, through all
        TopoShape probe;
        probe.makeElementPrism(region, reach * gp_Vec(dir));
        Bnd_Box probeBox;
        BRepBndLib::Add(probe.getShape(), probeBox);
        std::vector<std::size_t> met;
        for (std::size_t i = 0; i < parts.size(); ++i) {
            Bnd_Box partBox;
            BRepBndLib::Add(parts[i].second.getShape(), partBox);
            if (probeBox.IsOut(partBox)) {
                continue;
            }
            if (probed[i].isNull()) {
                probed[i] = Part::FilletFallback::makerInputs({parts[i].second}).front();
            }
            BRepAlgoAPI_Common common(probe.getShape(), probed[i].getShape());
            if (!common.IsDone()) {
                continue;
            }
            GProp_GProps props;
            BRepGProp::VolumeProperties(common.Shape(), props);
            if (props.Mass() > Precision::Confusion()) {
                met.push_back(i);
            }
        }
        const std::string which = mode + ": region " + std::to_string(index) + " of the profile";
        if (met.empty()) {
            throw Base::ValueError(which + " meets no part ahead");
        }
        if (met.size() > 1) {
            throw Base::ValueError(
                which + " meets " + parts[met[0]].first + " and " + parts[met[1]].first
                + ": a region goes up to one part"
            );
        }
        prisms.push_back(atProfileTolerance(side(region, probed[met.front()], reach, which)));
    }
    if (prisms.empty()) {
        throw Base::ValueError(mode + ": the profile has no region");
    }
    if (prisms.size() == 1) {
        return prisms.front();
    }
    TopoShape tool = owner.makeTopoShape();
    tool.makeElementFuse(prisms, Part::OpCodes::Extrude);
    return atProfileTolerance(tool);
}

/** FreeCAD-CH ops#1086 (notes/column-elbow-1086-design.md): a tool that is a plain right circular
 * cylinder, one cap on the profile's plane, in the design's frame (section 3) */
struct PlainCylinder
{
    gp_Pnt origin;  ///< the centre of the cap away from the profile
    gp_Dir axis;    ///< from that cap towards the profile
    gp_Dir seam;    ///< from the axis to the wall face's u = 0 line
    double radius = 0.0;
    double height = 0.0;
};

int solidCount(const TopoDS_Shape& shape)
{
    int count = 0;
    for (TopExp_Explorer it(shape, TopAbs_SOLID); it.More(); it.Next()) {
        ++count;
    }
    return count;
}

/// The tool as a PlainCylinder: one solid of three faces, one cylindrical face closed over the full
/// turn and two planar caps normal to its axis, one of them on \a profile's plane. A taper, a
/// tilted or curved end, a tube, a slot or a two-sided tool is none (section 2, 3)
std::optional<PlainCylinder> plainCylinderTool(const TopoDS_Shape& tool, const TopoDS_Shape& profile)
{
    if (tool.IsNull() || solidCount(tool) != 1) {
        return std::nullopt;
    }
    TopTools_IndexedMapOfShape faces;
    TopExp::MapShapes(tool, TopAbs_FACE, faces);
    if (faces.Extent() != 3) {
        return std::nullopt;
    }
    TopoDS_Face wall;
    std::vector<gp_Pln> caps;
    for (int i = 1; i <= faces.Extent(); ++i) {
        const TopoDS_Face& face = TopoDS::Face(faces(i));
        BRepAdaptor_Surface surface(face);
        if (surface.GetType() == GeomAbs_Cylinder && wall.IsNull()) {
            wall = face;
        }
        else if (surface.GetType() == GeomAbs_Plane) {
            caps.push_back(surface.Plane());
        }
        else {
            return std::nullopt;
        }
    }
    if (wall.IsNull() || caps.size() != 2) {
        return std::nullopt;
    }
    const gp_Cylinder cylinder = BRepAdaptor_Surface(wall).Cylinder();
    double u0 = 0.0;
    double u1 = 0.0;
    double v0 = 0.0;
    double v1 = 0.0;
    BRepTools::UVBounds(wall, u0, u1, v0, v1);
    if (std::abs(u1 - u0 - 2.0 * std::numbers::pi) > Precision::PConfusion()) {
        return std::nullopt;
    }
    const gp_Ax1 axis = cylinder.Axis();
    std::array<double, 2> along {};
    for (std::size_t k = 0; k < 2; ++k) {
        if (!caps[k].Axis().IsParallel(axis, Precision::Angular())) {
            return std::nullopt;
        }
        along[k] = gp_Vec(axis.Location(), caps[k].Location()).Dot(gp_Vec(axis.Direction()));
    }
    const double height = std::abs(along[1] - along[0]);
    if (height < Precision::Confusion()) {
        return std::nullopt;
    }
    if (profile.IsNull()) {
        // ops#1208, a pattern's copy (notes/pattern-column-elbow-1208.md, Design 3): the cap the
        // surface's own axis points to stands for the profile's. Only the rungs' phi sense depends
        // on it; the wedges span -0.1 H .. 1.1 H either way
        const std::size_t nearCap = along[1] > along[0] ? 1 : 0;
        const std::size_t farCap = 1 - nearCap;
        PlainCylinder result;
        result.origin = axis.Location().Translated(along[farCap] * gp_Vec(axis.Direction()));
        result.axis = axis.Direction();
        gp_Vec radial(axis.Location(), ElSLib::Value(u0, 0.0, cylinder));
        radial -= radial.Dot(gp_Vec(axis.Direction())) * gp_Vec(axis.Direction());
        if (radial.Magnitude() < Precision::Confusion()) {
            return std::nullopt;
        }
        result.seam = gp_Dir(radial);
        result.radius = cylinder.Radius();
        result.height = height;
        return result;
    }
    TopExp_Explorer profileFace(profile, TopAbs_FACE);
    if (!profileFace.More()) {
        return std::nullopt;
    }
    BRepAdaptor_Surface profileSurface(TopoDS::Face(profileFace.Current()));
    if (profileSurface.GetType() != GeomAbs_Plane) {
        return std::nullopt;
    }
    const gp_Pln profilePlane = profileSurface.Plane();
    int nearCap = -1;
    for (std::size_t k = 0; k < 2; ++k) {
        if (caps[k].Axis().IsParallel(profilePlane.Axis(), Precision::Angular())
            && profilePlane.Distance(caps[k].Location()) < 10 * Precision::Confusion()) {
            if (nearCap >= 0) {
                return std::nullopt;
            }
            nearCap = static_cast<int>(k);
        }
    }
    if (nearCap < 0) {
        return std::nullopt;
    }
    const std::size_t farCap = 1 - static_cast<std::size_t>(nearCap);
    PlainCylinder result;
    result.origin = axis.Location().Translated(along[farCap] * gp_Vec(axis.Direction()));
    result.axis = along[nearCap] > along[farCap] ? axis.Direction() : axis.Direction().Reversed();
    gp_Vec radial(axis.Location(), ElSLib::Value(u0, 0.0, cylinder));
    radial -= radial.Dot(gp_Vec(axis.Direction())) * gp_Vec(axis.Direction());
    if (radial.Magnitude() < Precision::Confusion()) {
        return std::nullopt;
    }
    result.seam = gp_Dir(radial);
    result.radius = cylinder.Radius();
    result.height = height;
    return result;
}

/// One rung of the ladder: n sectors, the seam turned by phi degrees
struct SectorRung
{
    int count = 2;
    double phi = 0.0;
};

/// FREECAD_CH_SECTOR_RETRY, for tests only (as ops#901's switch): unset, the ladder (2, 90), (2, 0),
/// (2, 45), (2, 135), then (4, 0), (4, 45), (3, 0), (3, 60) (ops#1208); "off", never; "refuse", the ladder with nothing accepted; "n:phi,n:phi..."
/// those rungs in that order. ops#1168: "drop" (with the others too, "drop,refuse"): a Pocket's one
/// cut is replaced by its base before the retry's trigger, the state of a cut OCCT dropped, on a
/// model it cuts right
struct SectorLadder
{
    bool off = false;
    bool refuse = false;
    bool drop = false;
    // ops#1208: four more rungs, tried only where the first four fail (a feature Invalid without
    // them). A pattern's copies fuse into faces the seed's own sectors changed (the slab's top face
    // both columns stand on), and three-instance copies failed every (2, *) rung but kept (3, 60)
    std::vector<SectorRung> rungs {
        {2, 90.0},
        {2, 0.0},
        {2, 45.0},
        {2, 135.0},
        {4, 0.0},
        {4, 45.0},
        {3, 0.0},
        {3, 60.0},
    };
};

SectorLadder sectorLadder()
{
    SectorLadder ladder;
    std::string value;
#ifdef _MSC_VER
    char* raw = nullptr;
    std::size_t size = 0;
    if (_dupenv_s(&raw, &size, "FREECAD_CH_SECTOR_RETRY") == 0 && raw) {
        value = raw;
        std::free(raw);
    }
#else
    if (const char* raw = std::getenv("FREECAD_CH_SECTOR_RETRY")) {
        value = raw;
    }
#endif
    if (value.empty()) {
        return ladder;
    }
    std::vector<SectorRung> rungs;
    std::size_t start = 0;
    while (start < value.size()) {
        const std::size_t end = std::min(value.find(',', start), value.size());
        const std::string item = value.substr(start, end - start);
        if (item == "off" || item == "refuse" || item == "drop") {
            (item == "off" ? ladder.off : item == "refuse" ? ladder.refuse : ladder.drop) = true;
            start = end + 1;
            continue;
        }
        const std::size_t colon = item.find(':');
        if (colon != std::string::npos) {
            try {
                const int count = std::stoi(item.substr(0, colon));
                const double phi = std::stod(item.substr(colon + 1));
                if (count >= 2 && count <= 12) {
                    rungs.push_back({count, phi});
                }
            }
            catch (const std::exception&) {
                // not a rung: skipped
            }
        }
        start = end + 1;
    }
    if (!rungs.empty()) {
        ladder.rungs = std::move(rungs);
    }
    return ladder;
}

/// A rung's sectors (sections 1 and 5): the tool turned by phi about its own axis, so that its seam
/// moves by phi and its faces keep their names, cut into n sectors by planes through the axis
/// starting at that seam, each a common with a wedge 4 R wide and 1.2 H long
std::vector<TopoShape> sectorsOf(
    const PartDesign::Feature& owner,
    const TopoShape& tool,
    const PlainCylinder& cylinder,
    const SectorRung& rung
)
{
    const gp_Ax1 axis(cylinder.origin, cylinder.axis);
    const double phi = rung.phi * std::numbers::pi / 180.0;
    gp_Trsf turn;
    turn.SetRotation(axis, phi);
    TopoShape copy = tool;
    const TopoShape turned = copy.makeElementTransform(turn);
    const double sweep = 2.0 * std::numbers::pi / rung.count;
    const gp_Pnt foot =
        cylinder.origin.Translated(-0.1 * cylinder.height * gp_Vec(cylinder.axis));
    std::vector<TopoShape> sectors;
    for (int k = 0; k < rung.count; ++k) {
        const gp_Dir start = cylinder.seam.Rotated(axis, phi + k * sweep);
        BRepPrimAPI_MakeCylinder wedge(
            gp_Ax2(foot, cylinder.axis, start),
            4.0 * cylinder.radius,
            1.2 * cylinder.height,
            sweep
        );
        TopoShape sector = owner.makeTopoShape();
        sector.makeElementBoolean(
            Part::OpCodes::Common,
            {turned, owner.makeTopoShape(wedge.Shape())}
        );
        if (solidCount(sector.getShape()) != 1) {
            throw Base::RuntimeError("a sector is not one solid");
        }
        sectors.push_back(sector);
    }
    return sectors;
}

/// Negative for a shell oriented inwards; adaptive where a face needs it (Part::MassProperties)
double signedVolume(const TopoDS_Shape& shape)
{
    return Part::MassProperties::volume(shape);
}

TopoDS_Shape firstSolid(const TopoDS_Shape& shape)
{
    TopExp_Explorer it(shape, TopAbs_SOLID);
    return it.More() ? it.Current() : TopoDS_Shape();
}

/// FreeCAD-CH ops#1193: whether \a p lies inside the solid whose faces \a faces holds (a compound
/// of them), by its side of the nearest face: the exact nearest point (BRepExtrema's extrema, not
/// the line intersector's polygons) and the face's outward normal there. An answer only where every
/// nearest point lies inside a face (not on an edge or a vertex), the sides agree, and \a p is
/// farther than \a slack from the faces; none otherwise
std::optional<bool> insideByNearestFace(const TopoDS_Shape& faces, const gp_Pnt& p, double slack)
{
    try {
        BRepExtrema_DistShapeShape distance(BRepBuilderAPI_MakeVertex(p).Vertex(), faces);
        if (!distance.IsDone() || distance.NbSolution() < 1 || distance.Value() <= slack) {
            return std::nullopt;
        }
        std::optional<bool> answer;
        for (int i = 1; i <= distance.NbSolution(); ++i) {
            if (distance.SupportTypeShape2(i) != BRepExtrema_IsInFace) {
                return std::nullopt;
            }
            double u = 0.0;
            double v = 0.0;
            distance.ParOnFaceS2(i, u, v);
            BRepGProp_Face face(TopoDS::Face(distance.SupportOnShape2(i)));
            gp_Pnt q;
            gp_Vec normal;
            face.Normal(u, v, q, normal);
            if (normal.Magnitude() < Precision::Confusion()) {
                return std::nullopt;
            }
            const bool inside = gp_Vec(q, p).Dot(normal) < 0.0;
            if (answer && *answer != inside) {
                return std::nullopt;
            }
            answer = inside;
        }
        return answer;
    }
    catch (const Standard_Failure&) {
        return std::nullopt;
    }
}

/// FreeCAD-CH ops#1193: whether \a p lies inside the solid \a lines holds, by the parity of the
/// crossings beyond \a p on lines through it in \a directions. A line is safe when each crossing
/// lies inside a face (not on its boundary), none is tangent and none lies within \a slack of \a p.
/// An answer only where at least two lines are safe and every safe line gives the same parity;
/// none otherwise
std::optional<bool> insideByLines(
    IntCurvesFace_ShapeIntersector& lines,
    const gp_Pnt& p,
    const std::array<gp_Dir, 3>& directions,
    double slack
)
{
    int safeLines = 0;
    std::optional<bool> answer;
    for (const gp_Dir& direction : directions) {
        bool safe = true;
        int beyond = 0;
        try {
            lines.Perform(gp_Lin(p, direction), -Precision::Infinite(), Precision::Infinite());
            safe = lines.IsDone();
            for (int i = 1; safe && i <= lines.NbPnt(); ++i) {
                const double w = lines.WParameter(i);
                safe = lines.State(i) == TopAbs_IN
                    && lines.Transition(i) != IntCurveSurface_Tangent && std::abs(w) > slack;
                if (w > 0.0) {
                    ++beyond;
                }
            }
        }
        catch (const Standard_Failure&) {
            safe = false;
        }
        if (!safe) {
            continue;
        }
        const bool inside = beyond % 2 == 1;
        if (answer && *answer != inside) {
            return std::nullopt;
        }
        answer = inside;
        ++safeLines;
    }
    if (safeLines < 2) {
        return std::nullopt;
    }
    return answer;
}

/// Check c of section 3: the material at 2178 points in and around the tool (18 heights; the axis
/// and 24 angles on 5 radii) is in \a result exactly where it is in \a base or in the cylinder (a
/// cut's, ops#1168: in \a base and not in the cylinder). A point on the base's boundary is skipped;
/// one on the result's boundary alone fails.
///
/// ops#1193: a point the solid classifier finds on the wrong side is read a second time, in base
/// and result alike, by its side of the nearest face (insideByNearestFace()) or, where that gives
/// no answer, by the parity of three lines in general directions (insideByLines()), and fails only
/// if that reading also puts it on the wrong side or gives no answer. The classifier casts one ray
/// through OCCT's line intersector, whose polygons of a free-form face can miss a crossing near
/// the point (model T's elbow, a surface of revolution: the lines missed it too, so the nearest
/// face comes first), and can misread a point: on T Connector #26 the right rung
/// (2, 90) had one point in its hole, half a radius from every face, read IN, and the feature
/// failed. Wrong
/// material (a rung that left part of it, 30 points and more) reads wrong both ways
bool samplesAgree(
    const TopoDS_Shape& base,
    const TopoDS_Shape& result,
    const PlainCylinder& cylinder,
    bool cut = false
)
{
    const TopoDS_Shape baseSolid = firstSolid(base);
    const TopoDS_Shape resultSolid = firstSolid(result);
    if (baseSolid.IsNull() || resultSolid.IsNull()) {
        return false;
    }
    constexpr double tolerance = 1e-7;
    BRepClass3d_SolidClassifier inBase(baseSolid);
    BRepClass3d_SolidClassifier inResult(resultSolid);
    const gp_Vec x(cylinder.seam);
    const gp_Vec y(cylinder.axis.Crossed(cylinder.seam));
    const gp_Vec up(cylinder.axis);
    const double r = cylinder.radius;
    const double h = cylinder.height;
    // ops#1193: the second reading's lines, loaded only where a point disagrees
    const std::array<gp_Dir, 3> directions {
        gp_Dir(0.60 * x + 0.48 * y + 0.64 * up),
        gp_Dir(-0.70 * x + 0.50 * y - 0.51 * up),
        gp_Dir(0.13 * x - 0.80 * y + 0.58 * up),
    };
    const double slack = 1e-6 * std::max(1.0, r);
    std::unique_ptr<IntCurvesFace_ShapeIntersector> baseLines;
    std::unique_ptr<IntCurvesFace_ShapeIntersector> resultLines;
    auto facesOf = [](const TopoDS_Shape& solid) {
        BRep_Builder builder;
        TopoDS_Compound faces;
        builder.MakeCompound(faces);
        for (TopExp_Explorer it(solid, TopAbs_FACE); it.More(); it.Next()) {
            builder.Add(faces, it.Current());
        }
        return faces;
    };
    TopoDS_Compound baseFaces;
    TopoDS_Compound resultFaces;
    // the nearest face first; the lines where it gives no answer (the nearest point on an edge)
    auto secondReading = [&](std::unique_ptr<IntCurvesFace_ShapeIntersector>& lines,
                             const TopoDS_Shape& solid,
                             const gp_Pnt& p) -> std::optional<bool> {
        TopoDS_Compound& faces = &lines == &baseLines ? baseFaces : resultFaces;
        if (faces.IsNull()) {
            faces = facesOf(solid);
        }
        if (const std::optional<bool> side = insideByNearestFace(faces, p, slack)) {
            return side;
        }
        if (!lines) {
            lines = std::make_unique<IntCurvesFace_ShapeIntersector>();
            try {
                lines->Load(solid, tolerance);
            }
            catch (const Standard_Failure&) {
                return std::nullopt;
            }
        }
        return insideByLines(*lines, p, directions, slack);
    };
    auto expected = [&](bool inBaseMaterial, bool inTool) {
        return cut ? inBaseMaterial && !inTool : inBaseMaterial || inTool;
    };
    auto agrees = [&](double z, double rho, double angle) {
        const gp_Pnt p = cylinder.origin.Translated(
            z * up + rho * r * (std::cos(angle) * x + std::sin(angle) * y)
        );
        inBase.Perform(p, tolerance);
        const TopAbs_State b = inBase.State();
        if (b == TopAbs_ON) {
            return true;
        }
        inResult.Perform(p, tolerance);
        const TopAbs_State s = inResult.State();
        if (s == TopAbs_ON) {
            return false;
        }
        const bool inTool = rho < 1.0 && z > 0.0 && z < h;
        if ((s == TopAbs_IN) == expected(b == TopAbs_IN, inTool)) {
            return true;
        }
        const std::optional<bool> base2 = secondReading(baseLines, baseSolid, p);
        const std::optional<bool> result2 = secondReading(resultLines, resultSolid, p);
        return base2 && result2 && *result2 == expected(*base2, inTool);
    };
    constexpr std::array<double, 5> radii {0.5, 0.9, 0.99, 1.01, 1.1};
    for (int k = 0; k < 18; ++k) {
        const double z = k == 0 ? -0.03 * h : (k == 17 ? 1.03 * h : h * (k - 0.5) / 16.0);
        if (!agrees(z, 0.0, 0.0)) {
            return false;
        }
        for (double rho : radii) {
            for (int j = 0; j < 24; ++j) {
                if (!agrees(z, rho, (7.5 + 15.0 * j) * std::numbers::pi / 180.0)) {
                    return false;
                }
            }
        }
    }
    return true;
}

/// V(result) - V(base) from the faces that differ only (the faces both hold cancel), as
/// checkResult() integrates it: costs what the feature changed, not the whole part. \a precise:
/// the adaptive integration (checkResult()'s preciseChange()), for a value a decision hangs on
double addedVolume(const TopoDS_Shape& base, const TopoDS_Shape& result, bool precise)
{
    TopTools_IndexedMapOfShape baseFaces;
    TopTools_IndexedMapOfShape resultFaces;
    TopExp::MapShapes(base, TopAbs_FACE, baseFaces);
    TopExp::MapShapes(result, TopAbs_FACE, resultFaces);
    BRep_Builder builder;
    TopoDS_Compound cycle;
    builder.MakeCompound(cycle);
    for (int i = 1; i <= resultFaces.Extent(); ++i) {
        if (!baseFaces.Contains(resultFaces(i))) {
            builder.Add(cycle, resultFaces(i));
        }
    }
    for (int i = 1; i <= baseFaces.Extent(); ++i) {
        if (!resultFaces.Contains(baseFaces(i))) {
            builder.Add(cycle, baseFaces(i).Reversed());
        }
    }
    return Part::MassProperties::volume(cycle, precise);
}

/// Whether a face of \a base that is neither a plane nor a cylinder (an elbow's torus or surface of
/// revolution, a sphere, a free-form face) comes near the tool: the neighbourhood where OCCT's fuse
/// of the column was found to lose material (ops#1101)
bool curvedFaceNearTool(const TopoDS_Shape& base, const TopoDS_Shape& tool, const PlainCylinder& c)
{
    Bnd_Box nearTool;
    BRepBndLib::Add(tool, nearTool);
    nearTool.Enlarge(0.1 * c.radius);
    for (TopExp_Explorer it(base, TopAbs_FACE); it.More(); it.Next()) {
        const TopoDS_Face& face = TopoDS::Face(it.Current());
        Bnd_Box box;
        BRepBndLib::Add(face, box);
        if (box.IsOut(nearTool)) {
            continue;
        }
        const GeomAbs_SurfaceType type = BRepAdaptor_Surface(face).GetType();
        if (type != GeomAbs_Plane && type != GeomAbs_Cylinder) {
            return true;
        }
    }
    return false;
}

/// FreeCAD-CH ops#1101: whether the union's \a result (one solid) leaves out a point inside the
/// cylinder (16 heights; the axis and 24 angles on 0.5, 0.9 and 0.99 of the radius, check c's
/// inner points: 1168). A union holds its whole tool, so one point out is material the fuse lost:
/// OCCT's fuse of a column through an elbow can be a valid solid that adds nothing, or part of the
/// column (up to the slab's bottom, a column ending in the air under the elbow, a void or a shelf
/// under it); the lost part can miss the axis (up to first on H keeps the axis, loses the rest).
///
/// This runs on every union of a plain cylinder that overlaps its base next to a curved face, and
/// its usual answer is "nothing lost", so it must cost little: a point classification walks the
/// whole result (2.3 s each on a 14728-face part; review pr1086-r1: 1168 of them cost 15-40 s per
/// Pad next to tori and pushed a 64-torus part past the time limit). So each of the 73 lines
/// parallel to the axis through the sample positions is intersected with the result's faces once
/// (box-filtered): a point is inside exactly when an odd number of crossings lie beyond it on its
/// line. A crossing on a face's boundary, a tangent one, or one within 1e-6 of a sample's height
/// makes that line's parity unsafe: then its 16 points are classified one by one; so does a parity
/// OUT the classifier refutes (a graze on a free-form face). A rung the ladder
/// keeps is still checked at check c's 2178 points. Only the result is looked at, never the base
bool missesToolInterior(const TopoDS_Shape& result, const PlainCylinder& cylinder)
{
    if (solidCount(result) != 1) {
        return false;
    }
    const TopoDS_Shape solid = firstSolid(result);
    const double h = cylinder.height;
    const double slack = 1e-6 * std::max(1.0, h);
    auto height = [&](int k) {
        return h * (k - 0.5) / 16.0;
    };
    const gp_Vec x(cylinder.seam);
    const gp_Vec y(cylinder.axis.Crossed(cylinder.seam));
    const gp_Vec up(cylinder.axis);
    std::vector<gp_Vec> offsets {gp_Vec(0.0, 0.0, 0.0)};
    for (double rho : {0.5, 0.9, 0.99}) {
        for (int j = 0; j < 24; ++j) {
            const double angle = (7.5 + 15.0 * j) * std::numbers::pi / 180.0;
            offsets.push_back(rho * cylinder.radius * (std::cos(angle) * x + std::sin(angle) * y));
        }
    }
    IntCurvesFace_ShapeIntersector lines;
    bool loaded = true;
    try {
        lines.Load(solid, 1e-7);
    }
    catch (const Standard_Failure&) {
        loaded = false;
    }
    std::optional<BRepClass3d_SolidClassifier> inResult;
    for (const gp_Vec& offset : offsets) {
        const gp_Pnt start = cylinder.origin.Translated(offset);
        std::vector<double> crossings;
        bool safe = loaded;
        if (safe) {
            try {
                lines.Perform(gp_Lin(start, cylinder.axis), -Precision::Infinite(), Precision::Infinite());
                safe = lines.IsDone();
                for (int i = 1; safe && i <= lines.NbPnt(); ++i) {
                    const double w = lines.WParameter(i);
                    safe = lines.State(i) == TopAbs_IN
                        && lines.Transition(i) != IntCurveSurface_Tangent;
                    for (int k = 1; safe && k <= 16; ++k) {
                        safe = std::abs(w - height(k)) > slack;
                    }
                    crossings.push_back(w);
                }
            }
            catch (const Standard_Failure&) {
                safe = false;
            }
        }
        auto classifiedOut = [&](int k) {
            if (!inResult) {
                inResult.emplace(solid);
            }
            inResult->Perform(start.Translated(height(k) * up), 1e-7);
            return inResult->State() == TopAbs_OUT;
        };
        if (safe) {
            // A parity OUT is confirmed by the classifier before it counts (review pr1086-r2): a
            // line grazing a free-form face (a B-spline knob's belly on a sample radius, a sliver
            // of a NURBS ball) can return one crossing where there are none or two, with State IN
            // and no Tangent transition. Refuted, the line's parity is wrong and all its points
            // are classified. The usual answer (no parity OUT) costs nothing more.
            for (int k = 1; safe && k <= 16; ++k) {
                const auto beyond = std::count_if(crossings.begin(), crossings.end(), [&](double w) {
                    return w > height(k);
                });
                if (beyond % 2 == 0) {
                    if (classifiedOut(k)) {
                        return true;
                    }
                    safe = false;
                }
            }
            if (safe) {
                continue;
            }
        }
        for (int k = 1; k <= 16; ++k) {
            if (classifiedOut(k)) {
                return true;
            }
        }
    }
    return false;
}

/// FreeCAD-CH ops#1168 (notes/pocket-sector-retry-1168.md 2, condition 4): whether at least two of
/// check c's 1168 inner points of the cylinder lie inside \a base, a cut's trigger. Each of the 73
/// lines through them is intersected with the base's faces once; a point the parity puts inside
/// is confirmed by the solid classifier before it counts, and a line whose parity is unsafe (a
/// crossing on a boundary, a tangent one, one near a sample's height) or refuted has its points
/// classified one by one. The usual cut that misses (pointing out of the part, in a bore) finds no
/// point inside and classifies nothing
bool toolHoldsMaterial(const TopoDS_Shape& base, const PlainCylinder& cylinder)
{
    if (solidCount(base) != 1) {
        return false;
    }
    const TopoDS_Shape solid = firstSolid(base);
    const double h = cylinder.height;
    const double slack = 1e-6 * std::max(1.0, h);
    auto height = [&](int k) {
        return h * (k - 0.5) / 16.0;
    };
    const gp_Vec x(cylinder.seam);
    const gp_Vec y(cylinder.axis.Crossed(cylinder.seam));
    const gp_Vec up(cylinder.axis);
    std::vector<gp_Vec> offsets {gp_Vec(0.0, 0.0, 0.0)};
    for (double rho : {0.5, 0.9, 0.99}) {
        for (int j = 0; j < 24; ++j) {
            const double angle = (7.5 + 15.0 * j) * std::numbers::pi / 180.0;
            offsets.push_back(rho * cylinder.radius * (std::cos(angle) * x + std::sin(angle) * y));
        }
    }
    IntCurvesFace_ShapeIntersector lines;
    bool loaded = true;
    try {
        lines.Load(solid, 1e-7);
    }
    catch (const Standard_Failure&) {
        loaded = false;
    }
    std::optional<BRepClass3d_SolidClassifier> inBase;
    auto classifiedIn = [&](const gp_Pnt& p) {
        if (!inBase) {
            inBase.emplace(solid);
        }
        inBase->Perform(p, 1e-7);
        return inBase->State() == TopAbs_IN;
    };
    int found = 0;
    for (const gp_Vec& offset : offsets) {
        const gp_Pnt start = cylinder.origin.Translated(offset);
        std::vector<double> crossings;
        bool safe = loaded;
        if (safe) {
            try {
                lines.Perform(gp_Lin(start, cylinder.axis), -Precision::Infinite(), Precision::Infinite());
                safe = lines.IsDone();
                for (int i = 1; safe && i <= lines.NbPnt(); ++i) {
                    const double w = lines.WParameter(i);
                    safe = lines.State(i) == TopAbs_IN
                        && lines.Transition(i) != IntCurveSurface_Tangent;
                    for (int k = 1; safe && k <= 16; ++k) {
                        safe = std::abs(w - height(k)) > slack;
                    }
                    crossings.push_back(w);
                }
            }
            catch (const Standard_Failure&) {
                safe = false;
            }
        }
        int onLine = 0;
        if (safe) {
            for (int k = 1; safe && k <= 16; ++k) {
                const auto beyond = std::count_if(crossings.begin(), crossings.end(), [&](double w) {
                    return w > height(k);
                });
                if (beyond % 2 == 1) {
                    if (!classifiedIn(start.Translated(height(k) * up))) {
                        safe = false;  // refuted: the line's parity is wrong
                        break;
                    }
                    ++onLine;
                }
            }
        }
        if (!safe) {
            onLine = 0;
            for (int k = 1; k <= 16; ++k) {
                if (classifiedIn(start.Translated(height(k) * up))) {
                    ++onLine;
                }
            }
        }
        found += onLine;
        if (found >= 2) {
            return true;
        }
    }
    return false;
}

/// Check e of section 3: every face \a base lost and every face \a result gained lies near the tool
/// (its box meets the tool's grown by 0.1 R), so nothing changed away from it
bool changedOnlyNearTool(
    const TopoDS_Shape& base,
    const TopoDS_Shape& result,
    const TopoDS_Shape& tool,
    const PlainCylinder& cylinder
)
{
    Bnd_Box nearTool;
    BRepBndLib::Add(tool, nearTool);
    nearTool.Enlarge(0.1 * cylinder.radius);
    TopTools_IndexedMapOfShape baseFaces;
    TopTools_IndexedMapOfShape resultFaces;
    TopExp::MapShapes(base, TopAbs_FACE, baseFaces);
    TopExp::MapShapes(result, TopAbs_FACE, resultFaces);
    auto away = [&](const TopoDS_Shape& face) {
        Bnd_Box box;
        BRepBndLib::Add(face, box);
        return box.IsOut(nearTool);
    };
    for (int i = 1; i <= resultFaces.Extent(); ++i) {
        if (!baseFaces.Contains(resultFaces(i)) && away(resultFaces(i))) {
            return false;
        }
    }
    for (int i = 1; i <= baseFaces.Extent(); ++i) {
        if (!resultFaces.Contains(baseFaces(i)) && away(baseFaces(i))) {
            return false;
        }
    }
    return true;
}

/// Checks a, b, c and e of section 3 on a rung's \a result; d (the time limit) is the caller's. A
/// cut's (ops#1168, notes/pocket-sector-retry-1168.md 3): b, the volume shrinks by at most the tool's
/// and the rung is no miss itself; c, the material outside the tool
bool sectorResultAccepted(
    const TopoDS_Shape& base,
    const TopoDS_Shape& result,
    const TopoDS_Shape& tool,
    const PlainCylinder& cylinder,
    bool cut = false,
    const char** refused = nullptr
)
{
    auto no = [&](const char* check) {
        if (refused) {
            *refused = check;
        }
        return false;
    };
    // a. one solid, a valid shape, sound shells
    if (result.IsNull() || solidCount(result) != 1) {
        return no("a: not one solid");
    }
    if (!Part::KernelBudget::checkValid(result)) {
        return no("a: not valid");
    }
    if (!PartDesign::newShellsSound(result, base, false)) {
        return no("a: a shell not sound");
    }
    // b. the signed volume grows (a cut's shrinks) by at most the tool's
    const double was = signedVolume(base);
    const double now = signedVolume(result);
    const double slack = 1e-6 * std::abs(was);
    const double most = std::abs(signedVolume(tool));
    if (cut) {
        if (now < was - most - slack || now > was + slack) {
            return no("b: the volume");
        }
        if (cutMissed(TopoShape(tool), TopoShape(base), TopoShape(result))) {
            return no("b: a miss");
        }
    }
    else if (now < was - slack || now > was + most + slack) {
        return no("b: the volume");
    }
    // e. nothing changed away from the tool; c. the material at the sample points
    if (!changedOnlyNearTool(base, result, tool, cylinder)) {
        return no("e: a change away from the tool");
    }
    if (!samplesAgree(base, result, cylinder, cut)) {
        return no("c: the material at the points");
    }
    return true;
}

/// Why an adding fuse of \a tools onto \a base, giving \a result, needs the retry (ops#1086,
/// ops#1101): checkResult()'s shell test or volume rule refuses it, or a plain-cylinder tool next to
/// a curved face of the base lost material. Only the tools in \a cylinders (by index) are looked at
/// for a loss. ops#1208: several tools (a pattern's copies, which may overlap each other) are gated
/// by their summed volume: a fuse that added all of it lost nothing anywhere
int retryReason(
    const TopoDS_Shape& base,
    const TopoDS_Shape& result,
    const std::vector<TopoDS_Shape>& tools,
    const std::vector<std::pair<std::size_t, PlainCylinder>>& cylinders,
    bool firstSolidOnly
)
{
    namespace SectorRetry = PartDesign::SectorRetry;
    if (!PartDesign::newShellsSound(result, base, firstSolidOnly)) {
        return SectorRetry::Shell;
    }
    // checkResult()'s volume rule: an add doesn't shrink the part (1e-5)
    // (the default integration first; the adaptive one where it would decide)
    double whole = 0.0;
    for (const TopoDS_Shape& tool : tools) {
        whole += std::abs(signedVolume(tool));
    }
    double added = addedVolume(base, result, false);
    if (added < whole * (1.0 - 1e-4)) {
        added = addedVolume(base, result, true);
    }
    if (added < 0.0 && added < -1e-5 * std::abs(signedVolume(base))) {
        return SectorRetry::Shrank;
    }
    // ops#1101: a column that didn't add its whole volume, next to an elbow
    if (added < whole * (1.0 - 1e-4)) {
        for (const auto& [index, cylinder] : cylinders) {
            if (curvedFaceNearTool(base, tools[index], cylinder)
                && missesToolInterior(result, cylinder)) {
                return SectorRetry::Lost;
            }
        }
    }
    return SectorRetry::None;
}

/// FreeCAD-CH ops#1364: how many pieces of \a c's wall a refine left side by side in \a refined:
/// the faces on the tool's cylinder (its axis and radius, at the tool) that share an edge with
/// another such face. A wall the refine merged has none, and neither have pieces of the wall that
/// lie apart (a slot between them)
int splitWallFaces(const TopoDS_Shape& refined, const TopoDS_Shape& tool, const PlainCylinder& c)
{
    Bnd_Box atTool;
    BRepBndLib::Add(tool, atTool);
    atTool.Enlarge(0.1 * c.radius);
    const gp_Lin line(c.origin, c.axis);
    const double eps = 1e-7 * std::max(1.0, c.radius);
    TopTools_IndexedMapOfShape wall;
    for (TopExp_Explorer it(refined, TopAbs_FACE); it.More(); it.Next()) {
        const TopoDS_Face& face = TopoDS::Face(it.Current());
        const BRepAdaptor_Surface surface(face, false);
        if (surface.GetType() != GeomAbs_Cylinder) {
            continue;
        }
        const gp_Cylinder on = surface.Cylinder();
        if (std::abs(on.Radius() - c.radius) > eps
            || !on.Axis().Direction().IsParallel(c.axis, 1e-7)
            || line.Distance(on.Location()) > eps) {
            continue;
        }
        Bnd_Box box;
        BRepBndLib::Add(face, box);
        if (!box.IsOut(atTool)) {
            wall.Add(face);
        }
    }
    if (wall.Extent() < 2) {
        return 0;
    }
    TopTools_IndexedDataMapOfShapeListOfShape facesOf;
    TopExp::MapShapesAndAncestors(refined, TopAbs_EDGE, TopAbs_FACE, facesOf);
    TopTools_IndexedMapOfShape split;
    for (int i = 1; i <= facesOf.Extent(); ++i) {
        const TopoDS_Shape* first = nullptr;
        for (const TopoDS_Shape& face : facesOf(i)) {
            if (!wall.Contains(face)) {
                continue;
            }
            if (!first) {
                first = &face;
            }
            else if (!first->IsSame(face)) {
                split.Add(*first);
                split.Add(face);
            }
        }
    }
    return split.Extent();
}

/// Whether the feature's time limit leaves \a seconds (true where it has none). ops#941: an
/// optional improvement of a result must never make the feature fail on time; runOptional() does
/// not start its work where less is left, and says so
bool limitLeaves(double seconds)
{
    return Part::KernelBudget::runOptional(
        "The wall's fuse in sectors",
        [](const Message_ProgressRange&) {},
        seconds
    );
}

/** FreeCAD-CH ops#1364 (notes/column-elbow-1086-design.md 12): a plain cylinder whose one fuse
 * builds, but whose wall the refine leaves in pieces side by side (\a refinedPlain: OCCT cut the
 * column's wall along its seam through the point where it touches an elbow, and the refine refuses
 * the face that merge would make; Onshape RB144 has one wall face), is fused again in sectors,
 * which cut the wall elsewhere. A rung replaces \a result only if it passes the retry's checks
 * (sectorResultAccepted()), has the one fuse's volume, and refines to a valid solid with fewer
 * such pieces and no more faces; otherwise the one fuse stays, as built. It never fails the
 * feature: each rung starts only while the time limit leaves room for it. Returns the rung kept
 * (0: none); one log line when it tried */
int wallInSectors(
    const PartDesign::Feature& owner,
    const TopoShape& base,
    const TopoShape& tool,
    const TopoShape& profile,
    const std::function<TopoShape(const std::vector<TopoShape>&, bool&)>& fuse,
    const TopoShape& refinedPlain,
    TopoShape& result,
    bool& inputsValid
)
{
    const SectorLadder ladder = sectorLadder();
    if (ladder.off || result.isNull() || base.isNull() || refinedPlain.isNull()
        || solidCount(base.getShape()) != 1) {
        return 0;
    }
    const std::optional<PlainCylinder> cylinder
        = plainCylinderTool(tool.getShape(), profile.getShape());
    if (!cylinder) {
        return 0;
    }
    const int pieces = splitWallFaces(refinedPlain.getShape(), tool.getShape(), *cylinder);
    if (pieces == 0) {
        return 0;
    }
    const auto faces = refinedPlain.countSubShapes(TopAbs_FACE);
    const double volume = signedVolume(result.getShape());
    // The rungs of two sectors only: the others exist for features that fail without them
    const std::size_t rungs = std::min<std::size_t>(ladder.rungs.size(), 4);
    double slowest = 0.0;
    int kept = 0;
    const char* stopped = nullptr;
    for (std::size_t i = 0; i < rungs && kept == 0; ++i) {
        if (!limitLeaves(std::max(Part::KernelBudget::optionalLimit(), 20.0 * slowest))) {
            stopped = "the time limit";
            break;
        }
        const auto began = std::chrono::steady_clock::now();
        const char* refusedBy = "an error";
        try {
            std::vector<TopoShape> shapes {base};
            for (TopoShape& sector : sectorsOf(owner, tool, *cylinder, ladder.rungs[i])) {
                shapes.push_back(std::move(sector));
            }
            bool valid = false;
            TopoShape again = fuse(shapes, valid);
            refusedBy = "the switch";
            if (!ladder.refuse
                && sectorResultAccepted(
                    base.getShape(),
                    again.getShape(),
                    tool.getShape(),
                    *cylinder,
                    false,
                    &refusedBy
                )) {
                refusedBy = "the volume";
                if (std::abs(signedVolume(again.getShape()) - volume) <= 1e-6 * std::abs(volume)) {
                    refusedBy = "the refine";
                    TopoShape copy(again);
                    const TopoShape refined = copy.makeElementRefine();
                    if (!refined.isNull() && solidCount(refined.getShape()) == 1
                        && Part::KernelBudget::checkValid(refined.getShape())
                        && refined.countSubShapes(TopAbs_FACE) <= faces
                        && splitWallFaces(refined.getShape(), tool.getShape(), *cylinder)
                            < pieces) {
                        result = again;
                        inputsValid = valid;
                        kept = static_cast<int>(i) + 1;
                    }
                }
            }
        }
        catch (const Standard_Failure&) {
            // a rung that throws is a refused rung
        }
        catch (const Base::Exception&) {
            // an empty result, a lost tool: a refused rung
        }
        if (kept == 0) {
            Base::Console().log(
                "%s: wall in sectors, rung %d refused by %s\n",
                owner.getFullName().c_str(),
                static_cast<int>(i) + 1,
                refusedBy
            );
        }
        slowest = std::max(
            slowest,
            std::chrono::duration<double>(std::chrono::steady_clock::now() - began).count()
        );
    }
    if (kept == 0) {
        Base::Console().log(
            "%s: wall in sectors, refused%s%s; the wall stays in %d pieces (ops#1364)\n",
            owner.getFullName().c_str(),
            stopped ? ", stopped by " : "",
            stopped ? stopped : "",
            pieces
        );
    }
    else {
        // Counted by Tier F
        Base::Console().log(
            "%s: wall in sectors, rung %d kept (ops#1364)\n",
            owner.getFullName().c_str(),
            kept
        );
    }
    return kept;
}
}  // namespace

namespace PartDesign
{
/** FreeCAD-CH ops#1086, ops#1101, ops#1208 (notes/column-elbow-1086-design.md 2, 3, 5;
 * notes/pattern-column-elbow-1208.md, Design): the fuse in sectors of one plain-cylinder tool, shared
 * by the Pad's union and a pattern's adding fuse. \a result is the one fuse of \a base and \a tool
 * (by \a fuse, the caller's maker); when the trigger fires and a rung passes the design's checks, the
 * rung's result replaces it and \a inputsValid takes its flag. \a profile null (a pattern's copy):
 * the cap the cylinder's own axis points to is taken as the profile's. \a verifyPlain (a pattern's
 * copies fused one at a time): a one fuse that triggers nothing must still pass the checks, as
 * rung 0. Returns the reason and the rung kept in  kept (0: none, or not tried); logs one line when it tried */
PartDesignExport int fuseInSectors(
    const PartDesign::Feature& owner,
    const TopoShape& base,
    const TopoShape& tool,
    const TopoShape& profile,
    bool firstSolidOnly,
    bool verifyPlain,
    const std::function<TopoShape(const std::vector<TopoShape>&, bool&)>& fuse,
    TopoShape& result,
    bool& inputsValid,
    int& kept
)
{
    kept = 0;
    if (result.isNull() || base.isNull() || solidCount(base.getShape()) != 1) {
        return SectorRetry::None;
    }
    const SectorLadder ladder = sectorLadder();
    const std::optional<PlainCylinder> cylinder = ladder.off
        ? std::nullopt
        : plainCylinderTool(tool.getShape(), profile.getShape());
    if (!cylinder || !resultWillBeChecked(owner)) {
        return SectorRetry::None;
    }
    int reason = retryReason(
        base.getShape(),
        result.getShape(),
        {tool.getShape()},
        {{0, *cylinder}},
        firstSolidOnly
    );
    if (reason == SectorRetry::None && verifyPlain
        && !sectorResultAccepted(base.getShape(), result.getShape(), tool.getShape(), *cylinder)) {
        reason = SectorRetry::Unverified;
    }
    if (reason == SectorRetry::None) {
        return reason;
    }
    const bool oneFuseValid = inputsValid;
    // One climb of the ladder on (atBase, atTool)
    auto climb = [&](const TopoShape& atBase,
                     const TopoShape& atTool,
                     const PlainCylinder& atCylinder,
                     int first) {
        for (std::size_t i = 0; i < ladder.rungs.size() && kept == 0; ++i) {
            // The retry shares the feature's time limit (check d)
            ResultCheck::stopIfPastTheLimit("The fuse in sectors");
            try {
                std::vector<TopoShape> shapes {atBase};
                for (TopoShape& sector : sectorsOf(owner, atTool, atCylinder, ladder.rungs[i])) {
                    shapes.push_back(std::move(sector));
                }
                bool valid = false;
                TopoShape again = fuse(shapes, valid);
                const char* refusedBy = "the switch";
                if (!ladder.refuse
                    && sectorResultAccepted(
                        atBase.getShape(),
                        again.getShape(),
                        atTool.getShape(),
                        atCylinder,
                        false,
                        &refusedBy
                    )) {
                    result = again;
                    inputsValid = valid;
                    kept = first + static_cast<int>(i);
                }
                else {
                    Base::Console().log(
                        "%s: sector rung %d refused by %s\n",
                        owner.getFullName().c_str(),
                        first + static_cast<int>(i),
                        refusedBy
                    );
                }
            }
            catch (const Standard_Failure&) {
                // a rung that throws is a refused rung
            }
            catch (const Base::Exception&) {
                // an empty result, a lost tool: a refused rung
            }
        }
    };
    climb(base, tool, *cylinder, 1);
    const char* issue = reason == SectorRetry::Lost ? "ops#1101"
        : reason == SectorRetry::Unverified        ? "ops#1208"
                                                    : "ops#1086";
    if (kept == 0) {
        inputsValid = oneFuseValid;
        Base::Console().log(
            "%s: fused in sectors, refused (%s)\n",
            owner.getFullName().c_str(),
            issue
        );
    }
    else {
        // Counted by Tier F: none on a result that builds without it
        Base::Console().log(
            "%s: fused in sectors, rung %d kept (%s)\n",
            owner.getFullName().c_str(),
            kept,
            issue
        );
    }
    return reason;
}

/// ops#1208: why a pattern's one fuse of several copies (\a tools) needs the retry; None where no
/// copy is a plain cylinder (\a needCylinder) or the result isn't checked
PartDesignExport int sectorRetryReason(
    const PartDesign::Feature& owner,
    const TopoShape& base,
    const TopoShape& result,
    const std::vector<TopoShape>& tools,
    bool firstSolidOnly,
    bool needCylinder
)
{
    if (result.isNull() || base.isNull() || solidCount(base.getShape()) != 1
        || sectorLadder().off || !resultWillBeChecked(owner)) {
        return SectorRetry::None;
    }
    std::vector<TopoDS_Shape> shapes;
    std::vector<std::pair<std::size_t, PlainCylinder>> cylinders;
    for (const TopoShape& tool : tools) {
        if (auto cylinder = plainCylinderTool(tool.getShape(), TopoDS_Shape())) {
            cylinders.emplace_back(shapes.size(), *cylinder);
        }
        shapes.push_back(tool.getShape());
    }
    if (needCylinder && cylinders.empty()) {
        return SectorRetry::None;
    }
    return retryReason(base.getShape(), result.getShape(), shapes, cylinders, firstSolidOnly);
}

/// ops#1208: whether \a tool is a plain cylinder (no profile: either cap)
PartDesignExport bool isPlainCylinderTool(const TopoShape& tool)
{
    return plainCylinderTool(tool.getShape(), TopoDS_Shape()).has_value();
}
}  // namespace PartDesign

App::DocumentObjectExecReturn* FeatureExtrude::buildExtrusion(ExtrudeOptions options)
{
    if (!reapplyRun && onlyHaveRefined()) {
        return App::DocumentObject::StdReturn;
    }

    // const App::HistoryAlgorithm& selectedHistoryVersion = getSelectedHistoryAlgorithm();

    bool makeface = options.testFlag(ExtrudeOption::MakeFace);
    bool fuse = options.testFlag(ExtrudeOption::MakeFuse);
    bool inverseDirection = options.testFlag(ExtrudeOption::InverseDirection);

    std::string Sidemethod(SideType.getValueAsString());
    std::string method(Type.getValueAsString());
    std::string method2(Type2.getValueAsString());

    // Validate parameters
    double L = method == "ThroughAll" ? getThroughAllLength()
        : method == "Length"          ? Length.getValue()
                                      : 0.0;
    double L2 = Sidemethod == "Two sides" ? method2 == "ThroughAll" ? getThroughAllLength()
            : method2 == "Length"                                   ? Length2.getValue()
                                                                    : 0.0
                                          : 0.0;

    if ((Sidemethod == "One side" && method == "Length")
        || (Sidemethod == "Two sides" && method == "Length" && method2 == "Length")) {

        if (std::abs(L + L2) < Precision::Confusion()) {
            if (addSubType == Type::Additive) {
                return new App::DocumentObjectExecReturn(
                    QT_TRANSLATE_NOOP("Exception", "Cannot create a pad with a total length of zero.")
                );
            }
            else {
                return new App::DocumentObjectExecReturn(
                    QT_TRANSLATE_NOOP("Exception", "Cannot create a pocket with a total length of zero.")
                );
            }
        }
    }

    Part::Feature* obj = nullptr;
    TopoShape sketchshape;
    try {
        obj = getVerifiedObject();
        if (makeface) {
            sketchshape = getTopoShapeVerifiedFace();
            // ops#1149: a sketch curve drawn in pieces is one edge, so one wall, as Onshape's
            if (obj->isDerivedFrom<Part::Part2DObject>()) {
                sketchshape = joinProfileEdgesOnOneCurve(sketchshape);
            }
            // A solid extrude takes planar faces only: Onshape refuses a curved face at pick
            // (hands-on check B3-4, ops#640). A feature that holds one anyway (an older file, a
            // script) fails, and the part stays as it was (the failure's pass-through, ops#126)
            if (!obj->isDerivedFrom<Part::Part2DObject>()) {
                for (const auto& face : sketchshape.getSubTopoShapes(TopAbs_FACE)) {
                    if (!face.isPlanarFace()) {
                        return new App::DocumentObjectExecReturn(QT_TRANSLATE_NOOP(
                            "Exception",
                            "The face to extrude isn't planar: select a planar face or a sketch "
                            "region"
                        ));
                    }
                }
            }
        }
        else {
            std::vector<TopoShape> shapes;
            bool hasEdges = false;
            auto subs = Profile.getSubValues(false);
            if (subs.empty()) {
                subs.emplace_back("");
            }
            bool failed = false;
            for (auto& sub : subs) {
                if (sub.empty() && subs.size() > 1) {
                    continue;
                }
                TopoShape shape = Part::Feature::getTopoShape(
                    obj,
                    Part::ShapeOption::NeedSubElement | Part::ShapeOption::ResolveLink
                        | Part::ShapeOption::Transform,
                    sub.c_str()
                );

                if (shape.isNull()) {
                    FC_ERR(
                        getFullName()
                        << ": failed to get profile shape " << obj->getFullName() << "." << sub
                    );
                    failed = true;
                }
                hasEdges = hasEdges || shape.hasSubShape(TopAbs_EDGE);
                shapes.push_back(shape);
            }
            if (failed) {
                return new App::DocumentObjectExecReturn(
                    QT_TRANSLATE_NOOP("Exception", "Failed to obtain profile shape")
                );
            }
            if (hasEdges) {
                sketchshape.makeElementWires(shapes);
            }
            else {
                sketchshape.makeElementCompound(
                    shapes,
                    nullptr,
                    TopoShape::SingleShapeCompoundCreationPolicy::returnShape
                );
            }
        }
    }
    catch (const Base::Exception& e) {
        return new App::DocumentObjectExecReturn(e.what());
    }
    catch (const Standard_Failure& e) {
        return new App::DocumentObjectExecReturn(e.GetMessageString());
    }

    // if the Base property has a valid shape, fuse the prism into it
    TopoShape base = getBaseTopoShape(true);

    // get the normal vector of the sketch
    Base::Vector3d SketchVector = getProfileNormal();

    try {
        if (!reapplyRun) {
            this->positionByPrevious();
        }
        auto invObjLoc = getInverseLocation(base);

        auto invTrsf = invObjLoc.Transformation();

        base.move(invObjLoc);
        if (reapplyRun) {
            // A pattern's instance (ops#654 T3): its base, carried onto the seed, and the
            // direction the seed's own run computed (no property writes)
            base = reapplyRun->base;
        }

        Base::Vector3d paddingDirection = reapplyRun
            ? Direction.getValue()
            : computeDirection(SketchVector, inverseDirection);

        // create vector in padding direction with length 1
        gp_Dir dir(paddingDirection.x, paddingDirection.y, paddingDirection.z);

        // The length of a gp_Dir is 1 so the resulting pad would have
        // the length L in the direction of dir. But we want to have its height in the
        // direction of the normal vector.
        // Therefore we must multiply L by the factor that is necessary
        // to make dir as long that its projection to the SketchVector
        // equals the SketchVector.
        // This is the scalar product of both vectors.
        // Since the pad length cannot be negative, the factor must not be negative.

        double factor = fabs(dir * gp_Dir(SketchVector.x, SketchVector.y, SketchVector.z));

        // factor would be zero if vectors are orthogonal
        if (factor < Precision::Confusion()) {
            return new App::DocumentObjectExecReturn(QT_TRANSLATE_NOOP(
                "Exception",
                "Creation failed because direction is orthogonal to sketch's normal vector"
            ));
        }

        // perform the length correction if not along custom vector
        if (AlongSketchNormal.getValue()) {
            L = L / factor;
            L2 = L2 / factor;
        }

        // explicitly set the Direction so that the dialog shows also the used direction
        // if the sketch's normal vector was used
        if (!reapplyRun) {
            Direction.setValue(paddingDirection);
        }

        dir.Transform(invTrsf);
        if (Reversed.getValue()) {
            dir.Reverse();
        }

        if (sketchshape.isNull()) {
            return new App::DocumentObjectExecReturn(
                QT_TRANSLATE_NOOP("Exception", "Creating a face from sketch failed")
            );
        }
        sketchshape.move(invObjLoc);

        if (reapplyRun && (method == "ThroughAll" || method2 == "ThroughAll")) {
            // Through all at a pattern's instance (ops#654 T3): through the base there
            Bnd_Box box;
            if (!base.isNull()) {
                BRepBndLib::Add(base.getShape(), box);
            }
            BRepBndLib::Add(sketchshape.getShape(), box);
            box.SetGap(0.0);
            const double all = 2.02 * std::sqrt(box.SquareExtent()) / factor;
            if (method == "ThroughAll") {
                L = all;
            }
            if (Sidemethod == "Two sides" && method2 == "ThroughAll") {
                L2 = all;
            }
        }

        const char* startType = StartType.getValueAsString();
        const double startOffset = std::strcmp(startType, "Profile plane") == 0 ? 0.0
            : std::strcmp(startType, "Offset") == 0
            ? StartOffset.getValue()
            : getStartReferenceOffset(sketchshape, StartReference, dir, StartOffset.getValue(), invObjLoc);
        TopoShape startSketch = moveProfileToStart(sketchshape, dir, startOffset);

        std::vector<TopoShape> prisms;  // Stores prisms, all in global CS
        double taper1 = TaperAngle.getValue();
        double offset1 = Offset.getValue();

        // Side 2 made blind from its vertex: untapered, its offset in its length
        bool upToVertex2 = false;
        // Up to vertex (FreeCAD-CH ops#640 rank 22, Onshape's): the end lies on the plane
        // through the vertex, parallel to the profile plane, moved by the offset (Onshape's sign:
        // positive short of the vertex, as for a face; verified in Onshape, oracle 7c, UV1). A straight
        // extrusion of a planar profile ends on such a plane whatever its direction, so the side
        // is the blind one whose length reaches that plane, untapered as a side up to a face is.
        // One side goes towards the vertex; a side of two, or of a symmetric pair, that can't
        // reach it fails, as a side up to a face behind it does
        // One side up to a face in a plane parallel to the profile plane ends the same way
        // (FreeCAD-CH ops#751): where its profile holds an ellipse or a spline, it is built blind
        // to that plane, so its far edges are the profile's own curves, as Onshape's are
        // (upToPlaneForBlindSide()). Parallel is tested where the side is built: in the feature's
        // frame, and at a pattern's instance (Reapply) on the face carried onto the seed, which a
        // rotation may tilt. A face in the profile plane, or an offset that leaves nothing, stays
        // with the up-to prism and its messages
        std::optional<gp_Pnt> planeEnd;
        if (method == "UpToFace" && Sidemethod == "One side") {
            if (const auto plane = upToPlaneForBlindSide(UpToFace, sketchshape)) {
                gp_Dir faceNormal = plane->Direction();
                faceNormal.Transform(invTrsf);
                if (reapplyRun && !reapplyOwn(*this, UpToFace)) {
                    faceNormal.Transform(reapplyRun->toSeed);
                }
                gp_Dir sketchNormal(SketchVector.x, SketchVector.y, SketchVector.z);
                sketchNormal.Transform(invTrsf);
                if (faceNormal.IsParallel(sketchNormal, Precision::Angular())) {
                    planeEnd = plane->Location();
                }
            }
        }
        if (method == "UpToVertex" || planeEnd
            || (Sidemethod == "Two sides" && method2 == "UpToVertex")) {
            gp_Dir profileNormal(SketchVector.x, SketchVector.y, SketchVector.z);
            profileNormal.Transform(invTrsf);
            const TopoShape profileVertex = startSketch.getSubTopoShape(TopAbs_VERTEX, 1);
            const gp_Pnt onProfile = BRep_Tool::Pnt(TopoDS::Vertex(profileVertex.getShape()));
            // The signed length along `along` from the profile to the plane through `target`
            // (global) parallel to the profile plane
            // An own reference (ops#963 A) is read unmoved, and its copy must be on the base: an
            // up-to vertex's point is tested here; an up-to face's plane origin is not (it can lie
            // off the face, a ring's centre: review pr963a-r1 T1), the face itself is, below
            auto distanceTo = [&](gp_Pnt target,
                                  const gp_Dir& along,
                                  const App::Property& from,
                                  bool guardPoint = true) {
                target.Transform(invTrsf);
                if (reapplyRun && reapplyOwn(*this, from)) {
                    if (guardPoint) {
                        requireOwnOnRunBase(BRepBuilderAPI_MakeVertex(target).Vertex());
                    }
                }
                else if (reapplyRun) {
                    target.Transform(reapplyRun->toSeed);
                }
                const double cosine = gp_Vec(along).Dot(gp_Vec(profileNormal));
                return gp_Vec(onProfile, target).Dot(gp_Vec(profileNormal)) / cosine;
            };
            if (planeEnd) {
                if (reapplyOwn(*this, UpToFace)) {
                    TopoShape face;
                    getUpToFaceFromLinkSub(face, UpToFace);
                    face.move(invObjLoc);
                    requireOwnOnRunBase(face.getShape());
                }
                const double length = distanceTo(*planeEnd, dir, UpToFace, false);
                if (std::fabs(length) < Precision::Confusion()
                    || std::fabs(length) - offset1 < Precision::Confusion()) {
                    planeEnd.reset();
                }
                else {
                    if (length < 0.0) {
                        dir.Reverse();
                    }
                    L = std::fabs(length) - offset1;
                    method = "Length";
                    taper1 = 0.0;
                    offset1 = 0.0;
                }
            }
            // The signed length along `along` from the profile to the vertex's plane
            auto lengthTo = [&](const App::PropertyLinkSub& link, const gp_Dir& along, double offset) {
                const double length = distanceTo(upToVertexPoint(link), along, link);
                if (std::fabs(length) < Precision::Confusion()) {
                    throw Base::ValueError(QT_TRANSLATE_NOOP(
                        "Exception",
                        "The vertex lies on the profile plane: there is nothing to extrude"
                    ));
                }
                // Onshape's sign, as for a face: a positive offset ends short of the vertex's plane,
                // towards the profile, a negative one past it. An offset that reaches or crosses
                // the profile leaves no extrusion towards the vertex
                const double reach = std::fabs(length) - offset;
                if (reach < Precision::Confusion()) {
                    throw Base::ValueError(QT_TRANSLATE_NOOP(
                        "Exception",
                        "The offset ends the extrusion at or before the profile plane: there is "
                        "nothing to extrude"
                    ));
                }
                return length < 0.0 ? -reach : reach;
            };
            auto behindSide = [](int side) {
                return new App::DocumentObjectExecReturn(
                    side == 1 ? QT_TRANSLATE_NOOP(
                                    "Exception",
                                    "Side 1 can't reach its vertex: the vertex lies behind side 1."
                                )
                              : QT_TRANSLATE_NOOP(
                                    "Exception",
                                    "Side 2 can't reach its vertex: the vertex lies behind side 2."
                                )
                );
            };
            if (method == "UpToVertex") {
                const double length = lengthTo(UpToFace, dir, offset1);
                if (Sidemethod == "One side") {
                    if (length < 0.0) {
                        dir.Reverse();
                    }
                    L = std::fabs(length);
                }
                else if (Sidemethod == "Symmetric") {
                    // each half reaches the vertex's plane (Length is the total)
                    L = 2.0 * std::fabs(length);
                }
                else if (length < 0.0) {
                    return behindSide(1);
                }
                else {
                    L = length;
                }
                method = "Length";
                taper1 = 0.0;
                offset1 = 0.0;
            }
            if (Sidemethod == "Two sides" && method2 == "UpToVertex") {
                const double length = lengthTo(UpToFace2, dir.Reversed(), Offset2.getValue());
                if (length < 0.0) {
                    return behindSide(2);
                }
                L2 = length;
                method2 = "Length";
                upToVertex2 = true;
            }
        }

        // A second side is built from the same sketch edges as the first, so the two sides'
        // names would differ only by the duplicate counter, which follows the order of the XOR
        // below (ops#255). In V2 the second side's prism is marked as a copy, as a Revolution's
        // second side is (ops#240): the prism, not its profile, since a tapered side's caps are
        // named by the draft, not from the profile's names.
        auto markSecondSide = [&](TopoShape shape) {
            if (getSelectedHistoryAlgorithm() == App::HistoryAlgorithm::V2) {
                shape.appendElementSection(getID(), Part::OpCodes::Copy, "2");
            }
            return shape;
        };
        // Side 1's start cap, when the sides are built apart, is the seam at the profile plane,
        // and has the profile's names, as the start cap of one side or of two sides built as one
        // prism has. In V2 it is marked (CPY;1), so that a reference to that cap doesn't move to
        // the seam, or the other way, when an edit switches between the builds (PR 243 round 5).
        auto markSeam = [&](TopoShape shape) {
            const bool untapered = std::fabs(taper1) < Precision::Angular();
            markStartCap(shape, startSketch, "1", false, untapered);
            return shape;
        };

        if (Sidemethod == "One side") {
            TopoShape prism1 = generateSingleExtrusionSide(
                startSketch,
                method,
                L,
                taper1,
                UpToFace,
                UpToShape,
                dir,
                offset1,
                makeface,
                base,
                invObjLoc
            );
            prisms.push_back(prism1);
        }
        else if (Sidemethod == "Symmetric") {
            // For Length mode, we are not doing a mirror, but we extrude along the same axis
            // in both directions as it is what users expect.
            if (method == "Length") {
                if (std::fabs(taper1) > Precision::Angular()) {
                    // TAPERED case: We must create two separate prisms and fuse them
                    // to ensure the taper originates correctly from the sketch plane in both
                    // directions.
                    L /= 2.0;
                    TopoShape prism1 = markSeam(generateSingleExtrusionSide(
                        startSketch.makeElementCopy(),
                        method,
                        L,
                        taper1,
                        UpToFace,
                        UpToShape,
                        dir,
                        offset1,
                        makeface,
                        base,
                        invObjLoc
                    ));
                    if (!prism1.isNull() && !prism1.getShape().IsNull()) {
                        prisms.push_back(prism1);
                    }

                    gp_Dir dir2 = dir;
                    dir2.Reverse();
                    TopoShape prism2 = markSecondSide(generateSingleExtrusionSide(
                        startSketch.makeElementCopy(),
                        method,
                        L,
                        taper1,
                        UpToFace,
                        UpToShape,
                        dir2,
                        offset1,
                        makeface,
                        base,
                        invObjLoc
                    ));
                    if (!prism2.isNull() && !prism2.getShape().IsNull()) {
                        prisms.push_back(prism2);
                    }
                }
                else {
                    // NON-TAPERED case: We can optimize by creating a single prism.
                    // Translate the sketch to the start position (-L/2) and extrude by the full
                    // length L.
                    gp_Trsf start_transform;
                    start_transform.SetTranslation(gp_Vec(dir).Reversed() * (L / 2.0));

                    TopoShape moved_sketch = startSketch.makeElementCopy();
                    moved_sketch.move(start_transform);

                    TopoShape prism1 = generateSingleExtrusionSide(
                        moved_sketch,
                        method,
                        L,
                        taper1,
                        UpToFace,
                        UpToShape,
                        dir,
                        offset1,
                        makeface,
                        base,
                        invObjLoc
                    );
                    if (!prism1.isNull() && !prism1.getShape().IsNull()) {
                        prisms.push_back(prism1);
                    }
                }
            }
            else {
                // For "UpToFace", "UpToShape", etc., mirror the result.
                TopoShape prism1 = generateSingleExtrusionSide(
                    startSketch,
                    method,
                    L,
                    taper1,
                    UpToFace,
                    UpToShape,
                    dir,
                    offset1,
                    makeface,
                    base,
                    invObjLoc
                );

                // Prism 2: Mirror prism1 across the sketch plane.
                // The mirror plane's normal must be the sketch normal, not the extrusion direction.
                gp_Dir sketchNormalDir(SketchVector.x, SketchVector.y, SketchVector.z);
                sketchNormalDir.Transform(invTrsf);  // Transform to global CS, like 'dir' was.

                Base::Vector3d sketchCenter = startSketch.getBoundBox().GetCenter();
                gp_Ax2 mirrorPlane(
                    gp_Pnt(sketchCenter.x, sketchCenter.y, sketchCenter.z),
                    sketchNormalDir
                );
                TopoShape prism2 = markSecondSide(prism1.makeElementMirror(mirrorPlane));
                // Side 1's seam marked after the mirror: side 2's names stay side 1's with CPY;2
                prisms.push_back(markSeam(prism1));
                prisms.push_back(prism2);
            }
        }
        else if (Sidemethod == "Two sides") {
            double taper2 = upToVertex2 ? 0.0 : TaperAngle2.getValue();
            double offset2 = upToVertex2 ? 0.0 : Offset2.getValue();
            gp_Dir dir2 = dir;
            dir2.Reverse();
            bool noTaper = std::fabs(taper1) < Precision::Angular()
                && std::fabs(taper2) < Precision::Angular();
            bool method1LengthBased = method == "Length" || method == "ThroughAll";
            bool method2LengthBased = method2 == "Length" || method2 == "ThroughAll";
            bool hasStartOffset = std::fabs(startOffset) > Precision::Confusion();
            gp_Dir sketchNormal(SketchVector.x, SketchVector.y, SketchVector.z);
            sketchNormal.Transform(invTrsf);
            // An up-to side that had to go the other way overlaps the other side (ops#73).
            auto reversed = [&](const TopoShape& prism, const TopoShape& profile, const gp_Dir& d) {
                return !sideGoesAlong(prism, profile, sketchNormal, d);
            };
            const char* side1Reversed = QT_TRANSLATE_NOOP(
                "Exception",
                "Side 1 can't reach its face: the face lies behind side 1."
            );
            const char* side2Reversed = QT_TRANSLATE_NOOP(
                "Exception",
                "Side 2 can't reach its face: the face lies behind side 2."
            );

            // Untapered from the profile plane, the two sides are one prism, from one side's end
            // to the other's. In V2 it starts from side 2's end whenever side 2 has a length, so
            // that its start cap has the profile's names, as one side's has, and its far cap is
            // side 1's end, named as side 1's far cap is when the sides are built apart (side 2's
            // has the copy section). Built apart, side 1's start cap, the seam, is marked (PR 243
            // rounds 4 and 5).
            const bool fromSide1End = !hasStartOffset && method1LengthBased
                && method2 != "UpToFirst" && noTaper;
            const bool fromSide2End = !hasStartOffset && method2LengthBased && method != "UpToFirst"
                && noTaper;
            const bool v2 = getSelectedHistoryAlgorithm() == App::HistoryAlgorithm::V2;
            if (fromSide1End && !(v2 && fromSide2End)) {
                gp_Trsf start_transform;
                start_transform.SetTranslation(gp_Vec(dir) * L);

                TopoShape moved_sketch = sketchshape.makeElementCopy();
                moved_sketch.move(start_transform);
                TopoShape prism = generateSingleExtrusionSide(
                    moved_sketch,
                    method2,
                    L + L2,
                    0.0,
                    UpToFace2,
                    UpToShape2,
                    dir2,
                    offset2,
                    makeface,
                    base,
                    invObjLoc
                );
                if (!method2LengthBased
                    && !sideReachesPlane(prism, sketchshape, sketchNormal, dir2)) {
                    return new App::DocumentObjectExecReturn(side2Reversed);
                }
                if (!prism.isNull() && !prism.getShape().IsNull()) {
                    // From side 1's end (in V2, side 2 up to a face): the start cap is side
                    // 1's end, and the far cap is side 2's
                    markStartCap(prism, sketchshape, "0", true);
                    prisms.push_back(prism);
                }
            }
            else if (fromSide2End) {
                gp_Trsf start_transform;
                start_transform.SetTranslation(gp_Vec(dir).Reversed() * L2);

                TopoShape moved_sketch = sketchshape.makeElementCopy();
                moved_sketch.move(start_transform);
                TopoShape prism = generateSingleExtrusionSide(
                    moved_sketch,
                    method,
                    L + L2,
                    0.0,
                    UpToFace,
                    UpToShape,
                    dir,
                    offset1,
                    makeface,
                    base,
                    invObjLoc
                );
                if (!method1LengthBased
                    && !sideReachesPlane(prism, sketchshape, sketchNormal, dir)) {
                    return new App::DocumentObjectExecReturn(side1Reversed);
                }
                if (!prism.isNull() && !prism.getShape().IsNull()) {
                    prisms.push_back(prism);
                }
            }
            else {
                TopoShape prism1 = markSeam(generateSingleExtrusionSide(
                    startSketch.makeElementCopy(),
                    method,
                    L,
                    taper1,
                    UpToFace,
                    UpToShape,
                    dir,
                    offset1,
                    makeface,
                    base,
                    invObjLoc
                ));
                if (!method1LengthBased && reversed(prism1, startSketch, dir)) {
                    return new App::DocumentObjectExecReturn(side1Reversed);
                }
                if (!prism1.isNull() && !prism1.getShape().IsNull()) {
                    prisms.push_back(prism1);
                }

                // Side 2
                TopoShape prism2 = markSecondSide(generateSingleExtrusionSide(
                    startSketch.makeElementCopy(),
                    method2,
                    L2,
                    taper2,
                    UpToFace2,
                    UpToShape2,
                    dir2,
                    offset2,
                    makeface,
                    base,
                    invObjLoc
                ));
                if (!method2LengthBased && reversed(prism2, startSketch, dir2)) {
                    return new App::DocumentObjectExecReturn(side2Reversed);
                }
                if (!prism2.isNull() && !prism2.getShape().IsNull()) {
                    prisms.push_back(prism2);
                }
            }
        }

        // --- Combine generated prisms (all in global CS) ---
        TopoShape prism = makeTopoShape();
        if (prisms.empty()) {
            return new App::DocumentObjectExecReturn(
                QT_TRANSLATE_NOOP("Exception", "No extrusion geometry was generated.")
            );
        }
        else if (prisms.size() == 1) {
            prism = prisms[0];
        }
        else {
            try {
                prism.makeElementXor(prisms, Part::OpCodes::Extrude);
            }
            catch (const Standard_Failure& e) {
                return new App::DocumentObjectExecReturn(
                    std::string("Failed to xor extrusion sides (OCC): ") + e.GetMessageString()
                );
            }
            catch (const Base::Exception& e) {
                return new App::DocumentObjectExecReturn(
                    std::string("Failed to xor extrusion sides: ") + e.what()
                );
            }
        }

        if (prism.isNull()) {
            return new App::DocumentObjectExecReturn(
                QT_TRANSLATE_NOOP("Exception", "Resulting fused extrusion is null.")
            );
        }

        if (reapplyRun) {
            // A pattern's instance (ops#654 T3): its tool only, refined as the seed's
            reapplyRun->tool = refineShapeIfActive(prism);
            return App::DocumentObject::StdReturn;
        }

        // store shape before refinement
        this->rawShape = prism;
        // the prism as built, for a cut that leaves a new shell with the refined one (ops#1275)
        const TopoShape builtPrism = prism;
        prism = refineShapeIfActive(prism);
        // set the additive shape property for later usage in e.g. pattern
        this->AddSubShape.setValue(prism);

        // FreeCAD-CH ops#654 S2: a studio owner computes only its tool, which its steps apply;
        // its own shape stays empty, so nothing (a Body, the BOM, an assembly) sees it as a part
        if (runsAsStudioOwner(this)) {
            madeUnder = Placement.getValue();
            this->rawShape = TopoShape();
            this->Shape.setValue(TopoShape());
            updateProperties();
            return App::DocumentObject::StdReturn;
        }

        // Remove or Intersect (FreeCAD-CH ops#640 H3): one that misses its base changes no
        // geometry and stays healthy, with Onshape's info "Selected tools and targets do not
        // intersect" (below). With no solid before it, it makes nothing, never its tool as
        // material (the last branch below), and FeatureAddSub::recompute fails it: "Nothing to
        // cut" (ops#308 F8), its empty base passed through. A base of no solid that isn't empty
        // (a BaseFeature's face) goes on as before
        const bool cuts = fuse && booleanOperation != BooleanOperation::Union;
        if (cuts && base.isNull()) {
            madeUnder = Placement.getValue();
            // no raw result: a Refine-only change recomputes fully (FeatureRefine::onlyHaveRefined)
            this->rawShape = TopoShape();
            this->Shape.setValue(TopoShape());
            updateProperties();
            return App::DocumentObject::StdReturn;
        }

        if (base.shapeType(true) <= TopAbs_SOLID && fuse) {
            prism.Tag = -this->getID();

            const bool apart = cuts && boxesApart(prism, base);
            if (apart && booleanOperation == BooleanOperation::Common) {
                // they share nothing: the base as it was, not an empty common (ops#640 H3). No
                // raw result is kept: onlyHaveRefined would otherwise refine the prism into Shape
                // on a Refine-only change (a positive solid), and a full recompute keeps the note
                noteReachesNothing();
                madeUnder = Placement.getValue();
                this->rawShape = TopoShape();
                this->Shape.setValue(base);
                updateProperties();
                return App::DocumentObject::StdReturn;
            }

            // Let's call algorithm computing a fuse operation:
            TopoShape result = makeTopoShape();
            try {
                result.makeElementBoolean(
                    getBooleanMaker(),
                    {base, prism},
                    nullptr,
                    FuzzyTolerance.getValue(),
                    Part::ElementMapPolicy::Propagate,
                    booleanInputCheck(),
                    &booleanInputsValid,
                    Part::BooleanSliverMerge::Feature
                );
            }
            catch (Standard_Failure&) {
                return new App::DocumentObjectExecReturn(
                    QT_TRANSLATE_NOOP("Exception", "Fusion with base feature failed")
                );
            }
            // FreeCAD-CH ops#1275: a refined tool's merged faces can mislead OCCT's cut (a tee's
            // pocket up to first kept a closed void of 4 faces inside the part at radius 400,
            // where Onshape has one shell). A cut that leaves more shells than its base had is
            // made again with the prism as built, and kept when that one adds no shell, removed
            // material, holds no more than the first cut and is valid. Only there: elsewhere the
            // cut with the prism as built ends with fewer edges than Onshape (straight-spline
            // logos, ops#1223 class L), so a cut that builds today is unchanged. A pocket that
            // rightly makes a void (a sketch inside the part) pays the second cut and keeps its
            // first, which the second can't better
            if (cuts && booleanOperation == BooleanOperation::Subtraction && !apart
                && !result.isNull() && !builtPrism.getShape().IsSame(prism.getShape())
                && result.countSubShapes(TopAbs_SHELL) > base.countSubShapes(TopAbs_SHELL)) {
                // the retry shares the feature's time limit (thrown outside the catches below)
                ResultCheck::stopIfPastTheLimit("The cut with the prism as built");
                const char* refused = "it threw";
                try {
                    TopoShape again = makeTopoShape();
                    bool valid = false;
                    again.makeElementBoolean(
                        getBooleanMaker(),
                        {base, builtPrism},
                        nullptr,
                        FuzzyTolerance.getValue(),
                        Part::ElementMapPolicy::Propagate,
                        booleanInputCheck(),
                        &valid,
                        Part::BooleanSliverMerge::Feature
                    );
                    if (again.isNull() || !again.hasSubShape(TopAbs_SOLID)) {
                        refused = "no solid";
                    }
                    else if (again.countSubShapes(TopAbs_SHELL)
                             > base.countSubShapes(TopAbs_SHELL)) {
                        refused = "a new shell too";
                    }
                    else if (volumeOf(base) - volumeOf(again)
                             <= 1e-6 * std::fabs(volumeOf(builtPrism))) {
                        // signed: a cut that grew the part removed nothing either (review r1 F1)
                        refused = "it removed nothing";
                    }
                    else if (volumeOf(again)
                             > volumeOf(result) + 1e-6 * std::fabs(volumeOf(builtPrism))) {
                        // the first cut's broken outer shell reads high (it lacks the void's
                        // faces); the cut that replaces it holds no more
                        refused = "it removed less than the first";
                    }
                    else if (!again.isValid()) {
                        refused = "an invalid shape";
                    }
                    else {
                        refused = nullptr;
                        Base::Console().log(
                            "%s: cut again with the prism as built, no new shell (ops#1275)\n",
                            getFullName().c_str()
                        );
                        result = again;
                        booleanInputsValid = valid;
                    }
                }
                catch (const Standard_Failure&) {
                    // the first cut stays
                }
                catch (const Base::Exception&) {
                    // the first cut stays
                }
                if (refused) {
                    Base::Console().log(
                        "%s: cut again with the prism as built, refused: %s; the first cut stays "
                        "(ops#1275)\n",
                        getFullName().c_str(),
                        refused
                    );
                }
            }
            // FreeCAD-CH ops#1086 (notes/column-elbow-1086-design.md): a plain cylinder whose one
            // fuse checkResult() would refuse, for a shell (OCCT's section of the column through
            // an elbow's torus) or for a part that got smaller (the fuse kept the column alone:
            // the same model moved or mirrored), is fused again in sectors, its seam turned first;
            // the first rung that passes the design's checks is kept. Otherwise the one fuse stays
            // and is refused as before. Only where checkResult() would refuse it, so a feature that
            // builds today never takes the retry. ops#1101: the same where the one fuse is a valid
            // solid that lost part of the column (adding nothing at all, often); then, with no rung
            // kept, the feature fails instead of passing silently
            const auto fuseAgain = [&](const std::vector<TopoShape>& shapes, bool& valid) {
                TopoShape again = makeTopoShape();
                again.makeElementBoolean(
                    getBooleanMaker(),
                    shapes,
                    nullptr,
                    FuzzyTolerance.getValue(),
                    Part::ElementMapPolicy::Propagate,
                    booleanInputCheck(),
                    &valid,
                    Part::BooleanSliverMerge::Feature
                );
                return again;
            };
            // ops#1364: whether the one fuse stands as built (no retry ran on it)
            bool oneFuseStands = false;
            if (booleanOperation == BooleanOperation::Union) {
                const bool firstSolidOnly =
                    singleSolidRuleMode() == SingleSolidRuleMode::Enforced
                    && !StudioList::holding(this);
                int kept = 0;
                const int reason = fuseInSectors(
                    *this,
                    base,
                    prism,
                    startSketch,
                    firstSolidOnly,
                    false,
                    fuseAgain,
                    result,
                    booleanInputsValid,
                    kept
                );
                oneFuseStands = reason == SectorRetry::None;
                if (reason == SectorRetry::Lost && kept == 0) {
                    return new App::DocumentObjectExecReturn(QT_TRANSLATE_NOOP(
                        "Exception",
                        "The geometry kernel's fusion lost part of the added material: "
                        "the feature is not built"
                    ));
                }
            }
            // FreeCAD-CH ops#1168 (notes/pocket-sector-retry-1168.md): a plain cylinder's one cut
            // that removes nothing although material of the base lies inside the tool (OCCT can
            // leave the tool's faces in the body, the volume unchanged: T Connector #26) is cut
            // again in sectors, as the Pad's fuse is; with no rung kept the feature fails, since
            // the "do not intersect" note would be false. A cut that truly misses has no material
            // in the tool and stays as it is
            // a rung kept removed material the tool was seen to hold: no "do not intersect" note
            // (fix review F3)
            bool keptRung = false;
            if (cuts && booleanOperation == BooleanOperation::Subtraction && !apart
                && !result.isNull() && countSolids(base.getShape()) == 1) {
                const SectorLadder ladder = sectorLadder();
                if (ladder.drop) {
                    result = base;  // tests only: the state of a dropped cut
                }
                const std::optional<PlainCylinder> cylinder =
                    ladder.off || !cutRemovedNothing(prism, base, result)
                    ? std::nullopt
                    : plainCylinderTool(prism.getShape(), startSketch.getShape());
                if (cylinder && toolHoldsMaterial(base.getShape(), *cylinder)) {
                    std::size_t kept = 0;
                    for (std::size_t i = 0; i < ladder.rungs.size() && kept == 0; ++i) {
                        // The retry shares the feature's time limit
                        ResultCheck::stopIfPastTheLimit("The cut in sectors");
                        try {
                            std::vector<TopoShape> shapes {base};
                            for (TopoShape& sector :
                                 sectorsOf(*this, prism, *cylinder, ladder.rungs[i])) {
                                shapes.push_back(std::move(sector));
                            }
                            TopoShape again = makeTopoShape();
                            bool valid = false;
                            again.makeElementBoolean(
                                getBooleanMaker(),
                                shapes,
                                nullptr,
                                FuzzyTolerance.getValue(),
                                Part::ElementMapPolicy::Propagate,
                                booleanInputCheck(),
                                &valid,
                                Part::BooleanSliverMerge::Feature
                            );
                            const char* refused = "the switch";
                            if (!ladder.refuse
                                && sectorResultAccepted(
                                    base.getShape(),
                                    again.getShape(),
                                    prism.getShape(),
                                    *cylinder,
                                    true,
                                    &refused
                                )) {
                                result = again;
                                booleanInputsValid = valid;
                                kept = i + 1;
                            }
                            else {
                                Base::Console().log(
                                    "%s: cut in sectors, rung %d refused by %s (ops#1168)\n",
                                    getFullName().c_str(),
                                    static_cast<int>(i + 1),
                                    refused
                                );
                            }
                        }
                        catch (const Standard_Failure&) {
                            // a rung that throws is a refused rung
                        }
                        catch (const Base::Exception&) {
                            // an empty result, a lost tool: a refused rung
                        }
                    }
                    if (kept == 0) {
                        Base::Console().log(
                            "%s: cut in sectors, refused (ops#1168)\n",
                            getFullName().c_str()
                        );
                        return new App::DocumentObjectExecReturn(QT_TRANSLATE_NOOP(
                            "Exception",
                            "The geometry kernel's cut left material inside the tool: the "
                            "feature is not built"
                        ));
                    }
                    keptRung = true;
                    // Counted by Tier F: none on a cut that builds without it
                    Base::Console().log(
                        "%s: cut in sectors, rung %d kept (ops#1168)\n",
                        getFullName().c_str(),
                        static_cast<int>(kept)
                    );
                }
            }
            if (cuts && booleanOperation == BooleanOperation::Common
                && (result.isNull() || !result.hasSubShape(TopAbs_SOLID))) {
                // boxes that overlap with solids that don't: the base as it was (ops#640 H3), no
                // raw result kept (as above)
                noteReachesNothing();
                madeUnder = Placement.getValue();
                this->rawShape = TopoShape();
                this->Shape.setValue(base);
                updateProperties();
                return App::DocumentObject::StdReturn;
            }
            const bool cutMisses = cuts && booleanOperation == BooleanOperation::Subtraction
                && (apart || (!keptRung && cutMissed(prism, base, result)));
            if (cutMisses) {
                // a cut that misses computes its base unchanged: kept as computed, with the note
                noteReachesNothing();
            }
            // we have to get the solids (fuse sometimes creates compounds)
            auto solRes = this->getSolid(result);
            // lets check if the result is a solid
            if (solRes.isNull()) {
                return new App::DocumentObjectExecReturn(
                    QT_TRANSLATE_NOOP("Exception", "Resulting shape is not a solid")
                );
            }

            // store shape before refinement; none for a cut that missed, so that a Refine-only
            // change recomputes fully and keeps the note (DocumentObject::recompute clears it)
            this->rawShape = cutMisses ? TopoShape() : result;
            solRes = refineShapeIfActive(result);
            // FreeCAD-CH ops#1364 (notes/column-elbow-1086-design.md 12): a plain cylinder whose
            // one fuse builds, but whose wall the refine leaves in pieces side by side (a column
            // through a horn elbow on a refined base: 2 wall faces, Onshape 1), is fused again in
            // sectors; a rung is kept only where its refined result is valid with fewer such
            // pieces. Otherwise, and whenever the time limit is near, the one fuse stays as built
            if (oneFuseStands && Refine.getValue()
                && wallInSectors(
                       *this,
                       base,
                       prism,
                       startSketch,
                       fuseAgain,
                       solRes,
                       result,
                       booleanInputsValid
                   ) != 0) {
                this->rawShape = result;
                solRes = refineShapeIfActive(result);
            }

            if (!isSingleSolidRuleSatisfied(solRes.getShape())) {
                return new App::DocumentObjectExecReturn(QT_TRANSLATE_NOOP(
                    "Exception",
                    "Result has multiple solids: enable 'Allow Compound' in the active body."
                ));
            }
            madeUnder = Placement.getValue();
            this->Shape.setValue(getSolid(solRes));
        }
        else if (prism.hasSubShape(TopAbs_SOLID)) {
            if (prism.countSubShapes(TopAbs_SOLID) > 1) {
                prism.makeElementFuse(prism.getSubTopoShapes(TopAbs_SOLID));
            }

            // store shape before refinement
            this->rawShape = prism;
            prism = refineShapeIfActive(prism);
            if (!isSingleSolidRuleSatisfied(prism.getShape())) {
                return new App::DocumentObjectExecReturn(QT_TRANSLATE_NOOP(
                    "Exception",
                    "Result has multiple solids: enable 'Allow Compound' in the active body."
                ));
            }
            prism = getSolid(prism);
            madeUnder = Placement.getValue();
            this->Shape.setValue(prism);
        }
        else {
            // store shape before refinement
            this->rawShape = prism;
            prism = refineShapeIfActive(prism);
            if (!isSingleSolidRuleSatisfied(prism.getShape())) {
                return new App::DocumentObjectExecReturn(QT_TRANSLATE_NOOP(
                    "Exception",
                    "Result has multiple solids: enable 'Allow Compound' in the active body."
                ));
            }
            madeUnder = Placement.getValue();
            this->Shape.setValue(prism);
        }

        // eventually disable some settings that are not valid for the current method
        updateProperties();

        return App::DocumentObject::StdReturn;
    }
    catch (Standard_Failure& e) {
        if (std::string(e.GetMessageString()) == "TopoDS::Face") {
            return new App::DocumentObjectExecReturn(QT_TRANSLATE_NOOP(
                "Exception",
                "Could not create face from sketch.\n"
                "Intersecting sketch entities or multiple faces in a sketch are not allowed."
            ));
        }
        else if (std::string(e.GetMessageString()).empty()) {
            // OCCT's failures often carry no text (StdFail_NotDone): an Invalid feature that
            // says nothing (ops#1039)
            return new App::DocumentObjectExecReturn(QT_TRANSLATE_NOOP(
                "Exception",
                "The extrusion failed in the geometry kernel"
            ));
        }
        else {
            return new App::DocumentObjectExecReturn(e.GetMessageString());
        }
    }
    catch (Base::Exception& e) {
        return new App::DocumentObjectExecReturn(e.what());
    }
}

TopoShape FeatureExtrude::generateSingleExtrusionSide(
    const TopoShape& sketchshape,
    const std::string& method,
    double length,
    double taperAngleDeg,
    App::PropertyLinkSub& upToFacePropHandle,
    App::PropertyLinkSubList& upToShapePropHandle,
    gp_Dir dir,
    double offsetVal,
    bool makeFace,
    const TopoShape& base,
    TopLoc_Location& invObjLoc
)
{
    TopoShape prism = makeTopoShape();

    if ((method == "UpToFirst" || method == "UpToLast") && !ownerRegionRunning
        && runsAsStudioOwner(this)) {
        Base::StateLocker perRegion(ownerRegionRunning);
        return ownerUpToPerRegion(*this, sketchshape, method, dir, invObjLoc, [&](
            const TopoShape& region, const TopoShape& part, double reach, const std::string& which) {
            auto asToday = [&](double taper, double offset) {
                return generateSingleExtrusionSide(
                    region,
                    method,
                    length,
                    taper,
                    upToFacePropHandle,
                    upToShapePropHandle,
                    dir,
                    offset,
                    makeFace,
                    part,
                    invObjLoc
                );
            };
            if (method != "UpToFirst") {
                return asToday(taperAngleDeg, offsetVal);
            }
            // Onshape's up to next (O8h): every point of the region stops at the part's next face
            TopoShape tool = ownerUpToNext(*this, region, part, dir, reach, which);
            if (std::abs(taperAngleDeg) < Precision::Angular()
                && std::abs(offsetVal) < Precision::Confusion()) {
                return tool;
            }
            // A taper or an offset is today's single face: right only when the next faces are
            // one, which the plain tool tells by being the same solid (ops#1167: equal volume is
            // not enough, three steps can match it)
            if (!sameSolid(asToday(0.0, 0.0), tool)) {
                throw Base::ValueError(
                    which + ": a taper or an offset over next faces at different depths is not "
                            "supported yet"
                );
            }
            return asToday(taperAngleDeg, offsetVal);
        });
    }

    // FreeCAD-CH ops#1167 (notes/uptonext-onshape-rule-1167.md 3 (b)): a Body feature's "Up to next"
    // by Onshape's rule, the owner's per region against the base. Today's route goes to the one face
    // on the profile's centre line, and to a plane parallel to the profile as a blind prism whatever
    // the face covers: stepped, divided and passed-through cases build silently wrong there. Today's
    // tool is kept where it is the rule's solid, so its names stay
    if (method == "UpToFirst" && !bodyUpToNextRunning && !runsAsStudioOwner(this)
        && !base.isNull() && base.hasSubShape(TopAbs_SOLID)
        && sketchshape.hasSubShape(TopAbs_FACE)) {
        Base::StateLocker guard(bodyUpToNextRunning);
        auto today = [&](double offset) {
            return generateSingleExtrusionSide(
                sketchshape,
                method,
                length,
                taperAngleDeg,
                upToFacePropHandle,
                upToShapePropHandle,
                dir,
                offset,
                makeFace,
                base,
                invObjLoc
            );
        };
        auto passStop = [] {
            if (Part::KernelBudget::pastDeadline()) {
                throw Base::CADKernelError("Up to next: the feature's time limit has passed");
            }
        };
        // The rule's tool, region by region (its reach as the owner's)
        Bnd_Box all;
        BRepBndLib::Add(sketchshape.getShape(), all);
        BRepBndLib::Add(base.getShape(), all);
        all.SetGap(0.0);
        const double reach = 2.02 * std::sqrt(all.SquareExtent());
        UpToNextRefusal why = UpToNextRefusal::None;
        std::string refused;
        TopoShape rule;
        const int regions = sketchshape.countSubShapes(TopAbs_FACE);
        int index = 0;
        bool fusing = false;
        // ops#1191 (notes/uptonext-multiregion-1191.md 5): with several regions, the built ones
        // and the Mixed ones, each with its region, for the check of today's route
        std::vector<std::pair<TopoShape, TopoShape>> built;
        struct Mixed
        {
            int index;
            TopoShape region;
            MixedPieces pieces;
        };
        std::vector<Mixed> mixedRegions;
        try {
            std::vector<TopoShape> tools;
            std::string joined;
            for (const TopoShape& region : sketchshape.getSubTopoShapes(TopAbs_FACE)) {
                ++index;
                const std::string which = "Up to next: region " + std::to_string(index)
                    + " of the profile";
                MixedPieces pieces;
                why = UpToNextRefusal::None;  // each region's own reading (skeptic 2, 8)
                try {
                    tools.push_back(ownerUpToNext(
                        *this, region, base, dir, reach, which, &why,
                        regions > 1 ? &pieces : nullptr
                    ));
                    built.emplace_back(region, tools.back());
                }
                catch (const Base::ValueError& e) {
                    // ops#1310 (notes/uptonext-contact-inset-1310.md): a region the rule reads
                    // Joined, or open by a line of sight that grazes the side (NothingAhead: the
                    // oracle's R 8 form, RB289), only because its side is tangent to a part
                    // cylinder at a contact builds by the inset route, verified; it is then a
                    // built region like any other. A region that is really open stays open when
                    // inset and keeps its refusal. Additive, several regions, no offset or taper
                    if ((why == UpToNextRefusal::Joined || why == UpToNextRefusal::NothingAhead)
                        && regions > 1
                        && addSubType != FeatureAddSub::Type::Subtractive
                        && std::abs(offsetVal) < Precision::Confusion()
                        && std::abs(taperAngleDeg) < Precision::Angular()) {
                        TopoShape atContact =
                            upToNextAtContact(*this, region, sketchshape, base, dir, reach, which);
                        if (!atContact.isNull()) {
                            tools.push_back(atContact);
                            built.emplace_back(region, tools.back());
                            why = UpToNextRefusal::None;
                            continue;
                        }
                    }
                    if (why == UpToNextRefusal::Mixed && regions > 1) {
                        // the rule's own Mixed refusal (a kernel failure stops below): checked
                        // after the loop, the later regions still tested
                        mixedRegions.push_back({index, region, std::move(pieces)});
                        why = UpToNextRefusal::None;
                        continue;
                    }
                    if (why != UpToNextRefusal::Joined) {
                        throw;
                    }
                    // the later regions are still tested: one that meets nothing ahead fails
                    // the feature (fx1167 4)
                    if (joined.empty()) {
                        joined = e.what();
                    }
                    why = UpToNextRefusal::None;
                }
            }
            if (!joined.empty()) {
                why = UpToNextRefusal::Joined;
                throw Base::ValueError(joined);
            }
            if (!mixedRegions.empty()) {
                tools.clear();  // the check below decides
            }
            else if (tools.size() == 1) {
                rule = tools.front();
            }
            else {
                fusing = true;
                rule = makeTopoShape();
                rule.makeElementFuse(tools, Part::OpCodes::Extrude);
            }
        }
        catch (const Base::Exception& e) {
            passStop();
            refused = e.what();
            rule = TopoShape();
            if (why == UpToNextRefusal::None) {
                why = UpToNextRefusal::Mixed;  // a kernel failure: today's, as a start in both
            }
        }
        catch (const Standard_Failure& e) {
            passStop();
            refused = e.GetMessageString();
            rule = TopoShape();
            why = UpToNextRefusal::Mixed;
        }
        if (why == UpToNextRefusal::NothingAhead) {
            // Onshape's EXTRUDE_UPTO_NEXT_NO_DIVISION (RB29), also where today builds a blind prism
            throw Base::ValueError(refused);
        }
        if (why == UpToNextRefusal::None && !mixedRegions.empty()) {
            // ops#1191 review r2 (notes/uptonext-multiregion-1191.md 5): a region that starts
            // partly inside the part (a rib drawn into a wall, a pocket past a roof's edge) beside
            // others. A single one keeps today's route; here today's tool is kept only where, in
            // each region's sweep, it does to the base what the rule's pieces do: the built
            // regions' tools, and the Mixed region's pieces outside the part (a Pad, which adds
            // nothing inside it) or inside it (a Pocket, which removes nothing in air), each lying
            // over its own start. Otherwise the feature fails, loud
            const bool adds = addSubType != FeatureAddSub::Type::Subtractive;
            auto fails = [&](const Mixed& m, const std::string& reason) {
                return Base::ValueError(
                    "Up to next: region " + std::to_string(m.index)
                    + " of the profile starts partly inside the part and partly outside it, and "
                    + reason + "; in a profile of several regions its end can't be told (ops#1191)"
                );
            };
            const Mixed& first = mixedRegions.front();
            for (const Mixed& m : mixedRegions) {
                if (m.pieces.gapReachesFarEnd) {
                    throw fails(m, "part of it meets nothing ahead");
                }
                if (!(adds ? m.pieces.gapColumnar : m.pieces.materialColumnar)) {
                    throw fails(m, "its sweep runs past its own start");
                }
            }
            if (std::abs(offsetVal) >= Precision::Confusion()) {
                throw Base::ValueError(
                    "Up to next: an offset over a region partly inside the part, in a profile of "
                    "several regions, is not supported yet (ops#1191)"
                );
            }
            TopoShape plain;
            try {
                plain = today(0.0);
            }
            catch (const Base::Exception& e) {
                passStop();
                throw fails(first, std::string("today's route refuses it (") + e.what() + ")");
            }
            catch (const Standard_Failure& e) {
                passStop();
                throw fails(first, std::string("today's route refuses it (") + e.GetMessageString() + ")");
            }
            // what a tool does to the base within one region's sweep: outside the part for a Pad,
            // inside it for a Pocket (raw booleans that leave the base as it is, fx1167 4)
            auto effect = [&](const TopoDS_Shape& tool, const TopoShape& region) -> TopoShape {
                TopoShape sweep = makeTopoShape();
                sweep.makeElementPrism(region, reach * gp_Vec(dir));
                const TopoDS_Shape within = keepingInputs<BRepAlgoAPI_Common>(tool, sweep.getShape());
                if (within.IsNull()) {
                    return {};
                }
                const TopoDS_Shape done = adds
                    ? keepingInputs<BRepAlgoAPI_Cut>(within, base.getShape())
                    : keepingInputs<BRepAlgoAPI_Common>(within, base.getShape());
                return done.IsNull() ? TopoShape() : TopoShape(done);
            };
            auto compound = [](const std::vector<TopoShape>& pieces) {
                BRep_Builder builder;
                TopoDS_Compound all;
                builder.MakeCompound(all);
                for (const TopoShape& piece : pieces) {
                    builder.Add(all, piece.getShape());
                }
                return TopoDS_Shape(all);
            };
            // each region against its own tolerance (skeptic 2, 7: a small region beside a large
            // one); the regions' sweeps hold all of today's tool, so together they judge it whole
            const Mixed* wrong = nullptr;
            try {
                for (const auto& [region, tool] : built) {
                    if (!sameSolid(effect(plain.getShape(), region), effect(tool.getShape(), region))) {
                        wrong = &first;
                        break;
                    }
                }
                for (const Mixed& m : mixedRegions) {
                    if (wrong) {
                        break;
                    }
                    const TopoDS_Shape pieces =
                        compound(adds ? m.pieces.gap : m.pieces.material);
                    if (!sameSolid(effect(plain.getShape(), m.region), effect(pieces, m.region))) {
                        wrong = &m;
                    }
                }
            }
            catch (const Base::Exception&) {
                passStop();
                wrong = &first;
            }
            catch (const Standard_Failure&) {
                passStop();
                wrong = &first;
            }
            if (wrong) {
                throw fails(*wrong, "today's end is not the rule's");
            }
            return plain;
        }
        if (why != UpToNextRefusal::None && regions > 1) {
            // ops#1191 (a team studio's two-region Pad, notes/uptonext-multiregion-1191.md): today's
            // route takes the one face on the whole profile's centre line, for every region at
            // once, and nothing checks it against the regions the rule did build: there it built
            // blind prisms through the part, silently (a Joined region on one run, a refusal of
            // another kind on another). Onshape ends each region on its own; where the rule can't
            // tell one region's end, the feature fails, loud
            const std::string region = "Up to next: region " + std::to_string(index)
                + " of the profile";
            std::string text;
            if (why == UpToNextRefusal::Joined) {
                text = refused.substr(0, refused.find(": part of it meets nothing ahead"))
                    + ": the part closes it only where it touches the sweep's side, or by "
                      "winding round it";
            }
            else if (refused.rfind("Up to next: region ", 0) == 0) {
                text = refused;  // the rule's own refusal names its region
            }
            else if (fusing) {
                text = "Up to next: the regions' tools could not be joined (" + refused + ")";
            }
            else {
                text = region + ": the geometry kernel failed (" + refused + ")";
            }
            throw Base::ValueError(
                text + "; in a profile of several regions its end can't be told (ops#1191)"
            );
        }
        if (why == UpToNextRefusal::Joined) {
            // the rule's pieces can't tell this region's tool (ops#1167, fx1167 4): today's route
            Base::Console().log(
                "%s: %s, yet the part stops every line of sight; today's route (ops#1167)\n",
                getFullName().c_str(),
                refused.c_str()
            );
        }
        const bool offsetGiven = std::abs(offsetVal) >= Precision::Confusion();
        if (rule.isNull()) {
            // refused otherwise (unverified on Onshape): today's result or today's error
            return today(offsetVal);
        }
        TopoShape plain;
        try {
            plain = today(0.0);
        }
        catch (const Base::Exception&) {
            passStop();
            plain = TopoShape();
        }
        catch (const Standard_Failure&) {
            passStop();
            plain = TopoShape();
        }
        const bool same = sameSolid(plain, rule);
        if (!same) {
            // Counted by Tier F: none where today's tool is the rule's
            Base::Console().log(
                "%s: up to next by Onshape's rule, %s (ops#1167)\n",
                getFullName().c_str(),
                plain.isNull() ? "today's route refused" : "today's tool differs"
            );
        }
        if (!offsetGiven) {
            return same ? plain : rule;
        }
        if (!same) {
            throw Base::ValueError(
                "Up to next: an offset over next faces at different depths is not supported yet"
            );
        }
        return today(offsetVal);
    }

    if (method == "UpToFirst" || method == "UpToLast" || method == "UpToFace"
        || method == "UpToShape") {
        // Note: This will return an unlimited planar face if support is a datum plane
        TopoShape supportface = getTopoShapeSupportFace();
        supportface.move(invObjLoc);

        if (!supportface.hasSubShape(TopAbs_WIRE)) {
            supportface = makeTopoShape();
        }

        TopoShape upToShape = makeTopoShape();
        int faceCount = 1;
        // Find a valid shape, face or datum plane to extrude up to
        if (method == "UpToFace") {
            getUpToFaceFromLinkSub(upToShape, upToFacePropHandle);
            upToShape.move(invObjLoc);
            if (reapplyOwn(*this, upToFacePropHandle)) {
                requireOwnOnRunBase(upToShape.getShape());  // ops#963 A: the instance's own, unmoved
            }
            else if (reapplyRun) {
                upToShape = upToShape.makeElementTransform(reapplyRun->toSeed);
            }
        }
        else if (method == "UpToShape") {
            faceCount = getUpToShapeFromLinkSubList(upToShape, upToShapePropHandle);
            upToShape.move(invObjLoc);
            if (reapplyOwn(*this, upToShapePropHandle)) {
                requireOwnOnRunBase(upToShape.getShape());  // ops#963 A: the instance's own, unmoved
            }
            else if (reapplyRun) {
                upToShape = upToShape.makeElementTransform(reapplyRun->toSeed);
            }
            if (faceCount == 0) {
                // No shape selected, use the base
                upToShape = base;
            }
        }

        if (faceCount == 1) {
            getUpToFace(upToShape, base, sketchshape, method, dir);
            // Onshape's sign (FreeCAD-CH P3, the Onshape fact U1; coordinator c720): a positive
            // offset ends short of the face, back towards the profile, a negative one past it
            // (Onshape's "opposite direction"). Up to a face, a shape's face, first and last.
            addOffsetToFace(upToShape, dir, -offsetVal);
        }
        else {
            if (fabs(offsetVal) > Precision::Confusion()) {
                throw Base::RuntimeError("Extrude: Can only offset one face");
            }
            // open the shell by removing the furthest face
            upToShape = makeShellFromUpToShape(upToShape, sketchshape, dir);
        }

        try {
            TopoShape _base = makeTopoShape();
            // An owner's base is its in-scope parts (ops#654 S2): its tool is the prism alone
            if (addSubType != FeatureAddSub::Type::Subtractive && !runsAsStudioOwner(this)) {
                _base = base;  // avoid issue #16690
            }
            // Up to a face picked by the user, Onshape's first crossing of the face's whole
            // surface; up to first or last, the part's face itself (ops#1039, review rv540 1)
            Part::PrismUntilPick picked(
                method == "UpToFace" || (method == "UpToShape" && faceCount == 1)
            );
            prism.makeElementPrismUntil(
                _base,
                sketchshape,
                supportface,
                upToShape,
                dir,
                TopoShape::PrismMode::None,
                true /*CheckUpToFaceLimits.getValue()*/
            );
        }
        catch (Base::RuntimeError&) {
            // The prism up to a freeform face refuses with what is wrong: the profile passes the
            // shape, or meets it first in a jump (ops#353)
            throw;
        }
        catch (Base::Exception&) {
            if (method == "UpToShape" && faceCount > 1) {
                throw Base::RuntimeError(
                    "Extrude: Unable to reach the selected shape, please select faces"
                );
            }
            // Not an empty prism: one side gave a null result, and a side of two was left out
            // with no error (ops#353)
            throw;
        }
    }
    else if (method == "Length" || method == "ThroughAll") {
        using std::numbers::pi;

        Part::ExtrusionParameters params;
        params.taperAngleFwd = Base::toRadians(taperAngleDeg);
        params.innerWireTaper = Part::InnerWireTaper::SameAsOuter;

        if (std::fabs(params.taperAngleFwd) >= Precision::Angular()
            || std::fabs(params.taperAngleRev) >= Precision::Angular()) {
            if (fabs(params.taperAngleFwd) > pi * 0.5 - Precision::Angular()
                || fabs(params.taperAngleRev) > pi * 0.5 - Precision::Angular()) {
                return prism;
            }
            params.dir = dir;
            params.solid = makeFace;
            params.lengthFwd = length;

            std::vector<TopoShape> drafts;
            Part::ExtrusionHelper::makeElementDraft(
                params,
                sketchshape,
                drafts,
                getDocument()->getStringHasher()
            );
            if (drafts.empty()) {
                return prism;
            }
            prism.makeElementCompound(
                drafts,
                nullptr,
                TopoShape::SingleShapeCompoundCreationPolicy::returnShape
            );
        }
        else {
            // Without taper angle we create a prism because its shells are in every case no
            // B-splines and can therefore be use as support for further features like Pads,
            // Lofts etc. B-spline shells can break certain features, see e.g.
            // https://forum.freecad.org/viewtopic.php?p=560785#p560785 It is better not to use
            // BRepFeat_MakePrism here even if we have a support because the resulting shape
            // creates problems with Pocket
            try {
                prism.makeElementPrism(sketchshape, length * gp_Vec(dir));
            }
            catch (Standard_Failure&) {
                throw Base::RuntimeError("FeatureExtrusion: Length: Could not extrude the sketch!");
            }
        }
    }

    return prism;
}

void FeatureExtrude::onDocumentRestored()
{
    Base::StateLocker migrating(migratingDeprecatedProperties);

    // property Type no longer has TwoLengths.
    if (strcmp(Type.getValueAsString(), "?TwoLengths") == 0) {
        Type.setValue("Length");
        Type2.setValue("Length");
        SideType.setValue("Two sides");

        // The old TwoLengths code path (generatePrism) always extruded in +dir:
        //   offset = -L2 * dir  (Reversed=false) or -L * dir (Reversed=true)
        //   extrude = (L+L2) * dir
        // The new "Two sides" code extrudes Side 1 in dir, Side 2 in -dir,
        // with Reversed toggling the sign of dir. To preserve the same OCC
        // topology (face/edge ordering) in V1, we toggle Reversed so the effective
        // extrusion direction matches the old +dir, and swap Length/Length2
        // to keep the correct offset for each side. (V2 builds the prism from
        // side 2's end, the other way, and names its elements by their history,
        // not their order: PR 243 round 4.)
        Reversed.setValue(!Reversed.getValue());
        double origL = Length.getValue();
        double origL2 = Length2.getValue();
        Length.setValue(origL2);
        Length2.setValue(origL);

        App::ObjectIdentifier lengthPath(Length);
        App::ObjectIdentifier length2Path(Length2);

        // Rename Length <-> Length2 in all expressions before swapping which expression lives on
        // which property. This avoids cyclic dependencies and fixes cross-object references.
        std::map<App::ObjectIdentifier, App::ObjectIdentifier> renames;
        renames[lengthPath] = length2Path;
        renames[length2Path] = lengthPath;
        getDocument()->renameObjectIdentifiers(renames);

        auto exprL = getExpression(lengthPath);
        auto exprL2 = getExpression(length2Path);
        if (exprL.expression || exprL2.expression) {
            clearExpression(lengthPath);
            clearExpression(length2Path);
            if (exprL.expression) {
                setExpression(length2Path, exprL.expression);
            }
            if (exprL2.expression) {
                setExpression(lengthPath, exprL2.expression);
            }
        }
    }
    else if (Midplane.getValue()) {
        Midplane.setValue(false);
        SideType.setValue("Symmetric");
    }

    ProfileBased::onDocumentRestored();
    // The restored shape was saved with its placement (ops#522)
    madeUnder = Placement.getValue();
}

bool FeatureExtrude::shapeMadeUnderPlacement() const
{
    return madeUnder && madeUnder->isSame(Placement.getValue(), Precision::Confusion());
}

namespace PartDesign
{

/// ops#963 A: an own reference at a pattern's instance (in the frame of base, the instance's base carried
/// back onto the seed) must lie on that base: a point inside each of its faces (a vertex: the point) on the base. Otherwise the
/// instance's copy of it isn't there (its maker failed at that instance, or comes after it in the
/// pattern's Originals) and the run stops, loudly, rather than run to where it would be
void requireOwnOnBase(const TopoDS_Shape& reference, const TopoDS_Shape& base)
{
    const char* missing = QT_TRANSLATE_NOOP(
        "Exception",
        "its up-to reference is made by the pattern, and the instance's copy of it isn't there"
    );
    if (base.IsNull() || reference.IsNull()) {
        throw Base::ValueError(missing);
    }
    Bnd_Box box;
    BRepBndLib::Add(base, box);
    const double tol = std::max(1e-6, 1e-7 * std::sqrt(box.SquareExtent()));
    std::vector<gp_Pnt> points;
    for (TopExp_Explorer x(reference, TopAbs_FACE); x.More(); x.Next()) {
        const TopoDS_Face& face = TopoDS::Face(x.Current());
        BRepAdaptor_Surface surface(face);
        const double u0 = surface.FirstUParameter();
        const double u1 = surface.LastUParameter();
        const double v0 = surface.FirstVParameter();
        const double v1 = surface.LastVParameter();
        bool found = false;
        // A point classified inside (an annular or L-shaped face doesn't hold its centre)
        for (int i = 1; i < 8 && !found; ++i) {
            for (int j = 1; j < 8 && !found; ++j) {
                const gp_Pnt2d uv(u0 + (u1 - u0) * i / 8, v0 + (v1 - v0) * j / 8);
                BRepClass_FaceClassifier inside(face, uv, Precision::Confusion());
                if (inside.State() == TopAbs_IN) {
                    points.push_back(surface.Value(uv.X(), uv.Y()));
                    found = true;
                }
            }
        }
        if (!found) {
            throw Base::ValueError(missing);
        }
    }
    if (points.empty()) {
        for (TopExp_Explorer x(reference, TopAbs_VERTEX); x.More(); x.Next()) {
            points.push_back(BRep_Tool::Pnt(TopoDS::Vertex(x.Current())));
        }
    }
    // On the base's boundary: a distance to the solid itself is 0 for a point inside it
    BRep_Builder builder;
    TopoDS_Compound faces;
    builder.MakeCompound(faces);
    for (TopExp_Explorer x(base, TopAbs_FACE); x.More(); x.Next()) {
        builder.Add(faces, x.Current());
    }
    for (const gp_Pnt& point : points) {
        BRepExtrema_DistShapeShape distance(BRepBuilderAPI_MakeVertex(point).Vertex(), faces);
        if (!distance.IsDone() || distance.Value() > tol) {
            throw Base::ValueError(missing);
        }
    }
}

/** FreeCAD-CH ops#654 T3: feature's tool re-solved at a pattern's instance (ReapplyRun above), in
 * the feature's own frame; null with why when it can't be made there. Declared where used
 * (FeatureTransformed.cpp) */
PartDesignExport TopoShape reapplyExtrusion(
    FeatureExtrude* feature,
    const gp_Trsf& toSeed,
    const TopoShape& base,
    const std::string& partLabel,
    unsigned own,
    std::string& why
)
{
    ReapplyRun run {toSeed, base, partLabel, TopoShape(), own};
    ReapplyRun* outer = reapplyRun;
    reapplyRun = &run;
    App::DocumentObjectExecReturn* ret = nullptr;
    try {
        if (auto pad = freecad_cast<Pad*>(feature)) {
            ret = pad->execute();
        }
        else if (auto pocket = freecad_cast<Pocket*>(feature)) {
            ret = pocket->execute();
        }
        else {
            why = "it isn't a Pad or a Pocket";
        }
    }
    catch (const Base::Exception& e) {
        why = e.what();
    }
    catch (const Standard_Failure& e) {
        why = e.GetMessageString();
    }
    reapplyRun = outer;
    if (ret) {
        why = ret->Why;
        delete ret;
        return {};
    }
    if (run.tool.isNull() && why.empty()) {
        why = "it made no tool there";
    }
    return why.empty() ? run.tool : TopoShape();
}

}  // namespace PartDesign
