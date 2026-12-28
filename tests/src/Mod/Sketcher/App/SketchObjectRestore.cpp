// SPDX-License-Identifier: LGPL-2.1-or-later

// An open sets each sketch's solver up once (ops#1303): the constraints are written back only when
// one of them got its side from the stored geometry, as in files from before signed constraints.

#include <gtest/gtest.h>

#include <filesystem>
#include <string>
#include <vector>

#include <App/Application.h>
#include <App/Document.h>
#include <Base/FileInfo.h>
#include <Mod/Part/App/Geometry.h>
#include <Mod/Sketcher/App/Constraint.h>
#include <Mod/Sketcher/App/SketchObject.h>
#include <src/App/InitApplication.h>

using namespace Sketcher;

namespace
{

struct Reopened
{
    int setUps = 0;
    int dof = 0;
    std::vector<int> sides;
    Base::Vector3d point;
};

class SketchObjectRestoreTest: public ::testing::Test
{
protected:
    static void SetUpTestSuite()
    {
        tests::initApplication();
    }

    // A line along x, and a second line whose start is 5 above it (a point-to-line distance, the
    // constraint that carries a side). The projected box edge matters: only a sketch with saved
    // external geometry sets its solver up before the orientations are looked at
    void SetUp() override
    {
        name = App::GetApplication().getUniqueDocumentName("sketchRestore");
        path = std::filesystem::temp_directory_path() / (name + ".FCStd");
        doc = App::GetApplication().newDocument(name.c_str(), "testUser");
        auto sketch = static_cast<SketchObject*>(doc->addObject("Sketcher::SketchObject", "Sketch"));
        Part::GeomLineSegment base;
        base.setPoints(Base::Vector3d(0, 0, 0), Base::Vector3d(10, 0, 0));
        Part::GeomLineSegment other;
        other.setPoints(Base::Vector3d(3, 5, 0), Base::Vector3d(8, 9, 0));
        const int baseId = sketch->addGeometry(&base);
        const int otherId = sketch->addGeometry(&other);
        Constraint distance;
        distance.Type = Distance;
        distance.First = otherId;
        distance.FirstPos = PointPos::start;
        distance.Second = baseId;
        distance.setValue(5.0);
        sketch->addConstraint(&distance);
        auto box = doc->addObject("Part::Box", "Box");
        doc->recompute();
        ASSERT_GE(sketch->addExternal(box, "Edge6"), 0);
        doc->recompute();
        ASSERT_GT(sketch->ExternalGeo.getSize(), 2);
    }

    void TearDown() override
    {
        App::GetApplication().closeDocument(name.c_str());
        std::error_code ignored;
        std::filesystem::remove(path, ignored);
    }

    SketchObject* sketch() const
    {
        return static_cast<SketchObject*>(doc->getObject("Sketch"));
    }

    Reopened reopen()
    {
        EXPECT_TRUE(doc->saveAs(Base::FileInfo::pathToString(path).c_str()));
        App::GetApplication().closeDocument(name.c_str());
        doc = App::GetApplication().openDocument(Base::FileInfo::pathToString(path).c_str());
        name = doc->getName();
        return state();
    }

    Reopened state() const
    {
        Reopened now;
        now.setUps = sketch()->solverSetUpCountForTesting();
        now.dof = sketch()->getLastDoF();
        for (const auto* constraint : sketch()->Constraints.getValues()) {
            now.sides.push_back(static_cast<int>(constraint->Orientation.toUnderlyingType()));
        }
        now.point = sketch()->getPoint(1, PointPos::start);
        return now;
    }

    App::Document* doc = nullptr;
    std::string name;
    std::filesystem::path path;
};

TEST_F(SketchObjectRestoreTest, signedConstraintsAreNotWrittenBack)
{
    const auto before = state();
    ASSERT_EQ(before.sides.size(), 1U);
    ASSERT_NE(before.sides[0], 0) << "the distance carries no side: the case tests nothing";

    const auto after = reopen();

    EXPECT_EQ(after.setUps, 1);
    EXPECT_EQ(after.dof, before.dof);
    EXPECT_EQ(after.sides, before.sides);
    EXPECT_TRUE(after.point.IsEqual(before.point, 1e-9));
}

TEST_F(SketchObjectRestoreTest, unsignedConstraintsGetTheirSideAndAreWrittenBack)
{
    const auto before = state();
    ASSERT_NE(before.sides.at(0), 0);
    // as a file from before signed constraints
    sketch()->Constraints.getValues()[0]->Orientation = ConstraintOrientations::None;

    const auto after = reopen();

    EXPECT_EQ(after.setUps, 2);
    EXPECT_EQ(after.sides, before.sides);
    EXPECT_EQ(after.dof, before.dof);
}

}  // namespace
