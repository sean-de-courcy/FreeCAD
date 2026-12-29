// SPDX-License-Identifier: LGPL-2.1-or-later

// FreeCAD-CH (ops#1594, ops#870): whether two parts touch, against BRepExtrema_DistShapeShape's exact
// distance, on designed shapes; and that parts which come close and don't touch are told soon.

#include <gtest/gtest.h>

#include <algorithm>
#include <array>
#include <chrono>
#include <cmath>
#include <numbers>
#include <string>
#include <vector>

#include <BRepAlgoAPI_Cut.hxx>
#include <BRepBuilderAPI_MakeFace.hxx>
#include <BRepBuilderAPI_MakePolygon.hxx>
#include <BRepBuilderAPI_Transform.hxx>
#include <BRepExtrema_DistShapeShape.hxx>
#include <BRepPrimAPI_MakeBox.hxx>
#include <BRepPrimAPI_MakeCylinder.hxx>
#include <BRepPrimAPI_MakePrism.hxx>
#include <BRepPrimAPI_MakeSphere.hxx>
#include <BRepPrimAPI_MakeTorus.hxx>
#include <BRep_Builder.hxx>
#include <GeomConvert.hxx>
#include <Geom_BSplineSurface.hxx>
#include <Geom_BezierSurface.hxx>
#include <Geom_CylindricalSurface.hxx>
#include <Geom_RectangularTrimmedSurface.hxx>
#include <NCollection_Array2.hxx>
#include <Precision.hxx>
#include <TopoDS_Compound.hxx>
#include <gp_Ax2.hxx>
#include <gp_Trsf.hxx>

#include <Mod/PartDesign/App/FeatureAddSub.h>

// NOLINTBEGIN(readability-magic-numbers,cppcoreguidelines-avoid-magic-numbers)

namespace
{
struct Pair
{
    std::string name;
    TopoDS_Shape one;
    TopoDS_Shape other;
    bool touch;
};

TopoDS_Shape box(double x, double y, double z, double dx, double dy, double dz)
{
    return BRepPrimAPI_MakeBox(gp_Pnt(x, y, z), dx, dy, dz).Shape();
}

TopoDS_Shape compoundOf(const std::vector<TopoDS_Shape>& shapes)
{
    BRep_Builder builder;
    TopoDS_Compound compound;
    builder.MakeCompound(compound);
    for (const auto& shape : shapes) {
        builder.Add(compound, shape);
    }
    return compound;
}

TopoDS_Shape turned(const TopoDS_Shape& shape, double angle)
{
    gp_Trsf turn;
    turn.SetRotation(gp_Ax1(gp_Pnt(0, 0, 0), gp_Dir(1, 1, 0)), angle);
    return BRepBuilderAPI_Transform(shape, turn, true).Shape();
}

// A prism on a regular polygon of 60 corners about the z axis, 40 high
TopoDS_Shape prism(double radius)
{
    constexpr int corners = 60;
    BRepBuilderAPI_MakePolygon outline;
    for (int i = 0; i < corners; ++i) {
        const double angle = 2 * std::numbers::pi * i / corners;
        outline.Add(gp_Pnt(radius * std::cos(angle), radius * std::sin(angle), 0));
    }
    outline.Close();
    return BRepPrimAPI_MakePrism(BRepBuilderAPI_MakeFace(outline.Wire()).Face(), gp_Vec(0, 0, 40)).Shape();
}

// A part of a cylinder of radius 10 about the z axis, 20 high, as a periodic spline surface, from
// @p before rad before its seam (at y = 0, x > 0) to @p behind rad behind it
TopoDS_Shape splineAcrossItsSeam(double before, double behind)
{
    const Handle(Geom_Surface) cylinder = new Geom_CylindricalSurface(gp_Ax3(), 10);
    const Handle(Geom_Surface) turn
        = new Geom_RectangularTrimmedSurface(cylinder, 0.0, 2 * std::numbers::pi, 0.0, 20.0);
    const Handle(Geom_BSplineSurface) spline = GeomConvert::SurfaceToBSplineSurface(turn);
    spline->SetUPeriodic();
    double from {};
    double to {};
    double bottom {};
    double top {};
    spline->Bounds(from, to, bottom, top);
    return BRepBuilderAPI_MakeFace(spline, to - before, to + behind, bottom, top, 1e-7).Face();
}

// A part of the Bezier surface z = -(x^2 + y^2) / 20 over a square of 20, not centred on its top,
// the origin
TopoDS_Shape trimmedCap()
{
    // x^2 along a side, from -10 to 10, has the poles 100, -100, 100
    constexpr std::array along {-10.0, 0.0, 10.0};
    constexpr std::array squared {100.0, -100.0, 100.0};
    NCollection_Array2<gp_Pnt> poles(1, 3, 1, 3);
    for (int i = 0; i < 3; ++i) {
        for (int j = 0; j < 3; ++j) {
            const double height = -(squared[i] + squared[j]) / 20;
            poles.SetValue(i + 1, j + 1, gp_Pnt(along[i], along[j], height));
        }
    }
    const Handle(Geom_BezierSurface) surface = new Geom_BezierSurface(poles);
    return BRepBuilderAPI_MakeFace(surface, 0.31, 0.87, 0.27, 0.93, 1e-7).Face();
}

std::vector<Pair> designedPairs()
{
    const TopoDS_Shape cube = box(0, 0, 0, 10, 10, 10);
    const TopoDS_Shape ball = BRepPrimAPI_MakeSphere(gp_Pnt(5, 5, 15), 5).Shape();
    const TopoDS_Shape ballAbove = BRepPrimAPI_MakeSphere(gp_Pnt(5, 5, 15.001), 5).Shape();
    const TopoDS_Shape small = box(4, 4, 4, 2, 2, 2);
    const TopoDS_Shape ring = BRepPrimAPI_MakeTorus(20, 5).Shape();
    const TopoDS_Shape pin = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(0, 0, -9), gp_Dir(0, 0, 1)), 14.9, 18);
    const TopoDS_Shape fatPin = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(0, 0, -9), gp_Dir(0, 0, 1)), 15.1, 18);
    const gp_Ax2 across(gp_Pnt(-20, 0, 0), gp_Dir(1, 0, 0));
    const TopoDS_Shape bar = BRepPrimAPI_MakeCylinder(across, 3, 40).Shape();
    const TopoDS_Shape post = BRepPrimAPI_MakeCylinder(5, 30).Shape();
    const TopoDS_Shape spline = splineAcrossItsSeam(0.3, 0.3);
    const TopoDS_Shape offCentre = splineAcrossItsSeam(0.1, 0.5);
    const TopoDS_Shape cap = trimmedCap();
    const TopoDS_Shape ballOnCap = BRepPrimAPI_MakeSphere(gp_Pnt(0, 0, 5), 5).Shape();
    const TopoDS_Shape ballAtSeam = BRepPrimAPI_MakeSphere(gp_Pnt(15, 0, 10), 5).Shape();
    const TopoDS_Shape ballAtRim = BRepPrimAPI_MakeSphere(gp_Pnt(13, 0, 24), 5).Shape();
    const TopoDS_Shape ballOffSeam = BRepPrimAPI_MakeSphere(gp_Pnt(15.001, 0, 10), 5).Shape();
    return {
        {"a ball touching a spline face at its seam", spline, ballAtSeam, true},
        {"a ball just off a spline face at its seam", spline, ballOffSeam, false},
        {"a ball touching a spline face at its seam, off its middle", offCentre, ballAtSeam, true},
        {"a ball on the top of a part of a Bezier face", cap, ballOnCap, true},
        {"a ball on a spline edge at its seam", spline, ballAtRim, true},
        {"a face on a face", cube, box(10, 2, 2, 5, 5, 5), true},
        {"an edge on an edge", cube, box(10, 10, 0, 5, 5, 5), true},
        {"a corner on a corner", cube, box(10, 10, 10, 5, 5, 5), true},
        {"crossing", cube, box(5, 5, 5, 20, 20, 20), true},
        {"through, no vertex inside", post, bar, true},
        {"a gap of 1e-8", cube, box(10 + 1e-8, 0, 0, 5, 5, 5), true},
        {"a gap of 1e-5", cube, box(10 + 1e-5, 0, 0, 5, 5, 5), false},
        {"far apart", cube, box(100, 0, 0, 5, 5, 5), false},
        {"boxes meet, shapes apart", turned(cube, 0.7), turned(box(10.5, 0, 0, 10, 10, 10), 0.7), false},
        {"turned, a face on a face", turned(cube, 0.7), turned(box(10, 0, 0, 10, 10, 10), 0.7), true},
        {"a ball on a face, touching in one point", cube, ball, true},
        {"a ball just above a face", cube, ballAbove, false},
        {"a pin in a ring, clear of it", ring, pin, false},
        {"a pin in a ring, into it", ring, fatPin, true},
        {"one inside the other", cube, small, true},
        {"two parts, one of them touching", cube, compoundOf({box(50, 0, 0, 5, 5, 5), box(10, 0, 0, 5, 5, 5)}), true},
    };
}

bool exactly(const TopoDS_Shape& one, const TopoDS_Shape& other)
{
    BRepExtrema_DistShapeShape distance(one, other);
    return distance.IsDone() && distance.Value() <= Precision::Confusion();
}

double seconds(const std::chrono::steady_clock::time_point& from)
{
    return std::chrono::duration<double>(std::chrono::steady_clock::now() - from).count();
}
}  // namespace

TEST(ShapesTouch, asGeometrySays)
{
    for (const auto& [name, one, other, touch] : designedPairs()) {
        EXPECT_EQ(PartDesign::FeatureAddSub::distanceWithinConfusion(one, other), touch) << name;
        EXPECT_EQ(PartDesign::FeatureAddSub::distanceWithinConfusion(other, one), touch) << name;
        EXPECT_EQ(PartDesign::FeatureAddSub::shapesTouch(one, other), touch) << name;
        EXPECT_EQ(exactly(one, other), touch) << name << ", the exact distance";
    }
}

TEST(ShapesTouch, insideACompoundAsTheExactDistance)
{
    // The distance looks for one shape inside the other in a solid only, not in a compound
    const TopoDS_Shape outer = compoundOf({box(0, 0, 0, 10, 10, 10)});
    const TopoDS_Shape inner = box(4, 4, 4, 2, 2, 2);
    EXPECT_EQ(PartDesign::FeatureAddSub::distanceWithinConfusion(outer, inner), exactly(outer, inner));
    EXPECT_EQ(PartDesign::FeatureAddSub::distanceWithinConfusion(inner, outer), exactly(inner, outer));
}

TEST(ShapesTouch, closeAndApartIsToldSoon)
{
    // A pin in a sleeve, 60 flat sides each, 6 mm clear all round: the boxes meet, no part does
    const TopoDS_Shape pin = prism(40);
    const TopoDS_Shape sleeve = BRepAlgoAPI_Cut(prism(60), prism(46)).Shape();

    // The best of three, by turns: the machine may be busy with something else
    double ours = 1e9;
    double exact = 1e9;
    for (int i = 0; i < 3; ++i) {
        auto start = std::chrono::steady_clock::now();
        EXPECT_FALSE(PartDesign::FeatureAddSub::shapesTouch(pin, sleeve));
        ours = std::min(ours, seconds(start));

        start = std::chrono::steady_clock::now();
        EXPECT_FALSE(exactly(pin, sleeve));
        exact = std::min(exact, seconds(start));
    }

    EXPECT_LT(ours, 0.8 * exact) << "seconds: " << ours << ", the exact distance " << exact;
}

// NOLINTEND(readability-magic-numbers,cppcoreguidelines-avoid-magic-numbers)
