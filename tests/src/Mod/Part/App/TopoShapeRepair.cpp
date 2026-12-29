// SPDX-License-Identifier: LGPL-2.1-or-later

// What checkDressUp() never drops from a repair: faces outside its solids that enclose a volume
// (ops#297). Designed shapes only.

#include <gtest/gtest.h>

#include <algorithm>
#include <cmath>
#include <cstdlib>
#include <iostream>
#include <iterator>
#include <numbers>
#include <set>
#include <sstream>
#include <string>
#include <tuple>
#include <utility>
#include <vector>

#include "src/App/InitApplication.h"
#include <App/Application.h>
#include <Base/Parameter.h>
#include <Mod/Part/App/KernelBudget.h>
#include <Mod/Part/App/MassProperties.h>
#include <Mod/Part/App/TopoShape.h>
#include <Mod/Part/App/TopoShapeOpCode.h>
#include <Mod/Part/App/TopoShapeRepair.h>

#include <BRepAdaptor_Curve.hxx>
#include <BRepAdaptor_Surface.hxx>
#include <Bnd_Box.hxx>
#include <BRepBndLib.hxx>
#include <BRepGProp.hxx>
#include <GProp_GProps.hxx>
#include <gp_Pln.hxx>
#include <TopTools_IndexedMapOfShape.hxx>
#include <BRepAlgoAPI_Cut.hxx>
#include <BRepAlgoAPI_Fuse.hxx>
#include <BRep_Builder.hxx>
#include <BRepBuilderAPI_MakeEdge.hxx>
#include <BRepBuilderAPI_MakeFace.hxx>
#include <BRepBuilderAPI_MakeWire.hxx>
#include <BRepCheck_Analyzer.hxx>
#include <BRepClass3d_SolidClassifier.hxx>
#include <BRepTools.hxx>
#include <Geom2d_Curve.hxx>
#include <ShapeFix_ShapeTolerance.hxx>
#include <ShapeUpgrade_RemoveLocations.hxx>
#include <TopTools_IndexedDataMapOfShapeListOfShape.hxx>
#include <gp_Circ.hxx>
#include <gp_Cylinder.hxx>
#include <gp_Lin.hxx>
#include <BRepBuilderAPI_MakePolygon.hxx>
#include <BRepBuilderAPI_Transform.hxx>
#include <BRep_Tool.hxx>
#include <BRepFilletAPI_MakeFillet.hxx>
#include <BRepPrimAPI_MakeBox.hxx>
#include <BRepPrimAPI_MakeCone.hxx>
#include <BRepPrimAPI_MakeCylinder.hxx>
#include <BRepPrimAPI_MakePrism.hxx>
#include <GC_MakeArcOfCircle.hxx>
#include <BRepAlgoAPI_Common.hxx>
#include <Geom_BSplineCurve.hxx>
#include <TColgp_Array1OfPnt.hxx>
#include <TColStd_Array1OfInteger.hxx>
#include <TColStd_Array1OfReal.hxx>
#include <BRepPrimAPI_MakeSphere.hxx>
#include <gp.hxx>
#include <gp_Ax2.hxx>
#include <gp_Pnt.hxx>
#include <gp_Trsf.hxx>
#include <gp_Vec.hxx>
#include <gp_Vec2d.hxx>
#include <TopExp.hxx>
#include <TopExp_Explorer.hxx>
#include <TopoDS.hxx>
#include <TopoDS_Compound.hxx>
#include <TopoDS_Shell.hxx>
#include <TopoDS_Solid.hxx>
#include <TopoDS_Vertex.hxx>

namespace
{

// A square face in the plane z = 0, open on its own
TopoDS_Face square(double x)
{
    BRepBuilderAPI_MakePolygon polygon(
        gp_Pnt(x, 0, 0),
        gp_Pnt(x + 10, 0, 0),
        gp_Pnt(x + 10, 10, 0),
        gp_Pnt(x, 10, 0),
        true
    );
    return BRepBuilderAPI_MakeFace(polygon.Wire()).Face();
}

TopoDS_Shape box(double x)
{
    return BRepPrimAPI_MakeBox(gp_Pnt(x, 0, 0), 10, 10, 10).Shape();
}

TopoDS_Shape shellOf(const TopoDS_Shape& solid)
{
    return TopExp_Explorer(solid, TopAbs_SHELL).Current();
}

TopoDS_Compound compound(std::initializer_list<TopoDS_Shape> shapes)
{
    TopoDS_Compound res;
    BRep_Builder builder;
    builder.MakeCompound(res);
    for (const auto& shape : shapes) {
        builder.Add(res, shape);
    }
    return res;
}

}  // namespace

TEST(TopoShapeRepair, solidAloneEnclosesNothingOutside)
{
    EXPECT_FALSE(Part::enclosesOutsideSolids(box(0)));
    EXPECT_FALSE(Part::enclosesOutsideSolids(compound({box(0), box(20)})));
}

TEST(TopoShapeRepair, openFaceBesideTheSolidEnclosesNothing)
{
    // The fin, moved out of the solid by ShapeFix
    EXPECT_FALSE(Part::enclosesOutsideSolids(compound({box(0), square(20)})));
    // An open shell of five faces of a box
    TopoDS_Compound fiveFaces;
    BRep_Builder builder;
    builder.MakeCompound(fiveFaces);
    TopExp_Explorer it(box(20), TopAbs_FACE);
    for (it.Next(); it.More(); it.Next()) {
        builder.Add(fiveFaces, it.Current());
    }
    EXPECT_FALSE(Part::enclosesOutsideSolids(compound({box(0), fiveFaces})));
}

TEST(TopoShapeRepair, closedShellBesideAnOpenFaceEncloses)
{
    // Taken together the faces outside have the open face's free edges; the shell alone is closed
    EXPECT_TRUE(Part::enclosesOutsideSolids(compound({box(0), shellOf(box(20)), square(40)})));
    EXPECT_TRUE(Part::enclosesOutsideSolids(compound({box(0), square(40), shellOf(box(20))})));
}

TEST(TopoShapeRepair, closedFacesBesideAnOpenFaceEnclose)
{
    // A box's six faces outside any shell, and a sphere's single face
    TopoDS_Compound sixFaces;
    BRep_Builder builder;
    builder.MakeCompound(sixFaces);
    for (TopExp_Explorer it(box(20), TopAbs_FACE); it.More(); it.Next()) {
        builder.Add(sixFaces, it.Current());
    }
    EXPECT_TRUE(Part::enclosesOutsideSolids(compound({box(0), sixFaces, square(40)})));
    const auto sphere = BRepPrimAPI_MakeSphere(gp_Pnt(60, 0, 0), 5).Shape();
    const auto sphereFace = TopExp_Explorer(sphere, TopAbs_FACE).Current();
    EXPECT_TRUE(Part::enclosesOutsideSolids(compound({box(0), sphereFace, square(40)})));
}

class CheckDressUpTest: public ::testing::Test
{
protected:
    static void SetUpTestSuite()
    {
        tests::initApplication();
    }
};

TEST_F(CheckDressUpTest, internalFacesOfAValidResultOnAnInvalidBaseStay)
{
    // A box holding a square inside it on purpose, in a shell oriented INTERNAL: an open shell
    // that is no defect. On an invalid base (a vertex 0.01 off its edges) the valid result is
    // kept as it is; the repair would drop the square with the shell (PR 314 review, item 5)
    gp_Trsf halfway;
    halfway.SetTranslation(gp_Vec(0, 0, 5));
    TopoDS_Shape inside = BRepBuilderAPI_Transform(square(0), halfway, true).Shape();
    BRep_Builder builder;
    TopoDS_Shell internal;
    builder.MakeShell(internal);
    builder.Add(internal, inside);
    internal.Orientation(TopAbs_INTERNAL);
    TopoDS_Solid solid;
    builder.MakeSolid(solid);
    builder.Add(solid, shellOf(box(0)));
    builder.Add(solid, internal);
    Part::TopoShape result(solid, 1L);
    ASSERT_TRUE(result.isValid());
    ASSERT_EQ(result.countSubShapes(TopAbs_FACE), 7U);

    TopoDS_Shape base = box(0);
    TopoDS_Vertex corner = TopoDS::Vertex(TopExp_Explorer(base, TopAbs_VERTEX).Current());
    gp_Pnt off = BRep_Tool::Pnt(corner).Translated(gp_Vec(0.01, 0, 0));
    builder.UpdateVertex(corner, off, 1e-7);
    Part::TopoShape invalidBase(base, 1L);
    ASSERT_FALSE(invalidBase.isValid());

    EXPECT_TRUE(Part::checkDressUp(result, invalidBase));
    EXPECT_EQ(result.countSubShapes(TopAbs_FACE), 7U);
    EXPECT_EQ(result.countSubShapes(TopAbs_SHELL), 2U);
}

TEST_F(CheckDressUpTest, aChangedVoidBesideAVoidRemovedWithItsMaterialStays)
{
    // The base: the 10 mm box with a 2 mm void A and a 4 x 0.5 x 0.5 void B under its front top
    // edge. The result, made by Booleans: the box less the wedge z > 7 + y (a chamfer of 3, which
    // removes B), with A 0.5 lower, as if the dress-up had rounded A's top edges. A is changed,
    // not lost, and holds material of the result where it was; only the lost B is checked, and
    // its space holds none (PR 341 review)
    const auto cut = [](const TopoDS_Shape& a, const TopoDS_Shape& b) {
        return BRepAlgoAPI_Cut(a, b).Shape();
    };
    const TopoDS_Shape voidA = BRepPrimAPI_MakeBox(gp_Pnt(4, 4, 2), 2, 2, 2).Shape();
    const TopoDS_Shape voidB = BRepPrimAPI_MakeBox(gp_Pnt(3, 0.2, 9.3), 4, 0.5, 0.5).Shape();
    Part::TopoShape base(cut(cut(box(0), voidA), voidB), 1L);
    BRepBuilderAPI_MakePolygon
        triangle(gp_Pnt(-1, -1, 6), gp_Pnt(-1, 4, 11), gp_Pnt(-1, -1, 11), true);
    const TopoDS_Shape wedge
        = BRepPrimAPI_MakePrism(BRepBuilderAPI_MakeFace(triangle.Wire()).Face(), gp_Vec(12, 0, 0))
              .Shape();
    const TopoDS_Shape lowerA = BRepPrimAPI_MakeBox(gp_Pnt(4, 4, 2), 2, 2, 1.5).Shape();
    Part::TopoShape result(cut(cut(box(0), wedge), lowerA), 1L);
    ASSERT_TRUE(result.isValid());
    ASSERT_EQ(base.countSubShapes(TopAbs_SHELL), 3U);
    ASSERT_EQ(result.countSubShapes(TopAbs_SHELL), 2U);

    EXPECT_TRUE(Part::checkDressUp(result, base));
    EXPECT_EQ(result.countSubShapes(TopAbs_SHELL), 2U);
}

// A block 20 mm with a blind pocket 10 x 1.5 x 15 open at the top (x 5..15, y 5..6.5, floor
// z 5), and the floor's concave edge along the wall y 5: a round of 2 on it is wider than the
// floor, so its strip runs onto the opposite wall y 6.5. Returns the base and that edge
std::pair<Part::TopoShape, Part::TopoShape> narrowPocket()
{
    const TopoDS_Shape block = BRepPrimAPI_MakeBox(gp_Pnt(0, 0, 0), 20, 20, 20).Shape();
    const TopoDS_Shape pocket = BRepPrimAPI_MakeBox(gp_Pnt(5, 5, 5), 10, 1.5, 15).Shape();
    const TopoDS_Shape base = BRepAlgoAPI_Cut(block, pocket).Shape();
    TopoDS_Shape edge;
    for (TopExp_Explorer it(base, TopAbs_EDGE); it.More(); it.Next()) {
        TopoDS_Vertex first;
        TopoDS_Vertex last;
        TopExp::Vertices(TopoDS::Edge(it.Current()), first, last);
        const gp_Pnt a = BRep_Tool::Pnt(first);
        const gp_Pnt b = BRep_Tool::Pnt(last);
        if (std::abs(a.Y() - 5) < 1e-9 && std::abs(b.Y() - 5) < 1e-9 && std::abs(a.Z() - 5) < 1e-9
            && std::abs(b.Z() - 5) < 1e-9 && std::abs(std::abs(a.X() - b.X()) - 10) < 1e-9) {
            edge = it.Current();
        }
    }
    return {Part::TopoShape(base, 1L), Part::TopoShape(edge)};
}

TEST_F(CheckDressUpTest, aRoundClippedByTheOppositeWallFillsNothing)
{
    // The round of 2 as Onshape clips it by the wall its strip reaches (ops#640, Case Base #46):
    // the corner y 5..6.5, z 5..7 less the round's cylinder. It lies on the opposite wall, beside
    // the floor across a concave edge, within the round's reach: no recess is filled. Without the
    // size, the check can't bound it and refuses it
    const auto [base, edge] = narrowPocket();
    ASSERT_FALSE(edge.isNull());
    const TopoDS_Shape corner = BRepPrimAPI_MakeBox(gp_Pnt(5, 5, 5), 10, 1.5, 2).Shape();
    const TopoDS_Shape cylinder
        = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(4, 7, 7), gp::DX()), 2, 12).Shape();
    const TopoDS_Shape round = BRepAlgoAPI_Cut(corner, cylinder).Shape();
    Part::TopoShape result(BRepAlgoAPI_Fuse(base.getShape(), round).Shape(), 1L);
    ASSERT_TRUE(result.isValid());

    EXPECT_EQ(Part::filledPocket(result, base, {edge}, 2.0), "");
    EXPECT_NE(Part::filledPocket(result, base, {edge}), "");
}

TEST_F(CheckDressUpTest, aBlindPocketFilledWholeFillsARecess)
{
    // The same pocket filled whole up to its top, as OCCT fills a recess whose opening it covers
    // (ops#393): the fill lies on the opposite wall beside the floor too, but reaches 15 up it,
    // past the round's reach (PR review r2 of the clip, the blind pocket)
    const auto [base, edge] = narrowPocket();
    ASSERT_FALSE(edge.isNull());
    const TopoDS_Shape fill = BRepPrimAPI_MakeBox(gp_Pnt(5, 5, 5), 10, 1.5, 15).Shape();
    Part::TopoShape result(BRepAlgoAPI_Fuse(base.getShape(), fill).Shape(), 1L);
    ASSERT_TRUE(result.isValid());

    const std::string why = Part::filledPocket(result, base, {edge}, 2.0);
    EXPECT_EQ(why.rfind("fills a recess of the base next to Edge", 0), 0U) << why;
}

TEST_F(CheckDressUpTest, theFeaturesLimitNeverFailsTheCheck)
{
    // ops#1564 N6: the check's Booleans, stopped by the feature's limit or not started for it, are
    // built as before, to their end: the same verdict, nothing noted as a stop, and no error (a
    // feature that builds today may not start to fail)
    const auto [base, edge] = narrowPocket();
    ASSERT_FALSE(edge.isNull());
    const TopoDS_Shape fill = BRepPrimAPI_MakeBox(gp_Pnt(5, 5, 5), 10, 1.5, 15).Shape();
    Part::TopoShape result(BRepAlgoAPI_Fuse(base.getShape(), fill).Shape(), 1L);
    ASSERT_TRUE(result.isValid());
    const std::string unlimited = Part::filledPocket(result, base, {edge}, 2.0);
    ASSERT_FALSE(unlimited.empty());

    struct Limit
    {
        ParameterGrp::handle group = App::GetApplication().GetParameterGroupByPath(
            "User parameter:BaseApp/Preferences/Mod/Part/General"
        );
        double was = group->GetFloat("GeometryTimeLimit", 300.0);
        Limit()
        {
            group->SetFloat("GeometryTimeLimit", 1e-6);
        }
        ~Limit()
        {
            group->SetFloat("GeometryTimeLimit", was);
        }
    } limit;
    std::string limited;
    std::string fired;
    {
        Part::KernelBudget::Scope scope(true);
        EXPECT_NO_THROW(limited = Part::filledPocket(result, base, {edge}, 2.0));
        fired = scope.fired();
    }
    EXPECT_EQ(limited, unlimited);
    EXPECT_TRUE(fired.empty()) << fired;
}
// ---------------------------------------------------------------------------------------------
// healSliverCorners(): the corners a Boolean leaves open beside a sliver (ops#640, FSLC rb50/51).
// Designed shapes only: a wheel in the proportions of FSLC's grip ring, whose closed form is its
// outline's arcs.

namespace
{

constexpr double wheelRoot = 82.345905;
constexpr double wheelFlank = 0.4;
constexpr double wheelHalf = 0.068 * std::numbers::pi / 180;
constexpr double wheelPitch = 2 * std::numbers::pi / 229;

gp_Pnt wheelAt(double radius, double angle, double z = 0.0)
{
    return gp_Pnt(radius * std::cos(angle), radius * std::sin(angle), z);
}

double wheelReach()
{
    return 2 * std::asin(wheelFlank / 2 / wheelRoot);
}

/// The wheel of the fillet's gtest (gripWheel() in FilletFallback.cpp): a prism of an outline of
/// arcs, root R 82.345905, and per grip two flanks of radius 0.4 centred on the root circle under
/// a tip arc. With a slip, each root corner's vertex stands on the root circle that far beyond the
/// flank's circle, with the tolerance: the root arc ends at the vertex, the flank arc beside it,
/// and the prism's vertical edge stands the slip off the flank's cylinder, as a pad's fuse leaves
/// FSLC's grips
TopoDS_Shape slippedWheel(int grips, double height, double slip, double tolerance)
{
    auto corner = [tolerance](const gp_Pnt& point) {
        TopoDS_Vertex vertex;
        BRep_Builder().MakeVertex(vertex, point, tolerance);
        return vertex;
    };
    auto arc = [](const gp_Pnt& centre,
                  double radius,
                  const TopoDS_Vertex& from,
                  const TopoDS_Vertex& to) {
        return BRepBuilderAPI_MakeEdge(gp_Circ(gp_Ax2(centre, gp::DZ()), radius), from, to).Edge();
    };
    const double reach = wheelReach();
    const double turned = slip / wheelRoot;
    const TopoDS_Vertex first = corner(wheelAt(wheelRoot, -wheelHalf - reach - turned));
    TopoDS_Vertex foot = first;
    BRepBuilderAPI_MakeWire wire;
    for (int k = 0; k < grips; ++k) {
        const double a = k * wheelPitch;
        const TopoDS_Vertex rise = corner(wheelAt(wheelRoot + wheelFlank, a - wheelHalf));
        const TopoDS_Vertex fall = corner(wheelAt(wheelRoot + wheelFlank, a + wheelHalf));
        const TopoDS_Vertex land = corner(wheelAt(wheelRoot, a + wheelHalf + reach + turned));
        const TopoDS_Vertex next = k + 1 == grips
            ? first
            : corner(wheelAt(wheelRoot, a + wheelPitch - wheelHalf - reach - turned));
        wire.Add(arc(wheelAt(wheelRoot, a - wheelHalf), wheelFlank, foot, rise));
        wire.Add(arc(gp_Pnt(), wheelRoot + wheelFlank, rise, fall));
        wire.Add(arc(wheelAt(wheelRoot, a + wheelHalf), wheelFlank, fall, land));
        wire.Add(arc(gp_Pnt(), wheelRoot, land, next));
        foot = next;
    }
    const TopoDS_Face face = BRepBuilderAPI_MakeFace(wire.Wire()).Face();
    // Without locations: a sweep uses one vertex and one arc for the bottom and the top
    ShapeUpgrade_RemoveLocations unshared;
    unshared.Remove(BRepPrimAPI_MakePrism(face, gp_Vec(0, 0, height)).Shape());
    return unshared.GetResult();
}

/// Twice the area an arc sweeps about the origin, counter-clockwise from one point to the other
double sweptTwice(const gp_Pnt& centre, double radius, const gp_Pnt& from, const gp_Pnt& to)
{
    double turn = std::atan2(to.Y() - centre.Y(), to.X() - centre.X())
        - std::atan2(from.Y() - centre.Y(), from.X() - centre.X());
    while (turn <= 0) {
        turn += 2 * std::numbers::pi;
    }
    return radius * radius * turn + centre.X() * (to.Y() - from.Y())
        - centre.Y() * (to.X() - from.X());
}

/// The wheel's outline's area in closed form: its arcs between the corners where their circles
/// cross
double wheelArea(int grips)
{
    const double reach = wheelReach();
    double twice = 0.0;
    for (int k = 0; k < grips; ++k) {
        const double a = k * wheelPitch;
        const gp_Pnt foot = wheelAt(wheelRoot, a - wheelHalf - reach);
        const gp_Pnt rise = wheelAt(wheelRoot + wheelFlank, a - wheelHalf);
        const gp_Pnt fall = wheelAt(wheelRoot + wheelFlank, a + wheelHalf);
        const gp_Pnt land = wheelAt(wheelRoot, a + wheelHalf + reach);
        const gp_Pnt next = wheelAt(
            wheelRoot,
            (k + 1 == grips ? 0.0 : a + wheelPitch) - wheelHalf - reach
        );
        twice += sweptTwice(wheelAt(wheelRoot, a - wheelHalf), wheelFlank, foot, rise);
        twice += sweptTwice(gp_Pnt(), wheelRoot + wheelFlank, rise, fall);
        twice += sweptTwice(wheelAt(wheelRoot, a + wheelHalf), wheelFlank, fall, land);
        twice += sweptTwice(gp_Pnt(), wheelRoot, land, next);
    }
    return twice / 2;
}

TopoDS_Face faceAtHeight(const TopoDS_Shape& shape, double height)
{
    for (TopExp_Explorer it(shape, TopAbs_FACE); it.More(); it.Next()) {
        BRepAdaptor_Surface surface(TopoDS::Face(it.Current()));
        if (surface.GetType() == GeomAbs_Plane
            && std::abs(surface.Plane().Location().Z() - height) < 1e-9) {
            return TopoDS::Face(it.Current());
        }
    }
    return {};
}

/// The area the face's edges bound, as OCCT's measures read it: along each edge's circle between
/// its range's ends (exact for arcs; a gap between two edges' ends is left out)
double areaAlongEdges(const TopoDS_Face& face)
{
    double twice = 0.0;
    for (TopExp_Explorer it(face, TopAbs_EDGE); it.More(); it.Next()) {
        const TopoDS_Edge edge = TopoDS::Edge(it.Current());
        BRepAdaptor_Curve curve(edge);
        if (curve.GetType() != GeomAbs_Circle) {
            ADD_FAILURE() << "an edge that is no arc";
            return 0.0;
        }
        const gp_Circ circle = curve.Circle();
        const gp_Pnt from = curve.Value(curve.FirstParameter());
        const gp_Pnt to = curve.Value(curve.LastParameter());
        const double swept = sweptTwice(circle.Location(), circle.Radius(), from, to);
        twice += edge.Orientation() == TopAbs_REVERSED ? -swept : swept;
    }
    return std::abs(twice) / 2;
}

/// The farthest any edge's end stands from its vertex, in space and on each of its faces (of
/// one kind of surface, if given)
double widestGap(const TopoDS_Shape& shape, GeomAbs_SurfaceType only = GeomAbs_OtherSurface)
{
    double widest = 0.0;
    for (TopExp_Explorer faces(shape, TopAbs_FACE); faces.More(); faces.Next()) {
        const TopoDS_Face face = TopoDS::Face(faces.Current());
        BRepAdaptor_Surface surface(face, false);
        if (only != GeomAbs_OtherSurface && surface.GetType() != only) {
            continue;
        }
        for (TopExp_Explorer it(face, TopAbs_EDGE); it.More(); it.Next()) {
            const TopoDS_Edge edge = TopoDS::Edge(it.Current().Oriented(TopAbs_FORWARD));
            if (BRep_Tool::Degenerated(edge)) {
                continue;
            }
            TopoDS_Vertex from;
            TopoDS_Vertex to;
            TopExp::Vertices(edge, from, to);
            BRepAdaptor_Curve curve(edge);
            double first = 0.0;
            double last = 0.0;
            const Handle(Geom2d_Curve) onFace = BRep_Tool::CurveOnSurface(edge, face, first, last);
            const gp_Pnt2d uvFrom = onFace->Value(first);
            const gp_Pnt2d uvTo = onFace->Value(last);
            for (const auto& [vertex, inSpace, uv] :
                 {std::make_tuple(from, curve.Value(curve.FirstParameter()), uvFrom),
                  std::make_tuple(to, curve.Value(curve.LastParameter()), uvTo)}) {
                const gp_Pnt point = BRep_Tool::Pnt(vertex);
                widest = std::max(widest, point.Distance(inSpace));
                widest = std::max(widest, point.Distance(surface.Value(uv.X(), uv.Y())));
            }
        }
    }
    return widest;
}

/// The farthest a straight edge between two cylinders stands from either
double widestStandOff(const TopoDS_Shape& shape)
{
    TopTools_IndexedDataMapOfShapeListOfShape facesOf;
    TopExp::MapShapesAndUniqueAncestors(shape, TopAbs_EDGE, TopAbs_FACE, facesOf);
    double widest = 0.0;
    for (int i = 1; i <= facesOf.Extent(); ++i) {
        BRepAdaptor_Curve curve(TopoDS::Edge(facesOf.FindKey(i)));
        if (curve.GetType() != GeomAbs_Line) {
            continue;
        }
        const gp_Pnt point = curve.Value((curve.FirstParameter() + curve.LastParameter()) / 2);
        for (const auto& face : facesOf(i)) {
            BRepAdaptor_Surface surface(TopoDS::Face(face), false);
            if (surface.GetType() == GeomAbs_Cylinder) {
                const gp_Cylinder cylinder = surface.Cylinder();
                widest = std::max(
                    widest,
                    std::abs(gp_Lin(cylinder.Axis()).Distance(point) - cylinder.Radius())
                );
            }
        }
    }
    return widest;
}

std::string written(const TopoDS_Shape& shape)
{
    std::ostringstream out;
    BRepTools::Write(shape, out);
    return out.str();
}

}  // namespace

class SliverCornersTest: public ::testing::Test
{
protected:
    static void SetUpTestSuite()
    {
        tests::initApplication();
    }

    static constexpr int grips = 4;
    static constexpr double height = 3.0;
    static constexpr double slip = 1.2e-6;
    static constexpr double tolerance = 1.3e-6;
};

TEST_F(SliverCornersTest, aSlippedCornerIsClosedAtItsCirclesCrossing)
{
    const TopoDS_Shape wheel = slippedWheel(grips, height, slip, tolerance);
    ASSERT_TRUE(BRepCheck_Analyzer(wheel).IsValid());
    const double area = wheelArea(grips);

    // As built: each of the 8 root corners is open by the slip, on both rims, and its vertical
    // edge stands the slip off the flank's cylinder. Along its edges the top face is short of the
    // outline by half the root radius times the slip at each corner
    EXPECT_GT(widestGap(wheel), 0.9 * slip);
    EXPECT_GT(widestStandOff(wheel), 0.9 * slip);
    const double shortBy = area - areaAlongEdges(faceAtHeight(wheel, height));
    EXPECT_NEAR(shortBy, 2 * grips * wheelRoot * slip / 2, 0.1 * 2 * grips * wheelRoot * slip / 2);

    const Part::SliverHeal heal = Part::healSliverCorners(wheel, {});
    EXPECT_FALSE(heal.undone);
    EXPECT_EQ(heal.edges, 2 * grips);          // each root corner's vertical edge
    EXPECT_EQ(heal.vertices, 2 * 2 * grips);   // its vertex on each rim
    EXPECT_TRUE(BRepCheck_Analyzer(wheel).IsValid());

    // Healed: no edge end further than 1e-7 from its vertex, no vertical edge off its cylinders,
    // the vertices at the corners in closed form, and the area and volume at the closed form
    EXPECT_LT(widestGap(wheel), 1e-7);
    EXPECT_LT(widestStandOff(wheel), 1e-9);
    for (double z : {0.0, height}) {
        EXPECT_NEAR(areaAlongEdges(faceAtHeight(wheel, z)), area, 1e-9);
    }
    const double reach = wheelReach();
    for (int k = 0; k < grips; ++k) {
        for (double side : {-1.0, 1.0}) {
            const gp_Pnt corner
                = wheelAt(wheelRoot, k * wheelPitch + side * (wheelHalf + reach), height);
            double nearest = 1.0;
            double itsTolerance = 0.0;
            for (TopExp_Explorer it(wheel, TopAbs_VERTEX); it.More(); it.Next()) {
                const TopoDS_Vertex vertex = TopoDS::Vertex(it.Current());
                const double away = BRep_Tool::Pnt(vertex).Distance(corner);
                if (away < nearest) {
                    nearest = away;
                    itsTolerance = BRep_Tool::Tolerance(vertex);
                }
            }
            EXPECT_LT(nearest, 1e-9);
            EXPECT_LE(itsTolerance, 1.01e-7);  // down to what its edges need
        }
    }
    EXPECT_NEAR(Part::MassProperties::area(faceAtHeight(wheel, height), true), area, 1e-6);
    EXPECT_NEAR(Part::MassProperties::volume(wheel, true), area * height, 1e-5);
}

TEST_F(SliverCornersTest, aGapWiderThanItsToleranceIsNotClosed)
{
    // Must-fail control: the same wheel, one corner's vertical edge and its vertices claiming
    // 1e-7. That corner is beyond its tolerance: the shape was invalid there before, the heal
    // doesn't read it, and the faces it shares with its neighbours still fail the check. So
    // nothing is closed silently: the whole heal is undone
    const TopoDS_Shape wheel = slippedWheel(grips, height, slip, tolerance);
    TopoDS_Edge claimed;
    for (TopExp_Explorer it(wheel, TopAbs_EDGE); it.More() && claimed.IsNull(); it.Next()) {
        BRepAdaptor_Curve curve(TopoDS::Edge(it.Current()));
        if (curve.GetType() == GeomAbs_Line) {
            claimed = TopoDS::Edge(it.Current());
        }
    }
    ASSERT_FALSE(claimed.IsNull());
    ShapeFix_ShapeTolerance().SetTolerance(claimed, 1e-7);
    ASSERT_FALSE(BRepCheck_Analyzer(wheel).IsValid());
    const std::string before = written(wheel);

    const Part::SliverHeal heal = Part::healSliverCorners(wheel, {});
    EXPECT_TRUE(heal.undone);
    EXPECT_EQ(heal.edges, 0);
    EXPECT_EQ(heal.vertices, 0);
    EXPECT_EQ(written(wheel), before);
    EXPECT_GT(widestGap(wheel), 0.9 * slip);
    EXPECT_GT(widestStandOff(wheel), 0.9 * slip);
}

TEST_F(SliverCornersTest, aSubShapeUsedAtTwoPlacesStays)
{
    // A sweep's prism uses one vertex and one arc for its bottom and its top, under two
    // locations: a change to one would change the other, so neither is changed
    auto corner = [](const gp_Pnt& point) {
        TopoDS_Vertex vertex;
        BRep_Builder().MakeVertex(vertex, point, tolerance);
        return vertex;
    };
    // a quarter disc whose arc's first vertex stands the slip beyond the arc's end on the x axis
    const double radius = 10.0;
    const TopoDS_Vertex centre = corner(gp_Pnt());
    const TopoDS_Vertex onX = corner(gp_Pnt(radius + slip, 0, 0));
    const TopoDS_Vertex onY = corner(gp_Pnt(0, radius, 0));
    BRepBuilderAPI_MakeWire wire;
    wire.Add(BRepBuilderAPI_MakeEdge(centre, onX).Edge());
    wire.Add(BRepBuilderAPI_MakeEdge(gp_Circ(gp::XOY(), radius), onX, onY).Edge());
    wire.Add(BRepBuilderAPI_MakeEdge(onY, centre).Edge());
    const TopoDS_Shape swept
        = BRepPrimAPI_MakePrism(BRepBuilderAPI_MakeFace(wire.Wire()).Face(), gp_Vec(0, 0, height))
              .Shape();
    ASSERT_GT(widestStandOff(swept), 0.9 * slip);
    ShapeFix_ShapeTolerance().SetTolerance(swept, tolerance);  // every edge may move, by its tolerance
    const std::string before = written(swept);
    const Part::SliverHeal heal = Part::healSliverCorners(swept, {});
    EXPECT_EQ(heal.vertices, 0);
    EXPECT_FALSE(heal.undone);
    EXPECT_GT(widestGap(swept), 0.9 * slip);
    // its wall edge is its own, and moves onto the cylinder; the shared vertices and arcs stay
    EXPECT_EQ(heal.edges, 1);
    EXPECT_LT(widestStandOff(swept), 1e-9);
    EXPECT_NE(written(swept), before);
    EXPECT_TRUE(BRepCheck_Analyzer(swept).IsValid());
}

TEST_F(SliverCornersTest, aSlipBeyondEveryToleranceStaysOpen)
{
    // Must-fail control: vertices and edges that claim 1e-7 over a slip of 1.2e-6
    const TopoDS_Shape wheel = slippedWheel(grips, height, slip, tolerance);
    ShapeFix_ShapeTolerance().SetTolerance(wheel, 1e-7);
    const std::string before = written(wheel);
    const Part::SliverHeal heal = Part::healSliverCorners(wheel, {});
    EXPECT_EQ(heal.edges, 0);
    EXPECT_EQ(heal.vertices, 0);
    EXPECT_EQ(written(wheel), before);
}

TEST_F(SliverCornersTest, aCleanShapeIsLeftBitForBit)
{
    const TopoDS_Shape wheel = slippedWheel(grips, height, 0.0, 1e-7);
    const std::string before = written(wheel);
    const Part::SliverHeal heal = Part::healSliverCorners(wheel, {});
    EXPECT_EQ(heal.edges, 0);
    EXPECT_EQ(heal.vertices, 0);
    EXPECT_FALSE(heal.undone);
    EXPECT_EQ(written(wheel), before);
}

TEST_F(SliverCornersTest, anInputsOwnGapStays)
{
    // The Boolean reuses the inputs' untouched edges and vertices: what is also in an input is
    // never changed
    const TopoDS_Shape wheel = slippedWheel(grips, height, slip, tolerance);
    const std::string before = written(wheel);
    const Part::SliverHeal heal = Part::healSliverCorners(wheel, {Part::TopoShape(wheel)});
    EXPECT_EQ(heal.edges, 0);
    EXPECT_EQ(heal.vertices, 0);
    EXPECT_EQ(written(wheel), before);
}

TEST_F(SliverCornersTest, besideAnInputsFaceOnlyTheNewSideIsClosed)
{
    // The top face as an input: its arcs and vertices are the input's own and stay bit for bit.
    // The walls' edges are new and move; the bottom corners close, the top ones stay open
    const TopoDS_Shape wheel = slippedWheel(grips, height, slip, tolerance);
    const TopoDS_Face top = faceAtHeight(wheel, height);
    const std::string before = written(top);
    const Part::SliverHeal heal = Part::healSliverCorners(wheel, {Part::TopoShape(top)});
    EXPECT_FALSE(heal.undone);
    EXPECT_EQ(heal.edges, 2 * grips);
    EXPECT_EQ(heal.vertices, 2 * grips);
    EXPECT_EQ(written(top), before);
    EXPECT_LT(widestStandOff(wheel), 1e-9);
    EXPECT_NEAR(areaAlongEdges(faceAtHeight(wheel, 0.0)), wheelArea(grips), 1e-9);
    EXPECT_TRUE(BRepCheck_Analyzer(wheel).IsValid());
}

TEST_F(SliverCornersTest, aPlacedShapeIsClosedWhereItStands)
{
    // The same wheel under a location (turned about a skew axis and moved): edges, faces and
    // vertices all carry it
    gp_Trsf turn;
    turn.SetRotation(gp_Ax1(gp_Pnt(3, -2, 5), gp_Dir(1, 2, 3)), 0.7);
    gp_Trsf shift;
    shift.SetTranslation(gp_Vec(40, -25, 12));
    const TopoDS_Shape wheel
        = slippedWheel(grips, height, slip, tolerance).Moved(TopLoc_Location(shift * turn));
    ASSERT_GT(widestStandOff(wheel), 0.9 * slip);
    const Part::SliverHeal heal = Part::healSliverCorners(wheel, {});
    EXPECT_FALSE(heal.undone);
    EXPECT_EQ(heal.edges, 2 * grips);
    EXPECT_EQ(heal.vertices, 2 * 2 * grips);
    EXPECT_LT(widestGap(wheel), 1e-7);
    EXPECT_LT(widestStandOff(wheel), 1e-9);
    EXPECT_TRUE(BRepCheck_Analyzer(wheel).IsValid());
    EXPECT_NEAR(Part::MassProperties::volume(wheel, true), wheelArea(grips) * height, 1e-5);
}

TEST_F(SliverCornersTest, aHealThatFailsTheCheckIsUndoneWhole)
{
    // The check's verdict stood in for: with a "no", every range, curve, point and tolerance is
    // put back, and the shape is the Boolean's bit for bit
    const TopoDS_Shape wheel = slippedWheel(grips, height, slip, tolerance);
    const std::string before = written(wheel);
    int faces = 0;
    const Part::SliverHeal heal
        = Part::healSliverCorners(wheel, {}, [&faces](const TopoDS_Shape& touched) {
              for (TopExp_Explorer it(touched, TopAbs_FACE); it.More(); it.Next()) {
                  ++faces;
              }
              return false;
          });
    EXPECT_TRUE(heal.undone);
    EXPECT_EQ(heal.edges, 0);
    EXPECT_EQ(heal.vertices, 0);
    EXPECT_GT(faces, 0);
    EXPECT_EQ(written(wheel), before);
    EXPECT_GT(widestGap(wheel), 0.9 * slip);
}

namespace
{

/// A grip cell as FSLC's sketch has it (gap.py of mitre 4): its base arc on the root circle, at
/// each foot a radial line `dip` long inwards, and the flank arc from the line's inner end, so
/// that the flank's circle crosses the root circle a hair beside the line: the sliver
TopoDS_Shape gripCell(int k, double cellHeight, double dip, double gap)
{
    const double a = k * wheelPitch;
    const double reach = wheelReach();
    auto inner = [dip](double centreAngle, double side) {
        const double rho = wheelRoot - dip;
        const double x = (wheelRoot * wheelRoot + rho * rho - wheelFlank * wheelFlank)
            / (2 * wheelRoot);
        const double up = std::sqrt(rho * rho - x * x);
        const gp_Vec u(std::cos(centreAngle), std::sin(centreAngle), 0);
        const gp_Vec t(-u.Y(), u.X(), 0);
        return gp_Pnt((u * x + t * (side * up)).XYZ());
    };
    const gp_Pnt c1 = wheelAt(wheelRoot, a - wheelHalf);
    const gp_Pnt c2 = wheelAt(wheelRoot, a + wheelHalf);
    const gp_Pnt s1 = inner(a - wheelHalf, -1);
    const gp_Pnt s2 = inner(a + wheelHalf, 1);
    const gp_Pnt l1 = wheelAt(wheelRoot, a - wheelHalf - reach + gap / wheelRoot);
    const gp_Pnt l2 = wheelAt(wheelRoot, a + wheelHalf + reach - gap / wheelRoot);
    const gp_Pnt rise = wheelAt(wheelRoot + wheelFlank, a - wheelHalf);
    const gp_Pnt fall = wheelAt(wheelRoot + wheelFlank, a + wheelHalf);
    auto arc = [](const gp_Pnt& centre, double radius, const gp_Pnt& from, const gp_Pnt& to) {
        return BRepBuilderAPI_MakeEdge(gp_Circ(gp_Ax2(centre, gp::DZ()), radius), from, to).Edge();
    };
    BRepBuilderAPI_MakeWire wire;
    wire.Add(arc(gp_Pnt(), wheelRoot, l1, l2));
    wire.Add(BRepBuilderAPI_MakeEdge(l2, s2).Edge());
    wire.Add(TopoDS::Edge(arc(c2, wheelFlank, fall, s2).Reversed()));   // s2 -> fall, clockwise about c2
    wire.Add(TopoDS::Edge(arc(gp_Pnt(), wheelRoot + wheelFlank, rise, fall).Reversed()));
    wire.Add(TopoDS::Edge(arc(c1, wheelFlank, s1, rise).Reversed()));
    wire.Add(BRepBuilderAPI_MakeEdge(s1, l1).Edge());
    const TopoDS_Face face = BRepBuilderAPI_MakeFace(wire.Wire()).Face();
    return BRepPrimAPI_MakePrism(face, gp_Vec(0, 0, cellHeight)).Shape();
}

}  // namespace

TEST_F(SliverCornersTest, aFuseThatLeavesSliverGapsIsClosedOnlyWithTheSwitchOn)
{
    // A disc fused with four grip cells, as FSLC's pad fuses its 229: each cell's foot line stands
    // 1.2e-6 beside where its flank's circle crosses the root circle, and the fuse merges the two
    // into one vertex at the line's end. The closed form: the disc, and the wheel's outline
    // beyond it, times the height
    const double cellHeight = 7.55;
    const double gap = 1.2e-6;
    const double disc = std::numbers::pi * wheelRoot * wheelRoot;
    const double expected = wheelArea(grips) * cellHeight;
    ASSERT_GT(expected, disc * cellHeight);
    auto fuse = [&]() {
        std::vector<Part::TopoShape> shapes;
        shapes.emplace_back(BRepPrimAPI_MakeCylinder(wheelRoot, cellHeight).Shape());
        for (int k = 0; k < grips; ++k) {
            shapes.emplace_back(gripCell(k, cellHeight, 1e-3, gap));
            EXPECT_TRUE(BRepCheck_Analyzer(shapes.back().getShape()).IsValid());
        }
        std::vector<std::string> before;
        for (const auto& shape : shapes) {
            before.push_back(written(shape.getShape()));
        }
        Part::TopoShape fused;
        fused.makeElementBoolean(Part::OpCodes::Fuse, shapes, nullptr, -1.0);  // the pad's fuzzy
        // the inputs are the document's own shapes: bit for bit as they were, heal or not
        for (std::size_t k = 0; k < shapes.size(); ++k) {
            EXPECT_EQ(written(shapes[k].getShape()), before[k]) << "input " << k;
        }
        return fused.getShape();
    };
    const auto group = App::GetApplication().GetParameterGroupByPath(
        "User parameter:BaseApp/Preferences/Mod/Part/Boolean"
    );
    struct Restore
    {
        ParameterGrp::handle group;
        ~Restore()
        {
            group->RemoveBool("HealSliverCorners");
        }
    } restore {group};

    // Off (the default; skipped where the environment switches it on for a whole run): the walls'
    // edges stand the gap off the flanks' cylinders, and the body measures short by the walls'
    // strips: 8 corners of half the root radius times the gap, over the height, two thirds of it
    group->RemoveBool("HealSliverCorners");
    if (Part::healSliverCornersEnabled()) {
        std::cout << "the environment switches the heal on: the off half is not run" << std::endl;
    }
    if (!Part::healSliverCornersEnabled()) {
        const TopoDS_Shape open = fuse();
        EXPECT_TRUE(BRepCheck_Analyzer(open).IsValid());
        EXPECT_GT(widestStandOff(open), 0.9 * gap);
        EXPECT_GT(widestGap(open, GeomAbs_Cylinder), 0.9 * gap);
        const double strips = 2 * grips * (wheelRoot * gap / 2) * cellHeight * 2 / 3;
        EXPECT_NEAR(Part::MassProperties::volume(open, true) - expected, -strips, 0.05 * strips);
    }

    // On: every wall edge on its two cylinders, every wall and rim corner closed, the body valid
    // and at the closed form. (The sliver's own line, inside the top and bottom faces, still ends
    // at the old corner, under the vertex's tolerance: it bounds nothing)
    group->SetBool("HealSliverCorners", true);
    if (!Part::healSliverCornersEnabled()) {
        std::cout << "the environment switches the heal off: the on half is not run" << std::endl;
    }
    if (Part::healSliverCornersEnabled()) {
        const TopoDS_Shape closed = fuse();
        EXPECT_TRUE(BRepCheck_Analyzer(closed).IsValid());
        EXPECT_LT(widestStandOff(closed), 1e-9);
        EXPECT_LT(widestGap(closed, GeomAbs_Cylinder), 1e-7);
        EXPECT_NEAR(Part::MassProperties::volume(closed, true), expected, 1e-6);
        EXPECT_NEAR(Part::MassProperties::volume(closed), expected, 1e-6);
    }
}

// ---------------------------------------------------------------------------------------------
// removeSpotFaces(): the corner triangle a fuse leaves where its inputs miss by a hair (ops#1223 E1)

namespace
{

/// The box [0, 10]^3, placed
TopoDS_Shape spotBase(const gp_Trsf& place = gp_Trsf())
{
    return BRepPrimAPI_MakeBox(gp_Pnt(0, 0, 0), 10, 10, 10).Shape().Moved(TopLoc_Location(place));
}

/// A prism 5 high on z = 10 over the square [-1, 11]^2 less the corner beyond the line through
/// (10 - a, 10) and (10, 10 - b): fused into the box, it leaves of the box's top the triangle
/// (10, 10), (10 - a, 10), (10, 10 - b), whose corner (10, 10, 10) is the box's own vertex
TopoDS_Shape spotTool(double a, double b, double bottom = 10, const gp_Trsf& place = gp_Trsf())
{
    // the line x / a + y / b = 10 / a + 10 / b - 1 meets x = 11 and y = 11
    const double c = 10 / a + 10 / b - 1;
    const gp_Pnt right(11, b * (c - 11 / a), bottom);
    const gp_Pnt top(a * (c - 11 / b), 11, bottom);
    BRepBuilderAPI_MakePolygon polygon;
    polygon.Add(gp_Pnt(-1, -1, bottom));
    polygon.Add(gp_Pnt(11, -1, bottom));
    polygon.Add(right);
    polygon.Add(top);
    polygon.Add(gp_Pnt(-1, 11, bottom));
    polygon.Close();
    const TopoDS_Face face = BRepBuilderAPI_MakeFace(polygon.Wire()).Face();
    return BRepPrimAPI_MakePrism(face, gp_Vec(0, 0, 15 - bottom)).Shape().Moved(
        TopLoc_Location(place)
    );
}

/// Sets the switch for the test's life; whether the environment overrides it is asked per use
struct SpotSwitch
{
    ParameterGrp::handle group = App::GetApplication().GetParameterGroupByPath(
        "User parameter:BaseApp/Preferences/Mod/Part/Boolean"
    );
    explicit SpotSwitch(bool on)
    {
        group->SetBool("RemoveSpotFaces", on);
    }
    ~SpotSwitch()
    {
        group->RemoveBool("RemoveSpotFaces");
    }
};

Part::TopoShape spotBoolean(const char* op, const TopoDS_Shape& base, const TopoDS_Shape& tool)
{
    std::vector<Part::TopoShape> shapes {Part::TopoShape(base, 1L), Part::TopoShape(tool, 2L)};
    Part::TopoShape result(3L);
    result.makeElementBoolean(op, shapes, nullptr, 0.0);
    return result;
}

int countOf(const TopoDS_Shape& shape, TopAbs_ShapeEnum type)
{
    TopTools_IndexedMapOfShape map;
    TopExp::MapShapes(shape, type, map);
    return map.Extent();
}

/// Faces whose box is under 1e-3 across
int tinyFaces(const TopoDS_Shape& shape)
{
    int tiny = 0;
    for (TopExp_Explorer it(shape, TopAbs_FACE); it.More(); it.Next()) {
        Bnd_Box box;
        BRepBndLib::Add(it.Current(), box, false);
        if (std::sqrt(box.SquareExtent()) < 1e-3) {
            ++tiny;
        }
    }
    return tiny;
}

/// The vertices within `reach` of the point
std::vector<TopoDS_Vertex> verticesNear(const TopoDS_Shape& shape, const gp_Pnt& point, double reach)
{
    std::vector<TopoDS_Vertex> close;
    TopTools_IndexedMapOfShape map;
    TopExp::MapShapes(shape, TopAbs_VERTEX, map);
    for (int i = 1; i <= map.Extent(); ++i) {
        const TopoDS_Vertex vertex = TopoDS::Vertex(map(i));
        if (BRep_Tool::Pnt(vertex).Distance(point) <= reach) {
            close.push_back(vertex);
        }
    }
    return close;
}

std::set<std::string> mappedNames(const Part::TopoShape& shape)
{
    std::set<std::string> names;
    for (const auto& element : shape.getElementMap()) {
        names.insert(element.name.toString());
    }
    return names;
}

/// The farthest an edge's end, in space or on one of its faces, lies outside its vertex's
/// tolerance (negative: every end inside)
double worstEnd(const TopoDS_Shape& shape)
{
    double worst = -1.0;
    TopTools_IndexedDataMapOfShapeListOfShape facesOf;
    TopExp::MapShapesAndUniqueAncestors(shape, TopAbs_EDGE, TopAbs_FACE, facesOf);
    for (int i = 1; i <= facesOf.Extent(); ++i) {
        const TopoDS_Edge edge = TopoDS::Edge(facesOf.FindKey(i));
        if (BRep_Tool::Degenerated(edge)) {
            continue;
        }
        TopoDS_Vertex first;
        TopoDS_Vertex last;
        TopExp::Vertices(edge, first, last);
        std::vector<BRepAdaptor_Curve> curves {BRepAdaptor_Curve(edge)};
        for (const auto& face : facesOf(i)) {
            curves.emplace_back(edge, TopoDS::Face(face));
        }
        for (const auto& curve : curves) {
            worst = std::max(
                worst,
                curve.Value(curve.FirstParameter()).Distance(BRep_Tool::Pnt(first))
                    - BRep_Tool::Tolerance(first)
            );
            worst = std::max(
                worst,
                curve.Value(curve.LastParameter()).Distance(BRep_Tool::Pnt(last))
                    - BRep_Tool::Tolerance(last)
            );
        }
    }
    return worst;
}

double largestEdgeTolerance(const TopoDS_Shape& shape)
{
    double largest = 0.0;
    for (TopExp_Explorer it(shape, TopAbs_EDGE); it.More(); it.Next()) {
        largest = std::max(largest, BRep_Tool::Tolerance(TopoDS::Edge(it.Current())));
    }
    return largest;
}

/// How far a spot's removal may move the computed volume: the tool's slanted face reaches the
/// kept corner only within tolerance, and the volume integral, which follows each face's outline
/// in the face's own parameters, misses that gap (about e * sqrt(2)) times the face's size
/// (measured: 2.95 e for the box's spot, wherever the box is placed)
double spotVolumeSlack(double e)
{
    return 10 * e;
}

/// The result's edge between the two points, each within 1e-3
TopoDS_Edge edgeBetween(const TopoDS_Shape& shape, const gp_Pnt& from, const gp_Pnt& to)
{
    for (TopExp_Explorer it(shape, TopAbs_EDGE); it.More(); it.Next()) {
        const TopoDS_Edge edge = TopoDS::Edge(it.Current());
        TopoDS_Vertex first;
        TopoDS_Vertex last;
        TopExp::Vertices(edge, first, last);
        const gp_Pnt a = BRep_Tool::Pnt(first);
        const gp_Pnt b = BRep_Tool::Pnt(last);
        if ((a.Distance(from) < 1e-3 && b.Distance(to) < 1e-3)
            || (a.Distance(to) < 1e-3 && b.Distance(from) < 1e-3)) {
            return edge;
        }
    }
    return {};
}

bool environmentSetsSpots()
{
    return Part::spotFacesMode() != Part::SpotFaceMode::Remove
        || ([] {
               SpotSwitch off(false);
               return Part::spotFacesMode() != Part::SpotFaceMode::Off;
           })();
}

}  // namespace

class SpotFacesTest: public ::testing::Test
{
protected:
    static void SetUpTestSuite()
    {
        tests::initApplication();
    }

    void SetUp() override
    {
        if (environmentSetsSpots()) {
            GTEST_SKIP() << "FREECAD_CH_REMOVE_SPOT_FACES is set: the switch can't be tested";
        }
    }
};

TEST_F(SpotFacesTest, theSpotAtTheBoxCornerBecomesTheCornerVertex)
{
    // Legs 1e-5 and 2e-5, under 2.5e-5: Onshape has 12 faces and one vertex, at the corner
    // exactly (RB185). The box is the document's: bit for bit as it was
    for (double e : {1e-5, 2e-5}) {
        const TopoDS_Shape base = spotBase();
        const TopoDS_Shape tool = spotTool(e, e);
        const std::string before = written(base);
        Part::TopoShape off;
        {
            SpotSwitch sw(false);
            off = spotBoolean(Part::OpCodes::Fuse, base, tool);
        }
        SpotSwitch sw(true);
        const Part::TopoShape on = spotBoolean(Part::OpCodes::Fuse, base, tool);
        EXPECT_EQ(written(base), before) << e;
        EXPECT_EQ(countOf(off.getShape(), TopAbs_FACE), 13) << e;
        EXPECT_EQ(tinyFaces(off.getShape()), 1) << e;
        EXPECT_EQ(countOf(on.getShape(), TopAbs_FACE), 12) << e;
        EXPECT_EQ(countOf(on.getShape(), TopAbs_EDGE), 28) << e;
        EXPECT_EQ(countOf(on.getShape(), TopAbs_VERTEX), 18) << e;
        EXPECT_EQ(tinyFaces(on.getShape()), 0) << e;
        EXPECT_TRUE(BRepCheck_Analyzer(on.getShape()).IsValid()) << e;
        const auto corner = verticesNear(on.getShape(), gp_Pnt(10, 10, 10), 1e-3);
        ASSERT_EQ(corner.size(), 1U) << e;
        EXPECT_EQ(BRep_Tool::Pnt(corner[0]).Distance(gp_Pnt(10, 10, 10)), 0.0) << e;
        // A new vertex at the box's corner, whose tolerance reaches the ends the spot's edges
        // left (the box's own edges there are lengthened to it); the box keeps its own corner,
        // and no edge's tolerance grows
        EXPECT_GE(BRep_Tool::Tolerance(corner[0]), e) << e;
        EXPECT_LE(
            BRep_Tool::Tolerance(corner[0]),
            Part::spotFaceSize * std::numbers::sqrt2 * 1.01
        ) << e;
        const auto own = verticesNear(base, gp_Pnt(10, 10, 10), 1e-3);
        ASSERT_EQ(own.size(), 1U) << e;
        EXPECT_FALSE(own[0].IsSame(corner[0])) << e;
        EXPECT_LE(BRep_Tool::Tolerance(own[0]), 1e-7) << e;
        EXPECT_LE(worstEnd(on.getShape()), 0.0) << e;
        EXPECT_LE(largestEdgeTolerance(on.getShape()), largestEdgeTolerance(off.getShape())) << e;
    }
}

TEST_F(SpotFacesTest, theVolumeMovesOnlyByTheGap)
{
    for (double e : {1e-5, 2e-5}) {
        double off = 0.0;
        {
            SpotSwitch sw(false);
            off = Part::MassProperties::volume(
                spotBoolean(Part::OpCodes::Fuse, spotBase(), spotTool(e, e)).getShape()
            );
        }
        SpotSwitch sw(true);
        const Part::TopoShape on = spotBoolean(Part::OpCodes::Fuse, spotBase(), spotTool(e, e));
        ASSERT_EQ(countOf(on.getShape(), TopAbs_FACE), 12) << e;
        EXPECT_NEAR(Part::MassProperties::volume(on.getShape()), off, spotVolumeSlack(e)) << e;
    }
}

TEST_F(SpotFacesTest, aSpotPastOnshapesSizeStaysBitForBit)
{
    // Legs 3e-5: Onshape keeps the triangle (RB185); so does a 1e-3 one
    for (double e : {3e-5, 1e-3}) {
        const TopoDS_Shape base = spotBase();
        const TopoDS_Shape tool = spotTool(e, e);
        std::string off;
        {
            SpotSwitch sw(false);
            off = written(spotBoolean(Part::OpCodes::Fuse, base, tool).getShape());
        }
        SpotSwitch sw(true);
        const Part::TopoShape on = spotBoolean(Part::OpCodes::Fuse, base, tool);
        EXPECT_EQ(countOf(on.getShape(), TopAbs_FACE), 13) << e;
        EXPECT_EQ(written(on.getShape()), off) << e;
    }
}

TEST_F(SpotFacesTest, aThreeFourFiveSpotGoes)
{
    // Legs 2e-5 and 1.5e-5, the third edge 2.5e-5: under the legs' and the third edge's bounds
    SpotSwitch sw(true);
    const Part::TopoShape on = spotBoolean(Part::OpCodes::Fuse, spotBase(), spotTool(2e-5, 1.5e-5));
    EXPECT_EQ(countOf(on.getShape(), TopAbs_FACE), 12);
    EXPECT_EQ(tinyFaces(on.getShape()), 0);
    EXPECT_TRUE(BRepCheck_Analyzer(on.getShape()).IsValid());
    EXPECT_EQ(verticesNear(on.getShape(), gp_Pnt(10, 10, 10), 1e-3).size(), 1U);
}

TEST_F(SpotFacesTest, aPlacedSpotGoesToThePlacedCorner)
{
    gp_Trsf place;
    place.SetRotation(gp_Ax1(gp_Pnt(3, -2, 1), gp_Dir(1, 2, 3)), 0.7);
    place.SetTranslationPart(gp_Vec(5, -7, 11));
    SpotSwitch sw(true);
    const Part::TopoShape on
        = spotBoolean(Part::OpCodes::Fuse, spotBase(place), spotTool(1e-5, 1e-5, 10, place));
    EXPECT_EQ(countOf(on.getShape(), TopAbs_FACE), 12);
    EXPECT_TRUE(BRepCheck_Analyzer(on.getShape()).IsValid());
    const gp_Pnt corner = gp_Pnt(10, 10, 10).Transformed(place);
    const auto close = verticesNear(on.getShape(), corner, 1e-3);
    ASSERT_EQ(close.size(), 1U);
    EXPECT_LT(BRep_Tool::Pnt(close[0]).Distance(corner), 1e-12);
}

TEST_F(SpotFacesTest, aRemovalThatFailsTheCheckIsPutBackBitForBit)
{
    // OCCT's own fuse, outside makeElementBoolean; the check stood in for says no
    BRepAlgoAPI_Fuse fuse(spotBase(), spotTool(1e-5, 1e-5));
    ASSERT_TRUE(fuse.IsDone());
    const TopoDS_Shape result = fuse.Shape();
    const std::string before = written(result);
    int faces = 0;
    const Part::SpotFaces spots = Part::removeSpotFaces(
        result,
        {Part::TopoShape(fuse.Shape1()), Part::TopoShape(fuse.Shape2())},
        false,
        [&faces](const TopoDS_Shape& touched) {
            faces += countOf(touched, TopAbs_FACE);
            return false;
        }
    );
    EXPECT_TRUE(spots.undone);
    EXPECT_EQ(spots.removed, 0);
    EXPECT_GE(faces, 3);
    EXPECT_EQ(written(result), before);

    // and the same result, checked for real, loses its spot
    const Part::SpotFaces kept = Part::removeSpotFaces(
        result,
        {Part::TopoShape(fuse.Shape1()), Part::TopoShape(fuse.Shape2())}
    );
    // the box's corner, an input's, is replaced once the result is named
    EXPECT_EQ(kept.removed, 1);
    ASSERT_EQ(kept.corners.size(), 1U);
    const TopoDS_Shape done = Part::withSpotCorners(result, kept);
    EXPECT_EQ(countOf(done, TopAbs_FACE), 12);
    EXPECT_TRUE(BRepCheck_Analyzer(done).IsValid());
    EXPECT_LE(worstEnd(done), 0.0);
}

TEST_F(SpotFacesTest, logOnlyChangesNothing)
{
    BRepAlgoAPI_Fuse fuse(spotBase(), spotTool(1e-5, 1e-5));
    const TopoDS_Shape result = fuse.Shape();
    const std::string before = written(result);
    const Part::SpotFaces spots = Part::removeSpotFaces(
        result,
        {Part::TopoShape(fuse.Shape1()), Part::TopoShape(fuse.Shape2())},
        true
    );
    EXPECT_EQ(spots.removed, 0);
    EXPECT_EQ(spots.kept, 1);
    EXPECT_EQ(written(result), before);
}

TEST_F(SpotFacesTest, everyElementThatStaysKeepsItsName)
{
    const TopoDS_Shape base = spotBase();
    const TopoDS_Shape tool = spotTool(1e-5, 1e-5);
    std::set<std::string> off;
    {
        SpotSwitch sw(false);
        off = mappedNames(spotBoolean(Part::OpCodes::Fuse, base, tool));
    }
    SpotSwitch sw(true);
    const std::set<std::string> on = mappedNames(spotBoolean(Part::OpCodes::Fuse, base, tool));
    ASSERT_FALSE(on.empty());
    std::vector<std::string> lost;
    std::set_difference(off.begin(), off.end(), on.begin(), on.end(), std::back_inserter(lost));
    std::vector<std::string> gained;
    std::set_difference(on.begin(), on.end(), off.begin(), off.end(), std::back_inserter(gained));
    const auto joined = [](const std::vector<std::string>& names) {
        std::string text;
        for (const auto& name : names) {
            text += name + " ";
        }
        return text;
    };
    // The face, its three edges and its two new vertices go (6). So do the names of the two box
    // edges split at the spot, which told each long piece from the short one (2): the piece is
    // the whole edge now and is named so (2 gained, both edges). The corner keeps its name
    EXPECT_EQ(gained.size(), 2U) << joined(gained);
    for (const auto& name : gained) {
        EXPECT_EQ(name.rfind("Edge", 0), 0U) << name;
    }
    EXPECT_EQ(lost.size(), 8U) << joined(lost);
}

TEST_F(SpotFacesTest, aCutOrACommonKeepsItsSpot)
{
    // The same triangle as a cut's pillar top (the tool from z 5 down into the box) and as a
    // common's: fuse only, until a row of Onshape's says what a cut does
    const TopoDS_Shape base = spotBase();
    const TopoDS_Shape tool = spotTool(1e-5, 1e-5, 5);
    for (const char* op : {Part::OpCodes::Cut, Part::OpCodes::Common}) {
        std::string off;
        {
            SpotSwitch sw(false);
            off = written(spotBoolean(op, base, tool).getShape());
        }
        SpotSwitch sw(true);
        EXPECT_EQ(written(spotBoolean(op, base, tool).getShape()), off) << op;
    }
}

TEST_F(SpotFacesTest, aSquareSpotStays)
{
    // The tool's notch a square e x e: four edges, two old vertices (the box's corner and the
    // tool's notch corner)
    const double e = 1e-5;
    BRepBuilderAPI_MakePolygon polygon;
    for (const gp_Pnt& point :
         {gp_Pnt(-1, -1, 10),
          gp_Pnt(11, -1, 10),
          gp_Pnt(11, 10 - e, 10),
          gp_Pnt(10 - e, 10 - e, 10),
          gp_Pnt(10 - e, 11, 10),
          gp_Pnt(-1, 11, 10)}) {
        polygon.Add(point);
    }
    polygon.Close();
    const TopoDS_Shape tool
        = BRepPrimAPI_MakePrism(BRepBuilderAPI_MakeFace(polygon.Wire()).Face(), gp_Vec(0, 0, 5))
              .Shape();
    std::string off;
    {
        SpotSwitch sw(false);
        off = written(spotBoolean(Part::OpCodes::Fuse, spotBase(), tool).getShape());
    }
    SpotSwitch sw(true);
    const Part::TopoShape on = spotBoolean(Part::OpCodes::Fuse, spotBase(), tool);
    EXPECT_EQ(tinyFaces(on.getShape()), 1);
    EXPECT_EQ(written(on.getShape()), off);
}

TEST_F(SpotFacesTest, twoSpotsAtOneVertexStay)
{
    // Two boxes side by side, fused first; a tool with a V notch over their shared top edge's
    // end leaves a triangle on each top, the two sharing the boxes' corner
    const double e = 1e-5;
    Part::TopoShape pair(1L);
    pair.makeElementBoolean(
        Part::OpCodes::Fuse,
        {Part::TopoShape(BRepPrimAPI_MakeBox(gp_Pnt(0, 0, 0), 10, 10, 10).Shape(), 4L),
         Part::TopoShape(BRepPrimAPI_MakeBox(gp_Pnt(10, 0, 0), 10, 10, 10).Shape(), 5L)},
        nullptr,
        0.0
    );
    BRepBuilderAPI_MakePolygon polygon;
    for (const gp_Pnt& point :
         {gp_Pnt(-1, -1, 10),
          gp_Pnt(21, -1, 10),
          gp_Pnt(21, 11, 10),
          gp_Pnt(11 + e, 11, 10),
          gp_Pnt(10, 10 - e, 10),
          gp_Pnt(9 - e, 11, 10),
          gp_Pnt(-1, 11, 10)}) {
        polygon.Add(point);
    }
    polygon.Close();
    const TopoDS_Shape tool
        = BRepPrimAPI_MakePrism(BRepBuilderAPI_MakeFace(polygon.Wire()).Face(), gp_Vec(0, 0, 5))
              .Shape();
    std::string off;
    {
        SpotSwitch sw(false);
        off = written(spotBoolean(Part::OpCodes::Fuse, pair.getShape(), tool).getShape());
    }
    SpotSwitch sw(true);
    const Part::TopoShape on = spotBoolean(Part::OpCodes::Fuse, pair.getShape(), tool);
    EXPECT_EQ(tinyFaces(on.getShape()), 2);
    EXPECT_EQ(written(on.getShape()), off);
}

TEST_F(SpotFacesTest, theMergedCornerTakesTheNextBooleans)
{
    // A block over the merged corner, fused, cut and common, and a box fused at the far end of a
    // lengthened edge: each as from the result that kept its spot
    const double e = 2e-5;
    const TopoDS_Shape block = BRepPrimAPI_MakeBox(gp_Pnt(9, 9, 0), 3, 3, 12).Shape();
    const TopoDS_Shape far = BRepPrimAPI_MakeBox(gp_Pnt(-1, 9, 9), 2, 2, 2).Shape();
    Part::TopoShape plain;
    {
        SpotSwitch sw(false);
        plain = spotBoolean(Part::OpCodes::Fuse, spotBase(), spotTool(e, e));
    }
    SpotSwitch sw(true);
    const Part::TopoShape merged = spotBoolean(Part::OpCodes::Fuse, spotBase(), spotTool(e, e));
    ASSERT_EQ(countOf(merged.getShape(), TopAbs_FACE), 12);
    const std::vector<std::pair<const char*, TopoDS_Shape>> next {
        {Part::OpCodes::Fuse, block},
        {Part::OpCodes::Cut, block},
        {Part::OpCodes::Common, block},
        {Part::OpCodes::Fuse, far},
    };
    for (const auto& [op, tool] : next) {
        const Part::TopoShape after = spotBoolean(op, merged.getShape(), tool);
        const Part::TopoShape expected = spotBoolean(op, plain.getShape(), tool);
        EXPECT_TRUE(BRepCheck_Analyzer(after.getShape()).IsValid()) << op;
        EXPECT_EQ(countOf(after.getShape(), TopAbs_SOLID), 1) << op;
        EXPECT_NEAR(
            Part::MassProperties::volume(after.getShape()),
            Part::MassProperties::volume(expected.getShape()),
            spotVolumeSlack(e)
        ) << op;
    }
}

TEST_F(SpotFacesTest, theBoxEdgeAtTheMergedCornerRounds)
{
    // The box's vertical edge up to the merged corner, rounded 0.5: as from the result that kept
    // its spot
    const double e = 2e-5;
    auto rounded = [&](bool on) {
        SpotSwitch sw(on);
        const Part::TopoShape fused = spotBoolean(Part::OpCodes::Fuse, spotBase(), spotTool(e, e));
        const TopoDS_Edge edge
            = edgeBetween(fused.getShape(), gp_Pnt(10, 10, 0), gp_Pnt(10, 10, 10));
        EXPECT_FALSE(edge.IsNull()) << on;
        Part::TopoShape round(4L);
        round.makeElementFillet(fused, {Part::TopoShape(edge)}, 0.5, 0.5);
        return round.getShape();
    };
    const TopoDS_Shape off = rounded(false);
    const TopoDS_Shape on = rounded(true);
    ASSERT_FALSE(on.IsNull());
    EXPECT_TRUE(BRepCheck_Analyzer(off).IsValid());
    EXPECT_TRUE(BRepCheck_Analyzer(on).IsValid());
    EXPECT_NEAR(
        Part::MassProperties::volume(on),
        Part::MassProperties::volume(off),
        spotVolumeSlack(e)
    );
}

TEST_F(SpotFacesTest, theConcaveEdgesAtTheMergedCornerRound)
{
    // The box's top edges under the overhang end at the merged corner, where the overhang face
    // passes twice and OCCT's fillet and chamfer read a face they never set (ops#1239). Each, and
    // both, rounded or chamfered: one face per edge, as Onshape (RB218, RB219: 12 faces + 1 or
    // + 2), the material a concave round adds ((1 - pi/4) r^2 per unit of length; a chamfer
    // r^2 / 2) over at most the edge's 10 and at least 10 - 2 r, and the same solid as from the
    // result that kept its spot
    const gp_Pnt corner(10, 10, 10);
    struct Case
    {
        bool chamfer;
        double size;
    };
    for (double e : {2e-5, 5e-6}) {
        for (const Case& c : {Case {false, 0.5}, Case {false, 0.1}, Case {true, 0.4}}) {
            for (int which : {1, 2, 3}) {
                auto dressed = [&](bool on, double& added, int& faces) {
                    SpotSwitch sw(on);
                    const Part::TopoShape fused
                        = spotBoolean(Part::OpCodes::Fuse, spotBase(), spotTool(e, e));
                    std::vector<Part::TopoShape> edges;
                    if (which & 1) {
                        edges.emplace_back(edgeBetween(fused.getShape(), gp_Pnt(10, 0, 10), corner));
                    }
                    if (which & 2) {
                        edges.emplace_back(edgeBetween(fused.getShape(), gp_Pnt(0, 10, 10), corner));
                    }
                    for (const auto& edge : edges) {
                        EXPECT_FALSE(edge.isNull()) << on << " " << e << " " << c.size << " " << which;
                    }
                    Part::TopoShape result(4L);
                    if (c.chamfer) {
                        result.makeElementChamfer(fused, edges, Part::ChamferType::equalDistance, c.size, c.size);
                    }
                    else {
                        result.makeElementFillet(fused, edges, c.size, c.size);
                    }
                    added = Part::MassProperties::volume(result.getShape())
                        - Part::MassProperties::volume(fused.getShape());
                    faces = countOf(result.getShape(), TopAbs_FACE)
                        - countOf(fused.getShape(), TopAbs_FACE);
                    return result.getShape();
                };
                const std::string what = std::to_string(e) + (c.chamfer ? " chamfer " : " r ")
                    + std::to_string(c.size) + " edges " + std::to_string(which);
                double addedOff = 0.0;
                double addedOn = 0.0;
                int facesOff = 0;
                int facesOn = 0;
                const TopoDS_Shape off = dressed(false, addedOff, facesOff);
                TopoDS_Shape on;
                ASSERT_NO_THROW(on = dressed(true, addedOn, facesOn)) << what;
                ASSERT_FALSE(on.IsNull()) << what;
                EXPECT_TRUE(BRepCheck_Analyzer(on).IsValid()) << what;
                EXPECT_EQ(countOf(on, TopAbs_SOLID), 1) << what;
                const int count = which == 3 ? 2 : 1;
                EXPECT_EQ(facesOn, count) << what;
                const double r = c.size;
                const double perLength = c.chamfer ? r * r / 2 : (1 - std::numbers::pi / 4) * r * r;
                EXPECT_LE(addedOn, count * perLength * 10 + spotVolumeSlack(e)) << what;
                EXPECT_GE(addedOn, count * perLength * (10 - 2 * r) - spotVolumeSlack(e)) << what;
                // The same solid as from the kept spot, point by point round the corner and the
                // ends (no point within 1e-3 of the corner, where the two differ by the gap)
                int differ = 0;
                for (int i = 0; i <= 10; ++i) {
                    for (int j = 0; j <= 10; ++j) {
                        for (int k = 0; k <= 4; ++k) {
                            const gp_Pnt p(8.8 + 1.9 * i / 10, 8.8 + 1.9 * j / 10, 9.4 + 0.7 * k / 4);
                            if (p.Distance(corner) < 1e-3) {
                                continue;
                            }
                            BRepClass3d_SolidClassifier inOn(on, p, 1e-9);
                            BRepClass3d_SolidClassifier inOff(off, p, 1e-9);
                            differ += inOn.State() != inOff.State() ? 1 : 0;
                        }
                    }
                }
                EXPECT_EQ(differ, 0) << what;
                // The volume integral, which follows each face's outline in the face's own
                // parameters, misses the gap at the corner on every face through it (the base's
                // 2.95 e, theVolumeMovesOnlyByTheGap) and on the new faces there too: measured up
                // to 15.3 e for one round and 29 e for two, the solids the same by the points
                EXPECT_NEAR(addedOn, addedOff, count * 2 * spotVolumeSlack(e)) << what;
            }
        }
    }
}

TEST_F(SpotFacesTest, aRimArcEndingAtTheSeamVertexStaysWithOcct)
{
    // Review pr1239pf-r1 L-1: a cylinder r 5, h 10, its seam along x = +5 or -5, fused with a
    // block z 10..13 over y 0..10, x -10..10: the top rim splits at (+-5, 0, 10), one of them the
    // seam's vertex, where the cylinder face has the seam and two arcs. A seam bounds nothing
    // there: no pinch, and OCCT's fillet builds each rim arc, 3 faces more (as with the seam
    // elsewhere, which adds a fourth, the rim's other piece). The pinch check had counted the
    // seam and sent both to the construction, which refused the concave arc and built the
    // convex one with 1 face
    for (double seamX : {1.0, -1.0}) {
        const TopoDS_Shape cylinder
            = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(0, 0, 0), gp_Dir(0, 0, 1), gp_Dir(seamX, 0, 0)), 5, 10)
                  .Shape();
        const TopoDS_Shape block = BRepPrimAPI_MakeBox(gp_Pnt(-10, 0, 10), 20, 10, 3).Shape();
        const Part::TopoShape fused(BRepAlgoAPI_Fuse(cylinder, block).Shape(), 1L);
        // The two rim arcs at z 10: the convex one (y < 0, open) and the concave one (y > 0,
        // under the block); the volume a round r 0.5 takes or adds, measured with the seam at
        // y = 5 (on neither rim end): -0.824797 and 0.862179
        for (bool concave : {false, true}) {
            std::vector<Part::TopoShape> edges;
            TopTools_IndexedMapOfShape all;
            TopExp::MapShapes(fused.getShape(), TopAbs_EDGE, all);
            for (int i = 1; i <= all.Extent(); ++i) {
                const TopoDS_Edge& edge = TopoDS::Edge(all(i));
                const BRepAdaptor_Curve curve(edge);
                if (curve.GetType() != GeomAbs_Circle
                    || std::abs(curve.Circle().Location().Z() - 10) > 1e-9) {
                    continue;
                }
                // by its middle point (a circle's bounding box can be loose)
                const gp_Pnt middle = curve.Value((curve.FirstParameter() + curve.LastParameter()) / 2);
                if (concave ? middle.Y() > 1 : middle.Y() < -1) {
                    edges.emplace_back(edge);
                }
            }
            const std::string what
                = std::string(concave ? "concave" : "convex") + " seam x " + std::to_string(5 * seamX);
            ASSERT_EQ(edges.size(), 1U) << what;
            Part::TopoShape result(4L);
            ASSERT_NO_THROW(result.makeElementFillet(fused, edges, 0.5, 0.5)) << what;
            EXPECT_TRUE(BRepCheck_Analyzer(result.getShape()).IsValid()) << what;
            EXPECT_EQ(countOf(result.getShape(), TopAbs_FACE) - countOf(fused.getShape(), TopAbs_FACE), 3)
                << what;
            const double added = Part::MassProperties::volume(result.getShape())
                - Part::MassProperties::volume(fused.getShape());
            EXPECT_NEAR(added, concave ? 0.862179 : -0.824797, 2e-3) << what;
        }
    }
}

TEST_F(SpotFacesTest, aPadUpToAPlaneWithItsCornerOnTheConeLeavesNoSpot)
{
    // The cause (the skeptic's): a cone frustum, radius 10 at z 0 and 5 at z 10; a pad whose end
    // face lies in the plane y = 3, its profile corner exactly on the hyperbola where that plane
    // meets the cone: at z 4 the cone's radius is 8, so x = sqrt(55). Exact geometry has no
    // triangle there
    const double x0 = std::sqrt(55.0);
    const TopoDS_Shape cone = BRepPrimAPI_MakeCone(10, 5, 10).Shape();
    BRepBuilderAPI_MakePolygon polygon(
        gp_Pnt(x0, 3, 4),
        gp_Pnt(x0 + 3, 3, 4),
        gp_Pnt(x0 + 3, 3, 7),
        gp_Pnt(x0, 3, 7),
        true
    );
    const TopoDS_Shape pad
        = BRepPrimAPI_MakePrism(BRepBuilderAPI_MakeFace(polygon.Wire()).Face(), gp_Vec(0, -8, 0))
              .Shape();
    SpotSwitch sw(true);
    const Part::TopoShape fused = spotBoolean(Part::OpCodes::Fuse, cone, pad);
    EXPECT_TRUE(BRepCheck_Analyzer(fused.getShape()).IsValid());
    EXPECT_EQ(countOf(fused.getShape(), TopAbs_SOLID), 1);
    EXPECT_EQ(tinyFaces(fused.getShape()), 0);
}

// mergeTolerantSlivers(), the crossing class (ops#1082; notes/sliver-merge-1082.md). Designed
// models only; expected results from the banked rows RB111, RB112, RB135, RB205.
namespace
{

/// RB111 and RB213: box x 0..20, y 0..10, z 0..10; a disc of radius r centred (10, r - d) on its
/// top, 0.2 high, passing the wall y 0 by d
std::vector<Part::TopoShape> capModel(double d, double r = 5)
{
    return {
        Part::TopoShape(BRepPrimAPI_MakeBox(gp_Pnt(0, 0, 0), 20, 10, 10).Shape(), 1),
        Part::TopoShape(
            BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(10, r - d, 10), gp::DZ()), r, 0.2).Shape(),
            2
        )
    };
}

/** A disc of radius 5, 10 high, and a second disc of radius 5 on its top (z 10..11) moved by s
 * along x: the top keeps a crescent at most s wide. \a foot: the second disc's foot beyond the
 * first is a crescent too, meeting the first at both ends. Else a box x 1..10 fused to the first
 * disc backs the foot, as the gaskets' bodies do: the foot is then bounded by an arc and the box's
 * edge (no candidate), and the top keeps one lens between two circles, both input edges */
std::vector<Part::TopoShape> crescentModel(double s, bool foot = false)
{
    Part::TopoShape disc(BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(0, 0, 0), gp::DZ()), 5, 10).Shape(), 1);
    if (!foot) {
        Part::TopoShape base;
        base.makeElementBoolean(
            Part::OpCodes::Fuse,
            {disc, Part::TopoShape(BRepPrimAPI_MakeBox(gp_Pnt(1, -10, 0), 9, 20, 10).Shape(), 3)}
        );
        disc = Part::TopoShape(base.getShape(), 1);
    }
    return {
        disc,
        Part::TopoShape(
            BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(s, 0, 10), gp::DZ()), 5, 1).Shape(),
            2
        )
    };
}

/// RB135: box x 0..20, y 0..10, z 0..10 and a second box: L, the ledge (boss y g..10, z 10..10.2),
/// or R, the riser (slab y 0..5, z 10..10 + g)
std::vector<Part::TopoShape> ledgeModel(bool ledge, double g, double height = 0.2)
{
    return {
        Part::TopoShape(BRepPrimAPI_MakeBox(gp_Pnt(0, 0, 0), 20, 10, 10).Shape(), 1),
        Part::TopoShape(
            ledge ? BRepPrimAPI_MakeBox(gp_Pnt(0, g, 10), 20, 10 - g, height).Shape()
                  : BRepPrimAPI_MakeBox(gp_Pnt(0, 0, 10), 20, 5, g).Shape(),
            2
        )
    };
}

Part::TopoShape booleanOf(
    const char* maker,
    const std::vector<Part::TopoShape>& shapes,
    Part::BooleanSliverMerge merge = Part::BooleanSliverMerge::Feature
)
{
    Part::TopoShape result;
    result.makeElementBoolean(
        maker,
        shapes,
        nullptr,
        0.0,
        Part::ElementMapPolicy::Propagate,
        Part::BooleanInputCheck::All,
        nullptr,
        merge
    );
    return result;
}

int faceCount(const TopoDS_Shape& shape)
{
    TopTools_IndexedMapOfShape faces;
    TopExp::MapShapes(shape, TopAbs_FACE, faces);
    return faces.Extent();
}

/// The planar faces in z = 10 whose normal points down, smaller than \a most: RB111's cap
int capsAt10(const TopoDS_Shape& shape, double most = 0.1)
{
    int count = 0;
    for (TopExp_Explorer it(shape, TopAbs_FACE); it.More(); it.Next()) {
        const TopoDS_Face& face = TopoDS::Face(it.Current());
        BRepAdaptor_Surface surface(face, false);
        if (surface.GetType() != GeomAbs_Plane) {
            continue;
        }
        const gp_Pln plane = surface.Plane();
        gp_Dir normal = plane.Axis().Direction();
        if (face.Orientation() == TopAbs_REVERSED) {
            normal.Reverse();
        }
        GProp_GProps props;
        BRepGProp::SurfaceProperties(face, props);
        if (std::abs(plane.Location().Z() - 10) < 1e-9 && normal.Z() < -0.99 && props.Mass() < most) {
            ++count;
        }
    }
    return count;
}

/// Turns the merge's switch on (or off) for one test, and back to the default after it
class SliverMergeSwitch
{
public:
    explicit SliverMergeSwitch(bool on)
        : group(App::GetApplication().GetParameterGroupByPath(
              "User parameter:BaseApp/Preferences/Mod/Part/Boolean"
          ))
    {
        group->SetBool("MergeTolerantSlivers", on);
    }
    ~SliverMergeSwitch()
    {
        group->RemoveBool("MergeTolerantSlivers");
    }
    SliverMergeSwitch(const SliverMergeSwitch&) = delete;
    SliverMergeSwitch& operator=(const SliverMergeSwitch&) = delete;

private:
    ParameterGrp::handle group;
};

}  // namespace

class SliverMergeTest: public ::testing::Test
{
protected:
    static void SetUpTestSuite()
    {
        tests::initApplication();
    }
    /// Whether the environment fixes the switch for the whole run
    static bool environmentDecides()
    {
        const char* value = std::getenv("FREECAD_CH_MERGE_SLIVERS");
        return value && *value;
    }
};

TEST_F(SliverMergeTest, theSwitchIsOffByDefault)
{
    if (environmentDecides()) {
        GTEST_SKIP() << "FREECAD_CH_MERGE_SLIVERS is set";
    }
    App::GetApplication()
        .GetParameterGroupByPath("User parameter:BaseApp/Preferences/Mod/Part/Boolean")
        ->RemoveBool("MergeTolerantSlivers");
    EXPECT_FALSE(Part::mergeTolerantSliversEnabled());
    const Part::TopoShape fused = booleanOf(Part::OpCodes::Fuse, capModel(0.005));
    EXPECT_EQ(capsAt10(fused.getShape()), 1);
}

TEST_F(SliverMergeTest, aCapUnderTheBulgeIsMergedAsRB112)
{
    if (environmentDecides()) {
        GTEST_SKIP() << "FREECAD_CH_MERGE_SLIVERS is set";
    }
    SliverMergeSwitch on(true);
    for (double d : {0.003, 0.005, 0.006, 0.0062, 0.00626}) {
        const auto model = capModel(d);
        const Part::TopoShape off = booleanOf(Part::OpCodes::Fuse, model, Part::BooleanSliverMerge::Off);
        const Part::TopoShape merged = booleanOf(Part::OpCodes::Fuse, model);
        EXPECT_EQ(capsAt10(off.getShape()), 1) << "d " << d;
        EXPECT_EQ(capsAt10(merged.getShape()), 0) << "d " << d;
        EXPECT_EQ(faceCount(merged.getShape()), faceCount(off.getShape()) - 1) << "d " << d;
        EXPECT_TRUE(BRepCheck_Analyzer(merged.getShape()).IsValid()) << "d " << d;
        // A tolerant joint, as Onshape's: V high by about the cap's area times its height
        EXPECT_NEAR(
            Part::MassProperties::volume(merged.getShape()),
            2000 + std::numbers::pi * 25 * 0.2,
            0.01
        ) << "d " << d;
    }
    // RB112 at d 0.005: the cylinder meets the wall y 0 along one line between the crossings
    const Part::TopoShape merged = booleanOf(Part::OpCodes::Fuse, capModel(0.005));
    int joints = 0;
    TopTools_IndexedMapOfShape edges;
    TopExp::MapShapes(merged.getShape(), TopAbs_EDGE, edges);
    for (int i = 1; i <= edges.Extent(); ++i) {
        const TopoDS_Edge& edge = TopoDS::Edge(edges(i));
        BRepAdaptor_Curve curve(edge);
        if (curve.GetType() != GeomAbs_Line) {
            continue;
        }
        const gp_Pnt a = curve.Value(curve.FirstParameter());
        const gp_Pnt b = curve.Value(curve.LastParameter());
        if (std::abs(a.Y()) > 1e-9 || std::abs(b.Y()) > 1e-9 || std::abs(a.Z() - 10) > 1e-9
            || std::abs(b.Z() - 10) > 1e-9) {
            continue;
        }
        const double lo = std::min(a.X(), b.X());
        const double hi = std::max(a.X(), b.X());
        if (std::abs(lo - 9.776449) < 1e-5 && std::abs(hi - 10.223551) < 1e-5) {
            ++joints;
            EXPECT_LE(BRep_Tool::Tolerance(edge), 0.006);
        }
    }
    EXPECT_EQ(joints, 1);
}

TEST_F(SliverMergeTest, aCapFromTheBulgeUpIsKept)
{
    if (environmentDecides()) {
        GTEST_SKIP() << "FREECAD_CH_MERGE_SLIVERS is set";
    }
    SliverMergeSwitch on(true);
    for (double d : {0.00627, 0.0063, 0.0065, 0.007, 0.010, 0.020}) {
        const auto model = capModel(d);
        const Part::TopoShape off = booleanOf(Part::OpCodes::Fuse, model, Part::BooleanSliverMerge::Off);
        const Part::TopoShape kept = booleanOf(Part::OpCodes::Fuse, model);
        EXPECT_EQ(capsAt10(kept.getShape()), 1) << "d " << d;
        EXPECT_EQ(faceCount(kept.getShape()), faceCount(off.getShape())) << "d " << d;
        EXPECT_NEAR(
            Part::MassProperties::volume(kept.getShape()),
            2015.707963268,
            1e-6
        ) << "d " << d;
    }
}

TEST_F(SliverMergeTest, aLensBetweenTwoArcsIsMergedUnderTheFloorOnly)
{
    if (environmentDecides()) {
        GTEST_SKIP() << "FREECAD_CH_MERGE_SLIVERS is set";
    }
    SliverMergeSwitch on(true);
    // A lens takes the floor, 0.00626 (rule 4)
    for (double s : {0.004, 0.006, 0.00626}) {
        const auto model = crescentModel(s);
        const Part::TopoShape off = booleanOf(Part::OpCodes::Fuse, model, Part::BooleanSliverMerge::Off);
        const Part::TopoShape merged = booleanOf(Part::OpCodes::Fuse, model);
        EXPECT_EQ(faceCount(merged.getShape()), faceCount(off.getShape()) - 1) << "s " << s;
        EXPECT_TRUE(BRepCheck_Analyzer(merged.getShape()).IsValid()) << "s " << s;
    }
    // The top's crescent and the second disc's foot meet at both ends: both left (rule 6)
    for (double s : {0.004, 0.006}) {
        const auto model = crescentModel(s, true);
        const Part::TopoShape off = booleanOf(Part::OpCodes::Fuse, model, Part::BooleanSliverMerge::Off);
        const Part::TopoShape on = booleanOf(Part::OpCodes::Fuse, model);
        EXPECT_EQ(faceCount(on.getShape()), faceCount(off.getShape())) << "s " << s;
    }
    for (double s : {0.0063, 0.0065, 0.01}) {
        const auto model = crescentModel(s);
        const Part::TopoShape off = booleanOf(Part::OpCodes::Fuse, model, Part::BooleanSliverMerge::Off);
        const Part::TopoShape kept = booleanOf(Part::OpCodes::Fuse, model);
        EXPECT_EQ(faceCount(kept.getShape()), faceCount(off.getShape())) << "s " << s;
    }
}

TEST_F(SliverMergeTest, theRiserAndAnOffCallerAreLeftAlone)
{
    if (environmentDecides()) {
        GTEST_SKIP() << "FREECAD_CH_MERGE_SLIVERS is set";
    }
    SliverMergeSwitch on(true);
    // RB135 R: the riser's strip has both sides the slab's own, kept at every g (case 4); so is a
    // cap when the caller doesn't ask
    for (double g : {0.0001, 0.003, 0.0062, 0.0063, 0.0100, 0.05}) {
        const auto model = ledgeModel(false, g);
        const Part::TopoShape off = booleanOf(Part::OpCodes::Fuse, model, Part::BooleanSliverMerge::Off);
        const Part::TopoShape on = booleanOf(Part::OpCodes::Fuse, model);
        EXPECT_EQ(faceCount(on.getShape()), faceCount(off.getShape())) << "riser g " << g;
    }
    const Part::TopoShape notAsked
        = booleanOf(Part::OpCodes::Fuse, capModel(0.005), Part::BooleanSliverMerge::Off);
    EXPECT_EQ(capsAt10(notAsked.getShape()), 1);
}

namespace
{
/// The edge of \a shape on z 10 that runs the box's length (x 0 to 20) strictly inside the gap
/// y 0 to g: the strip's joint, or none
TopoDS_Edge jointOf(const TopoDS_Shape& shape, double g)
{
    for (TopExp_Explorer it(shape, TopAbs_EDGE); it.More(); it.Next()) {
        const TopoDS_Edge edge = TopoDS::Edge(it.Current());
        TopoDS_Vertex first;
        TopoDS_Vertex last;
        TopExp::Vertices(edge, first, last);
        const gp_Pnt a = BRep_Tool::Pnt(first);
        const gp_Pnt b = BRep_Tool::Pnt(last);
        if (std::abs(a.Z() - 10) < 1e-9 && std::abs(b.Z() - 10) < 1e-9
            && std::abs(std::abs(a.X() - b.X()) - 20) < 1e-9 && a.Y() > 1e-9 && a.Y() < g - 1e-9
            && b.Y() > 1e-9 && b.Y() < g - 1e-9) {
            return edge;
        }
    }
    return {};
}

/// Planar faces of \a shape on the plane y = \a y
int wallsAt(const TopoDS_Shape& shape, double y)
{
    int count = 0;
    for (TopExp_Explorer it(shape, TopAbs_FACE); it.More(); it.Next()) {
        BRepAdaptor_Surface surface(TopoDS::Face(it.Current()));
        if (surface.GetType() == GeomAbs_Plane
            && surface.Plane().Axis().Direction().IsParallel(gp::DY(), 1e-9)
            && std::abs(surface.Plane().Location().Y() - y) < 1e-9) {
            ++count;
        }
    }
    return count;
}
}  // namespace

TEST_F(SliverMergeTest, aLedgeStripIsMergedAsRB135)
{
    if (environmentDecides()) {
        GTEST_SKIP() << "FREECAD_CH_MERGE_SLIVERS is set";
    }
    SliverMergeSwitch on(true);
    // RB135 L (case 1): the box's top keeps a strip x 0..20, y 0..g between the box's wall y 0
    // and the boss's wall y g. Dropped up to g 0.0100: one face fewer, the two walls two planes,
    // one joint between them at y g/2, z 10 (within 0.0003), its tolerance at most 0.6 g
    for (double g : {0.003, 0.006, 0.0062, 0.0063, 0.0064, 0.0065, 0.007, 0.0100}) {
        const auto model = ledgeModel(true, g);
        const Part::TopoShape off = booleanOf(Part::OpCodes::Fuse, model, Part::BooleanSliverMerge::Off);
        const Part::TopoShape merged = booleanOf(Part::OpCodes::Fuse, model);
        EXPECT_EQ(faceCount(off.getShape()), 11) << "g " << g;
        EXPECT_EQ(faceCount(merged.getShape()), 10) << "g " << g;
        EXPECT_TRUE(BRepCheck_Analyzer(merged.getShape()).IsValid()) << "g " << g;
        EXPECT_GE(wallsAt(merged.getShape(), 0), 1) << "g " << g;
        EXPECT_GE(wallsAt(merged.getShape(), g), 1) << "g " << g;
        const TopoDS_Edge joint = jointOf(merged.getShape(), g);
        ASSERT_FALSE(joint.IsNull()) << "g " << g;
        for (const TopoDS_Vertex& vertex : {TopExp::FirstVertex(joint), TopExp::LastVertex(joint)}) {
            EXPECT_NEAR(BRep_Tool::Pnt(vertex).Y(), g / 2, 0.0003) << "g " << g;
        }
        EXPECT_LE(BRep_Tool::Tolerance(joint), 0.6 * g) << "g " << g;
        // Refine leaves the walls two planes (case 13): 7 faces
        Part::TopoShape refined(merged);
        refined = refined.makeElementRefine();
        EXPECT_EQ(faceCount(refined.getShape()), 7) << "g " << g;
    }
    // The boss 2 high (case 2): 0.0063 and 0.0100 dropped, 0.05 kept
    for (double g : {0.0063, 0.0100, 0.05}) {
        const auto model = ledgeModel(true, g, 2);
        const Part::TopoShape off = booleanOf(Part::OpCodes::Fuse, model, Part::BooleanSliverMerge::Off);
        const Part::TopoShape merged = booleanOf(Part::OpCodes::Fuse, model);
        EXPECT_EQ(faceCount(merged.getShape()), faceCount(off.getShape()) - (g < 0.02 ? 1 : 0))
            << "g " << g;
        EXPECT_TRUE(BRepCheck_Analyzer(merged.getShape()).IsValid()) << "g " << g;
    }
}

TEST_F(SliverMergeTest, aLedgeStripOverItsConstantIsKept)
{
    if (environmentDecides()) {
        GTEST_SKIP() << "FREECAD_CH_MERGE_SLIVERS is set";
    }
    SliverMergeSwitch on(true);
    // Case 3: kept from g 0.01002, equal to switch-off
    for (double g : {0.01002, 0.01005, 0.0101, 0.0102, 0.012, 0.05}) {
        const auto model = ledgeModel(true, g);
        const Part::TopoShape off = booleanOf(Part::OpCodes::Fuse, model, Part::BooleanSliverMerge::Off);
        const Part::TopoShape on = booleanOf(Part::OpCodes::Fuse, model);
        EXPECT_EQ(faceCount(on.getShape()), faceCount(off.getShape())) << "g " << g;
    }
}

TEST_F(SliverMergeTest, aLedgeBesideAShortWallIsLeftAndOneHighEnoughIsMerged)
{
    if (environmentDecides()) {
        GTEST_SKIP() << "FREECAD_CH_MERGE_SLIVERS is set";
    }
    SliverMergeSwitch on(true);
    // RB208 (case 19), g 0.008: the boss 0.02 high is merged; 0.004 and 0.01 high are left
    for (double height : {0.02, 0.01, 0.004}) {
        const auto model = ledgeModel(true, 0.008, height);
        const Part::TopoShape off = booleanOf(Part::OpCodes::Fuse, model, Part::BooleanSliverMerge::Off);
        const Part::TopoShape on = booleanOf(Part::OpCodes::Fuse, model);
        EXPECT_EQ(faceCount(on.getShape()), faceCount(off.getShape()) - (height >= 0.02 ? 1 : 0))
            << "height " << height;
        EXPECT_TRUE(BRepCheck_Analyzer(on.getShape()).IsValid()) << "height " << height;
    }
}

namespace
{
/** RB135's ledge with the boss's wall facing the strip tilted by \a t (rad) from vertical: the boss
 * is the (y, z) profile (g, 10), (10, 10), (10, 10 + h), (g + h tan t, 10 + h) extruded x 0..20;
 * t < 0 leans over the strip, t > 0 away from it. \a curved: the tilted side is a quadratic
 * B-spline whose middle pole bulges h/20 into the boss, so its wall is a free-form surface of
 * extrusion along x. \a swapped: the boss is the first operand, so the strip is a piece of the
 * second operand's face (New Logo #129's roles, ops#1215). \a s: the box's wall y = 0 tilted by s
 * too, about its top edge (its foot at y -10 tan s) */
std::vector<Part::TopoShape> tiltedLedgeModel(
    double g,
    double t,
    double h = 0.2,
    bool curved = false,
    bool swapped = false,
    double s = 0.0
)
{
    const double top = g + h * std::tan(t);
    const gp_Pnt a(0, g, 10);
    const gp_Pnt b(0, 10, 10);
    const gp_Pnt c(0, 10, 10 + h);
    const gp_Pnt d(0, top, 10 + h);
    BRepBuilderAPI_MakeWire wire;
    wire.Add(BRepBuilderAPI_MakeEdge(a, b).Edge());
    wire.Add(BRepBuilderAPI_MakeEdge(b, c).Edge());
    if (curved) {
        TColgp_Array1OfPnt poles(1, 3);
        poles(1) = d;
        poles(2) = gp_Pnt(0, (top + g) / 2 + h / 20, 10 + h / 2);
        poles(3) = a;
        TColStd_Array1OfReal knots(1, 2);
        knots(1) = 0.0;
        knots(2) = 1.0;
        TColStd_Array1OfInteger mults(1, 2);
        mults(1) = 3;
        mults(2) = 3;
        wire.Add(BRepBuilderAPI_MakeEdge(c, d).Edge());
        wire.Add(BRepBuilderAPI_MakeEdge(Handle(Geom_Curve)(new Geom_BSplineCurve(poles, knots, mults, 2)))
                     .Edge());
    }
    else {
        wire.Add(BRepBuilderAPI_MakeEdge(c, d).Edge());
        wire.Add(BRepBuilderAPI_MakeEdge(d, a).Edge());
    }
    const TopoDS_Shape boss
        = BRepPrimAPI_MakePrism(BRepBuilderAPI_MakeFace(wire.Wire()).Face(), gp_Vec(20, 0, 0)).Shape();
    TopoDS_Shape block = BRepPrimAPI_MakeBox(gp_Pnt(0, 0, 0), 20, 10, 10).Shape();
    if (s != 0.0) {
        BRepBuilderAPI_MakePolygon profile(
            gp_Pnt(0, -10 * std::tan(s), 0),
            gp_Pnt(0, 10, 0),
            gp_Pnt(0, 10, 10),
            gp_Pnt(0, 0, 10),
            true
        );
        block = BRepPrimAPI_MakePrism(BRepBuilderAPI_MakeFace(profile.Wire()).Face(), gp_Vec(20, 0, 0))
                    .Shape();
    }
    Part::TopoShape box(block, 1);
    Part::TopoShape tool(boss, 2);
    if (swapped) {
        return {tool, box};
    }
    return {box, tool};
}

/// RB135's box with, on its top, a half cylinder about x (z 10 up) of radius 1 whose equator is the
/// line y = g: its curved face stands vertical on the strip's side and rolls over above it
std::vector<Part::TopoShape> halfCylinderLedgeModel(double g)
{
    const TopoDS_Shape cylinder
        = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(0, g + 1, 10), gp::DX()), 1, 20).Shape();
    const TopoDS_Shape upper = BRepPrimAPI_MakeBox(gp_Pnt(-1, -5, 10), 22, 20, 5).Shape();
    return {
        Part::TopoShape(BRepPrimAPI_MakeBox(gp_Pnt(0, 0, 0), 20, 10, 10).Shape(), 1),
        Part::TopoShape(BRepAlgoAPI_Common(cylinder, upper).Shape(), 2)
    };
}

/// RB135's box with a boss whose wall rises from y = g vertical and rolls over in a quarter round
/// of radius r (the (y, z) profile (g, 10), (10, 10), (10, 10 + r), (g + r, 10 + r), the arc back)
std::vector<Part::TopoShape> rollOverLedgeModel(double g, double r)
{
    const gp_Pnt a(0, g, 10);
    const gp_Pnt d(0, g + r, 10 + r);
    const double s = std::sqrt(0.5);
    BRepBuilderAPI_MakeWire wire;
    wire.Add(BRepBuilderAPI_MakeEdge(a, gp_Pnt(0, 10, 10)).Edge());
    wire.Add(BRepBuilderAPI_MakeEdge(gp_Pnt(0, 10, 10), gp_Pnt(0, 10, 10 + r)).Edge());
    wire.Add(BRepBuilderAPI_MakeEdge(gp_Pnt(0, 10, 10 + r), d).Edge());
    wire.Add(BRepBuilderAPI_MakeEdge(
                 GC_MakeArcOfCircle(d, gp_Pnt(0, g + r - r * s, 10 + r * s), a).Value()
    )
                 .Edge());
    const TopoDS_Shape boss
        = BRepPrimAPI_MakePrism(BRepBuilderAPI_MakeFace(wire.Wire()).Face(), gp_Vec(20, 0, 0)).Shape();
    return {
        Part::TopoShape(BRepPrimAPI_MakeBox(gp_Pnt(0, 0, 0), 20, 10, 10).Shape(), 1),
        Part::TopoShape(boss, 2)
    };
}

/// Sets the square strip's wall tilt (rad) for one test, and back to the default after it
class StripTiltSwitch
{
public:
    explicit StripTiltSwitch(double tilt)
        : group(App::GetApplication().GetParameterGroupByPath(
              "User parameter:BaseApp/Preferences/Mod/Part/Boolean"
          ))
    {
        group->SetFloat("MergeSliverStripTilt", tilt);
    }
    ~StripTiltSwitch()
    {
        group->RemoveFloat("MergeSliverStripTilt");
    }
    StripTiltSwitch(const StripTiltSwitch&) = delete;
    StripTiltSwitch& operator=(const StripTiltSwitch&) = delete;

private:
    ParameterGrp::handle group;
};

bool tiltFromEnvironment()
{
    const char* value = std::getenv("FREECAD_CH_SLIVER_STRIP_TILT");
    return value && *value;
}
}  // namespace

TEST_F(SliverMergeTest, aLedgeBesideATiltedWallIsKeptAtTheVerticalTilt)
{
    if (environmentDecides() || tiltFromEnvironment()) {
        GTEST_SKIP() << "FREECAD_CH_MERGE_SLIVERS or FREECAD_CH_SLIVER_STRIP_TILT is set";
    }
    SliverMergeSwitch merging(true);
    // Until the oracle banks a tilt (notes/sliver-tilted-wall-1215.md section 4), a wall that leans
    // more than 0.01 rad leaves the strip as it is, plane or free-form, either way, either role
    for (double t : {-0.2, -0.05, 0.05, 0.2}) {
        for (double g : {0.0002, 0.003}) {
            for (int variant = 0; variant < 3; ++variant) {
                const auto model = tiltedLedgeModel(g, t, 0.2, variant == 1, variant == 2);
                const Part::TopoShape off
                    = booleanOf(Part::OpCodes::Fuse, model, Part::BooleanSliverMerge::Off);
                const Part::TopoShape on = booleanOf(Part::OpCodes::Fuse, model);
                EXPECT_EQ(faceCount(on.getShape()), faceCount(off.getShape()))
                    << "t " << t << " g " << g << " variant " << variant;
            }
        }
    }
    // A plane wall tilted within 0.01 rad is RB135's: merged
    {
        const auto model = tiltedLedgeModel(0.003, 0.005);
        const Part::TopoShape off = booleanOf(Part::OpCodes::Fuse, model, Part::BooleanSliverMerge::Off);
        const Part::TopoShape on = booleanOf(Part::OpCodes::Fuse, model);
        EXPECT_EQ(faceCount(on.getShape()), faceCount(off.getShape()) - 1);
        EXPECT_TRUE(BRepCheck_Analyzer(on.getShape()).IsValid());
    }
    // At the vertical tilt nothing else changes (skeptic sk1215 finding 1): a free-form wall
    // vertical at its foot, and a half cylinder about x whose equator is the strip's side, are
    // left as today ("a face across that is not a wall")
    const double vertical = std::atan(-0.1);  // the curved side's foot is then vertical
    for (const auto& model : {tiltedLedgeModel(0.003, vertical, 0.2, true),
                              tiltedLedgeModel(0.0002, vertical, 0.2, true, true),
                              halfCylinderLedgeModel(0.005)}) {
        const Part::TopoShape off = booleanOf(Part::OpCodes::Fuse, model, Part::BooleanSliverMerge::Off);
        const Part::TopoShape on = booleanOf(Part::OpCodes::Fuse, model);
        EXPECT_EQ(faceCount(on.getShape()), faceCount(off.getShape()));
    }
}

TEST_F(SliverMergeTest, aLedgeBesideATiltedWallIsMergedUnderTheTilt)
{
    if (environmentDecides() || tiltFromEnvironment()) {
        GTEST_SKIP() << "FREECAD_CH_MERGE_SLIVERS or FREECAD_CH_SLIVER_STRIP_TILT is set";
    }
    SliverMergeSwitch merging(true);
    StripTiltSwitch tilt(0.6);
    // RB135's checks beside a wall tilted up to the tilt: one face fewer, valid, the box's wall a
    // plane, one joint between the walls on z 10 within 0.0003 of the midline, its tolerance at
    // most 0.6 g, and Refine leaves the walls two faces (RB310's midline form). Plane or free-form
    // wall, either role. g 0.0100 only with the wall over the strip: leaning away, Onshape keeps a
    // degenerate strip there (RB310), which the fork does not build
    for (double t : {-0.5, -0.2, -0.09, 0.09, 0.2, 0.5}) {
        for (double g : {0.0002, 0.003, 0.005, 0.0100}) {
            if (g > 0.006 && t > 0) {
                continue;
            }
            for (int variant = 0; variant < 3; ++variant) {
                const auto model = tiltedLedgeModel(g, t, 0.2, variant == 1, variant == 2);
                const Part::TopoShape off
                    = booleanOf(Part::OpCodes::Fuse, model, Part::BooleanSliverMerge::Off);
                const Part::TopoShape merged = booleanOf(Part::OpCodes::Fuse, model);
                const std::string at = "t " + std::to_string(t) + " g " + std::to_string(g)
                    + " variant " + std::to_string(variant);
                EXPECT_EQ(faceCount(off.getShape()), 11) << at;
                EXPECT_EQ(faceCount(merged.getShape()), 10) << at;
                EXPECT_TRUE(BRepCheck_Analyzer(merged.getShape()).IsValid()) << at;
                EXPECT_GE(wallsAt(merged.getShape(), 0), 1) << at;
                const TopoDS_Edge joint = jointOf(merged.getShape(), g);
                ASSERT_FALSE(joint.IsNull()) << at;
                for (const TopoDS_Vertex& vertex :
                     {TopExp::FirstVertex(joint), TopExp::LastVertex(joint)}) {
                    EXPECT_NEAR(BRep_Tool::Pnt(vertex).Y(), g / 2, 0.0003) << at;
                }
                EXPECT_LE(BRep_Tool::Tolerance(joint), 0.6 * g) << at;
                Part::TopoShape refined(merged);
                refined = refined.makeElementRefine();
                EXPECT_EQ(faceCount(refined.getShape()), 7) << at;
            }
        }
    }
}

TEST_F(SliverMergeTest, aLedgeBesideATiltedWallPastTheTiltShortOrWideIsKept)
{
    if (environmentDecides() || tiltFromEnvironment()) {
        GTEST_SKIP() << "FREECAD_CH_MERGE_SLIVERS or FREECAD_CH_SLIVER_STRIP_TILT is set";
    }
    SliverMergeSwitch merging(true);
    StripTiltSwitch tilt(0.6);
    struct Row
    {
        double g;
        double t;
        double h;
    };
    // a wall leaning past the tilt (0.7 > 0.6), either way; a tilted wall lower than 0.02 beside
    // g 0.005; a strip over the constant (0.0102) beside a tilted wall
    for (const Row& row : {Row {0.003, -0.7, 0.2}, Row {0.003, 0.7, 0.2}, Row {0.005, -0.2, 0.01},
                           Row {0.005, 0.2, 0.01}, Row {0.0102, -0.2, 0.2}, Row {0.0102, 0.2, 0.2}}) {
        const auto model = tiltedLedgeModel(row.g, row.t, row.h);
        const Part::TopoShape off = booleanOf(Part::OpCodes::Fuse, model, Part::BooleanSliverMerge::Off);
        const Part::TopoShape on = booleanOf(Part::OpCodes::Fuse, model);
        EXPECT_EQ(faceCount(on.getShape()), faceCount(off.getShape()))
            << "g " << row.g << " t " << row.t << " h " << row.h;
    }
    // two tilted walls (the box's leaning 0.2 rad too): Onshape's form there is not banked (RB310)
    {
        const auto model = tiltedLedgeModel(0.003, -0.2, 0.2, false, false, 0.2);
        const Part::TopoShape off = booleanOf(Part::OpCodes::Fuse, model, Part::BooleanSliverMerge::Off);
        const Part::TopoShape on = booleanOf(Part::OpCodes::Fuse, model);
        EXPECT_EQ(faceCount(off.getShape()), 11);
        EXPECT_EQ(faceCount(on.getShape()), faceCount(off.getShape()));
    }
    // a wall vertical at its foot that rolls past the tilt within the height (finding 3): a quarter
    // round of radius 0.03 is at 0.73 rad by the height 0.02
    const auto model = rollOverLedgeModel(0.003, 0.03);
    const Part::TopoShape off = booleanOf(Part::OpCodes::Fuse, model, Part::BooleanSliverMerge::Off);
    const Part::TopoShape on = booleanOf(Part::OpCodes::Fuse, model);
    EXPECT_EQ(faceCount(on.getShape()), faceCount(off.getShape()));
}

namespace
{
/// RB206's block (x, y -20..20, z 0..6) with its recess (x, y -10..10, z 0..2) cut from below
Part::TopoShape recessedBlock()
{
    Part::TopoShape block(BRepPrimAPI_MakeBox(gp_Pnt(-20, -20, 0), 40, 40, 6).Shape(), 1);
    Part::TopoShape recess(BRepPrimAPI_MakeBox(gp_Pnt(-10, -10, 0), 20, 20, 2).Shape(), 2);
    return booleanOf(Part::OpCodes::Cut, {block, recess}, Part::BooleanSliverMerge::Off);
}
}  // namespace

TEST_F(SliverMergeTest, aSlotLedgeCutIsMergedAsRB206)
{
    if (environmentDecides()) {
        GTEST_SKIP() << "FREECAD_CH_MERGE_SLIVERS is set";
    }
    SliverMergeSwitch on(true);
    // Case 8: a slot x 6..10 + g, y -8..8, z 2..4 cut into the recessed block leaves a ledge at
    // z 2 between the recess's wall x 10 (old, below) and the slot's wall x 10 + g (imprinted,
    // above). Dropped up to g 0.0100 (RB206): after Refine F16 E37 V24, one joint between the
    // walls; kept from 0.01002: F17 E40 V26
    const Part::TopoShape body = recessedBlock();
    for (double g : {0.006, 0.0100, 0.01002}) {
        const Part::TopoShape slot(BRepPrimAPI_MakeBox(gp_Pnt(6, -8, 2), 4 + g, 16, 2).Shape(), 3);
        const Part::TopoShape cut = booleanOf(Part::OpCodes::Cut, {body, slot});
        EXPECT_TRUE(BRepCheck_Analyzer(cut.getShape()).IsValid()) << "g " << g;
        Part::TopoShape refined(cut);
        refined = refined.makeElementRefine();
        const bool merged = g <= 0.0100;
        EXPECT_EQ(countOf(refined.getShape(), TopAbs_FACE), merged ? 16 : 17) << "g " << g;
        EXPECT_EQ(countOf(refined.getShape(), TopAbs_EDGE), merged ? 37 : 40) << "g " << g;
        EXPECT_EQ(countOf(refined.getShape(), TopAbs_VERTEX), merged ? 24 : 26) << "g " << g;
        if (merged) {
            // The joint: a line along y at z 2, between the walls
            int joints = 0;
            TopTools_IndexedMapOfShape edges;
            TopExp::MapShapes(refined.getShape(), TopAbs_EDGE, edges);
            for (int i = 1; i <= edges.Extent(); ++i) {
                const TopoDS_Edge& edge = TopoDS::Edge(edges(i));
                const gp_Pnt a = BRep_Tool::Pnt(TopExp::FirstVertex(edge));
                const gp_Pnt b = BRep_Tool::Pnt(TopExp::LastVertex(edge));
                if (std::abs(a.Z() - 2) < 1e-6 && std::abs(b.Z() - 2) < 1e-6
                    && a.X() > 10 - 1e-7 && a.X() < 10 + g + 1e-7 && b.X() > 10 - 1e-7
                    && b.X() < 10 + g + 1e-7 && std::abs(std::abs(a.Y() - b.Y()) - 16) < 1e-6) {
                    ++joints;
                }
            }
            EXPECT_EQ(joints, 1) << "g " << g;
        }
    }
}

TEST_F(SliverMergeTest, aShallowPocketIsLeftAsASectionSide)
{
    if (environmentDecides()) {
        GTEST_SKIP() << "FREECAD_CH_MERGE_SLIVERS is set";
    }
    SliverMergeSwitch on(true);
    // Case 23: RB206's shallow pocket. Box 20 x 10 x 10; a tool x 5..15, y -1..g cut from z
    // 10 - depth up leaves a floor strip y 0..g whose wall y g is depth high. Its line y 0 is
    // where the tool's floor crosses the box's wall y 0, a section edge: never a side, so the
    // strip is untouched ("section side"), equal to the switch-off result, 0.005 deep (Onshape
    // removes the pocket at 0.006, a known difference) and 0.2 deep (row Q13)
    for (double depth : {0.005, 0.2}) {
        for (double g : {0.006, 0.0100, 0.01002}) {
            const Part::TopoShape block(BRepPrimAPI_MakeBox(gp_Pnt(0, 0, 0), 20, 10, 10).Shape(), 1);
            const Part::TopoShape pocket(
                BRepPrimAPI_MakeBox(gp_Pnt(5, -1, 10 - depth), 10, 1 + g, 1 + depth).Shape(),
                2
            );
            const Part::TopoShape off
                = booleanOf(Part::OpCodes::Cut, {block, pocket}, Part::BooleanSliverMerge::Off);
            const Part::TopoShape cut = booleanOf(Part::OpCodes::Cut, {block, pocket});
            EXPECT_EQ(countOf(cut.getShape(), TopAbs_FACE), countOf(off.getShape(), TopAbs_FACE))
                << "depth " << depth << " g " << g;
            EXPECT_EQ(countOf(cut.getShape(), TopAbs_EDGE), countOf(off.getShape(), TopAbs_EDGE))
                << "depth " << depth << " g " << g;
        }
    }
}

TEST_F(SliverMergeTest, aStripFinTopIsLeft)
{
    if (environmentDecides()) {
        GTEST_SKIP() << "FREECAD_CH_MERGE_SLIVERS is set";
    }
    SliverMergeSwitch on(true);
    // A cut leaves a fin y 0..0.005 standing 0.2 above the cut's floor: its top is a strip between
    // walls facing apart. Never merged (section 4)
    const std::vector<Part::TopoShape> model {
        Part::TopoShape(BRepPrimAPI_MakeBox(gp_Pnt(0, 0, 0), 20, 10, 10).Shape(), 1),
        Part::TopoShape(BRepPrimAPI_MakeBox(gp_Pnt(-1, 0.005, 9.8), 22, 11, 0.2).Shape(), 2)
    };
    const Part::TopoShape off = booleanOf(Part::OpCodes::Cut, model, Part::BooleanSliverMerge::Off);
    const Part::TopoShape left = booleanOf(Part::OpCodes::Cut, model);
    EXPECT_EQ(faceCount(left.getShape()), faceCount(off.getShape()));
}

TEST_F(SliverMergeTest, aLedgeBetweenPlacedOperandsIsMergedAndNamed)
{
    if (environmentDecides()) {
        GTEST_SKIP() << "FREECAD_CH_MERGE_SLIVERS is set";
    }
    SliverMergeSwitch on(true);
    gp_Trsf turn;
    turn.SetRotation(gp_Ax1(gp_Pnt(0, 0, 0), gp::DZ()), 0.5);
    gp_Trsf shift;
    shift.SetTranslation(gp_Vec(100, 50, -20));
    const TopLoc_Location placed(shift * turn);
    std::vector<Part::TopoShape> model = ledgeModel(true, 0.006);
    for (auto& shape : model) {
        shape = Part::TopoShape(shape.getShape().Moved(placed), shape.Tag);
    }
    const Part::TopoShape off = booleanOf(Part::OpCodes::Fuse, model, Part::BooleanSliverMerge::Off);
    const Part::TopoShape merged = booleanOf(Part::OpCodes::Fuse, model);
    EXPECT_EQ(faceCount(merged.getShape()), faceCount(off.getShape()) - 1);
    EXPECT_TRUE(BRepCheck_Analyzer(merged.getShape()).IsValid());
    // Every face, edge and vertex left has a name
    for (const char* type : {"Face", "Edge", "Vertex"}) {
        const int count = merged.countSubShapes(type);
        for (int i = 1; i <= count; ++i) {
            EXPECT_TRUE(merged.getMappedName(Data::IndexedName::fromConst(type, i))) << type << i;
        }
    }
    // Every name the switch-off result has still finds an element, but the strip's face and its
    // two ends: A and B both name the middle edge, each corner names its end's merged vertex
    std::map<std::string, int> gone;
    for (const char* type : {"Face", "Edge", "Vertex"}) {
        const int count = off.countSubShapes(type);
        for (int i = 1; i <= count; ++i) {
            const auto name = off.getMappedName(Data::IndexedName::fromConst(type, i));
            ASSERT_TRUE(name) << type << i;
            if (!merged.getIndexedName(name)) {
                ++gone[type];
            }
        }
    }
    EXPECT_EQ(gone["Face"], 1);
    EXPECT_EQ(gone["Edge"], 2);
    EXPECT_EQ(gone["Vertex"], 0);
    EXPECT_EQ(merged.countSubShapes("Edge"), off.countSubShapes("Edge") - 3);
}

TEST_F(SliverMergeTest, aCutCapBesideASectionEdgeAndAFinTopAreLeft)
{
    if (environmentDecides()) {
        GTEST_SKIP() << "FREECAD_CH_MERGE_SLIVERS is set";
    }
    SliverMergeSwitch on(true);
    // RB111 as a cut: a disc pocket 0.2 deep whose circle enters the box past its wall y 0 by d
    // leaves a cap of floor between the arc and the wall. Its line is where the wall cuts the
    // floor, a section edge: never a side (rule 3, "section side"), so the cap stays
    for (double d : {0.003, 0.006}) {
        const std::vector<Part::TopoShape> model {
            Part::TopoShape(BRepPrimAPI_MakeBox(gp_Pnt(0, 0, 0), 20, 10, 10).Shape(), 1),
            Part::TopoShape(
                BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(10, -5 + d, 9.8), gp::DZ()), 5, 1).Shape(),
                2
            )
        };
        const Part::TopoShape off = booleanOf(Part::OpCodes::Cut, model, Part::BooleanSliverMerge::Off);
        const Part::TopoShape kept = booleanOf(Part::OpCodes::Cut, model);
        EXPECT_EQ(faceCount(kept.getShape()), faceCount(off.getShape())) << "d " << d;
    }
    // The crescent cut into a disc's top: a fin between two walls facing apart, never merged
    for (double s : {0.004, 0.006}) {
        const std::vector<Part::TopoShape> model {
            Part::TopoShape(BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(0, 0, 0), gp::DZ()), 5, 10).Shape(), 1),
            Part::TopoShape(
                BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(s, 0, 9.8), gp::DZ()), 5, 1).Shape(),
                2
            )
        };
        const Part::TopoShape off = booleanOf(Part::OpCodes::Cut, model, Part::BooleanSliverMerge::Off);
        const Part::TopoShape on = booleanOf(Part::OpCodes::Cut, model);
        EXPECT_EQ(faceCount(on.getShape()), faceCount(off.getShape())) << "s " << s;
    }
}

TEST_F(SliverMergeTest, aMergeThatFailsTheCheckLeavesTheBooleanAsItWas)
{
    const auto model = capModel(0.005);
    BRepAlgoAPI_Fuse fuse(model[0].getShape(), model[1].getShape());
    ASSERT_TRUE(fuse.IsDone());
    const int before = faceCount(fuse.Shape());
    const Part::SliverMerge refused = Part::mergeTolerantSlivers(
        fuse.Shape(),
        model,
        fuse,
        [](const TopoDS_Shape&) { return false; }
    );
    EXPECT_TRUE(refused.undone);
    EXPECT_TRUE(refused.shape.IsNull());
    EXPECT_EQ(faceCount(fuse.Shape()), before);
    EXPECT_TRUE(BRepCheck_Analyzer(fuse.Shape()).IsValid());

    const Part::SliverMerge merged = Part::mergeTolerantSlivers(fuse.Shape(), model, fuse);
    EXPECT_FALSE(merged.undone);
    EXPECT_EQ(merged.merged, 1);
    ASSERT_FALSE(merged.shape.IsNull());
    EXPECT_EQ(faceCount(merged.shape), before - 1);
    // The Boolean's own result is untouched by the merge
    EXPECT_EQ(faceCount(fuse.Shape()), before);
}

TEST_F(SliverMergeTest, theNamesOfWhatTheMergeLeftAloneStay)
{
    if (environmentDecides()) {
        GTEST_SKIP() << "FREECAD_CH_MERGE_SLIVERS is set";
    }
    SliverMergeSwitch on(true);
    const auto model = capModel(0.005);
    const Part::TopoShape off = booleanOf(Part::OpCodes::Fuse, model, Part::BooleanSliverMerge::Off);
    const Part::TopoShape merged = booleanOf(Part::OpCodes::Fuse, model);
    auto faceNames = [](const Part::TopoShape& shape) {
        std::set<std::string> names;
        const int count = shape.countSubShapes(TopAbs_FACE);
        for (int i = 1; i <= count; ++i) {
            const auto mapped = shape.getMappedName(Data::IndexedName::fromConst("Face", i));
            EXPECT_TRUE(mapped) << "Face" << i;
            if (mapped) {
                names.insert(mapped.toString());
            }
        }
        return names;
    };
    const auto before = faceNames(off);
    const auto after = faceNames(merged);
    std::vector<std::string> kept;
    std::set_intersection(
        before.begin(),
        before.end(),
        after.begin(),
        after.end(),
        std::back_inserter(kept)
    );
    // The cap's name is gone; every face left has a name it had without the merge (the wall and
    // the cylinder's side were the Boolean's modified faces already)
    EXPECT_EQ(after.size(), before.size() - 1);
    EXPECT_EQ(kept.size(), after.size());
    const int edges = merged.countSubShapes(TopAbs_EDGE);
    for (int i = 1; i <= edges; ++i) {
        EXPECT_TRUE(merged.getMappedName(Data::IndexedName::fromConst("Edge", i))) << "Edge" << i;
    }
}

TEST_F(SliverMergeTest, theCrossingWidthIsAParameter)
{
    if (environmentDecides() || std::getenv("FREECAD_CH_SLIVER_CROSSING_WIDTH")) {
        GTEST_SKIP() << "the environment sets the switch or the width";
    }
    SliverMergeSwitch on(true);
    const auto group = App::GetApplication().GetParameterGroupByPath(
        "User parameter:BaseApp/Preferences/Mod/Part/Boolean"
    );
    struct Restore
    {
        ParameterGrp::handle group;
        ~Restore()
        {
            group->RemoveFloat("MergeSliverCrossingWidth");
            group->RemoveBool("MergeSliverCrossingTable");
        }
    } restore {group};
    // At the default 0.00626 a cap of bulge 0.0063 stays (RB205 at radius 5); at 0.0064 it goes
    EXPECT_EQ(capsAt10(booleanOf(Part::OpCodes::Fuse, capModel(0.0063)).getShape()), 1);
    group->SetFloat("MergeSliverCrossingWidth", 0.0064);
    EXPECT_EQ(capsAt10(booleanOf(Part::OpCodes::Fuse, capModel(0.0063)).getShape()), 0);
    group->RemoveFloat("MergeSliverCrossingWidth");
    // The table off: radius 1 takes the floor, and a cap of 0.00634 it drops stays
    EXPECT_EQ(capsAt10(booleanOf(Part::OpCodes::Fuse, capModel(0.00634, 1)).getShape()), 0);
    group->SetBool("MergeSliverCrossingTable", false);
    EXPECT_EQ(capsAt10(booleanOf(Part::OpCodes::Fuse, capModel(0.00634, 1)).getShape()), 1);
    group->RemoveBool("MergeSliverCrossingTable");
}

TEST_F(SliverMergeTest, eachRadiusDropsAndKeepsCapsByRB215sTable)
{
    if (environmentDecides() || std::getenv("FREECAD_CH_SLIVER_CROSSING_WIDTH")) {
        GTEST_SKIP() << "the environment sets the switch or the width";
    }
    SliverMergeSwitch on(true);
    // Cases 5 and 6, RB205, RB213 and RB215 (section 17): {radius, bulge, dropped by the rule}.
    // Floors, peaks, the radius-1 sweep, and two radii between banked ones (the lower neighbour)
    struct Row
    {
        double r;
        double d;
        bool dropped;
    };
    const Row rows[] = {
        {20, 0.002, true},       {20, 0.006, true},        {20, 0.00626, true},
        {20, 0.00627, false},    {20, 0.0065, false},      {0.2, 0.00626, true},
        {0.8, 0.00626, true},    {1.8, 0.00626, true},     {3.2, 0.00626, true},
        {0.2, 0.00627, false},   {0.8, 0.00627, false},    {1.8, 0.00627, false},
        {3.2, 0.00627, false},   {0.4, 0.00704, true},     {1.2, 0.00652, true},
        {2.4, 0.00639, true},    {4, 0.00634, true},       {0.4, 0.00705, false},
        {1.2, 0.00653, false},   {2.4, 0.0064, false},     {4, 0.00635, false},
        {1, 0.001, true},        {1, 0.006, true},         {1, 0.00634, true},
        {1, 0.00635, false},     {0.99, 0.00634, true},    {0.9, 0.00629, false},
        {0.975, 0.00632, true},  {0.975, 0.00633, false},  {1.225, 0.00647, true},
        {1.2000002, 0.0065, false}, {0.1, 0.00626, true},  {0.1, 0.0063, false},
    };
    for (const Row& row : rows) {
        const auto model = capModel(row.d, row.r);
        const Part::TopoShape off = booleanOf(Part::OpCodes::Fuse, model, Part::BooleanSliverMerge::Off);
        const Part::TopoShape on = booleanOf(Part::OpCodes::Fuse, model);
        EXPECT_EQ(capsAt10(off.getShape()), 1) << "r " << row.r << " d " << row.d;
        EXPECT_EQ(capsAt10(on.getShape()), row.dropped ? 0 : 1) << "r " << row.r << " d " << row.d;
        EXPECT_EQ(faceCount(on.getShape()), faceCount(off.getShape()) - (row.dropped ? 1 : 0))
            << "r " << row.r << " d " << row.d;
        EXPECT_TRUE(BRepCheck_Analyzer(on.getShape()).IsValid()) << "r " << row.r << " d " << row.d;
    }
}

TEST_F(SliverMergeTest, theNormalsAreComparedAtTheMiddleOnly)
{
    if (environmentDecides()) {
        GTEST_SKIP() << "FREECAD_CH_MERGE_SLIVERS is set";
    }
    SliverMergeSwitch on(true);
    // Case 28, RB205 at radius 1, d 0.006: the walls differ by about 0.055 rad at the cap's
    // quarter points, and Onshape drops it
    EXPECT_EQ(capsAt10(booleanOf(Part::OpCodes::Fuse, capModel(0.006, 1)).getShape()), 0);
}

TEST_F(SliverMergeTest, aCommonDropsItsCap)
{
    if (environmentDecides()) {
        GTEST_SKIP() << "FREECAD_CH_MERGE_SLIVERS is set";
    }
    SliverMergeSwitch on(true);
    // Case 24, RB210: A = box U slab (-1..21, -1..11, z 10..10.2); B = block (z <= 10) U disc of
    // radius 5 at (10, 5 - d), z 10..10.3. The Common is RB111's union: the cap's line is A's own
    // edge and its arc B's. Onshape drops it at d 0.005 and keeps it at 0.0065
    for (double d : {0.005, 0.0065}) {
        const Part::TopoShape a = booleanOf(
            Part::OpCodes::Fuse,
            {Part::TopoShape(BRepPrimAPI_MakeBox(gp_Pnt(0, 0, 0), 20, 10, 10).Shape(), 1),
             Part::TopoShape(BRepPrimAPI_MakeBox(gp_Pnt(-1, -1, 10), 22, 12, 0.2).Shape(), 2)},
            Part::BooleanSliverMerge::Off
        );
        const Part::TopoShape b = booleanOf(
            Part::OpCodes::Fuse,
            {Part::TopoShape(BRepPrimAPI_MakeBox(gp_Pnt(-5, -5, -5), 30, 20, 15).Shape(), 3),
             Part::TopoShape(
                 BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(10, 5 - d, 10), gp::DZ()), 5, 0.3).Shape(),
                 4
             )},
            Part::BooleanSliverMerge::Off
        );
        const std::vector<Part::TopoShape> model {a, b};
        const Part::TopoShape off = booleanOf(Part::OpCodes::Common, model, Part::BooleanSliverMerge::Off);
        const Part::TopoShape on = booleanOf(Part::OpCodes::Common, model);
        EXPECT_EQ(capsAt10(off.getShape()), 1) << "d " << d;
        EXPECT_EQ(capsAt10(on.getShape()), d < 0.006 ? 0 : 1) << "d " << d;
        EXPECT_TRUE(BRepCheck_Analyzer(on.getShape()).IsValid()) << "d " << d;
    }
}

TEST_F(SliverMergeTest, aCapBetweenPlacedOperandsIsMerged)
{
    if (environmentDecides()) {
        GTEST_SKIP() << "FREECAD_CH_MERGE_SLIVERS is set";
    }
    SliverMergeSwitch on(true);
    // RB111 at d 0.005 with both operands placed by a location, as PartDesign places a feature's
    // base and tool: the walls and sides then come with locations of their own
    gp_Trsf turn;
    turn.SetRotation(gp_Ax1(gp_Pnt(0, 0, 0), gp::DZ()), 0.5);
    gp_Trsf shift;
    shift.SetTranslation(gp_Vec(100, 50, -20));
    const TopLoc_Location placed(shift * turn);
    {
        std::vector<Part::TopoShape> model = capModel(0.005);
        for (auto& shape : model) {
            shape = Part::TopoShape(shape.getShape().Moved(placed), shape.Tag);
        }
        const Part::TopoShape off = booleanOf(Part::OpCodes::Fuse, model, Part::BooleanSliverMerge::Off);
        const Part::TopoShape merged = booleanOf(Part::OpCodes::Fuse, model);
        EXPECT_EQ(faceCount(merged.getShape()), faceCount(off.getShape()) - 1);
        EXPECT_TRUE(BRepCheck_Analyzer(merged.getShape()).IsValid());
    }
    // Each operand placed by its own location: the base turned, the disc moved to match it
    std::vector<Part::TopoShape> model = capModel(0.005);
    model[0] = Part::TopoShape(model[0].getShape().Moved(TopLoc_Location(turn)), model[0].Tag);
    model[1] = Part::TopoShape(
        BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(0, 0, 0), gp::DZ()), 5, 0.2)
            .Shape()
            .Moved(TopLoc_Location(turn) * TopLoc_Location([] {
                gp_Trsf t;
                t.SetTranslation(gp_Vec(10, 5 - 0.005, 10));
                return t;
            }())),
        2
    );
    const Part::TopoShape off = booleanOf(Part::OpCodes::Fuse, model, Part::BooleanSliverMerge::Off);
    const Part::TopoShape merged = booleanOf(Part::OpCodes::Fuse, model);
    EXPECT_EQ(faceCount(merged.getShape()), faceCount(off.getShape()) - 1);
    EXPECT_TRUE(BRepCheck_Analyzer(merged.getShape()).IsValid());
}

TEST_F(SliverMergeTest, aCapBesideAWallParametrisedInItsNextPeriodIsMerged)
{
    if (environmentDecides()) {
        GTEST_SKIP() << "FREECAD_CH_MERGE_SLIVERS is set";
    }
    SliverMergeSwitch on(true);
    // RB111 at d 0.005 with the disc's wall's curves moved one period along u, as a wall built
    // past its surface's first period has them: the joint, projected onto the wall, lands in the
    // first period and must be moved to meet the wall's own curves
    std::vector<Part::TopoShape> model = capModel(0.005);
    const TopoDS_Shape disc = model[1].getShape();
    const double period = 2 * std::numbers::pi;
    for (TopExp_Explorer faces(disc, TopAbs_FACE); faces.More(); faces.Next()) {
        const TopoDS_Face& face = TopoDS::Face(faces.Current());
        if (!BRep_Tool::Surface(face)->IsUPeriodic()) {
            continue;
        }
        TopTools_IndexedMapOfShape edges;
        TopExp::MapShapes(face, TopAbs_EDGE, edges);
        for (int i = 1; i <= edges.Extent(); ++i) {
            const TopoDS_Edge edge = TopoDS::Edge(edges(i).Oriented(TopAbs_FORWARD));
            double first = 0.0;
            double last = 0.0;
            const Handle(Geom2d_Curve) one = BRep_Tool::CurveOnSurface(edge, face, first, last);
            const Handle(Geom2d_Curve) oneMoved
                = Handle(Geom2d_Curve)::DownCast(one->Translated(gp_Vec2d(period, 0)));
            BRep_Builder builder;
            if (BRep_Tool::IsClosed(edge, face)) {
                const Handle(Geom2d_Curve) two = BRep_Tool::CurveOnSurface(
                    TopoDS::Edge(edge.Reversed()),
                    face,
                    first,
                    last
                );
                builder.UpdateEdge(
                    edge,
                    oneMoved,
                    Handle(Geom2d_Curve)::DownCast(two->Translated(gp_Vec2d(period, 0))),
                    face,
                    BRep_Tool::Tolerance(edge)
                );
            }
            else {
                builder.UpdateEdge(edge, oneMoved, face, BRep_Tool::Tolerance(edge));
            }
            builder.Range(edge, face, first, last);
        }
    }
    ASSERT_TRUE(BRepCheck_Analyzer(disc).IsValid());
    const Part::TopoShape off = booleanOf(Part::OpCodes::Fuse, model, Part::BooleanSliverMerge::Off);
    const Part::TopoShape merged = booleanOf(Part::OpCodes::Fuse, model);
    EXPECT_EQ(faceCount(merged.getShape()), faceCount(off.getShape()) - 1);
    EXPECT_TRUE(BRepCheck_Analyzer(merged.getShape()).IsValid());
}

TEST_F(SliverMergeTest, theJointKeepsTheKeptEdgesName)
{
    if (environmentDecides()) {
        GTEST_SKIP() << "FREECAD_CH_MERGE_SLIVERS is set";
    }
    SliverMergeSwitch on(true);
    // RB111 at d 0.005: the box's edge y 0, z 10 between the crossings (x 9.776 to 10.224) is the
    // kept side; after the merge it is the joint and keeps its name (review r1, T1)
    const auto model = capModel(0.005);
    const Part::TopoShape off = booleanOf(Part::OpCodes::Fuse, model, Part::BooleanSliverMerge::Off);
    const Part::TopoShape merged = booleanOf(Part::OpCodes::Fuse, model);
    auto nameAt = [](const Part::TopoShape& shape) {
        const int count = static_cast<int>(shape.countSubShapes(TopAbs_EDGE));
        for (int i = 1; i <= count; ++i) {
            const TopoDS_Edge edge = TopoDS::Edge(shape.getSubShape(TopAbs_EDGE, i));
            const gp_Pnt a = BRep_Tool::Pnt(TopExp::FirstVertex(edge));
            const gp_Pnt b = BRep_Tool::Pnt(TopExp::LastVertex(edge));
            if (std::abs(a.Y()) < 1e-6 && std::abs(b.Y()) < 1e-6 && std::abs(a.Z() - 10) < 1e-6
                && std::abs(b.Z() - 10) < 1e-6 && std::abs(std::abs(a.X() - b.X()) - 0.447102) < 1e-3) {
                const auto mapped = shape.getMappedName(Data::IndexedName::fromConst("Edge", i));
                return mapped ? mapped.toString() : std::string("(none)");
            }
        }
        return std::string("(not found)");
    };
    const std::string before = nameAt(off);
    ASSERT_NE(before, "(not found)");
    ASSERT_NE(before, "(none)");
    EXPECT_EQ(nameAt(merged), before);
}

TEST_F(SliverMergeTest, aRemovedOldSideKeepsItsSiblingsNames)
{
    if (environmentDecides()) {
        GTEST_SKIP() << "FREECAD_CH_MERGE_SLIVERS is set";
    }
    SliverMergeSwitch on(true);
    // RB111 at d 0.005: the Boolean splits the disc's bottom circle at the two crossings (and its
    // seam). The cap's arc goes; every other piece keeps the name it has without the merge, and the
    // arc's name is nowhere in the merged shape (review fx1082 r1, F1)
    const auto model = capModel(0.005);
    const Part::TopoShape off = booleanOf(Part::OpCodes::Fuse, model, Part::BooleanSliverMerge::Off);
    const Part::TopoShape merged = booleanOf(Part::OpCodes::Fuse, model);
    // Pieces of the circle r 5 at z 10, by their middle point
    auto pieces = [](const Part::TopoShape& shape) {
        std::vector<std::pair<gp_Pnt, std::string>> found;
        const int count = static_cast<int>(shape.countSubShapes(TopAbs_EDGE));
        for (int i = 1; i <= count; ++i) {
            BRepAdaptor_Curve curve(TopoDS::Edge(shape.getSubShape(TopAbs_EDGE, i)));
            if (curve.GetType() != GeomAbs_Circle || std::abs(curve.Circle().Radius() - 5) > 1e-6
                || std::abs(curve.Circle().Location().Z() - 10) > 1e-6) {
                continue;
            }
            const auto mapped = shape.getMappedName(Data::IndexedName::fromConst("Edge", i));
            found.emplace_back(
                curve.Value((curve.FirstParameter() + curve.LastParameter()) / 2),
                mapped ? mapped.toString() : std::string("(none)")
            );
        }
        return found;
    };
    const auto before = pieces(off);
    const auto after = pieces(merged);
    ASSERT_GE(before.size(), 3U);
    EXPECT_EQ(after.size(), before.size() - 1);
    std::string arc;
    for (const auto& [point, name] : before) {
        const auto same = std::find_if(after.begin(), after.end(), [&](const auto& piece) {
            return piece.first.Distance(point) < 1e-6;
        });
        if (same == after.end()) {
            arc = name;
            continue;
        }
        EXPECT_EQ(same->second, name);
    }
    ASSERT_FALSE(arc.empty());
    const int edges = static_cast<int>(merged.countSubShapes(TopAbs_EDGE));
    for (int i = 1; i <= edges; ++i) {
        const auto mapped = merged.getMappedName(Data::IndexedName::fromConst("Edge", i));
        EXPECT_NE(mapped ? mapped.toString() : std::string(), arc) << "Edge" << i;
    }
}

TEST_F(SliverMergeTest, aCapBesideAShortWallIsLeftAlone)
{
    if (environmentDecides()) {
        GTEST_SKIP() << "FREECAD_CH_MERGE_SLIVERS is set";
    }
    SliverMergeSwitch on(true);
    // The disc 0.015 high: its wall rises less than max(0.02, 2.5 w) from the cap (RB208, Q6)
    const std::vector<Part::TopoShape> model {
        Part::TopoShape(BRepPrimAPI_MakeBox(gp_Pnt(0, 0, 0), 20, 10, 10).Shape(), 1),
        Part::TopoShape(
            BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(10, 5 - 0.005, 10), gp::DZ()), 5, 0.015).Shape(),
            2
        )
    };
    EXPECT_EQ(capsAt10(booleanOf(Part::OpCodes::Fuse, model).getShape()), 1);
}

// The strip class with open ends (ops#1082; notes/sliver-merge-1082.md rule 2, cases 18 and 29)
namespace
{
/** RB207's neck: box x 0..20, y 0..10, z 0..10 and a boss x 5..15, y g..10, z 10..10.2, so that
 * the box's top keeps a neck y 0..g over x 5..15 between its two wide ends. \a rounded: the boss's
 * two vertical edges at y g rounded by that radius */
std::vector<Part::TopoShape> neckModel(double g, double rounded = 0.0)
{
    TopoDS_Shape boss = BRepPrimAPI_MakeBox(gp_Pnt(5, g, 10), 10, 10 - g, 0.2).Shape();
    if (rounded > 0.0) {
        BRepFilletAPI_MakeFillet fillet(boss);
        for (TopExp_Explorer it(boss, TopAbs_EDGE); it.More(); it.Next()) {
            const TopoDS_Edge edge = TopoDS::Edge(it.Current());
            const gp_Pnt a = BRep_Tool::Pnt(TopExp::FirstVertex(edge));
            const gp_Pnt b = BRep_Tool::Pnt(TopExp::LastVertex(edge));
            if (std::abs(a.X() - b.X()) < 1e-9 && std::abs(a.Y() - b.Y()) < 1e-9
                && std::abs(a.Y() - g) < 1e-9) {
                fillet.Add(rounded, edge);
            }
        }
        boss = fillet.Shape();
    }
    return {
        Part::TopoShape(BRepPrimAPI_MakeBox(gp_Pnt(0, 0, 0), 20, 10, 10).Shape(), 1),
        Part::TopoShape(boss, 2)
    };
}

/** A strip with one square and one run-out end: the box, and a boss over x 0..20, y -1..10, z
 * 10..10.2 notched below y g up to x 14.5, the notch's corner rounded 0.5 towards the box's edge.
 * The top keeps the strip y 0..g from x 0 (square, on the wall x 0) to the arc */
std::vector<Part::TopoShape> mixedEndsModel(double g)
{
    TopoDS_Shape boss = BRepPrimAPI_MakeBox(gp_Pnt(0, -1, 10), 20, 11, 0.2).Shape();
    const TopoDS_Shape notch = BRepPrimAPI_MakeBox(gp_Pnt(-1, -2, 9), 15.5, 2 + g, 2).Shape();
    const TopoDS_Shape round
        = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(14.5, g - 0.5, 9), gp::DZ()), 0.5, 2).Shape();
    boss = BRepAlgoAPI_Cut(BRepAlgoAPI_Cut(boss, notch).Shape(), round).Shape();
    return {
        Part::TopoShape(BRepPrimAPI_MakeBox(gp_Pnt(0, 0, 0), 20, 10, 10).Shape(), 1),
        Part::TopoShape(boss, 2)
    };
}

/// The planar faces of \a shape on z 10 facing up, with their areas
std::vector<double> topsAt10(const TopoDS_Shape& shape)
{
    std::vector<double> areas;
    for (TopExp_Explorer it(shape, TopAbs_FACE); it.More(); it.Next()) {
        const TopoDS_Face face = TopoDS::Face(it.Current());
        BRepAdaptor_Surface surface(face);
        if (surface.GetType() == GeomAbs_Plane
            && surface.Plane().Axis().Direction().IsParallel(gp::DZ(), 1e-9)
            && std::abs(surface.Plane().Location().Z() - 10) < 1e-9) {
            GProp_GProps props;
            BRepGProp::SurfaceProperties(face, props);
            areas.push_back(props.Mass());
        }
    }
    std::sort(areas.begin(), areas.end());
    return areas;
}

/// The edge of \a shape on z 10 from x \a x0 to \a x1 strictly inside the gap y 0..g, or none
TopoDS_Edge jointBetween(const TopoDS_Shape& shape, double g, double x0, double x1)
{
    for (TopExp_Explorer it(shape, TopAbs_EDGE); it.More(); it.Next()) {
        const TopoDS_Edge edge = TopoDS::Edge(it.Current());
        const gp_Pnt a = BRep_Tool::Pnt(TopExp::FirstVertex(edge));
        const gp_Pnt b = BRep_Tool::Pnt(TopExp::LastVertex(edge));
        if (std::abs(a.Z() - 10) < 1e-9 && std::abs(b.Z() - 10) < 1e-9
            && std::abs(std::min(a.X(), b.X()) - x0) < 1e-9 && std::abs(std::max(a.X(), b.X()) - x1) < 1e-9
            && a.Y() > 1e-9 && a.Y() < g - 1e-9 && b.Y() > 1e-9 && b.Y() < g - 1e-9) {
            return edge;
        }
    }
    return {};
}

/// Why the merge left the Boolean of \a model as it was, by reason
std::map<std::string, int> reasonsLeft(const std::vector<Part::TopoShape>& model)
{
    BRepAlgoAPI_Fuse fuse(model[0].getShape(), model[1].getShape());
    if (!fuse.IsDone()) {
        return {};
    }
    return Part::mergeTolerantSlivers(fuse.Shape(), model, fuse).left;
}
}  // namespace

TEST_F(SliverMergeTest, aNeckIsMergedAsRB207)
{
    if (environmentDecides()) {
        GTEST_SKIP() << "FREECAD_CH_MERGE_SLIVERS is set";
    }
    SliverMergeSwitch on(true);
    // Case 18: the neck goes up to g 0.0100. The top is two faces of area 50, the joint runs from
    // (5, y, 10) to (15, y, 10) with y within 0.0003 of g/2; one face and one edge more than
    // switch-off, the same vertices; with Refine F11 E25 V16
    for (double g : {0.006, 0.0100}) {
        const auto model = neckModel(g);
        const Part::TopoShape off = booleanOf(Part::OpCodes::Fuse, model, Part::BooleanSliverMerge::Off);
        const Part::TopoShape merged = booleanOf(Part::OpCodes::Fuse, model);
        EXPECT_TRUE(BRepCheck_Analyzer(merged.getShape()).IsValid()) << "g " << g;
        EXPECT_EQ(faceCount(merged.getShape()), faceCount(off.getShape()) + 1) << "g " << g;
        EXPECT_EQ(countOf(merged.getShape(), TopAbs_EDGE), countOf(off.getShape(), TopAbs_EDGE) + 1)
            << "g " << g;
        EXPECT_EQ(countOf(merged.getShape(), TopAbs_VERTEX), countOf(off.getShape(), TopAbs_VERTEX))
            << "g " << g;
        const std::vector<double> tops = topsAt10(merged.getShape());
        ASSERT_EQ(tops.size(), 2u) << "g " << g;
        // Onshape: A 50 each. Here each piece's edge on the boss wall keeps its curve from y g
        // to the merged vertex (rule 2's merge): the wire closes through the tolerant vertex only,
        // and the area integrated over it is 50 within the gap's own 5 x g
        for (double area : tops) {
            EXPECT_NEAR(area, 50, 5 * g + 1e-9) << "g " << g;
        }
        EXPECT_GE(wallsAt(merged.getShape(), 0), 1) << "g " << g;
        EXPECT_GE(wallsAt(merged.getShape(), g), 1) << "g " << g;
        const TopoDS_Edge joint = jointBetween(merged.getShape(), g, 5, 15);
        ASSERT_FALSE(joint.IsNull()) << "g " << g;
        for (const TopoDS_Vertex& vertex : {TopExp::FirstVertex(joint), TopExp::LastVertex(joint)}) {
            EXPECT_NEAR(BRep_Tool::Pnt(vertex).Y(), g / 2, 0.0003) << "g " << g;
        }
        EXPECT_LE(BRep_Tool::Tolerance(joint), 0.6 * g) << "g " << g;
        Part::TopoShape refined(merged);
        refined = refined.makeElementRefine();
        EXPECT_EQ(faceCount(refined.getShape()), 11) << "g " << g;
        EXPECT_EQ(countOf(refined.getShape(), TopAbs_EDGE), 25) << "g " << g;
        EXPECT_EQ(countOf(refined.getShape(), TopAbs_VERTEX), 16) << "g " << g;
    }
    // At g 0.01002 the top stays one face, untouched
    {
        const auto model = neckModel(0.01002);
        const Part::TopoShape off = booleanOf(Part::OpCodes::Fuse, model, Part::BooleanSliverMerge::Off);
        const Part::TopoShape on = booleanOf(Part::OpCodes::Fuse, model);
        EXPECT_EQ(faceCount(on.getShape()), faceCount(off.getShape()));
        EXPECT_EQ(topsAt10(on.getShape()).size(), 1u);
        EXPECT_EQ(reasonsLeft(model)["strip over its constant"], 1);
    }
}

TEST_F(SliverMergeTest, aNeckBetweenPlacedOperandsIsMergedAndNamed)
{
    if (environmentDecides()) {
        GTEST_SKIP() << "FREECAD_CH_MERGE_SLIVERS is set";
    }
    SliverMergeSwitch on(true);
    gp_Trsf turn;
    turn.SetRotation(gp_Ax1(gp_Pnt(0, 0, 0), gp::DZ()), 0.5);
    gp_Trsf shift;
    shift.SetTranslation(gp_Vec(100, 50, -20));
    const TopLoc_Location placed(shift * turn);
    std::vector<Part::TopoShape> model = neckModel(0.006);
    for (auto& shape : model) {
        shape = Part::TopoShape(shape.getShape().Moved(placed), shape.Tag);
    }
    const Part::TopoShape off = booleanOf(Part::OpCodes::Fuse, model, Part::BooleanSliverMerge::Off);
    const Part::TopoShape merged = booleanOf(Part::OpCodes::Fuse, model);
    EXPECT_EQ(faceCount(merged.getShape()), faceCount(off.getShape()) + 1);
    EXPECT_TRUE(BRepCheck_Analyzer(merged.getShape()).IsValid());
    // Every face, edge and vertex left has a name
    for (const char* type : {"Face", "Edge", "Vertex"}) {
        const int count = merged.countSubShapes(type);
        for (int i = 1; i <= count; ++i) {
            EXPECT_TRUE(merged.getMappedName(Data::IndexedName::fromConst(type, i))) << type << i;
        }
    }
    // Every name the switch-off result has still finds an element, but the top's and A's: each is
    // split as the Boolean names a split face or edge, its two pieces named from it (section 5).
    // B names the joint; v's names their merged vertices
    std::map<std::string, int> gone;
    std::map<std::string, int> pieces;
    for (const char* type : {"Face", "Edge", "Vertex"}) {
        const int count = off.countSubShapes(type);
        for (int i = 1; i <= count; ++i) {
            const auto name = off.getMappedName(Data::IndexedName::fromConst(type, i));
            ASSERT_TRUE(name) << type << i;
            if (merged.getIndexedName(name)) {
                continue;
            }
            ++gone[type];
            const std::string prefix = name.toString() + "|";
            for (int j = 1; j <= merged.countSubShapes(type); ++j) {
                const auto now = merged.getMappedName(Data::IndexedName::fromConst(type, j));
                if (now.toString().rfind(prefix, 0) == 0) {
                    ++pieces[type];
                }
            }
        }
    }
    EXPECT_EQ(gone["Face"], 1);
    EXPECT_EQ(pieces["Face"], 2);
    EXPECT_EQ(gone["Edge"], 1);
    EXPECT_EQ(pieces["Edge"], 2);
    EXPECT_EQ(gone["Vertex"], 0);
}

TEST_F(SliverMergeTest, anOpenEndThatIsNotSquareAndMixedEndsAreLeft)
{
    if (environmentDecides()) {
        GTEST_SKIP() << "FREECAD_CH_MERGE_SLIVERS is set";
    }
    SliverMergeSwitch on(true);
    // Case 29: the neck with the boss's corners rounded 0.5 (row Q8), and a strip with one square
    // and one run-out end (rule 2, "mixed ends"): untouched, logged
    for (double g : {0.006, 0.0100}) {
        const auto rounded = neckModel(g, 0.5);
        const Part::TopoShape off = booleanOf(Part::OpCodes::Fuse, rounded, Part::BooleanSliverMerge::Off);
        const Part::TopoShape on = booleanOf(Part::OpCodes::Fuse, rounded);
        EXPECT_EQ(faceCount(on.getShape()), faceCount(off.getShape())) << "rounded g " << g;
        EXPECT_EQ(countOf(on.getShape(), TopAbs_EDGE), countOf(off.getShape(), TopAbs_EDGE))
            << "rounded g " << g;
        EXPECT_GE(reasonsLeft(rounded)["open end not square"], 1) << "rounded g " << g;

        const auto mixed = mixedEndsModel(g);
        const Part::TopoShape mixedOff = booleanOf(Part::OpCodes::Fuse, mixed, Part::BooleanSliverMerge::Off);
        const Part::TopoShape mixedOn = booleanOf(Part::OpCodes::Fuse, mixed);
        EXPECT_TRUE(BRepCheck_Analyzer(mixedOff.getShape()).IsValid()) << "mixed g " << g;
        EXPECT_EQ(faceCount(mixedOn.getShape()), faceCount(mixedOff.getShape())) << "mixed g " << g;
        EXPECT_EQ(reasonsLeft(mixed)["mixed ends"], 1) << "mixed g " << g;
    }
}

TEST_F(SliverMergeTest, twoNecksMeetingAtACornerAreLeftAndASquareAndOpenNeckIsMerged)
{
    if (environmentDecides()) {
        GTEST_SKIP() << "FREECAD_CH_MERGE_SLIVERS is set";
    }
    SliverMergeSwitch on(true);
    const double g = 0.006;
    const TopoDS_Shape box = BRepPrimAPI_MakeBox(gp_Pnt(0, 0, 0), 20, 10, 10).Shape();
    // Case 16: a boss set g in from the walls y 0 and x 0; its two necks meet at its corner (g, g)
    {
        const std::vector<Part::TopoShape> model {
            Part::TopoShape(box, 1),
            Part::TopoShape(BRepPrimAPI_MakeBox(gp_Pnt(g, g, 10), 15 - g, 10 - g, 0.2).Shape(), 2)
        };
        const Part::TopoShape off = booleanOf(Part::OpCodes::Fuse, model, Part::BooleanSliverMerge::Off);
        const Part::TopoShape on = booleanOf(Part::OpCodes::Fuse, model);
        EXPECT_EQ(faceCount(on.getShape()), faceCount(off.getShape()));
        EXPECT_EQ(countOf(on.getShape(), TopAbs_EDGE), countOf(off.getShape(), TopAbs_EDGE));
        EXPECT_EQ(reasonsLeft(model)["shared end"], 2);
    }
    // By the rule only (rule 2: each end square or open; not banked): a boss over x 0..15 leaves a
    // strip with a square end on the wall x 0 and an open end at x 15. Merged: the top keeps one
    // face, the end edge and B go, A is cut at the foot (15, 0); one edge and one vertex fewer
    {
        const std::vector<Part::TopoShape> model {
            Part::TopoShape(box, 1),
            Part::TopoShape(BRepPrimAPI_MakeBox(gp_Pnt(0, g, 10), 15, 10 - g, 0.2).Shape(), 2)
        };
        const Part::TopoShape off = booleanOf(Part::OpCodes::Fuse, model, Part::BooleanSliverMerge::Off);
        const Part::TopoShape merged = booleanOf(Part::OpCodes::Fuse, model);
        EXPECT_TRUE(BRepCheck_Analyzer(merged.getShape()).IsValid());
        EXPECT_EQ(faceCount(merged.getShape()), faceCount(off.getShape()));
        EXPECT_EQ(countOf(merged.getShape(), TopAbs_EDGE), countOf(off.getShape(), TopAbs_EDGE) - 1);
        EXPECT_EQ(countOf(merged.getShape(), TopAbs_VERTEX), countOf(off.getShape(), TopAbs_VERTEX) - 1);
        const TopoDS_Edge joint = jointBetween(merged.getShape(), g, 0, 15);
        ASSERT_FALSE(joint.IsNull());
        for (const TopoDS_Vertex& vertex : {TopExp::FirstVertex(joint), TopExp::LastVertex(joint)}) {
            EXPECT_NEAR(BRep_Tool::Pnt(vertex).Y(), g / 2, 0.0003);
        }
        const std::vector<double> tops = topsAt10(merged.getShape());
        ASSERT_EQ(tops.size(), 1u);
        EXPECT_NEAR(tops.front(), 50, 5 * g + 1e-9);
    }
}

TEST_F(SliverMergeTest, severalNecksOfOneFaceAreMerged)
{
    if (environmentDecides()) {
        GTEST_SKIP() << "FREECAD_CH_MERGE_SLIVERS is set";
    }
    SliverMergeSwitch on(true);
    const TopoDS_Shape box = BRepPrimAPI_MakeBox(gp_Pnt(0, 0, 0), 20, 10, 10).Shape();
    for (double g : {0.006, 0.0100}) {
        // Two bosses x 2..8 and 12..18, y g..10: two necks on one A (review n1, T1). The top
        // falls in three pieces x 0..2, 8..12 and 18..20
        {
            TopoDS_Shape bosses = BRepAlgoAPI_Fuse(
                BRepPrimAPI_MakeBox(gp_Pnt(2, g, 10), 6, 10 - g, 0.2).Shape(),
                BRepPrimAPI_MakeBox(gp_Pnt(12, g, 10), 6, 10 - g, 0.2).Shape()
            ).Shape();
            const std::vector<Part::TopoShape> model {Part::TopoShape(box, 1), Part::TopoShape(bosses, 2)};
            const Part::TopoShape off = booleanOf(Part::OpCodes::Fuse, model, Part::BooleanSliverMerge::Off);
            const Part::TopoShape merged = booleanOf(Part::OpCodes::Fuse, model);
            EXPECT_TRUE(BRepCheck_Analyzer(merged.getShape()).IsValid()) << "two bosses g " << g;
            EXPECT_EQ(faceCount(merged.getShape()), faceCount(off.getShape()) + 2) << "two bosses g " << g;
            const std::vector<double> tops = topsAt10(merged.getShape());
            ASSERT_EQ(tops.size(), 3u) << "two bosses g " << g;
            EXPECT_NEAR(tops[0], 20, 6 * g + 1e-9) << "two bosses g " << g;
            EXPECT_NEAR(tops[1], 20, 6 * g + 1e-9) << "two bosses g " << g;
            EXPECT_NEAR(tops[2], 40, 6 * g + 1e-9) << "two bosses g " << g;
            EXPECT_FALSE(jointBetween(merged.getShape(), g, 2, 8).IsNull()) << "two bosses g " << g;
            EXPECT_FALSE(jointBetween(merged.getShape(), g, 12, 18).IsNull()) << "two bosses g " << g;
        }
        // A boss x 5..20, y g..10 - g: necks on two A's (y 0 and y 10), each with a square end on
        // the wall x 20 and an open end at x 5. The top keeps one face, x 0..5
        {
            const std::vector<Part::TopoShape> model {
                Part::TopoShape(box, 1),
                Part::TopoShape(BRepPrimAPI_MakeBox(gp_Pnt(5, g, 10), 15, 10 - 2 * g, 0.2).Shape(), 2)
            };
            const Part::TopoShape off = booleanOf(Part::OpCodes::Fuse, model, Part::BooleanSliverMerge::Off);
            const Part::TopoShape merged = booleanOf(Part::OpCodes::Fuse, model);
            EXPECT_TRUE(BRepCheck_Analyzer(merged.getShape()).IsValid()) << "two sides g " << g;
            EXPECT_EQ(faceCount(merged.getShape()), faceCount(off.getShape())) << "two sides g " << g;
            EXPECT_EQ(countOf(merged.getShape(), TopAbs_VERTEX), countOf(off.getShape(), TopAbs_VERTEX) - 2)
                << "two sides g " << g;
            const std::vector<double> tops = topsAt10(merged.getShape());
            ASSERT_EQ(tops.size(), 1u) << "two sides g " << g;
            EXPECT_NEAR(tops[0], 50, 10 * g + 1e-9) << "two sides g " << g;
        }
    }
}

TEST_F(SliverMergeTest, necksOfTwoFacesOnOneEdgeAreMerged)
{
    if (environmentDecides()) {
        GTEST_SKIP() << "FREECAD_CH_MERGE_SLIVERS is set";
    }
    SliverMergeSwitch on(true);
    // Review n1b: a boss on the top (x 2..8, y g..10) leaves a neck of the top along the edge
    // y 0, z 10; a block on the front (x 12..18, y -0.2..0, z 0..10 - g) leaves a neck of the front
    // along the same edge. Each face's walk keeps the other's middle as an edge: both merge, the
    // top and the front each in two pieces
    const double g = 0.006;
    const TopoDS_Shape box = BRepPrimAPI_MakeBox(gp_Pnt(0, 0, 0), 20, 10, 10).Shape();
    const TopoDS_Shape tools = BRepAlgoAPI_Fuse(
        BRepPrimAPI_MakeBox(gp_Pnt(2, g, 10), 6, 10 - g, 0.2).Shape(),
        BRepPrimAPI_MakeBox(gp_Pnt(12, -0.2, 0), 6, 0.2, 10 - g).Shape()
    ).Shape();
    const std::vector<Part::TopoShape> model {Part::TopoShape(box, 1), Part::TopoShape(tools, 2)};
    const Part::TopoShape off = booleanOf(Part::OpCodes::Fuse, model, Part::BooleanSliverMerge::Off);
    const Part::TopoShape merged = booleanOf(Part::OpCodes::Fuse, model);
    EXPECT_TRUE(BRepCheck_Analyzer(merged.getShape()).IsValid());
    EXPECT_EQ(faceCount(merged.getShape()), faceCount(off.getShape()) + 2);
    EXPECT_EQ(topsAt10(merged.getShape()).size(), 2u);
    EXPECT_FALSE(jointBetween(merged.getShape(), g, 2, 8).IsNull());
}

namespace
{
/** RB241's model at scale \a s: box x 0..20s, y 0..10s, z 0..10s and a boss y g..10s, z 10s..10.2s
 * fused (the merge on or off) and refined, as PartDesign's pads give it; then a fillet of radius
 * r on the box's vertical edge at (20s, 0), through the merged joint at (20s, g/2, 10s) */
struct JointFillet
{
    Part::TopoShape fused;
    Part::TopoShape rounded;
};

/// The box's vertical edge at (20s, 0): from z 0 to z 10s, its ends within g of x 20s, y 0
TopoDS_Edge boxEdge(const TopoDS_Shape& shape, double s, double g)
{
    for (TopExp_Explorer it(shape, TopAbs_EDGE); it.More(); it.Next()) {
        const TopoDS_Edge edge = TopoDS::Edge(it.Current());
        TopoDS_Vertex first;
        TopoDS_Vertex last;
        TopExp::Vertices(edge, first, last);
        const gp_Pnt a = BRep_Tool::Pnt(first);
        const gp_Pnt b = BRep_Tool::Pnt(last);
        auto atCorner = [&](const gp_Pnt& p) {
            return std::abs(p.X() - 20 * s) <= g && std::abs(p.Y()) <= g;
        };
        if (atCorner(a) && atCorner(b) && std::abs(std::abs(a.Z() - b.Z()) - 10 * s) <= g) {
            return edge;
        }
    }
    return {};
}

JointFillet jointFillet(double s, double g, double r, bool merge)
{
    const std::vector<Part::TopoShape> model {
        Part::TopoShape(BRepPrimAPI_MakeBox(gp_Pnt(0, 0, 0), 20 * s, 10 * s, 10 * s).Shape(), 1),
        Part::TopoShape(
            BRepPrimAPI_MakeBox(gp_Pnt(0, g, 10 * s), 20 * s, 10 * s - g, 0.2 * s).Shape(),
            2
        )
    };
    JointFillet out;
    out.fused = booleanOf(
        Part::OpCodes::Fuse,
        model,
        merge ? Part::BooleanSliverMerge::Feature : Part::BooleanSliverMerge::Off
    );
    out.fused = out.fused.makeElementRefine();
    const TopoDS_Edge edge = boxEdge(out.fused.getShape(), s, g);
    if (edge.IsNull()) {
        return out;
    }
    out.rounded = Part::TopoShape(4L);
    try {
        out.rounded.makeElementFillet(out.fused, {Part::TopoShape(edge)}, r, r);
    }
    catch (const Base::Exception&) {
        out.rounded = Part::TopoShape();
    }
    catch (const Standard_Failure&) {
        out.rounded = Part::TopoShape();
    }
    return out;
}

/// The faces of \a shape on cylinders along z of radius \a r
std::vector<TopoDS_Face> roundsOf(const TopoDS_Shape& shape, double r)
{
    std::vector<TopoDS_Face> found;
    for (TopExp_Explorer it(shape, TopAbs_FACE); it.More(); it.Next()) {
        BRepAdaptor_Surface surface(TopoDS::Face(it.Current()));
        if (surface.GetType() == GeomAbs_Cylinder
            && surface.Cylinder().Axis().Direction().IsParallel(gp::DZ(), 1e-9)
            && std::abs(surface.Cylinder().Radius() - r) < 1e-7 * std::max(1.0, r)) {
            found.push_back(TopoDS::Face(it.Current()));
        }
    }
    return found;
}

/// The edges two faces share
int sharedEdges(const TopoDS_Face& a, const TopoDS_Face& b)
{
    TopTools_IndexedMapOfShape inA;
    TopExp::MapShapes(a, TopAbs_EDGE, inA);
    int count = 0;
    TopTools_IndexedMapOfShape inB;
    TopExp::MapShapes(b, TopAbs_EDGE, inB);
    for (int i = 1; i <= inB.Extent(); ++i) {
        count += inA.Contains(inB(i)) ? 1 : 0;
    }
    return count;
}
}  // namespace

TEST_F(SliverMergeTest, aFilletThroughAMergedJointGivesTwoRoundsAsRB241)
{
    if (environmentDecides()) {
        GTEST_SKIP() << "FREECAD_CH_MERGE_SLIVERS is set";
    }
    SliverMergeSwitch on(true);
    // ops#1082 L1, Onshape's RB241: the one edge picked rounds the box's edge and the boss's edge
    // beyond the joint, two exact rounds sharing one tolerant arc: F9 E20 V13. Each round's area
    // is its closed form, a quarter turn x r x its length (10s and 0.2s).
    // From MakeBox's boxes, as from PartDesign's pads: one cut by both tools there depended on the
    // operands' data (notes/sliver-merge-1082.md section 25)
    for (const auto& [s, g] : std::vector<std::pair<double, double>> {
             {1.0, 0.01}, {3.0, 0.01}, {200.0, 0.006}, {200.0, 0.01}
         }) {
        const JointFillet built = jointFillet(s, g, s, true);
        const TopoDS_Shape& shape = built.rounded.getShape();
        ASSERT_FALSE(shape.IsNull()) << "s " << s << " g " << g;
        EXPECT_TRUE(BRepCheck_Analyzer(shape).IsValid()) << "s " << s << " g " << g;
        EXPECT_EQ(countOf(shape, TopAbs_FACE), 9) << "s " << s << " g " << g;
        EXPECT_EQ(countOf(shape, TopAbs_EDGE), 20) << "s " << s << " g " << g;
        EXPECT_EQ(countOf(shape, TopAbs_VERTEX), 13) << "s " << s << " g " << g;
        const auto rounds = roundsOf(shape, s);
        ASSERT_EQ(rounds.size(), 2U) << "s " << s << " g " << g;
        EXPECT_EQ(sharedEdges(rounds[0], rounds[1]), 1) << "s " << s << " g " << g;
        std::vector<double> areas;
        for (const auto& face : rounds) {
            areas.push_back(Part::MassProperties::area(face));
        }
        std::sort(areas.begin(), areas.end());
        const double quarter = std::numbers::pi / 2 * s;
        EXPECT_NEAR(areas[0], quarter * 0.2 * s, 1e-6 * quarter * s) << "s " << s << " g " << g;
        EXPECT_NEAR(areas[1], quarter * 10 * s, 1e-6 * quarter * s) << "s " << s << " g " << g;
        // Every face keeps a name, the two rounds two different ones
        std::set<std::string> roundNames;
        for (int i = 1; i <= countOf(shape, TopAbs_FACE); ++i) {
            const auto name = built.rounded.getMappedName(Data::IndexedName::fromConst("Face", i));
            EXPECT_TRUE(name) << "s " << s << " g " << g << " Face" << i;
        }
        for (const auto& face : rounds) {
            const int index = built.rounded.findShape(face);
            roundNames.insert(
                built.rounded.getMappedName(Data::IndexedName::fromConst("Face", index)).toString()
            );
        }
        EXPECT_EQ(roundNames.size(), 2U) << "s " << s << " g " << g;
        // Written and read back: the same counts, valid
        std::istringstream in(written(shape));
        TopoDS_Shape read;
        BRep_Builder builder;
        BRepTools::Read(read, in, builder);
        EXPECT_TRUE(BRepCheck_Analyzer(read).IsValid()) << "s " << s << " g " << g;
        EXPECT_EQ(countOf(read, TopAbs_EDGE), 20) << "s " << s << " g " << g;
        EXPECT_EQ(roundsOf(read, s).size(), 2U) << "s " << s << " g " << g;
    }
}

TEST_F(SliverMergeTest, aJointWithAnUnrelatedEdgeStaysOccts)
{
    if (environmentDecides()) {
        GTEST_SKIP() << "FREECAD_CH_MERGE_SLIVERS is set";
    }
    SliverMergeSwitch on(true);
    // Skeptic 22, 3: the joint's edge picked with an edge that does not end at a joint (the box's
    // bottom edge at y 10s), below the limit: the construction would rebuild that edge too, so it
    // refuses and OCCT's result stands, one round along z
    const double s = 3.0;
    const double g = 0.01;
    const std::vector<Part::TopoShape> model {
        Part::TopoShape(BRepPrimAPI_MakeBox(gp_Pnt(0, 0, 0), 20 * s, 10 * s, 10 * s).Shape(), 1),
        Part::TopoShape(
            BRepPrimAPI_MakeBox(gp_Pnt(0, g, 10 * s), 20 * s, 10 * s - g, 0.2 * s).Shape(),
            2
        )
    };
    Part::TopoShape fused = booleanOf(Part::OpCodes::Fuse, model, Part::BooleanSliverMerge::Feature);
    fused = fused.makeElementRefine();
    const TopoDS_Edge joint = boxEdge(fused.getShape(), s, g);
    ASSERT_FALSE(joint.IsNull());
    TopoDS_Edge bottom;
    for (TopExp_Explorer it(fused.getShape(), TopAbs_EDGE); it.More(); it.Next()) {
        const TopoDS_Edge& edge = TopoDS::Edge(it.Current());
        TopoDS_Vertex first;
        TopoDS_Vertex last;
        TopExp::Vertices(edge, first, last);
        const gp_Pnt a = BRep_Tool::Pnt(first);
        const gp_Pnt b = BRep_Tool::Pnt(last);
        if (std::abs(a.Y() - 10 * s) < 1e-7 && std::abs(b.Y() - 10 * s) < 1e-7
            && std::abs(a.Z()) < 1e-7 && std::abs(b.Z()) < 1e-7) {
            bottom = edge;
        }
    }
    ASSERT_FALSE(bottom.IsNull());
    Part::TopoShape rounded(4L);
    rounded.makeElementFillet(fused, {Part::TopoShape(joint), Part::TopoShape(bottom)}, s, s);
    ASSERT_FALSE(rounded.isNull());
    EXPECT_TRUE(BRepCheck_Analyzer(rounded.getShape()).IsValid());
    EXPECT_EQ(roundsOf(rounded.getShape(), s).size(), 1U);
}

TEST_F(SliverMergeTest, aFilletWithoutAMergedJointIsOcctsOwn)
{
    if (environmentDecides()) {
        GTEST_SKIP() << "FREECAD_CH_MERGE_SLIVERS is set";
    }
    SliverMergeSwitch on(true);
    // Past the merge's width (g 0.01002 at s 3) the strip stays and there is no joint; with the
    // merge off the same: OCCT rounds the box's edge alone, one round, as before L1
    for (const auto& [s, g, merge] : std::vector<std::tuple<double, double, bool>> {
             {3.0, 0.01002, true}, {3.0, 0.01, false}, {200.0, 0.006, false}
         }) {
        const JointFillet built = jointFillet(s, g, s, merge);
        const TopoDS_Edge picked = boxEdge(built.fused.getShape(), s, g);
        ASSERT_FALSE(picked.IsNull()) << "s " << s << " g " << g << " merge " << merge;
        ASSERT_FALSE(built.rounded.isNull()) << "s " << s << " g " << g << " merge " << merge;
        EXPECT_TRUE(BRepCheck_Analyzer(built.rounded.getShape()).IsValid());
        EXPECT_EQ(roundsOf(built.rounded.getShape(), s).size(), 1U)
            << "s " << s << " g " << g << " merge " << merge;
    }
}

namespace
{
/// Review n1's thin boss (T2): the box and a boss x 5..20, y g..2g, z 10..10.2: a neck with a
/// square end on the wall x 20; \a height the box's
std::vector<Part::TopoShape> thinBossModel(double g, double height = 10, bool endAtX0 = false)
{
    return {
        Part::TopoShape(BRepPrimAPI_MakeBox(gp_Pnt(0, 0, 0), 20, 10, height).Shape(), 1),
        Part::TopoShape(BRepPrimAPI_MakeBox(gp_Pnt(endAtX0 ? 0 : 5, g, height), 15, g, 0.2).Shape(), 2)
    };
}

/// The merged result's faces with the event's merged ones replaced by its originals
TopoDS_Compound unmergedFaces(const TopoDS_Shape& merged, const Part::SliverMergeEvent& event)
{
    TopTools_IndexedMapOfShape replaced;
    for (const TopoDS_Shape& face : event.merged) {
        replaced.Add(face);
    }
    BRep_Builder builder;
    TopoDS_Compound faces;
    builder.MakeCompound(faces);
    for (TopExp_Explorer it(merged, TopAbs_FACE); it.More(); it.Next()) {
        if (!replaced.Contains(it.Current())) {
            builder.Add(faces, it.Current());
        }
    }
    for (const TopoDS_Shape& face : event.originals) {
        builder.Add(faces, face);
    }
    return faces;
}
}  // namespace

TEST_F(SliverMergeTest, aMergeRecordsTheFacesItReplacedForTheVolume)
{
    if (environmentDecides()) {
        GTEST_SKIP() << "FREECAD_CH_MERGE_SLIVERS is set";
    }
    SliverMergeSwitch on(true);
    // ops#1082 T2 (notes/sliver-merge-1082.md section 27): OCCT integrates the merged faces short
    // (the thin boss: whole V 1999.7266 against 2000.018). The event's originals in place of its
    // merged faces give the unmerged Boolean's volume exactly, by both integrations
    struct Case
    {
        const char* name;
        std::vector<Part::TopoShape> model;
    };
    const std::vector<Case> cases {
        // (Review n1's thin boss with its end on the wall x 20, built from two boxes, sits on the
        // merge's area bound at box height 10: notes/sliver-merge-1082.md section 28. Its
        // PartDesign form is TestResultCheck's TestSliverMergeVolume)
        {"thin boss g 0.0100 end at x 0", thinBossModel(0.0100, 10, true)},
        {"ledge strip g 0.006", ledgeModel(true, 0.006)},
        {"neck g 0.006", neckModel(0.006)},
        // The neck's square end on the wall x 0, by its faces' UV bounds: the merge's area bound
        // passes with room here at both box heights (at x 20 it sits on the bound at height 10 and
        // refuses at 20: notes/sliver-merge-1082.md section 28)
        {"thin boss end at x 0, box 10 high", thinBossModel(0.006, 10, true)},
        {"thin boss end at x 0, box 20 high", thinBossModel(0.006, 20, true)},
    };
    for (const auto& [name, model] : cases) {
        const Part::TopoShape off = booleanOf(Part::OpCodes::Fuse, model, Part::BooleanSliverMerge::Off);
        const Part::TopoShape merged = booleanOf(Part::OpCodes::Fuse, model);
        const auto events = Part::recentSliverMerges();
        ASSERT_FALSE(events.empty()) << name;
        // The newest event is this Boolean's: its merged faces are this result's (an older event's
        // are another result's, whatever the registry's size)
        const Part::SliverMergeEvent& event = events.back();
        ASSERT_FALSE(event.merged.empty()) << name;
        TopTools_IndexedMapOfShape faces;
        TopExp::MapShapes(merged.getShape(), TopAbs_FACE, faces);
        for (const TopoDS_Shape& face : event.merged) {
            ASSERT_TRUE(faces.Contains(face)) << name;
        }
        const double exact = Part::MassProperties::volume(off.getShape(), true);
        const TopoDS_Compound unmerged = unmergedFaces(merged.getShape(), event);
        EXPECT_NEAR(Part::MassProperties::volume(unmerged), exact, 1e-9 * exact) << name;
        EXPECT_NEAR(Part::MassProperties::volume(unmerged, true), exact, 1e-9 * exact) << name;
    }
}

TEST_F(SliverMergeTest, noMergeRecordsNoEvent)
{
    if (environmentDecides()) {
        GTEST_SKIP() << "FREECAD_CH_MERGE_SLIVERS is set";
    }
    // Merging off, and a Boolean with nothing to merge, add no event
    const auto model = thinBossModel(0.006);
    const auto before = Part::recentSliverMerges();
    {
        SliverMergeSwitch off(false);
        booleanOf(Part::OpCodes::Fuse, model);
    }
    {
        SliverMergeSwitch on(true);
        booleanOf(Part::OpCodes::Fuse, thinBossModel(0.5));
    }
    const auto after = Part::recentSliverMerges();
    ASSERT_EQ(after.size(), before.size());
    if (!before.empty()) {
        EXPECT_TRUE(after.back().merged.front().IsEqual(before.back().merged.front()));
    }
}
