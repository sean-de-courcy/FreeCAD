// SPDX-License-Identifier: LGPL-2.1-or-later

// The exact construction of the fillets and chamfers OCCT refuses (ops#300; design:
// notes/fillet-workarounds.md in the ops repository). Designed models only; every expectation is
// the analytic volume, or OCCT's own result where OCCT works.

#include <algorithm>
#include <array>
#include <cmath>
#include <functional>
#include <limits>
#include <memory>
#include <numbers>
#include <tuple>
#include <set>
#include <sstream>
#include <gtest/gtest.h>

#include "src/App/InitApplication.h"
#include <App/ElementNamingUtils.h>
#include <App/ElementSolver.h>
#include <App/NameTable.h>
#include <Base/Exception.h>
#include <Mod/Part/App/FilletFallback.h>
#include <Mod/Part/App/StepTimes.h>
#include <Mod/Part/App/KernelBudget.h>
#include <Mod/Part/App/MassProperties.h>
#include <Mod/Part/App/TopoShape.h>
#include <Mod/Part/App/TopoShapeOpCode.h>

#include <BRepAlgoAPI_Common.hxx>
#include <BRepAlgoAPI_Cut.hxx>
#include <BRepAlgoAPI_Fuse.hxx>
#include <BRepBndLib.hxx>
#include <Bnd_Box.hxx>
#include <BRepBuilderAPI_GTransform.hxx>
#include <BRepBuilderAPI_MakeEdge.hxx>
#include <BRepBuilderAPI_MakeFace.hxx>
#include <BRepBuilderAPI_MakePolygon.hxx>
#include <BRepBuilderAPI_MakeWire.hxx>
#include <BRepCheck_Analyzer.hxx>
#include <BRepFilletAPI_MakeChamfer.hxx>
#include <BRepFilletAPI_MakeFillet.hxx>
#include <BRepGProp.hxx>
#include <BRepOffsetAPI_ThruSections.hxx>
#include <BRepPrimAPI_MakeBox.hxx>
#include <BRepPrimAPI_MakeCone.hxx>
#include <BRepPrimAPI_MakeCylinder.hxx>
#include <BRepPrimAPI_MakePrism.hxx>
#include <BRepPrimAPI_MakeRevol.hxx>
#include <BRepPrimAPI_MakeSphere.hxx>
#include <BRepAdaptor_Curve.hxx>
#include <BRepBuilderAPI_Transform.hxx>
#include <BRepAdaptor_Surface.hxx>
#include <BRep_Builder.hxx>
#include <ShapeFix_ShapeTolerance.hxx>
#include <BRep_Tool.hxx>
#include <chrono>
#include <Message_ProgressRange.hxx>
#include <GC_MakeArcOfCircle.hxx>
#include <GC_MakeArcOfEllipse.hxx>
#include <Geom_BSplineCurve.hxx>
#include <Geom_Curve.hxx>
#include <GeomAPI_Interpolate.hxx>
#include <GProp_GProps.hxx>
#include <ShapeUpgrade_UnifySameDomain.hxx>
#include <Standard_ProgramError.hxx>
#include <StdFail_NotDone.hxx>
#include <TopExp.hxx>
#include <TopExp_Explorer.hxx>
#include <TopLoc_Location.hxx>
#include <TopTools_IndexedDataMapOfShapeListOfShape.hxx>
#include <TopTools_IndexedMapOfShape.hxx>
#include <TColgp_HArray1OfPnt.hxx>
#include <TopoDS.hxx>
#include <gp.hxx>
#include <gp_Ax2.hxx>
#include <gp_Circ.hxx>
#include <gp_Elips.hxx>
#include <gp_GTrsf.hxx>
#include <gp_Lin.hxx>
#include <gp_Mat.hxx>
#include <gp_Pln.hxx>
#include <gp_Trsf.hxx>
#include <gp_XY.hxx>

// NOLINTBEGIN(readability-magic-numbers,cppcoreguidelines-avoid-magic-numbers)

using namespace Part;
namespace FF = Part::FilletFallback;

namespace
{

constexpr double pi = std::numbers::pi;

/// The section of a 90 degree fillet, and its centroid's distance from each face
double filletSection(double r)
{
    return r * r * (1 - pi / 4);
}

double filletCentroid(double r)
{
    return r * (10 - 3 * pi) / (12 - 3 * pi);
}

/// The fillet section at a dihedral angle alpha (between the faces, through the material)
double filletSection(double r, double alpha)
{
    return r * r * (1 / std::tan(alpha / 2) - (pi - alpha) / 2);
}

double volume(const TopoDS_Shape& shape)
{
    GProp_GProps props;
    BRepGProp::VolumeProperties(shape, props);
    return props.Mass();
}

int count(const TopoDS_Shape& shape, TopAbs_ShapeEnum type)
{
    TopTools_IndexedMapOfShape map;
    TopExp::MapShapes(shape, type, map);
    return map.Extent();
}

int countSolidsOf(const TopoDS_Shape& shape)
{
    int count = 0;
    for (TopExp_Explorer it(shape, TopAbs_SOLID); it.More(); it.Next()) {
        ++count;
    }
    return count;
}

TopoDS_Shape box(double x, double y, double z, gp_Pnt at = gp_Pnt())
{
    return BRepPrimAPI_MakeBox(at, x, y, z).Shape();
}

/// A box filling the side of the plane the normal points to (within size of the point)
TopoDS_Shape beyondPlane(const gp_Pnt& point, const gp_Dir& normal, double size)
{
    gp_Ax2 frame(point, normal);
    gp_Vec diagonal = gp_Vec(frame.XDirection()) + gp_Vec(frame.YDirection());
    gp_Ax2 corner(point.Translated(diagonal * -size), normal, frame.XDirection());
    return BRepPrimAPI_MakeBox(corner, 2 * size, 2 * size, size).Shape();
}

/// A prism of the polygon (in the plane x = 0, points as (y, z)) along x
TopoDS_Shape profileAlongX(const std::vector<std::pair<double, double>>& yz, double length)
{
    BRepBuilderAPI_MakePolygon polygon;
    for (auto [y, z] : yz) {
        polygon.Add(gp_Pnt(0, y, z));
    }
    polygon.Close();
    TopoDS_Face face = BRepBuilderAPI_MakeFace(polygon.Wire(), Standard_True).Face();
    return BRepPrimAPI_MakePrism(face, gp_Vec(length, 0, 0)).Shape();
}

/// A prism of the polygon (in the plane y = 0, points as (x, z)) along y
TopoDS_Shape profileAlongY(const std::vector<std::pair<double, double>>& xz, double length)
{
    BRepBuilderAPI_MakePolygon polygon;
    for (auto [x, z] : xz) {
        polygon.Add(gp_Pnt(x, 0, z));
    }
    polygon.Close();
    TopoDS_Face face = BRepBuilderAPI_MakeFace(polygon.Wire(), Standard_True).Face();
    return BRepPrimAPI_MakePrism(face, gp_Vec(0, length, 0)).Shape();
}

/// A step: a block 30 x 20 x 10 with a block 30 x 10 x 4 on its back half; the riser at y = 10
/// has its concave edge at z = 10 and its convex edge at z = 14
TopoDS_Shape step()
{
    return profileAlongX({{0, 0}, {20, 0}, {20, 14}, {10, 14}, {10, 10}, {0, 10}}, 30);
}

/// A tube: radii 10 and 6, height 10
TopoDS_Shape tube()
{
    BRepAlgoAPI_Cut cut(
        BRepPrimAPI_MakeCylinder(10, 10).Shape(),
        BRepPrimAPI_MakeCylinder(6, 10).Shape()
    );
    return cut.Shape();
}

/// A stadium plate: straight sides 20 long, width 4, height 3, half circles of radius 2 at
/// x = 0 and x = 20
TopoDS_Shape stadium()
{
    gp_Pnt a(0, 0, 0), b(20, 0, 0), c(20, 4, 0), d(0, 4, 0);
    BRepBuilderAPI_MakeWire wire;
    wire.Add(BRepBuilderAPI_MakeEdge(a, b).Edge());
    wire.Add(BRepBuilderAPI_MakeEdge(GC_MakeArcOfCircle(b, gp_Pnt(22, 2, 0), c).Value()).Edge());
    wire.Add(BRepBuilderAPI_MakeEdge(c, d).Edge());
    wire.Add(BRepBuilderAPI_MakeEdge(GC_MakeArcOfCircle(d, gp_Pnt(-2, 2, 0), a).Value()).Edge());
    TopoDS_Face face = BRepBuilderAPI_MakeFace(wire.Wire(), Standard_True).Face();
    return BRepPrimAPI_MakePrism(face, gp_Vec(0, 0, 3)).Shape();
}

/// A wall 30 x 10 x 20 (y from -10 to 0) with a rib 4 wide, 20 long and 4 high on its front,
/// x from 13 to 17
TopoDS_Shape ribAgainstWall()
{
    BRepAlgoAPI_Fuse fuse(box(30, 10, 20, gp_Pnt(0, -10, 0)), box(4, 20, 4, gp_Pnt(13, 0, 0)));
    ShapeUpgrade_UnifySameDomain unify(fuse.Shape());
    unify.Build();
    return unify.Shape();
}

/// The box 30 x 4 x 20 on a lower block x in [-5, 0], z up to 17: the end face of the top edges
/// at x = 0 covers z from 17 to 20 only
TopoDS_Shape boxOnALowerBlock()
{
    BRepAlgoAPI_Fuse fuse(box(30, 4, 20), box(5, 4, 17, gp_Pnt(-5, 0, 0)));
    ShapeUpgrade_UnifySameDomain unify(fuse.Shape());
    unify.Build();
    return unify.Shape();
}

/// A plate 20 high whose top is 4 wide at x = 0, the front y = 0 up to x = 30, then the front
/// bending by the angle towards the back, which it meets at x = 30 + 4 / tan(angle)
TopoDS_Shape bentFront(double angle)
{
    double tip = 30 + 4 / std::tan(angle);
    BRepBuilderAPI_MakePolygon polygon(
        gp_Pnt(0, 0, 0),
        gp_Pnt(30, 0, 0),
        gp_Pnt(tip, 4, 0),
        gp_Pnt(0, 4, 0),
        Standard_True
    );
    TopoDS_Face face = BRepBuilderAPI_MakeFace(polygon.Wire(), Standard_True).Face();
    return BRepPrimAPI_MakePrism(face, gp_Vec(0, 0, 20)).Shape();
}

/// The edge of the shape between the two points
TopoShape edgeBetween(const TopoShape& shape, gp_Pnt p, gp_Pnt q)
{
    for (const auto& edge : shape.getSubTopoShapes(TopAbs_EDGE)) {
        TopoDS_Vertex v1, v2;
        TopExp::Vertices(TopoDS::Edge(edge.getShape()), v1, v2);
        gp_Pnt a = BRep_Tool::Pnt(v1);
        gp_Pnt b = BRep_Tool::Pnt(v2);
        if ((a.Distance(p) < 1e-7 && b.Distance(q) < 1e-7)
            || (a.Distance(q) < 1e-7 && b.Distance(p) < 1e-7)) {
            return edge;
        }
    }
    ADD_FAILURE() << "no edge between the points";
    return {};
}

/// The edges of the shape whose every vertex passes the test
std::vector<TopoShape> edgesWhere(
    const TopoShape& shape,
    const std::function<bool(const gp_Pnt&)>& test,
    bool circlesOnly = false
)
{
    std::vector<TopoShape> result;
    for (const auto& edge : shape.getSubTopoShapes(TopAbs_EDGE)) {
        BRepAdaptor_Curve curve(TopoDS::Edge(edge.getShape()));
        if (circlesOnly && curve.GetType() != GeomAbs_Circle) {
            continue;
        }
        bool all = true;
        for (TopExp_Explorer it(edge.getShape(), TopAbs_VERTEX); it.More(); it.Next()) {
            all = all && test(BRep_Tool::Pnt(TopoDS::Vertex(it.Current())));
        }
        if (all) {
            result.push_back(edge);
        }
    }
    return result;
}

/// The edges' test: the point at this height
std::function<bool(const gp_Pnt&)> atHeight(double z)
{
    return [z](const gp_Pnt& p) {
        return std::abs(p.Z() - z) < 1e-7;
    };
}

TopoDS_Shape subShape(const TopoShape& shape, const char* type, int index)
{
    return shape.getSubShape(Data::IndexedName(type, index).toString().c_str());
}

GeomAbs_SurfaceType surfaceType(const TopoDS_Shape& face)
{
    return BRepAdaptor_Surface(TopoDS::Face(face)).GetType();
}

bool hasZeroAreaFace(const TopoDS_Shape& shape)
{
    for (TopExp_Explorer it(shape, TopAbs_FACE); it.More(); it.Next()) {
        GProp_GProps props;
        BRepGProp::SurfaceProperties(it.Current(), props);
        if (props.Mass() < 1e-7) {
            return true;
        }
    }
    return false;
}

/// A valid single solid with no zero-area face and the expected volume
testing::AssertionResult exact(const TopoShape& result, double expected)
{
    const auto& shape = result.getShape();
    if (shape.IsNull()) {
        return testing::AssertionFailure() << "null result";
    }
    if (!BRepCheck_Analyzer(shape).IsValid()) {
        return testing::AssertionFailure() << "invalid result";
    }
    if (count(shape, TopAbs_SOLID) != 1) {
        return testing::AssertionFailure() << count(shape, TopAbs_SOLID) << " solids";
    }
    if (hasZeroAreaFace(shape)) {
        return testing::AssertionFailure() << "a zero-area face";
    }
    double v = volume(shape);
    if (std::abs(v - expected) > 1e-6 * expected) {
        return testing::AssertionFailure() << "volume " << v << ", expected " << expected;
    }
    return testing::AssertionSuccess();
}

bool occtFilletFails(
    const TopoShape& base,
    const std::vector<TopoShape>& edges,
    double r1,
    double r2
)
{
    BRepFilletAPI_MakeFillet maker(base.getShape());
    for (const auto& e : edges) {
        maker.Add(r1, r2, TopoDS::Edge(e.getShape()));
    }
    try {
        maker.Build();
    }
    catch (const Standard_Failure&) {
        return true;
    }
    return !maker.IsDone();
}

FF::Request fillet(double r)
{
    FF::Request request;
    request.kind = FF::Kind::Fillet;
    request.size1 = request.size2 = r;
    return request;
}

FF::Request chamfer(
    double d1,
    double d2 = 0.0,
    ChamferType type = ChamferType::equalDistance,
    Flip flip = Flip::none
)
{
    FF::Request request;
    request.kind = FF::Kind::Chamfer;
    request.size1 = d1;
    request.size2 = type == ChamferType::equalDistance ? d1 : d2;
    request.chamferType = type;
    request.flipDirection = flip;
    return request;
}

/// OCCT's own dress-up fails (fillets, and chamfers by distances)
bool occtFails(
    const TopoShape& base,
    const std::vector<TopoShape>& edges,
    const FF::Request& request
)
{
    if (request.kind == FF::Kind::Fillet) {
        return occtFilletFails(base, edges, request.size1, request.size2);
    }
    BRepFilletAPI_MakeChamfer maker(base.getShape());
    for (const auto& e : edges) {
        const auto& edge = TopoDS::Edge(e.getShape());
        auto face = TopoDS::Face(base.findAncestorShape(edge, TopAbs_FACE));
        maker.Add(request.size1, request.size2, edge, face);
    }
    try {
        maker.Build();
    }
    catch (const Standard_Failure&) {
        return true;
    }
    return !maker.IsDone();
}

/// The dress-up as the public functions build it: OCCT, or the exact construction after it
TopoShape dressUp(
    const TopoShape& base,
    const std::vector<TopoShape>& edges,
    const FF::Request& request
)
{
    TopoShape result(2L);
    if (request.kind == FF::Kind::Fillet) {
        result.makeElementFillet(base, edges, request.size1, request.size2);
    }
    else {
        result.makeElementChamfer(
            base,
            edges,
            request.chamferType,
            request.size1,
            request.size2,
            nullptr,
            request.flipDirection
        );
    }
    return result;
}

/// The exact construction, forced
TopoShape forced(
    const TopoShape& base,
    const std::vector<TopoShape>& edges,
    const FF::Request& request,
    std::string* reason = nullptr
)
{
    TopoShape result(2L);
    std::string why;
    bool built = FF::build(
        result,
        base,
        edges,
        request,
        request.kind == FF::Kind::Fillet ? OpCodes::Fillet : OpCodes::Chamfer,
        &why
    );
    if (reason) {
        *reason = why;
    }
    else {
        EXPECT_TRUE(built) << why;
    }
    return built ? result : TopoShape();
}

gp_Pnt centreOf(const TopoDS_Shape& shape, double& measure)
{
    if (shape.ShapeType() == TopAbs_VERTEX) {
        measure = 0;
        return BRep_Tool::Pnt(TopoDS::Vertex(shape));
    }
    GProp_GProps props;
    if (shape.ShapeType() == TopAbs_EDGE) {
        BRepGProp::LinearProperties(shape, props);
    }
    else {
        BRepGProp::SurfaceProperties(shape, props);
    }
    measure = props.Mass();
    return props.CentreOfMass();
}

std::vector<std::string> sortedNames(const TopoShape& shape, const Data::IndexedName& element)
{
    std::vector<std::string> names;
    for (const auto& name : shape.getElementMappedNames(element)) {
        names.push_back(name.first.toString());
    }
    std::sort(names.begin(), names.end());
    return names;
}

/// The indices of the shape's elements of the type, without degenerated edges: OCCT's sphere
/// patches can carry one at a pole on their boundary (A5), where the construction's sphere has its
/// poles away from the patch. Such an edge has no length and nothing can refer to it usefully
std::vector<int> elementsOf(const TopoShape& shape, const char* type)
{
    std::vector<int> indices;
    auto n = static_cast<int>(shape.countSubElements(type));
    for (int i = 1; i <= n; ++i) {
        auto element = subShape(shape, type, i);
        if (element.ShapeType() == TopAbs_EDGE && BRep_Tool::Degenerated(TopoDS::Edge(element))) {
            continue;
        }
        indices.push_back(i);
    }
    return indices;
}

/// The two results are the same solid with the same elements, named the same, element for element
/// (matched by position, to the precision of the integrated centres: the indices may differ)
testing::AssertionResult sameAs(const TopoShape& result, const TopoShape& reference)
{
    const auto& a = result.getShape();
    const auto& b = reference.getShape();
    if (a.IsNull() || b.IsNull()) {
        return testing::AssertionFailure() << "null shape";
    }
    double difference
        = volume(BRepAlgoAPI_Cut(a, b).Shape()) + volume(BRepAlgoAPI_Cut(b, a).Shape());
    if (difference > 1e-7 * volume(b)) {
        return testing::AssertionFailure() << "symmetric difference " << difference;
    }
    for (const char* type : {"Vertex", "Edge", "Face"}) {
        auto ours = elementsOf(result, type);
        auto theirs = elementsOf(reference, type);
        auto list = [&](std::ostringstream& ss, const TopoShape& shape, const std::vector<int>& in) {
            for (int j : in) {
                double m = 0;
                gp_Pnt c = centreOf(subShape(shape, type, j), m);
                ss << "\n  " << type << j << " (" << c.X() << ", " << c.Y() << ", " << c.Z()
                   << "; " << m << ")";
            }
        };
        if (ours.size() != theirs.size()) {
            std::ostringstream ss;
            ss << type << " count " << ours.size() << " != " << theirs.size() << "\nthe result has";
            list(ss, result, ours);
            ss << "\nthe reference has";
            list(ss, reference, theirs);
            return testing::AssertionFailure() << ss.str();
        }
        for (int i : theirs) {
            Data::IndexedName element(type, i);
            double measure = 0;
            gp_Pnt centre = centreOf(subShape(reference, type, i), measure);
            int match = 0;
            for (int j : ours) {
                double m = 0;
                gp_Pnt c = centreOf(subShape(result, type, j), m);
                double tolerance = 1e-5 * std::max(1.0, measure);
                if (c.Distance(centre) < 1e-5 && std::abs(m - measure) < tolerance) {
                    if (match != 0) {
                        return testing::AssertionFailure() << element.toString() << " is ambiguous";
                    }
                    match = j;
                }
            }
            if (match == 0) {
                std::ostringstream ss;
                ss << "no element at " << element.toString() << " (" << centre.X() << ", "
                   << centre.Y() << ", " << centre.Z() << "; " << measure << "); the other has";
                list(ss, result, ours);
                return testing::AssertionFailure() << ss.str();
            }
            if (std::string(type) == "Face") {
                auto t1 = surfaceType(subShape(reference, type, i));
                auto t2 = surfaceType(subShape(result, type, match));
                if (t1 != t2) {
                    return testing::AssertionFailure()
                        << element.toString() << " surface type " << t2 << " != " << t1;
                }
            }
            auto expected = sortedNames(reference, element);
            auto names = sortedNames(result, Data::IndexedName(type, match));
            if (expected.empty()) {
                return testing::AssertionFailure() << element.toString() << " (OCCT) has no name";
            }
            if (names != expected) {
                std::ostringstream ss;
                ss << element.toString() << " (OCCT) is named";
                for (const auto& n : expected) {
                    ss << "\n  " << n;
                }
                ss << "\nits counterpart " << type << match << " is named";
                for (const auto& n : names) {
                    ss << "\n  " << n;
                }
                return testing::AssertionFailure() << ss.str();
            }
        }
    }
    return testing::AssertionSuccess();
}

/// Below the limit, where OCCT works: the exact construction, forced, gives OCCT's result
testing::AssertionResult sameAsOcct(
    const TopoShape& base,
    const std::vector<TopoShape>& edges,
    const FF::Request& request
)
{
    TopoShape occt = dressUp(base, edges, request);
    FF::Request belowTheLimit = request;
    belowTheLimit.limitOnly = false;
    TopoShape exactRoute = forced(base, edges, belowTheLimit);
    return sameAs(exactRoute, occt);
}

/// A chamfer by equal distances w over a chain whose angles differ is OCCT's with the setbacks
/// (notes/chamfer-chain-setbacks.md): the same solid with the same faces as OCCT given the
/// expected setbacks directly. Where OCCT fails with them, the construction refuses the corner
/// between setbacks that differ and builds w on every edge instead (ruling A, section 7).
testing::AssertionResult sameAsOcctWithSetbacks(
    const TopoShape& base,
    const std::vector<TopoShape>& edges,
    double w,
    const std::vector<double>& expected
)
{
    auto setbacks = FF::chainSetbacks(base, edges, w);
    if (setbacks.size() != expected.size()) {
        return testing::AssertionFailure() << setbacks.size() << " setbacks";
    }
    for (std::size_t i = 0; i < expected.size(); ++i) {
        if (std::abs(setbacks[i] - expected[i]) > 1e-9) {
            return testing::AssertionFailure()
                << "setback " << i << " " << setbacks[i] << " != " << expected[i];
        }
    }
    TopoShape result = dressUp(base, edges, chamfer(w));
    BRepFilletAPI_MakeChamfer maker(base.getShape());
    for (std::size_t i = 0; i < edges.size(); ++i) {
        const auto& edge = TopoDS::Edge(edges[i].getShape());
        auto face = TopoDS::Face(base.findAncestorShape(edge, TopAbs_FACE));
        maker.Add(expected[i], expected[i], edge, face);
    }
    bool built = false;
    try {
        maker.Build();
        built = maker.IsDone() && BRepCheck_Analyzer(maker.Shape()).IsValid();
    }
    catch (const Standard_Failure&) {
        built = false;
    }
    if (!built) {
        FF::Request uniform = chamfer(w);
        uniform.limitOnly = false;
        return sameAs(forced(base, edges, uniform), result);
    }
    const auto& a = result.getShape();
    const TopoDS_Shape& b = maker.Shape();
    if (a.IsNull()) {
        return testing::AssertionFailure() << "null shape";
    }
    double difference
        = volume(BRepAlgoAPI_Cut(a, b).Shape()) + volume(BRepAlgoAPI_Cut(b, a).Shape());
    if (difference > 1e-7 * volume(b)) {
        return testing::AssertionFailure() << "symmetric difference " << difference;
    }
    if (count(a, TopAbs_FACE) != count(b, TopAbs_FACE)) {
        return testing::AssertionFailure()
            << count(a, TopAbs_FACE) << " faces != " << count(b, TopAbs_FACE);
    }
    return testing::AssertionSuccess();
}

/// The last section of each of the element's names: the op and flag the dress-up gave it
bool namedBy(const TopoShape& shape, const char* element, const char* op, const char* flag)
{
    auto names = shape.getElementMappedNames(Data::IndexedName(element));
    if (names.empty()) {
        return false;
    }
    for (const auto& name : names) {
        const auto& sections = name.first.getDecodedMappedName();
        if (sections.empty()) {
            return false;
        }
        const auto& last = sections.back();
        if (last.opCode != op || !last.hasMapperFlag(flag)) {
            return false;
        }
    }
    return true;
}

}  // namespace

class FilletFallbackTest: public ::testing::Test
{
protected:
    static void SetUpTestSuite()
    {
        tests::initApplication();
    }
};

// Section 1's table: each row fails in OCCT 8.0.1 and succeeds by the exact construction with
// the analytic volume, through makeElementFillet / makeElementChamfer.

TEST_F(FilletFallbackTest, fullRoundOfTheTopFace)
{
    TopoShape base(box(30, 4, 20), 1L);
    std::vector<TopoShape> edges {
        edgeBetween(base, {0, 0, 20}, {30, 0, 20}),
        edgeBetween(base, {0, 4, 20}, {30, 4, 20})
    };
    ASSERT_TRUE(occtFilletFails(base, edges, 2, 2));
    TopoShape result = dressUp(base, edges, fillet(2));
    EXPECT_TRUE(exact(result, 2400 - 2 * filletSection(2) * 30));
    // At the limit the two quarter cylinders are one half cylinder, as Onshape's (ops#900)
    EXPECT_EQ(result.countSubElements("Face"), 6);
}

TEST_F(FilletFallbackTest, filletAsWideAsItsFace)
{
    TopoShape base(box(30, 4, 20), 1L);
    std::vector<TopoShape> edges {edgeBetween(base, {0, 0, 20}, {30, 0, 20})};
    ASSERT_TRUE(occtFilletFails(base, edges, 4, 4));
    EXPECT_TRUE(exact(dressUp(base, edges, fillet(4)), 2400 - filletSection(4) * 30));
}

TEST_F(FilletFallbackTest, filletAsHighAsThePlate)
{
    TopoShape base(box(30, 20, 4), 1L);
    std::vector<TopoShape> edges {edgeBetween(base, {0, 0, 4}, {30, 0, 4})};
    ASSERT_TRUE(occtFilletFails(base, edges, 4, 4));
    EXPECT_TRUE(exact(dressUp(base, edges, fillet(4)), 2400 - filletSection(4) * 30));
}

TEST_F(FilletFallbackTest, filletConsumingBothFacesOfASquareBar)
{
    TopoShape base(box(30, 4, 4), 1L);
    std::vector<TopoShape> edges {edgeBetween(base, {0, 0, 4}, {30, 0, 4})};
    ASSERT_TRUE(occtFilletFails(base, edges, 4, 4));
    EXPECT_TRUE(exact(dressUp(base, edges, fillet(4)), 480 - filletSection(4) * 30));
}

TEST_F(FilletFallbackTest, columnRoundedIntoACylinder)
{
    TopoShape base(box(4, 4, 10), 1L);
    auto edges = edgesWhere(base, [](const gp_Pnt&) { return true; });
    edges.erase(
        std::remove_if(
            edges.begin(),
            edges.end(),
            [](const TopoShape& e) {
                TopoDS_Vertex a, b;
                TopExp::Vertices(TopoDS::Edge(e.getShape()), a, b);
                return std::abs(BRep_Tool::Pnt(a).Z() - BRep_Tool::Pnt(b).Z()) < 1;
            }
        ),
        edges.end()
    );
    ASSERT_EQ(edges.size(), 4U);
    ASSERT_TRUE(occtFilletFails(base, edges, 2, 2));
    TopoShape result = dressUp(base, edges, fillet(2));
    EXPECT_TRUE(exact(result, pi * 4 * 10));
    EXPECT_EQ(result.countSubElements("Face"), 6);
}

TEST_F(FilletFallbackTest, stepConcaveConvexAndOgee)
{
    TopoShape base(step(), 1L);
    TopoShape concave = edgeBetween(base, {0, 10, 10}, {30, 10, 10});
    TopoShape convex = edgeBetween(base, {0, 10, 14}, {30, 10, 14});
    ASSERT_TRUE(occtFilletFails(base, {concave}, 4, 4));
    ASSERT_TRUE(occtFilletFails(base, {convex}, 4, 4));
    ASSERT_TRUE(occtFilletFails(base, {concave, convex}, 2, 2));
    EXPECT_TRUE(exact(dressUp(base, {concave}, fillet(4)), 7200 + filletSection(4) * 30));
    EXPECT_TRUE(exact(dressUp(base, {convex}, fillet(4)), 7200 - filletSection(4) * 30));
    EXPECT_TRUE(exact(dressUp(base, {concave, convex}, fillet(2)), 7200));
}

TEST_F(FilletFallbackTest, tubeFullRound)
{
    TopoShape base(tube(), 1L);
    auto edges = edgesWhere(base, atHeight(10), true);
    ASSERT_EQ(edges.size(), 2U);
    ASSERT_TRUE(occtFilletFails(base, edges, 2, 2));
    double c = filletCentroid(2);
    double removed = 2 * pi * (10 - c) * filletSection(2) + 2 * pi * (6 + c) * filletSection(2);
    TopoShape result = dressUp(base, edges, fillet(2));
    EXPECT_TRUE(exact(result, pi * 64 * 10 - removed));
    // The two rounds are one torus at the limit, as Onshape's (ops#900)
    int tori = 0;
    for (const auto& face : result.getSubTopoShapes(TopAbs_FACE)) {
        tori += surfaceType(face.getShape()) == GeomAbs_Torus ? 1 : 0;
    }
    EXPECT_EQ(tori, 1);
}

TEST_F(FilletFallbackTest, discRoundedOverItsWholeHeight)
{
    // A circular edge whose fillet consumes the cylinder face
    TopoShape base(BRepPrimAPI_MakeCylinder(10, 2).Shape(), 1L);
    auto edges = edgesWhere(base, atHeight(2), true);
    ASSERT_EQ(edges.size(), 1U);
    ASSERT_TRUE(occtFilletFails(base, edges, 2, 2));
    double removed = 2 * pi * (10 - filletCentroid(2)) * filletSection(2);
    EXPECT_TRUE(exact(dressUp(base, edges, fillet(2)), pi * 100 * 2 - removed));
}

TEST_F(FilletFallbackTest, chamfers)
{
    TopoShape base(box(30, 4, 20), 1L);
    TopoShape front = edgeBetween(base, {0, 0, 20}, {30, 0, 20});
    TopoShape back = edgeBetween(base, {0, 4, 20}, {30, 4, 20});
    EXPECT_TRUE(exact(dressUp(base, {front}, chamfer(4)), 2400 - 8 * 30));
    EXPECT_TRUE(exact(dressUp(base, {front, back}, chamfer(2)), 2400 - 4 * 30));
    // Two distances and distance-angle, with 4 on the 4 mm top face: the reference face is
    // the one makeElementChamfer picks, flipped when that is the side face
    TopoDS_Shape reference = base.findAncestorShape(front.getShape(), TopAbs_FACE);
    gp_Pln referencePlane = BRepAdaptor_Surface(TopoDS::Face(reference)).Plane();
    gp_Dir referenceNormal = referencePlane.Axis().Direction();
    bool topIsReference = referenceNormal.IsParallel(gp_Dir(0, 0, 1), 1e-9);
    Flip flip = topIsReference ? Flip::none : Flip::flip;
    auto twoDistances = chamfer(4, 2, ChamferType::twoDistances, flip);
    EXPECT_TRUE(exact(dressUp(base, {front}, twoDistances), 2400 - 4 * 30));
    double b = 4 * std::sin(pi / 6) / std::sin(pi / 3);
    EXPECT_TRUE(exact(
        dressUp(base, {front}, chamfer(4, 30, ChamferType::distanceAngle, flip)),
        2400 - 4 * b / 2 * 30
    ));
    // The column chamfered into a square turned by 45 degrees
    TopoShape column(box(4, 4, 10), 1L);
    std::vector<TopoShape> vertical;
    for (double x : {0.0, 4.0}) {
        for (double y : {0.0, 4.0}) {
            vertical.push_back(edgeBetween(column, {x, y, 0}, {x, y, 10}));
        }
    }
    EXPECT_TRUE(exact(dressUp(column, vertical, chamfer(2)), 160 - 4 * 2 * 10));
    // The tube's top ring chamfered away: cones
    TopoShape ring(tube(), 1L);
    auto circles = edgesWhere(ring, atHeight(10), true);
    double removed = 2 * pi * (10 - 2.0 / 3) * 2 + 2 * pi * (6 + 2.0 / 3) * 2;
    EXPECT_TRUE(exact(dressUp(ring, circles, chamfer(2)), pi * 64 * 10 - removed));
}

// A concave straight edge between a wall and a boss fused to it, a cylinder along the edge: the
// ball of its round lies in the air, in front of the wall and outside the boss (ops#640, Case Base
// #47: the construction put it in the material, in the boss, and refused). Below the limit, forced,
// it is OCCT's round
TEST_F(FilletFallbackTest, concaveRoundOfAWallAndABoss)
{
    BRepAlgoAPI_Fuse fuse(
        box(20, 10, 10, gp_Pnt(0, -10, 0)),
        BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(10, 2, 0), gp::DZ()), 5, 10).Shape()
    );
    ShapeUpgrade_UnifySameDomain unify(fuse.Shape());
    unify.Build();
    TopoShape base(unify.Shape(), 1L);
    double x = 10 + std::sqrt(21.0);
    std::vector<TopoShape> edges {edgeBetween(base, {x, 0, 0}, {x, 0, 10})};
    EXPECT_TRUE(sameAsOcct(base, edges, fillet(2)));
}

// The rib's top edges chamfered just under the limit: the top strip left between the chamfers,
// 2 (2 - d) wide, is within the Booleans' fuzzy reach of the ridge, which absorbs it with a grown
// tolerance, and the result would lack the strip's volume. The construction refuses it (PR 286
// verification, finding 1); at the limit and further below it builds exactly
TEST_F(FilletFallbackTest, refusesAFaceMergedAwayJustUnderTheLimit)
{
    TopoShape base(box(30, 4, 20), 1L);
    std::vector<TopoShape> edges {
        edgeBetween(base, {0, 0, 20}, {30, 0, 20}),
        edgeBetween(base, {0, 4, 20}, {30, 4, 20})
    };
    for (double d : {2 - 1e-7, 2 - 2e-7}) {
        FF::Request request = chamfer(d);
        request.limitOnly = false;
        std::string reason;
        EXPECT_TRUE(forced(base, edges, request, &reason).isNull()) << d;
        EXPECT_NE(reason.find("tolerance grew"), std::string::npos) << d << ": " << reason;
    }
    EXPECT_TRUE(exact(forced(base, edges, chamfer(2)), 2400 - 4 * 30));
    double d = 2 - 3e-7;
    FF::Request below = chamfer(d);
    below.limitOnly = false;
    TopoShape built = forced(base, edges, below);
    EXPECT_TRUE(exact(built, 2400 - d * d * 30));
    EXPECT_EQ(built.countSubElements("Face"), 8);
}

// The same merge on a base with a larger tolerance away from the rib's top (an imported part's
// edge, an earlier rounded corner): the grown edge is compared with the faces next to it, not with
// the base's largest tolerance (ops#315; PR 288 review, finding 1)
TEST_F(FilletFallbackTest, refusesAFaceMergedAwayBesideALargerToleranceElsewhere)
{
    TopoShape base(box(30, 4, 20), 1L);
    TopoShape bottom = edgeBetween(base, {0, 0, 0}, {30, 0, 0});
    BRep_Builder builder;
    builder.UpdateEdge(TopoDS::Edge(bottom.getShape()), 1e-6);
    for (TopExp_Explorer it(bottom.getShape(), TopAbs_VERTEX); it.More(); it.Next()) {
        builder.UpdateVertex(TopoDS::Vertex(it.Current()), 1e-6);
    }
    std::vector<TopoShape> edges {
        edgeBetween(base, {0, 0, 20}, {30, 0, 20}),
        edgeBetween(base, {0, 4, 20}, {30, 4, 20})
    };
    for (double d : {2 - 1e-7, 2 - 2e-7}) {
        FF::Request request = chamfer(d);
        request.limitOnly = false;
        std::string reason;
        EXPECT_TRUE(forced(base, edges, request, &reason).isNull()) << d;
        EXPECT_NE(reason.find("tolerance grew"), std::string::npos) << d << ": " << reason;
    }
    double d = 2 - 3e-7;
    FF::Request below = chamfer(d);
    below.limitOnly = false;
    TopoShape built = forced(base, edges, below);
    EXPECT_TRUE(exact(built, 2400 - d * d * 30));
    EXPECT_EQ(built.countSubElements("Face"), 8);
}

// OCCT's maker raises the base's tolerances in place: chamfers of a rib's top edges ending
// against a wall as high as the rib leave the base's vertices there at 1e-4, and with them the
// rib's sides. The check for merged faces compares with the tolerances from before the maker
// (Request::faceTolerances, as makeElementChamfer takes them), so the strip that one edge's
// chamfer merges away into the far side just under the limit is still refused after OCCT ran
// (PR 314 review, item 2)
TEST_F(FilletFallbackTest, refusesAFaceMergedAwayAfterOcctRaisedTheTolerances)
{
    BRepAlgoAPI_Fuse fuse(box(30, 4, 20), box(5, 24, 20, gp_Pnt(-5, -10, 0)));
    ShapeUpgrade_UnifySameDomain unify(fuse.Shape());
    unify.Build();
    TopoShape base(unify.Shape(), 1L);
    std::vector<TopoShape> edges {edgeBetween(base, {0, 0, 20}, {30, 0, 20})};
    const auto largest = [&]() {
        double tolerance = 0;
        for (TopExp_Explorer it(base.getShape(), TopAbs_FACE); it.More(); it.Next()) {
            tolerance = std::max(tolerance, FF::faceTolerances(it.Current()).Find(it.Current()));
        }
        return tolerance;
    };
    const auto before = FF::faceTolerances(base.getShape());
    ASSERT_LT(largest(), 1e-6);
    // OCCT's own maker, on the base: makeElementChamfer runs it on a copy (ops#345)
    BRepFilletAPI_MakeChamfer occt(base.getShape());
    occt.Add(2 - 1e-5, TopoDS::Edge(edges.front().getShape()));
    occt.Add(2 - 1e-5, TopoDS::Edge(edgeBetween(base, {0, 4, 20}, {30, 4, 20}).getShape()));
    occt.Build();
    ASSERT_TRUE(occt.IsDone());
    ASSERT_GT(largest(), 1e-5);
    FF::Request request = chamfer(4 - 2e-7);
    request.limitOnly = false;
    request.faceTolerances = before;
    std::string reason;
    EXPECT_TRUE(forced(base, edges, request, &reason).isNull());
    EXPECT_NE(reason.find("tolerance grew"), std::string::npos) << reason;
}

namespace
{
/// The rib 30 x 4 x 20 against a wall 5 x 24 x 20 as high as it, with its two top edges
TopoShape ribAgainstWall(std::vector<TopoShape>& topEdges)
{
    BRepAlgoAPI_Fuse fuse(box(30, 4, 20), box(5, 24, 20, gp_Pnt(-5, -10, 0)));
    ShapeUpgrade_UnifySameDomain unify(fuse.Shape());
    unify.Build();
    TopoShape rib(unify.Shape(), 1L);
    topEdges = {edgeBetween(rib, {0, 0, 20}, {30, 0, 20}), edgeBetween(rib, {0, 4, 20}, {30, 4, 20})};
    return rib;
}

/// The largest tolerance of the shape's faces, edges and vertices
double largestTolerance(const TopoDS_Shape& shape)
{
    double tolerance = 0;
    for (TopExp_Explorer it(shape, TopAbs_FACE); it.More(); it.Next()) {
        tolerance = std::max(tolerance, BRep_Tool::Tolerance(TopoDS::Face(it.Current())));
    }
    for (TopExp_Explorer it(shape, TopAbs_EDGE); it.More(); it.Next()) {
        tolerance = std::max(tolerance, BRep_Tool::Tolerance(TopoDS::Edge(it.Current())));
    }
    for (TopExp_Explorer it(shape, TopAbs_VERTEX); it.More(); it.Next()) {
        tolerance = std::max(tolerance, BRep_Tool::Tolerance(TopoDS::Vertex(it.Current())));
    }
    return tolerance;
}

/// The shape's element map as (indexed name, mapped name) pairs
std::set<std::pair<std::string, std::string>> elementNames(const TopoShape& shape)
{
    std::set<std::pair<std::string, std::string>> names;
    for (const auto& element : shape.getElementMap()) {
        names.emplace(element.index.toString(), element.name.toString());
    }
    return names;
}

/// The rib against the wall named as a feature's shape is: the fuse's and refine's element map
TopoShape namedRibAgainstWall(std::vector<TopoShape>& topEdges)
{
    TopoShape rib(1L);
    rib.makeElementFuse(
        {TopoShape(box(30, 4, 20), 2L), TopoShape(box(5, 24, 20, gp_Pnt(-5, -10, 0)), 3L)}
    );
    rib = rib.makeElementRefine();
    topEdges = {edgeBetween(rib, {0, 0, 20}, {30, 0, 20}), edgeBetween(rib, {0, 4, 20}, {30, 4, 20})};
    return rib;
}

/// Each face's, edge's and vertex's tolerance, in the order of the shape's indexed names
std::vector<double> tolerancesByIndex(const TopoDS_Shape& shape)
{
    std::vector<double> tolerances;
    for (const TopAbs_ShapeEnum type : {TopAbs_FACE, TopAbs_EDGE, TopAbs_VERTEX}) {
        TopTools_IndexedMapOfShape map;
        TopExp::MapShapes(shape, type, map);
        for (int i = 1; i <= map.Extent(); ++i) {
            const TopoDS_Shape& sub = map(i);
            tolerances.push_back(
                type == TopAbs_FACE ? BRep_Tool::Tolerance(TopoDS::Face(sub))
                    : type == TopAbs_EDGE ? BRep_Tool::Tolerance(TopoDS::Edge(sub))
                                          : BRep_Tool::Tolerance(TopoDS::Vertex(sub))
            );
        }
    }
    return tolerances;
}

/// Whether any face, edge or vertex of the one shape is one of the other's (the same TShape)
bool sharesTopology(const TopoDS_Shape& shape, const TopoDS_Shape& other)
{
    for (const TopAbs_ShapeEnum type : {TopAbs_FACE, TopAbs_EDGE, TopAbs_VERTEX}) {
        TopTools_IndexedMapOfShape map;
        TopExp::MapShapes(other, type, map);
        for (TopExp_Explorer it(shape, type); it.More(); it.Next()) {
            for (int i = 1; i <= map.Extent(); ++i) {
                if (it.Current().IsPartner(map(i))) {
                    return true;
                }
            }
        }
    }
    return false;
}

/// The loft from the circle r 10 at z 0 to the ellipse 12 x 6 at z 15 (a B-spline side face)
TopoShape loftedSolid()
{
    BRepOffsetAPI_ThruSections loft(Standard_True);
    const gp_Ax2 bottom(gp_Pnt(0, 0, 0), gp::DZ(), gp::DX());
    const gp_Ax2 top(gp_Pnt(0, 0, 15), gp::DZ(), gp::DX());
    loft.AddWire(BRepBuilderAPI_MakeWire(BRepBuilderAPI_MakeEdge(gp_Circ(bottom, 10)).Edge()).Wire());
    loft.AddWire(BRepBuilderAPI_MakeWire(BRepBuilderAPI_MakeEdge(gp_Elips(top, 12, 6)).Edge()).Wire());
    loft.Build();
    return TopoShape(loft.Shape(), 1L);
}

/// The loft's side face
TopoShape loftSide(const TopoShape& loft)
{
    for (const auto& face : loft.getSubTopoShapes(TopAbs_FACE)) {
        if (BRepAdaptor_Surface(TopoDS::Face(face.getShape())).GetType() != GeomAbs_Plane) {
            return face;
        }
    }
    ADD_FAILURE() << "no side face";
    return {};
}

/// The square 4 x 4 in the plane x = 22, beside the loft's +x side, its top `gap` under z = 15
TopoShape squareBesideTheLoft(double gap)
{
    const double z1 = 15 - gap;
    BRepBuilderAPI_MakePolygon square(
        gp_Pnt(22, -2, z1 - 4),
        gp_Pnt(22, 2, z1 - 4),
        gp_Pnt(22, 2, z1),
        gp_Pnt(22, -2, z1),
        Standard_True
    );
    return TopoShape(BRepBuilderAPI_MakeFace(square.Wire(), Standard_True).Face(), 2L);
}
}  // namespace

// OCCT's maker raises its input's tolerances in place, to 1e-4 at the vertices where the rib's
// chamfers or rounds end against the wall, and a dress-up's base shares its TShapes with the
// base feature's stored Shape. The maker runs on a copy (makerInput()): the base keeps its
// tolerances, and the result keeps those the maker raised (ops#345)
TEST_F(FilletFallbackTest, leavesTheBaseTolerancesAlone)
{
    for (const auto& request : {chamfer(2 - 1e-5), chamfer(1.5), fillet(2 - 1e-5), fillet(1.5)}) {
        std::vector<TopoShape> edges;
        TopoShape base = ribAgainstWall(edges);
        const double before = largestTolerance(base.getShape());
        ASSERT_LT(before, 1e-6);
        TopoShape result = dressUp(base, edges, request);
        ASSERT_FALSE(result.isNull());
        EXPECT_TRUE(result.isValid());
        EXPECT_EQ(largestTolerance(base.getShape()), before) << request.size1;
        EXPECT_GT(largestTolerance(result.getShape()), 1e-5) << request.size1;
    }
}

// A second dress-up on the same base sees the base's own tolerances: the check for merged faces
// takes its thresholds (Request::faceTolerances) from them, not from what the first maker raised
// (ops#345; PR 314 review, item 2)
TEST_F(FilletFallbackTest, aSecondDressUpSeesTheBaseTolerances)
{
    std::vector<TopoShape> edges;
    TopoShape base = ribAgainstWall(edges);
    const auto before = FF::faceTolerances(base.getShape());
    TopoShape first = dressUp(base, edges, chamfer(2 - 1e-5));
    ASSERT_FALSE(first.isNull());
    const auto after = FF::faceTolerances(base.getShape());
    ASSERT_EQ(after.Extent(), before.Extent());
    for (TopTools_DataMapOfShapeReal::Iterator it(before); it.More(); it.Next()) {
        ASSERT_TRUE(after.IsBound(it.Key()));
        EXPECT_EQ(after.Find(it.Key()), it.Value());
    }
    TopoShape second = dressUp(base, edges, chamfer(2 - 1e-5));
    ASSERT_FALSE(second.isNull());
    EXPECT_EQ(largestTolerance(second.getShape()), largestTolerance(first.getShape()));
}

// The copy keeps the base's element map and Tag: the result is named as by OCCT's maker on the
// base itself
TEST_F(FilletFallbackTest, theCopyNamesAsTheBase)
{
    std::vector<TopoShape> edges;
    TopoShape base = ribAgainstWall(edges);
    TopoShape result(2L);
    result.makeElementChamfer(base, edges, ChamferType::equalDistance, 1.5, 1.5);

    std::vector<TopoShape> otherEdges;
    TopoShape other = ribAgainstWall(otherEdges);
    BRepFilletAPI_MakeChamfer occt(other.getShape());
    for (const auto& edge : otherEdges) {
        const auto& e = TopoDS::Edge(edge.getShape());
        occt.Add(1.5, 1.5, e, TopoDS::Face(other.findAncestorShape(e, TopAbs_FACE)));
    }
    occt.Build();
    ASSERT_TRUE(occt.IsDone());
    TopoShape expected(2L);
    expected.makeElementShape(occt, other, OpCodes::Chamfer);

    EXPECT_FALSE(elementNames(result).empty());
    EXPECT_EQ(elementNames(result), elementNames(expected));
}

// The same with a base named as a feature's shape is: the result's names come from the base's
// element map through the copy, as OCCT's maker on the base itself gives them (PR 318 review, low 1)
TEST_F(FilletFallbackTest, theCopyNamesAsTheBaseWithItsElementMap)
{
    std::vector<TopoShape> edges;
    TopoShape base = namedRibAgainstWall(edges);
    ASSERT_FALSE(base.getElementMap().empty());
    TopoShape result(4L);
    result.makeElementChamfer(base, edges, ChamferType::equalDistance, 1.5, 1.5);

    std::vector<TopoShape> otherEdges;
    TopoShape other = namedRibAgainstWall(otherEdges);
    BRepFilletAPI_MakeChamfer occt(other.getShape());
    for (const auto& edge : otherEdges) {
        const auto& e = TopoDS::Edge(edge.getShape());
        occt.Add(1.5, 1.5, e, TopoDS::Face(other.findAncestorShape(e, TopAbs_FACE)));
    }
    occt.Build();
    ASSERT_TRUE(occt.IsDone());
    TopoShape expected(4L);
    expected.makeElementShape(occt, other, OpCodes::Chamfer);
    EXPECT_EQ(elementNames(result), elementNames(expected));

    // Not the names an unnamed base gives: the base's own names reach the result
    std::vector<TopoShape> plainEdges;
    TopoShape plain = ribAgainstWall(plainEdges);
    TopoShape plainResult(4L);
    plainResult.makeElementChamfer(plain, plainEdges, ChamferType::equalDistance, 1.5, 1.5);
    EXPECT_NE(elementNames(result), elementNames(plainResult));
}

// The maker's copy has the base's tolerances, sub-shape by sub-shape, in new TShapes: the checks
// that read them (Request::faceTolerances) see the base's own (PR 318 review, low 2)
TEST_F(FilletFallbackTest, theCopyHasTheBaseTolerances)
{
    std::vector<TopoShape> edges;
    TopoShape base = ribAgainstWall(edges);
    // Tolerances that differ between the sub-shapes, as a base built by other features has them
    BRep_Builder builder;
    const auto& edge = TopoDS::Edge(edges[0].getShape());
    builder.UpdateEdge(edge, 3e-6);
    builder.UpdateVertex(TopExp::FirstVertex(edge), 5e-6);
    std::vector<TopoShape> inputEdges = edges;
    const TopoShape input = FF::makerInput(base, inputEdges);
    EXPECT_EQ(tolerancesByIndex(input.getShape()), tolerancesByIndex(base.getShape()));
    EXPECT_FALSE(sharesTopology(input.getShape(), base.getShape()));
    EXPECT_EQ(input.Tag, base.Tag);
    ASSERT_EQ(inputEdges.size(), edges.size());
    for (std::size_t i = 0; i < edges.size(); ++i) {
        EXPECT_EQ(input.findShape(inputEdges[i].getShape()), base.findShape(edges[i].getShape()));
    }
}

// makerInputs() copies several inputs together: an up-to face of the base is a face of the base's
// copy, a face of another shape gets its own copy, and each copy keeps its shape's tolerances,
// element map and Tag (ops#347)
TEST_F(FilletFallbackTest, theInputsAreCopiedTogether)
{
    std::vector<TopoShape> edges;
    TopoShape base = namedRibAgainstWall(edges);
    const TopoShape top = TopoShape(base.findAncestorShape(edges[0].getShape(), TopAbs_FACE), 5L);
    const TopoShape other(
        BRepBuilderAPI_MakeFace(gp_Pln(gp_Pnt(0, 0, 40), gp::DZ()), 0, 1, 0, 1).Face(),
        6L
    );
    const auto copies = FF::makerInputs({base, TopoShape(), top, other});
    ASSERT_EQ(copies.size(), 4U);
    EXPECT_TRUE(copies[1].isNull());
    EXPECT_EQ(tolerancesByIndex(copies[0].getShape()), tolerancesByIndex(base.getShape()));
    EXPECT_EQ(elementNames(copies[0]), elementNames(base));
    EXPECT_EQ(copies[0].Tag, base.Tag);
    EXPECT_EQ(copies[2].Tag, 5L);
    EXPECT_EQ(copies[3].Tag, 6L);
    for (const auto& copy : {copies[0], copies[2], copies[3]}) {
        EXPECT_FALSE(sharesTopology(copy.getShape(), base.getShape()));
        EXPECT_FALSE(sharesTopology(copy.getShape(), other.getShape()));
    }
    // The base's face is the copy's face of the same index
    EXPECT_EQ(copies[0].findShape(copies[2].getShape()), base.findShape(top.getShape()));
    EXPECT_GT(copies[0].findShape(copies[2].getShape()), 0);
    EXPECT_EQ(copies[0].findShape(copies[3].getShape()), 0);
}

// BRepFeat up to a face raises the tolerances of what the prism meets in place: with the square's
// top 1e-6 under the loft's top edge, that edge and its vertex went from 1e-7 to 5e-6, and the
// loft is a Pad's base, shared with the base feature's stored shape. The prism is built from
// copies: the base and the up-to face keep their tolerances (ops#347)
TEST_F(FilletFallbackTest, prismUpToAFaceLeavesItsInputsAlone)
{
    // A Pad's call (the base given), a Pocket's (no base: the up-to face alone is the loft's), and
    // the fuse with the base done here
    for (const auto& [additive, mode] : std::vector<std::pair<bool, TopoShape::PrismMode>> {
             {true, TopoShape::PrismMode::None},
             {false, TopoShape::PrismMode::None},
             {true, TopoShape::PrismMode::FuseWithBase}
         }) {
        const TopoShape loft = loftedSolid();
        const TopoShape side = loftSide(loft);
        const TopoShape square = squareBesideTheLoft(1e-6);
        const auto loftBefore = tolerancesByIndex(loft.getShape());
        const auto squareBefore = tolerancesByIndex(square.getShape());
        TopoShape prism(3L);
        prism.makeElementPrismUntil(
            additive ? loft : TopoShape(),
            square,
            TopoShape(),
            side,
            gp_Dir(-1, 0, 0),
            mode,
            Standard_True
        );
        ASSERT_FALSE(prism.isNull());
        EXPECT_TRUE(prism.isValid());
        EXPECT_EQ(tolerancesByIndex(loft.getShape()), loftBefore) << additive << mode;
        EXPECT_EQ(tolerancesByIndex(square.getShape()), squareBefore) << additive << mode;
        // Nothing the prism holds is the inputs': a later maker can't reach them through it
        EXPECT_FALSE(sharesTopology(prism.getShape(), loft.getShape())) << additive << mode;
    }
}

// The tube's top ring between its rims chamfered just under the limit, 2 (2 - d) wide, merges
// into the edge between the two cones: an exact section like a line between planes (ops#315; PR
// 288 review, finding 2). Further below the ring is a face
TEST_F(FilletFallbackTest, refusesARingMergedAwayBetweenCones)
{
    TopoShape ring(tube(), 1L);
    auto circles = edgesWhere(ring, atHeight(10), true);
    ASSERT_EQ(circles.size(), 2U);
    // Each rim's chamfer removes the triangle d x d / 2 about the axis (Pappus), its centroid at
    // 10 - d / 3 and 6 + d / 3
    const auto removed = [](double d) {
        return 16 * pi * d * d;
    };
    FF::Request request = chamfer(2 - 1e-7);
    request.limitOnly = false;
    std::string reason;
    EXPECT_TRUE(forced(ring, circles, request, &reason).isNull());
    EXPECT_NE(reason.find("tolerance grew"), std::string::npos) << reason;
    double d = 2 - 3e-7;
    FF::Request below = chamfer(d);
    below.limitOnly = false;
    TopoShape built = forced(ring, circles, below);
    EXPECT_TRUE(exact(built, pi * 64 * 10 - removed(d)));
    EXPECT_EQ(built.countSubElements("Face"), 6);
}

TEST_F(FilletFallbackTest, slantedFreeEnds)
{
    // A plate 4 thick whose end x = 30 .. 41.5 is slanted 30 degrees from the vertical: the tools
    // are bounded by the end planes
    double a = 30 + 20 * std::tan(pi / 6);
    BRepBuilderAPI_MakePolygon polygon(
        gp_Pnt(0, 0, 0),
        gp_Pnt(a, 0, 0),
        gp_Pnt(30, 0, 20),
        gp_Pnt(0, 0, 20),
        Standard_True
    );
    TopoDS_Face face = BRepBuilderAPI_MakeFace(polygon.Wire(), Standard_True).Face();
    TopoShape base(BRepPrimAPI_MakePrism(face, gp_Vec(0, 4, 0)).Shape(), 1L);
    std::vector<TopoShape> edges {
        edgeBetween(base, {0, 0, 20}, {30, 0, 20}),
        edgeBetween(base, {0, 4, 20}, {30, 4, 20})
    };
    EXPECT_TRUE(sameAsOcct(base, edges, fillet(1.9)));
    ASSERT_TRUE(occtFilletFails(base, edges, 2, 2));
    double length = 30 + (a - 30) * filletCentroid(2) / 20;  // along the centroid's line
    double expected = volume(base.getShape()) - 2 * filletSection(2) * length;
    EXPECT_TRUE(exact(dressUp(base, edges, fillet(2)), expected));
}

TEST_F(FilletFallbackTest, concaveSlantedFreeEnd)
{
    // The step with its end x = 30 + z / 2 slanted: the concave tool is trimmed at the end plane,
    // not extended into the air beyond it (5.6)
    TopoDS_Shape longStep
        = profileAlongX({{0, 0}, {20, 0}, {20, 14}, {10, 14}, {10, 10}, {0, 10}}, 60);
    TopoDS_Shape beyond = beyondPlane(gp_Pnt(30, 0, 0), gp_Dir(1, 0, -0.5), 200);
    TopoShape base(BRepAlgoAPI_Cut(longStep, beyond).Shape(), 1L);
    ASSERT_EQ(count(base.getShape(), TopAbs_SOLID), 1);
    TopoShape concave = edgeBetween(base, {0, 10, 10}, {35, 10, 10});
    EXPECT_TRUE(sameAsOcct(base, {concave}, fillet(3)));
    double length = 35 + 0.5 * filletCentroid(4);
    double expected = volume(base.getShape()) + filletSection(4) * length;
    EXPECT_TRUE(exact(dressUp(base, {concave}, fillet(4)), expected));
}

TEST_F(FilletFallbackTest, fullRoundOfARibAgainstAWall)
{
    // The rib's top edges end at the wall: the tools are bounded by its plane, and what they
    // leave in it joins the wall's face
    TopoShape base(ribAgainstWall(), 1L);
    std::vector<TopoShape> edges {
        edgeBetween(base, {13, 0, 4}, {13, 20, 4}),
        edgeBetween(base, {17, 0, 4}, {17, 20, 4})
    };
    EXPECT_TRUE(sameAsOcct(base, edges, fillet(1.9)));
    ASSERT_TRUE(occtFilletFails(base, edges, 2, 2));
    double expected = volume(base.getShape()) - 2 * filletSection(2) * 20;
    EXPECT_TRUE(exact(dressUp(base, edges, fillet(2)), expected));
}

TEST_F(FilletFallbackTest, stadiumByTangentContinuation)
{
    // OCCT "succeeds" at r = 2 but keeps a zero-area face (ops#298); the exact construction,
    // forced, gives the clean full round
    TopoShape base(stadium(), 1L);
    auto top = edgesWhere(base, atHeight(3));
    ASSERT_EQ(top.size(), 4);
    double c = filletCentroid(2);
    double plate = 20 * 4 * 3 + pi * 4 * 3;
    double expected = plate - 2 * filletSection(2) * 20 - 2 * pi * (2 - c) * filletSection(2);
    EXPECT_TRUE(exact(forced(base, top, fillet(2)), expected));
    // Below the limit, with the arcs' rounds on tori that don't cross the axis
    EXPECT_TRUE(sameAsOcct(base, top, fillet(0.9)));
}

// Below the limit the forced construction equals OCCT: the same solid, the same faces and the
// same names, element for element.

TEST_F(FilletFallbackTest, sameAsOcctBelowTheLimit)
{
    TopoShape base(box(30, 4, 20), 1L);
    TopoShape front = edgeBetween(base, {0, 0, 20}, {30, 0, 20});
    TopoShape back = edgeBetween(base, {0, 4, 20}, {30, 4, 20});
    EXPECT_TRUE(sameAsOcct(base, {front, back}, fillet(1.9)));
    EXPECT_TRUE(sameAsOcct(base, {front}, fillet(3)));
    EXPECT_TRUE(sameAsOcct(base, {front}, chamfer(2, 3.9, ChamferType::twoDistances)));
    EXPECT_TRUE(sameAsOcct(base, {front}, chamfer(2, 3.9, ChamferType::twoDistances, Flip::flip)));
    EXPECT_TRUE(sameAsOcct(base, {front}, chamfer(2, 30, ChamferType::distanceAngle)));
    EXPECT_TRUE(sameAsOcct(base, {front, back}, chamfer(1.5)));
    TopoShape stepped(step(), 1L);
    EXPECT_TRUE(sameAsOcct(stepped, {edgeBetween(stepped, {0, 10, 10}, {30, 10, 10})}, fillet(3)));
    EXPECT_TRUE(sameAsOcct(stepped, {edgeBetween(stepped, {0, 10, 14}, {30, 10, 14})}, fillet(3)));
    TopoShape column(box(4, 4, 10), 1L);
    std::vector<TopoShape> vertical;
    for (double x : {0.0, 4.0}) {
        for (double y : {0.0, 4.0}) {
            vertical.push_back(edgeBetween(column, {x, y, 0}, {x, y, 10}));
        }
    }
    EXPECT_TRUE(sameAsOcct(column, vertical, fillet(1.5)));
    TopoShape ring(tube(), 1L);
    auto circles = edgesWhere(ring, atHeight(10), true);
    EXPECT_TRUE(sameAsOcct(ring, circles, fillet(1.9)));
    EXPECT_TRUE(sameAsOcct(ring, circles, chamfer(1.5)));
    // A cylinder's top edge with r = R: a sphere. With the caller's base kept as it is
    // (non-destructive Booleans), OCCT 8.0.1's cut leaves a face with misoriented wires here, and
    // the construction refuses; OCCT builds this one itself. Built or refused, never different
    TopoShape cylinder(BRepPrimAPI_MakeCylinder(5, 10).Shape(), 1L);
    auto rim = edgesWhere(cylinder, atHeight(10), true);
    FF::Request sphere = fillet(5);
    sphere.limitOnly = false;
    std::string reason;
    TopoShape exactRoute = forced(cylinder, rim, sphere, &reason);
    if (exactRoute.isNull()) {
        EXPECT_NE(reason.find("not valid"), std::string::npos) << reason;
    }
    else {
        EXPECT_TRUE(sameAs(exactRoute, dressUp(cylinder, rim, fillet(5))));
    }
}

TEST_F(FilletFallbackTest, sameAsOcctAtOtherAngles)
{
    // A plate whose side is slanted: edges of 60 and 120 degrees
    double top = 10 - 4 / std::tan(pi / 3);
    TopoShape base(profileAlongX({{0, 0}, {10, 0}, {top, 4}, {0, 4}}, 30), 1L);
    EXPECT_TRUE(sameAsOcct(base, {edgeBetween(base, {0, 10, 0}, {30, 10, 0})}, fillet(1)));
    EXPECT_TRUE(sameAsOcct(base, {edgeBetween(base, {0, top, 4}, {30, top, 4})}, fillet(2)));
    EXPECT_TRUE(sameAsOcct(base, {edgeBetween(base, {0, top, 4}, {30, top, 4})}, chamfer(1)));
}

TEST_F(FilletFallbackTest, sectionVolumeAtAnAngle)
{
    // At the limit on the 120 degree edge
    double top = 10 - 4 / std::tan(pi / 3);
    TopoShape base(profileAlongX({{0, 0}, {10, 0}, {top, 4}, {0, 4}}, 30), 1L);
    double alpha = 2 * pi / 3;
    // The tangent length equals the slanted face's width: that face is consumed
    double r = 4 / std::sin(pi / 3) * std::tan(alpha / 2);
    std::vector<TopoShape> edges {edgeBetween(base, {0, top, 4}, {30, top, 4})};
    ASSERT_TRUE(occtFilletFails(base, edges, r, r));
    double expected = volume(base.getShape()) - filletSection(r, alpha) * 30;
    EXPECT_TRUE(exact(dressUp(base, edges, fillet(r)), expected));
}

TEST_F(FilletFallbackTest, namedAsAFillet)
{
    // At the limit: the round faces are generated by their edges, the trimmed faces modified,
    // with the fillet's op code
    TopoShape base(box(30, 4, 20), 1L);
    std::vector<TopoShape> edges {
        edgeBetween(base, {0, 0, 20}, {30, 0, 20}),
        edgeBetween(base, {0, 4, 20}, {30, 4, 20})
    };
    TopoShape result = dressUp(base, edges, fillet(2));
    int rounds = 0;
    for (int i = 1; i <= static_cast<int>(result.countSubElements("Face")); ++i) {
        std::string face = "Face" + std::to_string(i);
        if (surfaceType(result.getSubShape(face.c_str())) == GeomAbs_Cylinder) {
            ++rounds;
            EXPECT_TRUE(namedBy(result, face.c_str(), OpCodes::Fillet, Data::MAPPER_FLAG_GENERATED))
                << face;
        }
    }
    // The two rounds are one half cylinder at the limit (ops#900)
    EXPECT_EQ(rounds, 1);
    // A chamfer's faces carry the chamfer's op
    TopoShape chamfered = dressUp(base, {edges[0]}, chamfer(4));
    bool found = false;
    for (int i = 1; i <= static_cast<int>(chamfered.countSubElements("Face")); ++i) {
        std::string face = "Face" + std::to_string(i);
        found = found
            || namedBy(chamfered, face.c_str(), OpCodes::Chamfer, Data::MAPPER_FLAG_GENERATED);
    }
    EXPECT_TRUE(found);
}

// Corners (section 5): miters where two selected edges meet, sphere patches and chamfer
// triangles where three do, at the limit with the analytic volumes of 5.4

namespace
{
constexpr double filletFraction = 1 - pi / 4;      // a 90 degree fillet's section over r^2
constexpr double miterOverlap = 5.0 / 3 - pi / 2;  // two mitered rounds' overlap over r^3
constexpr double sphereCell = 1 - pi / 6;          // a box corner's cell over r^3

/// A box a x b x c with all 12 edges at r (Steiner)
double roundedBox(double a, double b, double c, double r)
{
    double x = a - 2 * r;
    double y = b - 2 * r;
    double z = c - 2 * r;
    return x * y * z + 2 * r * (x * y + y * z + z * x) + pi * r * r * (x + y + z)
        + 4 * pi * r * r * r / 3;
}

std::vector<TopoShape> verticalEdges(const TopoShape& shape)
{
    std::vector<TopoShape> result;
    for (const auto& edge : shape.getSubTopoShapes(TopAbs_EDGE)) {
        TopoDS_Vertex v1, v2;
        TopExp::Vertices(TopoDS::Edge(edge.getShape()), v1, v2);
        gp_Pnt a = BRep_Tool::Pnt(v1);
        gp_Pnt b = BRep_Tool::Pnt(v2);
        if (std::abs(a.X() - b.X()) < 1e-7 && std::abs(a.Y() - b.Y()) < 1e-7) {
            result.push_back(edge);
        }
    }
    return result;
}

int sphereFaces(const TopoShape& shape)
{
    int n = 0;
    for (TopExp_Explorer it(shape.getShape(), TopAbs_FACE); it.More(); it.Next()) {
        n += surfaceType(it.Current()) == GeomAbs_Sphere ? 1 : 0;
    }
    return n;
}

/// A prism of the polygon (in the plane z = 0, points as (x, y)) up to the height
TopoDS_Shape prismOf(const std::vector<std::pair<double, double>>& xy, double height)
{
    BRepBuilderAPI_MakePolygon polygon;
    for (auto [x, y] : xy) {
        polygon.Add(gp_Pnt(x, y, 0));
    }
    polygon.Close();
    TopoDS_Face face = BRepBuilderAPI_MakeFace(polygon.Wire(), Standard_True).Face();
    return BRepPrimAPI_MakePrism(face, gp_Vec(0, 0, height)).Shape();
}

/// The regular n-gon of circumradius 15, 4 high
TopoDS_Shape regularPlate(int n)
{
    std::vector<std::pair<double, double>> xy;
    for (int k = 0; k < n; ++k) {
        xy.emplace_back(15 * std::cos(2 * pi * k / n), 15 * std::sin(2 * pi * k / n));
    }
    return prismOf(xy, 4);
}

/// A rhombus 40 long, 4 high, with corners of 45 and 135 degrees
TopoDS_Shape rhombusPlate()
{
    double half = 20 * std::tan(pi / 8);
    return prismOf({{20, 0}, {0, half}, {-20, 0}, {0, -half}}, 4);
}

/// A convex prism with all its edges at r (Steiner, as in 5.4): the plan's area and perimeter, and
/// k, the sum of cot(theta / 2) over its plan angles
double roundedPrism(double area, double perimeter, double k, double height, double r)
{
    double innerArea = area - perimeter * r + k * r * r;
    double innerPerimeter = perimeter - 2 * k * r;
    double z = height - 2 * r;
    return innerArea * z + 2 * innerArea * r + innerPerimeter * z * r
        + pi * r * r * innerPerimeter / 2 + pi * r * r * z + 4 * pi * r * r * r / 3;
}

/// A block 40 x 20 x 10 with a slot 30 x 4, 6 deep, from x = 5, y = 8
TopoDS_Shape slotBlock()
{
    return BRepAlgoAPI_Cut(box(40, 20, 10), box(30, 4, 6, gp_Pnt(5, 8, 4))).Shape();
}

/// The slot's four floor edges, and with the vertical edges its four concave vertical edges
std::vector<TopoShape> slotEdges(const TopoShape& slot, bool vertical)
{
    std::vector<TopoShape> edges = edgesWhere(slot, atHeight(4));
    if (vertical) {
        for (const auto& e : verticalEdges(slot)) {
            gp_Pnt p = BRep_Tool::Pnt(TopExp::FirstVertex(TopoDS::Edge(e.getShape())));
            if (p.X() > 1 && p.X() < 39 && p.Y() > 1 && p.Y() < 19) {
                edges.push_back(e);
            }
        }
    }
    return edges;
}

/// A boss 10 x 10, 2 high, on a plate 40 x 40 x 4
TopoDS_Shape bossOnAPlate()
{
    BRepAlgoAPI_Fuse fuse(box(40, 40, 4), box(10, 10, 2, gp_Pnt(15, 15, 4)));
    ShapeUpgrade_UnifySameDomain unify(fuse.Shape());
    unify.Build();
    return unify.Shape();
}

/// An L block 4 high, its arms 30 x 10, the inner corner at (10, 10)
TopoDS_Shape lBlock()
{
    return prismOf({{0, 0}, {30, 0}, {30, 10}, {10, 10}, {10, 30}, {0, 30}}, 4);
}

/// The edges of the shape with a vertex at the point
std::vector<TopoShape> edgesAt(const TopoShape& shape, const gp_Pnt& point)
{
    std::vector<TopoShape> result;
    for (const auto& edge : shape.getSubTopoShapes(TopAbs_EDGE)) {
        for (TopExp_Explorer it(edge.getShape(), TopAbs_VERTEX); it.More(); it.Next()) {
            if (BRep_Tool::Pnt(TopoDS::Vertex(it.Current())).Distance(point) < 1e-7) {
                result.push_back(edge);
                break;
            }
        }
    }
    return result;
}

/// The plate 30 x 20 x 4 with its end x = 30 leaning in by the angle (out, if negative): the top
/// is (30 - 4 tan(angle)) x 20
TopoDS_Shape leaningPlate(double angle)
{
    double lean = 4 * std::tan(angle);
    return profileAlongY({{0, 0}, {30, 0}, {30 - lean, 4}, {0, 4}}, 20);
}

/// The plate 30 x 20 x 4 with all four walls leaning in by the angle from its bottom
TopoDS_Shape draftedPlate(double angle)
{
    double c = std::cos(angle);
    double s = std::sin(angle);
    TopoDS_Shape shape = box(30, 20, 4);
    for (auto [point, normal] : std::vector<std::pair<gp_Pnt, gp_Dir>> {
             {{30, 0, 0}, {c, 0, s}},
             {{0, 0, 0}, {-c, 0, s}},
             {{0, 20, 0}, {0, c, s}},
             {{0, 0, 0}, {0, -c, s}}
         }) {
        shape = BRepAlgoAPI_Cut(shape, beyondPlane(point, normal, 100)).Shape();
    }
    return shape;
}

/// The parallelogram 20 x 10 with a 60 degree corner at the origin, extruded along the vector
TopoDS_Shape parallelepiped(const gp_Vec& along)
{
    BRepBuilderAPI_MakePolygon polygon(
        gp_Pnt(0, 0, 0),
        gp_Pnt(20, 0, 0),
        gp_Pnt(20 + 10 * std::cos(pi / 3), 10 * std::sin(pi / 3), 0),
        gp_Pnt(10 * std::cos(pi / 3), 10 * std::sin(pi / 3), 0),
        Standard_True
    );
    TopoDS_Face face = BRepBuilderAPI_MakeFace(polygon.Wire(), Standard_True).Face();
    return BRepPrimAPI_MakePrism(face, along).Shape();
}

/// The boss of bossOnAPlate with its wall x = 25 leaning in by 10 degrees
TopoDS_Shape draftedBossOnAPlate()
{
    TopoDS_Shape boss = box(10, 10, 2, gp_Pnt(15, 15, 4));
    gp_Dir leaning(std::cos(pi / 18), 0, std::sin(pi / 18));
    boss = BRepAlgoAPI_Cut(boss, beyondPlane({25, 15, 4}, leaning, 100)).Shape();
    BRepAlgoAPI_Fuse fuse(box(40, 40, 4), boss);
    ShapeUpgrade_UnifySameDomain unify(fuse.Shape());
    unify.Build();
    return unify.Shape();
}

/// The integral of f over [a, b] by n-point Gauss-Legendre, its nodes by Newton's method
double gaussLegendre(const std::function<double(double)>& f, double a, double b, int n = 32)
{
    double sum = 0.0;
    for (int i = 1; i <= n; ++i) {
        double x = std::cos(pi * (i - 0.25) / (n + 0.5));
        double derivative = 0.0;
        for (int iteration = 0; iteration < 100; ++iteration) {
            double p0 = 1.0;
            double p1 = x;
            for (int k = 2; k <= n; ++k) {
                double p2 = ((2 * k - 1) * x * p1 - (k - 1) * p0) / k;
                p0 = p1;
                p1 = p2;
            }
            derivative = n * (x * p1 - p0) / (x * x - 1);
            double step = p1 / derivative;
            x -= step;
            if (std::abs(step) < 1e-16) {
                break;
            }
        }
        double weight = 2 / ((1 - x * x) * derivative * derivative);
        sum += weight * f((a + b) / 2 + (b - a) / 2 * x);
    }
    return sum * (b - a) / 2;
}

/** What a dress-up of the four top edges of a plate removes, by slices parallel to the top at
 * the depth z (Gauss-Legendre between the depths where a band ends). The top is the rectangle
 * a x b, and its sides (x = 0, x = a, y = 0, y = b) meet it at the dihedral angles alpha. A slice
 * of the plate is the rectangle with each side z cot alpha in from the top's, and it loses a band
 * w(z) wide along each side: the union of the four rounds (or chamfers), as OCCT builds them where
 * they meet at unequal angles, and its miter where they meet at equal ones.
 * - fillet r, z = r (1 - cos theta): w = r cot(alpha / 2) - r sin theta - z cot alpha, down to
 *   theta = pi - alpha (the tangent line on the side)
 * - chamfer d: w = d - z / sin alpha, down to z = d sin alpha
 */
double plateTopRemoved(
    bool isFillet,
    double a,
    double b,
    const std::array<double, 4>& alpha,
    double size,
    double depth
)
{
    auto removed = [&](double z, const std::array<double, 4>& width) {
        std::array<double, 4> outer {};
        std::array<double, 4> inner {};
        for (int i = 0; i < 4; ++i) {
            outer[i] = z / std::tan(alpha[i]);
            inner[i] = outer[i] + std::max(0.0, width[i]);
        }
        return (a - outer[0] - outer[1]) * (b - outer[2] - outer[3])
            - (a - inner[0] - inner[1]) * (b - inner[2] - inner[3]);
    };
    std::vector<double> ends;
    double last = 0.0;
    std::function<double(double)> slice;
    if (isFillet) {
        last = std::acos(1 - std::min(depth, 2 * size) / size);
        for (double angle : alpha) {
            ends.push_back(pi - angle);
        }
        slice = [&](double theta) {
            double z = size * (1 - std::cos(theta));
            std::array<double, 4> width {};
            for (int i = 0; i < 4; ++i) {
                width[i] = theta <= pi - alpha[i] ? size / std::tan(alpha[i] / 2)
                        - size * std::sin(theta) - z / std::tan(alpha[i])
                                                  : 0.0;
            }
            return removed(z, width) * size * std::sin(theta);
        };
    }
    else {
        last = depth;
        for (double angle : alpha) {
            ends.push_back(size * std::sin(angle));
        }
        slice = [&](double z) {
            std::array<double, 4> width {};
            for (int i = 0; i < 4; ++i) {
                width[i] = size - z / std::sin(alpha[i]);
            }
            return removed(z, width);
        };
    }
    ends.push_back(0.0);
    ends.push_back(last);
    std::sort(ends.begin(), ends.end());
    double total = 0.0;
    for (size_t i = 0; i + 1 < ends.size(); ++i) {
        double from = std::clamp(ends[i], 0.0, last);
        double to = std::clamp(ends[i + 1], 0.0, last);
        if (to > from) {
            total += gaussLegendre(slice, from, to);
        }
    }
    return total;
}
}  // namespace

TEST_F(FilletFallbackTest, twoEdgeCornersWithUnequalAngles)
{
    // The plate whose end leans in by 10 degrees: its top edge meets the long top edges at 100
    // degrees against their 90. The four top edges at r = t, and chamfered at d = t: the long
    // sides vanish; the rounds meet at the leaning end where the two tools cross (an ellipse on
    // the plane bisecting their axes, not the faces' bisector plane), the union of the two tools,
    // and in miters at the other
    for (double degrees : {10.0, 25.0}) {
        double angle = degrees * pi / 180;
        TopoShape plate(leaningPlate(angle), 1L);
        auto top = edgesWhere(plate, atHeight(4));
        ASSERT_EQ(top.size(), 4U);
        double a = 30 - 4 * std::tan(angle);
        double volume = 4 * 20 * (30 + a) / 2;
        std::array<double, 4> alpha {pi / 2, pi / 2 + angle, pi / 2, pi / 2};
        ASSERT_TRUE(occtFilletFails(plate, top, 4, 4)) << degrees;
        TopoShape rounded = dressUp(plate, top, fillet(4));
        EXPECT_TRUE(exact(rounded, volume - plateTopRemoved(true, a, 20, alpha, 4, 4))) << degrees;
        ASSERT_TRUE(occtFails(plate, top, chamfer(4))) << degrees;
        double chamfered = volume - plateTopRemoved(false, a, 20, alpha, 4, 4);
        EXPECT_TRUE(exact(dressUp(plate, top, chamfer(4)), chamfered)) << degrees;
    }
}

TEST_F(FilletFallbackTest, unequalCornersSameAsOcctBelowTheLimit)
{
    // OCCT's result where it works, with the names: the two edges at a leaning end, the four top
    // edges, an end leaning out (80 degrees), rounds and chamfers
    for (double degrees : {10.0, -10.0, 25.0}) {
        TopoShape plate(leaningPlate(degrees * pi / 180), 1L);
        auto top = edgesWhere(plate, atHeight(4));
        double a = 30 - 4 * std::tan(degrees * pi / 180);
        std::vector<TopoShape> two {
            edgeBetween(plate, {0, 0, 4}, {a, 0, 4}),
            edgeBetween(plate, {a, 0, 4}, {a, 20, 4})
        };
        EXPECT_TRUE(sameAsOcct(plate, two, fillet(2))) << degrees;
        EXPECT_TRUE(sameAsOcct(plate, top, fillet(degrees < 0 ? 2 : 3.9))) << degrees;
        // Chamfers by equal distances: the chain's first edge gets w, every other edge
        // w tan(a1 / 2) / tan(a / 2), where the top meets the walls at 90 degrees and the
        // leaning end at 90 + degrees (notes/chamfer-chain-setbacks.md section 4)
        auto angleOf = [&](const TopoShape& edge) {
            TopoDS_Vertex v1;
            TopoDS_Vertex v2;
            TopExp::Vertices(TopoDS::Edge(edge.getShape()), v1, v2);
            bool leaning = std::abs(BRep_Tool::Pnt(v1).X() - a) < 1e-9
                && std::abs(BRep_Tool::Pnt(v2).X() - a) < 1e-9;
            return (leaning ? 90 + degrees : 90.0) * pi / 180;
        };
        auto setbacksOf = [&](const std::vector<TopoShape>& edges, double w) {
            std::vector<double> setbacks;
            for (const auto& edge : edges) {
                setbacks.push_back(
                    w * std::tan(angleOf(edges.front()) / 2) / std::tan(angleOf(edge) / 2)
                );
            }
            setbacks.front() = w;
            return setbacks;
        };
        double w = degrees < 0 ? 2 : 3.9;
        EXPECT_TRUE(sameAsOcctWithSetbacks(plate, two, 2, setbacksOf(two, 2))) << degrees;
        EXPECT_TRUE(sameAsOcctWithSetbacks(plate, top, w, setbacksOf(top, w))) << degrees;
    }
}

TEST_F(FilletFallbackTest, threeEdgeCornersWithUnequalAngles)
{
    // The plate with all four walls leaning in by 10 degrees, all 12 edges at r = t / 2: the
    // walls vanish (top edges at 100 degrees, bottom ones at 80), the sphere patches are tangent
    // to three planes at unequal angles. The result is the rectangle at half height that the
    // offset walls bound, swept by the ball (Steiner): 2 A r + pi P r^2 / 2 + 4 pi r^3 / 3
    double angle = pi / 18;
    TopoShape plate(draftedPlate(angle), 1L);
    auto all = plate.getSubTopoShapes(TopAbs_EDGE);
    ASSERT_EQ(all.size(), 12U);
    double r = 2;
    ASSERT_TRUE(occtFilletFails(plate, all, r, r));
    double inset = r * (std::tan(angle) + 1 / std::cos(angle));
    double x = 30 - 2 * inset;
    double y = 20 - 2 * inset;
    TopoShape rounded = dressUp(plate, all, fillet(r));
    EXPECT_TRUE(exact(rounded, 2 * x * y * r + pi * (x + y) * r * r + 4 * pi * r * r * r / 3));
    EXPECT_EQ(sphereFaces(rounded), 8);
    // The acute triangle (30, 75 and 75 degrees) with all edges at r = t / 2
    double side = 30;
    TopoShape triangle(
        prismOf(
            {{0, 0},
             {side * std::cos(pi / 12), -side * std::sin(pi / 12)},
             {side * std::cos(pi / 12), side * std::sin(pi / 12)}},
            4
        ),
        1L
    );
    auto edges = triangle.getSubTopoShapes(TopAbs_EDGE);
    ASSERT_TRUE(occtFilletFails(triangle, edges, r, r));
    double area = side * side * std::sin(pi / 6) / 2;
    double perimeter = 2 * side + 2 * side * std::sin(pi / 12);
    double k = 1 / std::tan(pi / 12) + 2 / std::tan(5 * pi / 24);
    TopoShape acute = dressUp(triangle, edges, fillet(r));
    EXPECT_TRUE(exact(acute, roundedPrism(area, perimeter, k, 4, r)));
    EXPECT_EQ(sphereFaces(acute), 6);
    // An oblique parallelepiped, all edges at r = t / 2: its walls at half height, each moved in
    // by r over the horizontal part of its unit normal, bound the parallelogram the ball sweeps
    gp_Vec along(1, 0.5, 4);
    TopoShape oblique(parallelepiped(along), 1L);
    auto all12 = oblique.getSubTopoShapes(TopAbs_EDGE);
    ASSERT_TRUE(occtFilletFails(oblique, all12, r, r));
    auto moved = [&](const gp_Vec& side) {
        gp_Vec normal = side.Crossed(along);
        return r * normal.Magnitude() / std::hypot(normal.X(), normal.Y());
    };
    double sine = std::sin(pi / 3);
    double lu = 20 - 2 * moved({std::cos(pi / 3), sine, 0}) / sine;
    double lv = 10 - 2 * moved({1, 0, 0}) / sine;
    TopoShape swept = dressUp(oblique, all12, fillet(r));
    EXPECT_TRUE(exact(
        swept,
        2 * lu * lv * sine * r + pi * (lu + lv) * r * r + 4 * pi * r * r * r / 3
    ));
    EXPECT_EQ(sphereFaces(swept), 8);
}

TEST_F(FilletFallbackTest, twoEdgeCornersMiter)
{
    // A2: the plate's four top edges at r = t: the side faces vanish, the rounds meet in miters
    TopoShape plate(box(30, 20, 4), 1L);
    auto top = edgesWhere(plate, atHeight(4));
    ASSERT_TRUE(occtFilletFails(plate, top, 4, 4));
    double r = 4;
    EXPECT_TRUE(exact(
        dressUp(plate, top, fillet(r)),
        2400 - (100 * r * r * filletFraction - 4 * r * r * r * miterOverlap)
    ));
    // A4: the rib's four top edges at r = 2: a full round, mitered into the end rounds
    TopoShape rib(box(30, 4, 20), 1L);
    auto ribTop = edgesWhere(rib, atHeight(20));
    ASSERT_TRUE(occtFilletFails(rib, ribTop, 2, 2));
    r = 2;
    EXPECT_TRUE(exact(
        dressUp(rib, ribTop, fillet(r)),
        2400 - (68 * r * r * filletFraction - 4 * r * r * r * miterOverlap)
    ));
    // A8, A10: the same corners chamfered (P d^2 / 2 - k d^3 / 3)
    EXPECT_TRUE(exact(dressUp(plate, top, chamfer(4)), 2400 - (100 * 8 - 4 * 64.0 / 3)));
    EXPECT_TRUE(exact(dressUp(rib, ribTop, chamfer(2)), 2400 - (68 * 2 - 4 * 8.0 / 3)));
    // Two edges of a cube at one corner, r = 4: both side faces vanish
    TopoShape cube(box(4, 4, 4), 1L);
    std::vector<TopoShape> two {
        edgeBetween(cube, {0, 0, 4}, {4, 0, 4}),
        edgeBetween(cube, {0, 0, 4}, {0, 4, 4})
    };
    EXPECT_TRUE(
        exact(dressUp(cube, two, fillet(4)), 64 - (8 * 16 * filletFraction - 64 * miterOverlap))
    );
    EXPECT_TRUE(exact(dressUp(cube, two, chamfer(4)), 64 - (8 * 8 - 64.0 / 3)));
}

TEST_F(FilletFallbackTest, threeEdgeCornersSpherePatches)
{
    // A1: the plate's 12 edges at r = t / 2 (a rounded slab): the vertical rounds vanish
    TopoShape plate(box(30, 20, 4), 1L);
    auto all = plate.getSubTopoShapes(TopAbs_EDGE);
    ASSERT_TRUE(occtFilletFails(plate, all, 2, 2));
    TopoShape slab = dressUp(plate, all, fillet(2));
    EXPECT_TRUE(exact(slab, roundedBox(30, 20, 4, 2)));
    EXPECT_EQ(sphereFaces(slab), 8);
    // A5: the rib's top and vertical edges at r = 2: domed ends
    TopoShape rib(box(30, 4, 20), 1L);
    auto edges = edgesWhere(rib, atHeight(20));
    for (const auto& e : verticalEdges(rib)) {
        edges.push_back(e);
    }
    ASSERT_TRUE(occtFilletFails(rib, edges, 2, 2));
    double r = 2;
    TopoShape domed = dressUp(rib, edges, fillet(r));
    EXPECT_TRUE(exact(
        domed,
        2400
            - (4 * r * r * r * sphereCell + 2 * 26 * r * r * filletFraction
               + 4 * (20 - r) * r * r * filletFraction)
    ));
    EXPECT_EQ(sphereFaces(domed), 4);
    // The cube's 12 edges at r = 2: a ball of eight patches
    TopoShape cube(box(4, 4, 4), 1L);
    EXPECT_TRUE(exact(dressUp(cube, cube.getSubTopoShapes(TopAbs_EDGE), fillet(2)), 32 * pi / 3));
    // A3: the plate's top and vertical edges at r = t: the vertical rounds vanish, the sphere
    // patches reach the bottom face
    std::vector<TopoShape> topAndVertical = edgesWhere(plate, atHeight(4));
    for (const auto& e : verticalEdges(plate)) {
        topAndVertical.push_back(e);
    }
    ASSERT_TRUE(occtFilletFails(plate, topAndVertical, 4, 4));
    r = 4;
    TopoShape cornered = dressUp(plate, topAndVertical, fillet(r));
    EXPECT_TRUE(exact(
        cornered,
        2400 - (4 * r * r * r * sphereCell + 2 * (22 + 12) * r * r * filletFraction)
    ));
    EXPECT_EQ(sphereFaces(cornered), 4);
    // A6: the three edges at one corner of the rib at r = 4: the short top edge's two faces vanish
    std::vector<TopoShape> three = edgesAt(rib, {0, 0, 20});
    ASSERT_EQ(three.size(), 3U);
    ASSERT_TRUE(occtFilletFails(rib, three, 4, 4));
    TopoShape oneCorner = dressUp(rib, three, fillet(r));
    EXPECT_TRUE(exact(
        oneCorner,
        2400 - (r * r * r * sphereCell + (26 + 0 + 16) * r * r * filletFraction)
    ));
    EXPECT_EQ(sphereFaces(oneCorner), 1);
    // A11: a slot's floor and vertical edges, concave, r = 2: a ball-end slot
    r = 2;
    TopoShape slot(slotBlock(), 1L);
    std::vector<TopoShape> concave = slotEdges(slot, true);
    ASSERT_EQ(concave.size(), 8U);
    ASSERT_TRUE(occtFilletFails(slot, concave, 2, 2));
    EXPECT_TRUE(exact(
        dressUp(slot, concave, fillet(r)),
        8000 - 720
            + (4 * r * r * r * sphereCell + 2 * 26 * r * r * filletFraction
               + 4 * (6 - r) * r * r * filletFraction)
    ));
}

TEST_F(FilletFallbackTest, threeEdgeCornersChamfered)
{
    // A9: the plate's 12 edges chamfered at d = t / 2: each box corner removes 5 d^3 / 6, each
    // edge between corners (L - 2 d) d^2 / 2
    TopoShape plate(box(30, 20, 4), 1L);
    auto all = plate.getSubTopoShapes(TopAbs_EDGE);
    double d = 2;
    ASSERT_TRUE(occtFails(plate, all, chamfer(d)));
    EXPECT_TRUE(exact(
        dressUp(plate, all, chamfer(d)),
        2400 - (8 * 5 * d * d * d / 6 + 4 * (26 + 16) * d * d / 2)
    ));
}

TEST_F(FilletFallbackTest, twoEdgeCornersAtConcaveVertices)
{
    // A11b: the slot's floor edges, concave at a concave vertex, r = 2: the miter's overlap is
    // added material counted twice, so it comes off
    double r = 2;
    TopoShape slot(slotBlock(), 1L);
    auto floor = slotEdges(slot, false);
    ASSERT_EQ(floor.size(), 4U);
    ASSERT_TRUE(occtFilletFails(slot, floor, r, r));
    EXPECT_TRUE(exact(
        dressUp(slot, floor, fillet(r)),
        7280 + 68 * r * r * filletFraction - 4 * r * r * r * miterOverlap
    ));
    // A12: the boss's base edges, concave, at vertices whose unselected edge is convex: the
    // rounds run on past the boss's corners and add the miter term
    TopoShape boss(bossOnAPlate(), 1L);
    auto base = edgesWhere(boss, [](const gp_Pnt& p) {
        return std::abs(p.Z() - 4) < 1e-7 && p.X() > 14 && p.X() < 26 && p.Y() > 14 && p.Y() < 26;
    });
    ASSERT_EQ(base.size(), 4U);
    ASSERT_TRUE(occtFilletFails(boss, base, r, r));
    EXPECT_TRUE(exact(
        dressUp(boss, base, fillet(r)),
        6600 + 40 * r * r * filletFraction + 4 * r * r * r * miterOverlap
    ));
    // A13: the L block's two convex top edges at its inner corner, a concave vertex, r = t = 4
    r = 4;
    TopoShape l(lBlock(), 1L);
    std::vector<TopoShape> inner {
        edgeBetween(l, {10, 10, 4}, {30, 10, 4}),
        edgeBetween(l, {10, 10, 4}, {10, 30, 4})
    };
    ASSERT_TRUE(occtFilletFails(l, inner, r, r));
    EXPECT_TRUE(exact(
        dressUp(l, inner, fillet(r)),
        2000 - (40 * r * r * filletFraction + r * r * r * miterOverlap)
    ));
}

TEST_F(FilletFallbackTest, cornersAtOtherPlanAngles)
{
    // The triangle (60 degrees) and the hexagon (120): top edges at r = t, all edges at r = t / 2
    for (int n : {3, 6}) {
        TopoShape plate(regularPlate(n), 1L);
        double area = n * 15 * 15 * std::sin(2 * pi / n) / 2;
        double perimeter = n * 2 * 15 * std::sin(pi / n);
        double k = n / std::tan(pi * (n - 2) / n / 2);
        auto top = edgesWhere(plate, atHeight(4));
        ASSERT_TRUE(occtFilletFails(plate, top, 4, 4)) << n;
        EXPECT_TRUE(exact(
            dressUp(plate, top, fillet(4)),
            4 * area - (perimeter * 16 * filletFraction - k * 64 * miterOverlap)
        )) << n;
        auto all = plate.getSubTopoShapes(TopAbs_EDGE);
        ASSERT_TRUE(occtFilletFails(plate, all, 2, 2)) << n;
        TopoShape rounded = dressUp(plate, all, fillet(2));
        EXPECT_TRUE(exact(rounded, roundedPrism(area, perimeter, k, 4, 2))) << n;
        EXPECT_EQ(sphereFaces(rounded), 2 * n) << n;
    }
    // The rhombus (45 and 135 degrees): the same, and its top edges chamfered at d = t
    TopoShape rhombus(rhombusPlate(), 1L);
    double half = 20 * std::tan(pi / 8);
    double area = 2 * 20 * half;
    double perimeter = 4 * std::hypot(20, half);
    double k = 2 / std::tan(pi / 8) + 2 / std::tan(3 * pi / 8);
    auto top = edgesWhere(rhombus, atHeight(4));
    ASSERT_TRUE(occtFilletFails(rhombus, top, 4, 4));
    EXPECT_TRUE(exact(
        dressUp(rhombus, top, fillet(4)),
        4 * area - (perimeter * 16 * filletFraction - k * 64 * miterOverlap)
    ));
    auto all = rhombus.getSubTopoShapes(TopAbs_EDGE);
    ASSERT_TRUE(occtFilletFails(rhombus, all, 2, 2));
    EXPECT_TRUE(exact(dressUp(rhombus, all, fillet(2)), roundedPrism(area, perimeter, k, 4, 2)));
    ASSERT_TRUE(occtFails(rhombus, top, chamfer(4)));
    EXPECT_TRUE(
        exact(dressUp(rhombus, top, chamfer(4)), 4 * area - (perimeter * 8 - k * 64.0 / 3))
    );
}

TEST_F(FilletFallbackTest, fullRoundOfARibAgainstAWallWithItsEndEdge)
{
    // The rib's top edges end at the wall and meet its end edge in two miters at y = 20
    TopoShape base(ribAgainstWall(), 1L);
    std::vector<TopoShape> edges {
        edgeBetween(base, {13, 0, 4}, {13, 20, 4}),
        edgeBetween(base, {17, 0, 4}, {17, 20, 4}),
        edgeBetween(base, {13, 20, 4}, {17, 20, 4})
    };
    ASSERT_TRUE(occtFilletFails(base, edges, 2, 2));
    double r = 2;
    EXPECT_TRUE(exact(
        dressUp(base, edges, fillet(r)),
        6320 - (40 * r * r * filletFraction + 4 * r * r * filletFraction - 2 * r * r * r * miterOverlap)
    ));
}

TEST_F(FilletFallbackTest, cornersSameAsOcctBelowTheLimit)
{
    TopoShape rib(box(30, 4, 20), 1L);
    auto edges = edgesWhere(rib, atHeight(20));
    EXPECT_TRUE(sameAsOcct(rib, edges, fillet(1.9)));
    for (const auto& e : verticalEdges(rib)) {
        edges.push_back(e);
    }
    EXPECT_TRUE(sameAsOcct(rib, edges, fillet(1.9)));
    EXPECT_TRUE(sameAsOcct(rib, edgesAt(rib, {0, 0, 20}), fillet(3.9)));
    TopoShape plate(box(30, 20, 4), 1L);
    EXPECT_TRUE(sameAsOcct(plate, plate.getSubTopoShapes(TopAbs_EDGE), chamfer(1.9)));
    std::vector<TopoShape> topAndVertical = edgesWhere(plate, atHeight(4));
    for (const auto& e : verticalEdges(plate)) {
        topAndVertical.push_back(e);
    }
    EXPECT_TRUE(sameAsOcct(plate, topAndVertical, fillet(3.9)));
    TopoShape slot(slotBlock(), 1L);
    EXPECT_TRUE(sameAsOcct(slot, slotEdges(slot, true), fillet(1.9)));
    EXPECT_TRUE(sameAsOcct(slot, slotEdges(slot, false), fillet(1.9)));
    TopoShape l(lBlock(), 1L);
    std::vector<TopoShape> inner {
        edgeBetween(l, {10, 10, 4}, {30, 10, 4}),
        edgeBetween(l, {10, 10, 4}, {10, 30, 4})
    };
    EXPECT_TRUE(sameAsOcct(l, inner, fillet(3.9)));
    TopoShape hexagon(regularPlate(6), 1L);
    EXPECT_TRUE(sameAsOcct(hexagon, hexagon.getSubTopoShapes(TopAbs_EDGE), fillet(1.9)));
    TopoShape rhombus(rhombusPlate(), 1L);
    EXPECT_TRUE(sameAsOcct(rhombus, edgesWhere(rhombus, atHeight(4)), fillet(3.9)));
    EXPECT_TRUE(sameAsOcct(rhombus, edgesWhere(rhombus, atHeight(4)), chamfer(3.9)));
}

// OCCT's own result wherever OCCT works

TEST_F(FilletFallbackTest, occtsResultWhereOcctWorks)
{
    // The cube with all 12 edges at r = 1: OCCT builds it, with spherical corners; below the
    // limit the exact construction refuses, so the result can only be OCCT's
    TopoShape cube(box(4, 4, 4), 1L);
    auto all = cube.getSubTopoShapes(TopAbs_EDGE);
    ASSERT_FALSE(occtFilletFails(cube, all, 1, 1));
    std::string reason;
    EXPECT_TRUE(forced(cube, all, fillet(1), &reason).isNull());
    EXPECT_NE(reason.find("not at the limit"), std::string::npos) << reason;
    TopoShape result = dressUp(cube, all, fillet(1));
    EXPECT_TRUE(exact(result, 8 + 6 * 4 + 6 * pi + 4 * pi / 3));
    int spheres = 0;
    for (TopExp_Explorer it(result.getShape(), TopAbs_FACE); it.More(); it.Next()) {
        spheres += surfaceType(it.Current()) == GeomAbs_Sphere ? 1 : 0;
    }
    EXPECT_EQ(spheres, 8);
}

// Refusals: the original OCCT error stands.

/// The public function throws OCCT's StdFail_NotDone, with its message and why the exact
/// construction refused (ops#601): "BRep_API: command not done (exact construction refused:
/// <reason>)", the reason holding \a expected if given
testing::AssertionResult throwsOcctsError(
    const std::function<void()>& run,
    const char* expected = nullptr
)
{
    const std::string occts = "BRep_API: command not done";
    const std::string refused = " (exact construction refused: ";
    try {
        run();
    }
    catch (const StdFail_NotDone& e) {
        const std::string message = e.GetMessageString();
        if (message.rfind(occts + refused, 0) != 0 || message.back() != ')'
            || message.size() == occts.size() + refused.size() + 1) {
            return testing::AssertionFailure() << "message " << message;
        }
        if (expected && message.find(expected, occts.size()) == std::string::npos) {
            return testing::AssertionFailure() << "message without the reason: " << message;
        }
        return testing::AssertionSuccess();
    }
    catch (const Standard_Failure& e) {
        return testing::AssertionFailure() << "another OCCT error: " << e.GetMessageString();
    }
    return testing::AssertionFailure() << "no error";
}

/// OCCT fails, the public function raises OCCT's error, and the exact construction, forced,
/// refuses for the reason
testing::AssertionResult refusedFor(
    const TopoShape& base,
    const std::vector<TopoShape>& edges,
    const FF::Request& request,
    const char* expected
)
{
    if (!occtFails(base, edges, request)) {
        return testing::AssertionFailure() << "OCCT builds it";
    }
    auto raised = throwsOcctsError([&] { dressUp(base, edges, request); }, expected);
    if (!raised) {
        return raised;
    }
    std::string reason;
    if (!forced(base, edges, request, &reason).isNull()) {
        return testing::AssertionFailure() << "built when forced";
    }
    if (reason.find(expected) == std::string::npos) {
        return testing::AssertionFailure() << "refused for: " << reason;
    }
    return testing::AssertionSuccess();
}

TEST_F(FilletFallbackTest, refusesUnequalCornersThatAreNotConvex)
{
    // The boss with its wall x = 25 leaning in by 10 degrees: its base edge meets the base edges
    // of the walls y = 15 and y = 25 at unequal angles, concave edges at vertices whose vertical
    // edge is convex. OCCT's rounds don't meet as the union of the tools there
    TopoShape boss(draftedBossOnAPlate(), 1L);
    auto base = edgesWhere(boss, [](const gp_Pnt& p) {
        return std::abs(p.Z() - 4) < 1e-7 && p.X() > 14 && p.X() < 26 && p.Y() > 14 && p.Y() < 26;
    });
    ASSERT_EQ(base.size(), 4U);
    std::string reason;
    EXPECT_TRUE(forced(boss, base, fillet(2), &reason).isNull());
    EXPECT_NE(reason.find("unequal dihedral angles that is not convex"), std::string::npos)
        << reason;
}

TEST_F(FilletFallbackTest, refusesObliqueCornersWhoseRoundsRunPastTheirVertex)
{
    // The parallelepiped extruded along (3, 1, 4), all edges at r = t / 2: at its obtuse corners
    // the sphere centre's foot on an edge falls behind the vertex, so the edge's round would run
    // past it, out of the material, and its strip off its face (5.3, a known refusal)
    TopoShape oblique(parallelepiped({3, 1, 4}), 1L);
    EXPECT_TRUE(refusedFor(
        oblique,
        oblique.getSubTopoShapes(TopAbs_EDGE),
        fillet(2),
        "runs past both its faces"
    ));
}

TEST_F(FilletFallbackTest, refusesCornersOcctBuildsWithOtherPatches)
{
    // Section 5.3's refusals, where OCCT builds a torus or B-spline patch below the limit. A
    // boss corner of mixed convexity: its convex vertical edge and the two concave base edges
    TopoShape boss(bossOnAPlate(), 1L);
    auto mixed = edgesAt(boss, {15, 15, 4});
    ASSERT_EQ(mixed.size(), 3U);
    EXPECT_TRUE(refusedFor(boss, mixed, fillet(2), "mixed convexity"));
    // A15: the hexagon plate's edges chamfered: its corners aren't square. OCCT fails with the
    // setbacks too (vertical edges at 120 degrees, the others at 90), so the construction builds
    // w on every edge (ruling A, notes/chamfer-chain-setbacks.md section 7) and refuses that
    TopoShape hexagon(regularPlate(6), 1L);
    auto hexagonEdges = hexagon.getSubTopoShapes(TopAbs_EDGE);
    EXPECT_TRUE(refusedFor(hexagon, hexagonEdges, chamfer(2), "not square"));
    // The triangle plate's: OCCT fails with w, but builds with the setbacks (the chain's first
    // edge gets w, every other edge w tan(a1 / 2) / tan(a / 2); the vertical edges are at 60
    // degrees, the others at 90)
    TopoShape triangle(regularPlate(3), 1L);
    auto triangleEdges = triangle.getSubTopoShapes(TopAbs_EDGE);
    EXPECT_TRUE(occtFails(triangle, triangleEdges, chamfer(2)));
    auto angleOf = [](const TopoShape& edge) {
        TopoDS_Vertex v1;
        TopoDS_Vertex v2;
        TopExp::Vertices(TopoDS::Edge(edge.getShape()), v1, v2);
        bool vertical = std::abs(BRep_Tool::Pnt(v1).Z() - BRep_Tool::Pnt(v2).Z()) > 1;
        return (vertical ? 60.0 : 90.0) * pi / 180;
    };
    std::vector<double> setbacks;
    for (const auto& edge : triangleEdges) {
        setbacks.push_back(
            2 * std::tan(angleOf(triangleEdges.front()) / 2) / std::tan(angleOf(edge) / 2)
        );
    }
    setbacks.front() = 2;
    EXPECT_TRUE(sameAsOcctWithSetbacks(triangle, triangleEdges, 2, setbacks));
    EXPECT_TRUE(dressUp(triangle, triangleEdges, chamfer(2)).isValid());
    // The D plate: a line and a half circle meeting at an angle, top edges at r = t
    BRepBuilderAPI_MakeWire outline;
    outline.Add(BRepBuilderAPI_MakeEdge(gp_Pnt(0, -10, 0), gp_Pnt(0, 10, 0)).Edge());
    outline.Add(
        BRepBuilderAPI_MakeEdge(
            GC_MakeArcOfCircle(gp_Pnt(0, 10, 0), gp_Pnt(10, 0, 0), gp_Pnt(0, -10, 0)).Value()
        )
            .Edge()
    );
    TopoDS_Face d = BRepBuilderAPI_MakeFace(outline.Wire(), Standard_True).Face();
    TopoShape dPlate(BRepPrimAPI_MakePrism(d, gp_Vec(0, 0, 4)).Shape(), 1L);
    auto dTop = edgesWhere(dPlate, atHeight(4));
    ASSERT_EQ(dTop.size(), 2U);
    // Its corners are convex now (Corner2Union, ops#640). At r = t OCCT 8.0.1 fails, and its cut
    // of the first tool, which passes through the bottom vertex, measured 1e-3 off its common
    // part: the loops raised vertex tolerances open (ops#669), so the construction builds it
    // (batch 8 review). Four exact faces; the volume is the closed form's (the D's area times t,
    // less the integral over the D of max(distance to the line, distance to the arc)): 474.33880
    std::string why;
    TopoShape built = forced(dPlate, dTop, fillet(4), &why);
    ASSERT_FALSE(built.isNull()) << why;
    EXPECT_TRUE(built.isValid());
    EXPECT_EQ(count(built.getShape(), TopAbs_SOLID), 1);
    EXPECT_EQ(count(built.getShape(), TopAbs_FACE), 4);
    EXPECT_NEAR(volume(built.getShape()), 474.3388, 1e-3);
}

TEST_F(FilletFallbackTest, refusesCornersJustOverTheLimit)
{
    // The domed rib over the limit: the planes through the two sphere centres at the ends of a
    // short top edge cross inside its round, from limit + 2e-7 on
    TopoShape rib(box(30, 4, 20), 1L);
    auto edges = edgesWhere(rib, atHeight(20));
    for (const auto& e : verticalEdges(rib)) {
        edges.push_back(e);
    }
    for (double r : {2.0000002, 2.00001, 2.01, 2.1}) {
        EXPECT_TRUE(refusedFor(rib, edges, fillet(r), "cross inside its tool")) << r;
    }
}

TEST_F(FilletFallbackTest, refusesAnApexOfFourEdges)
{
    // A pyramid on a 20 x 20 square, 10 high: OCCT returns an invalid result there without an
    // error (ops#297), which the exact construction doesn't take over
    TopoDS_Shape solid = box(20, 20, 10);
    gp_Pnt apex(10, 10, 10);
    for (const auto& normal : {gp_Dir(0, -1, 1), gp_Dir(1, 0, 1), gp_Dir(0, 1, 1), gp_Dir(-1, 0, 1)}
    ) {
        solid = BRepAlgoAPI_Cut(solid, beyondPlane(apex, normal, 200)).Shape();
    }
    TopoShape pyramid(solid, 1L);
    ASSERT_NEAR(volume(solid), 4000.0 / 3, 1e-9);
    auto four = edgesAt(pyramid, apex);
    ASSERT_EQ(four.size(), 4U);
    std::string reason;
    EXPECT_TRUE(forced(pyramid, four, fillet(1), &reason).isNull());
    EXPECT_NE(reason.find("4 edges meet"), std::string::npos) << reason;
}

TEST_F(FilletFallbackTest, refusesVariableRadius)
{
    TopoShape base(box(30, 4, 20), 1L);
    std::vector<TopoShape> edges {
        edgeBetween(base, {0, 0, 20}, {30, 0, 20}),
        edgeBetween(base, {0, 4, 20}, {30, 4, 20})
    };
    TopoShape result(2L);
    EXPECT_TRUE(throwsOcctsError([&] { result.makeElementFillet(base, edges, 1, 2); }));
}

/** The area the rounds of radius r of count edges (1 or 2) remove from the section of a plate of
 * the width: at the depth r (1 - cos t) one round is r (1 - sin t) wide, the rounds together at
 * most the width. By Simpson's rule on each side of the kink, where the integrand is smooth */
double roundsSection(double r, double width, int count)
{
    auto f = [&](double t) {
        return std::min(width, count * r * (1 - std::sin(t))) * r * std::sin(t);
    };
    auto simpson = [&](double a, double b) {
        const int n = 2000;
        double h = (b - a) / n;
        double sum = f(a) + f(b);
        for (int i = 1; i < n; ++i) {
            sum += f(a + i * h) * (i % 2 ? 4 : 2);
        }
        return sum * h / 3;
    };
    double kink = std::asin(std::max(0.0, 1 - width / count / r));
    return simpson(0, kink) + simpson(kink, pi / 2);
}

TEST_F(FilletFallbackTest, overlappingToolsAsOnshape)
{
    // r = 2.1 on the rib 4 wide, 20 long: the two rounds overlap, and the result is the rib
    // without their union, as Onshape's (ops#640, S3; notes/onshape-facts.md K2E)
    TopoShape base(ribAgainstWall(), 1L);
    std::vector<TopoShape> edges {
        edgeBetween(base, {13, 0, 4}, {13, 20, 4}),
        edgeBetween(base, {17, 0, 4}, {17, 20, 4})
    };
    EXPECT_TRUE(exact(dressUp(base, edges, fillet(2.1)), 6000 + 320 - 20 * roundsSection(2.1, 4, 2)));
}

TEST_F(FilletFallbackTest, justOverTheLimitAsOnshape)
{
    // Past the limit the result is the plate without the tools' union (ops#640, S3; Onshape's
    // KP3, K2D, K2E). The plate's top is 4 wide
    TopoShape base(box(30, 4, 20), 1L);
    TopoShape front = edgeBetween(base, {0, 0, 20}, {30, 0, 20});
    TopoShape back = edgeBetween(base, {0, 4, 20}, {30, 4, 20});
    for (double r : {2.005, 2.01, 2.02}) {
        EXPECT_TRUE(exact(dressUp(base, {front, back}, fillet(r)), 2400 - 30 * roundsSection(r, 4, 2)))
            << r;
    }
    for (double r : {4.01, 4.02, 4.04}) {
        EXPECT_TRUE(exact(dressUp(base, {front}, fillet(r)), 2400 - 30 * roundsSection(r, 4, 1)))
            << r;
    }
    // Two chamfers meet in a ridge: d^2 less the overlap (2 d - 4)^2 / 4; one past the top: its
    // triangle less the part beyond the far side, (d - 4)^2 / 2
    for (double d : {2.001, 2.002}) {
        EXPECT_TRUE(exact(
            dressUp(base, {front, back}, chamfer(d)),
            2400 - 30 * (d * d - (2 * d - 4) * (2 * d - 4) / 4)
        )) << d;
    }
    double d = 4.002;
    EXPECT_TRUE(exact(dressUp(base, {front}, chamfer(d)), 2400 - 30 * (d * d - (d - 4) * (d - 4)) / 2));
    TopoShape sliver(box(0.01, 4, 20), 1L);
    TopoShape shortEdge = edgeBetween(sliver, {0, 0, 20}, {0.01, 0, 20});
    EXPECT_TRUE(exact(dressUp(sliver, {shortEdge}, chamfer(4)), 0.8 - 0.01 * 8));
    d = 4.0004;
    EXPECT_TRUE(exact(dressUp(sliver, {shortEdge}, chamfer(d)), 0.8 - 0.01 * (d * d - (d - 4) * (d - 4)) / 2));
}

TEST_F(FilletFallbackTest, refusesBelowTheLimit)
{
    // Where OCCT works the construction isn't needed, and isn't for: forced, it refuses
    TopoShape base(box(30, 4, 20), 1L);
    std::vector<TopoShape> edges {
        edgeBetween(base, {0, 0, 20}, {30, 0, 20}),
        edgeBetween(base, {0, 4, 20}, {30, 4, 20})
    };
    std::string reason;
    EXPECT_TRUE(forced(base, edges, fillet(1.9), &reason).isNull());
    EXPECT_NE(reason.find("not at the limit"), std::string::npos) << reason;
}

TEST_F(FilletFallbackTest, runsOnPastAnEndFaceThatDoesNotCoverTheTool)
{
    // The front top edge at r = 4: its end face at x = 0 reaches down to z = 17 only, and the
    // round's section down to z = 16. The front face runs on over the lower block and the top
    // ends, so the round runs on to the block's far end, x = -5, as Onshape's does (RB139;
    // ops#898 D, Part's RunOnPastEndTest T5): the base less the corner prism over x 0..30 and
    // the section's sliver below z = 17 over the block's 5
    TopoShape base(boxOnALowerBlock(), 1L);
    TopoShape front = edgeBetween(base, {0, 0, 20}, {30, 0, 20});
    const double sliver = 4 - (std::sqrt(15.0) + 16 * std::asin(0.25)) / 2;
    EXPECT_TRUE(exact(dressUp(base, {front}, fillet(4)), 2740 - filletSection(4) * 30 - 5 * sliver));
    // The full round of both top edges ends within the end face
    TopoShape back = edgeBetween(base, {0, 4, 20}, {30, 4, 20});
    EXPECT_TRUE(exact(dressUp(base, {front, back}, fillet(2)), 2740 - 2 * filletSection(2) * 30));
}

TEST_F(FilletFallbackTest, roundsOverANearlyStraightContinuation)
{
    // The front bends by a small angle at x = 30: OCCT's contour runs on along the bent edge,
    // and its maker fails at the limit. Since ops#762 the dress-up builds there as Onshape does
    // (Part's KinkedContourTest): one picked edge runs straight on past a slight corner, and
    // below 0.01 rad (a tangent chain) the round goes on along the bent edge. Either way the
    // part before the bend, x 0..30, is the straight round's section. The construction at the
    // limit, fed OCCT's contour, still refuses it: the dress-up does not take that road
    for (double angle : {0.005, 0.05, 0.1}) {
        TopoShape base(bentFront(angle), 1L);
        TopoShape front = edgeBetween(base, {0, 0, 20}, {30, 0, 20});
        ASSERT_TRUE(occtFilletFails(base, {front}, 4, 4));
        TopoShape result = dressUp(base, {front}, fillet(4));
        ASSERT_TRUE(result.isValid()) << angle;
        EXPECT_EQ(count(result.getShape(), TopAbs_SOLID), 1) << angle;
        EXPECT_LT(volume(result.getShape()), volume(base.getShape())) << angle;
        BRepAlgoAPI_Common straight(result.getShape(), box(30, 4, 20));
        EXPECT_NEAR(volume(straight.Shape()), 30 * (4 * 20 - filletSection(4)), 1e-6) << angle;
        // The reason: the contour, as the hook reads it after Add()
        BRepFilletAPI_MakeFillet maker(base.getShape());
        maker.Add(4, TopoDS::Edge(front.getShape()));
        FF::Request request = fillet(4);
        for (int i = 1; i <= maker.NbContours(); ++i) {
            for (int j = 1; j <= maker.NbEdges(i); ++j) {
                request.contour.push_back(maker.Edge(i, j));
            }
        }
        std::string reason;
        EXPECT_TRUE(forced(base, {front}, request, &reason).isNull()) << angle;
        EXPECT_NE(reason.find("OCCT's contour"), std::string::npos) << reason;
    }
}

TEST_F(FilletFallbackTest, trimsADressUpPastTheRisersFootByTheTread)
{
    // The step's convex edge (riser 4 high) with size 5: the strip on the riser runs 1 past its
    // foot, into the material under the tread. Onshape trims the dress-up by the tread's plane
    // run on under it: the tread grows, the riser is used up, no step is left (Q-LEDGE LD1-LD3,
    // notes/onshape-facts.md; S4 there is this case scaled: r 1 over a wall 0.5 high)
    TopoShape base(step(), 1L);
    TopoShape convex = edgeBetween(base, {0, 10, 14}, {30, 10, 14});
    // The round, centre (y 15, z 9): the material it keeps in y 10..15, z 10..14 is the quarter
    // disc above z = 10; it meets the tread at y = 15 - sqrt(24)
    double kept = 25 * pi / 4 - (std::sqrt(24.0) / 2 + 12.5 * std::asin(0.2));
    // The chamfer, from (15, 14) to (10, 9): its triangle less the part under the tread
    double chamfered = 12.5 - 0.5;
    struct Case
    {
        FF::Request request;
        double volume;
        double treadTo;
    };
    for (const auto& c : {Case {fillet(5), 7200 - (20 - kept) * 30, 15 - std::sqrt(24.0)},
                          Case {chamfer(5), 7200 - chamfered * 30, 11.0}}) {
        TopoShape result = forced(base, {convex}, c.request);
        EXPECT_TRUE(exact(result, c.volume));
        EXPECT_EQ(result.countSubElements("Face"), 8);
        // The tread: one plane face at z = 10, from y = 0 to where the dress-up meets it
        int treads = 0;
        for (const auto& face : result.getSubTopoShapes(TopAbs_FACE)) {
            Bnd_Box box;
            BRepBndLib::Add(face.getShape(), box);
            double xMin, yMin, zMin, xMax, yMax, zMax;
            box.Get(xMin, yMin, zMin, xMax, yMax, zMax);
            if (zMax - zMin < 1e-6 && std::abs(zMin - 10) < 1e-6) {
                ++treads;
                EXPECT_NEAR(yMin, 0.0, 1e-6);
                EXPECT_NEAR(yMax, c.treadTo, 1e-6);
            }
        }
        EXPECT_EQ(treads, 1);
    }
}

/// A closed B-spline through n points about the centre at height z: radius r + w cos(4 t), turned by
/// the angle
TopoDS_Wire wavyLoop(gp_Pnt centre, double r, double w, double turn)
{
    const int n = 16;
    Handle(TColgp_HArray1OfPnt) points = new TColgp_HArray1OfPnt(1, n);
    for (int i = 0; i < n; ++i) {
        double t = 2 * pi * i / n + turn;
        double rho = r + w * std::cos(4 * t);
        points->SetValue(i + 1, centre.Translated(gp_Vec(rho * std::cos(t), rho * std::sin(t), 0)));
    }
    GeomAPI_Interpolate curve(points, Standard_True, 1e-9);
    curve.Perform();
    return BRepBuilderAPI_MakeWire(BRepBuilderAPI_MakeEdge(curve.Curve()).Edge()).Wire();
}

/// Case Base #108's class, designed: a channel 2 deep (x < 10) beside a block 30 x 30 x 10, and a
/// finger notch, the cylinder r 4 about (10, 0) cut down to the channel's floor (z 8): its rim is a
/// half circle from (10, -4) to (10, 4), split at the cylinder's seam (14, 0). With freeForm, a
/// boss lofted between two wavy B-spline loops stands on the top, away from the notch: its side is
/// a B-spline surface, which OCCT's default volume integration doesn't get exactly
TopoDS_Shape fingerNotch(bool freeForm)
{
    TopoDS_Shape shape = BRepAlgoAPI_Cut(
        BRepPrimAPI_MakeBox(gp_Pnt(0, -15, 0), 30, 30, 10).Shape(),
        BRepPrimAPI_MakeBox(gp_Pnt(-1, -16, 8), 11, 32, 3).Shape()
    ).Shape();
    gp_Ax2 axis(gp_Pnt(10, 0, 8), gp::DZ(), gp::DX());
    shape = BRepAlgoAPI_Cut(shape, BRepPrimAPI_MakeCylinder(axis, 4, 3).Shape()).Shape();
    if (freeForm) {
        BRepOffsetAPI_ThruSections loft(Standard_True, Standard_False);
        loft.AddWire(wavyLoop(gp_Pnt(22, 6, 10), 4, 1.2, 0));
        loft.AddWire(wavyLoop(gp_Pnt(22, 6, 25), 2.5, 1.0, pi / 8));
        loft.Build();
        shape = BRepAlgoAPI_Fuse(shape, loft.Shape()).Shape();
    }
    ShapeUpgrade_UnifySameDomain unify(shape, Standard_False, Standard_True, Standard_False);
    unify.Build();
    return unify.Shape();
}

/// fingerNotch's block, channel and notch, on a block 2200 x 2200 x 10 with a boss of about 2e9 mm3
/// lofted between wavy B-spline loops (r 900 at z 10, r 600 at z 1010) at (1100, 0), clear of the notch
TopoDS_Shape fingerNotchOnALargeBody()
{
    TopoDS_Shape shape = BRepAlgoAPI_Cut(
        BRepPrimAPI_MakeBox(gp_Pnt(0, -1100, 0), 2200, 2200, 10).Shape(),
        BRepPrimAPI_MakeBox(gp_Pnt(-1, -1101, 8), 11, 2202, 3).Shape()
    ).Shape();
    gp_Ax2 axis(gp_Pnt(10, 0, 8), gp::DZ(), gp::DX());
    shape = BRepAlgoAPI_Cut(shape, BRepPrimAPI_MakeCylinder(axis, 4, 3).Shape()).Shape();
    BRepOffsetAPI_ThruSections loft(Standard_True, Standard_False);
    loft.AddWire(wavyLoop(gp_Pnt(1100, 0, 10), 900, 150, 0));
    loft.AddWire(wavyLoop(gp_Pnt(1100, 0, 1010), 600, 100, pi / 8));
    loft.Build();
    shape = BRepAlgoAPI_Fuse(shape, loft.Shape()).Shape();
    ShapeUpgrade_UnifySameDomain unify(shape, Standard_False, Standard_True, Standard_False);
    unify.Build();
    return unify.Shape();
}

TEST_F(FilletFallbackTest, chamfersASeamSplitRimBesideALargeFreeFormBody)
{
    // Case Base #108 on Onshape's own input: the body (191 000 mm3, free-form faces) measured the
    // cut 29.32171848 for 29.32153143 even adaptively, about 1e-9 of the body against a bound of
    // 1e-6 of the cut. Measured over the faces the stage changed, the change doesn't depend on the
    // body. The reference here is the removed piece measured alone, for the same reason
    TopoShape base(fingerNotchOnALargeBody(), 1L);
    auto rim = edgesWhere(base, atHeight(10), true);
    ASSERT_EQ(rim.size(), 2U);
    double whole = Part::MassProperties::volume(base.getShape(), true);
    std::string reason;
    TopoShape result = forced(base, rim, chamfer(2), &reason);
    ASSERT_FALSE(result.isNull()) << reason << " (body " << whole << ")";
    EXPECT_TRUE(BRepCheck_Analyzer(result.getShape()).IsValid());
    TopoDS_Shape removed = BRepAlgoAPI_Cut(base.getShape(), result.getShape()).Shape();
    double expected = pi * (4 + 2.0 / 3) * 2;
    EXPECT_NEAR(Part::MassProperties::volume(removed, true), expected, 1e-6 * expected);
}

/// Case Base #76, designed: a block x 0..30, |y| <= 15, z 0..20; a tunnel r 5 along x about
/// (y 0, z 10); a slot |y| <= 5 above the tunnel's axis (z 10..20) from x 15 on. The rim is the
/// tunnel's upper half circle on the slot's end wall x = 15, from (15, 5, 10) over (15, 0, 15) to
/// (15, -5, 10). At each end the slot's wall is tangent to the tunnel, and the wall's edge on the
/// end wall leaves the vertex upward as the arc does: a cusp. seam: the direction of the tunnel
/// cylinder's seam from its axis (+y puts it on the cusp at y 5, as in Case Base)
TopoDS_Shape cuspedSlot(const gp_Dir& seam)
{
    gp_Ax2 axis(gp_Pnt(-1, 0, 10), gp::DX(), seam);
    TopoDS_Shape shape = BRepAlgoAPI_Cut(
        BRepPrimAPI_MakeBox(gp_Pnt(0, -15, 0), 30, 30, 20).Shape(),
        BRepPrimAPI_MakeCylinder(axis, 5, 32).Shape()
    ).Shape();
    return BRepAlgoAPI_Cut(shape, BRepPrimAPI_MakeBox(gp_Pnt(15, -5, 10), 16, 10, 11).Shape())
        .Shape();
}

std::vector<TopoShape> cuspedRim(const TopoShape& base)
{
    return edgesWhere(
        base,
        [](const gp_Pnt& p) { return std::abs(p.X() - 15) < 1e-7 && p.Z() > 10 - 1e-7; },
        true
    );
}

/// The volume of the triangle (a on the top, b down the bore) swept round the half circle r about
/// its axis and cut by the planes y = +-r: the integral over rho in [r, r + a] of
/// 2 rho asin(r / rho) b (r + a - rho) / a
double cuspedChamferVolume(double r, double a, double b)
{
    auto s = [r](double rho) { return std::sqrt(rho * rho - r * r); };
    auto f1 = [&](double rho) { return rho * rho / 2 * std::asin(r / rho) + r / 2 * s(rho); };
    auto f2 = [&](double rho) {
        return rho * rho * rho / 3 * std::asin(r / rho)
            + r / 6 * (rho * s(rho) + r * r * std::log(rho + s(rho)));
    };
    auto g = [&](double rho) { return 2 * (r + a) * f1(rho) - 2 * f2(rho); };
    return b / a * (g(r + a) - g(r));
}

TEST_F(FilletFallbackTest, chamfersARimEndingInCuspsAsOnshape)
{
    // Case Base #76 (oracle 17, Q-CUSP, facts CU1-CU5): Onshape chamfers the half circle and ends
    // the chamfer face on the slot's wall planes y = +-5, adding one face. OCCT leaves a face of zero
    // width; the construction refused "an end face parallel to the edge", or "a vertex where 4 edges
    // meet" with the tunnel's seam on the cusp (as in Case Base). Removed: the triangle swept round
    // the half circle and cut by the wall planes, in closed form (Onshape's volumes are within 2.4e-4
    // of it, OCCT's own on a rib bounding the same region within 1e-6)
    struct Case
    {
        double wall, tunnel, removed;
    };
    const Case cases[] = {
        {1, 3, cuspedChamferVolume(5, 1, 3)},  // C1: 19.826838
        {1, 1, cuspedChamferVolume(5, 1, 1)},  // C3: 6.608946
        {3, 1, cuspedChamferVolume(5, 3, 1)},  // C4: 18.290831
    };
    // The seam below the rim, on its top (the rim in two pieces), and on the cusp
    for (const gp_Dir& seam : {gp_Dir(0, 0, -1), gp_Dir(0, 0, 1), gp_Dir(0, 1, 0)}) {
        TopoShape base(cuspedSlot(seam), 1L);
        auto rim = cuspedRim(base);
        ASSERT_FALSE(rim.empty());
        auto face = base.findAncestorShape(rim[0].getShape(), TopAbs_FACE);
        bool onWall = BRepAdaptor_Surface(TopoDS::Face(face)).GetType() == GeomAbs_Plane;
        int faces = base.countSubShapes(TopAbs_FACE);
        for (const auto& c : cases) {
            auto request = onWall ? chamfer(c.wall, c.tunnel, ChamferType::twoDistances)
                                  : chamfer(c.tunnel, c.wall, ChamferType::twoDistances);
            if (c.wall == c.tunnel) {
                request = chamfer(c.wall);
            }
            TopoShape result = dressUp(base, rim, request);
            ASSERT_FALSE(result.isNull()) << seam.Z() << " " << c.wall << "/" << c.tunnel;
            EXPECT_TRUE(BRepCheck_Analyzer(result.getShape()).IsValid());
            EXPECT_NEAR(
                volume(base.getShape()) - volume(result.getShape()),
                c.removed,
                1e-6 * c.removed
            ) << seam.Z() << " " << c.wall << "/" << c.tunnel;
            // One chamfer face per piece of the rim
            EXPECT_EQ(result.countSubShapes(TopAbs_FACE), faces + static_cast<int>(rim.size()))
                << seam.Z() << " " << c.wall << "/" << c.tunnel;
        }
    }
}

TEST_F(FilletFallbackTest, chamfersASeamSplitRimBesideAFreeFormFace)
{
    // Case Base #108: the chamfer 2 of the notch's rim (both pieces), down to the floor: the
    // triangle 2 x 2 revolved half way at the centroid radius 4 + 2 / 3. The construction measured
    // its stages by OCCT's default integration, whose error on a free-form face moves with the
    // shape integrated (the point it integrates about is the shape's): the boss's side, which the
    // cut leaves alone, then made the cut measure short. On the replica: 2.45e-4, eight times the
    // bound (ops#640). The volumes here are adaptive: the default can't be the test's reference
    for (bool freeForm : {false, true}) {
        TopoShape base(fingerNotch(freeForm), 1L);
        auto rim = edgesWhere(base, atHeight(10), true);
        ASSERT_EQ(rim.size(), 2U) << freeForm;
        GProp_GProps before;
        BRepGProp::VolumeProperties(base.getShape(), before);
        double defaultError = before.Mass() - Part::MassProperties::volume(base.getShape(), true);
        std::string reason;
        TopoShape result = forced(base, rim, chamfer(2), &reason);
        ASSERT_FALSE(result.isNull()) << freeForm << ": " << reason << " (default error "
                                      << defaultError << ")";
        EXPECT_TRUE(BRepCheck_Analyzer(result.getShape()).IsValid());
        EXPECT_NEAR(
            Part::MassProperties::volume(base.getShape(), true)
                - Part::MassProperties::volume(result.getShape(), true),
            pi * (4 + 2.0 / 3) * 2,
            1e-6 * pi * (4 + 2.0 / 3) * 2
        ) << freeForm << " (default error " << defaultError << ")";
    }
}

TEST_F(FilletFallbackTest, refusesATrimByAFinInFrontOfTheWall)
{
    // Review r1's case: a step (top z 10 over y 4..10, wall y 4 down to the ledge z 9.037) with a
    // fin 0.5 thick standing on the ledge 0.02 in front of the wall, its top 0.5 above the ledge.
    // The top's edge dressed up 1.0 runs past the wall's foot: the fin's section, closer to the
    // wall than both offsets, would have trimmed the dress-up at the fin's top. Refused
    const double h = 0.963;
    TopoDS_Shape shape = BRepAlgoAPI_Cut(
        BRepPrimAPI_MakeBox(gp_Pnt(0, 0, 0), 20, 10, 10).Shape(),
        BRepPrimAPI_MakeBox(gp_Pnt(-1, -1, 10 - h), 22, 5, h + 1).Shape()
    ).Shape();
    shape = BRepAlgoAPI_Fuse(shape, BRepPrimAPI_MakeBox(gp_Pnt(0, 3.48, 10 - h), 20, 0.5, 0.5).Shape())
                .Shape();
    ShapeUpgrade_UnifySameDomain unify(shape, Standard_False, Standard_True, Standard_False);
    unify.Build();
    TopoShape base(unify.Shape(), 1L);
    TopoShape top = edgeBetween(base, {0, 4, 10}, {20, 4, 10});
    for (const auto& request : {chamfer(1), fillet(1)}) {
        std::string reason;
        EXPECT_TRUE(forced(base, {top}, request, &reason).isNull());
        EXPECT_NE(reason.find("not the wall"), std::string::npos) << reason;
    }
}

TEST_F(FilletFallbackTest, refusesATrimByAFinInAnotherLedgesPlane)
{
    // Review r2's case: a front ledge (riser y 4, floor z 9.037) and a back ledge (riser y 16,
    // floor z 9.537), both top edges dressed up 1.0 in one feature, and a fin 0.02 in front of the
    // front riser whose top lies in the back ledge's plane. The front riser's own wall is its
    // floor at 9.037: the fin's top isn't, so the trim is refused (it was taken for the back wall)
    TopoDS_Shape shape = BRepAlgoAPI_Cut(
        BRepPrimAPI_MakeBox(gp_Pnt(0, 0, 0), 20, 20, 10).Shape(),
        BRepPrimAPI_MakeBox(gp_Pnt(-1, -1, 9.037), 22, 5, 2).Shape()
    ).Shape();
    shape = BRepAlgoAPI_Cut(shape, BRepPrimAPI_MakeBox(gp_Pnt(-1, 16, 9.537), 22, 5, 2).Shape())
                .Shape();
    shape = BRepAlgoAPI_Fuse(shape, BRepPrimAPI_MakeBox(gp_Pnt(0, 3.48, 9.037), 20, 0.5, 0.5).Shape())
                .Shape();
    ShapeUpgrade_UnifySameDomain unify(shape, Standard_False, Standard_True, Standard_False);
    unify.Build();
    TopoShape base(unify.Shape(), 1L);
    TopoShape front = edgeBetween(base, {0, 4, 10}, {20, 4, 10});
    TopoShape back = edgeBetween(base, {0, 16, 10}, {20, 16, 10});
    for (const auto& request : {chamfer(1), fillet(1)}) {
        std::string reason;
        EXPECT_TRUE(forced(base, {front, back}, request, &reason).isNull());
        EXPECT_NE(reason.find("not the wall"), std::string::npos) << reason;
    }
}

TEST_F(FilletFallbackTest, trimsARiserOverTwoLedgeHeightsByEachLedge)
{
    // Review r2's T2 without its fin: one riser (y 4) whose foot meets the ledge at z 9.037 for
    // x 0..10 and at z 9.537 for x 10..20. The strip runs into walls on two planes; each part of
    // the tool is trimmed by the ledge behind it. Closed forms: the base 2000 - 40 (0.963 + 0.463)
    // less, per 10 of length, the section above its ledge (chamfer 1/2 - d^2/2, fillet
    // (1 - pi/4) - (d - (d sqrt(1 - d^2) + asin d) / 2)), d = 0.037 and 0.537 past the foot
    TopoDS_Shape shape = BRepAlgoAPI_Cut(
        BRepPrimAPI_MakeBox(gp_Pnt(0, 0, 0), 20, 10, 10).Shape(),
        BRepPrimAPI_MakeBox(gp_Pnt(-1, -1, 9.037), 11, 5, 2).Shape()
    ).Shape();
    shape = BRepAlgoAPI_Cut(shape, BRepPrimAPI_MakeBox(gp_Pnt(10, -1, 9.537), 11, 5, 2).Shape())
                .Shape();
    ShapeUpgrade_UnifySameDomain unify(shape, Standard_False, Standard_True, Standard_False);
    unify.Build();
    TopoShape base(unify.Shape(), 1L);
    // The top edge is split where the two ledges meet (x 10): both halves are dressed up
    TopoShape left = edgeBetween(base, {0, 4, 10}, {10, 4, 10});
    TopoShape right = edgeBetween(base, {10, 4, 10}, {20, 4, 10});
    const double baseVolume = 2000 - 40 * (0.963 + 0.463);
    auto filletPast = [](double d) {
        return d - (d * std::sqrt(1 - d * d) + std::asin(d)) / 2;
    };
    const double chamfered = baseVolume - 10 * (0.5 - 0.037 * 0.037 / 2)
        - 10 * (0.5 - 0.537 * 0.537 / 2);
    const double rounded = baseVolume - 10 * ((1 - M_PI / 4) - filletPast(0.037))
        - 10 * ((1 - M_PI / 4) - filletPast(0.537));
    std::string reason;
    TopoShape result = forced(base, {left, right}, chamfer(1), &reason);
    EXPECT_TRUE(exact(result, chamfered)) << reason;
    EXPECT_EQ(count(result.getShape(), TopAbs_FACE), 11);
    result = forced(base, {left, right}, fillet(1), &reason);
    EXPECT_TRUE(exact(result, rounded)) << reason;
    EXPECT_EQ(count(result.getShape(), TopAbs_FACE), 11);
}

TEST_F(FilletFallbackTest, trimsADressUpPastAConcaveEdgeIntoASlopedWallByItsPlane)
{
    // The same strip past the riser's foot, but the tread slopes (z = 11 - y / 10): its plane isn't
    // square to the riser, so the trim isn't the base's section swept back. The dress-up is trimmed
    // by the tread's own plane run on behind the riser (Case Base #105's rule; it was refused): the
    // tread grows, F stays 8. In the section (u = y - 10, z) the chamfer 5 loses its part under the
    // tread's line, the triangle (0, 9), (0, 10), (u, 10 - u / 10) with u = 1 / 1.1. The round 5
    // (its arc about (5, 9)) meets the line at u = 0.2 / 2.02: under the line up to there, then
    // under the arc
    TopoShape base(profileAlongX({{0, 0}, {20, 0}, {20, 14}, {10, 14}, {10, 10}, {0, 11}}, 30),
                   1L);
    const double baseVolume = 30 * 245.0;
    std::string reason;
    TopoShape convex = edgeBetween(base, {0, 10, 14}, {30, 10, 14});
    TopoShape result = forced(base, {convex}, chamfer(5), &reason);
    EXPECT_TRUE(exact(result, baseVolume - 30 * (12.5 - 0.5 / 1.1))) << reason;
    EXPECT_EQ(count(result.getShape(), TopAbs_FACE), 8);
    const double u = 0.2 / 2.02;
    const double w = 5 - u;
    const double underArc = 5 * w - (w / 2 * std::sqrt(25 - w * w) + 12.5 * std::asin(w / 5));
    result = forced(base, {convex}, fillet(5), &reason);
    EXPECT_TRUE(exact(result, baseVolume - 30 * (4 * u + 0.05 * u * u + underArc))) << reason;
    EXPECT_EQ(count(result.getShape(), TopAbs_FACE), 8);
}

TEST_F(FilletFallbackTest, refusesATangentChainOntoUnselectedEdges)
{
    TopoShape base(stadium(), 1L);
    std::string reason;
    TopoShape side = edgeBetween(base, {0, 0, 3}, {20, 0, 3});
    EXPECT_TRUE(forced(base, {side}, fillet(2), &reason).isNull());
    EXPECT_NE(reason.find("tangent chain"), std::string::npos) << reason;
}

TEST_F(FilletFallbackTest, refusesAConeFace)
{
    TopoShape base(BRepPrimAPI_MakeCone(5, 3, 10).Shape(), 1L);
    std::string reason;
    auto edges = edgesWhere(base, atHeight(10), true);
    ASSERT_EQ(edges.size(), 1U);
    EXPECT_TRUE(forced(base, edges, fillet(1), &reason).isNull());
    EXPECT_FALSE(reason.empty());
}

// A plan angle other than 90 degrees at the unequal corners (PR 285 verification, F1): the two
// strips overlap in a parallelogram of area w_a w_b / sin(phi), and the tools' common volume
// carries the same factor.

namespace
{

/// A slab t thick over a convex footprint (counterclockwise), its wall i (from foot[i] to
/// foot[i + 1]) leaning in from its bottom edge by lean[i] degrees (out if negative)
TopoDS_Shape leaningSlab(const std::vector<gp_XY>& foot, double t, const std::vector<double>& lean)
{
    double xmin = foot[0].X();
    double xmax = xmin;
    double ymin = foot[0].Y();
    double ymax = ymin;
    for (const auto& p : foot) {
        xmin = std::min(xmin, p.X());
        xmax = std::max(xmax, p.X());
        ymin = std::min(ymin, p.Y());
        ymax = std::max(ymax, p.Y());
    }
    double margin = 3 * t + 10;
    TopoDS_Shape shape = box(
        xmax - xmin + 2 * margin,
        ymax - ymin + 2 * margin,
        t,
        gp_Pnt(xmin - margin, ymin - margin, 0)
    );
    for (size_t i = 0; i < foot.size(); ++i) {
        gp_XY along = (foot[(i + 1) % foot.size()] - foot[i]).Normalized();
        double beta = lean[i] * pi / 180;
        gp_Dir normal(along.Y() * std::cos(beta), -along.X() * std::cos(beta), std::sin(beta));
        gp_Pnt at(foot[i].X(), foot[i].Y(), 0);
        shape = BRepAlgoAPI_Cut(shape, beyondPlane(at, normal, 100)).Shape();
    }
    return shape;
}

/// The part of the convex polygon where normal . p <= c
std::vector<gp_XY> clipped(const std::vector<gp_XY>& polygon, const gp_XY& normal, double c)
{
    std::vector<gp_XY> result;
    for (size_t i = 0; i < polygon.size(); ++i) {
        const gp_XY& p = polygon[i];
        const gp_XY& q = polygon[(i + 1) % polygon.size()];
        double fp = normal.Dot(p) - c;
        double fq = normal.Dot(q) - c;
        if (fp <= 0) {
            result.push_back(p);
        }
        if ((fp < 0 && fq > 0) || (fq < 0 && fp > 0)) {
            result.push_back(p + (q - p) * (fp / (fp - fq)));
        }
    }
    return result;
}

double polygonArea(const std::vector<gp_XY>& polygon)
{
    double twice = 0.0;
    for (size_t i = 0; i < polygon.size(); ++i) {
        twice += polygon[i].Crossed(polygon[(i + 1) % polygon.size()]);
    }
    return std::abs(twice) / 2;
}

/** What a dress-up of all the top edges of leaningSlab() removes, by slices parallel to the top
 * at the depth z (plateTopRemoved() for any convex footprint; the verification's polygon slice
 * integral). A slice is the top polygon with each side z cot(alpha) further in, and it loses a
 * band w(z) along each side; the slices come from clipping a large square by the sides' lines.
 * Pure plane geometry: nothing of the construction's tools, overlaps or plan angles.
 */
double slabTopRemoved(
    bool isFillet,
    const std::vector<gp_XY>& foot,
    double t,
    const std::vector<double>& lean,
    double size
)
{
    struct Wall
    {
        gp_XY normal;  // outward, in the plane
        double top;    // normal . p of the top's side
        double beta;   // the lean
        double alpha;  // the dihedral angle at the top edge
    };
    std::vector<Wall> walls;
    for (size_t i = 0; i < foot.size(); ++i) {
        gp_XY along = (foot[(i + 1) % foot.size()] - foot[i]).Normalized();
        gp_XY normal(along.Y(), -along.X());
        double beta = lean[i] * pi / 180;
        walls.push_back({normal, normal.Dot(foot[i]) - t * std::tan(beta), beta, pi / 2 + beta});
    }
    auto sliceArea = [&](double z, const std::vector<double>& width) {
        std::vector<gp_XY> polygon {{-1e4, -1e4}, {1e4, -1e4}, {1e4, 1e4}, {-1e4, 1e4}};
        for (size_t i = 0; i < walls.size() && !polygon.empty(); ++i) {
            double c = walls[i].top + z * std::tan(walls[i].beta) - width[i];
            polygon = clipped(polygon, walls[i].normal, c);
        }
        return polygonArea(polygon);
    };
    std::vector<double> none(walls.size(), 0.0);
    std::vector<double> ends {0.0};
    double last = 0.0;
    std::function<double(double)> slice;
    if (isFillet) {
        last = std::acos(std::max(-1.0, 1 - t / size));
        for (const auto& wall : walls) {
            ends.push_back(std::clamp(pi - wall.alpha, 0.0, last));
        }
        slice = [&](double theta) {
            double z = size * (1 - std::cos(theta));
            std::vector<double> width;
            for (const auto& wall : walls) {
                width.push_back(
                    theta <= pi - wall.alpha ? size / std::tan(wall.alpha / 2)
                            - size * std::sin(theta) - z / std::tan(wall.alpha)
                                             : 0.0
                );
            }
            return (sliceArea(z, none) - sliceArea(z, width)) * size * std::sin(theta);
        };
    }
    else {
        last = t;
        for (const auto& wall : walls) {
            ends.push_back(std::min(size * std::sin(wall.alpha), t));
        }
        slice = [&](double z) {
            std::vector<double> width;
            for (const auto& wall : walls) {
                width.push_back(
                    z <= size * std::sin(wall.alpha) ? size - z / std::sin(wall.alpha) : 0.0
                );
            }
            return sliceArea(z, none) - sliceArea(z, width);
        };
    }
    ends.push_back(last);
    std::sort(ends.begin(), ends.end());
    // The slice area has kinks where a slice's polygon changes its corners: many short pieces
    constexpr int pieces = 200;
    double total = 0.0;
    for (size_t i = 0; i + 1 < ends.size(); ++i) {
        double step = (ends[i + 1] - ends[i]) / pieces;
        for (int k = 0; step > 0 && k < pieces; ++k) {
            total += gaussLegendre(slice, ends[i] + k * step, ends[i] + (k + 1) * step, 16);
        }
    }
    return total;
}

/// The limits where the thinnest wall vanishes: r = t / (1 + cos alpha), d = t / sin alpha
double filletLimit(double t, const std::vector<double>& lean)
{
    double limit = std::numeric_limits<double>::max();
    for (double degrees : lean) {
        limit = std::min(limit, t / (1 + std::cos(pi / 2 + degrees * pi / 180)));
    }
    return limit;
}

double chamferLimit(double t, const std::vector<double>& lean)
{
    double limit = std::numeric_limits<double>::max();
    for (double degrees : lean) {
        limit = std::min(limit, t / std::sin(pi / 2 + degrees * pi / 180));
    }
    return limit;
}

}  // namespace

TEST_F(FilletFallbackTest, unequalCornersAtOtherPlanAngles)
{
    // The 60 degree parallelogram 30 x 15 (walls leaning 0, 20 out, 25 in, 0), and the triangle
    // with corners of 60, 80 and 40 degrees on a 40 mm side (walls leaning 20 out, 10 in, 30 in),
    // 4 thick: all top edges at the limit, where the wall leaning out vanishes, against the slice
    // integral; and the forced construction equal to OCCT below it
    double c60 = std::cos(pi / 3);
    double s60 = std::sin(pi / 3);
    double side = 40 * std::sin(2 * pi / 9) / std::sin(4 * pi / 9);
    std::vector<std::pair<std::vector<gp_XY>, std::vector<double>>> slabs {
        {{{0, 0}, {30, 0}, {30 + 15 * c60, 15 * s60}, {15 * c60, 15 * s60}}, {0, -20, 25, 0}},
        {{{0, 0}, {40, 0}, {side * c60, side * s60}}, {-20, 10, 30}}
    };
    for (const auto& [foot, lean] : slabs) {
        TopoShape slab(leaningSlab(foot, 4, lean), 1L);
        auto top = edgesWhere(slab, atHeight(4));
        ASSERT_EQ(top.size(), foot.size());
        double plate = volume(slab.getShape());
        double r = filletLimit(4, lean);
        double d = chamferLimit(4, lean);
        ASSERT_TRUE(occtFails(slab, top, fillet(r))) << foot.size();
        EXPECT_TRUE(exact(dressUp(slab, top, fillet(r)), plate - slabTopRemoved(true, foot, 4, lean, r)))
            << foot.size();
        ASSERT_TRUE(occtFails(slab, top, chamfer(d))) << foot.size();
        EXPECT_TRUE(
            exact(dressUp(slab, top, chamfer(d)), plate - slabTopRemoved(false, foot, 4, lean, d))
        ) << foot.size();
        EXPECT_TRUE(sameAsOcct(slab, top, fillet(0.9 * r))) << foot.size();
        EXPECT_TRUE(sameAsOcct(slab, top, chamfer(0.9 * d))) << foot.size();
    }
}

// A face of zero width in OCCT's result (ops#298): OCCT succeeds where the dress-up consumes a
// face whole if the face shrinks to a line that the dress-up doesn't run along (the stadium's
// top), and keeps the face with area 0. Near the limit it leaves slivers narrower than their own
// tolerance. makeElementFillet / makeElementChamfer send both to the exact construction.

namespace
{

/// OCCT's fillet as makeElementFillet builds it (start and end radius), without the exact
/// construction
TopoDS_Shape occtFillet(const TopoShape& base, const std::vector<TopoShape>& edges, double r)
{
    BRepFilletAPI_MakeFillet maker(base.getShape());
    for (const auto& e : edges) {
        maker.Add(r, r, TopoDS::Edge(e.getShape()));
    }
    maker.Build();
    return maker.IsDone() ? maker.Shape() : TopoDS_Shape();
}

double faceArea(const TopoDS_Shape& face)
{
    GProp_GProps props;
    BRepGProp::SurfaceProperties(face, props);
    return props.Mass();
}

/// stadium() as a box fused with two cylinders, unified: the half circle at x = 20 is split in
/// two at its cylinder's seam (22, 2), a vertex of two edges on two faces
TopoDS_Shape fusedStadium()
{
    // As Python's box.fuse([cylinder, cylinder]).removeSplitter()
    TopoShape fused;
    fused.makeElementBoolean(
        OpCodes::Fuse,
        {TopoShape(box(20, 4, 3)),
         TopoShape(BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(0, 2, 0), gp::DZ()), 2, 3).Shape()),
         TopoShape(BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(20, 2, 0), gp::DZ()), 2, 3).Shape())}
    );
    return fused.removeSplitter();
}

}  // namespace

TEST_F(FilletFallbackTest, materialInFindsWhatACutLeftInARegion)
{
    // ops#669: the check that a cut removed the lens two tools share, by points, not by volumes
    const TopoDS_Shape block = box(10, 10, 10);
    const TopoDS_Shape region = box(2, 3, 4, gp_Pnt(4, 3, 2));
    EXPECT_FALSE(FF::materialIn(BRepAlgoAPI_Cut(block, region).Shape(), region));
    auto left = FF::materialIn(block, region);
    ASSERT_TRUE(left);
    EXPECT_GT(left->X(), 4);
    EXPECT_LT(left->X(), 6);
    EXPECT_GT(left->Z(), 2);
    EXPECT_LT(left->Z(), 6);
    // Half of it removed: the point is in the half left
    const TopoDS_Shape half = BRepAlgoAPI_Cut(block, box(2, 3, 2, gp_Pnt(4, 3, 4))).Shape();
    left = FF::materialIn(half, region);
    ASSERT_TRUE(left);
    EXPECT_LT(left->Z(), 4);
    // A lens 1e-3 thin is found; one thinner than 20 tolerances (1e-7) is not looked into
    const TopoDS_Shape sheet = box(6, 6, 1e-3, gp_Pnt(2, 2, 5));
    EXPECT_TRUE(FF::materialIn(block, sheet));
    EXPECT_FALSE(FF::materialIn(BRepAlgoAPI_Cut(block, sheet).Shape(), sheet));
    EXPECT_FALSE(FF::materialIn(block, box(6, 6, 1e-6, gp_Pnt(2, 2, 5))));
}

TEST_F(FilletFallbackTest, outsideRoundDropsTheSolidsOfACutThatHoldTheRound)
{
    // ops#1254: what a round removes is the piece cut by its round, and never lies inside the
    // round. A 10 mm cube with one edge rounded r 2: the cut is one solid of 10 (4 - pi), kept
    const TopoDS_Shape piece = box(10, 10, 10);
    BRepFilletAPI_MakeFillet maker(piece);
    TopTools_IndexedMapOfShape edges;
    TopExp::MapShapes(piece, TopAbs_EDGE, edges);
    for (int i = 1; i <= edges.Extent(); ++i) {
        BRepAdaptor_Curve curve(TopoDS::Edge(edges(i)));
        const gp_Pnt mid = curve.Value((curve.FirstParameter() + curve.LastParameter()) / 2);
        if (mid.Distance(gp_Pnt(10, 10, 5)) < 1e-9) {
            maker.Add(2, TopoDS::Edge(edges(i)));
        }
    }
    maker.Build();
    ASSERT_TRUE(maker.IsDone());
    const TopoDS_Shape round = maker.Shape();
    const TopoDS_Shape tool = BRepAlgoAPI_Cut(piece, round).Shape();
    const double removes = 10 * (4 - std::numbers::pi);
    ASSERT_NEAR(MassProperties::volume(tool), removes, 1e-6);
    int dropped = -1;
    TopoDS_Shape kept = FF::outsideRound(tool, round, &dropped);
    EXPECT_EQ(dropped, 0);
    EXPECT_NEAR(MassProperties::volume(kept), removes, 1e-6);
    // The misclassified cut: the tool and a second solid inside the round (most of the piece, a
    // small block, a sheet 1e-3 thin); it goes, and what is kept is the tool alone
    BRep_Builder builder;
    for (const TopoDS_Shape& extra :
         {box(8, 8, 10), box(2, 2, 2, gp_Pnt(4, 4, 4)), box(6, 6, 1e-3, gp_Pnt(2, 2, 5))}) {
        TopoDS_Compound both;
        builder.MakeCompound(both);
        for (TopExp_Explorer it(tool, TopAbs_SOLID); it.More(); it.Next()) {
            builder.Add(both, it.Current());
        }
        builder.Add(both, extra);
        kept = FF::outsideRound(both, round, &dropped);
        EXPECT_EQ(dropped, 1);
        EXPECT_NEAR(MassProperties::volume(kept), removes, 1e-6);
    }
    // A solid beside the round, outside it, is kept (the round removes it or not, the balance
    // decides): a box past the cube's far side
    TopoDS_Compound beside;
    builder.MakeCompound(beside);
    builder.Add(beside, tool);
    builder.Add(beside, box(1, 1, 1, gp_Pnt(11, 0, 0)));
    kept = FF::outsideRound(beside, round, &dropped);
    EXPECT_EQ(dropped, 0);
    EXPECT_NEAR(MassProperties::volume(kept), removes + 1, 1e-6);
    // A sheet inside the round thinner than materialIn() looks into (1e-6, under 20 tolerances)
    // is kept: the balance decides then. Without a count asked for, the same solids are kept
    TopoDS_Compound thin;
    builder.MakeCompound(thin);
    builder.Add(thin, tool);
    builder.Add(thin, box(6, 6, 1e-6, gp_Pnt(2, 2, 5)));
    kept = FF::outsideRound(thin, round, &dropped);
    EXPECT_EQ(dropped, 0);
    EXPECT_EQ(countSolidsOf(kept), 2);
    kept = FF::outsideRound(beside, round);
    EXPECT_NEAR(MassProperties::volume(kept), removes + 1, 1e-6);
}

TEST_F(FilletFallbackTest, outsideRoundOfSeveralToolsDropsASolidInsideAnyOfThem)
{
    // ops#1254 (FGH): the cut of a base by two tools that keeps one tool's region as a solid of
    // its own. Base 20 x 10 x 10 less two 2 mm cubes at its far corners: the cut result and, as
    // a misread cut keeps it, the second cube's region beside it
    const TopoDS_Shape toolA = box(2, 2, 2, gp_Pnt(0, 0, 8));
    const TopoDS_Shape toolB = box(2, 2, 2, gp_Pnt(18, 0, 8));
    BRep_Builder builder;
    TopoDS_Compound tools;
    builder.MakeCompound(tools);
    builder.Add(tools, toolA);
    builder.Add(tools, toolB);
    const TopoDS_Shape cut = BRepAlgoAPI_Cut(box(20, 10, 10), tools).Shape();
    ASSERT_EQ(countSolidsOf(cut), 1);
    const double kept = 2000 - 16;
    ASSERT_NEAR(MassProperties::volume(cut), kept, 1e-6);
    TopoDS_Compound result;
    builder.MakeCompound(result);
    for (TopExp_Explorer it(cut, TopAbs_SOLID); it.More(); it.Next()) {
        builder.Add(result, it.Current());
    }
    builder.Add(result, box(2, 2, 2, gp_Pnt(18, 0, 8)));
    int dropped = -1;
    TopoDS_Shape rest = FF::outsideRound(result, tools, &dropped);
    EXPECT_EQ(dropped, 1);
    EXPECT_EQ(countSolidsOf(rest), 1);
    EXPECT_NEAR(MassProperties::volume(rest), kept, 1e-6);
    // Inside the first tool just the same; and the cut result alone loses nothing
    TopoDS_Compound other;
    builder.MakeCompound(other);
    builder.Add(other, cut);
    builder.Add(other, box(1, 1, 1, gp_Pnt(0.5, 0.5, 8.5)));
    rest = FF::outsideRound(other, tools, &dropped);
    EXPECT_EQ(dropped, 1);
    EXPECT_NEAR(MassProperties::volume(rest), kept, 1e-6);
    rest = FF::outsideRound(cut, tools, &dropped);
    EXPECT_EQ(dropped, 0);
    EXPECT_NEAR(MassProperties::volume(rest), kept, 1e-6);
}

TEST_F(FilletFallbackTest, retriedCutTakesTheFirstFuzzyValueThatGivesOneAcceptedSolid)
{
    // ops#1254 (FGH): a 10 mm cube less the 2 mm corner a 4 mm cube covers: 992 mm3, one solid
    const TopoDS_Shape block = box(10, 10, 10);
    const TopoDS_Shape corner = box(4, 4, 4, gp_Pnt(8, 8, 8));
    const std::vector<double> values {1e-6, 1e-5};
    std::vector<double> tried;
    double used = 0.0;
    Handle(BRepTools_History) history;
    // Every result taken: the first value
    TopoDS_Shape shape = FF::retriedCut(
        block,
        corner,
        values,
        [](const TopoDS_Shape&) { return true; },
        &used,
        &history
    );
    ASSERT_FALSE(shape.IsNull());
    EXPECT_EQ(used, 1e-6);
    EXPECT_FALSE(history.IsNull());
    EXPECT_NEAR(MassProperties::volume(shape), 1000 - 8, 1e-6);
    // The first refused by the caller: the second; both refused: none, and no value past the list
    auto refuseFirst = [&](const TopoDS_Shape&) {
        tried.push_back(0.0);
        return tried.size() > 1;
    };
    shape = FF::retriedCut(block, corner, values, refuseFirst, &used);
    ASSERT_FALSE(shape.IsNull());
    EXPECT_EQ(used, 1e-5);
    tried.clear();
    used = -1.0;
    shape = FF::retriedCut(
        block,
        corner,
        values,
        [&](const TopoDS_Shape&) {
            tried.push_back(0.0);
            return false;
        },
        &used
    );
    EXPECT_TRUE(shape.IsNull());
    EXPECT_EQ(tried.size(), values.size());
    EXPECT_EQ(used, -1.0);
    // A cut into two solids is never taken, whatever the caller says: a bar through the cube
    tried.clear();
    shape = FF::retriedCut(
        block,
        box(12, 2, 12, gp_Pnt(-1, 4, -1)),
        values,
        [&](const TopoDS_Shape&) {
            tried.push_back(0.0);
            return true;
        }
    );
    EXPECT_TRUE(shape.IsNull());
    EXPECT_TRUE(tried.empty());
}

TEST_F(FilletFallbackTest, thinFacesOfOcctsResult)
{
    // The fused stadium's whole top outline at r = 2: OCCT keeps the top face with area 0
    TopoShape stadiumPlate(fusedStadium(), 1L);
    auto outline = edgesWhere(stadiumPlate, atHeight(3));
    TopoDS_Shape occt = occtFillet(stadiumPlate, outline, 2);
    ASSERT_FALSE(occt.IsNull());
    EXPECT_TRUE(BRepCheck_Analyzer(occt).IsValid());
    TopoDS_Face thin = FF::thinFace(occt, stadiumPlate.getShape());
    ASSERT_FALSE(thin.IsNull());
    EXPECT_LT(faceArea(thin), 1e-12);
    // The base's own faces aren't looked at
    EXPECT_TRUE(FF::thinFace(stadiumPlate.getShape(), stadiumPlate.getShape()).IsNull());

    // The full round of the 4 mm top: just below r = 2 OCCT leaves a sliver 2 (2 - r) wide, as
    // wide as it should be. Narrower than its edges' tolerance (1e-7) it is thin; from 2e-7 on
    // it is a face OCCT built correctly
    TopoShape rib(box(30, 4, 20), 1L);
    std::vector<TopoShape> pair {
        edgeBetween(rib, {0, 0, 20}, {30, 0, 20}),
        edgeBetween(rib, {0, 4, 20}, {30, 4, 20})
    };
    for (double gap : {1e-9, 1e-8}) {
        occt = occtFillet(rib, pair, 2 - gap);
        ASSERT_FALSE(occt.IsNull()) << gap;
        EXPECT_FALSE(FF::thinFace(occt, rib.getShape()).IsNull()) << gap;
    }
    for (double gap : {1e-7, 1e-5, 1e-3}) {
        occt = occtFillet(rib, pair, 2 - gap);
        ASSERT_FALSE(occt.IsNull()) << gap;
        EXPECT_TRUE(FF::thinFace(occt, rib.getShape()).IsNull()) << gap;
        EXPECT_EQ(count(occt, TopAbs_FACE), 8) << gap;
    }
}

TEST_F(FilletFallbackTest, pointFacesOfAConstruction)
{
    // ops#1106 Fix B (NS44 Case Base #39): a construction's Boolean can leave a face of one closed
    // edge smaller than the tolerance of the vertex it hangs on. A box less a ball of radius 1e-3
    // dipping 5e-6 below its top: the dimple is a face of one closed edge, 2e-4 across, with one
    // vertex (the ball turned so that its seam and poles are away from the dip)
    auto dimpled = [](double radius, double dip) {
        gp_Ax2 axes(gp_Pnt(5, 5, 10 + radius - dip), gp_Dir(1, 0, 0), gp_Dir(0, 1, 0));
        TopoDS_Shape ball = BRepPrimAPI_MakeSphere(axes, radius).Shape();
        return BRepAlgoAPI_Cut(box(10, 10, 10), ball).Shape();
    };
    auto dimpleVertex = [](const TopoDS_Shape& shape) {
        TopTools_IndexedMapOfShape faces;
        TopExp::MapShapes(shape, TopAbs_FACE, faces);
        for (int i = 1; i <= faces.Extent(); ++i) {
            if (BRepAdaptor_Surface(TopoDS::Face(faces(i))).GetType() == GeomAbs_Sphere) {
                TopExp_Explorer it(faces(i), TopAbs_VERTEX);
                return it.More() ? TopoDS::Vertex(it.Current()) : TopoDS_Vertex();
            }
        }
        return TopoDS_Vertex();
    };
    TopoDS_Shape shape = dimpled(1e-3, 5e-6);
    ASSERT_EQ(count(shape, TopAbs_FACE), 7);
    TopoDS_Vertex vertex = dimpleVertex(shape);
    ASSERT_FALSE(vertex.IsNull());
    const TopoDS_Shape base = box(10, 10, 10);

    // At the vertex's own tolerance the dimple is larger than it: it stays
    Handle(BRepTools_History) history;
    EXPECT_EQ(count(FF::withoutPointFaces(shape, base, history), TopAbs_FACE), 7);
    EXPECT_TRUE(history.IsNull());

    // The vertex's tolerance raised to 9e-4: the dimple goes, and the top's loop round it
    BRep_Builder().UpdateVertex(vertex, 9e-4);
    TopoDS_Shape cleaned = FF::withoutPointFaces(shape, base, history);
    ASSERT_FALSE(history.IsNull());
    EXPECT_EQ(count(cleaned, TopAbs_FACE), 6);
    EXPECT_EQ(count(cleaned, TopAbs_SOLID), 1);
    EXPECT_TRUE(BRepCheck_Analyzer(cleaned).IsValid());
    EXPECT_NEAR(volume(cleaned), 1000, 1e-9);
    for (TopExp_Explorer it(cleaned, TopAbs_FACE); it.More(); it.Next()) {
        EXPECT_EQ(count(it.Current(), TopAbs_WIRE), 1);
    }
    // The dimple's face was removed in the history
    TopTools_IndexedMapOfShape faces;
    TopExp::MapShapes(shape, TopAbs_FACE, faces);
    int removed = 0;
    for (int i = 1; i <= faces.Extent(); ++i) {
        removed += history->IsRemoved(faces(i)) ? 1 : 0;
    }
    EXPECT_EQ(removed, 1);
    // ... and the top face, rebuilt without its loop, is Modified into the cleaned shape's top (review
    // r1 T1: the stage's images and names follow it)
    int tops = 0;
    for (int i = 1; i <= faces.Extent(); ++i) {
        const TopoDS_Face& face = TopoDS::Face(faces(i));
        if (count(face, TopAbs_WIRE) != 2) {
            continue;
        }
        ++tops;
        const TopTools_ListOfShape& images = history->Modified(face);
        ASSERT_EQ(images.Extent(), 1);
        bool inCleaned = false;
        for (TopExp_Explorer it(cleaned, TopAbs_FACE); it.More(); it.Next()) {
            inCleaned = inCleaned || it.Current().IsSame(images.First());
        }
        EXPECT_TRUE(inCleaned);
        EXPECT_EQ(count(images.First(), TopAbs_WIRE), 1);
    }
    EXPECT_EQ(tops, 1);

    // The dimpled shape passed as its own base: its faces are the base's, nothing goes
    EXPECT_EQ(count(FF::withoutPointFaces(shape, shape, history), TopAbs_FACE), 7);

    // A dimple 2 across (a ball of radius 1 dipping 0.5) at the same raised tolerance: stays
    TopoDS_Shape wide = dimpled(1, 0.5);
    TopoDS_Vertex wideVertex = dimpleVertex(wide);
    ASSERT_FALSE(wideVertex.IsNull());
    BRep_Builder().UpdateVertex(wideVertex, 9e-4);
    EXPECT_EQ(count(FF::withoutPointFaces(wide, base, history), TopAbs_FACE), 7);
}

TEST_F(FilletFallbackTest, wholeOutlineOfAStadium)
{
    // The stadium's whole top outline at r = w / 2 and d = w / 2. On the fused stadium OCCT
    // "succeeds", keeping the top face with area 0 (11 faces), down to r = 2 - 1e-8; on the
    // extruded one its result is invalid. makeElementFillet / makeElementChamfer build the full
    // round and the ridge exactly instead: the straight edges' tools meet the half circles' (a
    // sphere for the fillet, a cone for the chamfer) by tangent continuation, also across the
    // fused stadium's seam vertex. The straight runs' two rounds are one half cylinder, as
    // Onshape's (ops#900; its sphere patches stay apart, ops#947): 8 faces, 9 with the half
    // circle in two; the ridge 9 and 10
    double plate = 20 * 4 * 3 + pi * 4 * 3;
    auto rounded = [&](double r) {
        double c = filletCentroid(r);
        return plate - 2 * filletSection(r) * 20 - 2 * pi * (2 - c) * filletSection(r);
    };
    for (const auto& [shape, faces] :
         std::vector<std::pair<TopoDS_Shape, int>> {{stadium(), 9}, {fusedStadium(), 10}}) {
        const int rounds = faces - 1;  // the straight runs' rounds merged
        TopoShape base(shape, 1L);
        auto top = edgesWhere(base, atHeight(3));
        ASSERT_EQ(top.size(), faces - 5);
        TopoShape round = dressUp(base, top, fillet(2));
        EXPECT_TRUE(exact(round, rounded(2))) << faces;
        EXPECT_TRUE(FF::thinFace(round.getShape(), base.getShape()).IsNull()) << faces;
        EXPECT_EQ(round.countSubElements("Face"), rounds);
        TopoShape ridge = dressUp(base, top, chamfer(2));
        EXPECT_TRUE(exact(ridge, plate - 2 * 2 * 20 - 2 * pi * (2 - 2.0 / 3) * 2)) << faces;
        EXPECT_TRUE(FF::thinFace(ridge.getShape(), base.getShape()).IsNull()) << faces;
        EXPECT_EQ(ridge.countSubElements("Face"), faces);
    }
    // Just below: OCCT's face of area 0 at 2 - 1e-8 is built exactly; its sliver 2e-7 wide at
    // 2 - 1e-7 is a face OCCT built correctly, and stays
    TopoShape base(fusedStadium(), 1L);
    auto top = edgesWhere(base, atHeight(3));
    TopoShape round = dressUp(base, top, fillet(2 - 1e-8));
    EXPECT_TRUE(exact(round, rounded(2 - 1e-8)));
    EXPECT_EQ(round.countSubElements("Face"), 9);
    round = dressUp(base, top, fillet(2 - 1e-7));
    EXPECT_TRUE(exact(round, rounded(2 - 1e-7)));
    EXPECT_EQ(round.countSubElements("Face"), 11);
    EXPECT_TRUE(FF::thinFace(round.getShape(), base.getShape()).IsNull());
}

TEST_F(FilletFallbackTest, recorderReportsWhatTheConstructionBuilt)
{
    // The feature's Report-view line (decision 54): nothing where OCCT built the dress-up; the
    // edges and the corners where the exact construction did, in the innermost recorder
    TopoShape cube(box(4, 4, 4), 1L);
    auto all = cube.getSubTopoShapes(TopAbs_EDGE);
    ASSERT_EQ(all.size(), 12);
    FF::Recorder outer;
    {
        FF::Recorder recorder;
        dressUp(cube, all, fillet(1.9));
        EXPECT_FALSE(recorder.built());
        EXPECT_EQ(recorder.report("Fillet"), "");
    }
    {
        FF::Recorder recorder;
        dressUp(cube, all, fillet(2));
        EXPECT_TRUE(recorder.built());
        EXPECT_EQ(
            recorder.report("Fillet"),
            "Fillet: built by the exact construction where OCCT failed: 12 edges, 8 corners"
        );
    }
    EXPECT_FALSE(outer.built());
    TopoShape rib(box(30, 4, 20), 1L);
    std::vector<TopoShape> pair {
        edgeBetween(rib, {0, 0, 20}, {30, 0, 20}),
        edgeBetween(rib, {0, 4, 20}, {30, 4, 20})
    };
    dressUp(rib, pair, chamfer(2));
    EXPECT_EQ(
        outer.report("Chamfer"),
        "Chamfer: built by the exact construction where OCCT failed: 2 edges, 0 corners"
    );
}

// C4 shape A (ops#640, notes/fillet-tight-arc.md): the top rim's round of 1.5 on a 30 x 20 x 5
// plate whose corner at (30, 0) is rounded rho < 1.5, the others 4. OCCT's result is valid but
// wrong; the construction runs first. Onshape's volumes (oracle 17, TA1 and TA2) and face count
TEST_F(FilletFallbackTest, roundAlongAWallArcTighterThanTheRound)
{
    for (auto [rho, onshape] : {std::pair {1.0, 2902.820914}, std::pair {0.5, 2903.543273}}) {
        TopoShape plate(box(30, 20, 5), 1L);
        std::vector<TopoShape> corners {
            edgeBetween(plate, {0, 0, 0}, {0, 0, 5}),
            edgeBetween(plate, {30, 20, 0}, {30, 20, 5}),
            edgeBetween(plate, {0, 20, 0}, {0, 20, 5})
        };
        TopoShape rounded = dressUp(plate, corners, fillet(4));
        TopoShape base = dressUp(rounded, {edgeBetween(rounded, {30, 0, 0}, {30, 0, 5})}, fillet(rho));
        auto top = edgesWhere(base, atHeight(5));
        ASSERT_EQ(top.size(), 8U);
        TopoShape result = dressUp(base, top, fillet(1.5));
        const auto& shape = result.getShape();
        ASSERT_FALSE(shape.IsNull());
        EXPECT_TRUE(BRepCheck_Analyzer(shape).IsValid());
        EXPECT_EQ(count(shape, TopAbs_SOLID), 1);
        EXPECT_FALSE(hasZeroAreaFace(shape));
        EXPECT_NEAR(volume(shape), onshape, 1e-3) << "rho " << rho;
        EXPECT_EQ(count(shape, TopAbs_FACE), 18) << "rho " << rho;
        // The wall arc stays whole at depth r, a circle
        auto arcs = edgesWhere(result, atHeight(3.5), true);
        EXPECT_TRUE(std::any_of(arcs.begin(), arcs.end(), [rho = rho](const TopoShape& edge) {
            return std::abs(BRepAdaptor_Curve(TopoDS::Edge(edge.getShape())).Circle().Radius() - rho)
                < 1e-9;
        })) << "rho "
            << rho;
    }
}

namespace
{
double area(const TopoDS_Shape& shape)
{
    GProp_GProps props;
    BRepGProp::SurfaceProperties(shape, props);
    return props.Mass();
}

/// The concave fillet section r at the corner, filling towards +along and +up (a spandrel), in
/// the plane those two directions span
TopoDS_Face spandrel(const gp_Pnt& corner, const gp_Dir& along, const gp_Dir& up, double r)
{
    gp_Pnt onFloor = corner.Translated(gp_Vec(along) * r);
    gp_Pnt onWall = corner.Translated(gp_Vec(up) * r);
    gp_Pnt centre = onFloor.Translated(gp_Vec(up) * r);
    gp_Pnt middle = centre.Translated((gp_Vec(along) + gp_Vec(up)).Normalized() * -r);
    BRepBuilderAPI_MakeWire wire(
        BRepBuilderAPI_MakeEdge(corner, onFloor).Edge(),
        BRepBuilderAPI_MakeEdge(GC_MakeArcOfCircle(onFloor, middle, onWall).Value()).Edge(),
        BRepBuilderAPI_MakeEdge(onWall, corner).Edge()
    );
    return BRepBuilderAPI_MakeFace(wire.Wire(), Standard_True).Face();
}

TopoDS_Shape fuseAll(const std::vector<TopoDS_Shape>& shapes)
{
    TopoDS_Shape result = shapes.front();
    for (size_t i = 1; i < shapes.size(); ++i) {
        result = BRepAlgoAPI_Fuse(result, shapes[i]).Shape();
    }
    return result;
}

/// The run's edges on the floor z = h: the concave foot edges whose midpoint passes the test
std::vector<TopoShape> footRun(const TopoShape& base, double h, const std::function<bool(const gp_Pnt&)>& test)
{
    std::vector<TopoShape> result;
    for (const auto& edge : edgesWhere(base, atHeight(h))) {
        BRepAdaptor_Curve curve(TopoDS::Edge(edge.getShape()));
        if (test(curve.Value((curve.FirstParameter() + curve.LastParameter()) / 2))) {
            result.push_back(edge);
        }
    }
    return result;
}

int facesOn(const TopoDS_Shape& shape, GeomAbs_SurfaceType type)
{
    int n = 0;
    for (TopExp_Explorer it(shape, TopAbs_FACE); it.More(); it.Next()) {
        n += surfaceType(it.Current()) == type ? 1 : 0;
    }
    return n;
}
}  // namespace

TEST_F(FilletFallbackTest, concaveRunEndingWhereItsChainTurnsConvex)
{
    // Nest Cover #151's topology with straight edges (oracle 17 Q-OVF v2, onshape-facts OV3): a plate
    // 40 x 20 with its outer edge bevelled down and in, 45 deg through the whole thickness C; a stadium
    // wall (x 10..30, y 0..T, round ends r T/2, 4 high) flush with the bevel; a fillet r T/2 on the
    // wall's inner foot line and the round ends' feet. At (10, 0, 10) and (30, 0, 10) four edges meet,
    // and the floor/bevel edge carries the run on tangentially but convex. OCCT's fillet runs on along
    // it and returns a valid solid with 2 faces too many, 29 mm3 short. Onshape stops the chain there,
    // and each end torus rolls on past the vertex, trimmed by the bevel (and the wall's outer face):
    // V 1358.018700 (evVolume, ~1e-3), A 1923.543821, 14 faces, 34 edges, 22 vertices; 3 new faces,
    // the tori 3.883267 each; the outer face starts at z 10.79375 at x 10 (79.246377)
    const double c = 1.5875;
    const double t = 1.5875;
    const double h = 10;
    const double r = t / 2;
    BRepBuilderAPI_MakePolygon outline(
        gp_Pnt(0, 0, h),
        gp_Pnt(0, c, h - c),
        gp_Pnt(0, 20, h - c),
        gp_Pnt(0, 20, h),
        Standard_True
    );
    TopoDS_Shape plate = BRepPrimAPI_MakePrism(
                             BRepBuilderAPI_MakeFace(outline.Wire(), Standard_True).Face(),
                             gp_Vec(40, 0, 0)
    )
                             .Shape();
    BRepBuilderAPI_MakeWire stadium;
    stadium.Add(BRepBuilderAPI_MakeEdge(gp_Pnt(10, 0, h), gp_Pnt(30, 0, h)).Edge());
    stadium.Add(BRepBuilderAPI_MakeEdge(
                    GC_MakeArcOfCircle(gp_Pnt(30, 0, h), gp_Pnt(30 + r, r, h), gp_Pnt(30, t, h)).Value()
    )
                    .Edge());
    stadium.Add(BRepBuilderAPI_MakeEdge(gp_Pnt(30, t, h), gp_Pnt(10, t, h)).Edge());
    stadium.Add(BRepBuilderAPI_MakeEdge(
                    GC_MakeArcOfCircle(gp_Pnt(10, t, h), gp_Pnt(10 - r, r, h), gp_Pnt(10, 0, h)).Value()
    )
                    .Edge());
    TopoDS_Shape wall
        = BRepPrimAPI_MakePrism(BRepBuilderAPI_MakeFace(stadium.Wire(), Standard_True).Face(), gp_Vec(0, 0, 4))
              .Shape();
    TopoShape fused;
    fused.makeElementBoolean(OpCodes::Fuse, {TopoShape(plate), TopoShape(wall)});
    TopoShape base(fused.removeSplitter(), 1L);
    ASSERT_EQ(base.countSubElements("Face"), 11);
    auto run = footRun(base, h, [&](const gp_Pnt& p) {
        return p.Y() > 1e-7 && p.Y() < t + 1e-7;
    });
    ASSERT_EQ(run.size(), 3);
    // Onshape's shape by other Booleans: the line's spandrel, and each end's spandrel turned a whole
    // turn about its axis, kept where the bevel's plane (y + z >= h) has the material
    TopoDS_Shape fill = BRepPrimAPI_MakePrism(spandrel(gp_Pnt(10, t, h), gp::DY(), gp::DZ(), r), gp_Vec(20, 0, 0))
                            .Shape();
    BRepBuilderAPI_MakePolygon side(
        gp_Pnt(-10, h / 2, h / 2),
        gp_Pnt(-10, -25, h + 25),
        gp_Pnt(-10, 40, h + 25),
        gp_Pnt(-10, 40, h / 2),
        Standard_True
    );
    TopoDS_Shape bevelSide
        = BRepPrimAPI_MakePrism(BRepBuilderAPI_MakeFace(side.Wire(), Standard_True).Face(), gp_Vec(60, 0, 0))
              .Shape();
    for (double x : {10.0, 30.0}) {
        gp_Ax1 axis(gp_Pnt(x, r, h), gp::DZ());
        TopoDS_Shape ring = BRepPrimAPI_MakeRevol(
                                spandrel(gp_Pnt(x - r, r, h), gp::DX().Reversed(), gp::DZ(), r),
                                axis,
                                2 * pi
        )
                                .Shape();
        fill = BRepAlgoAPI_Fuse(fill, BRepAlgoAPI_Common(ring, bevelSide).Shape()).Shape();
    }
    double expected = volume(BRepAlgoAPI_Fuse(base.getShape(), fill).Shape());
    EXPECT_NEAR(expected, 1358.018700, 2e-3);  // Onshape's evVolume
    TopoShape result = dressUp(base, run, fillet(r));
    EXPECT_TRUE(exact(result, expected));
    EXPECT_NEAR(result.getShape().IsNull() ? 0.0 : area(result.getShape()), 1923.543821, 1e-5);
    EXPECT_EQ(result.countSubElements("Face"), 14);
    EXPECT_EQ(result.countSubElements("Edge"), 34);
    EXPECT_EQ(result.countSubElements("Vertex"), 22);
    EXPECT_EQ(facesOn(result.getShape(), GeomAbs_Torus), 2);
    for (TopExp_Explorer it(result.getShape(), TopAbs_FACE); it.More(); it.Next()) {
        if (surfaceType(it.Current()) == GeomAbs_Torus) {
            EXPECT_NEAR(area(it.Current()), 3.883267, 1e-5);
        }
    }
    // The inner line alone: OCCT's contour runs on the same way (tangent propagation), and the
    // selection stops short of Onshape's chain at the round ends: never OCCT's result silently
    std::vector<TopoShape> line;
    for (const auto& edge : run) {
        if (BRepAdaptor_Curve(TopoDS::Edge(edge.getShape())).GetType() == GeomAbs_Line) {
            line.push_back(edge);
        }
    }
    ASSERT_EQ(line.size(), 1);
    EXPECT_THROW(dressUp(base, line, fillet(r)), Base::Exception);
}

TEST_F(FilletFallbackTest, concaveArcRunEndingAtAChamferCone)
{
    // The same on half a round plate, as Nest Cover's (#151): the plate r 20 with its rim bevelled down
    // and in (a cone, 45 deg, C deep); on it a wall along the rim (r 20 - T .. 20, -30..30 deg, 4
    // high) with round ends r T/2; the fillet r T/2 on its inner foot arc and the ends' feet. At each
    // end the floor/cone rim carries the run on tangentially but convex: each end torus rolls on
    // past the vertex, trimmed by the cone, which grows there by the tool's faces on it (3 new
    // faces, as Onshape's 17 -> 20 on Nest Cover)
    const double c = 1.5875;
    const double t = 1.5875;
    const double h = 10;
    const double r = t / 2;
    const double rim = 20;
    const double half = pi / 6;
    BRepBuilderAPI_MakePolygon outline(
        gp_Pnt(0, 0, h),
        gp_Pnt(rim, 0, h),
        gp_Pnt(rim - c, 0, h - c),
        gp_Pnt(0, 0, h - c),
        Standard_True
    );
    // Half the plate (x >= 0), so the bevel is a band with ends. Debt: on the whole plate's closed
    // band OCCT's face unifier joins the two patches the tools leave on the cone to each other and
    // not to the band (one face with two outer wires), and the construction refuses "the result is
    // not valid"
    gp_Trsf toQuarter;
    toQuarter.SetRotation(gp_Ax1(gp::Origin(), gp::DZ()), -pi / 2);
    TopoDS_Shape plate = BRepPrimAPI_MakeRevol(
                             BRepBuilderAPI_MakeFace(outline.Wire(), Standard_True)
                                 .Face()
                                 .Moved(TopLoc_Location(toQuarter)),
                             gp_Ax1(gp::Origin(), gp::DZ()),
                             pi
    )
                             .Shape();
    BRepBuilderAPI_MakePolygon band(
        gp_Pnt(rim - t, 0, h),
        gp_Pnt(rim, 0, h),
        gp_Pnt(rim, 0, h + 4),
        gp_Pnt(rim - t, 0, h + 4),
        Standard_True
    );
    gp_Trsf toStart;
    toStart.SetRotation(gp_Ax1(gp::Origin(), gp::DZ()), -half);
    TopoDS_Shape arc = BRepPrimAPI_MakeRevol(
                           BRepBuilderAPI_MakeFace(band.Wire(), Standard_True).Face().Moved(TopLoc_Location(toStart)),
                           gp_Ax1(gp::Origin(), gp::DZ()),
                           2 * half
    )
                           .Shape();
    std::vector<TopoDS_Shape> parts {plate, arc};
    std::vector<gp_Pnt> ends;
    for (double a : {-half, half}) {
        gp_Pnt centre((rim - r) * std::cos(a), (rim - r) * std::sin(a), h);
        ends.push_back(centre);
        parts.push_back(BRepPrimAPI_MakeCylinder(gp_Ax2(centre, gp::DZ()), r, 4).Shape());
    }
    TopoShape fused;
    fused.makeElementBoolean(
        OpCodes::Fuse,
        {TopoShape(parts[0]), TopoShape(parts[1]), TopoShape(parts[2]), TopoShape(parts[3])}
    );
    TopoShape base(fused.removeSplitter(), 1L);
    int baseFaces = base.countSubElements("Face");
    auto run = footRun(base, h, [&](const gp_Pnt& p) {
        double radial = std::hypot(p.X(), p.Y());
        return radial < rim - 1e-7 && radial > rim - t - 1e-7 && p.X() > 0;
    });
    ASSERT_EQ(run.size(), 3);
    // Onshape's shape by other Booleans: the arc's spandrel turned about the plate's axis, and each
    // end's a whole turn about its own, kept inside the cone (r <= rim + (z - h))
    TopoDS_Shape fill = BRepPrimAPI_MakeRevol(
                            spandrel(gp_Pnt(rim - t, 0, h), gp::DX().Reversed(), gp::DZ(), r)
                                .Moved(TopLoc_Location(toStart)),
                            gp_Ax1(gp::Origin(), gp::DZ()),
                            2 * half
    )
                            .Shape();
    TopoDS_Shape cone
        = BRepPrimAPI_MakeCone(gp_Ax2(gp_Pnt(0, 0, h - 5), gp::DZ()), rim - 5, rim + 10, 15).Shape();
    for (const auto& centre : ends) {
        gp_Vec out(gp::Origin(), gp_Pnt(centre.X(), centre.Y(), 0));
        out.Normalize();
        TopoDS_Shape ring = BRepPrimAPI_MakeRevol(
                                spandrel(centre.Translated(out * r), gp_Dir(out), gp::DZ(), r),
                                gp_Ax1(centre, gp::DZ()),
                                2 * pi
        )
                                .Shape();
        fill = BRepAlgoAPI_Fuse(fill, BRepAlgoAPI_Common(ring, cone).Shape()).Shape();
    }
    double expected = volume(BRepAlgoAPI_Fuse(base.getShape(), fill).Shape());
    TopoShape result = dressUp(base, run, fillet(r));
    EXPECT_TRUE(exact(result, expected));
    EXPECT_EQ(result.countSubElements("Face"), baseFaces + 3);
    EXPECT_EQ(facesOn(result.getShape(), GeomAbs_Torus), 3);
}

// A round that ends under an overhang (ops#640, the replica's Case Base #103). Designed model: a
// block with its vertical corner rounded (a cylinder R tangent to both side planes), scooped by an
// ellipsoid below z 21.225, with an opening r 7.658 above it: a 1 mm lip hangs over the scoop. The
// scoop's edge with the corner cylinder ends under the lip, 0.024 from each tangent line.
namespace
{
constexpr double lipCorner = 11.3125;
constexpr double lipUnderside = 21.225;
constexpr double lipRound = 0.79375;

/// The block with its corner rounded, to the height given
TopoDS_Shape roundedCornerBlock(double height)
{
    TopoDS_Shape block = box(40 + lipCorner, 40 + lipCorner, height, gp_Pnt(-40, -lipCorner, 0));
    BRepAlgoAPI_Cut corner(
        box(lipCorner, lipCorner, height, gp_Pnt(0, -lipCorner, 0)),
        BRepPrimAPI_MakeCylinder(lipCorner, height).Shape()
    );
    return BRepAlgoAPI_Cut(block, corner.Shape()).Shape();
}

/// The ellipsoid: centre (6, -6, 21.667), semi-axes 8, 8, 14
TopoDS_Shape scoopEllipsoid()
{
    gp_GTrsf scale;
    scale.SetVectorialPart(gp_Mat(8, 0, 0, 0, 8, 0, 0, 0, 14));
    scale.SetTranslationPart(gp_XYZ(6, -6, 21.667));
    return BRepBuilderAPI_GTransform(BRepPrimAPI_MakeSphere(1.0).Shape(), scale, true).Shape();
}

/// The scooped block: with the lip (height 22.225), or cut off at the lip's underside
TopoDS_Shape scoopedBlock(bool lip)
{
    if (!lip) {
        return BRepAlgoAPI_Cut(roundedCornerBlock(lipUnderside), scoopEllipsoid()).Shape();
    }
    BRepAlgoAPI_Common below(scoopEllipsoid(), box(200, 200, lipUnderside + 50, gp_Pnt(-100, -100, -50)));
    BRepAlgoAPI_Cut scooped(roundedCornerBlock(lipUnderside + 1), below.Shape());
    BRepAlgoAPI_Cut opened(
        scooped.Shape(),
        BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(6, -6, lipUnderside), gp::DZ()), 7.658, 2).Shape()
    );
    ShapeUpgrade_UnifySameDomain unify(opened.Shape());
    unify.Build();
    return unify.Shape();
}

/// The edges between the scoop's free-form face and the corner's cylinder
std::vector<TopoShape> scoopEdges(const TopoShape& shape)
{
    TopTools_IndexedDataMapOfShapeListOfShape edgeFaces;
    TopExp::MapShapesAndAncestors(shape.getShape(), TopAbs_EDGE, TopAbs_FACE, edgeFaces);
    std::vector<TopoShape> edges;
    for (int i = 1; i <= edgeFaces.Extent(); ++i) {
        bool corner = false;
        bool scoop = false;
        for (const auto& face : edgeFaces(i)) {
            BRepAdaptor_Surface surface(TopoDS::Face(face));
            if (surface.GetType() == GeomAbs_Cylinder) {
                corner = corner || std::abs(surface.Cylinder().Radius() - lipCorner) < 1e-9;
            }
            else if (surface.GetType() != GeomAbs_Plane) {
                scoop = true;
            }
        }
        if (corner && scoop) {
            edges.push_back(shape.getSubTopoShape(TopAbs_EDGE, shape.findShape(edgeFaces.FindKey(i))));
        }
    }
    return edges;
}
}  // namespace

TEST_F(FilletFallbackTest, roundEndingUnderALipIsTheRoundBelowItCutOffByItsUnderside)
{
    // OCCT alone: the blend faces, and the two side planes left with open boundaries
    TopoShape base(scoopedBlock(true), 1L);
    ASSERT_TRUE(BRepCheck_Analyzer(base.getShape()).IsValid());
    auto edges = scoopEdges(base);
    ASSERT_EQ(edges.size(), 2);  // the corner cylinder's seam splits the edge
    BRepFilletAPI_MakeFillet occt(base.getShape());
    for (const auto& edge : edges) {
        occt.Add(lipRound, TopoDS::Edge(edge.getShape()));
    }
    occt.Build();
    ASSERT_TRUE(occt.IsDone());
    EXPECT_FALSE(BRepCheck_Analyzer(occt.Shape()).IsValid());
    // The control: without the lip (the block cut off at the underside's height) OCCT's round is
    // valid, and what it removes is what the round under the lip must remove
    TopoShape control(scoopedBlock(false), 3L);
    TopoShape below = dressUp(control, scoopEdges(control), fillet(lipRound));
    ASSERT_TRUE(BRepCheck_Analyzer(below.getShape()).IsValid());
    double removed = Part::MassProperties::volume(control.getShape(), true)
        - Part::MassProperties::volume(below.getShape(), true);
    EXPECT_GT(removed, 16.0);
    EXPECT_LT(removed, 17.5);
    // Under the lip: one valid solid, the same volume gone, the lip's underside grown over it
    {
        // The construction's own verdict: its reason where it refuses
        std::vector<TopoDS_Shape> shapes;
        for (const auto& edge : edges) {
            shapes.push_back(edge.getShape());
        }
        FF::Construction construction;
        std::string reason;
        EXPECT_TRUE(FF::construct(base.getShape(), shapes, fillet(lipRound), construction, &reason))
            << reason;
        // Built by the exact route, as before the retried cut of ops#1254: no fuzzy value, no rule
        // new with it (a construction that builds today keeps its path and its result)
        EXPECT_FALSE(construction.fuzzy);
        EXPECT_FALSE(construction.newRule);
        EXPECT_FALSE(construction.fuzzyRemoval);
    }
    TopoShape round = dressUp(base, edges, fillet(lipRound));
    EXPECT_TRUE(BRepCheck_Analyzer(round.getShape()).IsValid());
    EXPECT_EQ(count(round.getShape(), TopAbs_SOLID), 1);
    double gone = Part::MassProperties::volume(base.getShape(), true)
        - Part::MassProperties::volume(round.getShape(), true);
    // Both are differences of whole-body volumes (56 500 mm3, good to about 1e-8 of it)
    EXPECT_NEAR(gone, removed, 2e-3);
    // Onshape's own result on this model (oracle 17, Q-LIP, facts LP0-LP1): its round under the lip
    // is the round without the lip cut off at z 21.225; the lip's underside grows from 8.100316
    // to 9.120288, and two slivers of the corner cylinder, 0.474914 each, are split off in the
    // lip's band. (Its dV is -16.72 +- 0.01; OCCT's own blend, with or without the lip, removes
    // 16.665: the round's shape is OCCT's, not this construction's)
    int slivers = 0;
    bool underside = false;
    for (TopExp_Explorer it(round.getShape(), TopAbs_FACE); it.More(); it.Next()) {
        BRepAdaptor_Surface surface(TopoDS::Face(it.Current()));
        GProp_GProps props;
        BRepGProp::SurfaceProperties(it.Current(), props);
        if (surface.GetType() == GeomAbs_Cylinder
            && std::abs(surface.Cylinder().Radius() - lipCorner) < 1e-9
            && std::abs(props.Mass() - 0.474914) < 1e-3) {
            ++slivers;
        }
        if (surface.GetType() == GeomAbs_Plane && std::abs(props.Mass() - 9.120288) < 2e-3
            && std::abs(props.CentreOfMass().Z() - lipUnderside) < 1e-7) {
            underside = true;
        }
    }
    EXPECT_EQ(slivers, 2);
    EXPECT_TRUE(underside);
    // Four blend faces (the seam splits the middle one) and the corner cylinder's two slivers
    // above them, split off; no step under the lip (the cap merges into the underside)
    EXPECT_EQ(count(round.getShape(), TopAbs_FACE), count(base.getShape(), TopAbs_FACE) + 6);
    EXPECT_TRUE(FF::thinFace(round.getShape(), base.getShape()).IsNull());
    // The result is named
    EXPECT_FALSE(elementNames(round).empty());
}

// A round on the rim that ends in cusps (the construction refused it, "an end face parallel to the
// edge", until the line's later picks built it; batch 14c). At the END of the file: it uses area()
// and spandrel()
TEST_F(FilletFallbackTest, roundsARimEndingInCuspsAsOnshape)
{
    // CU5 (oracle 17 Q-CUSP): r 1 on the tunnel's upper half circle ending in cusps: dV -2.922055
    // (evVolume, ~1.5e-4), dA -5.057250, 10 -> 11 faces, one torus face 20.915168, cut off by the
    // slot's wall planes y = +-5. The other radii against the same shape by other Booleans: the
    // round's spandrel turned a whole turn about the tunnel's axis, kept between the wall planes
    // above the axis
    for (const gp_Dir& seam : {gp_Dir(0, 0, -1), gp_Dir(0, 1, 0)}) {
        for (double r : {1.0, 0.5, 2.0}) {
            TopoShape base(cuspedSlot(seam), 1L);
            auto rim = cuspedRim(base);
            TopoDS_Shape ring = BRepPrimAPI_MakeRevol(
                                    spandrel(gp_Pnt(15, 0, 15), gp::DX().Reversed(), gp::DZ(), r),
                                    gp_Ax1(gp_Pnt(0, 0, 10), gp::DX()),
                                    2 * pi
            )
                                    .Shape();
            TopoDS_Shape slab = BRepPrimAPI_MakeBox(gp_Pnt(0, -5, 10), 30, 10, 20).Shape();
            TopoDS_Shape tool = BRepAlgoAPI_Common(ring, slab).Shape();
            double removed = volume(base.getShape())
                - volume(BRepAlgoAPI_Cut(base.getShape(), tool).Shape());
            if (r == 1.0) {
                EXPECT_NEAR(removed, 2.922055, 3e-4);  // Onshape's
            }
            std::string reason;
            TopoShape result = forced(base, rim, fillet(r), &reason);
            if (result.isNull()) {
                ADD_FAILURE() << "r " << r << " refused: " << reason;
                continue;
            }
            int tori = 0;
            double torusArea = 0.0;
            for (TopExp_Explorer it(result.getShape(), TopAbs_FACE); it.More(); it.Next()) {
                if (surfaceType(it.Current()) == GeomAbs_Torus) {
                    ++tori;
                    torusArea += area(it.Current());
                }
            }
            EXPECT_TRUE(exact(result, volume(base.getShape()) - removed)) << "r " << r;
            EXPECT_EQ(result.countSubElements("Face"), base.countSubElements("Face") + 1) << "r " << r;
            EXPECT_EQ(tori, 1) << "r " << r;
            if (r == 1.0) {
                EXPECT_NEAR(area(base.getShape()) - area(result.getShape()), 5.057250, 1e-5);
                EXPECT_NEAR(torusArea, 20.915168, 1e-5);
            }
        }
    }
}

// Case Base #163 Fillet 6 (rb164/rb166, oracle 21): a concave round between a floor and a wall, where a
// hole through the wall dips below the round's contact line. Over the hole the round has no wall to
// roll on; OCCT builds that stretch as a rational B-spline up to 0.03-0.06 mm off the cylinder its
// two neighbouring stripes lie on, where Onshape keeps the one exact cylinder, trimmed by the hole.
// Expected, geometrically: every face of the round lies on the cylinder of radius 2 along y through
// (18, y, 7), and none is a B-spline; the topology stays OCCT's.
TEST_F(FilletFallbackTest, roundAcrossAHoleInItsWallStaysTheCylinder)
{
    const double r = 2.0;
    // {hole radius, hole centre z}: the hole's bottom between the floor (z 5) and the contact line (z 7)
    for (auto [holeRadius, holeZ] : std::vector<std::pair<double, double>> {{4.7625, 11.4}, {3.0, 9.5}}) {
        TopoDS_Shape block = BRepAlgoAPI_Fuse(box(20, 20, 5, gp_Pnt(0, -10, 0)), box(5, 20, 20, gp_Pnt(20, -10, 0)))
                                 .Shape();
        ShapeUpgrade_UnifySameDomain unify(block);
        unify.Build();
        TopoDS_Shape hole = BRepPrimAPI_MakeCylinder(
                                gp_Ax2(gp_Pnt(18, 0, holeZ), gp::DX()),
                                holeRadius,
                                10
        )
                                .Shape();
        TopoShape base(BRepAlgoAPI_Cut(unify.Shape(), hole).Shape(), 1L);
        std::vector<TopoShape> edges {edgeBetween(base, {20, -10, 5}, {20, 10, 5})};
        TopoShape result = dressUp(base, edges, fillet(r));
        ASSERT_FALSE(result.isNull()) << "hole " << holeRadius;
        EXPECT_TRUE(BRepCheck_Analyzer(result.getShape()).IsValid()) << "hole " << holeRadius;
        const gp_Lin axis(gp_Pnt(18, 0, 7), gp::DY());
        int roundFaces = 0;
        for (TopExp_Explorer it(result.getShape(), TopAbs_FACE); it.More(); it.Next()) {
            const TopoDS_Face& face = TopoDS::Face(it.Current());
            Bnd_Box bounds;
            BRepBndLib::Add(face, bounds);
            double x1 {}, y1 {}, z1 {}, x2 {}, y2 {}, z2 {};
            bounds.Get(x1, y1, z1, x2, y2, z2);
            if (x1 < 18 - 1e-3 || x2 > 20 + 1e-3 || z1 < 5 - 1e-3 || z2 > 7 + 1e-3
                || surfaceType(face) == GeomAbs_Plane) {
                continue;  // not a face of the round
            }
            ++roundFaces;
            EXPECT_NE(surfaceType(face), GeomAbs_BSplineSurface) << "hole " << holeRadius;
            BRepAdaptor_Surface surface(face);
            double worst = 0.0;
            for (int i = 0; i <= 20; ++i) {
                for (int j = 0; j <= 20; ++j) {
                    const double u = surface.FirstUParameter()
                        + (surface.LastUParameter() - surface.FirstUParameter()) * i / 20;
                    const double v = surface.FirstVParameter()
                        + (surface.LastVParameter() - surface.FirstVParameter()) * j / 20;
                    worst = std::max(worst, std::abs(axis.Distance(surface.Value(u, v)) - r));
                }
            }
            EXPECT_LT(worst, 1e-7) << "hole " << holeRadius << ": a face of the round off the cylinder";
        }
        EXPECT_EQ(roundFaces, 3) << "hole " << holeRadius;  // OCCT's stripes, kept
    }
}

// Case Base #165 (ops#640): OCCT's walker failed on a tangent chain by the edge its contour was
// seeded from. A pocket corner: walls x = 0 and y = 0, floor z = 0, both floor edges rounded r 2
// (their mitre an ellipse), the vertical corner edge sharp up to z h, where a U-slot through the
// x-wall (radius R, axis along X at y = R, z = h, its side the y-wall's plane) ends it with a
// tangent arc. Rounding the ellipse and the corner edge is one tangent chain; seeded from the
// ellipse (listed first) OCCT failed, seeded from the line it built. The selection is a set: the
// same round either way
TEST_F(FilletFallbackTest, tangentChainRoundsWhicheverEdgeIsListedFirst)
{
    const double r = 0.22;
    const double R = 4.7625;
    const double h = 6.4;
    auto volumeOf = [](const TopoDS_Shape& shape) {
        GProp_GProps props;
        BRepGProp::VolumeProperties(shape, props);
        return props.Mass();
    };
    // Built as a Part script builds it (fillet, cut, fuse, refine): the corner edge's curve then
    // runs against the chain from the ellipse, as in #165's input
    const TopoShape pocket(box(20, 20, 30, gp_Pnt(-20, 0, 0)), 1L);
    std::vector<TopoShape> floorEdges;
    for (const auto& edge : pocket.getSubTopoShapes(TopAbs_EDGE)) {
        Bnd_Box bounds;
        BRepBndLib::Add(edge.getShape(), bounds);
        double x1 {}, y1 {}, z1 {}, x2 {}, y2 {}, z2 {};
        bounds.Get(x1, y1, z1, x2, y2, z2);
        if (std::abs(z1) < 1e-6 && std::abs(z2) < 1e-6
            && ((std::abs(x1) < 1e-6 && std::abs(x2) < 1e-6)
                || (std::abs(y1) < 1e-6 && std::abs(y2) < 1e-6))) {
            floorEdges.push_back(edge);
        }
    }
    ASSERT_EQ(floorEdges.size(), 2U);
    TopoShape tool(2L);
    tool.makeElementFillet(pocket, floorEdges, 2.0, 2.0);
    TopoShape cornered(3L);
    cornered.makeElementBoolean(OpCodes::Cut, {TopoShape(box(20, 25, 20, gp_Pnt(-10, -10, -5)), 4L), tool});
    TopoShape slot(5L);
    slot.makeElementBoolean(
        OpCodes::Fuse,
        {TopoShape(BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(-15, R, h), gp::DX()), R, 30).Shape(), 6L),
         TopoShape(box(30, 2 * R, 30, gp_Pnt(-15, 0, h)), 7L)}
    );
    TopoShape slotted(8L);
    slotted.makeElementBoolean(OpCodes::Cut, {cornered, slot.makeElementRefine()});
    ASSERT_EQ(slotted.countSubShapes(TopAbs_SOLID), 1);
    const TopoShape base = slotted.getSubTopoShape(TopAbs_SOLID, 1).makeElementRefine();
    ASSERT_EQ(base.countSubShapes(TopAbs_FACE), 15);
    const TopoShape ellipse = edgeBetween(base, {-2, 2, 0}, {0, 0, 2});
    const TopoShape line = edgeBetween(base, {0, 0, 2}, {0, 0, h});
    ASSERT_FALSE(ellipse.isNull());
    ASSERT_FALSE(line.isNull());
    ASSERT_EQ(BRepAdaptor_Curve(TopoDS::Edge(ellipse.getShape())).GetType(), GeomAbs_Ellipse);
    const double baseVolume = volumeOf(base.getShape());
    // The round adds a concave section of area r^2 (1 - pi/4) along the chain, less near its ends
    GProp_GProps lengths;
    BRepGProp::LinearProperties(ellipse.getShape(), lengths);
    const double section = r * r * (1 - std::numbers::pi / 4);
    std::vector<double> added;
    for (const auto& edges : {std::vector<TopoShape> {ellipse, line}, std::vector<TopoShape> {line, ellipse}}) {
        TopoShape result;
        ASSERT_NO_THROW(result = dressUp(base, edges, fillet(r)));
        ASSERT_FALSE(result.isNull());
        EXPECT_TRUE(BRepCheck_Analyzer(result.getShape()).IsValid());
        EXPECT_EQ(result.countSubShapes(TopAbs_FACE), 17);  // a round face along each edge
        added.push_back(volumeOf(result.getShape()) - baseVolume);
        // Along the corner edge, the round is the cylinder of radius r about the vertical line
        // at (-r, r), in the pocket's air
        const gp_Lin axis(gp_Pnt(-r, r, 0), gp::DZ());
        int alongLine = 0;
        for (TopExp_Explorer it(result.getShape(), TopAbs_FACE); it.More(); it.Next()) {
            BRepAdaptor_Surface surface(TopoDS::Face(it.Current()));
            if (surface.GetType() == GeomAbs_Cylinder
                && std::abs(surface.Cylinder().Radius() - r) < 1e-9
                && surface.Cylinder().Axis().IsParallel(axis.Position(), 1e-9)
                && axis.Distance(surface.Cylinder().Location()) < 1e-9) {
                ++alongLine;
            }
        }
        EXPECT_EQ(alongLine, 1);
    }
    ASSERT_EQ(added.size(), 2U);
    EXPECT_NEAR(added[0], added[1], 1e-6);  // the walker's approximation, ~2e-6 relative
    EXPECT_GT(added[0], section * (h - 2 - 2 * r));
    EXPECT_LT(added[0], section * (h - 2 + lengths.Mass()));
}

namespace
{

/// A wheel in the proportions of a grip rim (ops#640, FSLC #50), as a prism of its outline: root
/// R 82.345905, and at each 229th of a turn a grip of two flanks of radius 0.4 centred on the root
/// circle, 0.136 degrees apart, under a tip arc of R 82.745905. The flanks meet the root at reflex
/// corners and the tip tangentially. Returns the solid; its top face is at the height. With a
/// slip, each root corner's vertex stands on the root circle that far from the flank's circle, as a
/// Boolean leaves a pad's vertices, and the vertices have the tolerance
TopoDS_Shape gripWheel(int grips, double height, double slip = 0.0, double tolerance = 1e-7)
{
    const double root = 82.345905;
    const double flank = 0.4;
    const double half = 0.068 * pi / 180;
    const double pitch = 2 * pi / 229;
    const double reach = 2 * std::asin(flank / 2 / root);
    auto at = [](double radius, double angle) {
        return gp_Pnt(radius * std::cos(angle), radius * std::sin(angle), 0);
    };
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
    const double turned = slip / root;
    const TopoDS_Vertex first = corner(at(root, -half - reach - turned));
    TopoDS_Vertex foot = first;
    BRepBuilderAPI_MakeWire wire;
    for (int k = 0; k < grips; ++k) {
        const double a = k * pitch;
        const TopoDS_Vertex rise = corner(at(root + flank, a - half));
        const TopoDS_Vertex fall = corner(at(root + flank, a + half));
        const TopoDS_Vertex land = corner(at(root, a + half + reach + turned));
        const TopoDS_Vertex next
            = k + 1 == grips ? first : corner(at(root, a + pitch - half - reach - turned));
        wire.Add(arc(at(root, a - half), flank, foot, rise));
        wire.Add(arc(gp_Pnt(), root + flank, rise, fall));
        wire.Add(arc(at(root, a + half), flank, fall, land));
        wire.Add(arc(gp_Pnt(), root, land, next));
        foot = next;
    }
    const TopoDS_Face face = BRepBuilderAPI_MakeFace(wire.Wire()).Face();
    return BRepPrimAPI_MakePrism(face, gp_Vec(0, 0, height)).Shape();
}

std::vector<TopoDS_Shape> edgesAtHeight(const TopoDS_Shape& shape, double height)
{
    std::vector<TopoDS_Shape> edges;
    TopTools_IndexedMapOfShape all;
    TopExp::MapShapes(shape, TopAbs_EDGE, all);
    for (int i = 1; i <= all.Extent(); ++i) {
        Bnd_Box box;
        BRepBndLib::Add(all(i), box, false);
        double low[3];
        double high[3];
        box.Get(low[0], low[1], low[2], high[0], high[1], high[2]);
        if (std::abs(low[2] - height) < 1e-6 && std::abs(high[2] - height) < 1e-6) {
            edges.push_back(all(i));
        }
    }
    return edges;
}

/// The rim rounds of the wheel's top face built directly, as its tori
std::vector<TopoDS_Face> gripRounds(int grips, double height, double r)
{
    const TopoDS_Shape wheel = gripWheel(grips, height);
    FF::Construction built;
    std::vector<TopoDS_Shape> rest;
    std::vector<TopoDS_Face> rounds;
    if (!FF::constructRims(wheel, edgesAtHeight(wheel, height), fillet(r), built, rest)) {
        ADD_FAILURE() << "the rim was not built directly: " << built.rimRefusal;
        return rounds;
    }
    EXPECT_TRUE(rest.empty());
    for (TopExp_Explorer it(built.shape, TopAbs_FACE); it.More(); it.Next()) {
        if (surfaceType(it.Current()) == GeomAbs_Torus) {
            rounds.push_back(TopoDS::Face(it.Current()));
        }
    }
    return rounds;
}

double underPlane(const std::vector<TopoDS_Face>& rounds, double height)
{
    double sum = 0.0;
    for (const auto& round : rounds) {
        double own = 0.0;
        EXPECT_TRUE(FF::roundUnderPlane(round, gp_Pnt(0, 0, height), gp::DZ(), own));
        sum += own;
    }
    return sum;
}

}  // namespace

TEST_F(FilletFallbackTest, aRimRoundsVolumeIsMeasuredOnItsFaceAlone)
{
    // A whole plain rim: the torus of a round r on a disc's top edge removes the section's area
    // around its centroid's circle (Pappus), measured on the round's face alone
    const double r = 2.0;
    const TopoDS_Shape disc = BRepPrimAPI_MakeCylinder(10, 5).Shape();
    BRepFilletAPI_MakeFillet maker(disc);
    for (const auto& edge : edgesAtHeight(disc, 5.0)) {
        maker.Add(r, TopoDS::Edge(edge));
    }
    maker.Build();
    ASSERT_TRUE(maker.IsDone());
    int tori = 0;
    for (TopExp_Explorer it(maker.Shape(), TopAbs_FACE); it.More(); it.Next()) {
        if (surfaceType(it.Current()) != GeomAbs_Torus) {
            continue;
        }
        ++tori;
        double removed = 0.0;
        ASSERT_TRUE(
            FF::roundUnderPlane(TopoDS::Face(it.Current()), gp_Pnt(3, 4, 5), gp::DZ(), removed)
        );
        EXPECT_NEAR(removed, filletSection(r) * 2 * pi * (10 - filletCentroid(r)), 1e-9);
        // Not a round of that plane: a plane the torus does not stand on
        double other = 0.0;
        EXPECT_FALSE(FF::roundUnderPlane(TopoDS::Face(it.Current()), gp_Pnt(3, 4, 5), gp::DX(), other));
    }
    EXPECT_EQ(tori, 1);
    // A straight edge's round: the section along the edge
    const TopoDS_Shape block = box(30, 20, 10);
    BRepFilletAPI_MakeFillet straight(block);
    for (const auto& edge : edgesAtHeight(block, 10.0)) {
        Bnd_Box bounds;
        BRepBndLib::Add(edge, bounds, false);
        if (bounds.CornerMax().Y() < 1e-6) {
            straight.Add(r, TopoDS::Edge(edge));
        }
    }
    straight.Build();
    ASSERT_TRUE(straight.IsDone());
    int cylinders = 0;
    for (TopExp_Explorer it(straight.Shape(), TopAbs_FACE); it.More(); it.Next()) {
        if (surfaceType(it.Current()) != GeomAbs_Cylinder) {
            continue;
        }
        ++cylinders;
        double removed = 0.0;
        ASSERT_TRUE(
            FF::roundUnderPlane(TopoDS::Face(it.Current()), gp_Pnt(0, 0, 10), gp::DZ(), removed)
        );
        EXPECT_NEAR(removed, filletSection(r) * 30, 1e-9);
    }
    EXPECT_EQ(cylinders, 1);
}

TEST_F(FilletFallbackTest, aGripRimsRoundsAreMeasuredOnTheRoundsAndAWrongRoundIsTold)
{
    // FSLC #50's rim in designed geometry (ops#640): 229 grips, 916 arcs, 458 reflex corners,
    // r 0.05. The body's removed volume is checked against the closed form to 2e-4 of it. OCCT's
    // volume of the changed faces (the walls and the plane face, about a point of the body) can
    // be off by more than the rounds remove, so the rounds' own measure decides then. It is a
    // real check: the right rounds measure the closed form (the same slices give 0.3352465 for
    // this outline), and with one root arc's torus of radius 0.06 for 0.05, or with one flank's
    // horn torus missing, the sum is off by more than the check allows
    const double height = 3.0;
    const double r = 0.05;
    const double closedForm = 0.3352465102;
    const double allowed = 2e-4 * closedForm;
    const std::vector<TopoDS_Face> rounds = gripRounds(229, height, r);
    ASSERT_EQ(rounds.size(), 916U);
    const double right = underPlane(rounds, height);
    EXPECT_NEAR(right, closedForm, 0.1 * allowed);

    auto torusOf = [](const TopoDS_Face& face) {
        return BRepAdaptor_Surface(face).Torus();
    };
    // One root arc's round (major radius: the root's less r) of a wrong radius: the same arc's
    // round at r 0.06, built on two grips
    const std::vector<TopoDS_Face> wider = gripRounds(2, height, 0.06);
    ASSERT_EQ(wider.size(), 8U);
    auto rootArc = [&](const std::vector<TopoDS_Face>& faces, double radius) {
        // (the shortest: between two grips next to each other)
        TopoDS_Face found;
        double least = std::numeric_limits<double>::max();
        for (const auto& face : faces) {
            if (std::abs(torusOf(face).MajorRadius() - (82.345905 - radius)) > 1e-9) {
                continue;
            }
            GProp_GProps props;
            BRepGProp::SurfaceProperties(face, props);
            if (props.Mass() < least) {
                least = props.Mass();
                found = face;
            }
        }
        return found;
    };
    const TopoDS_Face rightArc = rootArc(rounds, r);
    const TopoDS_Face wrongArc = rootArc(wider, 0.06);
    ASSERT_FALSE(rightArc.IsNull());
    ASSERT_FALSE(wrongArc.IsNull());
    std::vector<TopoDS_Face> oneWider;
    for (const auto& face : rounds) {
        oneWider.push_back(face.IsSame(rightArc) ? wrongArc : face);
    }
    EXPECT_GT(std::abs(underPlane(oneWider, height) - closedForm), 2 * allowed);

    // One flank's torus (major radius: the flank's 0.4 less r) missing
    std::vector<TopoDS_Face> oneMissing;
    bool dropped = false;
    for (const auto& face : rounds) {
        if (!dropped && std::abs(torusOf(face).MajorRadius() - (0.4 - r)) < 1e-9) {
            dropped = true;
            continue;
        }
        oneMissing.push_back(face);
    }
    ASSERT_TRUE(dropped);
    EXPECT_GT(std::abs(underPlane(oneMissing, height) - closedForm), 2 * allowed);

    // The builder's verdict on those measures (rimVolumeAccepted()), as on FSLC #50 in the replica:
    // the base's vertices stand 1.18e-6 beside their edges' crossings, so the slack is 0.3465, the
    // body's volume 9364.64, and the bodies' measure 0.0194 short of a right build's
    const double slack = 0.3465;
    const double whole = 9364.64;
    const double bodies = closedForm - 0.0194;
    const double tooWide = underPlane(oneWider, height);
    const double fewer = underPlane(oneMissing, height);
    // within the slack the bodies' measure alone tells nothing: the rounds' own decides
    EXPECT_TRUE(FF::rimVolumeAccepted(closedForm, slack, whole, bodies, &right));
    EXPECT_FALSE(FF::rimVolumeAccepted(closedForm, slack, whole, bodies, &tooWide));
    EXPECT_FALSE(FF::rimVolumeAccepted(closedForm, slack, whole, bodies, &fewer));
    // and not by the bodies' measure standing right beside wrong rounds
    EXPECT_FALSE(FF::rimVolumeAccepted(closedForm, slack, whole, closedForm + 2 * allowed, &tooWide));
    // A wrong wall under right rounds: refused beyond the slack and OCCT's accuracy on the body
    const double coarse = FF::rimVolumeCoarse(closedForm, slack, whole);
    EXPECT_NEAR(coarse, 1e-6 * whole + allowed + slack, 1e-12);
    EXPECT_FALSE(FF::rimVolumeAccepted(closedForm, slack, whole, closedForm - 1.01 * coarse, &right));
    EXPECT_FALSE(FF::rimVolumeAccepted(closedForm, slack, whole, closedForm + 1.01 * coarse, &right));
    // (a known limit: under slipped vertices a wall wrong by less than that passes this check; the
    // slack is the base's own error, which only closing its gaps removes)
    EXPECT_TRUE(FF::rimVolumeAccepted(closedForm, slack, whole, closedForm - 0.9 * coarse, &right));
    // On a base without slipped vertices (the seed: slack 1.2e-7) a wall wrong by 0.011 is refused
    EXPECT_FALSE(FF::rimVolumeAccepted(closedForm, 1.2e-7, whole, closedForm - 0.011, &right));
    EXPECT_TRUE(FF::rimVolumeAccepted(closedForm, 1.2e-7, whole, closedForm - 0.0003, &right));
    // Without a measure of the rounds (a tight wall arc): the bodies' within the slack, as before
    EXPECT_TRUE(FF::rimVolumeAccepted(closedForm, 1e-4, whole, closedForm - 1.2e-4, nullptr));
    EXPECT_FALSE(FF::rimVolumeAccepted(closedForm, 1e-4, whole, closedForm - 2e-4, nullptr));
}

TEST_F(FilletFallbackTest, aRimVertexBesideItsEdgesCrossingWithinItsToleranceIsFollowed)
{
    // FSLC #50 as the replica builds it (ops#640): the pad's Boolean leaves each root corner's
    // vertex on the root circle, 1.18e-6 from the flank's circle, with a tolerance of 1.28e-6. The
    // rim follows its edges' crossing, as far as the vertex's own tolerance says
    const double r = 0.05;
    const double height = 3.0;
    const TopoDS_Shape wheel = gripWheel(4, height, 1.2e-6, 1.3e-6);
    FF::Construction built;
    std::vector<TopoDS_Shape> rest;
    ASSERT_TRUE(FF::constructRims(wheel, edgesAtHeight(wheel, height), fillet(r), built, rest))
        << built.rimRefusal;
    EXPECT_TRUE(rest.empty());
    EXPECT_TRUE(BRepCheck_Analyzer(built.shape).IsValid());
    int tori = 0;
    for (TopExp_Explorer it(built.shape, TopAbs_FACE); it.More(); it.Next()) {
        tori += surfaceType(it.Current()) == GeomAbs_Torus ? 1 : 0;
    }
    EXPECT_EQ(tori, 16);

    // Controls. The same slip under vertices that claim 1e-7: refused
    TopoDS_Shape claimed = gripWheel(4, height, 1.2e-6, 1.3e-6);
    ShapeFix_ShapeTolerance().SetTolerance(claimed, 1e-7, TopAbs_VERTEX);
    FF::Construction second;
    rest.clear();
    EXPECT_FALSE(
        FF::constructRims(claimed, edgesAtHeight(claimed, height), fillet(r), second, rest)
    );
    EXPECT_NE(second.rimRefusal.find("a rim vertex away from where its edges cross"),
              std::string::npos)
        << second.rimRefusal;
    // A slip of 2e-5 under a tolerance that covers it: no vertex is followed that far
    const TopoDS_Shape loose = gripWheel(4, height, 2e-5, 3e-5);
    FF::Construction third;
    rest.clear();
    EXPECT_FALSE(FF::constructRims(loose, edgesAtHeight(loose, height), fillet(r), third, rest));
    EXPECT_NE(third.rimRefusal.find("a rim vertex away from where its edges cross"),
              std::string::npos)
        << third.rimRefusal;
}

namespace
{

/// Oracle s8ecd's A2 (notes/onshape-facts.md DU2, ops#888): a plate 30 x 30 x 3 under a boss of
/// radius 10, z 3..9, cut by the plane y = 8; its top arc, with its end points on that plane
TopoShape chordBoss(std::vector<TopoShape>& arcs)
{
    TopoDS_Shape plate = box(30, 30, 3, gp_Pnt(-15, -15, 0));
    TopoDS_Shape cylinder
        = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(0, 0, 3), gp::DZ()), 10, 6).Shape();
    TopoDS_Shape boss
        = BRepAlgoAPI_Common(cylinder, box(40, 40, 20, gp_Pnt(-20, 8 - 40, 0))).Shape();
    ShapeUpgrade_UnifySameDomain unify(BRepAlgoAPI_Fuse(plate, boss).Shape());
    unify.Build();
    TopoShape base(unify.Shape(), 1L);
    for (const auto& edge : edgesAtHeight(base.getShape(), 9)) {
        if (BRepAdaptor_Curve(TopoDS::Edge(edge)).GetType() == GeomAbs_Circle) {
            arcs.emplace_back(edge);
        }
    }
    return base;
}

/// A plate 40 x 20 x 3 with a rail along x on its top: the rail's near wall at y = 9.528, its far
/// wall at 9.528 + width, its top at z = 4 (ops#888 A1, the oracle's model)
TopoDS_Shape plateWithARail(double width)
{
    const double wall = 9.528;
    return profileAlongX(
        {{0, 0}, {20, 0}, {20, 3}, {wall + width, 3}, {wall + width, 4}, {wall, 4}, {wall, 3}, {0, 3}},
        40
    );
}
}  // namespace

TEST_F(FilletFallbackTest, arcEndPlaneAsOnshape)
{
    // The section reaches in to radius 6, inside the plane's distance 8: the cone or torus runs on
    // across the plane, which cuts it (the top a whole disc of r 6, 10 faces). OCCT builds this one,
    // so the construction is forced with the wider scope; Onshape's values, evVolume HIGH
    std::vector<TopoShape> arcs;
    TopoShape base = chordBoss(arcs);
    ASSERT_EQ(arcs.size(), 1U);
    EXPECT_NEAR(volume(base.getShape()), 4486.85493, 1e-4);
    struct Case
    {
        FF::Request request;
        double volume;
        double area;
        double tolerance;
    };
    // GProp's default integration of a trimmed torus is good to about 1e-7 of it here (Python's
    // Shape.Volume and Area, to 3e-8 and 1e-9)
    for (Case c :
         {Case {chamfer(4), 4103.82368, 2376.07238, 1e-4}, Case {fillet(4), 4320.18881, 2429.58734, 1e-3}}) {
        c.request.limitOnly = false;
        c.request.widerScope = true;
        TopoShape built = forced(base, arcs, c.request);
        ASSERT_FALSE(built.isNull());
        EXPECT_TRUE(BRepCheck_Analyzer(built.getShape()).IsValid());
        EXPECT_NEAR(volume(built.getShape()), c.volume, c.tolerance);
        EXPECT_NEAR(area(built.getShape()), c.area, c.tolerance);
        EXPECT_EQ(count(built.getShape(), TopAbs_FACE), 10);
    }
}

TEST_F(FilletFallbackTest, arcEndPlaneOnlyInTheWiderScope)
{
    // Without the wider scope (OCCT built something) the end plane stays outside the construction
    std::vector<TopoShape> arcs;
    TopoShape base = chordBoss(arcs);
    ASSERT_EQ(arcs.size(), 1U);
    FF::Request request = chamfer(4);
    request.limitOnly = false;
    std::string reason;
    EXPECT_TRUE(forced(base, arcs, request, &reason).isNull());
    EXPECT_NE(reason.find("does not contain its axis"), std::string::npos) << reason;
}

TEST_F(FilletFallbackTest, aChamferPastBothFacesOfARailIsTrimmedByThePlateTop)
{
    // ops#888 A1: the rail's near top edge chamfered wider than the rail's top and taller than its
    // wall. Onshape builds it (notes/onshape-facts.md DU1, DU2): the chamfer's plane cuts the rail
    // and ends on the plate top, which grows under it; the plate is not cut. In the rail's section
    // (u from the near wall, d down from the top, w wide) the plane is u + d = c, and the rail
    // keeps u + d >= c, u <= w, d <= 1: (w + 1 - c)^2 / 2 for c > 1, w^2 / 2 + w (1 - c) for
    // w <= c <= 1
    struct Case
    {
        double width;
        double size;
        double volume;  // Onshape's, DU1/DU2
        double area;
        int faces;
        bool pastBoth;  // off both faces: built only with Request::pastBothFaces
    };
    // Closed forms. A1: c 1.5, w 1.056: the far wall keeps 1.056 + 1 - 1.5 = 0.556, the rail keeps
    // 0.556^2 / 2 of its section; the plate top grows to y 10.028. A1b: c 1.0, w 0.9662: the far
    // wall keeps 0.9662, the rail keeps 0.9662^2 / 2; the plane meets the near wall's foot
    auto keptVolume = [](double w, double c) {
        double kept = c > 1 ? std::pow(w + 1 - c, 2) / 2 : w * w / 2 + w * (1 - c);
        return 2400 + 40 * kept;
    };
    auto keptArea = [](double w, double c) {
        // For w <= c <= w + 1: the plate's bottom, sides and ends, its top less the strip the rail
        // still stands on, the far wall, the chamfer's plane and the rail's two ends
        double foot = w - std::max(c - 1, 0.0);         // the rail's width left on the plate top
        double wall = std::min(1.0, w + 1 - c);         // the far wall's height
        double slant = std::sqrt(2.0) * std::min(foot, wall);
        double section = c > 1 ? foot * wall / 2 : w * w / 2 + w * (1 - c);
        return 800 + 2 * 120 + 2 * 60 + (800 - 40 * foot) + 40 * wall + 40 * slant + 2 * section;
    };
    // A1b's strip on the near wall ends exactly on its foot, on its face: built without the flag,
    // the control that the gate moves nothing that builds today
    for (const Case& c : {Case {1.056, 1.5, 2406.18272, 1991.76125, 9, true},
                          Case {0.9662, 1.0, 2418.67085, 2015.59007, 9, false}}) {
        SCOPED_TRACE(c.width);
        EXPECT_NEAR(keptVolume(c.width, c.size), c.volume, 1e-5);
        EXPECT_NEAR(keptArea(c.width, c.size), c.area, 1e-5);
        TopoShape base(plateWithARail(c.width), 1L);
        TopoShape edge = edgeBetween(base, {0, 9.528, 4}, {40, 9.528, 4});
        ASSERT_FALSE(edge.isNull());
        FF::Request request = chamfer(c.size);
        // OCCT fails, so the public path sets pastBothFaces; forced without it, the construction
        // keeps its refusal past both faces (the gate: nothing OCCT builds moves)
        EXPECT_TRUE(occtFails(base, {edge}, request));
        std::string reason;
        TopoShape without = forced(base, {edge}, request, &reason);
        if (c.pastBoth) {
            EXPECT_TRUE(without.isNull());
            EXPECT_NE(reason.find("runs past both its faces"), std::string::npos) << reason;
        }
        else {
            EXPECT_TRUE(exact(without, c.volume)) << reason;
        }
        request.pastBothFaces = true;
        TopoShape result = forced(base, {edge}, request);
        EXPECT_TRUE(exact(result, c.volume));
        EXPECT_NEAR(area(result.getShape()), c.area, 1e-6 * c.area);
        EXPECT_EQ(result.countSubElements("Face"), c.faces);
        // The plate top in front of the rail: one face at z = 3 from y 0 to where the plane meets
        // it (A1: 10.028; A1b: the near wall's foot, 9.528)
        int tops = 0;
        for (const auto& face : result.getSubTopoShapes(TopAbs_FACE)) {
            Bnd_Box box;
            BRepBndLib::Add(face.getShape(), box);
            double xMin, yMin, zMin, xMax, yMax, zMax;
            box.Get(xMin, yMin, zMin, xMax, yMax, zMax);
            if (zMax - zMin < 1e-6 && std::abs(zMin - 3) < 1e-6 && yMin < 1e-6) {
                ++tops;
                EXPECT_NEAR(yMax, 9.528 + std::max(c.size - 1, 0.0), 1e-6);
            }
        }
        EXPECT_EQ(tops, 1);
        // The public path: the same result
        TopoShape built = dressUp(base, {edge}, chamfer(c.size));
        EXPECT_TRUE(exact(built, c.volume));
    }
}

TEST_F(FilletFallbackTest, aChamferPastBothFacesIntoTheAirIsRefused)
{
    // The rail alone (no plate): its strips run off over convex edges on both sides, into the air,
    // and nothing trims the tool. Onshape's dress-ups past their faces keep a strip on one
    // (KP1-KP4) or end on a wall (DU1): refused even where OCCT failed
    TopoShape bar(profileAlongX({{9.528, 3}, {10.584, 3}, {10.584, 4}, {9.528, 4}}, 40), 1L);
    TopoShape edge = edgeBetween(bar, {0, 9.528, 4}, {40, 9.528, 4});
    ASSERT_FALSE(edge.isNull());
    FF::Request request = chamfer(1.5);
    request.pastBothFaces = true;
    std::string reason;
    EXPECT_TRUE(forced(bar, {edge}, request, &reason).isNull());
    EXPECT_NE(reason.find("runs past both its faces"), std::string::npos) << reason;
}

TEST_F(FilletFallbackTest, aRoundPastBothFacesOfARailIsTrimmedByThePlateTop)
{
    // ops#888 A1, Onshape's DU4: the A1 rail's near top edge rounded r 1.2, 1.5 and 2.5, each larger
    // than the rail's top and its wall: Onshape builds them with 9 faces, the round clipped by the
    // far wall and the plate top as the chamfer is. In the rail's section (u from the near wall, d
    // down from the top, w = 1.056 wide, 1 high) the round's axis is at (r, r) and the rail keeps
    // the rectangle's part inside its circle: with t = r - u, d >= r - sqrt(r^2 - t^2) and d <= 1,
    // so t runs from r - w to sqrt(2r - 1) and the section kept is
    // (1 - r) (b - a) + F(b) - F(a), F(t) = (t sqrt(r^2 - t^2) + r^2 asin(t / r)) / 2
    struct Case
    {
        double radius;
        double volume;  // Onshape's, DU4
        double area;
    };
    const double w = 1.056;
    auto keptVolume = [w](double r) {
        double a = std::max(r - w, 0.0);
        double b = std::min(std::sqrt(2 * r - 1), r);
        auto primitive = [r](double t) {
            return (t * std::sqrt(r * r - t * t) + r * r * std::asin(t / r)) / 2;
        };
        return 2400 + 40 * ((1 - r) * (b - a) + primitive(b) - primitive(a));
    };
    for (const Case& c : {Case {1.5, 2423.885333, 2015.52443},
                          Case {1.2, 2429.940191, 2021.16832},
                          Case {2.5, 2406.640403, 1990.87498}}) {
        SCOPED_TRACE(c.radius);
        EXPECT_NEAR(keptVolume(c.radius), c.volume, 1e-6);
        TopoShape base(plateWithARail(w), 1L);
        TopoShape edge = edgeBetween(base, {0, 9.528, 4}, {40, 9.528, 4});
        ASSERT_FALSE(edge.isNull());
        FF::Request request = fillet(c.radius);
        EXPECT_TRUE(occtFails(base, {edge}, request));
        // Without the flag the construction keeps its refusal past both faces
        std::string reason;
        EXPECT_TRUE(forced(base, {edge}, request, &reason).isNull());
        EXPECT_NE(reason.find("runs past both its faces"), std::string::npos) << reason;
        request.pastBothFaces = true;
        TopoShape result = forced(base, {edge}, request, &reason);
        EXPECT_TRUE(exact(result, keptVolume(c.radius))) << reason;
        EXPECT_NEAR(area(result.getShape()), c.area, 1e-6 * c.area);
        EXPECT_EQ(result.countSubElements("Face"), 9);
        // The public path: the same result
        TopoShape built = dressUp(base, {edge}, fillet(c.radius));
        EXPECT_TRUE(exact(built, keptVolume(c.radius)));
    }
}

TEST_F(FilletFallbackTest, aRoundPastBothFacesIntoTheAirIsRefused)
{
    // The rail alone, rounded 1.5: off both faces into the air, nothing trims the tool (as the
    // chamfer's case above)
    TopoShape bar(profileAlongX({{9.528, 3}, {10.584, 3}, {10.584, 4}, {9.528, 4}}, 40), 1L);
    TopoShape edge = edgeBetween(bar, {0, 9.528, 4}, {40, 9.528, 4});
    ASSERT_FALSE(edge.isNull());
    FF::Request request = fillet(1.5);
    request.pastBothFaces = true;
    std::string reason;
    EXPECT_TRUE(forced(bar, {edge}, request, &reason).isNull());
    EXPECT_NE(reason.find("runs past both its faces"), std::string::npos) << reason;
}

namespace
{
/** A plate 40 x 26 x t with a hole about the z axis: radius r at the top, a lip lip deep, then a
 * 45 degree cone widening to r + t - lip at the bottom (an undercut). The plate's side y = -side
 * passes closer to the rim than a chamfer of size c > side - r reaches (ops#898 C)
 */
TopoDS_Shape plateWithAnUndercutHole(double r, double t, double lip, double side)
{
    TopoDS_Shape plate = box(40, 20 + side, t, gp_Pnt(-20, -side, 0));
    BRepBuilderAPI_MakePolygon profile;
    for (auto [x, z] : std::vector<std::pair<double, double>> {
             {0, t + 1},
             {r, t + 1},
             {r, t - lip},
             {r + t - lip, 0},
             {r + t - lip, -1},
             {0, -1}
         }) {
        profile.Add(gp_Pnt(x, 0, z));
    }
    profile.Close();
    TopoDS_Shape hole = BRepPrimAPI_MakeRevol(
                            BRepBuilderAPI_MakeFace(profile.Wire(), Standard_True).Face(),
                            gp_Ax1(gp_Pnt(0, 0, 0), gp::DZ()),
                            2 * pi
    )
                            .Shape();
    ShapeUpgrade_UnifySameDomain unify(BRepAlgoAPI_Cut(plate, hole).Shape());
    unify.Build();
    return unify.Shape();
}
}  // namespace

TEST_F(FilletFallbackTest, aChamferPastBothFacesKeepsItsFarSideOnThePlate)
{
    // ops#898 C (HNY #14 and #16): a hole's rim chamfered wider than its lip is deep, with an
    // undercut cone under the lip, and closer to the plate's side than the chamfer is wide. Both
    // strips run off over convex edges into the air (the lip's foot; the plate's side), so OCCT
    // fails and the construction refused "a dress-up runs past both its faces"; but the strip on
    // the plate keeps its far side on the plate except where it breaks out through the side.
    // Onshape's result there is the plain cut (the rows: area to 1e-6 mm2, volume to 2e-7 of
    // itself). Closed form: in the section, u out from the rim and d down from the top, the
    // chamfer removes u + d <= c of the material, which under the lip is u >= d - lip, so at u it
    // is min(c - u, u + lip) deep; swept round the axis and cut by the plate's side y = -side:
    // the integral over rho in [r, r + c] of min(...) rho phi(rho), phi = 2 pi - 2 acos(side / rho)
    // past the side
    const double r = 5.0;
    const double t = 2.0;
    const double lip = 1.0;
    const double side = 6.2;
    const double c = 1.6;
    TopoShape base(plateWithAnUndercutHole(r, t, lip, side), 1L);
    // The plate less the lip's cylinder and the cone's frustum
    const double outer = r + t - lip;
    const double baseVolume = 40 * (20 + side) * t - pi * r * r * lip
        - pi * (t - lip) / 3 * (r * r + r * outer + outer * outer);
    ASSERT_NEAR(volume(base.getShape()), baseVolume, 1e-6);
    auto depth = [&](double rho) { return std::min(c - (rho - r), rho - r + lip); };
    auto full = [&](double rho) { return depth(rho) * rho * 2 * pi; };
    // Past the side, rho = side + s^2: smooth in s at the side
    auto cut = [&](double s) {
        double rho = side + s * s;
        return depth(rho) * rho * (2 * pi - 2 * std::acos(side / rho)) * 2 * s;
    };
    const double kink = r + (c - lip) / 2;
    const double removed = gaussLegendre(full, r, kink) + gaussLegendre(full, kink, side)
        + gaussLegendre(cut, 0, std::sqrt(r + c - side));
    const double expected = baseVolume - removed;
    std::vector<TopoShape> rim;
    for (const auto& edge : base.getSubTopoShapes(TopAbs_EDGE)) {
        BRepAdaptor_Curve curve(TopoDS::Edge(edge.getShape()));
        if (curve.GetType() == GeomAbs_Circle && std::abs(curve.Circle().Radius() - r) < 1e-9
            && std::abs(curve.Value(curve.FirstParameter()).Z() - t) < 1e-9) {
            rim.push_back(edge);
        }
    }
    ASSERT_FALSE(rim.empty());
    FF::Request request = chamfer(c);
    EXPECT_TRUE(occtFails(base, rim, request));
    // Without the flag the construction keeps its refusal past both faces
    std::string reason;
    EXPECT_TRUE(forced(base, rim, request, &reason).isNull());
    EXPECT_NE(reason.find("runs past both its faces"), std::string::npos) << reason;
    request.pastBothFaces = true;
    TopoShape result = forced(base, rim, request, &reason);
    EXPECT_TRUE(exact(result, expected)) << reason;
    // The plate's six faces, the chamfer's cone and the undercut's: the lip's wall is gone
    EXPECT_EQ(result.countSubElements("Face"), 8);
    // The public path: the same result
    EXPECT_TRUE(exact(dressUp(base, rim, chamfer(c)), expected));
    // A round there stays refused until Onshape's is known (ops#898 C: chamfers only)
    FF::Request round = fillet(c);
    round.pastBothFaces = true;
    EXPECT_TRUE(forced(base, rim, round, &reason).isNull());
    EXPECT_NE(reason.find("runs past both its faces"), std::string::npos) << reason;
}

// ops#1374: the map of what a vertex mitre replaced (Data::MakerReplacements), noted by
// makeElementFillet and kept by a fillet feature for the exact shape it set (MitreRecord).
// FilletNotchCrease's notch: a gable slab (ridge along x at z 2.5) fused with the square peg
// |x| + |y| <= 10. The peg's corners (10, 0, 2.5) and (-10, 0, 2.5) sit on the ridge, each a
// 4-edge vertex where two of the 4 picked peg|roof edges meet: PR 646 mitres both.

namespace
{

TopoShape namedNotch(std::vector<TopoShape>& pegEdges)
{
    TopoDS_Shape slab = BRepBuilderAPI_Transform(
                            profileAlongX({{-50, -20}, {50, -20}, {50, 0}, {0, 2.5}, {-50, 0}}, 100),
                            [] {
                                gp_Trsf move;
                                move.SetTranslation(gp_Vec(-50, 0, 0));
                                return move;
                            }(),
                            Standard_True
    )
                            .Shape();
    BRepBuilderAPI_MakePolygon square;
    square.Add(gp_Pnt(10, 0, -5));
    square.Add(gp_Pnt(0, 10, -5));
    square.Add(gp_Pnt(-10, 0, -5));
    square.Add(gp_Pnt(0, -10, -5));
    square.Close();
    TopoDS_Shape peg = BRepPrimAPI_MakePrism(
                           BRepBuilderAPI_MakeFace(square.Wire(), Standard_True).Face(),
                           gp_Vec(0, 0, 45)
    )
                           .Shape();
    TopoShape notch(1L);
    notch.makeElementFuse({TopoShape(slab, 2L), TopoShape(peg, 3L)});
    notch = notch.makeElementRefine();
    pegEdges = {
        edgeBetween(notch, {10, 0, 2.5}, {0, 10, 2}),
        edgeBetween(notch, {0, 10, 2}, {-10, 0, 2.5}),
        edgeBetween(notch, {-10, 0, 2.5}, {0, -10, 2}),
        edgeBetween(notch, {0, -10, 2}, {10, 0, 2.5})
    };
    return notch;
}

}  // namespace

TEST_F(FilletFallbackTest, mitreMapNamesTheMitredVerticesAndTheirEdges)
{
    std::vector<TopoShape> edges;
    TopoShape notch = namedNotch(edges);
    ASSERT_FALSE(notch.getElementMap().empty());
    FF::takeMitred();
    TopoShape result(4L);
    result.makeElementFillet(notch, edges, 5, 5);
    ASSERT_FALSE(result.isNull());
    auto map = FF::takeMitred();
    ASSERT_TRUE(map);
    // The note is taken once
    EXPECT_FALSE(FF::takeMitred());
    // The two ridge corners, each with its plain names and the names of its two picked edges
    ASSERT_EQ(map->vertices.size(), 2U);
    std::set<std::string> allEdges;
    for (const auto& vertex : map->vertices) {
        EXPECT_FALSE(vertex.names.empty());
        for (const auto& name : vertex.names) {
            EXPECT_EQ(name.find(Data::NameTable::Marker), std::string::npos) << name;
        }
        EXPECT_GE(vertex.edges.size(), 2U);
        allEdges.insert(vertex.edges.begin(), vertex.edges.end());
    }
    // Each picked edge meets one ridge corner, (0, +-10, 2) are not mitred: 4 edges in all
    EXPECT_GE(allEdges.size(), 4U);
    EXPECT_NE(map->vertices[0].names, map->vertices[1].names);
}

TEST_F(FilletFallbackTest, mitreMapIsClearedByAFilletThatMitresNothing)
{
    std::vector<TopoShape> edges;
    TopoShape notch = namedNotch(edges);
    TopoShape mitred(4L);
    mitred.makeElementFillet(notch, edges, 5, 5);
    // A second call without a mitre replaces the first one's note, which nobody took
    TopoShape plain(5L);
    plain.makeElementFillet(notch, {edges[0]}, 5, 5);
    EXPECT_FALSE(FF::takeMitred());
}

TEST_F(FilletFallbackTest, mitreRecordHoldsOnlyForItsShape)
{
    auto map = std::make_shared<Data::MakerReplacements>();
    map->vertices.push_back({{"Vertex1;:H2,V"}, {"Edge1;:H2,E"}});
    TopoDS_Shape kept = box(1, 1, 1);
    FF::MitreRecord record;
    EXPECT_EQ(record.validFor(kept), nullptr);
    record.set(map, kept);
    EXPECT_EQ(record.validFor(kept), map.get());
    // Another build of the same box (an undo, a file open, a recompute): no map
    EXPECT_EQ(record.validFor(box(1, 1, 1)), nullptr);
    EXPECT_EQ(record.validFor(TopoDS_Shape()), nullptr);
    record.clear();
    EXPECT_EQ(record.validFor(kept), nullptr);
}
// NOLINTEND(readability-magic-numbers,cppcoreguidelines-avoid-magic-numbers)

// ops#941: a fillet's mitre corner, a line's and an arc's concave rounds meeting past a corner
// (notes/fillet-corner-mitre-941.md). The model: a plate under z 0 with one ring-sector lobe on it,
// between radii r1 and r2, from angle a0 to a1 (degrees), 2 high; the line at a0 may lean by lean
// radians (its outer end turned about the axis)
namespace
{

TopoDS_Shape lobeOnPlate(double r1, double r2, double a0, double a1, double lean = 0.0, double hole = 0.0)
{
    auto polar = [](double r, double a) {
        return gp_Pnt(r * std::cos(a), r * std::sin(a), 0);
    };
    const double b0 = a0 * pi / 180;
    const double b1 = a1 * pi / 180;
    const double bm = (b0 + b1) / 2;
    BRepBuilderAPI_MakeWire wire;
    wire.Add(BRepBuilderAPI_MakeEdge(GC_MakeArcOfCircle(polar(r1, b0), polar(r1, bm), polar(r1, b1)).Value()).Edge());
    wire.Add(BRepBuilderAPI_MakeEdge(polar(r1, b1), polar(r2, b1)).Edge());
    wire.Add(BRepBuilderAPI_MakeEdge(GC_MakeArcOfCircle(polar(r2, b1), polar(r2, bm), polar(r2, b0 + lean)).Value())
                 .Edge());
    wire.Add(BRepBuilderAPI_MakeEdge(polar(r2, b0 + lean), polar(r1, b0)).Edge());
    TopoDS_Shape lobe
        = BRepPrimAPI_MakePrism(BRepBuilderAPI_MakeFace(wire.Wire()).Face(), gp_Vec(0, 0, 2)).Shape();
    TopoDS_Shape plate = box(20, 20, 2, gp_Pnt(-10, -10, -2));
    if (hole > 0) {
        // A small hole through the plate past the outer arc's end at a0, under the mitre's piece
        const gp_Pnt at = polar(r2 + 0.5 * hole, b0 - 0.6 * hole / r2);
        plate = BRepAlgoAPI_Cut(
                    plate,
                    BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(at.X(), at.Y(), -3), gp::DZ()), 0.05, 4).Shape()
        )
                    .Shape();
    }
    ShapeUpgrade_UnifySameDomain unify(BRepAlgoAPI_Fuse(plate, lobe).Shape());
    unify.Build();
    return unify.Shape();
}

/// The lobe's foot edges: on the plate (z 0), between the radii
std::vector<TopoDS_Shape> lobeFeet(const TopoDS_Shape& shape, double r1, double r2)
{
    std::vector<TopoDS_Shape> feet;
    TopTools_IndexedMapOfShape edges;
    TopExp::MapShapes(shape, TopAbs_EDGE, edges);
    for (int i = 1; i <= edges.Extent(); ++i) {
        Bnd_Box box;
        BRepBndLib::Add(edges(i), box);
        double x0, y0, z0, x1, y1, z1;
        box.Get(x0, y0, z0, x1, y1, z1);
        TopoDS_Vertex v0, v1;
        TopExp::Vertices(TopoDS::Edge(edges(i)), v0, v1);
        auto rho = [](const TopoDS_Vertex& v) {
            gp_Pnt p = BRep_Tool::Pnt(v);
            return std::hypot(p.X(), p.Y());
        };
        if (std::abs(z0) < 1e-6 && std::abs(z1) < 1e-6 && rho(v0) > r1 - 1e-6 && rho(v0) < r2 + 1e-6
            && rho(v1) > r1 - 1e-6 && rho(v1) < r2 + 1e-6) {
            feet.push_back(edges(i));
        }
    }
    return feet;
}

FF::Request mitreFillet(double r)
{
    FF::Request request;
    request.kind = FF::Kind::Fillet;
    request.size1 = r;
    request.size2 = r;
    return request;
}

std::size_t mitreCorners(const TopoDS_Shape& shape, double r1, double r2, double r)
{
    std::vector<FF::MitreCorner> corners;
    FF::mitreCircleCorner(shape, lobeFeet(shape, r1, r2), mitreFillet(r), &corners);
    return corners.size();
}

}  // namespace

TEST_F(FilletFallbackTest, mitreCornersOfALobe)
{
    // A 60 degree lobe between radii 4 and 5: four mitre corners
    EXPECT_EQ(mitreCorners(lobeOnPlate(4, 5, 15, 75), 4, 5, 0.588), 4u);
    // A chamfer, or a variable radius, has none
    FF::Request chamfer = mitreFillet(0.5);
    chamfer.kind = FF::Kind::Chamfer;
    TopoDS_Shape lobe = lobeOnPlate(4, 5, 15, 75);
    EXPECT_FALSE(FF::mitreCircleCorner(lobe, lobeFeet(lobe, 4, 5), chamfer));
}

TEST_F(FilletFallbackTest, mitreCornersRefused)
{
    // The line at 15 degrees leaning by 1e-3 rad (not normal to the arcs): only the other line's two
    EXPECT_EQ(mitreCorners(lobeOnPlate(4, 5, 15, 75, 1e-3), 4, 5, 0.588), 2u);
    // ... and by 1e-8 rad: within the squareness, all four
    EXPECT_EQ(mitreCorners(lobeOnPlate(4, 5, 15, 75, 1e-8), 4, 5, 0.588), 4u);
    // A 10 degree lobe, r 0.3: the inner mitre's foot (4.65 deg) lies past the sweep's 0.9 x 0.45
    // x 10 deg; the outer one's (3.24 deg) does not
    EXPECT_EQ(mitreCorners(lobeOnPlate(4, 5, 15, 25), 4, 5, 0.3), 2u);
    // An inner arc of radius 1 at r 0.55 (R <= 2 r): only the outer arc's corners
    EXPECT_EQ(mitreCorners(lobeOnPlate(1, 3, 15, 75), 1, 3, 0.55), 2u);
}

TEST_F(FilletFallbackTest, mitreRefusesAPieceOffItsFace)
{
    // A hole through the plate under the outer corner's piece at 15 degrees: the mitre corners'
    // scope refuses the piece's footprint; without the hole it builds
    for (double hole : {0.0, 0.3}) {
        TopoDS_Shape shape = lobeOnPlate(4, 5, 15, 75, 0.0, hole);
        FF::Request request = mitreFillet(0.588);
        request.mitreOnly = true;
        FF::Construction out;
        std::string reason;
        const bool built = FF::construct(shape, lobeFeet(shape, 4, 5), request, out, &reason);
        if (hole == 0.0) {
            EXPECT_TRUE(built) << reason;
        }
        else {
            EXPECT_FALSE(built);
            EXPECT_NE(reason.find("runs off its face"), std::string::npos) << reason;
        }
    }
}

TEST_F(FilletFallbackTest, mitreScopeTakesOnlyWholeLoops)
{
    // The lobe's four feet and one plate edge: refused before any Boolean
    TopoDS_Shape shape = lobeOnPlate(4, 5, 15, 75);
    std::vector<TopoDS_Shape> edges = lobeFeet(shape, 4, 5);
    TopTools_IndexedMapOfShape all;
    TopExp::MapShapes(shape, TopAbs_EDGE, all);
    for (int i = 1; i <= all.Extent(); ++i) {
        Bnd_Box box;
        BRepBndLib::Add(all(i), box);
        if (box.CornerMax().Z() < -1.9) {
            edges.push_back(all(i));
            break;
        }
    }
    FF::Request request = mitreFillet(0.5);
    request.mitreOnly = true;
    FF::Construction out;
    std::string reason;
    EXPECT_FALSE(FF::construct(shape, edges, request, out, &reason));
    EXPECT_NE(reason.find("closed loops"), std::string::npos) << reason;
}

TEST_F(FilletFallbackTest, mitreOffMeasuresEachCornersOwnMitre)
{
    // OCCT's fillet of a lobe at r 0.55, outside its bands: every corner's mitre found, on its
    // rounds and ending on its vertices, and not asked (skeptic 941b, 3)
    TopoDS_Shape shape = lobeOnPlate(4, 5, 15, 75);
    const double r = 0.55;
    std::vector<FF::MitreCorner> corners;
    ASSERT_TRUE(FF::mitreCircleCorner(shape, lobeFeet(shape, 4, 5), mitreFillet(r), &corners));
    ASSERT_EQ(corners.size(), 4u);
    for (const auto& corner : corners) {
        EXPECT_NEAR(corner.top.Z() - corner.at.Z(), r, 1e-12);
    }
    BRepFilletAPI_MakeFillet fillet(shape);
    for (const auto& edge : lobeFeet(shape, 4, 5)) {
        fillet.Add(r, TopoDS::Edge(edge));
    }
    fillet.Build();
    ASSERT_TRUE(fillet.IsDone());
    const FF::MitreOff off = FF::mitreOff(fillet.Shape(), shape, corners, r);
    ASSERT_TRUE(off.found());
    EXPECT_LT(off.rounds, 1e-5);
    EXPECT_LT(off.ends, 1e-6);
    EXPECT_FALSE(FF::mitreAsks(off, r));
    // The base itself has no mitre at its corners: not found, so asked
    EXPECT_FALSE(FF::mitreOff(shape, shape, corners, r).found());
    EXPECT_TRUE(FF::mitreAsks(FF::mitreOff(shape, shape, corners, r), r));
    // A corner whose top lies elsewhere has none of these mitres: the wall arc's contact edge (a
    // cylinder of the arc's radius) and the next corner's mitre don't count for it
    std::vector<FF::MitreCorner> moved = corners;
    moved[0].top.SetZ(moved[0].top.Z() + r);
    EXPECT_FALSE(FF::mitreOff(fillet.Shape(), shape, moved, r).found());
}

TEST_F(FilletFallbackTest, mitreAsksPastTheVisibleFloor)
{
    // ops#941 section 4: ends off their vertices by over 2e-4 r, or points off the rounds by over
    // 1e-3 r, and never under the construction's own threshold; not found is asked
    const double r = 5.0;
    auto off = [](double rounds, double ends) {
        FF::MitreOff value;
        value.rounds = rounds;
        value.ends = ends;
        return value;
    };
    EXPECT_FALSE(FF::mitreAsks(off(9e-4 * r, 0.0), r));
    EXPECT_TRUE(FF::mitreAsks(off(1.1e-3 * r, 0.0), r));
    // A gap within an edge's tolerance (4.2e-5 r measured) is not asked; a band's (7.8e-4 r) is
    EXPECT_FALSE(FF::mitreAsks(off(0.0, 4.2e-5 * r), r));
    EXPECT_FALSE(FF::mitreAsks(off(0.0, 1.9e-4 * r), r));
    EXPECT_TRUE(FF::mitreAsks(off(0.0, 2.1e-4 * r), r));
    EXPECT_TRUE(FF::mitreAsks(off(0.0, 7.8e-4 * r), r));
    EXPECT_TRUE(FF::mitreAsks(FF::MitreOff(), r));
    // At r 0.02 the threshold's 1e-5 is the floor of the ends
    EXPECT_FALSE(FF::mitreAsks(off(0.0, 0.9e-5), 0.02));
    EXPECT_TRUE(FF::mitreAsks(off(0.0, 1.1e-5), 0.02));
}

TEST_F(FilletFallbackTest, workerFaultFailsTheCall)
{
    // ops#958: an access violation in the work on KernelBudget's worker fails the call with
    // Base::AccessViolation on the calling thread, and the process goes on (it ended there before,
    // on Windows, macOS and Linux alike)
    auto fault = [](const Message_ProgressRange& /*range*/) {
        int* volatile target = nullptr;
        *target = 1;
    };
    EXPECT_THROW(Part::KernelBudget::run("A fault", fault), Base::AccessViolation);
    // A second fault is caught as the first (the C runtime's action on Windows is used once)
    EXPECT_THROW(Part::KernelBudget::run("A second fault", fault), Base::AccessViolation);
    // The next call on a worker runs as before
    bool ran = false;
    Part::KernelBudget::run("After it", [&ran](const Message_ProgressRange& /*range*/) { ran = true; });
    EXPECT_TRUE(ran);
}

TEST_F(FilletFallbackTest, workerFaultFailsTheFeatureWhenSwallowed)
{
    // review pr958-r1 T1: a caller that catches the fault and builds on (a pattern dropping the
    // instance) still fails its feature, as after a stop by the limit
    auto fault = [](const Message_ProgressRange& /*range*/) {
        int* volatile target = nullptr;
        *target = 1;
    };
    Part::KernelBudget::Scope scope(true);
    try {
        Part::KernelBudget::run("A swallowed fault", fault);
    }
    catch (const Base::Exception&) {
        // swallowed, as FeatureTransformed's reapply does
    }
    EXPECT_NE(scope.fired().find("Illegal storage access"), std::string::npos) << scope.fired();
}

// ops#1221: a read of the null page inside OCCT's fillet maker (ChFi3d reads a null pcurve where it
// repairs a twisted surface) is OCCT's failure, so the exact construction builds the round where
// it fails the feature before. No designed model reaches ChFi3d's read: the read is injected inside
// the guard (KernelBudget::faultNextGuardedBuildForTest()), which proves the guard, not OCCT's frames

TEST_F(FilletFallbackTest, makerNullReadIsOcctFailure)
{
    // A round as wide as its face (filletAsWideAsItsFace), which the construction builds where OCCT
    // fails: a null read is that failure
    TopoShape base(box(30, 4, 20), 1L);
    std::vector<TopoShape> edges {edgeBetween(base, {0, 0, 20}, {30, 0, 20})};
    Part::KernelBudget::Scope scope(true);
    Part::KernelBudget::faultNextGuardedBuildForTest(1);
    TopoShape result;
    EXPECT_NO_THROW(result = dressUp(base, edges, fillet(4)));
    Part::KernelBudget::faultNextGuardedBuildForTest(0);
    EXPECT_TRUE(scope.fired().empty()) << scope.fired();
    ASSERT_FALSE(result.isNull());
    EXPECT_TRUE(exact(result, 2400 - filletSection(4) * 30));
}

TEST_F(FilletFallbackTest, makerNullReadAwayFromTheLimitFailsLoudly)
{
    // Where the construction refuses (a round away from any limit), the feature fails with OCCT's
    // error and the construction's reason, never with the fault's
    TopoShape base(box(10, 10, 10), 1L);
    std::vector<TopoShape> edges {edgeBetween(base, {0, 0, 10}, {10, 0, 10})};
    Part::KernelBudget::Scope scope(true);
    Part::KernelBudget::faultNextGuardedBuildForTest(1);
    try {
        dressUp(base, edges, fillet(2));
        ADD_FAILURE() << "built";
    }
    catch (const Standard_Failure& e) {
        const std::string text = e.GetMessageString() ? e.GetMessageString() : "";
        EXPECT_NE(text.find("null pointer"), std::string::npos) << text;
        EXPECT_NE(text.find("exact construction refused"), std::string::npos) << text;
    }
    Part::KernelBudget::faultNextGuardedBuildForTest(0);
    EXPECT_EQ(scope.fired().find("Illegal storage access"), std::string::npos) << scope.fired();
}

TEST_F(FilletFallbackTest, makerWildFaultFailsTheFeature)
{
    // A fault at any other address (here a page reserved without access) is not a missing object:
    // as before (ops#958), the feature fails
    TopoShape base(box(10, 10, 10), 1L);
    std::vector<TopoShape> edges {edgeBetween(base, {0, 0, 10}, {10, 0, 10})};
    Part::KernelBudget::Scope scope(true);
    Part::KernelBudget::faultNextGuardedBuildForTest(2);
    EXPECT_ANY_THROW(dressUp(base, edges, fillet(2)));
    Part::KernelBudget::faultNextGuardedBuildForTest(0);
    EXPECT_NE(scope.fired().find("Illegal storage access"), std::string::npos) << scope.fired();
}

TEST_F(FilletFallbackTest, nullReadGuardAloneAndAfter)
{
    using Part::KernelBudget::NullRead;
    // On this thread: the build left where it read, OCCT's error thrown
    NullRead outcome = NullRead::None;
    bool built = false;
    Part::KernelBudget::faultNextGuardedBuildForTest(1);
    EXPECT_THROW(
        Part::KernelBudget::buildCatchingNullReads([&built]() { built = true; }, outcome),
        Standard_ProgramError
    );
    EXPECT_EQ(outcome, NullRead::Abandoned);
    EXPECT_FALSE(built);
    // On a worker: the same, its error raised on the calling thread
    outcome = NullRead::None;
    Part::KernelBudget::faultNextGuardedBuildForTest(1);
    EXPECT_THROW(
        Part::KernelBudget::run(
            "A null read",
            [&outcome](const Message_ProgressRange& /*range*/) {
                Part::KernelBudget::buildCatchingNullReads([]() {}, outcome);
            }
        ),
        Standard_ProgramError
    );
    EXPECT_EQ(outcome, NullRead::Abandoned);
    // Nothing read: None, the build run once
    Part::KernelBudget::buildCatchingNullReads([&built]() { built = true; }, outcome);
    EXPECT_EQ(outcome, NullRead::None);
    EXPECT_TRUE(built);
    // A plain fault on a worker still fails the call (ops#958), and OCCT's own fillet still builds
    auto fault = [](const Message_ProgressRange& /*range*/) {
        int* volatile target = nullptr;
        *target = 1;
    };
    EXPECT_THROW(Part::KernelBudget::run("A fault", fault), Base::AccessViolation);
    TopoShape base(box(10, 10, 10), 1L);
    std::vector<TopoShape> edges {edgeBetween(base, {0, 0, 10}, {10, 0, 10})};
    Part::KernelBudget::Scope scope(true);
    TopoShape result = dressUp(base, edges, fillet(2));
    EXPECT_TRUE(scope.fired().empty()) << scope.fired();
    EXPECT_EQ(result.countSubElements("Face"), 7);
    EXPECT_NEAR(volume(result.getShape()), 1000 - filletSection(2) * 10, 1e-9 * 1000);
}

TEST_F(FilletFallbackTest, optionalRunStopsAtItsOwnLimit)
{
    // skeptic 941b, 1: runOptional()'s own limit stops the work and returns false; within it, true
    using namespace std::chrono;
    auto spin = [](double seconds) {
        return [seconds](const Message_ProgressRange& range) {
            const auto until = steady_clock::now() + duration<double>(seconds);
            volatile double x = 0.0;
            while (steady_clock::now() < until && !range.UserBreak()) {
                for (int i = 0; i < 1000; ++i) {
                    x = x + std::sqrt(static_cast<double>(i));
                }
            }
        };
    };
    const auto start = steady_clock::now();
    EXPECT_FALSE(Part::KernelBudget::runOptional("A spin", spin(20.0), 0.3));
    EXPECT_LT(duration<double>(steady_clock::now() - start).count(), 10.0);
    EXPECT_TRUE(Part::KernelBudget::runOptional("A spin", spin(0.05), 5.0));
}

namespace
{

/// ops#1009 (designed, after Old Pheidole dugasi #9): a plate 80 x 40 x 2 (z from -2 to 0) with a
/// ridge on it, x from -5 to 50, its section a trapezoid 6 wide at its foot (y from -3 to 3), 2
/// at its top, 2 high (45 degree sides); and a tongue over the ridge's start, 2 high: the
/// rectangle x from -8 to 6, y from -3 to 3, with a half disc of radius 3 at x = -8, cut off by a
/// vertical cylinder of radius sqrt(409) about (-20, 0), which passes through (0, +-3). The
/// tongue's top chain (line, half circle, line) ends on that cylinder at both free ends
TopoDS_Shape tongueOnARidge()
{
    BRepBuilderAPI_MakePolygon polygon;
    for (auto [y, z] : std::vector<std::pair<double, double>> {{-3, 0}, {3, 0}, {1, 2}, {-1, 2}}) {
        polygon.Add(gp_Pnt(-5, y, z));
    }
    polygon.Close();
    TopoDS_Face section = BRepBuilderAPI_MakeFace(polygon.Wire(), Standard_True).Face();
    TopoDS_Shape ridge = BRepPrimAPI_MakePrism(section, gp_Vec(55, 0, 0)).Shape();
    BRepAlgoAPI_Fuse rounded(
        box(14, 6, 2, gp_Pnt(-8, -3, 0)),
        BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(-8, 0, 0), gp::DZ()), 3, 2).Shape()
    );
    BRepAlgoAPI_Common tongue(
        rounded.Shape(),
        BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(-20, 0, 0), gp::DZ()), std::sqrt(409.0), 2).Shape()
    );
    BRepAlgoAPI_Fuse onPlate(box(80, 40, 2, gp_Pnt(-30, -20, -2)), ridge);
    BRepAlgoAPI_Fuse all(onPlate.Shape(), tongue.Shape());
    ShapeUpgrade_UnifySameDomain unify(all.Shape());
    unify.Build();
    return unify.Shape();
}

int refinedFaces(const TopoDS_Shape& shape)
{
    ShapeUpgrade_UnifySameDomain unify(shape);
    unify.Build();
    return count(unify.Shape(), TopAbs_FACE);
}

}  // namespace

TEST_F(FilletFallbackTest, chamferChainEndsOnCylindersAtTheWallsHeight)
{
    // ops#1009: the tongue's top chain chamfered by its walls' height. OCCT is not done at that
    // limit; the construction refused at the cylinders, and the wedge run on through the part
    // takes one edge only. Onshape (#9's capture) consumes both end patches and the walls, and
    // each chamfer plane is one face with the ridge's side beyond: nothing of the part lies in
    // the wedge run on past each end. Removed: the tongue over the ridge, the ridge's section
    // kept from x = -8, and half a cone frustum (radii 3 and 1, height 2):
    // 6400 + 8 * 58 + 13 pi / 3
    TopoShape base(tongueOnARidge(), 1L);
    ASSERT_EQ(base.countSubElements("Face"), 14);
    auto edges = edgesWhere(base, [](const gp_Pnt& p) {
        return std::abs(p.Z() - 2) < 1e-7 && std::abs(std::abs(p.Y()) - 3) < 1e-7 && p.X() < 1e-7;
    });
    ASSERT_EQ(edges.size(), 3U);
    ASSERT_TRUE(occtFails(base, edges, chamfer(2)));
    const double expected = 6400 + 8 * 58 + 13 * std::numbers::pi / 3;
    TopoShape result = dressUp(base, edges, chamfer(2));
    EXPECT_TRUE(exact(result, expected));
    // Onshape's 10 faces (a cone and 9 planes); unrefined, each chamfer plane is a face of its own
    // beside the coplanar ridge side, as on the planar-end control
    EXPECT_EQ(refinedFaces(result.getShape()), 10);
    // A set: the reversed pick builds the same
    std::vector<TopoShape> reversed(edges.rbegin(), edges.rend());
    EXPECT_TRUE(exact(dressUp(base, reversed, chamfer(2)), expected));
    // Below the limit OCCT builds, as before
    EXPECT_FALSE(occtFails(base, edges, chamfer(1.9)));
}

TEST_F(FilletFallbackTest, roundPastAStripIsCutByTheWallsContinuation)
{
    // ops#898, oracle RB7: a section (0, 0), (20, 0), (20, 20), (W, 20), (1, 10), (0, 10) in the
    // y-z plane, along x 30; the front top edge (y 0, z 10) rounded past the strip z = 10, 1 wide,
    // into the wall rising from (1, 10). Onshape cuts the round off by the wall's own continuation,
    // run on below the foot until it meets the round's circle: the vertical and overhanging walls
    // as before; the wall leaning back 45 deg at r 1.5 keeps the piece past that meeting (-13.879918)
    // and refuses where the continuation misses the circle (r 2, 3: FILLET_FAILED)
    struct Case
    {
        double w;
        double base;
        double r;
        double removed;  // 0: Onshape fails
    };
    for (const auto& c : {Case {1, 11700, 1.5, 14.061721},
                          Case {1, 11700, 2, 23.148909},
                          Case {1, 11700, 3, 43.537769},
                          Case {11, 10200, 1.5, 13.879918},
                          Case {11, 10200, 2, 0},
                          Case {11, 10200, 3, 0},
                          Case {-4, 12450, 1.5, 14.108818},
                          Case {-4, 12450, 2, 23.571077},
                          Case {-4, 12450, 3, 46.634575}}) {
        TopoShape base(
            profileAlongX({{0, 0}, {20, 0}, {20, 20}, {c.w, 20}, {1, 10}, {0, 10}}, 30),
            1L
        );
        ASSERT_NEAR(volume(base.getShape()), c.base, 1e-6);
        TopoShape front = edgeBetween(base, {0, 0, 10}, {30, 0, 10});
        if (c.removed == 0) {
            bool built = false;
            try {
                TopoShape result = dressUp(base, {front}, fillet(c.r));
                built = !result.isNull() && volume(result.getShape()) > 0;
            }
            catch (...) {
            }
            EXPECT_FALSE(built) << c.w << " " << c.r;
            continue;
        }
        TopoShape result = dressUp(base, {front}, fillet(c.r));
        ASSERT_FALSE(result.isNull()) << c.w << " " << c.r;
        EXPECT_NEAR(volume(result.getShape()), c.base - c.removed, 1e-5) << c.w << " " << c.r;
        EXPECT_EQ(result.countSubElements("Face"), 8) << c.w << " " << c.r;
    }
}

TEST_F(FilletFallbackTest, roundPastStripsOnBothFacesIsNotCutAwayWhole)
{
    // ops#1026, review pr1026-r1f: strips on both faces of the edge, each ending at a wall that
    // leans back (the top one RB7's W 6 or W 11, the front one falling 1 over 10 from 0.5 below
    // the edge). Where the top wall's continuation misses the round's circle, the front wall must
    // not trim first and let the top wall cut the whole round away (a notch with no round or
    // chamfer face): it refuses, as before. No oracle covers two walls on different faces
    for (auto [rise, size, round] :
         {std::tuple {5.0, 3.0, true}, std::tuple {5.0, 3.0, false}, std::tuple {10.0, 2.0, true}}) {
        TopoShape base(
            profileAlongX(
                {{20, -10}, {20, 20}, {1 + rise, 20}, {1, 10}, {0, 10}, {0, 9.5}, {-10, 8.5}, {-10, -10}},
                30
            ),
            1L
        );
        TopoShape front = edgeBetween(base, {0, 0, 10}, {30, 0, 10});
        bool built = false;
        try {
            TopoShape result = dressUp(base, {front}, round ? fillet(size) : chamfer(size));
            built = !result.isNull() && volume(result.getShape()) > 0;
        }
        catch (...) {
        }
        EXPECT_FALSE(built) << rise << " " << size << " " << round;
    }
}

TEST_F(FilletFallbackTest, roundPastAStripUnderTwoWallsIsCutByTheMiddleWall)
{
    // ops#1026, oracles RB22 and RB35: RB7's section (0, 0), (20, 0), (20, 20), (w, 20), (s, 10),
    // (0, 10) along x over each stretch, the stretches fused; the front top edge (y 0, z 10) is
    // one edge over x 0..30. W 1 rises straight up, W 6 leans back 26.6 deg, W 11 45 deg, W 16
    // 56.3 deg, W -4 overhangs. On one foot line, Onshape cuts the whole edge by the continuation
    // of the wall whose stretch holds the edge's middle (x 15; where two stretches meet there, the
    // one over 15..30), or, where that one misses the round's circle, by the other's; each stretch
    // loses its length's share. On two foot lines (s 1 and 0.6), each stretch is cut by its own wall
    struct Stretch
    {
        double w;
        double x0;
        double x1;
        double s = 1.0;
    };
    struct Case
    {
        const char* name;
        std::vector<Stretch> stretches;
        bool round;
        double size;
        double removed;  // NaN: Onshape fails
        std::vector<double> perStretch = {};  // empty: each its length's share
    };
    const double fails = std::numeric_limits<double>::quiet_NaN();
    const double w6[] = {13.994095, 22.362287, 29.671771, 30.724084};  // r 1.5, 2, 2.5, 2.6
    const double w11 = 13.879918;  // r 1.5
    // Two walls on different planes meeting exactly at the middle: Onshape builds the row given
    // (RB35: the stretch over 15..30's wall), but what its tie depends on is not known; the
    // fork refuses there (review pr541-r2f, ruling c816) until an oracle settles it
    auto tie = [&](double /*onshape*/) { return fails; };
    const std::vector<Case> cases = {
        // Which wall: the middle's (RB35 1a, 1b, 1c, the moved split, RB22 rerun)
        {"1a W6|W11", {{6, 0, 15}, {11, 15, 30}}, true, 1.5, tie(w11)},
        {"1a W6|W11", {{6, 0, 15}, {11, 15, 30}}, true, 2.0, tie(w6[1])},
        {"RB22 W11|W6", {{11, 0, 15}, {6, 15, 30}}, true, 1.5, tie(w6[0])},
        {"RB22 W11|W6", {{11, 0, 15}, {6, 15, 30}}, true, 2.0, tie(w6[1])},
        {"W11 14|W6", {{11, 0, 14}, {6, 14, 30}}, true, 1.5, w6[0]},
        {"W11 16|W6", {{11, 0, 16}, {6, 16, 30}}, true, 1.5, w11},
        {"1b W11 27|W6", {{11, 0, 27}, {6, 27, 30}}, true, 1.5, w11, {12.491926, 1.387992}},
        {"1b W11 27|W6", {{11, 0, 27}, {6, 27, 30}}, true, 2.0, w6[1]},
        {"1c W6 3|W11", {{6, 0, 3}, {11, 3, 30}}, true, 1.5, w11},
        {"1c W6 3|W11", {{6, 0, 3}, {11, 3, 30}}, true, 2.0, w6[1]},
        {"W11 3|W6", {{11, 0, 3}, {6, 3, 30}}, true, 1.5, w6[0]},
        // An upright or overhanging wall beside a leaning one (RB35 2a, 2b, 2c, each reversed)
        {"2a W1|W11", {{1, 0, 15}, {11, 15, 30}}, true, 1.5, tie(w11)},
        {"2a W1|W11", {{1, 0, 15}, {11, 15, 30}}, true, 2.0, tie(23.148909)},
        {"2a W1|W11", {{1, 0, 15}, {11, 15, 30}}, true, 3.0, tie(43.537769)},
        {"2a W11|W1", {{11, 0, 15}, {1, 15, 30}}, true, 1.5, tie(14.061721)},
        {"2c W-4|W1", {{-4, 0, 15}, {1, 15, 30}}, true, 1.5, tie(14.061721)},
        {"2c W-4|W1", {{-4, 0, 15}, {1, 15, 30}}, true, 2.0, tie(23.148909)},
        {"2c W-4|W1", {{-4, 0, 15}, {1, 15, 30}}, true, 3.0, tie(43.537769)},
        {"2c W1|W-4", {{1, 0, 15}, {-4, 15, 30}}, true, 1.5, tie(14.108818)},
        {"2b W-4|W6", {{-4, 0, 15}, {6, 15, 30}}, true, 1.5, tie(w6[0])},
        {"2b W-4|W6", {{-4, 0, 15}, {6, 15, 30}}, true, 2.0, tie(w6[1])},
        {"2b W-4|W6", {{-4, 0, 15}, {6, 15, 30}}, true, 3.0, tie(46.634575)},
        {"2b W6|W-4", {{6, 0, 15}, {-4, 15, 30}}, true, 1.5, tie(14.108818)},
        // Three stretches: the middle one's wall (RB35 4a, 4b)
        {"4a W11|W6|W11", {{11, 0, 10}, {6, 10, 20}, {11, 20, 30}}, true, 1.5, w6[0]},
        {"4a W11|W6|W11", {{11, 0, 10}, {6, 10, 20}, {11, 20, 30}}, true, 2.0, w6[1]},
        {"4b W6|W11|W6", {{6, 0, 10}, {11, 10, 20}, {6, 20, 30}}, true, 1.5, w11},
        {"4b W6|W11|W6", {{6, 0, 10}, {11, 10, 20}, {6, 20, 30}}, true, 2.0, w6[1]},
        // The middle wall misses the circle and the two either side are as far from the middle:
        // no oracle, the fork refuses (review pr541-r3)
        {"W11|W16|W6", {{11, 0, 10}, {16, 10, 20}, {6, 20, 30}}, true, 1.5, fails},
        {"W6|W16|W11", {{6, 0, 10}, {16, 10, 20}, {11, 20, 30}}, true, 1.5, fails},
        // Where it must refuse, or still builds (RB35 5a, 5b, 5c)
        {"5a W6", {{6, 0, 30}}, true, 2.5, w6[2]},
        {"5a W6", {{6, 0, 30}}, true, 2.6, w6[3]},
        {"5a W6", {{6, 0, 30}}, true, 2.65, fails},
        {"5a W6", {{6, 0, 30}}, true, 2.7, fails},
        {"5b W11|W6", {{11, 0, 15}, {6, 15, 30}}, true, 2.5, tie(w6[2])},
        {"5b W11|W6", {{11, 0, 15}, {6, 15, 30}}, true, 2.6, tie(w6[3])},
        {"5b W11|W6", {{11, 0, 15}, {6, 15, 30}}, true, 2.65, fails},
        {"5b W11|W6", {{11, 0, 15}, {6, 15, 30}}, true, 2.7, fails},
        {"RB22 W11|W6", {{11, 0, 15}, {6, 15, 30}}, true, 3.0, fails},
        // A join fails where the cutting wall's continuation crosses the arc twice and a second
        // crossing lies far from the arc's end (RB35 5c, RB42, RB43), though each wall builds alone
        {"1a W6|W11", {{6, 0, 15}, {11, 15, 30}}, true, 1.55, tie(14.652835)},
        {"1a W6|W11", {{6, 0, 15}, {11, 15, 30}}, true, 1.6, fails},
        {"1a W6|W11", {{6, 0, 15}, {11, 15, 30}}, true, 1.65, fails},
        {"1a W6|W11", {{6, 0, 15}, {11, 15, 30}}, true, 1.7, fails},
        {"2a W1|W11", {{1, 0, 15}, {11, 15, 30}}, true, 1.6, fails},
        {"2a W1|W11", {{1, 0, 15}, {11, 15, 30}}, true, 1.7, fails},
        {"RB22 W11|W6", {{11, 0, 15}, {6, 15, 30}}, true, 2.61, tie(30.809822)},
        {"RB22 W11|W6", {{11, 0, 15}, {6, 15, 30}}, true, 2.615, tie(30.849924)},
        {"W6", {{6, 0, 30}}, true, 2.615, 30.849924},
        {"W16|W6", {{16, 0, 15}, {6, 15, 30}}, true, 1.4, tie(12.356948)},
        {"W16|W6", {{16, 0, 15}, {6, 15, 30}}, true, 1.5, tie(w6[0])},
        {"5c W11|W16", {{11, 0, 15}, {16, 15, 30}}, true, 1.1, tie(7.784952)},
        {"5c W11|W16", {{11, 0, 15}, {16, 15, 30}}, true, 1.2, fails},
        {"5c W11|W16", {{11, 0, 15}, {16, 15, 30}}, true, 1.3, fails},
        {"5c W11|W16", {{11, 0, 15}, {16, 15, 30}}, true, 1.4, fails},
        {"5c W11|W16", {{11, 0, 15}, {16, 15, 30}}, true, 1.7, fails},
        {"5c W16|W11", {{16, 0, 15}, {11, 15, 30}}, true, 1.4, fails},
        {"5c W16|W11", {{16, 0, 15}, {11, 15, 30}}, true, 1.7, fails},
        {"5c W11|W16", {{11, 0, 15}, {16, 15, 30}}, true, 1.5, tie(w11)},
        {"5c W11|W16", {{11, 0, 15}, {16, 15, 30}}, true, 1.75, fails},
        {"5c W16|W11", {{16, 0, 15}, {11, 15, 30}}, true, 1.5, tie(w11)},
        {"5c W16|W11", {{16, 0, 15}, {11, 15, 30}}, true, 1.75, fails},
        // Two foot lines: each stretch its own wall (RB35 3a, 3b)
        {"3a W1 s1|W0.6 s0.6", {{1, 0, 15, 1}, {0.6, 15, 30, 0.6}}, true, 0.8, 4.095115, {2.060178, 2.034938}},
        {"3a W1 s1|W0.6 s0.6", {{1, 0, 15, 1}, {0.6, 15, 30, 0.6}}, true, 1.5, 12.982754, {7.030861, 5.951893}},
        {"3a W1 s1|W0.6 s0.6", {{1, 0, 15, 1}, {0.6, 15, 30, 0.6}}, true, 2.0, 20.709489, {11.574455, 9.135035}},
        {"3b W6 s1|W10.6 s0.6", {{6, 0, 15, 1}, {10.6, 15, 30, 0.6}}, true, 1.5, fails},
        // Chamfers (RB35 6, RB22)
        {"1a W6|W11", {{6, 0, 15}, {11, 15, 30}}, false, 1.5, tie(26.25)},
        {"1a W6|W11", {{6, 0, 15}, {11, 15, 30}}, false, 2.0, fails},
        {"RB22 W11|W6", {{11, 0, 15}, {6, 15, 30}}, false, 1.5, tie(26.25)},
        {"2a W1|W11", {{1, 0, 15}, {11, 15, 30}}, false, 1.5, tie(30)},
        {"2a W1|W11", {{1, 0, 15}, {11, 15, 30}}, false, 2.0, tie(45)},
        {"2b W-4|W6", {{-4, 0, 15}, {6, 15, 30}}, false, 1.5, tie(26.25)},
        {"2b W-4|W6", {{-4, 0, 15}, {6, 15, 30}}, false, 2.0, fails},
        {"3a W1 s1|W0.6 s0.6", {{1, 0, 15, 1}, {0.6, 15, 30, 0.6}}, false, 1.5, 25.8, {15, 10.8}},
        {"3a W1 s1|W0.6 s0.6", {{1, 0, 15, 1}, {0.6, 15, 30, 0.6}}, false, 2.0, 37.8, {22.5, 15.3}},
        {"W11", {{11, 0, 30}}, false, 1.5, fails},
    };
    auto stretch = [](const Stretch& at) {
        TopoDS_Shape prism = profileAlongX(
            {{0, 0}, {20, 0}, {20, 20}, {at.w, 20}, {at.s, 10}, {0, 10}},
            at.x1 - at.x0
        );
        gp_Trsf move;
        move.SetTranslation(gp_Vec(at.x0, 0, 0));
        return prism.Moved(TopLoc_Location(move));
    };
    // Each case twice: as listed, and built mirrored across x 15 from the stretches in reverse
    // order, then mirrored back: the same solid, its front edge running the other way (review
    // pr541-r2f: the tie at the middle must not depend on the edge's direction)
    auto frontRunsUp = [](const TopoShape& base) {
        const TopoDS_Edge front
            = TopoDS::Edge(edgeBetween(base, {0, 0, 10}, {30, 0, 10}).getShape());
        BRepAdaptor_Curve curve(front);
        return curve.Value(curve.LastParameter()).X() > curve.Value(curve.FirstParameter()).X();
    };
    std::vector<bool> directions;
    for (const auto& c : cases) {
        for (bool mirrored : {false, true}) {
        const std::string label = std::string(c.name) + (c.round ? " r " : " chamfer ")
            + std::to_string(c.size) + (mirrored ? " mirrored build" : "");
        auto placed = [&](size_t k) {
            Stretch at = c.stretches[k];
            if (mirrored) {
                at.x0 = 30 - c.stretches[k].x1;
                at.x1 = 30 - c.stretches[k].x0;
            }
            return stretch(at);
        };
        TopoDS_Shape shape = placed(0);
        for (size_t k = 1; k < c.stretches.size(); ++k) {
            BRepAlgoAPI_Fuse fuse(shape, placed(k));
            shape = fuse.Shape();
        }
        ShapeUpgrade_UnifySameDomain unify(shape);
        unify.Build();
        shape = unify.Shape();
        if (mirrored) {
            gp_Trsf mirror;
            mirror.SetMirror(gp_Ax2(gp_Pnt(15, 0, 0), gp_Dir(1, 0, 0)));
            shape = BRepBuilderAPI_Transform(shape, mirror, Standard_True).Shape();
        }
        TopoShape base(shape, 1L);
        if (c.stretches.size() > 1) {
            directions.push_back(frontRunsUp(base));
        }
        TopoShape front = edgeBetween(base, {0, 0, 10}, {30, 0, 10});
        const double before = volume(base.getShape());
        TopoShape result;
        try {
            result = dressUp(base, {front}, c.round ? fillet(c.size) : chamfer(c.size));
        }
        catch (...) {
            result = TopoShape();
        }
        if (std::isnan(c.removed)) {
            EXPECT_TRUE(result.isNull() || volume(result.getShape()) <= 0) << label;
            continue;
        }
        ASSERT_FALSE(result.isNull()) << label;
        EXPECT_NEAR(before - volume(result.getShape()), c.removed, 1e-5) << label;
        for (size_t k = 0; k < c.stretches.size(); ++k) {
            const Stretch& at = c.stretches[k];
            const double share = c.perStretch.empty() ? c.removed * (at.x1 - at.x0) / 30
                                                      : c.perStretch[k];
            TopoDS_Shape over = box(at.x1 - at.x0, 40, 40, gp_Pnt(at.x0, -10, -10));
            const double lost = volume(BRepAlgoAPI_Common(base.getShape(), over).Shape())
                - volume(BRepAlgoAPI_Common(result.getShape(), over).Shape());
            EXPECT_NEAR(lost, share, 1e-5) << label << " stretch " << k;
        }
        }
    }
    // Both edge directions were covered
    EXPECT_NE(std::count(directions.begin(), directions.end(), true), 0);
    EXPECT_NE(std::count(directions.begin(), directions.end(), false), 0);
}

TEST_F(FilletFallbackTest, roundPastTwoWallsOnOneFootLineAndAFrontWallIsNotCutAwayWhole)
{
    // ops#1026, review pr1026-r1b: RB22's two walls on the top strip (W 11 over x 0..15, then W 6
    // or W 16 over x 15..30, one foot line) and a front strip 0.5 high ending at a wall falling 1
    // over 10. The pair must not wait while the front wall trims first and then cut the whole
    // round away (a notch with no round or chamfer face): it refuses, as before. No oracle covers
    // walls on both faces
    auto stretch = [](double w, double x0, double x1) {
        TopoDS_Shape prism = profileAlongX(
            {{20, -10}, {20, 20}, {w, 20}, {1, 10}, {0, 10}, {0, 9.5}, {-10, 8.5}, {-10, -10}},
            x1 - x0
        );
        gp_Trsf move;
        move.SetTranslation(gp_Vec(x0, 0, 0));
        return prism.Moved(TopLoc_Location(move));
    };
    for (auto [second, size, round] :
         {std::tuple {6.0, 3.0, true},
          std::tuple {6.0, 2.5, true},
          std::tuple {6.0, 3.0, false},
          std::tuple {16.0, 2.0, true}}) {
        BRepAlgoAPI_Fuse fuse(stretch(11, 0, 15), stretch(second, 15, 30));
        ShapeUpgrade_UnifySameDomain unify(fuse.Shape());
        unify.Build();
        TopoShape base(unify.Shape(), 1L);
        TopoShape front = edgeBetween(base, {0, 0, 10}, {30, 0, 10});
        bool built = false;
        try {
            TopoShape result = dressUp(base, {front}, round ? fillet(size) : chamfer(size));
            built = !result.isNull() && volume(result.getShape()) > 0;
        }
        catch (...) {
        }
        EXPECT_FALSE(built) << second << " " << size << " " << round;
    }
}

TEST_F(FilletFallbackTest, dressUpWhoseFaceAWallCutsAwayWholeRefuses)
{
    // ops#1026, review pr1026-r1c: RB22's two walls (W 11 over x 0..15, W 6 over x 15..30, one
    // foot line). At chamfer 2, W 6's plane run on (z = 2y + 8) passes through the chamfer's
    // front edge (0, 8): the piece that stays holds no chamfer face, and a notch with no chamfer
    // face must not build. The same with a front wall on W 6's plane under both halves (W 6 |
    // W 11 on top, round 2.6: that wall is on W 6's own surface, so W 6 must not take the pair's
    // path alone). Integration refuses both; no oracle covers them
    auto stretch = [](double w, double x0, double x1, bool frontWall) {
        // RB22's section, or with the front face ending 2 below the edge at a wall on W 6's plane
        std::vector<std::pair<double, double>> section = frontWall
            ? std::vector<std::pair<double, double>> {{20, -10}, {20, 20}, {w, 20}, {1, 10}, {0, 10}, {0, 8}, {-9, -10}}
            : std::vector<std::pair<double, double>> {{0, 0}, {20, 0}, {20, 20}, {w, 20}, {1, 10}, {0, 10}};
        TopoDS_Shape prism = profileAlongX(section, x1 - x0);
        gp_Trsf move;
        move.SetTranslation(gp_Vec(x0, 0, 0));
        return prism.Moved(TopLoc_Location(move));
    };
    for (auto [first, second, frontWall, size, round] :
         {std::tuple {11.0, 6.0, false, 2.0, false},
          std::tuple {6.0, 11.0, true, 2.6, true},
          std::tuple {6.0, 11.0, true, 2.5, true}}) {
        BRepAlgoAPI_Fuse fuse(stretch(first, 0, 15, frontWall), stretch(second, 15, 30, frontWall));
        ShapeUpgrade_UnifySameDomain unify(fuse.Shape());
        unify.Build();
        TopoShape base(unify.Shape(), 1L);
        TopoShape front = edgeBetween(base, {0, 0, 10}, {30, 0, 10});
        bool built = false;
        try {
            TopoShape result = dressUp(base, {front}, round ? fillet(size) : chamfer(size));
            built = !result.isNull() && volume(result.getShape()) > 0;
        }
        catch (...) {
        }
        EXPECT_FALSE(built) << first << " " << second << " " << size << " " << round;
    }
}

// ops#1045: rounds of a straight edge between a plane (or a cylinder along it) and a wall extruded
// along it, a pad's curved side (notes/fillet-extruded-wall-1045.md; sk1126's and sk1045's cases).
// Onshape's round is one cylinder of radius r along the edge, its axis r from both walls on the
// ball's side (RB45, RB48). The expected values are worked out here from the profile's own curves,
// apart from the construction: the ball's centre by bisection, the section's area by the boundary
// integral with Simpson's rule. Onshape's dV is the difference of two volumes of about 3e4 measured
// to about 1e-8 each: it agrees to about 1e-3
// NOLINTBEGIN(readability-magic-numbers,cppcoreguidelines-avoid-magic-numbers)
namespace
{

/// A plane curve: its point and derivative at t
struct PlaneCurve
{
    std::function<gp_XY(double)> point;
    std::function<gp_XY(double)> derivative;
};

/// (cx + ax cos t, cy + by sin t)
PlaneCurve ellipseCurve(double cx, double cy, double ax, double by)
{
    return {
        [=](double t) {
            return gp_XY(cx + ax * std::cos(t), cy + by * std::sin(t));
        },
        [=](double t) {
            return gp_XY(-ax * std::sin(t), by * std::cos(t));
        }
    };
}

PlaneCurve curveOf(const Handle(Geom_Curve)& curve)
{
    return {
        [=](double t) {
            const gp_Pnt p = curve->Value(t);
            return gp_XY(p.X(), p.Y());
        },
        [=](double t) {
            gp_Pnt p;
            gp_Vec d;
            curve->D1(t, p, d);
            return gp_XY(d.X(), d.Y());
        }
    };
}

double crossXY(const gp_XY& u, const gp_XY& v)
{
    return u.X() * v.Y() - u.Y() * v.X();
}

template<typename F>
double simpson(F f, double lo, double hi, int n = 20000)
{
    const double h = (hi - lo) / n;
    double sum = f(lo) + f(hi);
    for (int i = 1; i < n; ++i) {
        sum += f(lo + i * h) * (i % 2 == 1 ? 4 : 2);
    }
    return sum * h / 3;
}

/** The other wall's trace in the profile's plane: a line through a point with the unit normal
 * toward the ball, or a circle about a centre whose ball lies inside (offset R - r) or outside
 */
struct OtherTrace
{
    bool circle = false;
    gp_XY point;   // line: a point of it; circle: its centre
    gp_XY normal;  // line: toward the ball
    double radius = 0.0;
    bool ballInside = true;

    double residual(const gp_XY& centre, double r) const
    {
        if (!circle) {
            return (centre - point).Dot(normal) - r;
        }
        return (centre - point).Modulus() - (ballInside ? radius - r : radius + r);
    }
    gp_XY touch(const gp_XY& centre) const
    {
        if (!circle) {
            return centre - normal * (centre - point).Dot(normal);
        }
        gp_XY d = centre - point;
        return point + d / d.Modulus() * radius;
    }
    /// Twice the boundary integral of (p - o) x dp from the corner o to the touch a along the trace
    double twice(const gp_XY& o, const gp_XY& a) const
    {
        if (!circle) {
            return 0.0;
        }
        const double from = std::atan2((o - point).Y(), (o - point).X());
        const double to = std::atan2((a - point).Y(), (a - point).X());
        const double turn = std::remainder(to - from, 2 * pi);
        return simpson(
            [&](double th) {
                const gp_XY p = point + gp_XY(std::cos(th), std::sin(th)) * radius;
                const gp_XY dp = gp_XY(-std::sin(th), std::cos(th)) * radius;
                return crossXY(p - o, dp);
            },
            from,
            from + turn,
            4000
        );
    }
};

OtherTrace lineTrace(const gp_XY& point, const gp_XY& normal)
{
    OtherTrace t;
    t.point = point;
    t.normal = normal;
    return t;
}

struct ExpectedRound
{
    bool found = false;
    gp_XY centre;
    double area = 0.0;
};

/** The round between the wall's curve from its corner at t0 toward t1 (the ball to its left or
 * right) and the other trace: the first centre from the corner, and the section's area
 */
ExpectedRound expectedRound(
    const PlaneCurve& c,
    double t0,
    double t1,
    bool ballLeft,
    const OtherTrace& other,
    double r
)
{
    auto normal = [&](double t) {
        const gp_XY d = c.derivative(t);
        gp_XY n(-d.Y(), d.X());
        n.Normalize();
        return ballLeft ? n : n.Reversed();
    };
    auto g = [&](double t) {
        return other.residual(c.point(t) + normal(t) * r, r);
    };
    ExpectedRound out;
    const int n = 20000;
    double a = t0 + (t1 - t0) * 1e-9;
    double fa = g(a);
    double ts = 0.0;
    for (int i = 1; i <= n && !out.found; ++i) {
        double b = t0 + (t1 - t0) * i / n;
        const double fb = g(b);
        if ((fa < 0) != (fb < 0)) {
            for (int k = 0; k < 200; ++k) {
                const double m = (a + b) / 2;
                const double fm = g(m);
                if ((fm < 0) == (fa < 0)) {
                    a = m;
                    fa = fm;
                }
                else {
                    b = m;
                }
            }
            ts = (a + b) / 2;
            out.found = true;
        }
        a = b;
        fa = fb;
    }
    if (!out.found) {
        return out;
    }
    const gp_XY o = c.point(t0);
    const gp_XY touchWall = c.point(ts);
    const gp_XY centre = touchWall + normal(ts) * r;
    const gp_XY touchOther = other.touch(centre);
    const double alpha = std::atan2((touchOther - centre).Y(), (touchOther - centre).X());
    const double beta = std::atan2((touchWall - centre).Y(), (touchWall - centre).X());
    const double delta = std::remainder(beta - alpha, 2 * pi);
    const double twice = other.twice(o, touchOther)
        + simpson(
              [&](double th) {
                  const gp_XY p = centre + gp_XY(std::cos(th), std::sin(th)) * r;
                  const gp_XY dp = gp_XY(-std::sin(th), std::cos(th)) * r;
                  return crossXY(p - o, dp);
              },
              alpha,
              alpha + delta,
              4000
          )
        - simpson(
              [&](double t) {
                  return crossXY(c.point(t) - o, c.derivative(t));
              },
              t0,
              ts
          );
    out.centre = centre;
    out.area = std::abs(twice) / 2;
    return out;
}

/// The profile's edges in the plane z 0, padded up by the height
TopoDS_Shape padOf(const std::vector<TopoDS_Edge>& edges, double height)
{
    BRepBuilderAPI_MakeWire wire;
    for (const auto& edge : edges) {
        wire.Add(edge);
    }
    TopoDS_Face face = BRepBuilderAPI_MakeFace(wire.Wire(), Standard_True).Face();
    return BRepPrimAPI_MakePrism(face, gp_Vec(0, 0, height)).Shape();
}

TopoDS_Edge segment(double x0, double y0, double x1, double y1)
{
    return BRepBuilderAPI_MakeEdge(gp_Pnt(x0, y0, 0), gp_Pnt(x1, y1, 0)).Edge();
}

/// An arc of the ellipse about (cx, cy) with the semi-axes ax along x and by along y, from p to q
/// counterclockwise
TopoDS_Edge ellipseArc(double cx, double cy, double ax, double by, gp_Pnt p, gp_Pnt q)
{
    const bool alongX = ax >= by;
    gp_Elips ellipse(
        gp_Ax2(gp_Pnt(cx, cy, 0), gp::DZ(), alongX ? gp::DX() : gp::DY()),
        alongX ? ax : by,
        alongX ? by : ax
    );
    return BRepBuilderAPI_MakeEdge(GC_MakeArcOfEllipse(ellipse, p, q, Standard_True).Value()).Edge();
}

/// sk1126's P1: the plane y 0 and an extruded ellipse meeting at E, (qx, 0), convex
const double qx = 40 + 10 * std::sqrt(1 - 0.75 * 0.75);
const double tE = -std::asin(0.75);  // E on ellipseCurve(40, 15, 10, 20)

TopoDS_Shape p1()
{
    return padOf(
        {segment(0, 0, qx, 0),
         ellipseArc(40, 15, 10, 20, gp_Pnt(qx, 0, 0), gp_Pnt(qx, 30, 0)),
         segment(qx, 30, 0, 30),
         segment(0, 30, 0, 0)},
        20
    );
}

/// The round of P1's E by r, worked out
ExpectedRound p1Round(double r)
{
    return expectedRound(ellipseCurve(40, 15, 10, 20), tE, -tE, true, lineTrace({0, 0}, {0, 1}), r);
}

/// The faces of the result that are cylinders of radius r along z about (x, y)
int cylindersAbout(const TopoShape& result, double r, const gp_XY& axis, double tolerance = 1e-6)
{
    int found = 0;
    for (TopExp_Explorer it(result.getShape(), TopAbs_FACE); it.More(); it.Next()) {
        BRepAdaptor_Surface s(TopoDS::Face(it.Current()));
        if (s.GetType() != GeomAbs_Cylinder || std::abs(s.Cylinder().Radius() - r) > 1e-9) {
            continue;
        }
        const gp_Ax1 a = s.Cylinder().Axis();
        if (a.Direction().IsParallel(gp::DZ(), 1e-9)
            && gp_Lin(a).Distance(gp_Pnt(axis.X(), axis.Y(), 0)) < tolerance) {
            ++found;
        }
    }
    return found;
}

/// A round below the limit too: the construction is asked as where OCCT failed on a wider
/// selection, and as the preference of the extruded wall's round will ask it
FF::Request wallRound(double r)
{
    FF::Request request = fillet(r);
    request.limitOnly = false;
    return request;
}

/// exact(), and the volume the round removes (or adds) as its section by the length, to 1e-6 of
/// itself (exact() compares the whole volume)
testing::AssertionResult changes(const TopoShape& result, double v0, double expected)
{
    auto whole = exact(result, v0 + expected);
    if (!whole) {
        return whole;
    }
    const double change = volume(result.getShape()) - v0;
    if (std::abs(change - expected) > 1e-6 * std::abs(expected) + 1e-9 * v0) {
        return testing::AssertionFailure() << "changed by " << change << ", expected " << expected;
    }
    return testing::AssertionSuccess();
}

TopoDS_Shape unified(const TopoDS_Shape& shape)
{
    ShapeUpgrade_UnifySameDomain unify(shape);
    unify.Build();
    return unify.Shape();
}

}  // namespace

TEST_F(FilletFallbackTest, roundOnAnExtrudedEllipseIsACylinder)
{
    // sk1045 D1 (rows 1-3): P1's E rounded by 2, 0.5 and 5: one cylinder of radius r along E, its
    // axis r from the plane y 0 and on the ellipse's parallel curve at r, 7 faces
    TopoShape base(p1(), 1L);
    const double v0 = volume(base.getShape());
    TopoShape e = edgeBetween(base, {qx, 0, 0}, {qx, 0, 20});
    for (double r : {2.0, 0.5, 5.0}) {
        const ExpectedRound x = p1Round(r);
        ASSERT_TRUE(x.found) << r;
        TopoShape result = forced(base, {e}, wallRound(r));
        EXPECT_TRUE(changes(result, v0, -(x.area * 20))) << r;
        EXPECT_EQ(result.countSubElements("Face"), 7) << r;
        EXPECT_EQ(cylindersAbout(result, r, x.centre), 1) << r;
    }
    // Onshape's (RB45 row 1): dV -5.050154, the axis at (45.4037, 2)
    EXPECT_NEAR(p1Round(2).area * 20, 5.050154, 2e-3);
    EXPECT_NEAR(p1Round(2).centre.X(), 45.4037, 1e-4);
}

TEST_F(FilletFallbackTest, roundOnAnExtrudedSplineIsACylinder)
{
    // sk1045 D2 (row 5): P2, the ellipse replaced by a spline through (46, 0), (50, 15), (46, 30)
    Handle(TColgp_HArray1OfPnt) points = new TColgp_HArray1OfPnt(1, 3);
    points->SetValue(1, gp_Pnt(46, 0, 0));
    points->SetValue(2, gp_Pnt(50, 15, 0));
    points->SetValue(3, gp_Pnt(46, 30, 0));
    GeomAPI_Interpolate interpolate(points, Standard_False, 1e-9);
    interpolate.Perform();
    Handle(Geom_BSplineCurve) spline = interpolate.Curve();
    TopoShape base(
        padOf(
            {segment(0, 0, 46, 0),
             BRepBuilderAPI_MakeEdge(spline).Edge(),
             segment(46, 30, 0, 30),
             segment(0, 30, 0, 0)},
            20
        ),
        1L
    );
    const double v0 = volume(base.getShape());
    TopoShape e = edgeBetween(base, {46, 0, 0}, {46, 0, 20});
    const ExpectedRound x = expectedRound(
        curveOf(spline),
        spline->FirstParameter(),
        spline->LastParameter(),
        true,
        lineTrace({0, 0}, {0, 1}),
        2
    );
    ASSERT_TRUE(x.found);
    TopoShape result = forced(base, {e}, wallRound(2));
    EXPECT_TRUE(changes(result, v0, -(x.area * 20)));
    EXPECT_EQ(result.countSubElements("Face"), 7);
    EXPECT_EQ(cylindersAbout(result, 2, x.centre), 1);
}

TEST_F(FilletFallbackTest, concaveRoundOnAnExtrudedEllipse)
{
    // sk1045 D3 (rows 6-7): P3, P1 on the block x 0..60, y -5..0: E concave, the ball in the air
    // outside the ellipse; the round adds its section
    TopoShape base(unified(BRepAlgoAPI_Fuse(p1(), box(60, 5, 20, gp_Pnt(0, -5, 0))).Shape()), 1L);
    const double v0 = volume(base.getShape());
    TopoShape e = edgeBetween(base, {qx, 0, 0}, {qx, 0, 20});
    for (double r : {2.0, 1.0}) {
        const ExpectedRound x
            = expectedRound(ellipseCurve(40, 15, 10, 20), tE, -tE, false, lineTrace({0, 0}, {0, 1}), r);
        ASSERT_TRUE(x.found) << r;
        TopoShape result = forced(base, {e}, wallRound(r));
        EXPECT_TRUE(changes(result, v0, x.area * 20)) << r;
        EXPECT_EQ(result.countSubElements("Face"), base.countSubElements("Face") + 1) << r;
        EXPECT_EQ(cylindersAbout(result, r, x.centre), 1) << r;
        // Onshape's (RB45 rows 6, 7): dV +43.113903 and +11.892383
        EXPECT_NEAR(x.area * 20, r == 2.0 ? 43.113903 : 11.892383, 2e-3) << r;
    }
}

TEST_F(FilletFallbackTest, roundOnAnExtrudedEllipseWithOtherEdges)
{
    TopoShape base(p1(), 1L);
    const double v0 = volume(base.getShape());
    const ExpectedRound x = p1Round(2);
    ASSERT_TRUE(x.found);
    // sk1045 D7: E and the edge at (0, 0) between two planes
    {
        std::vector<TopoShape> edges {
            edgeBetween(base, {qx, 0, 0}, {qx, 0, 20}),
            edgeBetween(base, {0, 0, 0}, {0, 0, 20})
        };
        TopoShape result = forced(base, edges, wallRound(2));
        EXPECT_TRUE(changes(result, v0, -(x.area * 20 + filletSection(2) * 20)));
        EXPECT_EQ(cylindersAbout(result, 2, x.centre), 1);
    }
    // sk1045 D6 (row 17): the rib x 10..14, y -6..0 on P1; E and the rib's two outer edges: one
    // feature, the rib's pair a full round (Onshape: dV the sum of row 1's and the rib's alone)
    TopoShape ribbed(unified(BRepAlgoAPI_Fuse(p1(), box(4, 6, 20, gp_Pnt(10, -6, 0))).Shape()), 1L);
    const double v1 = volume(ribbed.getShape());
    std::vector<TopoShape> edges {
        edgeBetween(ribbed, {qx, 0, 0}, {qx, 0, 20}),
        edgeBetween(ribbed, {10, -6, 0}, {10, -6, 20}),
        edgeBetween(ribbed, {14, -6, 0}, {14, -6, 20})
    };
    const double expected = v1 - x.area * 20 - 2 * filletSection(2) * 20;
    TopoShape result = forced(ribbed, edges, wallRound(2));
    EXPECT_TRUE(changes(result, v1, expected - v1));
    EXPECT_EQ(cylindersAbout(result, 2, x.centre), 1);
    EXPECT_EQ(cylindersAbout(result, 2, {12, -4}), 1);
    EXPECT_EQ(result.countSubElements("Face"), 11);
    // The public path: the same volume, whichever builds it
    EXPECT_NEAR(volume(dressUp(ribbed, edges, fillet(2)).getShape()), expected, 1e-5);
}

TEST_F(FilletFallbackTest, roundOnAnExtrudedEllipseUnderALocation)
{
    // sk1045 D11: P1 placed by a turn and a move (the faces carry the location)
    gp_Trsf place;
    place.SetRotation(gp_Ax1(gp_Pnt(5, -3, 2), gp_Dir(1, 2, 3)), 0.7);
    gp_Trsf move;
    move.SetTranslation(gp_Vec(-12, 7, 30));
    const gp_Trsf t = move * place;
    TopoShape base(p1().Moved(TopLoc_Location(t)), 1L);
    const double v0 = volume(base.getShape());
    TopoShape e = edgeBetween(base, gp_Pnt(qx, 0, 0).Transformed(t), gp_Pnt(qx, 0, 20).Transformed(t));
    const ExpectedRound x = p1Round(2);
    TopoShape result = forced(base, {e}, wallRound(2));
    EXPECT_TRUE(changes(result, v0, -(x.area * 20)));
    EXPECT_EQ(result.countSubElements("Face"), 7);
    // The cylinder about the moved axis
    int found = 0;
    for (TopExp_Explorer it(result.getShape(), TopAbs_FACE); it.More(); it.Next()) {
        BRepAdaptor_Surface s(TopoDS::Face(it.Current()));
        if (s.GetType() == GeomAbs_Cylinder && std::abs(s.Cylinder().Radius() - 2) < 1e-9
            && gp_Lin(s.Cylinder().Axis())
                    .Distance(gp_Pnt(x.centre.X(), x.centre.Y(), 0).Transformed(t))
                < 1e-6) {
            ++found;
        }
    }
    EXPECT_EQ(found, 1);
}

TEST_F(FilletFallbackTest, roundsOnAnExtrudedEllipseAcrossItsSeam)
{
    // sk1045 D13: the ellipse about (0, 0) with semi-axes 10 and 6, cut by the chord x -6: its
    // arc runs over the ellipse's seam at (10, 0); both chord-end edges rounded by 1
    const double y = 6 * std::sqrt(1 - 0.36);
    TopoShape base(
        padOf({ellipseArc(0, 0, 10, 6, gp_Pnt(-6, -y, 0), gp_Pnt(-6, y, 0)), segment(-6, y, -6, -y)}, 20),
        1L
    );
    const double v0 = volume(base.getShape());
    std::vector<TopoShape> edges {
        edgeBetween(base, {-6, y, 0}, {-6, y, 20}),
        edgeBetween(base, {-6, -y, 0}, {-6, -y, 20})
    };
    // The lower edge: the ellipse from (-6, -y) counterclockwise, the plane x -6 with the ball at
    // x > -6
    const double t0 = std::atan2(-y / 6, -0.6) + 2 * pi;
    const ExpectedRound x
        = expectedRound(ellipseCurve(0, 0, 10, 6), t0, 2 * pi + pi / 2, true, lineTrace({-6, 0}, {1, 0}), 1);
    ASSERT_TRUE(x.found);
    TopoShape result = forced(base, edges, wallRound(1));
    EXPECT_TRUE(changes(result, v0, -(2 * x.area * 20)));
    EXPECT_EQ(cylindersAbout(result, 1, x.centre), 1);
    EXPECT_EQ(cylindersAbout(result, 1, {x.centre.X(), -x.centre.Y()}), 1);
}

TEST_F(FilletFallbackTest, roundBetweenACylinderAndAnExtrudedEllipse)
{
    // sk1045 D9: a disc of radius 10 about (0, 0) cut by the ellipse about (8, 0) with semi-axes
    // 6 and 8 (the region inside both): an edge where the circle meets the ellipse, r 1, the ball
    // inside both. The corners: x^2 + y^2 = 100 on the ellipse
    auto f = [](double x) {
        return 100 - x * x - 64 * (1 - (x - 8) * (x - 8) / 36);
    };
    double a = 2.0;
    double b = 9.99;
    for (int k = 0; k < 200; ++k) {
        const double m = (a + b) / 2;
        if ((f(m) < 0) == (f(a) < 0)) {
            a = m;
        }
        else {
            b = m;
        }
    }
    const double cx = (a + b) / 2;
    const double cy = std::sqrt(100 - cx * cx);
    TopoShape base(
        padOf(
            {BRepBuilderAPI_MakeEdge(
                 GC_MakeArcOfCircle(gp_Pnt(cx, -cy, 0), gp_Pnt(10, 0, 0), gp_Pnt(cx, cy, 0)).Value()
             )
                 .Edge(),
             ellipseArc(8, 0, 6, 8, gp_Pnt(cx, cy, 0), gp_Pnt(cx, -cy, 0))},
            20
        ),
        1L
    );
    const double v0 = volume(base.getShape());
    TopoShape e = edgeBetween(base, {cx, cy, 0}, {cx, cy, 20});
    // From the upper corner along the ellipse counterclockwise (the ball to its left), the
    // circle's ball inside it
    OtherTrace circle;
    circle.circle = true;
    circle.point = gp_XY(0, 0);
    circle.radius = 10;
    circle.ballInside = true;
    const double t0 = std::atan2(cy / 8, (cx - 8) / 6);
    const ExpectedRound x = expectedRound(ellipseCurve(8, 0, 6, 8), t0, 2 * pi - t0, true, circle, 1);
    ASSERT_TRUE(x.found);
    TopoShape result = forced(base, {e}, wallRound(1));
    EXPECT_TRUE(changes(result, v0, -(x.area * 20)));
    EXPECT_EQ(cylindersAbout(result, 1, x.centre), 1);
}

TEST_F(FilletFallbackTest, roundOnAnExtrudedEllipsePastANarrowStrip)
{
    // sk1045 D5 (rows 13-16) and D5c: P1 with a groove (x qx - w - 5 .. qx - w, y 0..3) or a boss
    // (the same x, y -3..0) leaving a strip of the plane y 0 w wide beside E. Wider than the
    // round's setback (qx less its axis's x, 1.2107 at r 2) the result is D1's; narrower, the
    // same cylinder runs on past the strip and is cut off by the groove's or the boss's wall plane
    // x qx - w (Onshape, RB48 rows 14, 16: one face fewer, the section beyond the plane kept)
    const ExpectedRound x = p1Round(2);
    ASSERT_TRUE(x.found);
    for (bool groove : {true, false}) {
        for (double w : {1.5, 1.0, 1.19}) {
            const TopoDS_Shape block = box(5, 3, 20, gp_Pnt(qx - w - 5, groove ? 0 : -3, 0));
            const TopoDS_Shape shape = groove ? BRepAlgoAPI_Cut(p1(), block).Shape()
                                              : BRepAlgoAPI_Fuse(p1(), block).Shape();
            TopoShape base(unified(shape), 1L);
            const double v0 = volume(base.getShape());
            const int faces = base.countSubElements("Face");
            // The section beyond the wall plane: under the arc, from its foot to the plane
            const double d = std::max(0.0, (qx - w) - x.centre.X());
            const double beyond = 2 * d - (d / 2 * std::sqrt(4 - d * d) + 2 * std::asin(d / 2));
            TopoShape e = edgeBetween(base, {qx, 0, 0}, {qx, 0, 20});
            std::string reason;
            TopoShape result = forced(base, {e}, wallRound(2), &reason);
            ASSERT_FALSE(result.isNull()) << groove << " " << w << ": " << reason;
            EXPECT_TRUE(changes(result, v0, -((x.area - beyond) * 20))) << groove << " " << w;
            EXPECT_EQ(result.countSubElements("Face"), faces + (d > 0 ? 0 : 1)) << groove << " " << w;
            EXPECT_EQ(cylindersAbout(result, 2, x.centre), 1) << groove << " " << w;
        }
    }
}

TEST_F(FilletFallbackTest, roundOnAnExtrudedWallRefusals)
{
    std::string reason;
    // sk1045 N1: the ellipse about (0, 0) with semi-axes 20 and by, kept for y >= -1; E at its
    // right end, between the plane y -1 and the wall near the nose (curvature radius by^2 / 20)
    auto nose = [](double by) {
        const double xe = 20 * std::sqrt(1 - 1 / (by * by));
        return std::pair {
            padOf(
                {segment(-xe, -1, xe, -1), ellipseArc(0, 0, 20, by, gp_Pnt(xe, -1, 0), gp_Pnt(-xe, -1, 0))},
                20
            ),
            xe
        };
    };
    {
        auto [shape, xe] = nose(5);
        TopoShape base(shape, 1L);
        const double v0 = volume(base.getShape());
        TopoShape e = edgeBetween(base, {xe, -1, 0}, {xe, -1, 20});
        // r 1.2 fits the nose (1.25): the axis rule
        const double t0 = std::asin(-1.0 / 5);
        const ExpectedRound x
            = expectedRound(ellipseCurve(0, 0, 20, 5), t0, pi - t0, true, lineTrace({0, -1}, {0, 1}), 1.2);
        ASSERT_TRUE(x.found);
        TopoShape result = forced(base, {e}, wallRound(1.2));
        EXPECT_TRUE(changes(result, v0, -(x.area * 20)));
        EXPECT_EQ(cylindersAbout(result, 1.2, x.centre), 1);
        // r 2 is above the nose's curvature radius: refused (not measured against Onshape)
        EXPECT_TRUE(forced(base, {e}, wallRound(2), &reason).isNull());
        EXPECT_FALSE(reason.empty());
    }
    {
        // sk1045 U1: the semi-axis along y 1.5, r 2: no ball fits
        auto [shape, xe] = nose(1.5);
        TopoShape base(shape, 1L);
        TopoShape e = edgeBetween(base, {xe, -1, 0}, {xe, -1, 20});
        EXPECT_TRUE(forced(base, {e}, wallRound(2), &reason).isNull());
        EXPECT_FALSE(reason.empty());
    }
    TopoShape base(p1(), 1L);
    TopoShape e = edgeBetween(base, {qx, 0, 0}, {qx, 0, 20});
    // sk1045 U3: a chamfer of E is not measured: refused by name, equal or two distances
    for (double second : {1.0, 1.5}) {
        FF::Request chamfer;
        chamfer.kind = FF::Kind::Chamfer;
        chamfer.size1 = 1;
        chamfer.size2 = second;
        EXPECT_TRUE(forced(base, {e}, chamfer, &reason).isNull());
        EXPECT_NE(reason.find("chamfer of a straight edge on an extruded wall"), std::string::npos)
            << reason;
    }
    // sk1045 U8: an ellipse tangent to the plane at E: a smooth edge
    {
        TopoShape smooth(
            padOf(
                {segment(0, 0, 40, 0),
                 ellipseArc(40, 20, 10, 20, gp_Pnt(40, 0, 0), gp_Pnt(40, 40, 0)),
                 segment(40, 40, 0, 40),
                 segment(0, 40, 0, 0)},
                20
            ),
            1L
        );
        TopoShape edge = edgeBetween(smooth, {40, 0, 0}, {40, 0, 20});
        EXPECT_TRUE(forced(smooth, {edge}, wallRound(2), &reason).isNull());
        EXPECT_NE(reason.find("smooth edge"), std::string::npos) << reason;
    }
    // Two extruded walls (a lens of two ellipses, sk1045 D9's first pair): OCCT's
    {
        const double xl = 10 * std::sqrt(0.75);
        TopoShape lens(
            padOf(
                {ellipseArc(0, -3, 10, 6, gp_Pnt(xl, 0, 0), gp_Pnt(-xl, 0, 0)),
                 ellipseArc(0, 3, 10, 6, gp_Pnt(-xl, 0, 0), gp_Pnt(xl, 0, 0))},
                20
            ),
            1L
        );
        TopoShape edge = edgeBetween(lens, {xl, 0, 0}, {xl, 0, 20});
        EXPECT_TRUE(forced(lens, {edge}, wallRound(1), &reason).isNull());
        EXPECT_NE(reason.find("two extruded walls"), std::string::npos) << reason;
    }
    // sk1045 U2 (rows 8-9): a cone's generator is not covered (Onshape's round there is
    // free-form); E is, unless extruded walls are left out (the split by coverage's second ask)
    {
        TopoDS_Shape cone = BRepPrimAPI_MakeCone(12, 8, 20).Shape();
        TopoShape half(BRepAlgoAPI_Common(cone, box(30, 30, 30, gp_Pnt(-15, 0, -5))).Shape(), 1L);
        TopoShape edge = edgeBetween(half, {12, 0, 0}, {8, 0, 20});
        EXPECT_EQ(FF::coveredEdges(half.getShape(), {edge.getShape()}, fillet(2)), std::vector<bool> {false});
        EXPECT_EQ(FF::coveredEdges(base.getShape(), {e.getShape()}, fillet(2)), std::vector<bool> {true});
        EXPECT_EQ(
            FF::coveredEdges(base.getShape(), {e.getShape()}, fillet(2), false),
            std::vector<bool> {false}
        );
    }
}
// NOLINTEND(readability-magic-numbers,cppcoreguidelines-avoid-magic-numbers)

// ops#1045, the preference (betweenPrisms()): a round whose every edge lies on a wall extruded along
// it is built by the construction first, below the limit too, through the public path; a refusal
// falls back to OCCT. A plane and a cylinder along the edge stay OCCT's (its round there is a
// cylinder already)
// NOLINTBEGIN(readability-magic-numbers,cppcoreguidelines-avoid-magic-numbers)
TEST_F(FilletFallbackTest, roundOnAnExtrudedWallIsPreferred)
{
    TopoShape base(p1(), 1L);
    const double v0 = volume(base.getShape());
    TopoShape e = edgeBetween(base, {qx, 0, 0}, {qx, 0, 20});
    EXPECT_TRUE(FF::preferConstruction(base.getShape(), {e.getShape()}, fillet(2)));
    for (double r : {2.0, 0.5}) {
        const ExpectedRound x = p1Round(r);
        TopoShape result = dressUp(base, {e}, fillet(r));
        EXPECT_TRUE(changes(result, v0, -(x.area * 20))) << r;
        EXPECT_EQ(result.countSubElements("Face"), 7) << r;
        EXPECT_EQ(cylindersAbout(result, r, x.centre), 1) << r;
    }
    // The concave edge (P3)
    TopoShape p3(unified(BRepAlgoAPI_Fuse(p1(), box(60, 5, 20, gp_Pnt(0, -5, 0))).Shape()), 1L);
    TopoShape concave = edgeBetween(p3, {qx, 0, 0}, {qx, 0, 20});
    const ExpectedRound x
        = expectedRound(ellipseCurve(40, 15, 10, 20), tE, -tE, false, lineTrace({0, 0}, {0, 1}), 2);
    TopoShape fill = dressUp(p3, {concave}, fillet(2));
    EXPECT_TRUE(changes(fill, volume(p3.getShape()), x.area * 20));
    EXPECT_EQ(cylindersAbout(fill, 2, x.centre), 1);
    // A refusal (N1 at r 2, above the nose's curvature) is not preferred away: OCCT's, or its error,
    // as before
    {
        const double xe = 20 * std::sqrt(1 - 1.0 / 25);
        TopoShape nose(
            padOf({segment(-xe, -1, xe, -1), ellipseArc(0, 0, 20, 5, gp_Pnt(xe, -1, 0), gp_Pnt(-xe, -1, 0))}, 20),
            1L
        );
        TopoShape edge = edgeBetween(nose, {xe, -1, 0}, {xe, -1, 20});
        EXPECT_TRUE(FF::preferConstruction(nose.getShape(), {edge.getShape()}, fillet(2)));
        std::string reason;
        EXPECT_TRUE(forced(nose, {edge}, fillet(2), &reason).isNull());
        bool occt = !occtFilletFails(nose, {edge}, 2, 2);
        bool built = false;
        try {
            built = !dressUp(nose, {edge}, fillet(2)).isNull();
        }
        catch (...) {
        }
        EXPECT_EQ(built, occt);
    }
    // All of the selection: E with a plane-plane edge stays OCCT's (sk1045 change 6, case D7)
    TopoShape corner = edgeBetween(base, {0, 0, 0}, {0, 0, 20});
    EXPECT_FALSE(FF::preferConstruction(base.getShape(), {e.getShape(), corner.getShape()}, fillet(2)));
    // A plane and a cylinder along the edge: not preferred
    TopoShape quarter(
        padOf(
            {segment(0, 0, 10, 0),
             BRepBuilderAPI_MakeEdge(GC_MakeArcOfCircle(gp_Pnt(10, 0, 0), gp_Pnt(10 * std::cos(pi / 4), 10 * std::sin(pi / 4), 0), gp_Pnt(0, 10, 0)).Value()).Edge(),
             segment(0, 10, 0, 0)},
            20
        ),
        1L
    );
    TopoShape onCylinder = edgeBetween(quarter, {10, 0, 0}, {10, 0, 20});
    EXPECT_FALSE(FF::preferConstruction(quarter.getShape(), {onCylinder.getShape()}, fillet(2)));
}

// ops#1303 step 8: the dress-up contract's verdict (notes/fillet-contract-design.md sections 2, 7,
// 13). A box's edge rounded by r reads at the floor; measured as a round of 1.05 r its ball is off
// by about 0.05 r and is caught.
TEST_F(FilletFallbackTest, contractVerdictOnABoxEdge)
{
    TopoShape base(box(30, 20, 10), 1L);
    std::vector<TopoShape> edges {edgeBetween(base, {0, 0, 10}, {30, 0, 10})};
    TopoShape result;
    result.makeElementFillet(base, edges, 2, 2);
    ASSERT_FALSE(result.isNull());
    // What the outermost makeElementFillet left is the feature's verdict: met
    EXPECT_EQ(FF::contractUnmet(result.getShape()), "");
    const std::vector<TopoDS_Shape> contour {edges.front().getShape()};
    const std::string right
        = FF::contractMeasure(result.getShape(), base.getShape(), contour, true, 2, 2, -1);
    EXPECT_TRUE(FF::contractVerdict(right, 2).empty()) << right;
    const std::string wrong
        = FF::contractMeasure(result.getShape(), base.getShape(), contour, true, 2.1, 2.1, -1);
    const auto why = FF::contractVerdict(wrong, 2.1);
    EXPECT_NE(std::find(why.begin(), why.end(), "ball"), why.end()) << wrong;
    // A chamfer after it leaves nothing for the fillet's verdict
    result.makeElementFillet(base, edges, 2, 2);
    TopoShape chamfered;
    chamfered.makeElementChamfer(base, edges, Part::ChamferType::equalDistance, 2, 2);
    EXPECT_EQ(FF::contractUnmet(result.getShape()), "");
}

// The hang of ops#1471: where the caller has checked the whole result, contractMeasure() doesn't check
// it again. Without that an invalid solid away from the round, whose faces the narrowed check skips
// (the base has them too), is told as a disagreement.
TEST_F(FilletFallbackTest, contractMeasureWholeChecked)
{
    TopoShape base(box(30, 20, 10), 1L);
    std::vector<TopoShape> edges {edgeBetween(base, {0, 0, 10}, {30, 0, 10})};
    TopoShape result;
    result.makeElementFillet(base, edges, 2, 2);
    ASSERT_FALSE(result.isNull());
    const std::vector<TopoDS_Shape> contour {edges.front().getShape()};
    BRep_Builder builder;
    const auto validity = [&](const TopoDS_Shape& other, bool wholeChecked) {
        const auto with = [&](const TopoDS_Shape& solid) {
            TopoDS_Compound both;
            builder.MakeCompound(both);
            builder.Add(both, solid);
            builder.Add(both, other);
            return both;
        };
        const std::string line = FF::contractMeasure(
            with(result.getShape()),
            with(base.getShape()),
            contour,
            true,
            2,
            2,
            -1,
            {},
            wholeChecked
        );
        return line.substr(0, line.find('\t', line.find('\t', line.find('\t') + 1) + 1));
    };
    const TopoDS_Shape good = BRepPrimAPI_MakeBox(gp_Pnt(100, 0, 0), 5, 5, 5).Shape();
    EXPECT_EQ(validity(good, false), "valid\tvalid\tagree");
    EXPECT_EQ(validity(good, true), "valid\tvalid\tagree");
    // A corner moved off its edges' ends
    const TopoDS_Shape bad = BRepPrimAPI_MakeBox(gp_Pnt(200, 0, 0), 5, 5, 5).Shape();
    const TopoDS_Vertex corner = TopoDS::Vertex(TopExp_Explorer(bad, TopAbs_VERTEX).Current());
    const gp_Pnt at = BRep_Tool::Pnt(corner);
    builder.UpdateVertex(corner, gp_Pnt(at.X(), at.Y(), at.Z() + 0.5), 1e-7);
    EXPECT_EQ(validity(bad, false), "valid\tinvalid\tDISAGREE");
    EXPECT_EQ(validity(bad, true), "valid\tvalid\tagree");
}

// The verdict reuses the caller's check only for the very shape it is given: where it measures the
// solids alone (a loose edge beside them left out), that is another shape, and it is checked.
TEST_F(FilletFallbackTest, contractUnmetChecksWhatItWasNotGiven)
{
    TopoShape base(box(30, 20, 10), 1L);
    std::vector<TopoShape> edges {edgeBetween(base, {0, 0, 10}, {30, 0, 10})};
    const auto calls = [] {
        long reused = 0;
        long checked = 0;
        for (const auto& step : Part::KernelBudget::stepTimes(true)) {
            reused += step.name == "contract.wholeReused" ? step.calls : 0;
            checked += step.name == "contract.wholeCheck" ? step.calls : 0;
        }
        return std::pair {reused, checked};
    };
    TopoShape result;
    result.makeElementFillet(base, edges, 2, 2);
    calls();
    EXPECT_EQ(FF::contractUnmet(result.getShape()), "");
    EXPECT_EQ(calls(), (std::pair {1L, 0L}));
    result.makeElementFillet(base, edges, 2, 2);
    BRep_Builder builder;
    TopoDS_Compound withEdge;
    builder.MakeCompound(withEdge);
    builder.Add(withEdge, result.getShape());
    builder.Add(withEdge, BRepBuilderAPI_MakeEdge(gp_Pnt(100, 0, 0), gp_Pnt(110, 0, 0)).Edge());
    calls();
    EXPECT_EQ(FF::contractUnmet(withEdge), "");
    EXPECT_EQ(calls(), (std::pair {0L, 1L}));
}

// The verdict's rules on lines as contractMeasure() writes them (fields in its order)
TEST_F(FilletFallbackTest, contractVerdictRules)
{
    // narrow, full, agree, solids, edges, contour, dV, exact, expected, rho, eps, sign,
    // owned/one-rail/unowned, area, rails, exempt, side, angle, centre, ball, foreign, section,
    // modelled, cross, approximated centre/ball
    auto line = [](const std::string& contour,
                   double rho,
                   const std::string& own,
                   double angle,
                   double centre,
                   const std::string& approx,
                   const std::string& section = "straight") {
        std::ostringstream out;
        out << "valid\tvalid\tagree\t1\t4\t" << contour << "\t-1\texact\t-1\t" << rho
            << "\t0\tright\t" << own << "\t0\t8/40/0\t0\t0\t" << angle << "@Edge3\t" << centre
            << "\t0\t0\t" << section << "\t0\t0\t" << approx;
        return out.str();
    };
    using V = std::vector<std::string>;
    EXPECT_EQ(FF::contractVerdict(line("closed0+0", 1.00001, "4/0/0", 1e-6, 0, "0/0"), 2), V());
    EXPECT_EQ(FF::contractVerdict(line("closed0+0", 0.999, "4/0/0", 0, 0, "0/0"), 2), V {"rho"});
    // One-sided where a face is one-rail (class A) or stations are clipped (fx 7)
    EXPECT_EQ(FF::contractVerdict(line("closed0+0", 0.97, "0/3/3", 0, 0, "0/0"), 2), V());
    EXPECT_EQ(FF::contractVerdict(line("closed0+0", 1.02, "0/3/3", 0, 0, "0/0"), 2), V {"rho"});
    EXPECT_EQ(FF::contractVerdict(line("closed0+0c32", 0.85, "6/0/0", 0, 0, "0/0"), 2), V());
    // Not on an open contour, nor on a section curved in its plane
    EXPECT_EQ(FF::contractVerdict(line("open2+0", 1.5, "1/0/0", 0, 0, "0/0"), 2), V());
    EXPECT_EQ(FF::contractVerdict(line("closed0+0", 1.05, "4/0/0", 0, 0, "0/0", "curved"), 2), V());
    EXPECT_EQ(
        FF::contractVerdict(line("open2+0", 1, "1/0/0", 0.7, 0.0021, "0/0"), 2),
        (V {"angle", "centre"})
    );
    // Approximated faces at 1e-2 r
    EXPECT_EQ(FF::contractVerdict(line("open2+0", 1, "1/0/0", 0, 0, "0.009/0.009"), 1), V());
    EXPECT_EQ(
        FF::contractVerdict(line("open2+0", 1, "1/0/0", 0, 0, "0.011/0.009"), 1),
        (V {"centre~"})
    );
    EXPECT_EQ(FF::contractVerdict("valid\tvalid\tagree\t1\terror: OCCT", 2), V {"unmeasured"});
}

namespace
{
constexpr double fullRoundR = 1.3;
constexpr double fullRoundLeft = 108.04 - fullRoundR;
constexpr double fullRoundTop = 6.972999999999998;

/// ops#1595: a plate with a tab under it, 4 r long, its sides at fullRoundLeft and xr (2 r apart to
/// within an ulp), upright from -2.936 to y1, placed; the tab's edges rounded: all eight, or the
/// uprights and the three of the rim at the far height. Two rounds meet along one line on each face.
/// Volumes by hand: a round takes (1 - pi/4) r^2 per length, a square corner's ball (1 - pi/6) r^3
void checkFullRoundTab(
    double xr,
    double y1,
    bool allEdges,
    int faces,
    const gp_Trsf& place = gp_Trsf(),
    bool located = true
)
{
    constexpr double r = fullRoundR;
    constexpr double length = 4 * r;
    constexpr double y0 = -2.936;
    constexpr double z0 = 37.13;
    constexpr double xl = fullRoundLeft;
    BRepBuilderAPI_MakePolygon outline;
    for (const auto& [x, z] : std::vector<std::pair<double, double>> {
             {xl - 20, z0},
             {xl, z0},
             {xl, z0 - length},
             {xr, z0 - length},
             {xr, z0},
             {xr + 20, z0},
             {xr + 20, z0 + 15},
             {xl - 20, z0 + 15}
         }) {
        outline.Add(gp_Pnt(x, y0, z));
    }
    outline.Close();
    const TopoDS_Face face = BRepBuilderAPI_MakeFace(outline.Wire()).Face();
    const TopoDS_Shape plate = BRepPrimAPI_MakePrism(face, gp_Vec(0, y1 - y0, 0)).Shape();
    TopTools_IndexedMapOfShape plateEdges;
    TopExp::MapShapes(plate, TopAbs_EDGE, plateEdges);
    TopoShape base(
        located ? plate.Moved(TopLoc_Location(place))
                : BRepBuilderAPI_Transform(plate, place, true).Shape(),
        1L
    );
    std::vector<TopoShape> edges;
    for (int i = 1; i <= plateEdges.Extent(); ++i) {
        BRepAdaptor_Curve curve(TopoDS::Edge(plateEdges(i)));
        const gp_Pnt mid = curve.Value((curve.FirstParameter() + curve.LastParameter()) / 2);
        if (mid.Z() < z0 - 1e-6 && (allEdges || mid.Y() > y0 + 1)) {
            edges.push_back(base.getSubTopoShape(TopAbs_EDGE, i));
        }
    }
    ASSERT_EQ(edges.size(), allEdges ? 8U : 5U);
    TopoShape result(2L);
    try {
        result.makeElementFillet(base, edges, r, r);
    }
    catch (const Base::Exception& e) {
        FAIL() << e.what();
    }
    EXPECT_TRUE(BRepCheck_Analyzer(result.getShape()).IsValid());
    EXPECT_EQ(result.countSubShapes(TopAbs_SOLID), 1);
    EXPECT_EQ(result.countSubShapes(TopAbs_FACE), faces);
    const double pi = std::acos(-1.0);
    const double round = (1 - pi / 4) * r * r;
    const double ball = (1 - pi / 6) * r * r * r;
    const double height = y1 - y0;
    const double wide = std::max(0.0, xr - xl - 2 * r);  // the end edge between its corners
    const double removed = allEdges
        ? round * (4 * (length - r) + 2 * (height - 2 * r) + 2 * wide) + 4 * ball
        : round * (2 * (length - r) + 2 * (height - r) + wide) + 2 * ball;
    EXPECT_NEAR(
        MassProperties::volume(base.getShape()) - MassProperties::volume(result.getShape()),
        removed,
        1e-4
    );
}
}  // namespace

// ops#1595: the one cut by all the tools left one tool's material in the result. The tab's width, and
// its height, an ulp apart give the same solid
TEST_F(FilletFallbackTest, fullRoundOfATabWithinAnUlp)
{
    const double inf = std::numeric_limits<double>::infinity();
    auto ulps = [&](double value, int n) {
        for (int i = 0; i < std::abs(n); ++i) {
            value = std::nextafter(value, n > 0 ? inf : -inf);
        }
        return value;
    };
    for (int width : {0, 1, -1}) {
        for (int height : {0, 1, -1, 2, -2}) {
            if (width != 0 && height != 0) {
                continue;
            }
            SCOPED_TRACE("width " + std::to_string(width) + " height " + std::to_string(height));
            const double xr = ulps(fullRoundLeft + 2 * fullRoundR, width);
            const double y1 = ulps(fullRoundTop, height);
            checkFullRoundTab(xr, y1, false, 13);
            if (std::abs(height) < 2) {
                checkFullRoundTab(xr, y1, true, 16);
            }
        }
    }
}

// ... and the same tab turned and moved, as a location on the shape or in its geometry
TEST_F(FilletFallbackTest, fullRoundOfATabTurnedAndMoved)
{
    gp_Trsf slanted;
    slanted.SetRotation(gp_Ax1(gp_Pnt(5, -3, 2), gp_Dir(1, 2, 3)), 0.7);
    gp_Trsf away;
    away.SetTranslation(gp_Vec(-412, 307, 130));
    gp_Trsf quarter;
    quarter.SetRotation(gp_Ax1(gp_Pnt(0, 0, 0), gp_Dir(0, 0, 1)), std::acos(-1.0) / 2);
    int frame = 0;
    for (const gp_Trsf& place : {away * slanted, quarter, away}) {
        ++frame;
        for (bool located : {true, false}) {
            SCOPED_TRACE("frame " + std::to_string(frame) + (located ? " located" : " moved"));
            checkFullRoundTab(fullRoundLeft + 2 * fullRoundR, fullRoundTop, true, 16, place, located);
        }
    }
}

// The bar's left round starts at a lip corner (ops#1501: four edges, the lip curved), its right round
// meets it along the crest: a full round, but the corner is not built, and the full round's try
// must not end the round on the wall beside the lip. (ops#1501 changes this test when it builds
// the corner: the round then ends on the lip)
TEST_F(FilletFallbackTest, fullRoundBesideALipCornerKeepsRefusing)
{
    constexpr double r = 0.4;
    for (double t : {0.008, 0.3}) {
        SCOPED_TRACE("turned by " + std::to_string(t));
        // A stem (x 0 to 3, y 0 to 5) and a bar 2 r wide from (0, 5) on, turned by t to the left
        const gp_XY u(-std::sin(t), std::cos(t));
        const gp_XY n(u.Y(), -u.X());
        const gp_XY a(0, 5);
        const gp_XY b = a + u * 4;
        const gp_XY c = b + n * (2 * r);
        const gp_XY d = a + n * (2 * r) - u * (n.Y() * 2 * r / u.Y());
        BRepBuilderAPI_MakePolygon outline;
        for (const gp_XY& p : {gp_XY(0, 0), gp_XY(3, 0), gp_XY(3, 5), d, c, b, a}) {
            outline.Add(gp_Pnt(p.X(), p.Y(), -2));
        }
        outline.Close();
        const TopoDS_Face foot = BRepBuilderAPI_MakeFace(outline.Wire()).Face();
        const TopoDS_Shape bar = BRepPrimAPI_MakePrism(foot, gp_Vec(0, 0, 2)).Shape();
        BRepBuilderAPI_MakeWire around;
        around.Add(BRepBuilderAPI_MakeEdge(
            GC_MakeArcOfCircle(gp_Pnt(3, 5, 0), gp_Pnt(1.5, 5.3, 0), gp_Pnt(0, 5, 0)).Value()
        ));
        around.Add(BRepBuilderAPI_MakeEdge(gp_Pnt(0, 5, 0), gp_Pnt(0, 4.6, 0)));
        around.Add(BRepBuilderAPI_MakeEdge(gp_Pnt(0, 4.6, 0), gp_Pnt(3, 4.6, 0)));
        around.Add(BRepBuilderAPI_MakeEdge(gp_Pnt(3, 4.6, 0), gp_Pnt(3, 5, 0)));
        const TopoDS_Face lipFoot = BRepBuilderAPI_MakeFace(around.Wire()).Face();
        BRepAlgoAPI_Fuse whole(bar, BRepPrimAPI_MakePrism(lipFoot, gp_Vec(0, 0, 1)).Shape());
        ShapeUpgrade_UnifySameDomain unify(whole.Shape());
        unify.Build();
        TopoShape base(unify.Shape(), 1L);
        ASSERT_TRUE(BRepCheck_Analyzer(base.getShape()).IsValid());
        std::vector<TopoShape> edges;
        for (const auto& edge : base.getSubTopoShapes(TopAbs_EDGE)) {
            BRepAdaptor_Curve curve(TopoDS::Edge(edge.getShape()));
            const gp_Pnt mid = curve.Value((curve.FirstParameter() + curve.LastParameter()) / 2);
            const double off = (gp_XY(mid.X(), mid.Y()) - a) * n;
            if (curve.GetType() == GeomAbs_Line && std::abs(mid.Z()) < 1e-7 && mid.Y() > 5.5
                && (std::abs(off) < 1e-6 || std::abs(off - 2 * r) < 1e-6)) {
                edges.push_back(edge);
            }
        }
        ASSERT_EQ(edges.size(), 2U);
        TopoShape result(2L);
        EXPECT_THROW(result.makeElementFillet(base, edges, r, r), std::exception);
        // The construction refuses with the full round's flags too, whoever asks
        FF::Request request = fillet(r);
        request.contactFuzzy = true;
        request.fullRound = true;
        request.limitOnly = true;
        request.widerScope = true;
        request.pastBothFaces = true;
        std::vector<TopoDS_Shape> shapes;
        for (const auto& edge : edges) {
            shapes.push_back(edge.getShape());
        }
        FF::Construction construction;
        std::string reason;
        EXPECT_FALSE(FF::construct(base.getShape(), shapes, request, construction, &reason));
        EXPECT_EQ(reason.find(FF::fullRoundNote), std::string::npos) << reason;
    }
}
// NOLINTEND(readability-magic-numbers,cppcoreguidelines-avoid-magic-numbers)
