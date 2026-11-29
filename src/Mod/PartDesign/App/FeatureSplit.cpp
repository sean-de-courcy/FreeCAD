// SPDX-License-Identifier: LGPL-2.1-or-later

// Split (FreeCAD-CH ops#325, B+ Stage 1 session 4, notes/bplus-stage1-design.md 2.7)

#include <algorithm>
#include <cmath>
#include <cstring>

#include <BRepAdaptor_Surface.hxx>
#include <BRepAlgoAPI_Splitter.hxx>
#include <BRepBndLib.hxx>
#include <BRepBuilderAPI_MakeFace.hxx>
#include <BRepBuilderAPI_Transform.hxx>
#include <BRepClass3d_SolidClassifier.hxx>
#include <BRepClass_FaceClassifier.hxx>
#include <BRepGProp.hxx>
#include <BRepPrimAPI_MakeHalfSpace.hxx>
#include <BRepTools.hxx>
#include <BRep_Tool.hxx>
#include <Bnd_Box.hxx>
#include <GProp_GProps.hxx>
#include <Geom2d_Curve.hxx>
#include <GeomAPI_ProjectPointOnSurf.hxx>
#include <Geom_Surface.hxx>
#include <Precision.hxx>
#include <Standard_Failure.hxx>
#include <TopExp.hxx>
#include <TopExp_Explorer.hxx>
#include <TopTools_DataMapOfShapeShape.hxx>
#include <TopTools_IndexedDataMapOfShapeListOfShape.hxx>
#include <TopTools_IndexedMapOfShape.hxx>
#include <TopTools_ListOfShape.hxx>
#include <TopoDS.hxx>
#include <TopoDS_Edge.hxx>
#include <TopoDS_Vertex.hxx>
#include <gp.hxx>
#include <gp_Ax3.hxx>
#include <gp_Pnt2d.hxx>
#include <gp_Vec2d.hxx>
#include <gp_Trsf.hxx>

#include <App/Datums.h>
#include <App/Document.h>
#include <App/GeoFeature.h>
#include <App/GeoFeatureGroupExtension.h>
#include <App/GroupExtension.h>
#include <Mod/Part/App/FeatureExtrusion.h>
#include <Mod/Part/App/TopoShapeOpCode.h>

#include "Body.h"
#include "FeatureBoolean.h"
#include "FeatureSplit.h"

FC_LOG_LEVEL_INIT("PartDesign", true, true);

using namespace PartDesign;

namespace PartDesign
{

PROPERTY_SOURCE(PartDesign::Split, PartDesign::FeatureRefine)

const char* Split::SideEnums[] = {"Front", "Back", nullptr};

namespace
{
// SideHeldBy's values (ops#1160, review pr1160-r1fix)
constexpr long heldByFile = -1;
constexpr long heldByNothing = 0;
constexpr long heldByOpen = 1;
constexpr long heldByTube = 2;
constexpr long heldByPlane = 3;

std::string label(const App::DocumentObject* obj)
{
    return obj ? obj->Label.getValue() : "None";
}

std::string planeLabel(const App::DocumentObject* tool, const std::string& sub)
{
    return label(tool) + (sub.empty() ? "" : "." + sub);
}

std::string firstSub(const App::PropertyLinkSub& link)
{
    const std::vector<std::string>& subs = link.getSubValues();
    return subs.empty() ? std::string() : subs.front();
}

/// Whether @p plane has some of @p base on both sides: the extent of base along the normal,
/// from its exact bounding box in the plane's frame. A plane through a vertex or along a face
/// leaves one side empty (the probe, notes/studio-gates.md "Session 4")
bool cuts(const TopoDS_Shape& base, const gp_Pln& plane)
{
    gp_Trsf toPlane;
    toPlane.SetTransformation(gp_Ax3(plane.Position()));
    BRepBuilderAPI_Transform moved(base, toPlane, /*copy=*/false);
    Bnd_Box box;
    BRepBndLib::AddOptimal(
        moved.Shape(),
        box,
        /*useTriangulation=*/false,
        /*useShapeTolerance=*/false
    );
    if (box.IsVoid()) {
        return false;
    }
    double xMin, yMin, zMin, xMax, yMax, zMax;
    box.Get(xMin, yMin, zMin, xMax, yMax, zMax);
    return zMin < -Precision::Confusion() && zMax > Precision::Confusion();
}

// FreeCAD-CH (ops#919, notes/surface-upto-split-919.md 5): a Split by a sheet

/// Whether @p shape cuts as a sheet, not as a plane: no solid, and several faces or one that
/// isn't planar. One planar face is a plane, extended (toolPlane, Onshape's SU9)
bool isSheetShape(const TopoShape& shape)
{
    if (shape.isNull() || shape.countSubShapes(TopAbs_SOLID) > 0) {
        return false;
    }
    const auto faces = shape.countSubShapes(TopAbs_FACE);
    if (faces > 1) {
        return true;
    }
    if (faces == 1) {
        BRepAdaptor_Surface surface(TopoDS::Face(shape.getSubShape(TopAbs_FACE, 1)));
        return surface.GetType() != GeomAbs_Plane;
    }
    return false;
}

/// A sheet a Split takes: one shell (or one face), every edge between two of its faces met by
/// them from opposite sides, so that its faces' normals agree on its Front
void checkSheet(const TopoDS_Shape& sheet, const std::string& name)
{
    TopTools_IndexedMapOfShape shells;
    TopExp::MapShapes(sheet, TopAbs_SHELL, shells);
    TopTools_IndexedMapOfShape faces;
    TopExp::MapShapes(sheet, TopAbs_FACE, faces);
    if (shells.Extent() > 1) {
        throw Base::ValueError(
            name + " is " + std::to_string(shells.Extent()) + " sheets: a Split takes one"
        );
    }
    if (shells.Extent() == 0) {
        if (faces.Extent() > 1) {
            throw Base::ValueError(name + " is separate faces: a Split takes one sheet");
        }
        return;
    }
    TopTools_IndexedMapOfShape shellFaces;
    TopExp::MapShapes(shells(1), TopAbs_FACE, shellFaces);
    if (shellFaces.Extent() != faces.Extent()) {
        throw Base::ValueError(name + " is a sheet and separate faces: a Split takes one sheet");
    }
    TopTools_IndexedDataMapOfShapeListOfShape edgeFaces;
    TopExp::MapShapesAndUniqueAncestors(shells(1), TopAbs_EDGE, TopAbs_FACE, edgeFaces);
    for (int i = 1; i <= edgeFaces.Extent(); ++i) {
        const TopTools_ListOfShape& owners = edgeFaces(i);
        if (owners.Extent() > 2) {
            throw Base::ValueError(name + " branches: more than two of its faces meet at an edge");
        }
        if (owners.Extent() != 2) {
            continue;
        }
        // The edge as each face runs it: opposite in a consistently oriented sheet
        auto orientationIn = [&](const TopoDS_Shape& face) {
            for (TopExp_Explorer it(face, TopAbs_EDGE); it.More(); it.Next()) {
                if (it.Current().IsSame(edgeFaces.FindKey(i))) {
                    return it.Current().Orientation();
                }
            }
            return TopAbs_EXTERNAL;
        };
        if (orientationIn(owners.First()) == orientationIn(owners.Last())) {
            throw Base::ValueError(name + " isn't oriented: its faces don't agree on a side");
        }
    }
}

/// A point inside @p face, as surface parameters; false when none is found
bool pointInside(const TopoDS_Face& face, double& u, double& v)
{
    double u1, u2, v1, v2;
    BRepTools::UVBounds(face, u1, u2, v1, v2);
    const double tol = BRep_Tool::Tolerance(face);
    constexpr int steps = 8;
    // The middle first, then a grid
    for (int k = -1; k < (steps - 1) * (steps - 1); ++k) {
        const double fu = k < 0 ? 0.5 : (1 + k % (steps - 1)) / double(steps);
        const double fv = k < 0 ? 0.5 : (1 + k / (steps - 1)) / double(steps);
        u = u1 + fu * (u2 - u1);
        v = v1 + fv * (v2 - v1);
        BRepClass_FaceClassifier classifier(face, gp_Pnt2d(u, v), tol);
        if (classifier.State() == TopAbs_IN) {
            return true;
        }
    }
    // A face narrower than the grid's step (ops#1160 O11: a shelled part's cut, strips 1 mm wide
    // across a box of 15 by 20): the middle of each edge's curve on the face, stepped across it
    const double step = std::max(10.0 * tol, 1e-3 * std::max(u2 - u1, v2 - v1));
    for (TopExp_Explorer it(face, TopAbs_EDGE); it.More(); it.Next()) {
        double first, last;
        Handle(Geom2d_Curve) curve
            = BRep_Tool::CurveOnSurface(TopoDS::Edge(it.Current()), face, first, last);
        if (curve.IsNull()) {
            continue;
        }
        gp_Pnt2d at;
        gp_Vec2d along;
        curve->D1(0.5 * (first + last), at, along);
        if (along.Magnitude() <= gp::Resolution()) {
            continue;
        }
        along.Normalize();
        for (double side : {1.0, -1.0}) {
            u = at.X() - side * step * along.Y();
            v = at.Y() + side * step * along.X();
            BRepClass_FaceClassifier classifier(face, gp_Pnt2d(u, v), tol);
            if (classifier.State() == TopAbs_IN) {
                return true;
            }
        }
    }
    return false;
}

/// The normal of @p face at (@p u, @p v), out of the face as oriented; @p point is set there
gp_Vec faceNormal(const TopoDS_Face& face, double u, double v, gp_Pnt& point)
{
    Handle(Geom_Surface) surface = BRep_Tool::Surface(face);
    gp_Vec du;
    gp_Vec dv;
    surface->D1(u, v, point, du, dv);
    gp_Vec normal = du.Crossed(dv);
    if (face.Orientation() == TopAbs_REVERSED) {
        normal.Reverse();
    }
    return normal;
}

/// Whether @p tool is a sheet whose sides hold through edits, copies and redraws: a surface
/// `Part::Extrusion` of picked edges or up to a face whose profile is closed loops only, which
/// the extrusion turns counter-clockwise about its direction, so that its normals point into
/// the tube (ops#919, reviews r1 to r4). Any other sheet's Front follows the way its edges
/// were drawn
bool sidedSheet(const App::DocumentObject* tool)
{
    auto extrusion = freecad_cast<const Part::Extrusion*>(tool);
    return extrusion && extrusion->isSidedTube();
}

/// FreeCAD-CH (ops#1160, notes/split-open-sheet-1160.md 3a): whether @p tool is a surface
/// `Part::Extrusion` of one open chain, @p shape its shape: a Split by it keeps its side by the
/// part's pieces (the anchors), not by the sheet's normals. A sheet of one planar face (one
/// line) is not: it would cut as a plane, extended
bool openSheet(const App::DocumentObject* tool, const TopoShape& shape)
{
    auto extrusion = freecad_cast<const Part::Extrusion*>(tool);
    return extrusion && isSheetShape(shape) && extrusion->isOpenSheet();
}

std::string notSided(const App::DocumentObject* tool)
{
    return label(tool)
        + " can't be a Split's tool: a Split by a sheet takes a surface Part Extrusion (BaseEdges, "
          "or up to a face) of closed loops, or of one open chain that doesn't cross itself and "
          "isn't one straight line; by any other sheet it isn't supported yet (which part keeps "
          "which piece would follow the way its edges were drawn)";
}

/// A solid's pieces on each side of a sheet: Front where the sheet's normals point
struct SheetPieces
{
    TopoShape front;
    TopoShape back;
};

/// Whether @p point is inside @p solid (on its boundary is not)
bool inside(const TopoDS_Shape& solid, const gp_Pnt& point)
{
    BRepClass3d_SolidClassifier classifier(solid, point, Precision::Confusion());
    return classifier.State() == TopAbs_IN;
}

/// Points inside @p piece by a fixed rule (ops#1160 3c): the centres of its box's cells, 3, 5 or
/// 9 a side, that are inside it, from the first grid giving eight or more; a piece too thin for
/// that also gets points stepped just inside from each of its faces. Empty when none is found
std::vector<Base::Vector3d> anchorPoints(const TopoDS_Shape& piece)
{
    std::vector<Base::Vector3d> points;
    Bnd_Box box;
    BRepBndLib::Add(piece, box);
    if (box.IsVoid()) {
        return points;
    }
    double x0, y0, z0, x1, y1, z1;
    box.Get(x0, y0, z0, x1, y1, z1);
    for (int cells : {3, 5, 9}) {
        points.clear();
        for (int i = 0; i < cells; ++i) {
            for (int j = 0; j < cells; ++j) {
                for (int k = 0; k < cells; ++k) {
                    const gp_Pnt point(
                        x0 + (i + 0.5) / cells * (x1 - x0),
                        y0 + (j + 0.5) / cells * (y1 - y0),
                        z0 + (k + 0.5) / cells * (z1 - z0)
                    );
                    if (inside(piece, point)) {
                        points.emplace_back(point.X(), point.Y(), point.Z());
                    }
                }
            }
        }
        if (points.size() >= 8) {
            return points;
        }
    }
    // A thin piece (a shelled part): a point of each face, stepped in against its outward normal
    const double step = std::max(10.0 * Precision::Confusion(), 1e-4 * std::sqrt(box.SquareExtent()));
    for (TopExp_Explorer it(piece, TopAbs_FACE); it.More(); it.Next()) {
        const TopoDS_Face face = TopoDS::Face(it.Current());
        double u, v;
        if (!pointInside(face, u, v)) {
            continue;
        }
        gp_Pnt at;
        gp_Vec out = faceNormal(face, u, v, at);
        if (out.Magnitude() <= gp::Resolution()) {
            continue;
        }
        out.Normalize();
        const gp_Pnt point = at.Translated(out * -step);
        if (inside(piece, point)) {
            points.emplace_back(point.X(), point.Y(), point.Z());
        }
    }
    return points;
}

/// The share of @p points inside @p solid; 0 for none
double shareInside(const std::vector<Base::Vector3d>& points, const TopoDS_Shape& solid)
{
    if (points.empty()) {
        return 0.0;
    }
    int in = 0;
    for (const Base::Vector3d& p : points) {
        in += inside(solid, gp_Pnt(p.x, p.y, p.z)) ? 1 : 0;
    }
    return double(in) / double(points.size());
}

/// @p base divided by @p sheet: its two pieces, Front and Back by the sheet's normals, named
/// through the cut. Throws, with the reason, unless the sheet divides the base into exactly two
/// solids, one on each side of it, whose volumes add up to the base's. The sheet is not extended
/// (Onshape: SU6 to SU8)
SheetPieces splitBySheet(
    TopoShape named,
    const TopoShape& base,
    const TopoShape& sheet,
    double fuzzy,
    const std::string& sheetName,
    const std::string& partName
)
{
    checkSheet(sheet.getShape(), sheetName);
    BRepAlgoAPI_Splitter splitter;
    TopTools_ListOfShape arguments;
    arguments.Append(base.getShape());
    TopTools_ListOfShape tools;
    tools.Append(sheet.getShape());
    splitter.SetArguments(arguments);
    splitter.SetTools(tools);
    if (fuzzy > 0.0) {
        splitter.SetFuzzyValue(fuzzy);
    }
    splitter.SetNonDestructive(Standard_True);
    splitter.Build();
    if (!splitter.IsDone()) {
        throw Base::ValueError("Split: the cut by " + sheetName + " failed");
    }
    TopTools_IndexedMapOfShape solids;
    TopExp::MapShapes(splitter.Shape(), TopAbs_SOLID, solids);
    const std::string noCut = sheetName + " doesn't cut " + partName;
    if (solids.Extent() < 2) {
        throw Base::ValueError(noCut);
    }
    if (solids.Extent() > 2) {
        throw Base::ValueError(
            sheetName + " cuts " + partName + " into " + std::to_string(solids.Extent())
            + " pieces; a split into more than two parts is not supported"
        );
    }
    // Each piece of a sheet face, to that face as the sheet runs it
    TopTools_DataMapOfShapeShape sheetFaceOf;
    for (TopExp_Explorer it(sheet.getShape(), TopAbs_FACE); it.More(); it.Next()) {
        const TopTools_ListOfShape& images = splitter.Modified(it.Current());
        if (images.IsEmpty()) {
            sheetFaceOf.Bind(it.Current(), it.Current());
        }
        for (const auto& image : images) {
            sheetFaceOf.Bind(image, it.Current());
        }
    }
    // A piece is Front where the sheet's normals point into it: on every face it has on the
    // sheet, its outward normal is against the sheet's
    const std::string noDivide = sheetName + " doesn't divide " + partName;
    int frontIndex = 0;
    int backIndex = 0;
    double volume = 0.0;
    for (int i = 1; i <= solids.Extent(); ++i) {
        int front = 0;
        int back = 0;
        for (TopExp_Explorer it(solids(i), TopAbs_FACE); it.More(); it.Next()) {
            if (!sheetFaceOf.IsBound(it.Current())) {
                continue;
            }
            const TopoDS_Face piece = TopoDS::Face(it.Current());
            const TopoDS_Face of = TopoDS::Face(sheetFaceOf.Find(it.Current()));
            double u, v;
            if (!pointInside(piece, u, v)) {
                continue;
            }
            gp_Pnt point;
            const gp_Vec out = faceNormal(piece, u, v, point);
            GeomAPI_ProjectPointOnSurf onSheet(point, BRep_Tool::Surface(of));
            if (onSheet.NbPoints() == 0) {
                continue;
            }
            double us, vs;
            onSheet.LowerDistanceParameters(us, vs);
            gp_Pnt sheetPoint;
            const double dot = out.Dot(faceNormal(of, us, vs, sheetPoint));
            if (dot < 0.0) {
                ++front;
            }
            else if (dot > 0.0) {
                ++back;
            }
        }
        // On both sides of the sheet, or touching it nowhere: the sheet does not divide
        if ((front > 0) == (back > 0)) {
            throw Base::ValueError(noDivide);
        }
        (front > 0 ? frontIndex : backIndex) = i;
        GProp_GProps props;
        BRepGProp::VolumeProperties(solids(i), props);
        volume += props.Mass();
    }
    if (frontIndex == 0 || backIndex == 0) {
        throw Base::ValueError(noDivide);
    }
    GProp_GProps whole;
    BRepGProp::VolumeProperties(base.getShape(), whole);
    if (std::fabs(volume - whole.Mass()) > 1e-6 * std::max(1.0, std::fabs(whole.Mass()))) {
        throw Base::ValueError(noDivide);
    }
    named.makeElementShape(splitter, {base, sheet}, Part::OpCodes::Split);
    return {
        named.getSubTopoShape(TopAbs_SOLID, frontIndex),
        named.getSubTopoShape(TopAbs_SOLID, backIndex)
    };
}
}  // namespace

bool Split::isSheetObject(const App::DocumentObject* tool)
{
    auto feature = freecad_cast<const Part::Feature*>(tool);
    if (!feature || Body::findBodyOf(tool)) {
        return false;
    }
    const TopoDS_Shape& shape = feature->Shape.getShape().getShape();
    return !shape.IsNull() && countSolids(shape) == 0 && TopExp_Explorer(shape, TopAbs_FACE).More();
}

Split::Split()
{
    ADD_PROPERTY_TYPE(
        Tool,
        (nullptr),
        "Split",
        App::Prop_None,
        "The plane: an origin plane, a datum plane or a planar face"
    );
    Tool.setScope(App::LinkScope::Global);
    ADD_PROPERTY_TYPE(
        Side,
        (0L),
        "Split",
        App::Prop_None,
        "The side of the plane that stays: Front, where its normal points, or Back"
    );
    Side.setEnums(SideEnums);
    ADD_PROPERTY_TYPE(
        Partner,
        (nullptr),
        "Split",
        App::Prop_ReadOnly,
        "The original part's Split, whose base, plane and side this one reads"
    );
    Partner.setScope(App::LinkScope::Global);
    ADD_PROPERTY_TYPE(
        NewHalf,
        (false),
        "Split",
        (App::PropertyType)(App::Prop_Hidden | App::Prop_ReadOnly),
        "The new part's Split: it keeps the other side of its partner's plane"
    );
    ADD_PROPERTY_TYPE(
        PartnerFrame,
        (Base::Placement()),
        "Split",
        (App::PropertyType)(App::Prop_Hidden | App::Prop_Output),
        "Where the partner's part was, in this part's frame, when this Split last computed"
    );
    ADD_PROPERTY_TYPE(
        ToolFrame,
        (Base::Placement()),
        "Split",
        (App::PropertyType)(App::Prop_Hidden | App::Prop_Output),
        "Where the plane's object was, in this part's frame, when this Split last computed"
    );
    ADD_PROPERTY_TYPE(
        KeepTool,
        (false),
        "Split",
        App::Prop_None,
        "A sheet as the tool stays shown; off, the Split hides it (shown again when the Split is "
        "deleted)"
    );
    // FreeCAD-CH (ops#1160 3c): the side of an open sheet, the original's Split's own. Output,
    // read-only and hidden: Output alone counts as a user's input for an undo step
    const auto state = (App::PropertyType)(App::Prop_Output | App::Prop_ReadOnly | App::Prop_Hidden);
    ADD_PROPERTY_TYPE(
        SheetTurned,
        (false),
        "Split",
        state,
        "An open sheet's Front is against its normals: the side held through edits of the sheet"
    );
    ADD_PROPERTY_TYPE(
        FrontAnchor,
        (),
        "Split",
        state,
        "Points inside the Front piece at the last compute, in the Body's frame (an open sheet)"
    );
    ADD_PROPERTY_TYPE(
        BackAnchor,
        (),
        "Split",
        state,
        "Points inside the Back piece at the last compute, in the Body's frame (an open sheet)"
    );
    // Unknown in a file saved before ops#1160; a new Split sets 0 (setupObject)
    ADD_PROPERTY_TYPE(
        SideHeldBy,
        (heldByFile),
        "Split",
        state,
        "What held the side at the last compute: -1 unknown, 0 nothing yet, 1 an open sheet, "
        "2 a tube, 3 a plane"
    );
    Partner.setStatus(App::Property::Hidden, true);
}

Split* Split::partnerSplit() const
{
    return NewHalf.getValue() ? freecad_cast<Split*>(Partner.getValue()) : nullptr;
}

Base::Placement Split::partnerFrame() const
{
    Split* partner = partnerSplit();
    Body* own = getFeatureBody();
    Body* other = partner ? partner->getFeatureBody() : nullptr;
    const Base::Placement here = own ? own->globalPlacement() : Base::Placement();
    return here.inverse() * (other ? other->globalPlacement() : Base::Placement());
}

Base::Placement Split::toolFrame() const
{
    const Split* source = NewHalf.getValue() ? partnerSplit() : this;
    App::DocumentObject* tool = source ? source->Tool.getValue() : nullptr;
    if (!tool) {
        return {};
    }
    // The Tool with its container: its Body, the coordinate system or group of an origin plane
    Body* own = getFeatureBody();
    const Base::Placement here = own ? own->globalPlacement() : Base::Placement();
    return here.inverse() * App::GeoFeature::getGlobalPlacement(tool);
}

bool Split::waits() const
{
    const Split* held = NewHalf.getValue() ? partnerSplit() : this;
    Body* body = held ? held->getFeatureBody() : nullptr;
    return body && body->holds(held);
}

void Split::onChanged(const App::Property* prop)
{
    // The new half's own plane and side are unused: shown is the partner it reads
    if (prop == &NewHalf) {
        const bool newHalf = NewHalf.getValue();
        Tool.setStatus(App::Property::Hidden, newHalf);
        Side.setStatus(App::Property::Hidden, newHalf);
        Partner.setStatus(App::Property::Hidden, !newHalf);
        KeepTool.setStatus(App::Property::Hidden, newHalf);
    }
    // Keep tools turned on or off by hand shows or hides a sheet tool (ops#919)
    if (prop == &KeepTool && !isRestoring() && !NewHalf.getValue() && getDocument()
        && !getDocument()->isPerformingTransaction()) {
        App::DocumentObject* tool = Tool.getValue();
        if (tool && Tool.getSubValues().empty() && isSheetObject(tool)) {
            tool->Visibility.setValue(KeepTool.getValue());
        }
    }
    FeatureRefine::onChanged(prop);
}

void Split::onDocumentRestored()
{
    onChanged(&NewHalf);
    FeatureRefine::onDocumentRestored();
}

short Split::mustExecute() const
{
    if (Tool.isTouched() || Side.isTouched() || Partner.isTouched() || NewHalf.isTouched()) {
        return 1;
    }
    // A part moved, and nothing this Split links changed (as a Merge's, ops#325 M-t6): the
    // partner's part, for the new half, or the Tool's own part. Not while it waits
    if (!waits()) {
        if (partnerSplit()
            && !partnerFrame().isSame(PartnerFrame.getValue(), Precision::Confusion())) {
            return 1;
        }
        if (!toolFrame().isSame(ToolFrame.getValue(), Precision::Confusion())) {
            return 1;
        }
    }
    return FeatureRefine::mustExecute();
}

App::DocumentObjectExecReturn* Split::recompute()
{
    // The new half fails with its partner's reason: both halves red, one message (design 2.7)
    if (Split* partner = partnerSplit(); partner && partner->isError()) {
        Body* body = getFeatureBody();
        if (!Suppressed.getValue() && !(body && body->holds(this))) {
            const char* why = getDocument()->getErrorDescription(partner);
            return new App::DocumentObjectExecReturn(
                why && *why ? std::string(why) : label(partner) + " failed",
                this
            );
        }
    }
    return FeatureRefine::recompute();
}

App::DocumentObjectExecReturn* Split::execute()
{
    // Whose base, plane and side: this Split's, or the new half's partner's with the other side
    const Split* source = this;
    bool keepFront = Side.getValue() == 0;
    if (NewHalf.getValue()) {
        Split* partner = partnerSplit();
        if (!partner) {
            return new App::DocumentObjectExecReturn("Its partner Split was deleted", this);
        }
        // The original rolled back between the split point and its Split holds the partner:
        // this half waits with it, keeping its last shape, until the original rolls to its end
        if (Body* body = partner->getFeatureBody(); body && body->holds(partner)) {
            return App::DocumentObject::StdReturn;
        }
        source = partner;
        keepFront = partner->Side.getValue() != 0;
        PartnerFrame.setValue(partnerFrame());
    }
    ToolFrame.setValue(toolFrame());

    Body* part = source->getFeatureBody();
    App::DocumentObject* baseObject = source->BaseFeature.getValue();
    if (!baseObject) {
        return new App::DocumentObjectExecReturn(
            label(part) + " has nothing before its Split to split",
            this
        );
    }
    // In this Body's frame: the new half's base is in the partner's Body (design 2.7)
    TopoShape base = getTopoShapeInLocalCoordinates(baseObject);
    if (base.isNull() || countSolids(base.getShape()) == 0) {
        return new App::DocumentObjectExecReturn(
            label(baseObject) + " has no solid to split",
            this
        );
    }

    App::DocumentObject* toolObject = source->Tool.getValue();
    const std::string sub = firstSub(source->Tool);
    if (!toolObject) {
        return new App::DocumentObjectExecReturn("The Split has no plane", this);
    }
    // FreeCAD-CH (ops#919, ops#1160): a sheet object in no Body cuts only when its sides hold, as
    // makeSplit admits it: a tube of the surface extrusion, or an open chain's sheet, whose side
    // the anchors hold. One edited since into something else, a single planar face included,
    // fails here rather than cut by a plane (review r5)
    const bool shapeTool = sub.empty() && toolObject->isDerivedFrom<Part::Feature>();
    const TopoShape sheet = shapeTool ? getTopoShapeInLocalCoordinates(toolObject) : TopoShape();
    const bool open = shapeTool && isSheetObject(toolObject) && openSheet(toolObject, sheet);
    if (sub.empty() && isSheetObject(toolObject) && !sidedSheet(toolObject) && !open) {
        return new App::DocumentObjectExecReturn(notSided(toolObject), this);
    }
    // FreeCAD-CH (ops#919): a sheet of several faces, or of one curved face, cuts as it is
    if (shapeTool) {
        if (isSheetShape(sheet)) {
            if (!sidedSheet(toolObject) && !open) {
                return new App::DocumentObjectExecReturn(notSided(toolObject), this);
            }
            TopoShape result;
            bool turned = false;
            std::vector<Base::Vector3d> frontAnchor;
            std::vector<Base::Vector3d> backAnchor;
            try {
                SheetPieces pieces = splitBySheet(
                    makeResultShape(base),
                    base,
                    sheet,
                    FuzzyTolerance.getValue(),
                    label(toolObject),
                    label(part)
                );
                // FreeCAD-CH (ops#1160 3c): an open sheet's Front is the original Split's,
                // held by its anchors; the new half reads it and votes on nothing
                // A suppressed original doesn't compute (Feature.cpp), nor does a frozen one
                // (DocumentObject::mustRecompute): its side is stale, and the half would keep a
                // piece no vote held, by an open sheet or by one closed since (reviews pr1160-r1
                // R1SuppressedTurn, pr1160-r1fix2 F3SuppressedClosed, pr1160-r1fix3 G1Frozen;
                // stopped, not patched). A tube never open keeps integration's behaviour
                const bool suppressed = source->Suppressed.getValue();
                if (NewHalf.getValue() && (suppressed || source->isFreezed())
                    && (open || source->SideHeldBy.getValue() == heldByOpen)) {
                    return new App::DocumentObjectExecReturn(
                        "Split: " + label(source) + (suppressed ? " is suppressed" : " is frozen")
                            + ": which piece of " + label(part) + " this half keeps follows it ("
                            + (suppressed ? "unsuppress" : "unfreeze") + " it)",
                        this
                    );
                }
                if (open) {
                    turned = NewHalf.getValue() ? source->SheetTurned.getValue()
                                                : holdsTurned(pieces.front, pieces.back, label(part));
                    if (turned) {
                        std::swap(pieces.front, pieces.back);
                    }
                    if (!NewHalf.getValue()) {
                        frontAnchor = anchorPoints(pieces.front.getShape());
                        backAnchor = anchorPoints(pieces.back.getShape());
                        if (frontAnchor.empty() || backAnchor.empty()) {
                            return new App::DocumentObjectExecReturn(
                                "Split: no point is found inside a piece of " + label(part)
                                    + " to hold its side by",
                                this
                            );
                        }
                    }
                }
                // A tube's Front is its inside; its anchors are kept too, so that a profile
                // opened by an edit votes from them (review pr1160-r1, R1TubeOpened)
                else if (!NewHalf.getValue()) {
                    // An open chain closed by an edit: the tube's inside must be the piece the
                    // open sheet's anchors held as Front, else the Bodies would swap pieces
                    // silently. Stopped, not patched (review pr1160-r1fix, R2TubeClosed; the
                    // second silent find on this path: notes/session-rules.md "Fewer rounds")
                    if (SideHeldBy.getValue() == heldByOpen && !FrontAnchor.getValues().empty()
                        && !BackAnchor.getValues().empty()
                        && holdsTurned(pieces.front, pieces.back, label(part))) {
                        return new App::DocumentObjectExecReturn(
                            "Split: " + label(toolObject) + "'s closed profile has its inside on "
                                "the other piece of " + label(part)
                                + " than this Split kept by the open profile: split again",
                            this
                        );
                    }
                    frontAnchor = anchorPoints(pieces.front.getShape());
                    backAnchor = anchorPoints(pieces.back.getShape());
                }
                result = keepFront ? pieces.front : pieces.back;
            }
            catch (const Base::Exception& e) {
                return new App::DocumentObjectExecReturn(e.what(), this);
            }
            catch (Standard_Failure& e) {
                FC_ERR("Split failed: " << e.GetMessageString());
                return new App::DocumentObjectExecReturn(
                    "Split: the cut by " + label(toolObject) + " failed",
                    this
                );
            }
            result = refineShapeIfActive(result);
            if (result.isNull() || countSolids(result.getShape()) == 0) {
                return new App::DocumentObjectExecReturn(
                    label(toolObject) + " doesn't cut " + label(part),
                    this
                );
            }
            // After the last failure: a failed compute leaves the side as it was
            if (!NewHalf.getValue()) {
                keepSheetSide(turned, frontAnchor, backAnchor, open ? heldByOpen : heldByTube);
            }
            Shape.setValue(getSolid(result));
            return StdReturn;
        }
    }
    gp_Pln plane;
    try {
        plane = toolPlane(this, toolObject, sub);
    }
    catch (const Base::Exception& e) {
        return new App::DocumentObjectExecReturn(e.what(), this);
    }
    // Never one half empty, silently: both Splits fail (design 2.7)
    if (!cuts(base.getShape(), plane)) {
        return new App::DocumentObjectExecReturn(
            planeLabel(toolObject, sub) + " doesn't cut " + label(part),
            this
        );
    }

    // A Common with the half-space, named by the boolean's history (the probe: valid and exact
    // with planes through vertices, along faces, across fillets and B-spline faces)
    const gp_Dir normal = plane.Axis().Direction();
    const gp_Pnt inside = plane.Location().Translated(gp_Vec(normal) * (keepFront ? 1.0 : -1.0));
    BRepBuilderAPI_MakeFace face(plane);
    BRepPrimAPI_MakeHalfSpace space(face.Face(), inside);
    TopoShape spaceShape = makeTopoShape(false);
    spaceShape.setShape(space.Solid());
    spaceShape.Tag = -getID();

    TopoShape result;
    try {
        result = makeResultShape(base).makeElementBoolean(
            Part::OpCodes::Common,
            {base, spaceShape},
            nullptr,
            FuzzyTolerance.getValue()
        );
    }
    catch (Standard_Failure& e) {
        FC_ERR("Split failed: " << e.GetMessageString());
        return new App::DocumentObjectExecReturn("Split: the boolean operation failed", this);
    }
    result = refineShapeIfActive(result);
    if (result.isNull() || countSolids(result.getShape()) == 0) {
        return new App::DocumentObjectExecReturn(
            planeLabel(toolObject, sub) + " doesn't cut " + label(part),
            this
        );
    }
    if (!isSingleSolidRuleSatisfied(result.getShape())) {
        return new App::DocumentObjectExecReturn(
            "Result has multiple solids: enable 'Allow Compound' in the active body.",
            this
        );
    }
    // A plane holds no sheet's side: a Tool re-pointed from it to an open sheet fails, loudly
    // (ops#1160 3c, review pr1160-r1)
    if (!NewHalf.getValue()) {
        keepSheetSide(false, {}, {}, heldByPlane);
    }
    Shape.setValue(getSolid(result));
    return StdReturn;
}

bool Split::holdsTurned(
    const TopoShape& front,
    const TopoShape& back,
    const std::string& partName
) const
{
    const std::vector<Base::Vector3d>& frontAnchor = FrontAnchor.getValues();
    const std::vector<Base::Vector3d>& backAnchor = BackAnchor.getValues();
    if (frontAnchor.empty() || backAnchor.empty()) {
        // No good compute yet (a new Split; suppressed or failed since it was made): Front
        // where the sheet's normals point, the creation rule
        if (SideHeldBy.getValue() == heldByNothing) {
            return SheetTurned.getValue();
        }
        // Computed before by a plane, a tube too thin for anchors, or saved before ops#1160:
        // nothing holds the side, and the normals would guess it (review pr1160-r1, R1TubeOpened)
        throw Base::ValueError(
            "Split: nothing stored holds which piece of " + partName
            + " is this Split's (its tool was a plane or a closed profile, or the file is older): "
              "split again"
        );
    }
    // By shares, not counts: the two sets differ in size (ops#1160 6, finding 1)
    const double same = shareInside(frontAnchor, front.getShape())
        + shareInside(backAnchor, back.getShape());
    const double swapped = shareInside(frontAnchor, back.getShape())
        + shareInside(backAnchor, front.getShape());
    constexpr double tie = 1e-9;
    if (same > swapped + tie) {
        return false;
    }
    if (swapped > same + tie) {
        return true;
    }
    // The sheet moved across both pieces' points (or turned a quarter): the normals would guess,
    // and a guess may swap the Bodies' pieces silently (review pr1160-r1, R1Composed)
    throw Base::ValueError(
        "Split: the new pieces of " + partName
        + " match neither side's points (the sheet moved across both): which Body keeps which "
          "piece is unknown; move the sheet back, or split again"
    );
}

void Split::keepSheetSide(
    bool turned,
    const std::vector<Base::Vector3d>& frontAnchor,
    const std::vector<Base::Vector3d>& backAnchor,
    long heldBy
)
{
    if (SideHeldBy.getValue() != heldBy) {
        SideHeldBy.setValue(heldBy);
    }
    // Only what changed: a recompute that holds the side touches nothing
    if (SheetTurned.getValue() != turned) {
        SheetTurned.setValue(turned);
    }
    if (FrontAnchor.getValues() != frontAnchor) {
        FrontAnchor.setValues(frontAnchor);
    }
    if (BackAnchor.getValues() != backAnchor) {
        BackAnchor.setValues(backAnchor);
    }
}

gp_Pln Split::toolPlane(
    const Feature* owner,
    const App::DocumentObject* tool,
    const std::string& sub
)
{
    if (!tool) {
        throw Base::ValueError("The Split has no plane");
    }
    const Body* body = owner ? owner->getFeatureBody() : nullptr;
    // An origin or coordinate-system plane: placed by its coordinate system in its container
    if (auto element = freecad_cast<const App::Plane*>(tool)) {
        Base::Placement placement = App::GeoFeature::getGlobalPlacement(element);
        if (body) {
            placement = body->globalPlacement().inverse() * placement;
        }
        const Base::Vector3d pos = placement.getPosition();
        Base::Vector3d normal(0, 0, 1);
        placement.getRotation().multVec(normal, normal);
        return gp_Pln(gp_Pnt(pos.x, pos.y, pos.z), gp_Dir(normal.x, normal.y, normal.z));
    }
    // A datum plane, or a face of a solid
    if (!owner || !tool->isDerivedFrom<Part::Feature>()) {
        throw Base::ValueError(
            label(tool) + " isn't a plane: pick an origin plane, a datum plane or a planar face"
        );
    }
    TopoShape shape = owner->getTopoShapeInLocalCoordinates(tool);
    TopoDS_Shape picked;
    if (!sub.empty()) {
        picked = shape.getSubShape(sub.c_str(), /*silent=*/true);
    }
    else if (shape.countSubShapes(TopAbs_FACE) == 1 && shape.countSubShapes(TopAbs_SOLID) == 0) {
        picked = shape.getSubShape(TopAbs_FACE, 1);
    }
    if (picked.IsNull() || picked.ShapeType() != TopAbs_FACE) {
        throw Base::ValueError(
            planeLabel(tool, sub)
            + " isn't a plane: pick an origin plane, a datum plane or a planar face"
        );
    }
    BRepAdaptor_Surface surface(TopoDS::Face(picked));
    if (surface.GetType() != GeomAbs_Plane) {
        throw Base::ValueError(planeLabel(tool, sub) + " isn't planar");
    }
    gp_Pln plane = surface.Plane();
    // Out of the face: a reversed face's outside is against its surface's normal
    if (picked.Orientation() == TopAbs_REVERSED) {
        plane.SetAxis(plane.Axis().Reversed());
    }
    return plane;
}

void Split::setupObject()
{
    // A new Split: its first good compute takes the creation rule (a restored one keeps its value)
    SideHeldBy.setValue(heldByNothing);
    FeatureRefine::setupObject();
}

void Split::unsetupObject()
{
    // A sheet this Split hid comes back into view (ops#919)
    App::DocumentObject* tool = Tool.getValue();
    if (!NewHalf.getValue() && !KeepTool.getValue() && tool && !tool->isRemoving()
        && Tool.getSubValues().empty() && isSheetObject(tool)) {
        tool->Visibility.setValue(true);
    }
    FeatureRefine::unsetupObject();
}

Body* Split::makeSplit(
    App::DocumentObject* obj,
    App::DocumentObject* tool,
    const std::vector<std::string>& subs,
    const char* side,
    bool keepTool
)
{
    Body* body = freecad_cast<Body*>(obj);
    if (!body) {
        body = Body::findBodyOf(obj);
    }
    if (!body) {
        throw Base::ValueError("Split: " + label(obj) + " isn't a part");
    }
    if (Boolean* merge = Boolean::mergeOf(body)) {
        throw Base::ValueError(
            "Split: " + label(body) + " is merged into " + label(Body::findBodyOf(merge))
            + "; split that part"
        );
    }
    // A held feature would split a frozen shape (design 2.7, 2.3)
    if (body->isRolledBack()) {
        throw Base::ValueError("Split: Roll " + label(body) + " to the end first");
    }
    auto last = freecad_cast<Feature*>(body->lastSolidFeature());
    if (!last) {
        throw Base::ValueError("Split: " + label(body) + " has no solid to split");
    }
    if (!tool) {
        throw Base::ValueError("Split: no plane");
    }
    // A Body's face is its Tip's: the Split goes after the Tip, and a link to its own Body would
    // be a cycle. Here, so that Split Part and Python share it
    if (auto toolBody = freecad_cast<Body*>(tool)) {
        tool = toolBody->Tip.getValue();
        if (!tool) {
            throw Base::ValueError("Split: " + label(toolBody) + " has no face to cut by");
        }
    }
    // FreeCAD-CH (ops#919, ops#1160): a sheet in no Body (a surface made beside the parts) is
    // admitted when its sides hold through edits: a closed tube of the surface extrusion, or an
    // open chain's sheet, whose side the Split holds by its pieces. Any other sheet object, one
    // of a single planar face included, is refused (reviews r1 to r4)
    const bool sheetObject = subs.empty() && isSheetObject(tool);
    const TopoShape sheet = sheetObject ? last->getTopoShapeInLocalCoordinates(tool) : TopoShape();
    if (sheetObject) {
        if (!sidedSheet(tool) && !openSheet(tool, sheet)) {
            throw Base::ValueError("Split: " + notSided(tool));
        }
        if (tool->getDocument() != body->getDocument()) {
            throw Base::ValueError(
                "Split: " + label(tool) + " isn't in " + label(body) + "'s document"
            );
        }
        // The Split goes after the Tip: a sheet that depends on the Body itself is a cycle
        const std::vector<App::DocumentObject*> needs = tool->getOutListRecursive();
        if (std::find(needs.begin(), needs.end(), body) != needs.end()) {
            throw Base::ValueError(
                "Split: " + label(tool) + " depends on " + label(body)
                + " itself; link it to a feature of " + label(body)
            );
        }
    }
    else if (!Part::BodyBase::isInOneStudio(last, tool)) {
        throw Base::ValueError(
            "Split: " + label(tool) + " isn't in " + label(body) + " or a part of its studio"
        );
    }
    const std::string sub = subs.empty() ? std::string() : subs.front();
    if (sheetObject && isSheetShape(sheet)) {
        try {
            splitBySheet(
                TopoShape(),
                last->Shape.getShape(),
                sheet,
                0.0,
                label(tool),
                label(body)
            );
        }
        catch (const Base::Exception& e) {
            throw Base::ValueError(std::string("Split: ") + e.what());
        }
        catch (Standard_Failure& e) {
            throw Base::ValueError("Split: the cut by " + label(tool) + " failed");
        }
    }
    else {
        gp_Pln plane;
        try {
            plane = toolPlane(last, tool, sub);
        }
        catch (const Base::Exception& e) {
            throw Base::ValueError(std::string("Split: ") + e.what());
        }
        if (!cuts(last->Shape.getShape().getShape(), plane)) {
            throw Base::ValueError(
                "Split: " + planeLabel(tool, sub) + " doesn't cut " + label(body)
            );
        }
    }
    const char* kept = side && *side ? side : SideEnums[0];
    if (std::strcmp(kept, SideEnums[0]) != 0 && std::strcmp(kept, SideEnums[1]) != 0) {
        throw Base::ValueError(std::string("Split: the side is Front or Back, not ") + kept);
    }

    App::Document* doc = body->getDocument();
    auto split = static_cast<Split*>(doc->addObject("PartDesign::Split", "Split"));
    // After the Tip, as the new Tip
    body->addObject(split);
    split->Tool.setValue(tool, subs);
    split->Side.setValue(kept);
    split->KeepTool.setValue(keepTool);
    // Onshape consumes a sheet tool unless Keep tools: here it is hidden, and shown again when
    // the Split is deleted (unsetupObject)
    if (sheetObject && !keepTool) {
        tool->Visibility.setValue(false);
    }

    auto part = static_cast<Body*>(doc->addObject("PartDesign::Body", "Body"));
    // "Shroud" again, made unique by the document: "Shroud001"
    part->Label.setValue(body->Label.getValue());
    // Where the old Body is, in its container, as New part places it (Body::newPartFrom)
    part->Placement.setValue(body->Placement.getValue());
    if (auto container = App::GeoFeatureGroupExtension::getGroupOfObject(body)) {
        if (auto group = container->getExtensionByType<App::GroupExtension>(true)) {
            group->addObject(part);
        }
    }
    auto half = static_cast<Split*>(doc->addObject("PartDesign::Split", "Split"));
    half->NewHalf.setValue(true);
    half->Partner.setValue(split);
    part->addObject(half);
    return part;
}

}  // namespace PartDesign
