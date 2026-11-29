// SPDX-License-Identifier: LGPL-2.1-or-later

#include <gtest/gtest.h>
#include <Mod/Part/App/TopoShape.h>
#include <Mod/Part/App/TopoShapeCache.h>

#include <src/App/InitApplication.h>
#include <gp_Quaternion.hxx>
#include <TopoDS_TVertex.hxx>
#include <BRep_TVertex.hxx>
#include <BRepBuilderAPI_MakeEdge.hxx>
#include <BRepAlgoAPI_Fuse.hxx>
#include <BRepPrimAPI_MakeBox.hxx>
#include <TopoDS_Edge.hxx>
#include <TopExp_Explorer.hxx>
#include <Mod/Part/App/TopoShapeOpCode.h>
#include "PartTestHelpers.h"

// NOLINTBEGIN(readability-magic-numbers,cppcoreguidelines-avoid-magic-numbers)

class ShapeRelationKey: public ::testing::Test
{
protected:
    static void SetUpTestSuite()
    {
        tests::initApplication();
    }
};

TEST_F(ShapeRelationKey, HistoryTraceTypeComparison)
{
    // Arrange
    Data::MappedName mappedName {"mappedName"};
    Part::HistoryTraceType htt1 {Part::HistoryTraceType::stopOnTypeChange};
    Part::HistoryTraceType htt2 {Part::HistoryTraceType::followTypeChange};
    Part::ShapeRelationKey key1 {mappedName, htt1};
    Part::ShapeRelationKey key2 {mappedName, htt2};

    // Act
    bool key1LessThanKey2 = key1 < key2;

    // Assert
    ASSERT_TRUE(key1LessThanKey2);
}

class TopoShapeCacheTest: public ::testing::Test
{
protected:
    static void SetUpTestSuite()
    {
        tests::initApplication();
    }

    void SetUp() override
    {
        _docName = App::GetApplication().getUniqueDocumentName("test");
        App::GetApplication().newDocument(_docName.c_str(), "testUser");
        _sids = &_sid;
        _hasher = Base::Reference<App::StringHasher>(new App::StringHasher);
        ASSERT_EQ(_hasher.getRefCount(), 1);
    }

    void TearDown() override
    {
        App::GetApplication().closeDocument(_docName.c_str());
    }

private:
    std::string _docName;
    Data::ElementIDRefs _sid;
    QVector<App::StringIDRef>* _sids = nullptr;
    App::StringHasherRef _hasher;
};

TEST_F(TopoShapeCacheTest, ConstructionFromTopoDS_Shape)
{
    // Arrange - create a TopoDS shape with some location transformation applied
    TopoDS_Vertex vertex;
    gp_Quaternion quaternion(1.0, 2.0, 3.0, 4.0);
    gp_Trsf transform;
    transform.SetRotation(quaternion);
    auto location = TopLoc_Location(transform);
    vertex.Location(location);

    // Act
    auto cache = Part::TopoShapeCache(vertex);

    // Assert - ensure the location of the cached shape was zeroed out
    EXPECT_NE(cache.shape.Location(), vertex.Location());
}

TEST_F(TopoShapeCacheTest, InsertRelationIntoEmptyTableCompacts)
{
    // Arrange
    Data::IndexedName indexedName {"EDGE1"};
    auto mappedName = Data::MappedName::fromRawData("#94;:G0;XTR;:H19:8,F;:H1a,F;BND:-1:0;:H1b:10,F");
    ASSERT_TRUE(mappedName.isRaw());
    Data::MappedElement mappedElement1 {indexedName, mappedName};
    QVector<Data::MappedElement> vectorOfElements {mappedElement1};
    TopoDS_Vertex vertex;
    Part::TopoShapeCache cache(vertex);
    Part::ShapeRelationKey key {mappedName, Part::HistoryTraceType::followTypeChange};

    // Act
    cache.insertRelation(key, vectorOfElements);

    // Assert
    auto foundIterator = cache.relations.find(key);
    EXPECT_NE(foundIterator, cache.relations.end());
    EXPECT_FALSE(foundIterator->first.name.isRaw());  // compact() was called
}

TEST_F(TopoShapeCacheTest, InsertAlreadyExistsUpdatesExisting)
{
    // Arrange
    Data::IndexedName indexedName {"EDGE1"};
    Data::MappedName mappedName("#94;:G0;XTR;:H19:8,F;:H1a,F;BND:-1:0;:H1b:10,F");
    Data::MappedElement mappedElement1 {indexedName, mappedName};
    QVector<Data::MappedElement> vectorOfElements {mappedElement1};
    TopoDS_Vertex vertex;
    Part::TopoShapeCache cache(vertex);
    Part::ShapeRelationKey key {mappedName, Part::HistoryTraceType::followTypeChange};

    // Act
    cache.insertRelation(key, vectorOfElements);
    QVector<Data::MappedElement> emptyVector;
    cache.insertRelation(key, emptyVector);

    // Assert
    EXPECT_TRUE(cache.relations.find(key)->second.empty());
}

TEST_F(TopoShapeCacheTest, IsTouchedNotPartners)
{
    // Arrange
    BRep_TVertex* vertex1 = new BRep_TVertex;
    vertex1->Pnt(gp_Pnt(1.0, 1.0, 1.0));
    BRep_TVertex* vertex2 = new BRep_TVertex;
    vertex2->Pnt(gp_Pnt(2.0, 2.0, 2.0));
    opencascade::handle<TopoDS_TShape> handle1(vertex1);
    opencascade::handle<TopoDS_TShape> handle2(vertex2);
    TopoDS_Vertex tds1;
    TopoDS_Vertex tds2;
    tds1.TShape(handle1);
    tds2.TShape(handle2);
    ASSERT_FALSE(tds1.IsPartner(tds2));
    Part::TopoShapeCache cache(tds1);

    // Act & Assert
    EXPECT_TRUE(cache.isTouched(tds2));
}

TEST_F(TopoShapeCacheTest, IsTouchedArePartners)
{
    // Arrange
    BRep_TVertex* vertex1 = new BRep_TVertex;
    vertex1->Pnt(gp_Pnt(1.0, 1.0, 1.0));
    opencascade::handle<TopoDS_TShape> handle1(vertex1);
    TopoDS_Vertex tds1;
    TopoDS_Vertex tds2;
    tds1.TShape(handle1);
    tds2.TShape(handle1);
    ASSERT_TRUE(tds1.IsPartner(tds2));
    Part::TopoShapeCache cache(tds1);

    // Act & Assert
    EXPECT_FALSE(cache.isTouched(tds2));
}

std::tuple<TopoDS_Shape, std::pair<TopoDS_Shape, TopoDS_Shape>> CreateShapeWithSubshapes()
{
    auto edge1 = BRepBuilderAPI_MakeEdge(gp_Pnt(0.0, 0.0, 0.0), gp_Pnt(1.0, 0.0, 0.0)).Edge();
    auto edge2 = BRepBuilderAPI_MakeEdge(gp_Pnt(1.0, 0.0, 0.0), gp_Pnt(2.0, 0.0, 0.0)).Edge();
    auto fuse = BRepAlgoAPI_Fuse(edge1, edge2);
    fuse.Build();
    return {fuse.Shape(), {edge1, edge2}};
}

TEST_F(TopoShapeCacheTest, GetAncestrySHAPE)
{
    // Arrange
    auto shape = std::get<0>(CreateShapeWithSubshapes());
    Part::TopoShapeCache cache(shape);

    // Act
    auto ancestry = cache.getAncestry(TopAbs_SHAPE);

    // Assert
    EXPECT_EQ(2, ancestry.count());
}

TEST_F(TopoShapeCacheTest, GetAncestryEDGE)
{
    // Arrange
    auto shape = std::get<0>(CreateShapeWithSubshapes());
    Part::TopoShapeCache cache(shape);

    // Act
    auto ancestry = cache.getAncestry(TopAbs_EDGE);

    // Assert
    EXPECT_EQ(2, ancestry.count());
}

TEST_F(TopoShapeCacheTest, GetAncestryFACE)
{
    // Arrange
    auto shape = std::get<0>(CreateShapeWithSubshapes());
    Part::TopoShapeCache cache(shape);

    // Act
    auto ancestry = cache.getAncestry(TopAbs_FACE);

    // Assert
    EXPECT_EQ(0, ancestry.count());
}

TEST_F(TopoShapeCacheTest, CountShape)
{
    // Arrange
    auto shape = std::get<0>(CreateShapeWithSubshapes());
    Part::TopoShapeCache cache(shape);

    // Act
    int countOfEdges = cache.countShape(TopAbs_EDGE);
    int countOfFaces = cache.countShape(TopAbs_FACE);
    int countOfShapes = cache.countShape(TopAbs_SHAPE);

    // Assert
    EXPECT_EQ(2, countOfEdges);
    EXPECT_EQ(0, countOfFaces);
    EXPECT_EQ(2, countOfShapes);
}

TEST_F(TopoShapeCacheTest, FindShapeGivenSubshape)
{
    // Arrange
    const auto [shape, ancestors] = CreateShapeWithSubshapes();
    Part::TopoShapeCache cache(shape);

    // Act
    auto shapeResult1 = cache.findShape(ancestors.first, shape);
    auto shapeResult2 = cache.findShape(ancestors.second, shape);

    // Assert
    EXPECT_NE(0, shapeResult1);
    EXPECT_NE(0, shapeResult2);
}

TEST_F(TopoShapeCacheTest, FindShapeGivenTypeAndIndex)
{
    // Arrange
    const auto [shape, ancestors] = CreateShapeWithSubshapes();
    Part::TopoShapeCache cache(shape);

    // Act
    auto shapeResult = cache.findShape(ancestors.first, TopAbs_EDGE, 1);  // NOT zero-indexed!

    // Assert
    EXPECT_FALSE(shapeResult.IsNull());
}

std::tuple<TopoDS_Shape, std::pair<TopoDS_Shape, TopoDS_Shape>> CreateFusedCubes()
{
    auto boxMaker1 = BRepPrimAPI_MakeBox(1.0, 1.0, 1.0);
    boxMaker1.Build();
    auto box1 = boxMaker1.Shape();

    auto boxMaker2 = BRepPrimAPI_MakeBox(1.0, 1.0, 1.0);
    boxMaker2.Build();
    auto box2 = boxMaker2.Shape();
    auto transform = gp_Trsf();
    transform.SetTranslation(gp_Pnt(0.0, 0.0, 0.0), gp_Pnt(1.0, 0.0, 0.0));
    box2.Location(TopLoc_Location(transform));

    auto fuse = BRepAlgoAPI_Fuse(box1, box2);
    fuse.Build();

    return {fuse, {box1, box2}};
}

TEST_F(TopoShapeCacheTest, FindAncestor)
{
    // Arrange
    const auto [shape, ancestors] = CreateFusedCubes();
    Part::TopoShapeCache cache(shape);

    // Act
    auto ancestorResultCompound = cache.findAncestor(ancestors.first, shape, TopAbs_COMPOUND);

    // Assert
    EXPECT_FALSE(ancestorResultCompound.IsNull());
}

// The copy and sub-shape paths build no throwaway caches, and name sub-shapes as before (ops#1145,
// notes/topo-cache-memo-1145.md 3 and 6).
namespace
{
Part::TopoShape namedFusedCubes()
{
    auto [cube1, cube2] = PartTestHelpers::CreateTwoTopoShapeCubes();
    Part::TopoShape fused(10L);
    fused.makeElementBoolean(Part::OpCodes::Fuse, {cube1, cube2});
    return fused;
}

// Each sub-shape's own names are the parent's names of the same elements.
testing::AssertionResult namedAsInParent(const Part::TopoShape& parent, const Part::TopoShape& sub)
{
    for (const char* type : {"Edge", "Vertex"}) {
        auto shapeType = Part::TopoShape::shapeType(type);
        int count = int(sub.countSubShapes(shapeType));
        for (int i = 1; i <= count; ++i) {
            int inParent = parent.findShape(sub.getSubShape(shapeType, i));
            if (inParent <= 0) {
                return testing::AssertionFailure() << type << i << " not found in the parent";
            }
            auto mine = sub.getMappedName(Data::IndexedName(type, i));
            auto theirs = parent.getMappedName(Data::IndexedName(type, inParent));
            if (mine != theirs) {
                return testing::AssertionFailure() << type << i << ": " << mine.toString() << " vs "
                                                   << type << inParent << ": " << theirs.toString();
            }
        }
    }
    return testing::AssertionSuccess();
}
}  // namespace

TEST_F(TopoShapeCacheTest, copyBuildsNoCache)
{
    // Arrange
    auto named = namedFusedCubes();
    ASSERT_GT(named.getElementMapSize(), 0);
    Part::TopoShape unnamed(BRepPrimAPI_MakeBox(1.0, 2.0, 3.0).Shape());
    named.initCache();
    unnamed.initCache();
    Part::TopoShape target(BRepPrimAPI_MakeBox(4.0, 5.0, 6.0).Shape(), 7L);
    target.initCache();
    auto before = Part::TopoShapeCache::constructionCount();

    // Act
    Part::TopoShape copyNamed(named);
    Part::TopoShape copyUnnamed(unnamed);
    target = named;

    // Assert
    EXPECT_EQ(Part::TopoShapeCache::constructionCount(), before);
    for (const auto* copy : {&copyNamed, &target}) {
        EXPECT_TRUE(copy->getShape().IsEqual(named.getShape()));
        EXPECT_EQ(copy->Tag, named.Tag);
        EXPECT_EQ(copy->Hasher, named.Hasher);
        EXPECT_EQ(copy->getElementMapSize(false), named.getElementMapSize(false));
        EXPECT_TRUE(PartTestHelpers::sameNamesPerElement(*copy, named));
        EXPECT_EQ(copy->getHistoryAlgorithm(), named.getHistoryAlgorithm());
        EXPECT_EQ(copy->getInternNames(), named.getInternNames());
    }
    EXPECT_EQ(copyUnnamed.getElementMapSize(false), 0);
}

TEST_F(TopoShapeCacheTest, copyOfCachelessSourceKeepsOneCache)
{
    // Arrange
    Part::TopoShape bare(BRepPrimAPI_MakeBox(1.0, 2.0, 3.0).Shape());
    auto before = Part::TopoShapeCache::constructionCount();

    // Act
    Part::TopoShape copy(bare);

    // Assert
    EXPECT_EQ(Part::TopoShapeCache::constructionCount(), before + 1);
}

TEST_F(TopoShapeCacheTest, subShapesBuildOneCacheEach)
{
    // Arrange
    auto named = namedFusedCubes();
    int edges = int(named.countSubShapes(TopAbs_EDGE));
    ASSERT_GT(edges, 1);
    auto before = Part::TopoShapeCache::constructionCount();

    // Act
    auto subs = named.getSubTopoShapes(TopAbs_EDGE);

    // Assert
    EXPECT_EQ(int(subs.size()), edges);
    EXPECT_LE(Part::TopoShapeCache::constructionCount() - before, edges);
}

TEST_F(TopoShapeCacheTest, subShapeNamesUnchanged)
{
    // Arrange
    auto named = namedFusedCubes();
    gp_Trsf move;
    move.SetTranslation(gp_Vec(3.0, 4.0, 5.0));
    Part::TopoShape moved = named.located(TopLoc_Location(move));
    Part::TopoShape unnamed(BRepPrimAPI_MakeBox(1.0, 2.0, 3.0).Shape());

    // Act and assert: the edges of the shape and of a moved copy, and the edges of a face
    for (const auto* parent : {&named, &moved}) {
        ASSERT_GT(parent->getElementMapSize(), 0);
        for (const auto& edge : parent->getSubTopoShapes(TopAbs_EDGE)) {
            EXPECT_GT(edge.getElementMapSize(), 0);
            EXPECT_TRUE(namedAsInParent(*parent, edge));
        }
        auto face = parent->getSubTopoShape(TopAbs_FACE, 1);
        EXPECT_TRUE(namedAsInParent(*parent, face));
        for (const auto& edge : face.getSubTopoShapes(TopAbs_EDGE)) {
            EXPECT_TRUE(namedAsInParent(*parent, edge));
            EXPECT_TRUE(namedAsInParent(face, edge));
        }
    }
    for (const auto& edge : unnamed.getSubTopoShapes(TopAbs_EDGE)) {
        EXPECT_EQ(edge.getElementMapSize(), 0);
    }
    // The faces of a face are the face itself
    auto face = named.getSubTopoShape(TopAbs_FACE, 1);
    auto faces = face.getSubTopoShapes(TopAbs_FACE);
    ASSERT_EQ(faces.size(), 1);
    EXPECT_TRUE(faces[0].getShape().IsEqual(face.getShape()));
    EXPECT_TRUE(PartTestHelpers::sameNamesPerElement(faces[0], face));
}

// NOLINTEND(readability-magic-numbers,cppcoreguidelines-avoid-magic-numbers)
