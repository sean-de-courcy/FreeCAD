// SPDX-License-Identifier: LGPL-2.1-or-later

// A copied shape takes its source's display mesh where that is the mesh it would get itself, number
// for number (FreeCAD-CH ops#1303, fix 8). The model: a 20 x 16 x 10 box with a 2 mm fillet on every
// edge, a hole of radius 3 through it, and a solid between two circles of different size (a
// B-spline side) beside it.

#include <gtest/gtest.h>

#include <sstream>
#include <vector>

#include <BRepAlgoAPI_Cut.hxx>
#include <BRepBuilderAPI_MakeEdge.hxx>
#include <BRepBuilderAPI_MakeFace.hxx>
#include <BRepBuilderAPI_MakeWire.hxx>
#include <BRepBuilderAPI_Transform.hxx>
#include <BRepFilletAPI_MakeFillet.hxx>
#include <BRepMesh_IncrementalMesh.hxx>
#include <BRepOffsetAPI_ThruSections.hxx>
#include <BRepPrimAPI_MakeBox.hxx>
#include <BRepPrimAPI_MakeCylinder.hxx>
#include <BRepTools.hxx>
#include <BRep_Builder.hxx>
#include <BRep_Tool.hxx>
#include <BinTools.hxx>
#include <Geom_Curve.hxx>
#include <gp_Ax1.hxx>
#include <gp_Ax2.hxx>
#include <gp_Circ.hxx>
#include <IMeshTools_Parameters.hxx>
#include <Poly_PolygonOnTriangulation.hxx>
#include <Poly_Triangulation.hxx>
#include <TopExp.hxx>
#include <TopExp_Explorer.hxx>
#include <TopoDS.hxx>
#include <TopoDS_Compound.hxx>
#include <TopoDS_Edge.hxx>
#include <TopoDS_Face.hxx>
#include <TopoDS_Iterator.hxx>
#include <TopTools_IndexedMapOfShape.hxx>

#include <Mod/Part/App/MeshCopy.h>

// NOLINTBEGIN(readability-magic-numbers,cppcoreguidelines-avoid-magic-numbers)

namespace
{

constexpr double deflection = 0.05;
constexpr double angle = 0.3;

/// As ViewProviderPartExt::setupCoinGeometry meshes
void meshRest(const TopoDS_Shape& shape, double linear = deflection)
{
    IMeshTools_Parameters parameters;
    parameters.Deflection = linear;
    parameters.Relative = Standard_False;
    parameters.Angle = angle;
    parameters.InParallel = Standard_True;
    parameters.AllowQualityDecrease = Standard_True;
    BRepMesh_IncrementalMesh(shape, parameters);
}

void mesh(const TopoDS_Shape& shape, double linear = deflection)
{
    BRepTools::Clean(shape, Standard_True);
    meshRest(shape, linear);
}

TopoDS_Shape model()
{
    const TopoDS_Shape box = BRepPrimAPI_MakeBox(20, 16, 10).Shape();
    BRepFilletAPI_MakeFillet fillet(box);
    TopTools_IndexedMapOfShape edges;
    TopExp::MapShapes(box, TopAbs_EDGE, edges);
    for (int i = 1; i <= edges.Extent(); ++i) {
        fillet.Add(2.0, TopoDS::Edge(edges(i)));
    }
    const TopoDS_Shape hole
        = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(10, 8, -1), gp::DZ()), 3, 12).Shape();
    BRepOffsetAPI_ThruSections loft(Standard_True);
    for (const auto& [radius, height] : {std::pair(5.0, 0.0), std::pair(3.0, 4.0), std::pair(6.0, 9.0)}) {
        const gp_Circ circle(gp_Ax2(gp_Pnt(40, 0, height), gp::DZ()), radius);
        loft.AddWire(BRepBuilderAPI_MakeWire(BRepBuilderAPI_MakeEdge(circle).Edge()).Wire());
    }
    TopoDS_Compound both;
    BRep_Builder builder;
    builder.MakeCompound(both);
    builder.Add(both, BRepAlgoAPI_Cut(fillet.Shape(), hole).Shape());
    builder.Add(both, loft.Shape());
    return both;
}

/// As a Body copies its Tip's shape
TopoDS_Shape copyOf(const TopoDS_Shape& shape)
{
    return BRepBuilderAPI_Transform(shape, gp_Trsf(), Standard_True).Shape();
}

/// Every number of the mesh, as the display and the shape's box read it
std::vector<double> numbers(const TopoDS_Shape& shape)
{
    std::vector<double> all;
    TopTools_IndexedMapOfShape faces;
    TopExp::MapShapes(shape, TopAbs_FACE, faces);
    for (int i = 1; i <= faces.Extent(); ++i) {
        const TopoDS_Face face = TopoDS::Face(faces(i));
        TopLoc_Location location;
        const Handle(Poly_Triangulation) mesh = BRep_Tool::Triangulation(face, location);
        if (mesh.IsNull()) {
            all.push_back(-1);
            continue;
        }
        all.push_back(mesh->Deflection());
        for (int n = 1; n <= mesh->NbNodes(); ++n) {
            const gp_Pnt node = mesh->Node(n);
            all.insert(all.end(), {node.X(), node.Y(), node.Z()});
        }
        for (int t = 1; t <= mesh->NbTriangles(); ++t) {
            int a = 0, b = 0, c = 0;
            mesh->Triangle(t).Get(a, b, c);
            all.insert(all.end(), {double(a), double(b), double(c)});
        }
        for (TopExp_Explorer xp(face, TopAbs_EDGE); xp.More(); xp.Next()) {
            const Handle(Poly_PolygonOnTriangulation) polygon
                = BRep_Tool::PolygonOnTriangulation(TopoDS::Edge(xp.Current()), mesh, location);
            if (polygon.IsNull()) {
                all.push_back(-2);
                continue;
            }
            for (int n = 1; n <= polygon->NbNodes(); ++n) {
                all.push_back(polygon->Node(n));
            }
        }
    }
    return all;
}

/// As a file gives it back: read alone, so its locations are its own
TopoDS_Shape reopened(const TopoDS_Shape& shape)
{
    std::stringstream file(std::ios::in | std::ios::out | std::ios::binary);
    BinTools::Write(shape, file);
    TopoDS_Shape read;
    BinTools::Read(read, file);
    return read;
}

/// A place that moves nothing, yet is one: a Body's Shape has them where its Tip's has none
TopLoc_Location idlePlace()
{
    gp_Trsf move;
    move.SetValues(1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0);
    return TopLoc_Location(move);
}

gp_Trsf turned()
{
    gp_Trsf move;
    move.SetRotation(gp_Ax1(gp_Pnt(1, 2, 3), gp_Dir(1, 1, 1)), 0.7);
    return move;
}

int countFaces(const TopoDS_Shape& shape)
{
    TopTools_IndexedMapOfShape faces;
    TopExp::MapShapes(shape, TopAbs_FACE, faces);
    return faces.Extent();
}

}  // namespace

TEST(MeshCopyTest, copyGetsTheMeshItWouldGetItself)
{
    const TopoDS_Shape source = model();
    const TopoDS_Shape copy = copyOf(source);
    mesh(copy);
    const auto own = numbers(copy);
    ASSERT_GT(own.size(), 1000U);
    BRepTools::Clean(copy, Standard_True);
    mesh(source);

    const Part::MeshCopy result = Part::copyMesh(source, copy);

    EXPECT_TRUE(result.complete);
    EXPECT_EQ(result.faces, countFaces(source));
    EXPECT_EQ(numbers(copy), own);
    // It is the copy's own: the source cleaned, the copy keeps it
    BRepTools::Clean(source, Standard_True);
    EXPECT_EQ(numbers(copy), own);
}

TEST(MeshCopyTest, otherFacesAreMeshedAsWithoutTheCopies)
{
    // One edge after the other isn't equal, by a hair in its tolerance: its faces are meshed, the
    // others copied, and the whole is what meshing all of it gives
    const TopoDS_Shape source = model();
    mesh(source);
    TopTools_IndexedMapOfShape edges;
    TopExp::MapShapes(source, TopAbs_EDGE, edges);
    const int faces = countFaces(source);
    for (int i = 1; i <= edges.Extent(); ++i) {
        const TopoDS_Shape copy = copyOf(source);
        TopTools_IndexedMapOfShape copied;
        TopExp::MapShapes(copy, TopAbs_EDGE, copied);
        const TopoDS_Edge edge = TopoDS::Edge(copied(i));
        BRep_Builder().UpdateEdge(edge, BRep_Tool::Tolerance(edge) * (1 + 1e-12));
        mesh(copy);
        const auto own = numbers(copy);
        BRepTools::Clean(copy, Standard_True);

        const Part::MeshCopy result = Part::copyMesh(source, copy);
        EXPECT_FALSE(result.complete) << "edge " << i;
        EXPECT_LT(result.faces, faces) << "edge " << i;
        EXPECT_GE(result.faces, faces - 2) << "edge " << i;
        meshRest(copy);
        EXPECT_EQ(numbers(copy), own) << "edge " << i;
    }
}

TEST(MeshCopyTest, theDisplaysNormalsStayBehind)
{
    // The display puts normals into the mesh it has drawn, before the other shape asks for a copy
    const TopoDS_Shape source = model();
    const TopoDS_Shape copy = copyOf(source);
    mesh(copy);
    const auto own = numbers(copy);
    BRepTools::Clean(copy, Standard_True);
    mesh(source);
    for (TopExp_Explorer xp(source, TopAbs_FACE); xp.More(); xp.Next()) {
        TopLoc_Location location;
        BRep_Tool::Triangulation(TopoDS::Face(xp.Current()), location)->AddNormals();
    }

    const Part::MeshCopy result = Part::copyMesh(source, copy);

    EXPECT_TRUE(result.complete);
    EXPECT_EQ(result.faces, countFaces(source));
    EXPECT_EQ(numbers(copy), own);
    for (TopExp_Explorer xp(copy, TopAbs_FACE); xp.More(); xp.Next()) {
        TopLoc_Location location;
        EXPECT_FALSE(BRep_Tool::Triangulation(TopoDS::Face(xp.Current()), location)->HasNormals());
    }
}

TEST(MeshCopyTest, edgesWithAPlaceOfTheirOwnAreFoundAfterAnOpen)
{
    // A disc whose edge has a location; its copy and itself are read from two streams, so their
    // locations are equal in number and not in identity
    const TopoDS_Edge circle = BRepBuilderAPI_MakeEdge(gp_Circ(gp_Ax2(gp::Origin(), gp::DZ()), 5));
    gp_Trsf move;
    move.SetTranslation(gp_Vec(7, 0, 0));
    const TopoDS_Shape placed = circle.Moved(TopLoc_Location(move));
    const TopoDS_Shape disc
        = BRepBuilderAPI_MakeFace(BRepBuilderAPI_MakeWire(TopoDS::Edge(placed)).Wire()).Shape();
    const TopoDS_Shape source = reopened(disc);
    const TopoDS_Shape copy = reopened(disc);
    TopExp_Explorer edge(copy, TopAbs_EDGE);
    ASSERT_FALSE(edge.Current().Location().IsIdentity());
    mesh(copy);
    const auto own = numbers(copy);
    ASSERT_GT(own.size(), 20U);
    BRepTools::Clean(copy, Standard_True);
    mesh(source);

    const Part::MeshCopy result = Part::copyMesh(source, copy);

    EXPECT_TRUE(result.complete);
    EXPECT_EQ(result.faces, 1);
    EXPECT_EQ(numbers(copy), own);
}

TEST(MeshCopyTest, aPlaceThatMovesNothingIsNone)
{
    ASSERT_FALSE(idlePlace().IsIdentity());
    const TopoDS_Shape source = model();
    TopoDS_Compound copy;
    BRep_Builder builder;
    builder.MakeCompound(copy);
    const TopoDS_Shape copied = copyOf(source);
    for (TopoDS_Iterator it(copied); it.More(); it.Next()) {
        builder.Add(copy, it.Value().Moved(idlePlace()));
    }
    mesh(copy);
    const auto own = numbers(copy);
    BRepTools::Clean(copy, Standard_True);
    mesh(source);
    const Part::MeshCopy result = Part::copyMesh(source, copy);
    EXPECT_TRUE(result.complete);
    EXPECT_EQ(result.faces, countFaces(source));
    EXPECT_EQ(numbers(copy), own);

    // on an edge in its face, and on one side only
    const TopoDS_Edge circle = BRepBuilderAPI_MakeEdge(gp_Circ(gp_Ax2(gp::Origin(), gp::DZ()), 5));
    const auto disc = [](const TopoDS_Shape& edge) {
        return BRepBuilderAPI_MakeFace(BRepBuilderAPI_MakeWire(TopoDS::Edge(edge)).Wire()).Shape();
    };
    const TopoDS_Shape plain = reopened(disc(circle));
    const TopoDS_Shape idle = reopened(disc(circle.Moved(idlePlace())));
    ASSERT_FALSE(TopExp_Explorer(idle, TopAbs_EDGE).Current().Location().IsIdentity());
    mesh(idle);
    const auto idleOwn = numbers(idle);
    BRepTools::Clean(idle, Standard_True);
    mesh(plain);
    EXPECT_TRUE(Part::copyMesh(plain, idle).complete);
    EXPECT_EQ(numbers(idle), idleOwn);
}

TEST(MeshCopyTest, aPlacedShapeIsCopiedWholeOrNotAtAll)
{
    const TopLoc_Location place(turned());
    const TopoDS_Shape bare = model();
    const TopoDS_Shape source = reopened(bare.Moved(place));
    const TopoDS_Shape copy = reopened(bare.Moved(place));
    mesh(copy);
    const auto own = numbers(copy);
    BRepTools::Clean(copy, Standard_True);
    mesh(source);
    EXPECT_TRUE(Part::copyMesh(source, copy).complete);
    EXPECT_EQ(numbers(copy), own);

    const TopoDS_Shape other = reopened(bare.Moved(place));
    TopExp_Explorer xp(other, TopAbs_EDGE);
    const TopoDS_Edge edge = TopoDS::Edge(xp.Current());
    BRep_Builder().UpdateEdge(edge, BRep_Tool::Tolerance(edge) * (1 + 1e-12));
    mesh(other);
    const auto otherOwn = numbers(other);
    BRepTools::Clean(other, Standard_True);
    const Part::MeshCopy result = Part::copyMesh(source, other);
    EXPECT_FALSE(result.complete);
    EXPECT_EQ(result.faces, 0);
    TopLoc_Location location;
    for (TopExp_Explorer face(other, TopAbs_FACE); face.More(); face.Next()) {
        EXPECT_TRUE(BRep_Tool::Triangulation(TopoDS::Face(face.Current()), location).IsNull());
    }
    meshRest(other);
    EXPECT_EQ(numbers(other), otherOwn);
}

TEST(MeshCopyTest, anEdgeAloneIsCopiedAndWatched)
{
    const TopoDS_Edge source = BRepBuilderAPI_MakeEdge(gp_Circ(gp_Ax2(gp::Origin(), gp::DZ()), 5));
    const TopoDS_Shape copy = copyOf(source);
    TopLoc_Location location;
    // Nothing to copy yet
    EXPECT_FALSE(Part::copyMesh(source, copy).complete);
    mesh(source);
    ASSERT_FALSE(BRep_Tool::Polygon3D(source, location).IsNull());
    Part::MeshRecord record;
    record.take(source, deflection, angle, 0);
    EXPECT_TRUE(record.holds(deflection, angle));
    EXPECT_TRUE(Part::copyMesh(source, copy).complete);
    EXPECT_EQ(
        BRep_Tool::Polygon3D(TopoDS::Edge(copy), location)->NbNodes(),
        BRep_Tool::Polygon3D(source, location)->NbNodes()
    );
    mesh(source, deflection / 50);
    EXPECT_FALSE(record.holds(deflection, angle));
}

TEST(MeshCopyTest, anotherSolidOrPlaceGetsNothing)
{
    const TopoDS_Shape source = model();
    mesh(source);
    const TopoDS_Shape box = BRepPrimAPI_MakeBox(20, 16, 10).Shape();
    EXPECT_EQ(Part::copyMesh(source, box).faces, 0);

    gp_Trsf move;
    move.SetTranslation(gp_Vec(1, 0, 0));
    const TopoDS_Shape placed = copyOf(source).Moved(TopLoc_Location(move));
    EXPECT_EQ(Part::copyMesh(source, placed).faces, 0);
    EXPECT_EQ(Part::copyMesh(source, source).faces, 0);

    // The same build, another size: only what is equal, here the box's faces on the corner's
    // planes have another outline, so none
    const TopoDS_Shape first = BRepPrimAPI_MakeBox(10, 10, 10).Shape();
    const TopoDS_Shape second = BRepPrimAPI_MakeBox(11, 12, 13).Shape();
    mesh(first);
    EXPECT_EQ(Part::copyMesh(first, second).faces, 0);
}

TEST(MeshCopyTest, recordKnowsWhetherTheMeshIsStillIts)
{
    const TopoDS_Shape shape = model();
    Part::MeshRecord record;
    EXPECT_FALSE(record.holds(deflection, angle));
    mesh(shape);
    record.take(shape, deflection, angle, 0);
    EXPECT_TRUE(record.holds(deflection, angle));
    EXPECT_FALSE(record.holds(deflection * 2, angle));
    EXPECT_FALSE(record.holds(deflection, angle * 2));
    // Meshed finer by another reader of the shape
    mesh(shape, deflection / 4);
    EXPECT_FALSE(record.holds(deflection, angle));
    BRepTools::Clean(shape, Standard_True);
    EXPECT_FALSE(record.holds(deflection, angle));
}

// NOLINTEND(readability-magic-numbers,cppcoreguidelines-avoid-magic-numbers)
