// SPDX-License-Identifier: LGPL-2.1-or-later

// The mark of a turned external line (ops#1455): what only C++ can set up or see. The rest:
// SketcherTests/TestSketchExternalFrames.py

#include <gtest/gtest.h>

#include <memory>
#include <string>
#include <utility>
#include <vector>

#include <BRepPrimAPI_MakeBox.hxx>
#include <BRep_Tool.hxx>
#include <NCollection_IndexedMap.hxx>
#include <TopExp.hxx>
#include <TopTools_ShapeMapHasher.hxx>
#include <TopoDS.hxx>
#include <TopoDS_Shape.hxx>
#include <TopoDS_TShape.hxx>

#include <App/Application.h>
#include <App/Document.h>
#include <src/App/InitApplication.h>
#include <Mod/Part/App/Geometry.h>
#include <Mod/Part/App/PartFeature.h>
#include <Mod/Part/App/PrimitiveFeature.h>
#include <Mod/Sketcher/App/GeoEnum.h>
#include <Mod/Sketcher/App/SketchObject.h>

using namespace Sketcher;

class SketchObjectTurnedMarkTest: public ::testing::Test
{
protected:
    static void SetUpTestSuite()
    {
        tests::initApplication();
    }

    void SetUp() override
    {
        name = App::GetApplication().getUniqueDocumentName("TurnedMark");
        doc = App::GetApplication().newDocument(name.c_str(), "TurnedMark");
        sketch = doc->addObject<SketchObject>("Sketch");
    }

    void TearDown() override
    {
        App::GetApplication().closeDocument(name.c_str());
    }

    int add(
        ConstraintType type,
        int first,
        PointPos firstPos,
        int second = GeoEnum::GeoUndef,
        PointPos secondPos = PointPos::none,
        double value = 0.0,
        int third = GeoEnum::GeoUndef,
        PointPos thirdPos = PointPos::none
    )
    {
        auto constraint = std::make_unique<Constraint>();
        constraint->Type = type;
        constraint->First = first;
        constraint->FirstPos = firstPos;
        constraint->Second = second;
        constraint->SecondPos = secondPos;
        constraint->Third = third;
        constraint->ThirdPos = thirdPos;
        constraint->setValue(value);
        return sketch->addConstraint(std::move(constraint));
    }

    void addCircle(const Base::Vector3d& center)
    {
        Part::GeomCircle circle;
        circle.setCenter(center);
        circle.setRadius(2.0);
        sketch->addGeometry(&circle);
        add(ConstraintType::Radius, 0, PointPos::none, GeoEnum::GeoUndef, PointPos::none, 2.0);
    }

    void expectCenter(const Base::Vector3d& want) const
    {
        const Base::Vector3d at = sketch->getPoint(0, PointPos::mid);
        EXPECT_NEAR(at.x, want.x, 1e-6);
        EXPECT_NEAR(at.y, want.y, 1e-6);
    }

    std::string name;
    App::Document* doc {};
    SketchObject* sketch {};
};

// A mark that waits to be accepted, and then a recompute that begins with the constraints withheld:
// they read as none, so the mark could pass for one of this recompute, which follows its line
TEST_F(SketchObjectTurnedMarkTest, aMarkStaysThroughARecomputeThatBeganWithheld)
{
    const int line = GeoEnum::RefExt;
    auto source = doc->addObject<Part::Line>("Line");
    auto draw = [&](double x1, double y1, double x2, double y2) {
        source->X1.setValue(x1);
        source->Y1.setValue(y1);
        source->Z1.setValue(0.0);
        source->X2.setValue(x2);
        source->Y2.setValue(y2);
        source->Z2.setValue(0.0);
    };
    draw(0, 0, 10, 0);
    doc->recompute();
    ASSERT_GE(sketch->addExternal(source, "Edge1"), 0);

    // the circle at a signed distance beside the line's middle
    addCircle(Base::Vector3d(5, 5, 0));
    Part::GeomLineSegment beside;
    beside.setPoints(Base::Vector3d(5, 0, 0), Base::Vector3d(5, 5, 0));
    sketch->addGeometry(&beside);
    add(ConstraintType::Distance, 0, PointPos::mid, line, PointPos::none, 5.0);
    add(ConstraintType::Coincident, 1, PointPos::end, 0, PointPos::mid);
    add(ConstraintType::Symmetric, line, PointPos::start, line, PointPos::end, 0.0, 1, PointPos::start);
    add(ConstraintType::Perpendicular, 1, PointPos::none, line);
    doc->recompute();
    ASSERT_TRUE(sketch->isValid());
    ASSERT_TRUE(sketch->getTurnedConstraints().empty());

    draw(10, 5, 0, 5);  // drawn anew, the other way round
    doc->recompute();
    ASSERT_TRUE(sketch->isValid());
    const std::vector<int> marked = sketch->getTurnedConstraints();
    ASSERT_EQ(marked.size(), 1);
    const Base::Vector3d before = sketch->getPoint(0, PointPos::mid);

    sketch->Constraints.checkGeometry({});  // no geometry to stand on
    ASSERT_TRUE(sketch->Constraints.isWithheld());
    draw(13, 7, 3, 7);  // only shifted
    doc->recompute();

    ASSERT_TRUE(sketch->isValid());
    EXPECT_FALSE(sketch->Constraints.isWithheld());
    expectCenter(before + Base::Vector3d(3, 2, 0));
    EXPECT_EQ(sketch->getTurnedConstraints(), marked);
}

// The places kept from one step earlier hold on to no whole shape of a source, and to nothing of a
// link that is gone
TEST_F(SketchObjectTurnedMarkTest, theEarlierPlacesLetOldShapesGo)
{
    auto source = doc->addObject<Part::Feature>("Box");
    // boxes with one edge in common, along X from the origin
    TopoDS_Shape box = BRepPrimAPI_MakeBox(10.0, 20.0, 30.0).Solid();
    NCollection_IndexedMap<TopoDS_Shape, TopTools_ShapeMapHasher> edges;
    TopExp::MapShapes(box, TopAbs_EDGE, edges);
    int index = 0;
    for (int i = 1; i <= edges.Extent(); ++i) {
        TopoDS_Vertex a, b;
        TopExp::Vertices(TopoDS::Edge(edges(i)), a, b);
        const gp_XYZ p = BRep_Tool::Pnt(a).XYZ();
        const gp_XYZ q = BRep_Tool::Pnt(b).XYZ();
        if (p.Y() == 0.0 && p.Z() == 0.0 && q.Y() == 0.0 && q.Z() == 0.0) {
            index = i;
        }
    }
    ASSERT_GT(index, 0);
    Handle(TopoDS_TShape) oldWhole = box.TShape();
    const Handle(TopoDS_TShape) oldEdge = edges(index).TShape();
    source->Shape.setValue(box);
    box.Nullify();
    edges.Clear();
    doc->recompute();

    ASSERT_GE(sketch->addExternal(source, ("Edge" + std::to_string(index)).c_str()), 0);
    const Base::Vector3d start = sketch->getPoint(GeoEnum::RefExt, PointPos::start);
    addCircle(start);
    add(ConstraintType::Coincident, 0, PointPos::mid, GeoEnum::RefExt, PointPos::start);
    doc->recompute();
    ASSERT_TRUE(sketch->isValid());

    const Base::Vector3d shift(5, 3, 0);
    source->Placement.setValue(Base::Placement(shift, Base::Rotation()));
    doc->recompute();
    expectCenter(start + shift);

    source->Shape.setValue(BRepPrimAPI_MakeBox(10.0, 26.0, 30.0).Solid());
    source->Placement.setValue(Base::Placement(shift, Base::Rotation()));
    doc->recompute();
    ASSERT_TRUE(sketch->isValid());
    expectCenter(start + shift);
    EXPECT_EQ(oldWhole->GetRefCount(), 1);  // this test's own
    oldWhole.Nullify();  // two of its faces hold the edge too

    ASSERT_EQ(sketch->delExternal(0), 0);
    for (int i = 0; i < 2; ++i) {
        sketch->touch();
        doc->recompute();
    }
    ASSERT_TRUE(sketch->isValid());
    expectCenter(start + shift);  // nothing holds it any more, and nothing moved it
    EXPECT_EQ(oldEdge->GetRefCount(), 1);
}
