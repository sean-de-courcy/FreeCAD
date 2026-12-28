// SPDX-License-Identifier: LGPL-2.1-or-later

#include <algorithm>
#include <cstdint>
#include <cstring>
#include <ostream>
#include <streambuf>
#include <unordered_map>
#include <unordered_set>
#include <utility>

#include <BinTools_Curve2dSet.hxx>
#include <BinTools_CurveSet.hxx>
#include <BinTools_OStream.hxx>
#include <BinTools_SurfaceSet.hxx>
#include <BRep_Builder.hxx>
#include <BRep_CurveRepresentation.hxx>
#include <BRep_PointRepresentation.hxx>
#include <BRep_TEdge.hxx>
#include <BRep_TFace.hxx>
#include <BRep_Tool.hxx>
#include <BRepTools.hxx>
#include <BRep_TVertex.hxx>
#include <Geom2d_Curve.hxx>
#include <Geom2d_TrimmedCurve.hxx>
#include <Geom_Curve.hxx>
#include <Geom_Surface.hxx>
#include <gp_Trsf.hxx>
#include <Poly_Polygon3D.hxx>
#include <Poly_PolygonOnTriangulation.hxx>
#include <Poly_TriangulationParameters.hxx>
#include <Standard_Failure.hxx>
#include <TopExp.hxx>
#include <TopExp_Explorer.hxx>
#include <TopLoc_Location.hxx>
#include <TopoDS.hxx>
#include <TopoDS_Edge.hxx>
#include <TopoDS_Face.hxx>
#include <TopoDS_Iterator.hxx>
#include <TopoDS_Vertex.hxx>
#include <TopTools_IndexedMapOfShape.hxx>

#include "MeshCopy.h"

using namespace Part;

namespace
{

/// Collects what OCCT's binary writers write, with every -0.0 as 0.0: a copied shape has 0 where
/// its source has -0 (a direction times a unit matrix)
class NumberSink: public std::streambuf
{
public:
    std::vector<char> data;

protected:
    std::streamsize xsputn(const char* text, std::streamsize count) override
    {
        const auto size = static_cast<std::size_t>(count);
        const std::size_t start = data.size();
        data.insert(data.end(), text, text + size);
        // The writers put one or more doubles at a time; anything else has another length
        if (size % sizeof(double) == 0) {
            constexpr std::uint64_t minusZero = std::uint64_t(1) << 63U;
            for (std::size_t at = start; at < data.size(); at += sizeof(double)) {
                std::uint64_t bits = 0;
                std::memcpy(&bits, &data[at], sizeof(bits));
                if (bits == minusZero) {
                    std::memset(&data[at], 0, sizeof(bits));
                }
            }
        }
        return count;
    }

    int_type overflow(int_type value) override
    {
        if (!traits_type::eq_int_type(value, traits_type::eof())) {
            data.push_back(traits_type::to_char_type(value));
        }
        return traits_type::not_eof(value);
    }
};

bool sameLocation(const TopLoc_Location& first, const TopLoc_Location& second)
{
    if (first.IsIdentity() || second.IsIdentity()) {
        return first.IsIdentity() == second.IsIdentity();
    }
    const gp_Trsf& one = first.Transformation();
    const gp_Trsf& two = second.Transformation();
    if (one.Form() != two.Form() || one.ScaleFactor() != two.ScaleFactor()) {
        return false;
    }
    for (int row = 1; row <= 3; ++row) {
        for (int column = 1; column <= 4; ++column) {
            if (one.Value(row, column) != two.Value(row, column)) {
                return false;
            }
        }
    }
    return true;
}

Handle(Geom2d_Curve) untrimmed(Handle(Geom2d_Curve) curve)
{
    for (auto trimmed = Handle(Geom2d_TrimmedCurve)::DownCast(curve); !trimmed.IsNull();
         trimmed = Handle(Geom2d_TrimmedCurve)::DownCast(curve)) {
        curve = trimmed->BasisCurve();
    }
    return curve;
}

/// Two shapes walked side by side
class Twins
{
public:
    /// Both are built alike; notes the pairs, and which vertices and edges are equal
    bool walk(const TopoDS_Shape& from, const TopoDS_Shape& to)
    {
        if (from.IsNull() || to.IsNull() || from.ShapeType() != to.ShapeType()
            || from.Orientation() != to.Orientation()
            || !sameLocation(from.Location(), to.Location())) {
            return false;
        }
        const void* one = from.TShape().get();
        const void* two = to.TShape().get();
        const auto [entry, isNew] = pairs.try_emplace(one, two);
        if (!isNew) {
            return entry->second == two;
        }
        if (!taken.insert(two).second) {
            return false;
        }
        TopoDS_Iterator fromPart(from, Standard_False, Standard_False);
        TopoDS_Iterator toPart(to, Standard_False, Standard_False);
        for (; fromPart.More() && toPart.More(); fromPart.Next(), toPart.Next()) {
            if (!walk(fromPart.Value(), toPart.Value())) {
                return false;
            }
        }
        if (fromPart.More() || toPart.More()) {
            return false;
        }
        const TopoDS_Shape bareFrom = from.Located(TopLoc_Location());
        const TopoDS_Shape bareTo = to.Located(TopLoc_Location());
        if (from.ShapeType() == TopAbs_VERTEX) {
            if (sameVertex(TopoDS::Vertex(bareFrom), TopoDS::Vertex(bareTo))) {
                equal.insert(one);
            }
        }
        else if (from.ShapeType() == TopAbs_EDGE) {
            edges.emplace_back(TopoDS::Edge(bareFrom), TopoDS::Edge(bareTo));
            if (sameEdge(edges.back().first, edges.back().second)) {
                equal.insert(one);
            }
        }
        else if (from.ShapeType() == TopAbs_FACE) {
            faces.emplace_back(TopoDS::Face(bareFrom), TopoDS::Face(bareTo));
        }
        return true;
    }

    MeshCopy copy()
    {
        MeshCopy result;
        result.complete = true;
        BRep_Builder builder;
        std::unordered_map<const void*, Handle(Poly_Triangulation)> copies;
        std::unordered_set<const void*> inFaces;
        for (const auto& [from, to] : faces) {
            for (TopExp_Explorer xp(from, TopAbs_EDGE); xp.More(); xp.Next()) {
                inFaces.insert(xp.Current().TShape().get());
            }
            TopLoc_Location location;
            const Handle(Poly_Triangulation) mesh = BRep_Tool::Triangulation(from, location);
            // No mesh: the mesher failed there, and tries again. Normals would be drawn
            if (mesh.IsNull() || mesh->HasNormals() || !sameFace(from, to)) {
                result.complete = false;
                continue;
            }
            Handle(Poly_Triangulation) made = mesh->Copy();
            made->Parameters(mesh->Parameters());
            builder.UpdateFace(to, made);
            copies.emplace(mesh.get(), made);
            ++result.faces;
        }
        for (const auto& [from, to] : edges) {
            const auto* edge = static_cast<const BRep_TEdge*>(from.TShape().get());
            const bool isFree = inFaces.count(edge) == 0;
            if (isFree && equal.count(edge) == 0) {
                result.complete = false;
            }
            for (const Handle(BRep_CurveRepresentation) & item : edge->Curves()) {
                if (item->IsPolygon3D()) {
                    if (isFree && equal.count(edge) != 0 && !item->Polygon3D().IsNull()) {
                        builder.UpdateEdge(to, item->Polygon3D()->Copy(), item->Location());
                    }
                }
                else if (item->IsPolygonOnTriangulation()) {
                    const auto made = copies.find(item->Triangulation().get());
                    if (made == copies.end()) {
                        continue;
                    }
                    const Handle(Poly_PolygonOnTriangulation) polygon
                        = item->PolygonOnTriangulation()->Copy();
                    if (item->IsPolygonOnClosedTriangulation()) {
                        builder.UpdateEdge(
                            to,
                            polygon,
                            item->PolygonOnTriangulation2()->Copy(),
                            made->second,
                            item->Location()
                        );
                    }
                    else {
                        builder.UpdateEdge(to, polygon, made->second, item->Location());
                    }
                }
            }
        }
        return result;
    }

private:
    template<typename Write>
    bool sameNumbers(const Write& write)
    {
        bool written = true;
        for (NumberSink* sink : {&fromSink, &toSink}) {
            sink->data.clear();
            std::ostream text(sink);
            BinTools_OStream stream(text);
            write(stream, sink == &fromSink);
            written = written && text.good() && !sink->data.empty();
        }
        return written && fromSink.data == toSink.data;
    }

    bool sameCurve(const Handle(Geom_Curve) & from, const Handle(Geom_Curve) & to)
    {
        if (from.IsNull() || to.IsNull() || from == to) {
            return from == to;
        }
        return sameNumbers(
            [&](BinTools_OStream& stream, bool first) {
                BinTools_CurveSet::WriteCurve(first ? from : to, stream);
            }
        );
    }

    bool sameCurve(const Handle(Geom2d_Curve) & from, const Handle(Geom2d_Curve) & to)
    {
        if (from.IsNull() || to.IsNull() || from == to) {
            return from == to;
        }
        const Handle(Geom2d_Curve) bareFrom = untrimmed(from);
        const Handle(Geom2d_Curve) bareTo = untrimmed(to);
        return sameNumbers(
            [&](BinTools_OStream& stream, bool first) {
                BinTools_Curve2dSet::WriteCurve2d(first ? bareFrom : bareTo, stream);
            }
        );
    }

    bool sameSurface(const Handle(Geom_Surface) & from, const Handle(Geom_Surface) & to)
    {
        if (from.IsNull() || to.IsNull() || from == to) {
            return !from.IsNull() && from == to;
        }
        return sameNumbers(
            [&](BinTools_OStream& stream, bool first) {
                BinTools_SurfaceSet::WriteSurface(first ? from : to, stream);
            }
        );
    }

    static bool sameVertex(const TopoDS_Vertex& from, const TopoDS_Vertex& to)
    {
        const gp_Pnt first = BRep_Tool::Pnt(from);
        const gp_Pnt second = BRep_Tool::Pnt(to);
        if (first.X() != second.X() || first.Y() != second.Y() || first.Z() != second.Z()
            || BRep_Tool::Tolerance(from) != BRep_Tool::Tolerance(to)) {
            return false;
        }
        // Points on curves and surfaces: a vertex inside an edge has its parameter there
        const auto& onePoints = static_cast<const BRep_TVertex*>(from.TShape().get())->Points();
        const auto& twoPoints = static_cast<const BRep_TVertex*>(to.TShape().get())->Points();
        return std::equal(
            onePoints.begin(),
            onePoints.end(),
            twoPoints.begin(),
            twoPoints.end(),
            [](const auto& one, const auto& two) {
                return one->DynamicType() == two->DynamicType()
                    && one->Parameter() == two->Parameter();
            }
        );
    }

    /// The edge itself; its curves on a face are the face's (sameFace())
    bool sameEdge(const TopoDS_Edge& from, const TopoDS_Edge& to)
    {
        for (TopoDS_Iterator it(from); it.More(); it.Next()) {
            if (equal.count(it.Value().TShape().get()) == 0) {
                return false;
            }
        }
        if (BRep_Tool::Tolerance(from) != BRep_Tool::Tolerance(to)
            || BRep_Tool::SameParameter(from) != BRep_Tool::SameParameter(to)
            || BRep_Tool::SameRange(from) != BRep_Tool::SameRange(to)
            || BRep_Tool::Degenerated(from) != BRep_Tool::Degenerated(to)) {
            return false;
        }
        TopLoc_Location fromPlace, toPlace;
        double fromFirst = 0, fromLast = 0, toFirst = 0, toLast = 0;
        const Handle(Geom_Curve) one = BRep_Tool::Curve(from, fromPlace, fromFirst, fromLast);
        const Handle(Geom_Curve) two = BRep_Tool::Curve(to, toPlace, toFirst, toLast);
        return fromFirst == toFirst && fromLast == toLast && sameLocation(fromPlace, toPlace)
            && sameCurve(one, two);
    }

    bool sameFace(const TopoDS_Face& from, const TopoDS_Face& to)
    {
        const auto* one = static_cast<const BRep_TFace*>(from.TShape().get());
        const auto* two = static_cast<const BRep_TFace*>(to.TShape().get());
        // BRep_Tool's tolerance, which has a least value: a copy can store another one below it
        if (BRep_Tool::Tolerance(from) != BRep_Tool::Tolerance(to)
            || one->NaturalRestriction() != two->NaturalRestriction()
            || !sameLocation(one->Location(), two->Location())) {
            return false;
        }
        TopExp_Explorer fromEdge(from, TopAbs_EDGE);
        TopExp_Explorer toEdge(to, TopAbs_EDGE);
        for (; fromEdge.More() && toEdge.More(); fromEdge.Next(), toEdge.Next()) {
            if (equal.count(fromEdge.Current().TShape().get()) == 0) {
                return false;
            }
            double fromFirst = 0, fromLast = 0, toFirst = 0, toLast = 0;
            // On a plane it may be stored in one and computed from the edge's curve in the other
            const Handle(Geom2d_Curve) fromCurve = BRep_Tool::CurveOnSurface(
                TopoDS::Edge(fromEdge.Current()), from, fromFirst, fromLast
            );
            const Handle(Geom2d_Curve) toCurve = BRep_Tool::CurveOnSurface(
                TopoDS::Edge(toEdge.Current()), to, toFirst, toLast
            );
            if (fromFirst != toFirst || fromLast != toLast || !sameCurve(fromCurve, toCurve)) {
                return false;
            }
        }
        // The vertices in the face itself, not in an edge
        for (TopoDS_Iterator it(from); it.More(); it.Next()) {
            if (it.Value().ShapeType() == TopAbs_VERTEX
                && equal.count(it.Value().TShape().get()) == 0) {
                return false;
            }
        }
        return !fromEdge.More() && !toEdge.More() && sameSurface(one->Surface(), two->Surface());
    }

    std::unordered_map<const void*, const void*> pairs;
    std::unordered_set<const void*> taken;
    /// The vertices and edges of `from` whose counterpart is equal
    std::unordered_set<const void*> equal;
    std::vector<std::pair<TopoDS_Edge, TopoDS_Edge>> edges;
    std::vector<std::pair<TopoDS_Face, TopoDS_Face>> faces;
    NumberSink fromSink;
    NumberSink toSink;
};

std::vector<Handle(Poly_Triangulation)> meshesOf(const TopoDS_Shape& shape)
{
    std::vector<Handle(Poly_Triangulation)> meshes;
    TopTools_IndexedMapOfShape faces;
    TopExp::MapShapes(shape, TopAbs_FACE, faces);
    meshes.reserve(faces.Extent());
    for (int i = 1; i <= faces.Extent(); ++i) {
        TopLoc_Location location;
        meshes.push_back(BRep_Tool::Triangulation(TopoDS::Face(faces(i)), location));
    }
    return meshes;
}

}  // namespace

void MeshRecord::take(const TopoDS_Shape& meshed, double deflectionUsed, double angleUsed, int copied)
{
    shape = meshed;
    deflection = deflectionUsed;
    angle = angleUsed;
    meshes = meshesOf(meshed);
    copiedFaces = copied;
}

bool MeshRecord::holds(double deflectionWanted, double angleWanted) const
{
    return !shape.IsNull() && deflection == deflectionWanted && angle == angleWanted
        && meshes == meshesOf(shape);
}

MeshCopy Part::copyMesh(const TopoDS_Shape& from, const TopoDS_Shape& to)
{
    if (from.IsNull() || to.IsNull() || from.IsPartner(to)) {
        return {};
    }
    try {
        Twins twins;
        return twins.walk(from, to) ? twins.copy() : MeshCopy {};
    }
    catch (const Standard_Failure&) {
        // A curve or surface the writer doesn't know: the mesher does it all
        BRepTools::Clean(to, Standard_True);
        return {};
    }
}
