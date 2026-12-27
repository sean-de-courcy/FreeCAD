// SPDX-License-Identifier: LGPL-2.1-or-later

// FreeCAD-CH (ops#1455): a changed dimension moves its own entity first (the ladder). That its rungs
// skip the costly trial solve for dimensions that contradict each other shows in no result, only in
// the count of the trials refused

#include <array>
#include <memory>

#include <gtest/gtest.h>

#include <FCConfig.h>

#include <Mod/Sketcher/App/Constraint.h>
#include <Mod/Sketcher/App/GeoEnum.h>
#include <Mod/Sketcher/App/SketchObject.h>
#include "SketcherTestHelpers.h"

using namespace SketcherTestHelpers;
using Sketcher::PointPos;

namespace
{

int constrain(
    Sketcher::SketchObject* sketch,
    Sketcher::ConstraintType type,
    int first,
    PointPos firstPos = PointPos::none,
    int second = Sketcher::GeoEnum::GeoUndef,
    PointPos secondPos = PointPos::none,
    double value = 0.0
)
{
    auto constraint = std::make_unique<Sketcher::Constraint>();
    constraint->Type = type;
    constraint->First = first;
    constraint->FirstPos = firstPos;
    constraint->Second = second;
    constraint->SecondPos = secondPos;
    if (value != 0.0) {
        constraint->setValue(value);
    }
    return sketch->addConstraint(constraint.get());
}

// a rectangle of 40 x 25 with a corner on the origin; returns the index of the top's length
int addRectangle(Sketcher::SketchObject* sketch)
{
    const std::array<Base::Vector3d, 4> corners {
        Base::Vector3d(0, 0, 0),
        Base::Vector3d(40, 0, 0),
        Base::Vector3d(40, 25, 0),
        Base::Vector3d(0, 25, 0)
    };
    for (int i = 0; i < 4; i++) {
        Part::GeomLineSegment line;
        line.setPoints(corners[i], corners[(i + 1) % 4]);
        sketch->addGeometry(&line);
    }
    for (int i = 0; i < 4; i++) {
        constrain(sketch, Sketcher::Coincident, i, PointPos::end, (i + 1) % 4, PointPos::start);
    }
    constrain(sketch, Sketcher::Coincident, 0, PointPos::start, Sketcher::GeoEnum::RtPnt, PointPos::start);
    constrain(sketch, Sketcher::Horizontal, 0);
    constrain(sketch, Sketcher::Vertical, 1);
    constrain(sketch, Sketcher::Horizontal, 2);
    constrain(sketch, Sketcher::Vertical, 3);
    constrain(sketch, Sketcher::Distance, 1, PointPos::none, Sketcher::GeoEnum::GeoUndef, PointPos::none, 25.0);
    return constrain(sketch, Sketcher::Distance, 2, PointPos::none, Sketcher::GeoEnum::GeoUndef, PointPos::none, 40.0);
}

}  // namespace

TEST_F(SketchObjectTest, changedLengthOfAFullyDefinedProfileSkipsATrial)
{
    auto* sketch = getObject();
    const int length = addRectangle(sketch);
    ASSERT_EQ(sketch->solve(), 0);
    const int before = sketch->getSolvedSketch().trialsRefused();

    EXPECT_EQ(sketch->setDatum(length, 50.0), 0);

    EXPECT_GT(sketch->getSolvedSketch().trialsRefused(), before);
    const auto* top = static_cast<const Part::GeomLineSegment*>(sketch->getGeometry(2));
    EXPECT_NEAR(top->getStartPoint().x, 50.0, 1e-6);
    EXPECT_NEAR(top->getEndPoint().x, 0.0, 1e-6);
}

TEST_F(SketchObjectTest, solveWithoutAChangeSkipsNoTrial)
{
    auto* sketch = getObject();
    addRectangle(sketch);
    ASSERT_EQ(sketch->solve(), 0);
    const int before = sketch->getSolvedSketch().trialsRefused();

    EXPECT_EQ(sketch->solve(), 0);

    EXPECT_EQ(sketch->getSolvedSketch().trialsRefused(), before);
}
