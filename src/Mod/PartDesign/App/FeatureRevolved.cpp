// SPDX-License-Identifier: LGPL-2.1-or-later

/***************************************************************************
 *   Copyright (c) 2010 Juergen Riegel <FreeCAD@juergen-riegel.net>        *
 *                                                                         *
 *   This file is part of the FreeCAD CAx development system.              *
 *                                                                         *
 *   This library is free software; you can redistribute it and/or         *
 *   modify it under the terms of the GNU Library General Public           *
 *   License as published by the Free Software Foundation; either          *
 *   version 2 of the License, or (at your option) any later version.      *
 *                                                                         *
 *   This library  is distributed in the hope that it will be useful,      *
 *   but WITHOUT ANY WARRANTY; without even the implied warranty of        *
 *   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the         *
 *   GNU Library General Public License for more details.                  *
 *                                                                         *
 *   You should have received a copy of the GNU Library General Public     *
 *   License along with this library; see the file COPYING.LIB. If not,    *
 *   write to the Free Software Foundation, Inc., 59 Temple Place,         *
 *   Suite 330, Boston, MA  02111-1307, USA                                *
 *                                                                         *
 ***************************************************************************/

#include <algorithm>
#include <array>
#include <cmath>
#include <cstring>
#include <functional>
#include <limits>
#include <map>
#include <memory>
#include <numbers>
#include <optional>
#include <ranges>
#include <string>
#include <utility>
#include <vector>
#include <Bnd_Box.hxx>
#include <BRep_Builder.hxx>
#include <BRep_Tool.hxx>
#include <BRepAdaptor_Curve.hxx>
#include <BRepAdaptor_Surface.hxx>
#include <BRepAlgoAPI_Common.hxx>
#include <BRepAlgoAPI_Cut.hxx>
#include <BRepAlgoAPI_Section.hxx>
#include <BRepAlgoAPI_Splitter.hxx>
#include <BRepBndLib.hxx>
#include <BRepBuilderAPI_Copy.hxx>
#include <BRepBuilderAPI_MakeEdge.hxx>
#include <BRepBuilderAPI_MakeFace.hxx>
#include <BRepBuilderAPI_MakeVertex.hxx>
#include <BRepBuilderAPI_NurbsConvert.hxx>
#include <BRepBuilderAPI_Transform.hxx>
#include <BRepCheck_Analyzer.hxx>
#include <BRepClass_FaceClassifier.hxx>
#include <BRepClass3d_SolidClassifier.hxx>
#include <BRepExtrema_DistShapeShape.hxx>
#include <BRepGProp.hxx>
#include <BRepLib.hxx>
#include <BRepPrimAPI_MakeBox.hxx>
#include <BRepPrimAPI_MakeRevol.hxx>
#include <BRepTools.hxx>
#include <TColStd_Array1OfInteger.hxx>
#include <TColStd_Array1OfReal.hxx>
#include <TColgp_Array1OfPnt.hxx>
#include <BRepTopAdaptor_FClass2d.hxx>
#include <BOPTools_AlgoTools3D.hxx>
#include <ElCLib.hxx>
#include <ElSLib.hxx>
#include <Geom_BSplineCurve.hxx>
#include <Geom_BSplineSurface.hxx>
#include <Geom_BezierCurve.hxx>
#include <Geom_BezierSurface.hxx>
#include <Geom_Circle.hxx>
#include <Geom_Curve.hxx>
#include <Geom_Line.hxx>
#include <Geom_ConicalSurface.hxx>
#include <Geom_CylindricalSurface.hxx>
#include <Geom_ElementarySurface.hxx>
#include <Geom_Plane.hxx>
#include <Geom_RectangularTrimmedSurface.hxx>
#include <Geom_TrimmedCurve.hxx>
#include <GeomAPI_ExtremaCurveSurface.hxx>
#include <GeomAPI_IntCS.hxx>
#include <GeomAPI_ProjectPointOnCurve.hxx>
#include <GeomAPI_ProjectPointOnSurf.hxx>
#include <GeomAdaptor_Surface.hxx>
#include <GeomConvert.hxx>
#include <GeomConvert_BSplineSurfaceToBezierSurface.hxx>
#include <GeomConvert_CurveToAnaCurve.hxx>
#include <GProp_GProps.hxx>
#include <GCPnts_AbscissaPoint.hxx>
#include <GCPnts_UniformAbscissa.hxx>
#include <gp.hxx>
#include <gp_Ax2.hxx>
#include <gp_Circ.hxx>
#include <gp_Cone.hxx>
#include <gp_Lin.hxx>
#include <gp_Pln.hxx>
#include <gp_Pnt2d.hxx>
#include <gp_Trsf.hxx>
#include <IntTools_Context.hxx>
#include <Precision.hxx>
#include <TColGeom_Array2OfBezierSurface.hxx>
#include <TColgp_Array2OfPnt.hxx>
#include <TColStd_Array2OfReal.hxx>
#include <TopExp.hxx>
#include <TopExp_Explorer.hxx>
#include <TopLoc_Location.hxx>
#include <TopTools_DataMapOfShapeListOfShape.hxx>
#include <TopTools_DataMapOfShapeShape.hxx>
#include <TopTools_IndexedMapOfShape.hxx>
#include <TopTools_ListOfShape.hxx>
#include <TopTools_MapOfShape.hxx>
#include <TopoDS.hxx>
#include <TopoDS_Compound.hxx>
#include <TopoDS_Iterator.hxx>

#include <App/Datums.h>
#include <App/Document.h>
#include <Base/Console.h>
#include <Base/Converter.h>
#include <Base/Exception.h>
#include <Base/Sequencer.h>
#include <Base/Tools.h>
#include <Base/Translation.h>
#include <Mod/Part/App/FilletFallback.h>
#include <Mod/Part/App/KernelBudget.h>
#include <Mod/Part/App/MassProperties.h>
#include <Mod/Part/App/Tools.h>
#include <Mod/Part/App/TopoShapeMapper.h>
#include <Mod/Part/App/TopoShapeOpCode.h>

#include "FeatureRevolved.h"
#include "FirstContactConstruction.h"
#include "FirstContactJumps.h"
#include "StudioOwner.h"

using namespace PartDesign;

namespace PartDesign
{
// FeatureExtrude.cpp (ops#1149): a sketch curve drawn in pieces is one profile edge
TopoShape joinProfileEdgesOnOneCurve(const TopoShape& profile);

/* TRANSLATOR PartDesign::Revolved */

PROPERTY_SOURCE_ABSTRACT(PartDesign::Revolved, PartDesign::ProfileBased)  // NOLINT

const App::PropertyAngle::Constraints Revolved::floatAngle = {-360.0, 360.0, 1.0};
const char* Revolved::SideTypesEnums[] = {"One side", "Two sides", "Symmetric", nullptr};

namespace
{

// The point a side up to a vertex goes to (FreeCAD-CH ops#640 rank 21), in global coordinates:
// the linked vertex (of a part, a sketch or a datum point), or a coordinate system's point. As
// FeatureExtrude.cpp's, in a revolution's words
gp_Pnt revolveUpToVertexPoint(const App::PropertyLinkSub& link)
{
    App::DocumentObject* ref = link.getValue();
    if (!ref) {
        throw Base::ValueError(QT_TRANSLATE_NOOP("Exception", "Select the vertex to revolve up to"));
    }
    const auto& subs = link.getSubValues();
    if (subs.size() > 1) {
        throw Base::ValueError(
            QT_TRANSLATE_NOOP("Exception", "The vertex link names several elements; select one vertex")
        );
    }
    const std::string sub = subs.empty() ? std::string() : subs.front();
    App::DocumentObject* element = ref;
    if (!sub.empty() && ref->getDocument()) {
        if (auto named = ref->getDocument()->getObject(sub.c_str())) {
            element = named;
        }
    }
    if (auto point = freecad_cast<App::Point*>(element)) {
        return Base::convertTo<gp_Pnt>(point->getBasePoint());
    }
    const TopoShape shape = Part::Feature::getTopoShape(
        ref,
        Part::ShapeOption::NeedSubElement | Part::ShapeOption::ResolveLink
            | Part::ShapeOption::Transform,
        sub.empty() ? nullptr : sub.c_str()
    );
    if (shape.isNull() || shape.hasSubShape(TopAbs_EDGE)
        || shape.countSubShapes(TopAbs_VERTEX) != 1) {
        throw Base::ValueError(
            QT_TRANSLATE_NOOP("Exception", "Up to vertex: the reference isn't a vertex or a point")
        );
    }
    return BRep_Tool::Pnt(TopoDS::Vertex(shape.getSubShape(TopAbs_VERTEX, 1)));
}

// The angle, in (0, 2 pi), by which `from` turns about `axis` (its sense) until it reaches the
// half-plane through the axis and `target` (ops#640 rank 21)
double angleToVertex(const gp_Ax1& axis, const gp_Pnt& from, const gp_Pnt& target)
{
    const gp_Vec along(axis.Direction());
    auto radial = [&](const gp_Pnt& point) {
        const gp_Vec offset(axis.Location(), point);
        return offset - along * offset.Dot(along);
    };
    const gp_Vec start = radial(from);
    const gp_Vec end = radial(target);
    if (end.Magnitude() < Precision::Confusion()) {
        throw Base::ValueError(
            QT_TRANSLATE_NOOP("Exception", "The vertex lies on the axis: select a vertex off the axis")
        );
    }
    if (start.Magnitude() < Precision::Confusion()) {
        throw Base::ValueError("Up to vertex: the profile's centre lies on the axis");
    }
    double angle = std::atan2(start.Crossed(end).Dot(along), start.Dot(end));
    if (angle < 0.0) {
        angle += 2.0 * std::numbers::pi;
    }
    if (angle < Precision::Angular() || angle > 2.0 * std::numbers::pi - Precision::Angular()) {
        throw Base::ValueError(QT_TRANSLATE_NOOP(
            "Exception",
            "The vertex lies in the profile's half-plane: there is nothing to revolve"
        ));
    }
    return angle;
}

// Whether a side revolves up to a face (up to the first, last or a chosen face): the sweep up to
// the face (sweepUpToFace())
bool revolvesUpToFace(Revolved::RevolMethod method, Part::RevolMode revolMode)
{
    return method == Revolved::RevolMethod::ToFirst || method == Revolved::RevolMethod::ToFace
        || (method == Revolved::RevolMethod::ToLast && revolMode == Part::RevolMode::FuseWithBase);
}

bool isLegacyTwoAngles(const std::string& method)
{
    return method == "?TwoAngles" || method == "TwoAngles";
}

bool getProfileOrbit(const TopoShape& profileShape, const gp_Ax1& axis, gp_Pnt& center, gp_Vec& radial)
{
    // OCCT's default integration can put the centre far off on a profile bounded by a long
    // curved B-spline (ops#428)
    gp_Pnt profilePoint;
    if (!Part::MassProperties::centreOfMass(profileShape.getShape(), profilePoint)) {
        return false;
    }

    const gp_Vec axisVector(axis.Direction());
    const double parameter = gp_Vec(axis.Location(), profilePoint).Dot(axisVector);
    center = axis.Location();
    center.Translate(axisVector * parameter);
    radial = gp_Vec(center, profilePoint);
    return radial.Magnitude() > Precision::Confusion();
}

std::optional<double> getPlanarStartReferenceAngle(
    const TopoShape& profileShape,
    const TopoShape& referenceShape,
    const gp_Ax1& axis
)
{
    TopoShape referenceFace = referenceShape;
    if (referenceFace.shapeType(true) != TopAbs_FACE) {
        referenceFace = referenceFace.getSubTopoShape(TopAbs_FACE, 1);
    }

    BRepAdaptor_Surface surface(TopoDS::Face(referenceFace.getShape()));
    if (surface.GetType() != GeomAbs_Plane) {
        return std::nullopt;
    }

    gp_Pnt orbitCenter;
    gp_Vec radial;
    if (!getProfileOrbit(profileShape, axis, orbitCenter, radial)) {
        return std::nullopt;
    }

    const gp_Pln plane = surface.Plane();
    const gp_Vec normal(plane.Axis().Direction());
    const gp_Vec tangent = gp_Vec(axis.Direction()).Crossed(radial);
    const double cosineCoefficient = radial.Dot(normal);
    const double sineCoefficient = tangent.Dot(normal);
    const double constant = gp_Vec(plane.Location(), orbitCenter).Dot(normal);
    const double amplitude = std::hypot(cosineCoefficient, sineCoefficient);

    if (amplitude <= Precision::Confusion()) {
        if (std::fabs(constant) <= Precision::Confusion()) {
            return 0.0;
        }
        return std::nullopt;
    }

    const double solution = -constant / amplitude;
    if (solution < -1.0 - Precision::Confusion() || solution > 1.0 + Precision::Confusion()) {
        return std::nullopt;
    }

    const double phase = std::atan2(sineCoefficient, cosineCoefficient);
    const double delta = std::acos(std::clamp(solution, -1.0, 1.0));
    return std::min(normalizeAngleRadians(phase + delta), normalizeAngleRadians(phase - delta));
}

// A face without a wire (a datum or origin plane) or with an infinite bounding box: BRepFeat
// trims it (BRepFeat::FaceUntil), and a boolean can't measure it.
bool isUnboundedFace(const TopoShape& face)
{
    if (face.isNull()) {
        return false;
    }
    if (!TopExp_Explorer(face.getShape(), TopAbs_WIRE).More()) {
        return true;
    }
    Base::BoundBox3d faceBox = face.getBoundBox();
    return !faceBox.IsValid() || Precision::IsInfinite(faceBox.CalcDiagonalLength());
}

// The area, adaptive also when forceAdaptive: the areas compared below are integrated the same
// way, adaptive when either input needs it (ops#428)
double faceArea(const TopoDS_Shape& shape, bool forceAdaptive = false)
{
    return Part::MassProperties::area(shape, forceAdaptive);
}

bool eitherNeedsAdaptive(const TopoDS_Shape& shape, const TopoDS_Shape& other)
{
    return Part::MassProperties::needsAdaptive(shape) || Part::MassProperties::needsAdaptive(other);
}

// Whether two faces lie on the same plane.
bool onSamePlane(const TopoDS_Face& face, const TopoDS_Face& other)
{
    BRepAdaptor_Surface surface(face);
    BRepAdaptor_Surface otherSurface(other);
    if (surface.GetType() != GeomAbs_Plane || otherSurface.GetType() != GeomAbs_Plane) {
        return false;
    }
    const gp_Pln plane = surface.Plane();
    const gp_Pln otherPlane = otherSurface.Plane();
    return plane.Axis().IsParallel(otherPlane.Axis(), Precision::Angular())
        && otherPlane.Distance(plane.Location()) <= Precision::Confusion();
}

// Whether two bounded faces cover the same points: the area they share is the area of each.
// Holes count, and so do curved faces and faces whose seams differ (a disk and its mirror image).
bool coversSamePoints(const TopoShape& face, const TopoShape& other)
{
    try {
        const bool adaptive = eitherNeedsAdaptive(face.getShape(), other.getShape());
        const double area = faceArea(face.getShape(), adaptive);
        const double otherArea = faceArea(other.getShape(), adaptive);
        BRepAlgoAPI_Common common(face.getShape(), other.getShape());
        if (!common.IsDone() || area <= Precision::Confusion()) {
            return false;
        }
        const double shared = faceArea(common.Shape(), adaptive);
        const double tolerance = area * 1e-6;
        return std::fabs(shared - area) <= tolerance && std::fabs(shared - otherArea) <= tolerance;
    }
    catch (const Standard_Failure&) {
        return false;
    }
}

// Whether a bounded face reaches a plane: it crosses the plane or touches it.
bool reachesPlane(const TopoShape& face, const gp_Pln& plane)
{
    const Base::BoundBox3d box = face.getBoundBox();
    const gp_Pnt center(box.GetCenter().x, box.GetCenter().y, box.GetCenter().z);
    Standard_Real u = 0.0;
    Standard_Real v = 0.0;
    ElSLib::Parameters(plane, center, u, v);
    // The face's points project within its diagonal of its centre's projection.
    const double reach = box.CalcDiagonalLength() + 1.0;
    const TopoDS_Face planeFace
        = BRepBuilderAPI_MakeFace(plane, u - reach, u + reach, v - reach, v + reach).Face();
    BRepExtrema_DistShapeShape distance(face.getShape(), planeFace);
    if (!distance.IsDone()) {
        throw Base::RuntimeError(
            "Symmetric: could not measure the up-to face's distance to the profile plane"
        );
    }
    return distance.Value() <= Precision::Confusion();
}

// The face the profile is checked against: the up-to face itself, or for an unbounded face (a
// datum plane, a whole cylinder) a face on its surface that holds every point the sweep of the
// profile about the axis can reach, since booleans and distances can't take an unbounded face.
// The sweep's points lie within reach of the surface's location, and an elementary surface's
// unbounded parameters are lengths (a cone's along its generatrix: within 2 reach + its radius),
// so a face trimmed to those holds them. An unbounded face on another kind of surface fails (the
// PR 273 review's M2: a whole cylinder went unchecked).
TopoDS_Face reachableUpToFace(
    const TopoShape& upToFace,
    const TopoShape& profile,
    const gp_Ax1& axis
)
{
    const TopoDS_Face& face = TopoDS::Face(upToFace.getShape());
    if (!isUnboundedFace(upToFace)) {
        return face;
    }
    Handle(Geom_Surface) surface = BRep_Tool::Surface(face);
    Handle(Geom_Surface) basis = surface;
    Handle(Geom_RectangularTrimmedSurface) trimmed
        = Handle(Geom_RectangularTrimmedSurface)::DownCast(surface);
    if (!trimmed.IsNull()) {
        basis = trimmed->BasisSurface();
    }
    Standard_Real uMin = 0.0;
    Standard_Real uMax = 0.0;
    Standard_Real vMin = 0.0;
    Standard_Real vMax = 0.0;
    surface->Bounds(uMin, uMax, vMin, vMax);
    if (Precision::IsInfinite(uMin) || Precision::IsInfinite(uMax) || Precision::IsInfinite(vMin)
        || Precision::IsInfinite(vMax)) {
        Handle(Geom_ElementarySurface) elementary = Handle(Geom_ElementarySurface)::DownCast(basis);
        if (elementary.IsNull()) {
            throw Base::RuntimeError(QT_TRANSLATE_NOOP(
                "Exception",
                "The up-to face is unbounded, and its kind of surface can't be checked against "
                "the profile. Use a bounded face."
            ));
        }
        double radius = 0.0;
        if (auto cylinder = Handle(Geom_CylindricalSurface)::DownCast(elementary);
            !cylinder.IsNull()) {
            radius = cylinder->Radius();
        }
        else if (auto cone = Handle(Geom_ConicalSurface)::DownCast(elementary); !cone.IsNull()) {
            radius = cone->RefRadius();
        }
        // A point of the profile within d of the axis location sweeps within 2 d of it.
        const Base::BoundBox3d bounds = profile.getBoundBox();
        const gp_Pnt center(bounds.GetCenter().x, bounds.GetCenter().y, bounds.GetCenter().z);
        const double reach = elementary->Location().Distance(axis.Location())
            + 2.0 * (axis.Location().Distance(center) + bounds.CalcDiagonalLength() / 2.0);
        const double limit = 2.0 * reach + radius + 1.0;
        // Only infinite bounds: a cylinder's or cone's periodic range, cut to the limit, lost
        // part of the surface when the limit was under 2 pi (the PR 273 verification's Low).
        auto clamp = [limit](Standard_Real& low, Standard_Real& high) {
            if (Precision::IsInfinite(low)) {
                low = Precision::IsInfinite(high) ? -limit : std::min(-limit, high - 1.0);
            }
            if (Precision::IsInfinite(high)) {
                high = std::max(limit, low + 1.0);
            }
        };
        clamp(uMin, uMax);
        clamp(vMin, vMax);
    }
    BRepBuilderAPI_MakeFace maker(surface, uMin, uMax, vMin, vMax, Precision::Confusion());
    if (!maker.IsDone()) {
        throw Base::RuntimeError(
            QT_TRANSLATE_NOOP("Exception", "Could not check the up-to face against the profile")
        );
    }
    return maker.Face();
}

// A copy of the up-to face with its seams' tolerance cut back to what their curves need, or a null
// face when that changes no seam's tolerance. A seam isn't a boundary: the face goes on across it,
// so its tolerance says nothing about where the face is. Raised with the rest of the face's
// (fixTolerance, a tolerant import), it let the splitter merge the seam with a face of the sweep
// that it runs nearly along: up to a torus turned so that its seam meridian dips 0.1 inside the
// profile's outer cylinder, with the base's tolerance 0.02 the sweep went on into the torus (39.04
// instead of 13.35), and with 0.03 it came out 1.25 short, with no error, whichever way the torus
// was parametrized (ops#293, q4). The face's other edges keep theirs: a face flush with the
// profile within its tolerance relies on it (ops#338).
TopoDS_Face withExactSeams(const TopoDS_Face& face)
{
    BRepBuilderAPI_Copy copy(face);
    const TopoDS_Face result = TopoDS::Face(copy.Shape());
    BRep_Builder builder;
    bool changed = false;
    for (TopExp_Explorer explorer(result, TopAbs_EDGE); explorer.More(); explorer.Next()) {
        const TopoDS_Edge& edge = TopoDS::Edge(explorer.Current());
        if (BRep_Tool::Degenerated(edge) || !BRep_Tool::IsClosed(edge, result)) {
            continue;
        }
        const double before = BRep_Tool::Tolerance(edge);
        builder.UpdateEdge(edge, Precision::Confusion());
        builder.SameParameter(edge, Standard_False);
        BRepLib::SameParameter(edge, Precision::Confusion());
        changed = changed || BRep_Tool::Tolerance(edge) < before - Precision::Confusion();
    }
    return changed ? result : TopoDS_Face();
}

// The tolerance of the checks of the profile against the up-to face, ten times the largest of
// the shapes' own: section edges along a curved boundary are approximations (the PR 273 review's
// L2).
double profileCheckTolerance(const TopoDS_Shape& profile, const TopoDS_Face& face)
{
    double tolerance = std::max(Precision::Confusion(), BRep_Tool::Tolerance(face));
    for (TopExp_Explorer faces(profile, TopAbs_FACE); faces.More(); faces.Next()) {
        tolerance = std::max(tolerance, BRep_Tool::Tolerance(TopoDS::Face(faces.Current())));
    }
    for (TopExp_Explorer edges(profile, TopAbs_EDGE); edges.More(); edges.Next()) {
        tolerance = std::max(tolerance, BRep_Tool::Tolerance(TopoDS::Edge(edges.Current())));
    }
    return 10.0 * tolerance;
}

// The tolerance of the check whether the up-to face cuts through the profile: ten times the
// profile's, as profileCheckTolerance(), but only twice the face's. With ten times a face
// tolerance of 1e-3, a profile reaching 0.005 past the face passed as touching it, and the sweep
// then failed saying part of the profile goes all the way round (ops#338).
double cutThroughTolerance(const TopoDS_Shape& profile, const TopoDS_Face& face)
{
    double tolerance = Precision::Confusion();
    for (TopExp_Explorer faces(profile, TopAbs_FACE); faces.More(); faces.Next()) {
        tolerance = std::max(tolerance, BRep_Tool::Tolerance(TopoDS::Face(faces.Current())));
    }
    for (TopExp_Explorer edges(profile, TopAbs_EDGE); edges.More(); edges.Next()) {
        tolerance = std::max(tolerance, BRep_Tool::Tolerance(TopoDS::Edge(edges.Current())));
    }
    return std::max(10.0 * tolerance, 2.0 * BRep_Tool::Tolerance(face));
}

// Whether the up-to face cuts through the profile: the profile's points on the face are already
// there, those on one side of it meet it at once, and the others only later or never. BRepFeat
// then revolved nothing, with no error, on one side, two sides and Symmetric (ops#289). A face
// that only touches the profile's boundary doesn't cut through it. A section that fails throws:
// the revolution mustn't go on unchecked (the PR 273 review's M1).
// The face is sectioned with the profile's plane, not with the profile: where the face runs along
// a profile edge that leaves it tangentially, the section with the profile came back as one edge
// along the whole boundary, or empty (ops#293 round 1). The section is then classified against the
// profile at points every size / 1024 along it, within the profile's bounding box, the resolution
// of the certificate (tryToRevolveToFace): not exactly. A stretch inside the profile shorter than
// that can slip through. Three points per section edge, or one per piece of the section's common
// with the profile, missed a section that runs along the boundary and inside it where the edge
// bulges out; and that common came back as the profile's own edge, bulge and all, so its points
// were all on the boundary (testRevolutionUpToFaceAlongBulgingProfileEdge, ops#334).
bool cutsThroughProfile(const TopoShape& profile, const TopoDS_Face& face, double tolerance)
{
    auto checkFailed = []() {
        return Base::RuntimeError(QT_TRANSLATE_NOOP(
            "Exception",
            "Could not check whether the up-to face cuts through the profile"
        ));
    };
    const Base::BoundBox3d box = profile.getBoundBox();
    const double size = box.CalcDiagonalLength();
    TopoDS_Shape sectionShape;
    try {
        TopoDS_Shape carrier = profile.getShape();
        gp_Pln plane;
        if (profile.findPlane(plane)) {
            // A face on the profile's plane that holds the profile with a margin.
            const gp_Pnt center(box.GetCenter().x, box.GetCenter().y, box.GetCenter().z);
            Standard_Real u = 0.0;
            Standard_Real v = 0.0;
            ElSLib::Parameters(plane, center, u, v);
            const double reach = size + 1.0;
            carrier = BRepBuilderAPI_MakeFace(plane, u - reach, u + reach, v - reach, v + reach)
                          .Face();
        }
        BRepAlgoAPI_Section section(carrier, face);
        if (!section.IsDone()) {
            throw checkFailed();
        }
        sectionShape = section.Shape();
    }
    catch (const Standard_Failure&) {
        throw checkFailed();
    }
    // A point the classifier puts on the boundary counts as inside when it is farther than the
    // tolerance from the profile's edges: on a line that runs along a boundary edge, the
    // classifier's answer can't be relied on.
    Base::BoundBox3d reach = box;
    reach.Enlarge(tolerance);
    TopoDS_Compound boundary;
    BRep_Builder builder;
    builder.MakeCompound(boundary);
    for (TopExp_Explorer edges(profile.getShape(), TopAbs_EDGE); edges.More(); edges.Next()) {
        builder.Add(boundary, edges.Current());
    }
    const double step = std::max(size / 1024.0, 2.0 * tolerance);
    for (TopExp_Explorer edges(sectionShape, TopAbs_EDGE); edges.More(); edges.Next()) {
        // Within twice the section edge's own tolerance, a point may be on the boundary
        const double within
            = std::max(tolerance, 2.0 * BRep_Tool::Tolerance(TopoDS::Edge(edges.Current())));
        BRepAdaptor_Curve curve(TopoDS::Edge(edges.Current()));
        const double first = curve.FirstParameter();
        const double last = curve.LastParameter();
        const double length = GCPnts_AbscissaPoint::Length(curve);
        const int count = std::max(3, static_cast<int>(std::ceil(length / step)) + 1);
        GCPnts_UniformAbscissa points(curve, count, first, last);
        for (int i = 1; i <= count; ++i) {
            const double parameter = points.IsDone()
                ? points.Parameter(i)
                : first + (last - first) * (i - 1) / (count - 1);
            const gp_Pnt point = curve.Value(parameter);
            if (!reach.IsInBox(Base::Vector3d(point.X(), point.Y(), point.Z()))) {
                continue;
            }
            for (TopExp_Explorer faces(profile.getShape(), TopAbs_FACE); faces.More();
                 faces.Next()) {
                const TopoDS_Face& profileFace = TopoDS::Face(faces.Current());
                BRepClass_FaceClassifier classifier(profileFace, point, within);
                if (classifier.State() == TopAbs_IN) {
                    return true;
                }
                if (classifier.State() == TopAbs_ON) {
                    BRepExtrema_DistShapeShape distance(
                        BRepBuilderAPI_MakeVertex(point).Vertex(),
                        boundary
                    );
                    if (!distance.IsDone()) {
                        throw checkFailed();
                    }
                    if (distance.Value() > within) {
                        return true;
                    }
                }
            }
        }
    }
    return false;
}

// Whether the profile's circles about the axis come back to the profile's plane inside the profile
// before a whole turn. They meet the plane again at the mirror image of their start across the
// plane through the axis square to the profile's plane, so this is a common of the profile with
// its mirror image. The sweep then overlaps itself, and a turn up to a face isn't defined there
// (an axis off the profile's plane; ops#293 round 5). With the axis in the profile's plane the
// mirror image lies across the axis, and touches the profile at most along it.
bool returnsToProfile(const TopoShape& profile, const gp_Ax1& axis)
{
    gp_Pln plane;
    if (!profile.findPlane(plane)) {
        throw Base::RuntimeError(
            QT_TRANSLATE_NOOP("Exception", "Could not check the revolution up to the face")
        );
    }
    const gp_Vec across = gp_Vec(axis.Direction()).Crossed(gp_Vec(plane.Axis().Direction()));
    if (across.Magnitude() <= Precision::Angular()) {
        // An axis square to the profile's plane turns it within its plane
        return true;
    }
    gp_Trsf mirror;
    mirror.SetMirror(gp_Ax2(axis.Location(), gp_Dir(across)));
    try {
        const TopoDS_Shape image = BRepBuilderAPI_Transform(profile.getShape(), mirror, true).Shape();
        BRepAlgoAPI_Common common(profile.getShape(), image);
        if (!common.IsDone()) {
            throw Base::RuntimeError(
                QT_TRANSLATE_NOOP("Exception", "Could not check the revolution up to the face")
            );
        }
        const bool adaptive = Part::MassProperties::needsAdaptive(profile.getShape());
        return faceArea(common.Shape(), adaptive) > 1e-9 * faceArea(profile.getShape(), adaptive);
    }
    catch (const Standard_Failure&) {
        throw Base::RuntimeError(
            QT_TRANSLATE_NOOP("Exception", "Could not check the revolution up to the face")
        );
    }
}

// Points of a profile or a face: its vertices, points along its edges (one per sixteenth of its
// bounding box's diagonal, from one up to seven per edge: a profile of many short edges cost 7
// distance checks per edge), and points inside its faces (a grid over each face's bounds, and the
// face classifier's own point).
std::vector<gp_Pnt> profileSamples(const TopoDS_Shape& profile)
{
    std::vector<gp_Pnt> points;
    Bnd_Box box;
    BRepBndLib::Add(profile, box);
    const double spacing = box.IsVoid() ? 0.0 : std::sqrt(box.SquareExtent()) / 16.0;
    for (TopExp_Explorer vertices(profile, TopAbs_VERTEX); vertices.More(); vertices.Next()) {
        points.push_back(BRep_Tool::Pnt(TopoDS::Vertex(vertices.Current())));
    }
    for (TopExp_Explorer edges(profile, TopAbs_EDGE); edges.More(); edges.Next()) {
        const TopoDS_Edge& edge = TopoDS::Edge(edges.Current());
        if (BRep_Tool::Degenerated(edge)) {
            continue;
        }
        BRepAdaptor_Curve curve(edge);
        int samples = 7;
        if (spacing > Precision::Confusion()) {
            const double length = GCPnts_AbscissaPoint::Length(curve);
            samples = std::clamp(static_cast<int>(std::ceil(length / spacing)), 1, 7);
        }
        for (int i = 1; i <= samples; ++i) {
            points.push_back(curve.Value(
                curve.FirstParameter()
                + (curve.LastParameter() - curve.FirstParameter()) * i / (samples + 1)
            ));
        }
    }
    for (TopExp_Explorer faces(profile, TopAbs_FACE); faces.More(); faces.Next()) {
        const TopoDS_Face& face = TopoDS::Face(faces.Current());
        Standard_Real uMin = 0.0;
        Standard_Real uMax = 0.0;
        Standard_Real vMin = 0.0;
        Standard_Real vMax = 0.0;
        BRepTools::UVBounds(face, uMin, uMax, vMin, vMax);
        BRepAdaptor_Surface surface(face);
        constexpr int steps = 6;
        for (int i = 1; i < steps; ++i) {
            for (int j = 1; j < steps; ++j) {
                const gp_Pnt2d uv(
                    uMin + (uMax - uMin) * i / steps,
                    vMin + (vMax - vMin) * j / steps
                );
                BRepClass_FaceClassifier classifier(face, uv, Precision::Confusion());
                if (classifier.State() == TopAbs_IN) {
                    points.push_back(surface.Value(uv.X(), uv.Y()));
                }
            }
        }
        try {
            gp_Pnt point;
            gp_Pnt2d uv;
            if (BOPTools_AlgoTools3D::PointInFace(face, point, uv, new IntTools_Context) == 0) {
                points.push_back(point);
            }
        }
        catch (const Standard_Failure&) {
            // The grid's points stand.
        }
    }
    return points;
}

// Parameters on a face's surface moved into the face's own range where the surface is periodic:
// intersections give them in the surface's base period, and a face on [5.87, 6.48] of a cylinder
// then classified OUT where it held them (the PR 273 round 5 verification's B). Centred on the
// face's range, so a point on its boundary stays on it.
gp_Pnt2d intoFaceRange(const TopoDS_Face& face, const Handle(Geom_Surface)& surface, const gp_Pnt2d& uv)
{
    Standard_Real uMin = 0.0;
    Standard_Real uMax = 0.0;
    Standard_Real vMin = 0.0;
    Standard_Real vMax = 0.0;
    BRepTools::UVBounds(face, uMin, uMax, vMin, vMax);
    gp_Pnt2d moved = uv;
    if (surface->IsUPeriodic()) {
        const double half = 0.5 * surface->UPeriod();
        moved.SetX(ElCLib::InPeriod(uv.X(), 0.5 * (uMin + uMax) - half, 0.5 * (uMin + uMax) + half));
    }
    if (surface->IsVPeriodic()) {
        const double half = 0.5 * surface->VPeriod();
        moved.SetY(ElCLib::InPeriod(uv.Y(), 0.5 * (vMin + vMax) - half, 0.5 * (vMin + vMax) + half));
    }
    return moved;
}

// A face's surface trimmed to the face's parameter bounds, widened by a hundredth of them and
// kept within the surface's own bounds; a periodic direction the face nearly fills stays whole.
// GeomAPI_IntCS against a whole extruded surface, unbounded along the extrusion, found none or
// one of the five points where a circle crosses an open wavy wall, and all five against the
// trimmed one: a check that misses the first contact expects the tool to go on to a later one
// (the PR 279 round 2 verification's 4: a correct Revolution refused).
Handle(Geom_Surface) trimmedToFace(const TopoDS_Face& face, const Handle(Geom_Surface)& surface)
{
    Standard_Real uMin = 0.0;
    Standard_Real uMax = 0.0;
    Standard_Real vMin = 0.0;
    Standard_Real vMax = 0.0;
    BRepTools::UVBounds(face, uMin, uMax, vMin, vMax);
    Standard_Real uLow = 0.0;
    Standard_Real uHigh = 0.0;
    Standard_Real vLow = 0.0;
    Standard_Real vHigh = 0.0;
    surface->Bounds(uLow, uHigh, vLow, vHigh);
    // Whether to trim one direction, and to what
    auto widen = [](Standard_Real& low, Standard_Real& high, double boundLow, double boundHigh,
                    bool periodic, double period) {
        const double margin = 0.01 * (high - low);
        if (periodic) {
            if (high - low + 2.0 * margin >= period) {
                return false;
            }
            low -= margin;
            high += margin;
            return true;
        }
        low = std::max(low - margin, boundLow);
        high = std::min(high + margin, boundHigh);
        return high - low > Precision::PConfusion();
    };
    const bool trimU = widen(
        uMin,
        uMax,
        uLow,
        uHigh,
        surface->IsUPeriodic(),
        surface->IsUPeriodic() ? surface->UPeriod() : 0.0
    );
    const bool trimV = widen(
        vMin,
        vMax,
        vLow,
        vHigh,
        surface->IsVPeriodic(),
        surface->IsVPeriodic() ? surface->VPeriod() : 0.0
    );
    try {
        if (trimU && trimV) {
            return new Geom_RectangularTrimmedSurface(surface, uMin, uMax, vMin, vMax);
        }
        if (trimU) {
            return new Geom_RectangularTrimmedSurface(surface, uMin, uMax, Standard_True);
        }
        if (trimV) {
            return new Geom_RectangularTrimmedSurface(surface, vMin, vMax, Standard_False);
        }
    }
    catch (const Standard_Failure&) {
        // The whole surface
    }
    return surface;
}

// Where a circle surely meets a face: its parameters (angles from its X direction) at the points
// where it crosses or touches the face's surface on the face (the face classifier says in or on,
// within the tolerance). Quick, unlike the exact distance to a face of many edges (16 ms a circle
// against 84 edges); none found means only "not shown", for the exact distance to settle. With
// `firstOnly`, the first one found: whether the circle meets the face at all.
std::vector<double> circleContactsQuickly(
    const gp_Circ& circle,
    const TopoDS_Face& face,
    double tolerance,
    bool firstOnly = false
)
{
    std::vector<double> contacts;
    try {
        const Handle(Geom_Circle) curve = new Geom_Circle(circle);
        const Handle(Geom_Surface) surface = BRep_Tool::Surface(face);
        std::vector<std::pair<double, gp_Pnt2d>> candidates;
        GeomAPI_IntCS crossing(curve, trimmedToFace(face, surface));
        if (crossing.IsDone()) {
            for (int i = 1; i <= crossing.NbPoints(); ++i) {
                Standard_Real u = 0.0;
                Standard_Real v = 0.0;
                Standard_Real w = 0.0;
                crossing.Parameters(i, u, v, w);
                candidates.emplace_back(w, gp_Pnt2d(u, v));
            }
        }
        GeomAPI_ExtremaCurveSurface touching(curve, surface);
        if (!touching.Extrema().IsParallel()) {
            for (int i = 1; i <= touching.NbExtrema(); ++i) {
                if (touching.Distance(i) > tolerance) {
                    continue;
                }
                Standard_Real w = 0.0;
                Standard_Real u = 0.0;
                Standard_Real v = 0.0;
                touching.Parameters(i, w, u, v);
                candidates.emplace_back(w, gp_Pnt2d(u, v));
            }
        }
        for (const auto& [angle, uv] : candidates) {
            BRepClass_FaceClassifier classifier(face, intoFaceRange(face, surface, uv), tolerance);
            if (classifier.State() == TopAbs_IN || classifier.State() == TopAbs_ON) {
                contacts.push_back(ElCLib::InPeriod(angle, 0.0, 2.0 * std::numbers::pi));
                if (firstOnly) {
                    break;
                }
            }
        }
    }
    catch (const Standard_Failure&) {
        // Not shown: the exact distance decides.
    }
    return contacts;
}

// The parameter rectangle on a face's surface that holds the face and every point of the sweep
// (whose bounding box is `sweep`) on that surface (the PR 273 verification's item 1: a profile
// edge poking past the face's outer edge between the samples slipped when the rectangle was only
// the face's bounds). A plane: the face's bounds and the sweep's box projected. A cylinder or
// cone: a whole turn, and along the axis the sweep's box (a cone stops at its apex, on the face's
// side). A sphere or torus: the whole surface. Another surface: one period where it is periodic,
// its bounds where they are finite, and where they aren't (a length along an extrusion or an
// offset) the face's bounds widened by the size of the face and the sweep together.
void sweepRectangle(
    const TopoDS_Face& face,
    const Bnd_Box& sweep,
    Standard_Real& uMin,
    Standard_Real& uMax,
    Standard_Real& vMin,
    Standard_Real& vMax
)
{
    constexpr double turn = 2.0 * std::numbers::pi;
    BRepTools::UVBounds(face, uMin, uMax, vMin, vMax);
    const Handle(Geom_Surface) surface = BRep_Tool::Surface(face);
    const GeomAdaptor_Surface adaptor(surface);
    std::vector<gp_Pnt> corners;
    if (!sweep.IsVoid()) {
        Standard_Real x[2];
        Standard_Real y[2];
        Standard_Real z[2];
        sweep.Get(x[0], y[0], z[0], x[1], y[1], z[1]);
        for (int i = 0; i < 8; ++i) {
            corners.emplace_back(x[i & 1], y[(i >> 1) & 1], z[(i >> 2) & 1]);
        }
    }
    auto widen = [](Standard_Real value, Standard_Real& low, Standard_Real& high) {
        low = std::min(low, value);
        high = std::max(high, value);
    };
    switch (adaptor.GetType()) {
        case GeomAbs_Plane:
            for (const gp_Pnt& corner : corners) {
                Standard_Real u = 0.0;
                Standard_Real v = 0.0;
                ElSLib::Parameters(adaptor.Plane(), corner, u, v);
                widen(u, uMin, uMax);
                widen(v, vMin, vMax);
            }
            return;
        case GeomAbs_Cylinder:
            uMax = uMin + turn;
            for (const gp_Pnt& corner : corners) {
                Standard_Real u = 0.0;
                Standard_Real v = 0.0;
                ElSLib::Parameters(adaptor.Cylinder(), corner, u, v);
                widen(v, vMin, vMax);
            }
            return;
        case GeomAbs_Cone: {
            uMax = uMin + turn;
            const gp_Cone cone = adaptor.Cone();
            const double faceVMin = vMin;
            const double faceVMax = vMax;
            // A point at height h along the axis has v = h / cos(semi-angle)
            for (const gp_Pnt& corner : corners) {
                const double height = gp_Vec(cone.Location(), corner)
                                          .Dot(gp_Vec(cone.Axis().Direction()));
                widen(height / std::cos(cone.SemiAngle()), vMin, vMax);
            }
            if (std::abs(std::sin(cone.SemiAngle())) > Precision::Angular()) {
                const double apex = -cone.RefRadius() / std::sin(cone.SemiAngle());
                if (faceVMin >= apex - Precision::Confusion()) {
                    vMin = std::max(vMin, apex);
                }
                else if (faceVMax <= apex + Precision::Confusion()) {
                    vMax = std::min(vMax, apex);
                }
            }
            return;
        }
        case GeomAbs_Sphere:
            uMax = uMin + turn;
            vMin = -std::numbers::pi / 2.0;
            vMax = std::numbers::pi / 2.0;
            return;
        case GeomAbs_Torus:
            uMax = uMin + turn;
            vMax = vMin + turn;
            return;
        default:
            break;
    }
    Standard_Real boundUMin = 0.0;
    Standard_Real boundUMax = 0.0;
    Standard_Real boundVMin = 0.0;
    Standard_Real boundVMax = 0.0;
    surface->Bounds(boundUMin, boundUMax, boundVMin, boundVMax);
    Bnd_Box both = sweep;
    BRepBndLib::Add(face, both);
    const double reach = both.IsVoid() ? 0.0 : std::sqrt(both.SquareExtent());
    auto cover = [reach](
                     bool periodic,
                     double period,
                     Standard_Real boundLow,
                     Standard_Real boundHigh,
                     Standard_Real& low,
                     Standard_Real& high
                 ) {
        if (periodic) {
            high = low + period;
            return;
        }
        low = Precision::IsInfinite(boundLow) ? low - reach : boundLow;
        high = Precision::IsInfinite(boundHigh) ? high + reach : boundHigh;
    };
    cover(
        surface->IsUPeriodic(),
        surface->IsUPeriodic() ? surface->UPeriod() : 0.0,
        boundUMin,
        boundUMax,
        uMin,
        uMax
    );
    cover(
        surface->IsVPeriodic(),
        surface->IsVPeriodic() ? surface->VPeriod() : 0.0,
        boundVMin,
        boundVMax,
        vMin,
        vMax
    );
}

// The gaps in the face's reach on its own surface: what sweepRectangle() holds beyond the face.
// Within the face's own parameter bounds, the rectangle less the face: its holes (inner wires),
// and notches or slots cut into its outer boundary. Beyond them, the strips up to the sweep's
// rectangle, which hold none of the face and need no boolean: a Cut of a whole turn of a
// cylinder came back empty. A null shape within when the face fills its bounds, which the areas
// tell at once, and no strips where the sweep stays within them. The rectangle is built on the surface as BRep_Tool gives it, already moved for a located face; a
// hole's own face built on that copy from the face's inner wire, whose curves are on the
// original surface, made the classifier refuse a valid case (the PR 273 verification's Low). The
// Cut fails closed: its area must be the rectangle's less the face's (the PR 273 verification's
// item 3).
struct FaceGaps
{
    TopoDS_Shape within;
    std::vector<TopoDS_Face> beyond;
};

FaceGaps faceGaps(const TopoDS_Face& face, const Bnd_Box& sweep)
{
    auto checkFailed = []() {
        return Base::RuntimeError(
            QT_TRANSLATE_NOOP("Exception", "Could not check whether the profile meets the up-to face")
        );
    };
    Standard_Real uMin = 0.0;
    Standard_Real uMax = 0.0;
    Standard_Real vMin = 0.0;
    Standard_Real vMax = 0.0;
    BRepTools::UVBounds(face, uMin, uMax, vMin, vMax);
    Standard_Real wideUMin = 0.0;
    Standard_Real wideUMax = 0.0;
    Standard_Real wideVMin = 0.0;
    Standard_Real wideVMax = 0.0;
    sweepRectangle(face, sweep, wideUMin, wideUMax, wideVMin, wideVMax);
    const Handle(Geom_Surface) surface = BRep_Tool::Surface(face);
    // An elementary surface's trim would refuse the strips beyond it
    Handle(Geom_Surface) wideSurface = surface;
    if (auto trimmed = Handle(Geom_RectangularTrimmedSurface)::DownCast(surface);
        !trimmed.IsNull()
        && trimmed->BasisSurface()->IsKind(STANDARD_TYPE(Geom_ElementarySurface))) {
        wideSurface = trimmed->BasisSurface();
    }
    auto rectangle = [&](const Handle(Geom_Surface)& on,
                         Standard_Real u0,
                         Standard_Real u1,
                         Standard_Real v0,
                         Standard_Real v1) {
        BRepBuilderAPI_MakeFace maker(on, u0, u1, v0, v1, Precision::Confusion());
        if (!maker.IsDone()) {
            throw checkFailed();
        }
        return maker.Face();
    };
    FaceGaps gaps;
    const TopoDS_Face own = rectangle(surface, uMin, uMax, vMin, vMax);
    const bool adaptive = eitherNeedsAdaptive(own, face);
    const double ownArea = faceArea(own, adaptive);
    const double inside = ownArea - faceArea(face, adaptive);
    if (inside > 1e-9 * ownArea) {
        BRepAlgoAPI_Cut cut(own, face);
        if (!cut.IsDone() || cut.Shape().IsNull()
            || std::abs(faceArea(cut.Shape(), adaptive) - inside) > 1e-6 * ownArea) {
            throw checkFailed();
        }
        gaps.within = cut.Shape();
    }
    const std::array<std::array<Standard_Real, 4>, 4> strips {{
        {wideUMin, uMin, wideVMin, wideVMax},
        {uMax, wideUMax, wideVMin, wideVMax},
        {uMin, uMax, wideVMin, vMin},
        {uMin, uMax, vMax, wideVMax},
    }};
    for (const auto& [u0, u1, v0, v1] : strips) {
        if (u1 - u0 <= Precision::PConfusion() || v1 - v0 <= Precision::PConfusion()) {
            continue;
        }
        const TopoDS_Face strip = rectangle(wideSurface, u0, u1, v0, v1);
        if (faceArea(strip, adaptive) <= 1e-9 * ownArea) {
            continue;
        }
        gaps.beyond.push_back(strip);
    }
    return gaps;
}

// How the profile meets the up-to face as it turns about the axis (profileReach())
enum class ProfileReach
{
    MeetsFace,
    // Part of the profile never meets the face
    MissesFace,
    // Part of the profile turns through a gap in the face before it first meets the face
    CrossesGapFirst,
    // Part of a profile face turns past the face's outer edge before it meets the face, while
    // another part of it stops at the face
    PassesEdgeFirst,
};

// How the profile meets the up-to face as it turns about the axis, in the revolution's direction
// (positive about the axis, as BRepFeat turns). A point of the profile whose circle stays farther
// than the tolerance from the face has nowhere to stop, and BRepFeat revolved it all the way
// round or not at all, with no error: a face touching the profile's boundary where the profile's
// nearer points never reach it, or a face trimmed away from the profile plane (the PR 273
// review's M3). A point that turns through a gap within the face's bounds (faceGaps(): holes,
// notches, slots) before it first meets the face went on past where it should have stopped:
// BRepFeat keeps a hole, and gave 29.07 instead of 12.58 for a wall through the axis with a hole
// where the profile's points meet the wall's far half later (the PR 273 verification's item 2,
// ops#299). The points are samples of the profile, and samples of the gaps where the profile's
// points turn through them (the gaps within the profile revolved a whole turn): a gap narrower
// than the profile samples' spacing, or only partly in the profile's way, slipped between them
// (the PR 273 verifications), and so did a profile edge poking past the face's outer edge (item
// 1: the strips beyond the face's bounds). Each gap point checked is on a profile point's
// circle, and is refused only when its whole circle, or within the face's bounds the arc from
// the profile to it, stays clear of the face, so a refusal is never wrong. Both booleans fail
// closed (item 3).
ProfileReach profileReach(
    const TopoShape& profile,
    const TopoDS_Face& face,
    const gp_Ax1& axis,
    double tolerance
)
{
    constexpr double turn = 2.0 * std::numbers::pi;
    const gp_Lin line(axis);
    auto checkFailed = []() {
        return Base::RuntimeError(QT_TRANSLATE_NOOP(
            "Exception",
            "Could not check whether the profile meets the up-to face"
        ));
    };
    // Whether the circle through a point, about the axis, stays farther than the tolerance from
    // the face.
    auto circleMisses = [&](const gp_Pnt& point) {
        const double radius = line.Distance(point);
        const gp_Pnt center = ElCLib::Value(ElCLib::Parameter(line, point), line);
        TopoDS_Shape circle;
        if (radius <= Precision::Confusion()) {
            circle = BRepBuilderAPI_MakeVertex(point).Shape();
        }
        else {
            const gp_Circ curve(gp_Ax2(center, axis.Direction()), radius);
            if (!circleContactsQuickly(curve, face, tolerance, true).empty()) {
                return false;
            }
            circle = BRepBuilderAPI_MakeEdge(curve).Shape();
        }
        BRepExtrema_DistShapeShape distance(circle, face);
        if (!distance.IsDone()) {
            throw checkFailed();
        }
        return distance.Value() > tolerance;
    };
    gp_Pln plane;
    // Without the profile's plane, the start of a gap point's circle isn't found, and first
    // contact would go unchecked (the PR 273 verification's item 7).
    if (!profile.findPlane(plane)) {
        throw checkFailed();
    }
    // The profile's reach, from its bounding box's corners: a radius from the axis up to the
    // largest corner's, a position along the axis between theirs. A point beyond either isn't
    // swept, and needs no classifying against the profile (a profile of 100 edges made a wall
    // of 20 holes out of reach take three times as long).
    double reachRadius = 0.0;
    double reachLow = std::numeric_limits<double>::max();
    double reachHigh = std::numeric_limits<double>::lowest();
    {
        Bnd_Box box;
        BRepBndLib::AddOptimal(profile.getShape(), box, Standard_False, Standard_False);
        if (!box.IsVoid()) {
            Standard_Real x[2];
            Standard_Real y[2];
            Standard_Real z[2];
            box.Get(x[0], y[0], z[0], x[1], y[1], z[1]);
            for (int i = 0; i < 8; ++i) {
                const gp_Pnt corner(x[i & 1], y[(i >> 1) & 1], z[(i >> 2) & 1]);
                reachRadius = std::max(reachRadius, line.Distance(corner));
                const double along = ElCLib::Parameter(line, corner);
                reachLow = std::min(reachLow, along);
                reachHigh = std::max(reachHigh, along);
            }
        }
    }
    // The circle through a point, about the axis, that starts on the profile: its X direction
    // points at where it meets the profile, so a point's parameter on it is the angle the profile
    // turns through to reach the point. Whether that start is inside the profile, not on its
    // boundary. Nothing for a point the profile doesn't sweep through, or on the axis.
    struct Swept
    {
        gp_Circ circle;
        bool inside;
        TopoDS_Face profileFace;
    };
    auto sweptCircle = [&](const gp_Pnt& point) -> std::optional<Swept> {
        const double radius = line.Distance(point);
        const double along = ElCLib::Parameter(line, point);
        if (radius <= Precision::Confusion() || radius > reachRadius + tolerance
            || along < reachLow - tolerance || along > reachHigh + tolerance) {
            return std::nullopt;
        }
        const gp_Ax2 frame(ElCLib::Value(along, line), axis.Direction());
        // The circle meets the profile plane where a cos(t) + b sin(t) = -d / radius
        const gp_Vec normal(plane.Axis().Direction());
        const double a = gp_Vec(frame.XDirection()).Dot(normal);
        const double b = gp_Vec(frame.YDirection()).Dot(normal);
        const double d = gp_Vec(plane.Location(), frame.Location()).Dot(normal);
        const double amplitude = std::hypot(a, b);
        if (amplitude * radius <= Precision::Confusion()) {
            return std::nullopt;
        }
        const double ratio = -d / (amplitude * radius);
        if (std::abs(ratio) > 1.0 + tolerance / radius) {
            return std::nullopt;
        }
        const double phase = std::atan2(b, a);
        const double offset = std::acos(std::clamp(ratio, -1.0, 1.0));
        for (double angle : {phase + offset, phase - offset}) {
            const gp_Dir start(
                gp_Vec(frame.XDirection()) * std::cos(angle)
                + gp_Vec(frame.YDirection()) * std::sin(angle)
            );
            const gp_Pnt onPlane = frame.Location().Translated(gp_Vec(start) * radius);
            for (TopExp_Explorer faces(profile.getShape(), TopAbs_FACE); faces.More();
                 faces.Next()) {
                BRepClass_FaceClassifier classifier(
                    TopoDS::Face(faces.Current()),
                    onPlane,
                    tolerance
                );
                if (classifier.State() == TopAbs_IN || classifier.State() == TopAbs_ON) {
                    return Swept {
                        gp_Circ(gp_Ax2(frame.Location(), axis.Direction(), start), radius),
                        classifier.State() == TopAbs_IN,
                        TopoDS::Face(faces.Current())
                    };
                }
            }
        }
        return std::nullopt;
    };
    // How the profile point on a gap point's circle reaches the gap point: the face first, or the
    // gap. A gap point on the profile itself only checks that its circle meets the face.
    auto gapReach = [&](const gp_Pnt& point, const gp_Circ& circle) {
        const double angle = ElCLib::Parameter(circle, point);
        const double slack = 0.5 * tolerance / circle.Radius();
        if (angle <= slack) {
            return circleMisses(point) ? ProfileReach::MissesFace : ProfileReach::MeetsFace;
        }
        const std::vector<double> contacts = circleContactsQuickly(circle, face, tolerance);
        if (std::ranges::any_of(contacts, [&](double contact) {
                return contact <= angle + slack || contact >= turn - slack;
            })) {
            return ProfileReach::MeetsFace;
        }
        // Not shown: the exact distance from the arc up to the point
        BRepBuilderAPI_MakeEdge arc(circle, 0.0, angle - slack);
        if (!arc.IsDone()) {
            throw checkFailed();
        }
        BRepExtrema_DistShapeShape distance(arc.Edge(), face);
        if (!distance.IsDone()) {
            throw checkFailed();
        }
        if (distance.Value() <= tolerance) {
            return ProfileReach::MeetsFace;
        }
        if (!contacts.empty() || !circleMisses(point)) {
            return ProfileReach::CrossesGapFirst;
        }
        return ProfileReach::MissesFace;
    };
    // Whether every sample of a profile face first crosses the face's surface outside the face:
    // the whole profile face turns past the face's edge, and meets the face later, which BRepFeat
    // handles (testRevolutionTwoFacesAcrossTheAxis). When some of its samples stop at the face
    // first and others pass its edge, BRepFeat took them all past it: 12 pi instead of 9 pi,
    // silently (the PR 273 verification's item 6).
    std::vector<std::pair<TopoDS_Face, bool>> besideFaces;
    auto passesBeside = [&](const TopoDS_Face& profileFace) {
        for (const auto& [known, beside] : besideFaces) {
            if (known.IsSame(profileFace)) {
                return beside;
            }
        }
        // A trimmed surface ends where the face does: its basis holds the crossings beside it
        // (trimmedTubeWall()).
        Handle(Geom_Surface) surface = BRep_Tool::Surface(face);
        if (const Handle(Geom_RectangularTrimmedSurface) trimmed
            = Handle(Geom_RectangularTrimmedSurface)::DownCast(surface);
            !trimmed.IsNull()) {
            surface = trimmed->BasisSurface();
        }
        bool beside = true;
        for (const gp_Pnt& point : profileSamples(profileFace)) {
            const double radius = line.Distance(point);
            if (radius <= tolerance) {
                continue;
            }
            const gp_Pnt center = ElCLib::Value(ElCLib::Parameter(line, point), line);
            const Handle(Geom_Circle) circle = new Geom_Circle(
                gp_Ax2(center, axis.Direction(), gp_Dir(gp_Vec(center, point))),
                radius
            );
            const double slack = 0.5 * tolerance / radius;
            GeomAPI_IntCS crossing(circle, surface);
            if (!crossing.IsDone()) {
                throw checkFailed();
            }
            double first = turn;
            gp_Pnt2d firstUV;
            for (int i = 1; i <= crossing.NbPoints(); ++i) {
                Standard_Real u = 0.0;
                Standard_Real v = 0.0;
                Standard_Real w = 0.0;
                crossing.Parameters(i, u, v, w);
                w = ElCLib::InPeriod(w, 0.0, turn);
                if (w > slack && w < turn - slack && w < first) {
                    first = w;
                    firstUV.SetCoord(u, v);
                }
            }
            if (first == turn) {
                beside = false;
                break;
            }
            // A point crossing at the face's edge (on its boundary) doesn't stop inside it
            BRepClass_FaceClassifier classifier(
                face,
                intoFaceRange(face, surface, firstUV),
                tolerance
            );
            if (classifier.State() == TopAbs_IN) {
                beside = false;
                break;
            }
        }
        besideFaces.emplace_back(profileFace, beside);
        return beside;
    };
    try {
        for (const gp_Pnt& point : profileSamples(profile.getShape())) {
            if (circleMisses(point)) {
                return ProfileReach::MissesFace;
            }
        }
        BRepPrimAPI_MakeRevol sweep(profile.getShape(), axis, turn);
        if (!sweep.IsDone()) {
            throw checkFailed();
        }
        Bnd_Box sweepBox;
        BRepBndLib::AddOptimal(sweep.Shape(), sweepBox, Standard_False, Standard_False);
        const FaceGaps gaps = faceGaps(face, sweepBox);
        // Within the face's bounds, a gap point is refused when the profile reaches it before
        // the face. Beyond them, when its circle never meets the face, or when the profile
        // reaches it first and part of the same profile face stops at the face: a whole profile
        // face that turns past the face's outer edge and meets the face later is what BRepFeat
        // handles (testRevolutionTwoFacesAcrossTheAxis: the far face's profile passes the wall's
        // plane beside the wall, and meets the wall three quarters of a turn on).
        // Each strip on its own: strips touching along their edges in one argument made the
        // Common warn (an acquired self-intersection).
        std::vector<std::pair<TopoDS_Shape, bool>> regions;
        if (!gaps.within.IsNull()) {
            regions.emplace_back(gaps.within, true);
        }
        for (const TopoDS_Face& strip : gaps.beyond) {
            regions.emplace_back(strip, false);
        }
        for (const auto& [region, firstContact] : regions) {
            auto reach = [&](const gp_Pnt& point, const std::optional<Swept>& swept) {
                if (!swept) {
                    return circleMisses(point) ? ProfileReach::MissesFace
                                               : ProfileReach::MeetsFace;
                }
                const ProfileReach found = gapReach(point, swept->circle);
                if (firstContact || found != ProfileReach::CrossesGapFirst) {
                    return found;
                }
                return passesBeside(swept->profileFace) ? ProfileReach::MeetsFace
                                                        : ProfileReach::PassesEdgeFirst;
            };
            // The region's own samples that the profile turns through, and whether one is inside
            // the sweep: the Common below must then give a face.
            bool reachesRegion = false;
            for (const gp_Pnt& point : profileSamples(region)) {
                if (const std::optional<Swept> swept = sweptCircle(point)) {
                    reachesRegion = reachesRegion || swept->inside;
                    if (const ProfileReach found = reach(point, swept);
                        found != ProfileReach::MeetsFace) {
                        return found;
                    }
                }
            }
            BRepAlgoAPI_Common reached(region, sweep.Shape());
            if (!reached.IsDone() || reached.HasWarnings()) {
                throw checkFailed();
            }
            bool pieces = false;
            for (TopExp_Explorer piece(reached.Shape(), TopAbs_FACE); piece.More();
                 piece.Next()) {
                pieces = true;
                // A point of the Common is swept; one whose start isn't found (on the sweep's
                // boundary, within the tolerance) only checks that its circle meets the face.
                for (const gp_Pnt& point : profileSamples(piece.Current())) {
                    if (const ProfileReach found = reach(point, sweptCircle(point));
                        found != ProfileReach::MeetsFace) {
                        return found;
                    }
                }
            }
            if (reachesRegion && !pieces) {
                throw checkFailed();
            }
        }
    }
    catch (const Standard_Failure&) {
        throw checkFailed();
    }
    return ProfileReach::MeetsFace;
}

// The whole surface a face lies on: an unbounded plane, or a cylinder or cone unbounded along
// its axis, taken from the surface itself, not a trimmed surface's trim. Other surfaces fail.
// B-spline, Bezier, offset surfaces and extrusions or revolutions of a curve often end where the
// face ends (a loft, a sweep, a Pad of a spline), so their image lost the second side as before
// (the PR 268 review's High). A whole sphere as the second side's face gave less than the mirror
// of the first side, silently (probed).
TopoShape wholeSurface(const TopoDS_Face& face)
{
    Handle(Geom_Surface) surface = BRep_Tool::Surface(face);
    for (auto trimmed = Handle(Geom_RectangularTrimmedSurface)::DownCast(surface);
         !trimmed.IsNull();
         trimmed = Handle(Geom_RectangularTrimmedSurface)::DownCast(surface)) {
        surface = trimmed->BasisSurface();
    }
    if (auto plane = Handle(Geom_Plane)::DownCast(surface); !plane.IsNull()) {
        return TopoShape(BRepBuilderAPI_MakeFace(plane->Pln()).Face());
    }
    if (Handle(Geom_CylindricalSurface)::DownCast(surface).IsNull()
        && Handle(Geom_ConicalSurface)::DownCast(surface).IsNull()) {
        throw Base::RuntimeError(
            "Symmetric: the up-to face crosses the profile plane, and its surface can't stop the "
            "second side at the face's mirror image. Use Two sides."
        );
    }
    BRepBuilderAPI_MakeFace maker(surface, Precision::Confusion());
    if (!maker.IsDone()) {
        throw Base::RuntimeError("Symmetric: could not extend the up-to face to its whole surface");
    }
    return TopoShape(maker.Face());
}

// Whether two solids are the same: neither has volume outside the other, within 1e-6 of the
// larger volume. All four volumes are integrated the same way, adaptive when either solid needs it
// (ops#428).
bool sameSolid(const TopoShape& shape, const TopoShape& other)
{
    if (shape.isNull() || shape.getShape().IsNull() || other.isNull()
        || other.getShape().IsNull()) {
        return false;
    }
    try {
        const bool adaptive = eitherNeedsAdaptive(shape.getShape(), other.getShape());
        const double volume = Part::MassProperties::volume(shape.getShape(), adaptive);
        const double otherVolume = Part::MassProperties::volume(other.getShape(), adaptive);
        const double tolerance = std::max(
            std::max(std::fabs(volume), std::fabs(otherVolume)) * 1e-6,
            Precision::Confusion()
        );
        for (const auto& [from, cut] : {std::pair {&shape, &other}, std::pair {&other, &shape}}) {
            BRepAlgoAPI_Cut difference(from->getShape(), cut->getShape());
            if (!difference.IsDone()) {
                return false;
            }
            if (std::fabs(Part::MassProperties::volume(difference.Shape(), adaptive)) > tolerance) {
                return false;
            }
        }
        return true;
    }
    catch (const Standard_Failure&) {
        return false;
    }
}

// Whether a face lies on a surface: its vertices, points along its edges, and points inside it
// (a grid over its bounds and a point the face classifier finds). A face whose inside yields no
// point (a thin ring or crescent can miss every grid point, the PR 268 round 2 verification's
// finding 1) is judged by its boundary alone, never skipped: its callers then check that it lies
// within the up-to face, by area, which a face off the surface fails.
bool liesOnSurface(const TopoDS_Face& face, const Handle(Geom_Surface)& surface)
{
    const double faceTolerance = BRep_Tool::Tolerance(face);
    auto onSurface = [&](const gp_Pnt& point, double shapeTolerance) {
        const double tolerance = std::max(
            10.0 * Precision::Confusion(),
            2.0 * std::max(faceTolerance, shapeTolerance)
        );
        GeomAPI_ProjectPointOnSurf projection(point, surface);
        return projection.NbPoints() > 0 && projection.LowerDistance() <= tolerance;
    };
    for (TopExp_Explorer vertices(face, TopAbs_VERTEX); vertices.More(); vertices.Next()) {
        const TopoDS_Vertex& vertex = TopoDS::Vertex(vertices.Current());
        if (!onSurface(BRep_Tool::Pnt(vertex), BRep_Tool::Tolerance(vertex))) {
            return false;
        }
    }
    for (TopExp_Explorer edges(face, TopAbs_EDGE); edges.More(); edges.Next()) {
        const TopoDS_Edge& edge = TopoDS::Edge(edges.Current());
        if (BRep_Tool::Degenerated(edge)) {
            continue;
        }
        BRepAdaptor_Curve curve(edge);
        constexpr int samples = 8;
        for (int i = 1; i < samples; ++i) {
            const double parameter = curve.FirstParameter()
                + (curve.LastParameter() - curve.FirstParameter()) * i / samples;
            if (!onSurface(curve.Value(parameter), BRep_Tool::Tolerance(edge))) {
                return false;
            }
        }
    }
    Standard_Real uMin = 0.0;
    Standard_Real uMax = 0.0;
    Standard_Real vMin = 0.0;
    Standard_Real vMax = 0.0;
    BRepTools::UVBounds(face, uMin, uMax, vMin, vMax);
    BRepAdaptor_Surface faceSurface(face);
    constexpr int steps = 4;
    for (int i = 1; i < steps; ++i) {
        for (int j = 1; j < steps; ++j) {
            const gp_Pnt2d uv(uMin + (uMax - uMin) * i / steps, vMin + (vMax - vMin) * j / steps);
            BRepClass_FaceClassifier classifier(face, uv, Precision::Confusion());
            if (classifier.State() == TopAbs_IN
                && !onSurface(faceSurface.Value(uv.X(), uv.Y()), 0.0)) {
                return false;
            }
        }
    }
    try {
        gp_Pnt point;
        gp_Pnt2d uv;
        if (BOPTools_AlgoTools3D::PointInFace(face, point, uv, new IntTools_Context) == 0
            && !onSurface(point, 0.0)) {
            return false;
        }
    }
    catch (const Standard_Failure&) {
        // No point found inside: the boundary decides.
    }
    return true;
}

// Whether a face lies within another face on the same surface: their common area is its own.
bool liesWithin(const TopoDS_Face& face, const TopoDS_Face& other)
{
    try {
        const bool adaptive = eitherNeedsAdaptive(face, other);
        const double area = faceArea(face, adaptive);
        BRepAlgoAPI_Common common(face, other);
        if (!common.IsDone()) {
            return false;
        }
        return std::fabs(faceArea(common.Shape(), adaptive) - area)
            <= std::max(area * 1e-6, Precision::Confusion());
    }
    catch (const Standard_Failure&) {
        return false;
    }
}

// Whether the first side meets the face's whole surface first on the face: the sweep of the
// first side's profile up to the whole surface ends only on the face, and is the first side's
// tool. Both are whole sweeps, not clipped by the base, since ops#293 round 5: BRepFeat's tools
// were, and a comparison of them alone passed when the first side ran through the base (a
// Revolution) or through empty space (a Groove) between the surface's first hit and the face:
// the second side then stopped at the mirror of that first hit, and where the base isn't
// symmetric, the result lost material silently (the PR 268 verification's High). A sweep that
// fails throws, for the caller to say so.
bool firstSideEndsOnFace(
    const TopoShape& upToFace,
    const TopoShape& whole,
    const TopoShape& firstSide,
    const std::function<TopoShape(const TopoShape&)>& sweepUpTo
)
{
    const TopoShape sweep = sweepUpTo(whole);
    if (sweep.isNull() || sweep.getShape().IsNull()) {
        return false;
    }
    const Handle(Geom_Surface) surface = BRep_Tool::Surface(TopoDS::Face(whole.getShape()));
    const TopoDS_Face& face = TopoDS::Face(upToFace.getShape());
    bool ends = false;
    for (TopExp_Explorer faces(sweep.getShape(), TopAbs_FACE); faces.More(); faces.Next()) {
        const TopoDS_Face& end = TopoDS::Face(faces.Current());
        if (!liesOnSurface(end, surface)) {
            continue;
        }
        if (!liesWithin(end, face)) {
            return false;
        }
        ends = true;
    }
    return ends && sameSolid(firstSide, sweep);
}

// The up-to face of Symmetric's second side, given the first side's face, its mirror image in the
// profile plane, the first side's tool, and a way to sweep the first side's profile up to another
// face. A face across the
// profile plane crosses its own image there, and BRepFeat then lost the second side or revolved
// it the long way round, silently, whenever the face was a face of the base: across the plane it
// isn't symmetric about (a wall turned by any angle, a pipe longer on one side), and earlier
// across the plane it is (ops#254, ops#272).
// - An image that covers the face's points (a wall or a disk across the plane, an unbounded
//   plane through it) gives way to the face itself, which Two sides passes for both sides.
// - The image of any other face that reaches the plane (touching it included), or that shares
//   the face's plane (a hole on one side of a wall across it), gives way to its whole
//   surface. The second side meets that first where the image lies if the first side meets the
//   face's whole surface first on the face (firstSideEndsOnFace). If it doesn't (the surface is
//   met first off the face, or through a hole in it), or the surface can't be extended, the
//   feature fails rather than stop the second side elsewhere.
// - Any other image stays: that of a face off the plane.
TopoShape secondSideUpToFace(
    const TopoShape& upToFace,
    const TopoShape& mirrored,
    const gp_Pln& profilePlane,
    const TopoShape& firstSide,
    const std::function<TopoShape(const TopoShape&)>& sweepUpTo
)
{
    if (upToFace.isNull() || mirrored.isNull() || upToFace.getShape().ShapeType() != TopAbs_FACE
        || mirrored.getShape().ShapeType() != TopAbs_FACE) {
        return mirrored;
    }
    const TopoDS_Face& face = TopoDS::Face(upToFace.getShape());
    const TopoDS_Face& image = TopoDS::Face(mirrored.getShape());
    const bool samePlane = onSamePlane(face, image);
    if (isUnboundedFace(upToFace) || isUnboundedFace(mirrored)) {
        return samePlane ? upToFace : mirrored;
    }
    if (coversSamePoints(upToFace, mirrored)) {
        return upToFace;
    }
    if (samePlane || reachesPlane(upToFace, profilePlane)) {
        const TopoShape whole = wholeSurface(face);
        bool endsOnFace = false;
        // The sweep up to the whole surface fails where the surface cuts through the profile or
        // can't be checked against it: that reason, not a first hit before the face (the PR 273
        // review's L1).
        try {
            endsOnFace = firstSideEndsOnFace(upToFace, whole, firstSide, sweepUpTo);
        }
        catch (const Base::Exception& error) {
            throw Base::RuntimeError(
                std::string("Symmetric: the second side's check revolves the first side up to the "
                            "whole surface of the up-to face, and that failed. Use Two sides. "
                            "The reason, said of that surface: ")
                + error.what()
            );
        }
        catch (const Standard_Failure&) {
            throw Base::RuntimeError(
                "Symmetric: the second side's check could not revolve the first side up to the "
                "up-to face's whole surface. Use Two sides."
            );
        }
        if (!endsOnFace) {
            throw Base::RuntimeError(
                "Symmetric: the profile meets the up-to face's surface before the face itself, "
                "so the second side can't mirror the first. Use Two sides."
            );
        }
        return wholeSurface(image);
    }
    return mirrored;
}

// The faces an up-to revolution revolves one at a time: a profile of several separate faces is
// revolved face by face, each up to its own face, and the tools are fused (ops#263). One
// BRepFeat call for the whole profile named only its last face's elements from the profile: its
// later per-face steps rebuild the earlier faces' edges, so references to those faces could move
// to other faces silently. A profile of one face (also in a compound) stays whole, as before.
std::vector<TopoShape> upToProfileFaces(const TopoShape& profile)
{
    if (profile.countSubShapes(TopAbs_FACE) > 1) {
        return profile.getSubTopoShapes(TopAbs_FACE);
    }
    return {profile};
}

// One face's tool of a profile of several, with only this feature's names on the elements that
// have one (ops#263). BRepFeat names the pieces of a base edge it splits from that edge, told
// apart by the duplicate counter alone, so the pieces in two faces' tools got the same name.
// Each piece also has a name from its face's profile edge, and the fusion with the base names it
// as the base edge's piece again. An element with no name of this feature's keeps its names.
TopoShape ownNamesWhereNamed(const TopoShape& tool, long featureTag)
{
    if (!tool.hasElementMap()) {
        return tool;
    }
    const std::string own = std::to_string(featureTag);
    auto isOwn = [&own](const Data::MappedName& name) {
        const auto& decoded = Data::MappedName::getDecodedMappedName(name.toString());
        return !decoded.empty() && decoded.front().iterationTag == own;
    };
    struct Named
    {
        Data::IndexedName element;
        Data::MappedName name;
        Data::ElementIDRefs sids;
    };
    std::vector<Named> kept;
    bool dropped = false;
    for (const char* type : {"Vertex", "Edge", "Face"}) {
        const int count = tool.countSubShapes(type);
        for (int i = 1; i <= count; ++i) {
            const auto element = Data::IndexedName::fromConst(type, i);
            const auto names = tool.getElementMappedNames(element);
            const bool hasOwn = std::ranges::any_of(names, [&](const auto& n) {
                return isOwn(n.first);
            });
            for (const auto& [name, sids] : names) {
                if (hasOwn && !isOwn(name)) {
                    dropped = true;
                    continue;
                }
                kept.push_back({element, name, sids});
            }
        }
    }
    if (!dropped) {
        return tool;
    }
    TopoShape result(tool);
    result.resetElementMap();
    for (const auto& named : kept) {
        result.setElementName(named.element, named.name, result.Tag, &named.sids);
    }
    return result;
}

// A shape's volume and a bound on its error. BRepGProp's default integration, a fixed number of
// points per face, was 7 % off on a surface of revolution of a B-spline edge (26.19 for 28.05,
// ops#338), so it integrates adaptively to 1e-6 and returns the error it reached. That adaptive
// integration is wrong on an extrusion of a long curved B-spline while its error estimate reports
// convergence (ops#414), so a shape MassProperties screens is integrated over knot spans
// (FirstContact::spanVolume(), ops#428).
struct SolidVolume
{
    double value;
    double error;
};

SolidVolume solidVolume(const TopoDS_Shape& shape)
{
    if (shape.IsNull()) {
        return {0.0, 0.0};
    }
    if (Part::MassProperties::needsAdaptive(shape)) {
        const auto [value, error] = FirstContact::spanVolume(shape);
        return {value, error};
    }
    GProp_GProps props;
    const double relativeError = BRepGProp::VolumeProperties(shape, props, 1e-6);
    return {props.Mass(), std::fabs(relativeError * props.Mass())};
}

// solidVolume(), or for a tool built by constructFirstContact() and what it was combined into, the
// volume integrated over knot spans: the adaptive integration was 2e-4 off on the folded wall's tool
// and refused its correct cut from the base (ops#293 D2). Sweeps the certificate accepts keep
// solidVolume() (D2a).
SolidVolume checkedVolume(const TopoDS_Shape& shape, bool constructed)
{
    if (!constructed || shape.IsNull()) {
        return solidVolume(shape);
    }
    const auto [value, error] = FirstContact::spanVolume(shape);
    return {value, error};
}

// The largest distance of a shape's bounding box's corners from the axis
double largestRadius(const TopoDS_Shape& shape, const gp_Ax1& axis)
{
    Bnd_Box box;
    BRepBndLib::Add(shape, box);
    if (box.IsVoid()) {
        return 0.0;
    }
    double xMin = 0.0;
    double yMin = 0.0;
    double zMin = 0.0;
    double xMax = 0.0;
    double yMax = 0.0;
    double zMax = 0.0;
    box.Get(xMin, yMin, zMin, xMax, yMax, zMax);
    const gp_Lin line(axis);
    double largest = 0.0;
    for (const double x : {xMin, xMax}) {
        for (const double y : {yMin, yMax}) {
            for (const double z : {zMin, zMax}) {
                largest = std::max(largest, line.Distance(gp_Pnt(x, y, z)));
            }
        }
    }
    return largest;
}

// The sweep of one profile face about the axis up to the up-to face, built without BRepFeat:
// the face revolved a sliver short of a whole turn, split by the up-to face, and the pieces that
// start at the profile. Each point of the profile goes as far as the face, the first time it
// gets there, when first contact doesn't jump inside the profile (certifyFirstContact() checks
// that). BRepFeat kept another piece when a circle of the profile crosses the face more than once
// (a torus round the axis, a whole cylinder beside the profile): the part between the crossings,
// or a broken shape that lost the base in the fuse, with no error (ops#293). Named into `named`
// from the sweep, which is named from the profile, and the up-to face. `faceParts` gets the
// pieces of the up-to face. Fails when a piece that starts at the profile reaches the end of the
// turn: the face doesn't stop it. `tolerance` is that of the checks (profileCheckTolerance()).
TopoShape sweepUpToFace(
    TopoShape named,
    const TopoShape& profile,
    const TopoDS_Face& face,
    const gp_Ax1& axis,
    double tolerance,
    TopTools_IndexedMapOfShape& faceParts
)
{
    auto fail = []() {
        return Base::RuntimeError(
            QT_TRANSLATE_NOOP("Exception", "Could not revolve up to the face")
        );
    };
    // Empty, with the tag, hasher and history algorithm of `named`
    const TopoShape blank(named);
    // The sliver keeps the end of the turn apart from its start, by more than the inputs'
    // tolerance wherever the profile is at least a tenth of its largest radius from the axis. A
    // face flush with the profile, within its tolerance of the start, bridged a gap of 1e-4
    // radians, and the piece reached the end: up to a face of tolerance 1e-4 flush with a profile
    // at radius 3, every Revolution failed as going all the way round (ops#338).
    const double radius = largestRadius(profile.getShape(), axis);
    const double sliver = radius > 0.0 ? std::clamp(tolerance / radius, 1e-4, 1e-2) : 1e-4;
    BRepPrimAPI_MakeRevol turn(profile.getShape(), axis, 2.0 * std::numbers::pi - sliver);
    if (!turn.IsDone()) {
        throw fail();
    }
    TopoShape sweep(blank);
    sweep.makeElementShape(turn, profile, Part::OpCodes::Revolve);
    BRepAlgoAPI_Splitter splitter;
    TopTools_ListOfShape arguments;
    arguments.Append(sweep.getShape());
    TopTools_ListOfShape tools;
    tools.Append(face);
    splitter.SetArguments(arguments);
    splitter.SetTools(tools);
    splitter.Build();
    if (!splitter.IsDone()) {
        throw fail();
    }
    // The pieces of the start and end caps
    auto piecesOf = [&splitter](const TopoDS_Shape& shape) {
        return Part::UpToSplitMapper::piecesOf(splitter, shape);
    };
    const TopTools_IndexedMapOfShape start = piecesOf(turn.FirstShape());
    const TopTools_IndexedMapOfShape end = piecesOf(turn.LastShape());
    faceParts = piecesOf(face);
    std::vector<TopoDS_Shape> kept;
    for (TopExp_Explorer solids(splitter.Shape(), TopAbs_SOLID); solids.More(); solids.Next()) {
        bool atStart = false;
        bool atEnd = false;
        for (TopExp_Explorer faces(solids.Current(), TopAbs_FACE); faces.More(); faces.Next()) {
            atStart = atStart || start.Contains(faces.Current());
            atEnd = atEnd || end.Contains(faces.Current());
        }
        if (atStart && atEnd) {
            throw Base::RuntimeError(QT_TRANSLATE_NOOP(
                "Exception",
                "Could not revolve up to the face: part of the profile goes all the way round "
                "without meeting it"
            ));
        }
        if (atStart) {
            kept.push_back(solids.Current());
        }
    }
    if (kept.empty()) {
        throw fail();
    }
    const TopoDS_Shape result = Part::UpToSplitMapper::keptShape(kept);
    auto firstShape = [&turn](const TopoDS_Shape& element) { return turn.FirstShape(element); };
    named.makeShapeWithElementMap(
        result,
        Part::UpToSplitMapper(splitter, turn, firstShape, profile.getShape(), result),
        {sweep, TopoShape(face)},
        Part::OpCodes::Revolve
    );
    return named;
}

// Which of a boolean's two inputs its result has whole on its boundary
struct WholeInputs
{
    bool base;
    bool tool;

    bool operator==(const WholeInputs& other) const
    {
        return base == other.base && tool == other.tool;
    }
};

// Whether the result has all of an input's faces or none of them, by the area on each input's
// surfaces: so where the two only touch, or one holds the other (ops#1607). None if some of an
// input's area is gone, as any crossing leaves it. A boolean's faces keep their inputs' surfaces,
// also where a touch splits a face, so this needs no volume and holds for a part of any size
std::optional<WholeInputs> wholeInputs(
    const TopoDS_Shape& result,
    const TopoDS_Shape& base,
    const TopoDS_Shape& tool
)
{
    using Areas = std::map<const Geom_Surface*, double>;
    auto areasOf = [](const TopoDS_Shape& shape) {
        Areas areas;
        for (TopExp_Explorer faces(shape, TopAbs_FACE); faces.More(); faces.Next()) {
            TopLoc_Location location;
            const Handle(Geom_Surface) surface
                = BRep_Tool::Surface(TopoDS::Face(faces.Current()), location);
            areas[surface.get()] += Part::MassProperties::readoutArea(faces.Current());
        }
        return areas;
    };
    const Areas ofResult = areasOf(result);
    const Areas ofBase = areasOf(base);
    const Areas ofTool = areasOf(tool);
    double toolArea = 0.0;
    for (const auto& [surface, area] : ofTool) {
        if (ofBase.contains(surface)) {
            return std::nullopt;  // whose it is can't be told
        }
        toolArea += area;
    }
    for (const auto& [surface, area] : ofResult) {
        if (!ofBase.contains(surface) && !ofTool.contains(surface)) {
            return std::nullopt;
        }
    }
    auto whole = [&](const Areas& input) -> std::optional<bool> {
        bool all = true;
        bool none = true;
        for (const auto& [surface, area] : input) {
            const auto found = ofResult.find(surface);
            none = none && found == ofResult.end();
            all = all && found != ofResult.end()
                && std::abs(found->second - area)
                    <= 1e-12 * area + 1e-6 * toolArea + Precision::Confusion();
        }
        return all ? std::optional<bool>(true) : none ? std::optional<bool>(false) : std::nullopt;
    };
    const std::optional<bool> baseWhole = whole(ofBase);
    const std::optional<bool> toolWhole = whole(ofTool);
    if (!baseWhole || !toolWhole) {
        return std::nullopt;
    }
    return WholeInputs {*baseWhole, *toolWhole};
}

// Whether a cone's tip of one of the two shapes lies on or near a conical face of the other
// (ops#1607). OCCT intersects two cones along the first one's lines; the line through the other's
// tip meets it in a double point, which rounding noise turns into none, one or two. The section's
// curves in the cone's parameters then end at a wrong angle or an edge is lost, and the valid
// result has a wrong volume: at 31 of 120 angles with the tip on the wall, at most angles with the
// tip 1e-6 to 1e-3 beside it, rarely at 0.3; at 0.5 to 2 none of 186 designed models was off by more
// than 1e-3 of the tool, on tools up to 25 high. "Near" is 0.5, or a tenth of a small tool's
// diagonal. Cones about one axis are left out: OCCT has their intersection exactly. `splined`: the
// tool's cones are revolution surfaces (Revolved::executeRevolved()'s retry).
// A cone cut off just before its tip has no degenerated edge and is not seen.
bool coneTipByConicalFace(const TopoDS_Shape& base, const TopoDS_Shape& tool, bool splined)
{
    auto conical = [](const TopoDS_Shape& shape, bool revolved) {
        std::vector<TopoDS_Face> found;
        for (TopExp_Explorer faces(shape, TopAbs_FACE); faces.More(); faces.Next()) {
            const TopoDS_Face& face = TopoDS::Face(faces.Current());
            const GeomAbs_SurfaceType type = BRepAdaptor_Surface(face, false).GetType();
            if (type == GeomAbs_Cone || (revolved && type == GeomAbs_SurfaceOfRevolution)) {
                found.push_back(face);
            }
        }
        return found;
    };
    const std::vector<TopoDS_Face> toolFaces = conical(tool, splined);
    if (toolFaces.empty()) {
        return false;
    }
    const std::vector<TopoDS_Face> baseFaces = conical(base, false);
    if (baseFaces.empty()) {
        return false;
    }
    Bnd_Box toolBox;
    BRepBndLib::Add(tool, toolBox);
    if (toolBox.IsVoid()) {
        return false;
    }
    const double reach = std::min(0.5, 0.1 * std::sqrt(toolBox.SquareExtent()));
    // the axis of a cone or of a revolution surface
    auto axisOf = [](const TopoDS_Face& face) {
        const BRepAdaptor_Surface surface(face, false);
        return surface.GetType() == GeomAbs_Cone ? surface.Cone().Axis()
                                                 : surface.AxeOfRevolution();
    };
    auto tipNear = [&](const std::vector<TopoDS_Face>& cones, const std::vector<TopoDS_Face>& walls) {
        for (const TopoDS_Face& cone : cones) {
            for (TopExp_Explorer edges(cone, TopAbs_EDGE); edges.More(); edges.Next()) {
                const TopoDS_Edge& edge = TopoDS::Edge(edges.Current());
                const TopoDS_Vertex tip = BRep_Tool::Degenerated(edge) ? TopExp::FirstVertex(edge)
                                                                       : TopoDS_Vertex();
                if (tip.IsNull()) {
                    continue;
                }
                Bnd_Box tipBox;
                BRepBndLib::Add(tip, tipBox);
                tipBox.Enlarge(reach);
                for (const TopoDS_Face& wall : walls) {
                    const gp_Ax1 axis = axisOf(wall);
                    if (axis.IsCoaxial(axisOf(cone), Precision::Angular(), Precision::Confusion())
                        || axis.IsCoaxial(
                            axisOf(cone).Reversed(),
                            Precision::Angular(),
                            Precision::Confusion()
                        )) {
                        continue;
                    }
                    Bnd_Box wallBox;
                    BRepBndLib::Add(wall, wallBox);
                    if (wallBox.IsOut(tipBox)) {
                        continue;
                    }
                    // not measured counts as near: the second opinion only costs time
                    try {
                        const BRepExtrema_DistShapeShape distance(tip, wall);
                        if (!distance.IsDone() || distance.Value() <= reach) {
                            return true;
                        }
                    }
                    catch (const Standard_Failure&) {
                        return true;
                    }
                }
            }
        }
        return false;
    };
    return tipNear(toolFaces, baseFaces) || tipNear(baseFaces, toolFaces);
}

// Where points are in a shape's solids: in one of them, on one's boundary, or outside them all.
// Each solid is loaded once: a classifier built per point made the check slow with many holes
// (PR 279 review: 2.8 s for 40).
class SolidStates
{
public:
    explicit SolidStates(const TopoDS_Shape& shape)
    {
        for (TopExp_Explorer solids(shape, TopAbs_SOLID); solids.More(); solids.Next()) {
            classifiers.push_back(std::make_unique<BRepClass3d_SolidClassifier>(solids.Current()));
        }
    }

    TopAbs_State operator()(const gp_Pnt& point, double tolerance) const
    {
        bool on = false;
        for (const auto& classifier : classifiers) {
            classifier->Perform(point, tolerance);
            if (classifier->State() == TopAbs_IN) {
                return TopAbs_IN;
            }
            on = on || classifier->State() == TopAbs_ON;
        }
        return on ? TopAbs_ON : TopAbs_OUT;
    }

private:
    std::vector<std::unique_ptr<BRepClass3d_SolidClassifier>> classifiers;
};

// The largest tolerance of a shape's vertices and edges
double largestTolerance(const TopoDS_Shape& shape)
{
    double largest = 0.0;
    for (TopExp_Explorer vertices(shape, TopAbs_VERTEX); vertices.More(); vertices.Next()) {
        largest = std::max(largest, BRep_Tool::Tolerance(TopoDS::Vertex(vertices.Current())));
    }
    for (TopExp_Explorer edges(shape, TopAbs_EDGE); edges.More(); edges.Next()) {
        largest = std::max(largest, BRep_Tool::Tolerance(TopoDS::Edge(edges.Current())));
    }
    return largest;
}

// Whether a volume is possible for a fuse (`additive`), a cut or an Intersect of the two: a correct
// fuse holds at least the larger of them and at most both, a correct cut at least the base less the
// tool and at most the base
bool volumeIsPossible(
    const SolidVolume& baseVolume,
    const SolidVolume& toolVolume,
    const SolidVolume& volume,
    bool additive,
    bool intersects
)
{
    const double slack = 1e-6 * (baseVolume.value + toolVolume.value) + baseVolume.error
        + toolVolume.error + volume.error + Precision::Confusion();
    const bool fuse = volume.value >= std::max(baseVolume.value, toolVolume.value) - slack
        && volume.value <= baseVolume.value + toolVolume.value + slack;
    const bool cut = volume.value >= baseVolume.value - toolVolume.value - slack
        && volume.value <= baseVolume.value + slack;
    // an Intersect holds at most the smaller of the two (ops#640 rank 20)
    const bool common = volume.value >= -slack
        && volume.value <= std::min(baseVolume.value, toolVolume.value) + slack;
    return additive ? fuse : intersects ? common : cut;
}

// Whether a fuse, cut or common of a revolution's tool with the base agrees with the tool where
// the tool's cone points sit on the base's boundary (ops#1048). OCCT found no intersection of a
// cone with a cylinder wall whose seam ran 1e-12 to 1e-7 beside the cone's apex: the fuse added
// nothing, or the whole cone as a second solid overlapping the base, and the cut removed nothing,
// all inside the volume bounds (notes\kernel-robustness.md section 35). Each tool face with a
// degenerated edge (a pole) whose vertex lies on the base's boundary is sampled on a 4 x 4 grid of
// its parameters. A sample outside the base must be on the result's boundary after a fuse and
// outside it after a cut or common; a sample inside the base inside the result after a fuse and
// on its boundary after a cut or common. No sample may be inside one of the result's solids and
// in or on another (overlapping solids). Samples on the base's boundary say nothing.
// With `decided` every tool face is sampled, a pole or not, and it counts the samples that said
// something (ops#1565).
struct DecidedSamples
{
    int inside = 0;   // in the base
    int outside = 0;  // out of it
};

bool toolAgreesAtPoles(
    const TopoDS_Shape& base,
    const TopoDS_Shape& tool,
    const TopoDS_Shape& result,
    bool fuse,
    DecidedSamples* decided = nullptr
)
{
    const double tolerance = std::max(
        {Precision::Confusion(), largestTolerance(base), largestTolerance(tool)}
    );
    std::unique_ptr<SolidStates> baseStates;
    std::vector<std::unique_ptr<BRepClass3d_SolidClassifier>> resultSolids;
    if (decided) {
        baseStates = std::make_unique<SolidStates>(base);
    }
    for (TopExp_Explorer faces(tool, TopAbs_FACE); faces.More(); faces.Next()) {
        const TopoDS_Face& face = TopoDS::Face(faces.Current());
        bool poleOnBase = decided != nullptr;
        for (TopExp_Explorer edges(face, TopAbs_EDGE); edges.More() && !poleOnBase; edges.Next()) {
            const TopoDS_Edge& edge = TopoDS::Edge(edges.Current());
            if (!BRep_Tool::Degenerated(edge)) {
                continue;
            }
            TopoDS_Vertex v1;
            TopoDS_Vertex v2;
            TopExp::Vertices(edge, v1, v2);
            if (v1.IsNull()) {
                continue;
            }
            if (!baseStates) {
                baseStates = std::make_unique<SolidStates>(base);
            }
            poleOnBase = (*baseStates)(BRep_Tool::Pnt(v1), tolerance) == TopAbs_ON;
        }
        if (!poleOnBase) {
            continue;
        }
        if (resultSolids.empty()) {
            for (TopExp_Explorer solids(result, TopAbs_SOLID); solids.More(); solids.Next()) {
                resultSolids.push_back(
                    std::make_unique<BRepClass3d_SolidClassifier>(solids.Current())
                );
            }
        }
        double uMin = 0.0;
        double uMax = 0.0;
        double vMin = 0.0;
        double vMax = 0.0;
        BRepTools::UVBounds(face, uMin, uMax, vMin, vMax);
        const BRepAdaptor_Surface surface(face);
        BRepTopAdaptor_FClass2d inFace(face, Precision::PConfusion());
        constexpr int grid = 4;
        for (int i = 0; i < grid; ++i) {
            for (int j = 0; j < grid; ++j) {
                const double u = uMin + (uMax - uMin) * (i + 0.5) / grid;
                const double v = vMin + (vMax - vMin) * (j + 0.5) / grid;
                if (inFace.Perform(gp_Pnt2d(u, v)) != TopAbs_IN) {
                    continue;
                }
                const gp_Pnt point = surface.Value(u, v);
                const TopAbs_State inBase = (*baseStates)(point, tolerance);
                if (inBase == TopAbs_ON) {
                    continue;
                }
                if (decided) {
                    (inBase == TopAbs_IN ? decided->inside : decided->outside) += 1;
                }
                int in = 0;
                int on = 0;
                for (const auto& classifier : resultSolids) {
                    classifier->Perform(point, tolerance);
                    in += classifier->State() == TopAbs_IN ? 1 : 0;
                    on += classifier->State() == TopAbs_ON ? 1 : 0;
                }
                if (in > 1 || (in == 1 && on > 0)) {
                    return false;  // overlapping solids
                }
                const TopAbs_State inResult = in > 0 ? TopAbs_IN
                    : on > 0                         ? TopAbs_ON
                                                     : TopAbs_OUT;
                const TopAbs_State wanted = inBase == TopAbs_OUT ? (fuse ? TopAbs_ON : TopAbs_OUT)
                                                                 : (fuse ? TopAbs_IN : TopAbs_ON);
                if (inResult != wanted) {
                    return false;
                }
            }
        }
    }
    return true;
}

// The u-iso lines that split the base's faces the tool touches where their parameter range holds
// their periodic surface's u origin (a multiple of the period) inside it (ops#1324). The refine's
// UnifySameDomain fallback (ops#1323) merges a bore's two halves into one face over u = 0 with no
// edge there; a revolution's tool tangent to that bore along a whole arc, its pole on the bore's
// rim, then cut nothing and left two solids (FF1010 Case #77), and with the bore split at u = 0
// as before the merge the same cut was right
TopoDS_Compound periodicOriginEdges(const TopoDS_Shape& base, const TopoDS_Shape& tool)
{
    // one compound, so the imprint names its edges Edge1..EdgeN in order (review r2)
    TopoDS_Compound edges;
    BRep_Builder builder;
    builder.MakeCompound(edges);
    Bnd_Box toolBox;
    BRepBndLib::Add(tool, toolBox);
    toolBox.Enlarge(Precision::Confusion());
    for (TopExp_Explorer faces(base, TopAbs_FACE); faces.More(); faces.Next()) {
        const TopoDS_Face& face = TopoDS::Face(faces.Current());
        const BRepAdaptor_Surface surface(face, false);
        // surfaces whose u origin is their seam: an angle about an axis from 0 (review r1)
        switch (surface.GetType()) {
            case GeomAbs_Cylinder:
            case GeomAbs_Cone:
            case GeomAbs_Sphere:
            case GeomAbs_Torus:
            case GeomAbs_SurfaceOfRevolution:
                break;
            default:
                continue;
        }
        if (!surface.IsUPeriodic()) {
            continue;
        }
        Bnd_Box faceBox;
        BRepBndLib::Add(face, faceBox);
        if (faceBox.IsOut(toolBox)) {
            continue;
        }
        BRepExtrema_DistShapeShape distance(face, tool);
        if (!distance.IsDone() || distance.Value() > Precision::Confusion()) {
            continue;
        }
        double uMin = 0.0;
        double uMax = 0.0;
        double vMin = 0.0;
        double vMax = 0.0;
        BRepTools::UVBounds(face, uMin, uMax, vMin, vMax);
        if (Precision::IsInfinite(vMin) || Precision::IsInfinite(vMax)) {
            continue;
        }
        // no sliver narrower than the modeling tolerance on either side, measured on the face
        // (its own v range: a cone's or a revolution's resolution needs one; review r2)
        const double margin = BRepAdaptor_Surface(face).UResolution(Precision::Confusion());
        const double period = surface.UPeriod();
        const double origin = std::ceil((uMin + margin) / period) * period;
        if (origin >= uMax - margin) {
            continue;
        }
        const Handle(Geom_Surface) geometry = BRep_Tool::Surface(face);
        BRepBuilderAPI_MakeEdge line(geometry->UIso(origin), vMin, vMax);
        if (!line.IsDone()) {
            continue;
        }
        // only the line's part on the face: elsewhere it could cross the base's material and be
        // imprinted as an internal edge (review r1)
        BRepAlgoAPI_Common onFace(line.Edge(), face);
        if (!onFace.IsDone()) {
            continue;
        }
        for (TopExp_Explorer pieces(onFace.Shape(), TopAbs_EDGE); pieces.More(); pieces.Next()) {
            builder.Add(edges, pieces.Current());
        }
    }
    return edges;
}

// Whether a tool up to a face is built to the precision of its inputs: no vertex or edge
// tolerance above 1e-3 of its size, or ten times its inputs' largest. Correct tools up to
// B-spline walls reach 1.7e-4 of their size (an intersection curve's approximation: 5.5e-4 on a
// diagonal of 3.3, the PR 279 round 1 verification), so 1e-4 refused them. Up to PartDesign's torus
// face Reversed, BRepFeat's tool and the sweep both had a vertex of tolerance 0.995 on a 2 x 2
// profile, covering edges that don't meet: its points classify right, but its caps measure 10.82
// and 5.86 where both are 7.05, and its volume 14.20 instead of 13.35, which no check of points
// sees (ops#293, PR 279 review). Good tools there stay below 5e-6.
bool toleranceHolds(const TopoDS_Shape& tool, std::initializer_list<TopoDS_Shape> inputs)
{
    Bnd_Box box;
    BRepBndLib::Add(tool, box);
    if (box.IsVoid()) {
        return false;
    }
    double limit = 1e-3 * std::sqrt(box.SquareExtent());
    for (const TopoDS_Shape& input : inputs) {
        limit = std::max(limit, 10.0 * largestTolerance(input));
    }
    return largestTolerance(tool) <= limit;
}

double largestEdgeTolerance(const TopoDS_Shape& shape)
{
    double largest = 0.0;
    for (TopExp_Explorer edges(shape, TopAbs_EDGE); edges.More(); edges.Next()) {
        largest = std::max(largest, BRep_Tool::Tolerance(TopoDS::Edge(edges.Current())));
    }
    return largest;
}

// Whether a fuse or cut of a tool up to a face with the base is built to the precision of the
// two: no edge tolerance above 1e-3 of the tool's size, or 1.5 times the largest edge tolerance
// of the base and the tool. Up to a torus whose seam meridian, loosened to 0.3, runs nearly along
// the tool's outer cylinder, the fuse made that meridian the edge between them, at tolerance 0.916
// (0.676 at 0.2), and the result held 0.06 to 0.09 more than base and tool, with a right tool and
// no other error (ops#293, PR 307 review). Over 235 accepted cases (turns 320 to 334 and 0, base
// tolerance 0.02 to 0.3) the right results' edges kept the inputs' largest tolerance, and the four
// wrong ones rose 3.05 to 3.38 times. Vertices are left out: the fuse widens them to cover the
// edges ending there, up to 4.1 times in right results (0.0821 on a base of 0.02).
bool combinedWithinTolerance(
    const TopoDS_Shape& result,
    const TopoDS_Shape& base,
    const TopoDS_Shape& tool
)
{
    Bnd_Box box;
    BRepBndLib::Add(tool, box);
    if (box.IsVoid()) {
        return false;
    }
    const double limit = std::max(
        1e-3 * std::sqrt(box.SquareExtent()),
        1.5 * std::max(largestEdgeTolerance(base), largestEdgeTolerance(tool))
    );
    return largestEdgeTolerance(result) <= limit;
}

// The certificate that the sweep up to the face is what first contact gives (ops#293 round 5;
// notes\revolution-upto-first-contact.md, sections 2 and 3). The sweep U is right exactly when
// first contact doesn't jump inside the profile, and then (i) no edge of the up-to face lies inside
// U, (ii) every part of the face on U's boundary is one the circles leave U through, and (iii) the
// face's silhouette under the rotation (where circles about the axis touch it) misses those parts.
// (i) and (ii) are a boolean and classifications on U's own faces; (iii) is the silhouette tree
// below. Nothing samples circles.

using namespace FirstContact;

// Where the up-to face's silhouette under the rotation may lie on `parts`, the parts of the face
// on the sweep's boundary: a point within the profile's size / 1024 of both, or none. The face is
// converted to NURBS exactly (BRepBuilderAPI_NurbsConvert: planes, quadrics, tori, B-splines,
// extrusions and revolutions of such curves) and cut into Bezier patches. A patch whose silhouette
// polynomial has one sign holds no silhouette point; another is split in two along its longer
// side, until its control net, which holds it, is within the profile's size / 128; then, if the
// net is within reach of a part, down to the size / 1024. Patches whose net can't reach the
// profile's turn or a part are dropped: z along the axis is linear in the poles, the radius from
// it is at most a pole's, and at least the net's centre's less half its diagonal. So no silhouette
// point on a part is missed, however narrow or tall the fold; a silhouette that only runs within
// the size / 1024 of a part is refused too (a false refusal). The round 4 grid missed a fold on a
// face much taller than the profile and a fold narrower than its step (the PR 279 round 4
// verification).
std::optional<gp_Pnt> silhouetteOn(
    const TopoDS_Face& face,
    const std::vector<TopoDS_Face>& parts,
    const TopoDS_Shape& profile,
    const gp_Ax1& axis,
    double tolerance
)
{
    auto tooComplex = []() {
        return Base::RuntimeError(QT_TRANSLATE_NOOP(
            "Exception",
            "Could not revolve up to the face: it is too complex to check within the profile's turn"
        ));
    };
    auto checkFailed = []() {
        return Base::RuntimeError(
            QT_TRANSLATE_NOOP("Exception", "Could not check the revolution up to the face")
        );
    };
    const Handle(Geom_BSplineSurface) surface = silhouetteSurface(face).surface;

    const gp_Lin line(axis);
    const gp_XYZ center = axis.Location().XYZ();
    const gp_XYZ direction = axis.Direction().XYZ();
    auto height = [&](const gp_XYZ& offset) {
        return offset.Dot(direction);
    };
    auto radius = [&](const gp_XYZ& offset) {
        return (offset - direction * offset.Dot(direction)).Modulus();
    };
    // The profile's turn: its radii and heights, from its bounding box's corners
    Bnd_Box profileBox;
    BRepBndLib::AddOptimal(profile, profileBox, Standard_False, Standard_False);
    if (profileBox.IsVoid()) {
        throw checkFailed();
    }
    const double size = std::sqrt(profileBox.SquareExtent());
    const double coarse = size / 128.0;
    const double fine = std::max(size / 1024.0, 2.0 * tolerance);
    double profileLow = std::numeric_limits<double>::max();
    double profileHigh = std::numeric_limits<double>::lowest();
    double profileFarthest = 0.0;
    {
        Standard_Real x[2];
        Standard_Real y[2];
        Standard_Real z[2];
        profileBox.Get(x[0], y[0], z[0], x[1], y[1], z[1]);
        for (int corner = 0; corner < 8; ++corner) {
            const gp_XYZ offset
                = gp_XYZ(x[corner & 1], y[(corner >> 1) & 1], z[(corner >> 2) & 1]) - center;
            profileLow = std::min(profileLow, height(offset));
            profileHigh = std::max(profileHigh, height(offset));
            profileFarthest = std::max(profileFarthest, radius(offset));
        }
    }
    const gp_XYZ profileMiddle
        = (profileBox.CornerMin().XYZ() + profileBox.CornerMax().XYZ()) / 2.0 - center;
    const double profileNearest = std::max(0.0, radius(profileMiddle) - size / 2.0);

    std::vector<Bnd_Box> partBoxes;
    std::vector<std::unique_ptr<BRepExtrema_DistShapeShape>> partDistances;
    std::vector<std::unique_ptr<BRepExtrema_DistShapeShape>> edgeDistances;
    // A silhouette point farther than this from a part's boundary lies inside the part. A
    // silhouette along the boundary (a face touching the profile's edge, a plane through the axis
    // that the profile touches) changes nothing inside it.
    double clearance = tolerance + 1e-6 * size;
    for (const TopoDS_Face& part : parts) {
        Bnd_Box box;
        BRepBndLib::AddOptimal(part, box, Standard_False, Standard_False);
        box.Enlarge(tolerance);
        partBoxes.push_back(box);
        auto distance = std::make_unique<BRepExtrema_DistShapeShape>();
        distance->LoadS2(part);
        partDistances.push_back(std::move(distance));
        TopoDS_Compound edges;
        BRep_Builder builder;
        builder.MakeCompound(edges);
        for (TopExp_Explorer explorer(part, TopAbs_EDGE); explorer.More(); explorer.Next()) {
            builder.Add(edges, explorer.Current());
        }
        auto edgeDistance = std::make_unique<BRepExtrema_DistShapeShape>();
        edgeDistance->LoadS2(edges);
        edgeDistances.push_back(std::move(edgeDistance));
        clearance = std::max(clearance, tolerance + 2.0 * largestTolerance(part));
    }
    auto distance = [&](BRepExtrema_DistShapeShape& to, const gp_Pnt& point) {
        to.LoadS1(BRepBuilderAPI_MakeVertex(point).Vertex());
        if (!to.Perform()) {
            throw checkFailed();
        }
        return to.Value();
    };
    // The last point whose distance from each part's boundary was computed, and that distance. The
    // distance changes no faster than the point moves, so a point nearer to it than `away` less
    // the distance is within `away` of the boundary too. Along a silhouette that runs on a part's
    // boundary (a plane flush with a profile edge) the roots on a leaf's side come every 1e-7 of
    // it, where the polynomial is zero within its rounding, and their distances cost seconds to
    // minutes (ops#338: 10 million for a profile of size 0.1 at radius 100, 66 s).
    std::vector<std::optional<std::pair<gp_Pnt, double>>> lastEdgeDistance(parts.size());
    // The same for the distance from each part, which decides both ways
    std::vector<std::optional<std::pair<gp_Pnt, double>>> lastPartDistance(parts.size());
    auto withinPart = [&](std::size_t k, const gp_Pnt& point, double reach) {
        if (const auto& last = lastPartDistance[k]) {
            const double moved = point.Distance(last->first);
            if (last->second + moved <= reach) {
                return true;
            }
            if (last->second - moved > reach) {
                return false;
            }
        }
        const double fromPart = distance(*partDistances[k], point);
        lastPartDistance[k] = std::pair {point, fromPart};
        return fromPart <= reach;
    };
    // Whether a point lies within `reach` of a part and farther than `away` from its boundary
    auto inside = [&](const gp_Pnt& point, double reach, double away) {
        for (std::size_t k = 0; k < parts.size(); ++k) {
            if (partBoxes[k].IsOut(point)) {
                continue;
            }
            const auto& last = lastEdgeDistance[k];
            if (last && last->second + point.Distance(last->first) <= away) {
                continue;
            }
            const double fromEdge = distance(*edgeDistances[k], point);
            lastEdgeDistance[k] = std::pair {point, fromEdge};
            if (fromEdge > away && withinPart(k, point, reach)) {
                return true;
            }
        }
        return false;
    };
    // Whether a point is within `reach` of a part whose box meets `box`
    auto reaches = [&](const gp_Pnt& point, const Bnd_Box& box, double reach) {
        for (std::size_t k = 0; k < parts.size(); ++k) {
            if (partBoxes[k].IsOut(box)) {
                continue;
            }
            if (withinPart(k, point, reach)) {
                return true;
            }
        }
        return false;
    };

    GeomConvert_BSplineSurfaceToBezierSurface pieces(surface);
    TColGeom_Array2OfBezierSurface patches(1, pieces.NbUPatches(), 1, pieces.NbVPatches());
    pieces.Patches(patches);
    std::vector<SilhouettePatch> stack;
    for (int i = patches.LowerRow(); i <= patches.UpperRow(); ++i) {
        for (int j = patches.LowerCol(); j <= patches.UpperCol(); ++j) {
            stack.push_back(silhouettePatch(patches(i, j), axis));
        }
    }
    // Leaves along a silhouette across a face many times the profile's size, before pruning
    constexpr int budget = 200000;
    int nodes = 0;
    while (!stack.empty()) {
        SilhouettePatch patch = std::move(stack.back());
        stack.pop_back();
        if (++nodes > budget) {
            throw tooComplex();
        }
        if (oneSign(patch.g)) {
            continue;
        }
        const int m = patch.weights.m;
        const int n = patch.weights.n;
        auto pole = [&](int i, int j) {
            const int k = patch.weights.index(i, j);
            const double weight = patch.weights.value[k];
            return gp_XYZ(patch.net[0].value[k], patch.net[1].value[k], patch.net[2].value[k])
                / weight;
        };
        Bnd_Box box;
        double low = std::numeric_limits<double>::max();
        double high = std::numeric_limits<double>::lowest();
        double farthest = 0.0;
        double lengthU = 0.0;
        double lengthV = 0.0;
        for (int i = 0; i <= m; ++i) {
            double along = 0.0;
            for (int j = 0; j <= n; ++j) {
                const gp_XYZ offset = pole(i, j);
                box.Add(gp_Pnt(offset + center));
                low = std::min(low, height(offset));
                high = std::max(high, height(offset));
                farthest = std::max(farthest, radius(offset));
                if (j > 0) {
                    along += (offset - pole(i, j - 1)).Modulus();
                }
            }
            lengthV = std::max(lengthV, along);
        }
        for (int j = 0; j <= n; ++j) {
            double along = 0.0;
            for (int i = 1; i <= m; ++i) {
                along += (pole(i, j) - pole(i - 1, j)).Modulus();
            }
            lengthU = std::max(lengthU, along);
        }
        const double diagonal = std::sqrt(box.SquareExtent());
        const gp_Pnt middle((box.CornerMin().XYZ() + box.CornerMax().XYZ()) / 2.0);
        const double nearest = std::max(0.0, radius(middle.XYZ() - center) - diagonal / 2.0);
        // Out of the profile's turn
        if (high < profileLow - tolerance || low > profileHigh + tolerance
            || farthest < profileNearest - tolerance || nearest > profileFarthest + tolerance) {
            continue;
        }
        if (std::ranges::all_of(partBoxes, [&](const Bnd_Box& part) { return part.IsOut(box); })) {
            continue;
        }
        if (diagonal <= coarse) {
            if (!reaches(middle, box, diagonal / 2.0 + tolerance)) {
                continue;
            }
            if (diagonal <= fine) {
                // The silhouette's points on the leaf's sides, or a loop or a near tangency
                // within it, inside a part: refused
                const Bernstein& g = patch.g;
                bool found = false;
                for (int side = 0; side < 4; ++side) {
                    const bool alongV = side < 2;
                    const int fixed = side % 2 == 0 ? 0 : (alongV ? g.m : g.n);
                    const int count = alongV ? g.n + 1 : g.m + 1;
                    std::vector<double> value(count);
                    std::vector<double> bound(count);
                    for (int k = 0; k < count; ++k) {
                        const int index = alongV ? g.index(fixed, k) : g.index(k, fixed);
                        value[k] = g.value[index];
                        bound[k] = g.bound[index];
                    }
                    const double at = side % 2 == 0 ? 0.0 : 1.0;
                    for (double root : bernsteinRoots(value, bound)) {
                        found = true;
                        const double s = alongV ? at : root;
                        const double t = alongV ? root : at;
                        const gp_XYZ offset(
                            valueAt(patch.net[0], s, t),
                            valueAt(patch.net[1], s, t),
                            valueAt(patch.net[2], s, t)
                        );
                        const gp_Pnt point(offset / valueAt(patch.weights, s, t) + center);
                        if (inside(point, tolerance, clearance)) {
                            return point;
                        }
                    }
                }
                if (!found
                    && inside(middle, diagonal / 2.0 + tolerance, diagonal / 2.0 + clearance)) {
                    return middle;
                }
                continue;
            }
        }
        const bool splitU = lengthU >= lengthV;
        auto [gLow, gHigh] = halves(patch.g, splitU);
        auto [wLow, wHigh] = halves(patch.weights, splitU);
        SilhouettePatch first {std::move(gLow), {}, std::move(wLow)};
        SilhouettePatch second {std::move(gHigh), {}, std::move(wHigh)};
        for (int k = 0; k < 3; ++k) {
            auto [netLow, netHigh] = halves(patch.net[k], splitU);
            first.net[k] = std::move(netLow);
            second.net[k] = std::move(netHigh);
        }
        stack.push_back(std::move(second));
        stack.push_back(std::move(first));
    }
    return std::nullopt;
}

// Refuses, loudly and naming the place, a sweep up to the face (sweepUpToFace()) that isn't what
// first contact gives: where first contact jumps inside the profile, the sweep holds part of a turn
// past the first contact (the jump's strip has no face of the sweep's to stop at), or misses one.
// `faceParts` are the pieces of the up-to face from the sweep's split.
//
// A refusal where first contact jumps is a JumpRefused: the revolution then builds the solid
// between walls along the jumps instead (tryToRevolveToFace(), ops#293 D2).
class JumpRefused: public Base::RuntimeError
{
public:
    using Base::RuntimeError::RuntimeError;
};

void certifyFirstContact(
    const TopoDS_Shape& sweep,
    const TopTools_IndexedMapOfShape& faceParts,
    const TopoDS_Face& face,
    const TopoDS_Shape& profile,
    const gp_Ax1& axis,
    double tolerance
)
{
    const gp_Lin line(axis);
    auto refusal = [&](const char* reason, const gp_Pnt& point) {
        const double along = gp_Vec(axis.Location(), point).Dot(gp_Vec(axis.Direction()));
        return JumpRefused(
            std::string(reason)
            + fmt::format(
                " (near radius {:.4g} from the axis, {:.4g} along it)",
                line.Distance(point),
                along
            )
        );
    };
    auto checkFailed = []() {
        return Base::RuntimeError(
            QT_TRANSLATE_NOOP("Exception", "Could not check the revolution up to the face")
        );
    };
    // (i) No edge of the face inside the sweep: seams aren't edges, the face goes on across them
    TopoDS_Compound edges;
    BRep_Builder builder;
    builder.MakeCompound(edges);
    bool anyEdge = false;
    for (TopExp_Explorer explorer(face, TopAbs_EDGE); explorer.More(); explorer.Next()) {
        const TopoDS_Edge& edge = TopoDS::Edge(explorer.Current());
        if (!BRep_Tool::Degenerated(edge) && !BRep_Tool::IsClosed(edge, face)) {
            builder.Add(edges, edge);
            anyEdge = true;
        }
    }
    if (anyEdge) {
        TopoDS_Shape inside;
        try {
            BRepAlgoAPI_Common common(edges, sweep);
            if (!common.IsDone()) {
                throw checkFailed();
            }
            inside = common.Shape();
        }
        catch (const Standard_Failure&) {
            throw checkFailed();
        }
        const SolidStates states(sweep);
        for (TopExp_Explorer explorer(inside, TopAbs_EDGE); explorer.More(); explorer.Next()) {
            BRepAdaptor_Curve curve(TopoDS::Edge(explorer.Current()));
            const gp_Pnt middle
                = curve.Value((curve.FirstParameter() + curve.LastParameter()) / 2.0);
            if (states(middle, tolerance) == TopAbs_IN) {
                throw refusal(
                    QT_TRANSLATE_NOOP(
                        "Exception",
                        "Could not revolve up to the face: the face's edge lies in the profile's "
                        "way, so where the profile first meets the face jumps within the profile"
                    ),
                    middle
                );
            }
        }
    }
    // (ii) The circles leave the sweep through each part of the face on its boundary. The sign
    // of the face's normal against the circles changes only across the silhouette, which (iii)
    // keeps off these parts, so one point per part decides.
    std::vector<TopoDS_Face> parts;
    Handle(IntTools_Context) context = new IntTools_Context;
    for (TopExp_Explorer solids(sweep, TopAbs_SOLID); solids.More(); solids.Next()) {
        if (solidVolume(solids.Current()).value <= 0.0) {
            throw checkFailed();
        }
        for (TopExp_Explorer faces(solids.Current(), TopAbs_FACE); faces.More(); faces.Next()) {
            if (!faceParts.Contains(faces.Current())) {
                continue;
            }
            const TopoDS_Face& part = TopoDS::Face(faces.Current());
            const bool internal = part.Orientation() == TopAbs_INTERNAL
                || part.Orientation() == TopAbs_EXTERNAL;
            parts.push_back(part);
            gp_Pnt point;
            gp_Pnt2d uv;
            try {
                if (BOPTools_AlgoTools3D::PointInFace(part, point, uv, context) != 0) {
                    throw checkFailed();
                }
            }
            catch (const Standard_Failure&) {
                throw checkFailed();
            }
            // The sweep on both sides of a part: the circles pass the face's edge and come back
            // round behind it, and the face doesn't split the sweep (a half tube whose end lies
            // in the profile's turn)
            if (internal) {
                throw refusal(
                    QT_TRANSLATE_NOOP(
                        "Exception",
                        "Could not revolve up to the face: the face's edge lies in the profile's "
                        "way, so where the profile first meets the face jumps within the profile"
                    ),
                    point
                );
            }
            BRepAdaptor_Surface surface(part);
            gp_Vec alongU;
            gp_Vec alongV;
            surface.D1(uv.X(), uv.Y(), point, alongU, alongV);
            gp_Vec outward = alongU.Crossed(alongV);
            if (part.Orientation() == TopAbs_REVERSED) {
                outward.Reverse();
            }
            const gp_Vec turning
                = gp_Vec(axis.Direction()).Crossed(gp_Vec(axis.Location(), point));
            const double scale = outward.Magnitude() * turning.Magnitude();
            if (scale <= gp::Resolution() || outward.Dot(turning) <= 1e-9 * scale) {
                throw refusal(
                    QT_TRANSLATE_NOOP(
                        "Exception",
                        "Could not revolve up to the face: the profile's turn meets the face from "
                        "behind, so where the profile first meets the face jumps within the profile"
                    ),
                    point
                );
            }
        }
    }
    if (parts.empty()) {
        throw checkFailed();
    }
    // (iii) No silhouette on those parts
    if (const std::optional<gp_Pnt> place = silhouetteOn(face, parts, profile, axis, tolerance)) {
        throw refusal(
            QT_TRANSLATE_NOOP(
                "Exception",
                "Could not revolve up to the face: the face folds over in the profile's way "
                "(circles about the axis touch it), so where the profile first meets the face "
                "jumps within the profile"
            ),
            *place
        );
    }
}

// The curve parameters, in increasing order, where a profile edge touches the axis inside the
// edge: within the edge's tolerance of the axis, and not within it of one of the edge's vertices.
// A line touches the axis only at a vertex, lies on it, or crosses it (refused before).
std::vector<double> axisTouches(const TopoDS_Edge& edge, const TopoDS_Edge& axisEdge)
{
    std::vector<double> touches;
    if (BRepAdaptor_Curve(edge).GetType() == GeomAbs_Line) {
        return touches;
    }
    const double tolerance = std::max(BRep_Tool::Tolerance(edge), Precision::Confusion());
    BRepExtrema_DistShapeShape distance(edge, axisEdge);
    if (!distance.IsDone() || distance.Value() > tolerance) {
        return touches;
    }
    TopoDS_Vertex first;
    TopoDS_Vertex last;
    TopExp::Vertices(edge, first, last);
    auto nearVertex = [&](const TopoDS_Vertex& vertex, const gp_Pnt& point) {
        return !vertex.IsNull()
            && BRep_Tool::Pnt(vertex).Distance(point)
            <= std::max(tolerance, BRep_Tool::Tolerance(vertex));
    };
    for (int i = 1; i <= distance.NbSolution(); ++i) {
        if (distance.SupportTypeShape1(i) != BRepExtrema_IsOnEdge) {
            continue;
        }
        double parameter = 0.0;
        distance.ParOnEdgeS1(i, parameter);
        const gp_Pnt point = distance.PointOnShape1(i);
        if (nearVertex(first, point) || nearVertex(last, point)) {
            continue;
        }
        if (std::ranges::none_of(touches, [&](double t) {
                return std::fabs(t - parameter) <= Precision::PConfusion();
            })) {
            touches.push_back(parameter);
        }
    }
    std::ranges::sort(touches);
    return touches;
}

// A profile edge seated on the axis: its curve (located; moved, for a circle, as below), its
// range, and the parameters of its touches inside the edge, in increasing order
struct EdgeSeat
{
    Handle(Geom_Curve) curve;
    double start {0.0};
    double end {0.0};
    std::vector<double> touches;
};

// How an edge touching the axis inside it is seated, or nothing. A circle (or arc) in a plane
// through the axis touches it where it comes nearest, within the edge's tolerance on either side.
// One that falls short of the axis, by as little as 1e-15, turned into a face with a hole of that
// radius at the pole and an empty solid; one that crosses it by up to its tolerance turned into
// a sound one. So a circle that falls short, or touches exactly, is moved to cross the axis by
// 1e-10 (an arc only while its ends stay well inside its vertices' tolerance). Other curves are
// seated where they touch, as they are.
std::optional<EdgeSeat> seatOf(const TopoDS_Edge& edge, const gp_Ax1& axis, const TopoDS_Edge& axisEdge)
{
    EdgeSeat seat;
    seat.curve = BRep_Tool::Curve(edge, seat.start, seat.end);
    if (seat.curve.IsNull()) {
        return std::nullopt;
    }
    Handle(Geom_Curve) basis = seat.curve;
    while (auto trimmed = Handle(Geom_TrimmedCurve)::DownCast(basis)) {
        basis = trimmed->BasisCurve();
    }
    const double tolerance = std::max(BRep_Tool::Tolerance(edge), Precision::Confusion());
    TopoDS_Vertex first;
    TopoDS_Vertex last;
    TopExp::Vertices(edge, first, last);
    auto asTouched = [&]() {
        seat.touches = axisTouches(edge, axisEdge);
        return seat.touches.empty() ? std::nullopt : std::optional<EdgeSeat>(seat);
    };
    auto circle = Handle(Geom_Circle)::DownCast(basis);
    if (circle.IsNull()) {
        return asTouched();
    }
    const gp_Circ shape = circle->Circ();
    const gp_Dir& normal = shape.Axis().Direction();
    const gp_Vec toCentre(axis.Location(), shape.Location());
    if (std::fabs(axis.Direction().Dot(normal)) > Precision::Angular()
        || std::fabs(toCentre.Dot(normal)) > tolerance) {
        return asTouched();  // not in a plane through the axis
    }
    const gp_Vec across = toCentre - gp_Vec(axis.Direction()) * toCentre.Dot(axis.Direction());
    if (across.Magnitude() <= gp::Resolution()) {
        return std::nullopt;  // centred on the axis: it crosses it (refused before)
    }
    const double gap = across.Magnitude() - shape.Radius();
    if (std::fabs(gap) > tolerance) {
        return std::nullopt;
    }
    const gp_Vec outward = across.Normalized();  // from the axis to the centre
    const bool closed = first.IsSame(last);
    double touch = ElCLib::Parameter(shape, shape.Location().Translated(-outward * shape.Radius()));
    touch = ElCLib::InPeriod(touch, seat.start, seat.start + 2.0 * std::numbers::pi);
    if (!closed
        && (touch <= seat.start + Precision::PConfusion()
            || touch >= seat.end - Precision::PConfusion())) {
        return std::nullopt;  // nearest outside the arc
    }
    constexpr double crossing = 1e-10;
    const bool moved = gap > -crossing;
    if (moved) {
        const gp_Vec shift = -outward * (gap + crossing);
        if (!closed
            && shift.Magnitude()
                > 0.5 * std::min(BRep_Tool::Tolerance(first), BRep_Tool::Tolerance(last))) {
            return std::nullopt;
        }
        seat.curve = Handle(Geom_Curve)::DownCast(seat.curve->Translated(shift));
    }
    const gp_Pnt point = seat.curve->Value(touch);
    if (closed && moved) {
        // A circle whose seam vertex is already at the touch still has to cross the axis: re-seated
        // with a new vertex there (the vertex return below dropped the move, and a circle 1e-8
        // short of the axis gave an empty solid, kernel-6 review T4)
        seat.touches = {touch};
        return seat;
    }
    for (const TopoDS_Vertex& vertex : {first, last}) {
        if (!vertex.IsNull()
            && BRep_Tool::Pnt(vertex).Distance(point)
                <= std::max(tolerance, BRep_Tool::Tolerance(vertex))) {
            return std::nullopt;  // at a vertex
        }
    }
    seat.touches = {touch};
    return seat;
}

// The profile with a vertex wherever it touches the axis inside an edge (P4, ops#640). A circle
// tangent to the axis revolved into a face whose boundary met itself on the axis with no vertex
// there: the solid passed isValid, but the boolean checker found its cap circles crossing, and
// every fuse or cut with it gave faces that fail the shape check (the feature failed, or later
// ones did). With a vertex there, the pinch is a pole, as a sphere's, and the booleans come out
// exact: Onshape's case RV1 (a circle r 5 tangent to the axis, 45 degrees, added to a cylinder)
// gives its one solid, V 1093.8233, A 594.609, F 4. A closed periodic edge (a circle) is
// re-seated to start at its first touch, so it stays one edge; any other edge is split there.
// The new edges are named as modified from the edge, and the new vertices as generated from it;
// a profile that doesn't touch the axis so is returned as it is.
TopoShape seatAxisTouches(const TopoShape& profile, const gp_Ax1& axis)
{
    Bnd_Box box;
    BRepBndLib::Add(profile.getShape(), box);
    if (box.IsVoid()) {
        return profile;
    }
    const double reach = std::sqrt(box.SquareExtent()) + box.CornerMin().Distance(axis.Location())
        + 1.0;
    const TopoDS_Edge axisEdge = BRepBuilderAPI_MakeEdge(gp_Lin(axis), -reach, reach);

    Part::ShapeMapper mapper;
    TopTools_DataMapOfShapeListOfShape pieces;  // a touched edge (forward): its pieces, forward
    TopTools_IndexedMapOfShape edges;
    TopExp::MapShapes(profile.getShape(), TopAbs_EDGE, edges);
    for (int i = 1; i <= edges.Extent(); ++i) {
        const TopoDS_Edge edge = TopoDS::Edge(edges(i).Oriented(TopAbs_FORWARD));
        const std::optional<EdgeSeat> seat = seatOf(edge, axis, axisEdge);
        if (!seat) {
            continue;
        }
        const Handle(Geom_Curve)& curve = seat->curve;
        TopoDS_Vertex first;
        TopoDS_Vertex last;
        TopExp::Vertices(edge, first, last);
        std::vector<double> parameters;
        std::vector<TopoDS_Vertex> vertices;
        auto vertexAt = [&](double t) {
            TopoDS_Vertex vertex = BRepBuilderAPI_MakeVertex(curve->Value(t));
            mapper.insert(Part::MappingStatus::Generated, edge, vertex);
            return vertex;
        };
        if (first.IsSame(last) && curve->IsPeriodic()) {
            // Re-seated at the first touch, the others brought into one period from it
            const double period = curve->Period();
            const double from = seat->touches.front();
            parameters.push_back(from);
            for (std::size_t k = 1; k < seat->touches.size(); ++k) {
                parameters.push_back(ElCLib::InPeriod(seat->touches[k], from, from + period));
            }
            std::sort(parameters.begin() + 1, parameters.end());
            for (double t : parameters) {
                vertices.push_back(vertexAt(t));
            }
            parameters.push_back(from + period);
            vertices.push_back(vertices.front());
        }
        else {
            parameters.push_back(seat->start);
            vertices.push_back(first);
            for (double t : seat->touches) {
                parameters.push_back(t);
                vertices.push_back(vertexAt(t));
            }
            parameters.push_back(seat->end);
            vertices.push_back(last);
        }
        TopTools_ListOfShape list;
        for (std::size_t k = 0; k + 1 < parameters.size(); ++k) {
            BRepBuilderAPI_MakeEdge piece(
                curve,
                vertices[k],
                vertices[k + 1],
                parameters[k],
                parameters[k + 1]
            );
            if (!piece.IsDone()) {
                // Left as it was: the booleans' own checks report what comes of it
                list.Clear();
                break;
            }
            list.Append(piece.Edge());
        }
        if (list.IsEmpty()) {
            continue;
        }
        for (const TopoDS_Shape& piece : list) {
            mapper.insert(Part::MappingStatus::Modified, edge, piece);
        }
        pieces.Bind(edge, list);
    }
    if (pieces.IsEmpty()) {
        return profile;
    }

    // The faces are rebuilt in place (the profile's own location applied, as the explorer gives
    // them, so the pieces, made from the located curves, fit), and gathered as the profile's faces
    BRep_Builder builder;
    std::vector<TopoDS_Shape> faces;
    for (TopExp_Explorer xp(profile.getShape(), TopAbs_FACE); xp.More(); xp.Next()) {
        const TopoDS_Face& face = TopoDS::Face(xp.Current());
        bool touched = false;
        for (TopExp_Explorer ex(face, TopAbs_EDGE); ex.More() && !touched; ex.Next()) {
            touched = pieces.IsBound(ex.Current().Oriented(TopAbs_FORWARD));
        }
        if (!touched) {
            faces.push_back(face);
            continue;
        }
        const TopoDS_Face forward = TopoDS::Face(face.Oriented(TopAbs_FORWARD));
        TopoDS_Face seated;
        builder.MakeFace(seated, BRep_Tool::Surface(forward), BRep_Tool::Tolerance(forward));
        TopTools_ListOfShape newEdges;
        for (TopoDS_Iterator wires(forward); wires.More(); wires.Next()) {
            const TopoDS_Shape& wire = wires.Value();
            TopoDS_Wire rebuilt;
            builder.MakeWire(rebuilt);
            // The edges as the wire holds them (cumOri false): the wire's own orientation is set on
            // the rebuilt wire below. Composed here as well, a sketch face's Reversed wire (as the
            // face makers leave it) was turned twice: the face's area came out negative, its revolve
            // inside out, and S2 stopped a base-less revolve touching the axis (F1, kernel-8)
            for (TopoDS_Iterator it(wire, false, true); it.More(); it.Next()) {
                const TopoDS_Shape& edge = it.Value();
                const TopoDS_Shape forward = edge.Oriented(TopAbs_FORWARD);
                if (!pieces.IsBound(forward)) {
                    builder.Add(rebuilt, edge);
                    continue;
                }
                for (const TopoDS_Shape& piece : pieces(forward)) {
                    builder.Add(rebuilt, piece.Oriented(edge.Orientation()));
                    newEdges.Append(piece);
                }
            }
            rebuilt.Closed(wire.Closed());
            rebuilt.Orientation(wire.Orientation());
            builder.Add(seated, rebuilt);
        }
        BRepLib::BuildPCurveForEdgesOnPlane(newEdges, seated);
        seated.Orientation(face.Orientation());
        mapper.insert(Part::MappingStatus::Modified, face, seated);
        faces.push_back(seated);
    }
    TopoDS_Shape shape;
    if (faces.size() == 1 && profile.getShape().ShapeType() == TopAbs_FACE) {
        shape = faces.front();
    }
    else {
        TopoDS_Compound compound;
        builder.MakeCompound(compound);
        for (const TopoDS_Shape& face : faces) {
            builder.Add(compound, face);
        }
        shape = compound;
    }
    TopoShape result(profile);
    result.makeShapeWithElementMap(shape, mapper, {profile}, Part::OpCodes::Split);
    return result;
}

// Whether an edge's 3D curve is a free-form one (B-spline or Bezier, under any trimming)
bool freeFormEdge(const TopoDS_Edge& edge)
{
    double first = 0.0;
    double last = 0.0;
    Handle(Geom_Curve) curve = BRep_Tool::Curve(edge, first, last);
    while (auto trimmed = Handle(Geom_TrimmedCurve)::DownCast(curve)) {
        curve = trimmed->BasisCurve();
    }
    return !curve.IsNull()
        && (curve->DynamicType() == STANDARD_TYPE(Geom_BSplineCurve)
            || curve->DynamicType() == STANDARD_TYPE(Geom_BezierCurve));
}

// The line or circle a free-form edge lies on, within Precision::Confusion() (FreeCAD-CH ops#768),
// with its parameters for the edge's ends; null if there is none. A B-spline segment or arc in a
// profile revolves into a SurfaceOfRevolution where Onshape makes a cone, cylinder, plane, torus
// or sphere, and later fillets and Booleans then work on a free-form surface.
Handle(Geom_Curve) analyticEdgeCurve(const TopoDS_Edge& edge, double& newFirst, double& newLast)
{
    if (!freeFormEdge(edge) || BRep_Tool::Degenerated(edge)) {
        return {};
    }
    double first = 0.0;
    double last = 0.0;
    const Handle(Geom_Curve) curve = BRep_Tool::Curve(edge, first, last);  // located
    if (curve.IsNull() || !(last > first)) {
        return {};
    }
    const double tolerance = Precision::Confusion();
    GeomConvert_CurveToAnaCurve converter(curve);
    Handle(Geom_Curve) analytic;
    try {
        if (!converter.ConvertToAnalytical(tolerance, analytic, first, last, newFirst, newLast)) {
            return {};
        }
    }
    catch (const Standard_Failure&) {
        return {};
    }
    while (!analytic.IsNull()) {
        auto trimmed = Handle(Geom_TrimmedCurve)::DownCast(analytic);
        if (trimmed.IsNull()) {
            break;
        }
        analytic = trimmed->BasisCurve();
    }
    if (analytic.IsNull()
        || (analytic->DynamicType() != STANDARD_TYPE(Geom_Line)
            && analytic->DynamicType() != STANDARD_TYPE(Geom_Circle))
        || !(newLast > newFirst)) {
        return {};
    }
    // The same ends, and every sample of the edge on the analytic piece between them
    if (analytic->Value(newFirst).Distance(curve->Value(first)) > tolerance
        || analytic->Value(newLast).Distance(curve->Value(last)) > tolerance) {
        return {};
    }
    constexpr int samples = 16;
    for (int i = 1; i < samples; ++i) {
        const gp_Pnt point = curve->Value(first + (last - first) * i / samples);
        GeomAPI_ProjectPointOnCurve projection(point, analytic, newFirst, newLast);
        if (projection.NbPoints() == 0 || projection.LowerDistance() > tolerance) {
            return {};
        }
    }
    return analytic;
}

// The profile with fresh edges in every planar face where a free-form edge ends on the axis
// (FreeCAD-CH ops#640, Case Base #113), or where a free-form edge lies on a line or circle
// (ops#768: those edges are made on the line or circle). BRepPrimAPI_MakeRevol turned such a face, taken from a
// solid (a rational B-spline half-ellipse cap whose chord lies on the axis), into an invalid solid
// with no volume, and a quarter turn into the wrong volume (-0.454 for 2.681); the same curves as
// new edges revolve right. A Groove then cut nothing and reported success. The face is rebuilt
// on its surface from new edges and vertices made from the edges' located 3D curves; the edges,
// vertices and face are named as modified from the old ones. Other faces are kept as they are.
//
// With `splineConeLines` (ops#1048, the retry of Revolved::executeRevolved()), a straight edge
// with one end on the axis that is neither parallel nor perpendicular to it (it revolves into a
// cone) is made a degree-1 B-spline, so it revolves into a revolution surface. OCCT found no
// intersection of such a cone with a cylinder wall whose seam ran 1e-12 to 1e-7 beside the apex;
// the revolution surface's intersection is found (notes\kernel-robustness.md section 35).
// `coneLines`, when given, says whether the profile has such an edge, whatever `splineConeLines`
// is: without one the retry builds the same tool (ops#1324: an arc's ends on the axis).
TopoShape freshAxisEdges(
    const TopoShape& profile,
    const gp_Ax1& axis,
    bool splineConeLines,
    bool* coneLines = nullptr
)
{
    const gp_Lin line(axis);
    auto onAxis = [&](const TopoDS_Vertex& vertex) {
        return !vertex.IsNull()
            && line.Distance(BRep_Tool::Pnt(vertex))
            <= std::max(BRep_Tool::Tolerance(vertex), Precision::Confusion());
    };
    // Whether an edge with this curve is straight, has one end on the axis and is neither
    // parallel nor perpendicular to it: it revolves into a cone with its apex on the axis
    auto isConeLine = [&](const TopoDS_Edge& edge, const Handle(Geom_Curve) & curve) {
        if (curve.IsNull()) {
            return false;
        }
        Handle(Geom_Curve) basis = curve;
        while (auto trimmed = Handle(Geom_TrimmedCurve)::DownCast(basis)) {
            basis = trimmed->BasisCurve();
        }
        const auto straight = Handle(Geom_Line)::DownCast(basis);
        TopoDS_Vertex v1;
        TopoDS_Vertex v2;
        TopExp::Vertices(edge, v1, v2);
        if (straight.IsNull() || onAxis(v1) == onAxis(v2)) {
            return false;
        }
        const gp_Dir direction = straight->Position().Direction();
        return !direction.IsParallel(axis.Direction(), Precision::Angular())
            && !direction.IsNormal(axis.Direction(), Precision::Angular());
    };
    if (coneLines) {
        *coneLines = false;
        for (TopExp_Explorer ex(profile.getShape(), TopAbs_EDGE); ex.More() && !*coneLines;
             ex.Next()) {
            const TopoDS_Edge& edge = TopoDS::Edge(ex.Current());
            double first = 0.0;
            double last = 0.0;
            // as the rebuild below takes the curve: a straight B-spline counts as a line
            Handle(Geom_Curve) curve = analyticEdgeCurve(edge, first, last);
            if (curve.IsNull()) {
                curve = BRep_Tool::Curve(edge, first, last);
            }
            *coneLines = isConeLine(edge, curve);
        }
    }
    // The degree-1 B-spline for an edge's curve between `first` and `last` when the edge would
    // revolve into a cone with its apex on the axis; null otherwise
    auto coneLineSpline = [&](const TopoDS_Edge& edge,
                              const Handle(Geom_Curve) & curve,
                              double first,
                              double last) -> Handle(Geom_Curve) {
        if (!splineConeLines || !isConeLine(edge, curve)) {
            return {};
        }
        const gp_Pnt start = curve->Value(first);
        const gp_Pnt end = curve->Value(last);
        const double length = start.Distance(end);
        if (length <= Precision::Confusion()) {
            return {};
        }
        TColgp_Array1OfPnt poles(1, 2);
        poles(1) = start;
        poles(2) = end;
        TColStd_Array1OfReal knots(1, 2);
        knots(1) = 0.0;
        knots(2) = length;
        TColStd_Array1OfInteger multiplicities(1, 2);
        multiplicities(1) = 2;
        multiplicities(2) = 2;
        return new Geom_BSplineCurve(poles, knots, multiplicities, 1);
    };
    auto needsFresh = [&](const TopoDS_Face& face) {
        TopLoc_Location location;
        if (BRep_Tool::Surface(face, location)->DynamicType() != STANDARD_TYPE(Geom_Plane)) {
            return false;
        }
        for (TopExp_Explorer ex(face, TopAbs_EDGE); ex.More(); ex.Next()) {
            const TopoDS_Edge& edge = TopoDS::Edge(ex.Current());
            TopoDS_Vertex first;
            TopoDS_Vertex last;
            TopExp::Vertices(edge, first, last);
            if (freeFormEdge(edge) && (onAxis(first) || onAxis(last))) {
                return true;
            }
            double analyticFirst = 0.0;
            double analyticLast = 0.0;
            if (!analyticEdgeCurve(edge, analyticFirst, analyticLast).IsNull()) {
                return true;
            }
            if (splineConeLines) {
                double first3d = 0.0;
                double last3d = 0.0;
                const Handle(Geom_Curve) curve3d = BRep_Tool::Curve(edge, first3d, last3d);
                if (!coneLineSpline(edge, curve3d, first3d, last3d).IsNull()) {
                    return true;
                }
            }
        }
        return false;
    };

    Part::ShapeMapper mapper;
    BRep_Builder builder;
    std::vector<TopoDS_Shape> faces;
    bool rebuiltAny = false;
    for (TopExp_Explorer xp(profile.getShape(), TopAbs_FACE); xp.More(); xp.Next()) {
        const TopoDS_Face& face = TopoDS::Face(xp.Current());
        if (!needsFresh(face)) {
            faces.push_back(face);
            continue;
        }
        TopTools_DataMapOfShapeShape vertices;  // old vertex -> new
        TopTools_DataMapOfShapeShape edges;     // old edge (forward) -> new (forward)
        auto freshVertex = [&](const TopoDS_Vertex& vertex) {
            if (!vertices.IsBound(vertex)) {
                const TopoDS_Vertex fresh = BRepBuilderAPI_MakeVertex(BRep_Tool::Pnt(vertex));
                vertices.Bind(vertex, fresh);
                mapper.insert(Part::MappingStatus::Modified, vertex, fresh);
            }
            return TopoDS::Vertex(vertices(vertex));
        };
        bool ok = true;
        for (TopExp_Explorer ex(face, TopAbs_EDGE); ex.More() && ok; ex.Next()) {
            const TopoDS_Edge edge = TopoDS::Edge(ex.Current().Oriented(TopAbs_FORWARD));
            if (edges.IsBound(edge)) {
                continue;
            }
            double first = 0.0;
            double last = 0.0;
            Handle(Geom_Curve) curve = analyticEdgeCurve(edge, first, last);
            if (curve.IsNull()) {
                curve = BRep_Tool::Curve(edge, first, last);  // located
            }
            if (Handle(Geom_Curve) spline = coneLineSpline(edge, curve, first, last);
                !spline.IsNull()) {
                curve = spline;
                first = spline->FirstParameter();
                last = spline->LastParameter();
            }
            TopoDS_Vertex v1;
            TopoDS_Vertex v2;
            TopExp::Vertices(edge, v1, v2);
            if (curve.IsNull() || v1.IsNull() || v2.IsNull()) {
                ok = false;
                break;
            }
            BRepBuilderAPI_MakeEdge make(curve, freshVertex(v1), freshVertex(v2), first, last);
            if (!make.IsDone()) {
                ok = false;
                break;
            }
            edges.Bind(edge, make.Edge());
            mapper.insert(Part::MappingStatus::Modified, edge, make.Edge());
        }
        if (!ok) {
            faces.push_back(face);  // left as it was: the tool's check below refuses what comes of it
            continue;
        }
        const TopoDS_Face forward = TopoDS::Face(face.Oriented(TopAbs_FORWARD));
        TopoDS_Face fresh;
        builder.MakeFace(fresh, BRep_Tool::Surface(forward), BRep_Tool::Tolerance(forward));
        TopTools_ListOfShape newEdges;
        for (TopoDS_Iterator wires(forward); wires.More(); wires.Next()) {
            const TopoDS_Shape& wire = wires.Value();
            TopoDS_Wire rebuilt;
            builder.MakeWire(rebuilt);
            // as in seatAxisTouches(): the edges as the wire holds them, the wire's own
            // orientation set on the rebuilt wire
            for (TopoDS_Iterator it(wire, false, true); it.More(); it.Next()) {
                const TopoDS_Shape& edge = it.Value();
                const TopoDS_Shape& made = edges(edge.Oriented(TopAbs_FORWARD));
                builder.Add(rebuilt, made.Oriented(edge.Orientation()));
                newEdges.Append(made);
            }
            rebuilt.Closed(wire.Closed());
            rebuilt.Orientation(wire.Orientation());
            builder.Add(fresh, rebuilt);
        }
        BRepLib::BuildPCurveForEdgesOnPlane(newEdges, fresh);
        fresh.Orientation(face.Orientation());
        mapper.insert(Part::MappingStatus::Modified, face, fresh);
        faces.push_back(fresh);
        rebuiltAny = true;
    }
    if (!rebuiltAny) {
        return profile;
    }
    TopoDS_Shape shape;
    if (faces.size() == 1 && profile.getShape().ShapeType() == TopAbs_FACE) {
        shape = faces.front();
    }
    else {
        TopoDS_Compound compound;
        builder.MakeCompound(compound);
        for (const TopoDS_Shape& face : faces) {
            builder.Add(compound, face);
        }
        shape = compound;
    }
    TopoShape result(profile);
    result.makeShapeWithElementMap(shape, mapper, {profile}, Part::OpCodes::Copy);
    return result;
}

}  // namespace

Revolved::Revolved()
{
    ADD_PROPERTY_TYPE(StartType, (0L), "Start", App::Prop_None, "How to define the revolution start");
    StartType.setEnums(StartTypesEnums);
    ADD_PROPERTY_TYPE(
        StartOffset,
        (0.0),
        "Start",
        App::Prop_None,
        "Angular offset from the profile or selected start reference"
    );
    ADD_PROPERTY_TYPE(
        StartReference,
        (nullptr),
        "Start",
        App::Prop_None,
        "Face, plane or sketch used as the start reference"
    );
    Angle.setConstraints(&floatAngle);
    Angle2.setConstraints(&floatAngle);
    StartOffset.setConstraints(&floatAngle);
}

short Revolved::mustExecute() const
{
    if (Placement.isTouched() || SideType.isTouched() || Type.isTouched() || Type2.isTouched()
        || ReferenceAxis.isTouched() || Axis.isTouched() || Base.isTouched() || UpToFace.isTouched()
        || UpToFace2.isTouched() || Angle.isTouched() || Angle2.isTouched() || StartType.isTouched()
        || StartOffset.isTouched() || StartReference.isTouched()) {
        return 1;
    }
    return ProfileBased::mustExecute();
}

void Revolved::onChanged(const App::Property* prop)
{
    if (prop == &Midplane && !isRestoring() && !migratingDeprecatedProperties) {
        const char* impliedSideType = Midplane.getValue() ? "Symmetric" : "One side";

        // Scripts routinely assign every property, so only scream when the write actually
        // asks for something SideType is not already saying.
        if (SideType.getValueAsString() != std::string(impliedSideType)) {
            App::DocumentObject* obj = Profile.getValue();
            auto baseName = obj ? obj->getNameInDocument() : "";
            Base::Console().warning(
                "The 'Midplane' property being set for the revolution of %s is deprecated and has "
                "been replaced by the 'SideType' property in Revolved; assuming SideType='%s'."
                " Please update your script, this property will be removed in a future version.\n",
                baseName,
                impliedSideType
            );
            SideType.setValue(impliedSideType);
        }
    }

    ProfileBased::onChanged(prop);
}

App::DocumentObjectExecReturn* Revolved::executeRevolved(Part::RevolMode revolMode)
{
    // ops#1048: a result the point check refuses is computed once more with the straight edges
    // that end on the axis as degree-1 B-splines (revolution surfaces instead of cones); the same
    // check then accepts it or refuses loudly
    splineConeLines = false;
    pointCheckRefused = false;
    skipPointCheck = false;
    refusedVolume = -1.0;
    refusedValid = false;
    refusedSolids = 0;
    retriedVolume = -1.0;
    profileConeLines = false;
    App::DocumentObjectExecReturn* first = executeRevolvedOnce(revolMode);
    if (!pointCheckRefused) {
        return first;
    }
    // ops#1324: no straight edge of the profile revolves into a cone with its apex on the axis (an
    // arc's ends are the poles), so the retry would build the same tool and the same refused
    // result: the refusal stands
    if (!profileConeLines) {
        pointCheckRefused = false;
        Base::Console().warning(
            "%s: OCCT missed where the revolution's apex meets the base; no straight edge of the "
            "profile revolves into a cone with its apex on the axis, so it is not rebuilt with "
            "revolution surfaces (refused)\n",
            getFullLabel().c_str()
        );
        return first;
    }
    delete first;  // NOLINT: never StdReturn here (null), the refusal returned an error
    splineConeLines = true;
    pointCheckRefused = false;
    App::DocumentObjectExecReturn* retried = executeRevolvedOnce(revolMode);
    splineConeLines = false;
    pointCheckRefused = false;
    // the revolution surfaces give the first result's volume and solids, and it was valid: the
    // point check refused a right result (near a tangent contact, review r1). It is kept, names
    // and all
    const bool firstRight = refusedValid && refusedVolume >= 0.0 && retriedVolume >= 0.0
        && refusedSolids == retriedSolids
        && std::abs(retriedVolume - refusedVolume) <= keptTolerance();
    if (firstRight) {
        delete retried;  // NOLINT: StdReturn is null
        skipPointCheck = true;
        retried = executeRevolvedOnce(revolMode);
        skipPointCheck = false;
    }
    const bool built = retried == App::DocumentObject::StdReturn;
    // one line per retry, so a sweep's logs show where this path acts. To the log where the first
    // result was right all along: a warning pops up, and there is nothing to tell (ops#1592)
    const char* line = "%s: OCCT missed where the revolution's apex meets the base; rebuilt with "
                       "revolution surfaces at the apex (%s)\n";
    if (built && firstRight) {
        Base::Console().log(line, getFullLabel().c_str(), "the first result agrees: kept");
    }
    else {
        Base::Console().warning(line, getFullLabel().c_str(), built ? "built" : "refused");
    }
    return retried;
}

double Revolved::keptTolerance() const
{
    return 1e-3 * std::abs(retriedVolume - refusedBaseVolume) + 1e-9 * refusedBaseVolume
        + Precision::Confusion();
}

App::DocumentObjectExecReturn* Revolved::executeRevolvedOnce(Part::RevolMode revolMode)
{
    constructedTool = false;
    try {
        return tryExecuteRevolved(revolMode);
    }
    catch (const Standard_Failure& e) {
        if (std::string(e.GetMessageString()) == "TopoDS::Face") {
            return new App::DocumentObjectExecReturn(QT_TRANSLATE_NOOP(
                "Exception",
                "Could not create face from sketch.\n"
                "Intersecting sketch entities in a sketch are not allowed."
            ));
        }

        return new App::DocumentObjectExecReturn(e.GetMessageString());
    }
    catch (const Base::Exception& e) {
        return new App::DocumentObjectExecReturn(e.what());
    }
}

App::DocumentObjectExecReturn* Revolved::tryExecuteRevolved(Part::RevolMode revolMode)
{
    if (onlyHaveRefined()) {
        return App::DocumentObject::StdReturn;
    }

    constexpr double maxDegree = 360.0;
    std::string sideType = SideType.getValueAsString();
    auto method = static_cast<RevolMethod>(Type.getValue());
    auto method2 = static_cast<RevolMethod>(Type2.getValue());

    if (method == RevolMethod::TwoAngles) {
        sideType = "Two sides";
        method = RevolMethod::Angle;
        method2 = RevolMethod::Angle;
    }
    if (method2 == RevolMethod::TwoAngles) {
        method2 = RevolMethod::Angle;
    }

    // Validate parameters
    double angleDeg = Angle.getValue();
    if (std::fabs(angleDeg) > maxDegree) {
        return new App::DocumentObjectExecReturn(
            QT_TRANSLATE_NOOP("Exception", "Angle of revolution too large")
        );
    }

    auto angle = Base::toRadians<double>(angleDeg);
    if (sideType != "Two sides" && std::fabs(angle) < Precision::Angular()
        && method == RevolMethod::Angle) {
        return new App::DocumentObjectExecReturn(
            QT_TRANSLATE_NOOP("Exception", "Angle of revolution too small")
        );
    }

    double angle2Deg = Angle2.getValue();
    if (std::fabs(angle2Deg) > maxDegree) {
        return new App::DocumentObjectExecReturn(
            QT_TRANSLATE_NOOP("Exception", "Angle of revolution too large")
        );
    }

    double angle2 = Base::toRadians(angle2Deg);

    if (sideType == "Two sides" && method == RevolMethod::Angle && method2 == RevolMethod::Angle
        && std::fabs(angle) >= Precision::Angular() && std::fabs(angle2) >= Precision::Angular()
        && std::fabs(angle + angle2) < Precision::Angular()) {
        const std::string warning = Base::Translation::translate(
            "PartDesign",
            QT_TRANSLATE_NOOP(
                "PartDesign",
                "The two revolution angles cancel each other resulting in an empty operation."
            )
        );
        Base::Console().warning("%s\n", warning.c_str());
    }

    TopoShape sketchshape = getTopoShapeVerifiedFace();
    // ops#1152: a sketch curve drawn in pieces is one edge, so one face, as Onshape's (Pad's
    // join, ops#1149), before anything below reads the profile
    if (getVerifiedObject()->isDerivedFrom<Part::Part2DObject>()) {
        sketchshape = joinProfileEdgesOnOneCurve(sketchshape);
    }

    // if the Base property has a valid shape, fuse the AddShape into it
    TopoShape base = tryGetBaseShape();

    // update Axis from ReferenceAxis
    updateAxis();

    // get revolve axis
    const Base::Vector3d v = Axis.getValue();
    if (v.IsNull()) {
        // A new Revolve waits for its axis (FreeCAD-CH ops#643), and OK commits it so, in error
        // (ops#640 H1): Onshape's words, from its red Revolve row
        return new App::DocumentObjectExecReturn(
            ReferenceAxis.getValue()
                ? QT_TRANSLATE_NOOP("Exception", "Reference axis is invalid")
                : QT_TRANSLATE_NOOP("Exception", "Select the axis to revolve around")
        );
    }

    if (sketchshape.isNull()) {
        return new App::DocumentObjectExecReturn(
            QT_TRANSLATE_NOOP("Exception", "Creating a face from sketch failed")
        );
    }

    gp_Dir dir = Base::convertTo<gp_Dir>(v);
    gp_Pnt pnt = Base::convertTo<gp_Pnt>(Base.getValue());
    positionByPrevious();
    auto invObjLoc = getInverseLocation(base);
    pnt.Transform(invObjLoc.Transformation());
    dir.Transform(invObjLoc.Transformation());
    base.move(invObjLoc);
    sketchshape.move(invObjLoc);
    if (Reversed.getValue()) {
        dir.Reverse();
    }

    // The faces chosen to revolve up to (ToFace), when set; one not set fails where it is used
    const bool twoSides = sideType == "Two sides";
    TopoShape chosenFace = makeTopoShape(false);
    TopoShape chosenFace2 = makeTopoShape(false);
    if (method == RevolMethod::ToFace && UpToFace.getValue()) {
        getUpToFaceFromLinkSub(chosenFace, UpToFace);
        chosenFace.move(invObjLoc);
    }
    if (twoSides && method2 == RevolMethod::ToFace && UpToFace2.getValue()) {
        getUpToFaceFromLinkSub(chosenFace2, UpToFace2);
        chosenFace2.move(invObjLoc);
    }
    // The sweep up to a face is split by the face (sweepUpToFace()), and OCCT raises in place the
    // tolerances of what it splits: the face's edges and vertices, the base feature's stored
    // shape's when the face is the base's. Up to a face, the revolution runs on copies of the
    // base and the chosen faces, made together, so that the tool's face parts are still the
    // base's for the fuse or cut with it (ops#347). The sweep adds curves on surfaces to the
    // profile's edges too, which are the sketch's stored shape's: the profile is copied as well
    // Up to part (ops#640 rank 21, Onshape's): the side stops at the first face of the part it
    // reaches, as Up to next does at the solid before's. The part is UpToFace's object, whole
    TopoShape partShape1 = makeTopoShape(false);
    TopoShape partShape2 = makeTopoShape(false);
    auto partShape = [&](const App::PropertyLinkSub& link) {
        App::DocumentObject* part = link.getValue();
        if (!part) {
            throw Base::ValueError(QT_TRANSLATE_NOOP("Exception", "Select the part to revolve up to"));
        }
        // A part of the studio: as it is at this owner's place, never with the features after it
        // (FreeCAD-CH ops#846, Onshape reads the part at the feature)
        bool isPart = false;
        TopoShape shape = studioPartShapeAt(this, part, isPart);
        if (isPart && shape.isNull()) {
            throw Base::ValueError(
                QT_TRANSLATE_NOOP("Exception", "Up to part: the part has no solid before this feature")
            );
        }
        if (!isPart) {
            shape = Part::Feature::getTopoShape(
                part,
                Part::ShapeOption::ResolveLink | Part::ShapeOption::Transform
            );
        }
        if (shape.isNull() || !shape.hasSubShape(TopAbs_FACE)) {
            throw Base::ValueError(
                QT_TRANSLATE_NOOP("Exception", "Up to part: the part has no faces to revolve up to")
            );
        }
        shape.move(invObjLoc);
        return shape;
    };
    const bool part1 = std::strcmp(Type.getValueAsString(), "UpToShape") == 0;
    const bool part2 = twoSides && std::strcmp(Type2.getValueAsString(), "UpToShape") == 0;
    if (part1) {
        partShape1 = partShape(UpToFace);
        method = RevolMethod::ToFirst;
    }
    if (part2) {
        partShape2 = partShape(UpToFace2);
        method2 = RevolMethod::ToFirst;
    }
    // Each side's solid to go up to the first face of: its part, or the solid before
    const TopoShape& upToBase1 = part1 ? partShape1 : base;
    const TopoShape& upToBase2 = part2 ? partShape2 : base;

    // (a part to go up to too: its stored shape, ops#640 rank 21)
    if (revolvesUpToFace(method, revolMode) || (twoSides && revolvesUpToFace(method2, revolMode))) {
        const std::vector<TopoShape> copies = Part::FilletFallback::makerInputs(
            {base, chosenFace, chosenFace2, sketchshape, partShape1, partShape2}
        );
        base = copies[0];
        chosenFace = copies[1];
        chosenFace2 = copies[2];
        sketchshape = copies[3];
        partShape1 = copies[4];
        partShape2 = copies[5];
    }

    const gp_Ax1 revolutionAxis(pnt, dir);
    const char* startType = StartType.getValueAsString();
    const double startAngle = std::strcmp(startType, "Profile plane") == 0 ? 0.0
        : std::strcmp(startType, "Offset") == 0 ? Base::toRadians(StartOffset.getValue())
                                                : getStartReferenceAngle(
                                                      sketchshape,
                                                      StartReference,
                                                      revolutionAxis,
                                                      Base::toRadians(StartOffset.getValue()),
                                                      invObjLoc
                                                  );
    sketchshape = rotateProfileToStart(sketchshape, revolutionAxis, startAngle);

    // Check distance between sketchshape and axis - to avoid failures and crashes
    TopExp_Explorer xp;
    xp.Init(sketchshape.getShape(), TopAbs_FACE);
    for (; xp.More(); xp.Next()) {
        if (checkLineCrossesFace(gp_Lin(pnt, dir), TopoDS::Face(xp.Current()))) {
            return new App::DocumentObjectExecReturn(
                QT_TRANSLATE_NOOP("Exception", "Revolve axis intersects the sketch")
            );
        }
    }
    // A vertex where the profile touches the axis inside an edge (P4): the pinch becomes a pole
    const TopoShape seatedProfile = seatAxisTouches(sketchshape, revolutionAxis);
    const bool profileTouchesAxis = !seatedProfile.getShape().IsSame(sketchshape.getShape());
    sketchshape = seatedProfile;
    // A free-form edge ending on the axis in a face taken from a solid: fresh edges (ops#640, #113)
    sketchshape = freshAxisEdges(sketchshape, revolutionAxis, splineConeLines, &profileConeLines);
    // Such a profile turned both ways from its plane is built as two sides from the plane only
    // where the base meets the profile (below). Elsewhere the one primitive is right and keeps
    // the revolved face whole, as Onshape does: two halves split it, and a reference to it kept
    // one half (kernel-6 review T1)
    const bool halvesAtProfile = profileTouchesAxis && !base.isNull() && [&]() {
        BRepExtrema_DistShapeShape distance(sketchshape.getShape(), base.getShape());
        return distance.IsDone()
            && distance.Value() <= std::max(
                   {Precision::Confusion(),
                    largestTolerance(sketchshape.getShape()),
                    largestTolerance(base.getShape())}
               );
    }();

    // Up to vertex (FreeCAD-CH ops#640 rank 21, Onshape's): the side ends where the profile
    // reaches the half-plane through the axis and the vertex, so it is the side by that angle,
    // in the side's own sense (Flip turns the other way round). Symmetric turns each half the
    // nearer way, both halves to the vertex's angle. The profile's first face's centre stands
    // for the profile. Converted here, the side is then built as by an angle
    const bool vertex1 = std::strcmp(Type.getValueAsString(), "UpToVertex") == 0;
    const bool vertex2 = twoSides && std::strcmp(Type2.getValueAsString(), "UpToVertex") == 0;
    if (vertex1 || vertex2) {
        GProp_GProps props;
        BRepGProp::SurfaceProperties(sketchshape.getSubShape(TopAbs_FACE, 1), props);
        const gp_Pnt profileCentre = props.CentreOfMass();
        auto vertexAngle = [&](const App::PropertyLinkSub& link, const gp_Dir& sense) {
            gp_Pnt target = revolveUpToVertexPoint(link);
            target.Transform(invObjLoc.Transformation());
            return angleToVertex(gp_Ax1(pnt, sense), profileCentre, target);
        };
        if (vertex1) {
            angle = vertexAngle(UpToFace, dir);
            if (sideType == "Symmetric") {
                // the total; each half the nearer way round
                angle = 2.0 * std::min(angle, 2.0 * std::numbers::pi - angle);
            }
            method = RevolMethod::Angle;
        }
        if (vertex2) {
            angle2 = vertexAngle(UpToFace2, dir.Reversed());
            method2 = RevolMethod::Angle;
        }
    }

    // Generate the revolution tool first; PartDesign applies the final base operation below.
    TopoShape result = makeTopoShape(false);

    std::vector<TopoShape> revolutions;
    auto addRevolution = [&revolutions](TopoShape&& revolution) {
        if (!revolution.isNull() && !revolution.getShape().IsNull()) {
            revolutions.emplace_back(std::move(revolution));
        }
    };

    bool fuseSideResults = false;

    // Both sides are named from the same profile edges under the feature's tag, so in V2 the
    // second side revolves a copy whose names are marked: a section with this feature's ID, CPY
    // and side 2 appended to every name. Otherwise the two sides' elements share names, told apart
    // only by the duplicate counter in the order of the final fuse (ops#240). The copy's op alone
    // doesn't mark them: V2 copies a child's names as they are. V1 keeps upstream's names.
    auto secondSideProfile = [&]() {
        TopoShape copy = sketchshape.makeElementCopy();
        if (getSelectedHistoryAlgorithm() == App::HistoryAlgorithm::V2) {
            copy.appendElementSection(getID(), Part::OpCodes::Copy, "2");
        }
        return copy;
    };
    // Side 1's start face, when the sides are built apart, is the seam at the profile, and has
    // the profile's names, as the start face of one side or of two sides built as one solid
    // has. In V2 it is marked (CPY;1), so that a reference to that face doesn't move to the
    // seam, or the other way, when an edit switches between the builds (PR 243 round 5).
    // Unlike a Pad's, no far cap is marked here (farCapIsSide2 is false): a revolution's PRJ
    // sections take the revolved shape's tag, possibly the sketch's, not this feature's ID, and
    // markStartCap's partner test requires this feature's ID. Reusing it for a revolution would
    // reject every partner; check where the tag comes from first (PR 243 follow-up F3).
    auto markSeam = [&](TopoShape side) {
        markStartCap(side, sketchshape, "1", false, true);
        return side;
    };

    if (sideType == "Two sides") {
        constexpr double fullRevolution = 2.0 * std::numbers::pi;
        const double combinedAngle = angle + angle2;
        const bool isThroughAll = revolMode == Part::RevolMode::CutFromBase
            && (method == RevolMethod::ThroughAll || method2 == RevolMethod::ThroughAll);
        const bool coversFullRevolution = method == RevolMethod::Angle
            && method2 == RevolMethod::Angle
            && std::fabs(combinedAngle) >= fullRevolution - Precision::Angular();
        // A profile touching the axis, turned both ways from its plane, is built as two sides
        // from the plane and fused (P4): turned as one primitive from one end, the profile's own
        // place lay inside the revolved face, and a base face there (the cap the profile sits
        // on) made the fuse wrong, silently (RV1 symmetric 90: V 1343.05 for 1096.34)
        const bool sidesFromPlane = halvesAtProfile && angle > Precision::Angular()
            && angle2 > Precision::Angular();

        if (isThroughAll || coversFullRevolution) {
            // Through all is direction-independent, so either side makes the other one
            // irrelevant. Likewise, cap overlapping two-angle sweeps at one full turn.
            // Smaller signed totals are handled as one exact angular interval below.
            addRevolution(generateSingleRevolutionSide(
                isThroughAll ? RevolMethod::ThroughAll : RevolMethod::Angle,
                fullRevolution,
                chosenFace,
                sketchshape.makeElementCopy(),
                base,
                pnt,
                dir,
                revolMode
            ));
        }
        else if (
            method == RevolMethod::Angle && method2 == RevolMethod::Angle
            && std::fabs(combinedAngle) >= Precision::Angular() && !sidesFromPlane
        ) {
            // Both limits are angular, so construct the exact interval between them as one
            // primitive. Besides avoiding a boolean seam for opposite-side angles, this is
            // equivalent to XOR for same-side signed angles: 50 + (-20) starts at 20 degrees
            // and sweeps 30 degrees to 50 degrees.
            generateRevolution(
                result,
                sketchshape,
                gp_Ax1(pnt, dir),
                angle,
                angle2,
                false,
                false,
                RevolMethod::TwoAngles
            );
            // Its start face, side 2's end, has the profile's names, as one side's has
            addRevolution(std::move(result));
        }
        else {
            fuseSideResults = revolvesUpToFace(method, revolMode)
                || revolvesUpToFace(method2, revolMode) || sidesFromPlane;

            // Side 1's seam is marked on each face's tool, before the tools are fused: the
            // fusion renames a start face piece that another face's tool crosses, and the mark
            // then missed it, silently (PR 259 round 1)
            addRevolution(generateSingleRevolutionSide(
                method,
                angle,
                chosenFace,
                sketchshape.makeElementCopy(),
                upToBase1,
                pnt,
                dir,
                revolMode,
                true
            ));

            gp_Dir dir2 = dir;
            dir2.Reverse();
            addRevolution(generateSingleRevolutionSide(
                method2,
                angle2,
                chosenFace2,
                secondSideProfile(),
                upToBase2,
                pnt,
                dir2,
                revolMode
            ));
        }
    }
    else if (sideType == "Symmetric") {
        const bool isThroughAll = method == RevolMethod::ThroughAll
            && revolMode == Part::RevolMode::CutFromBase;
        if (method == RevolMethod::Angle && halvesAtProfile
            && std::fabs(angle) < 2.0 * std::numbers::pi - Precision::Angular()) {
            // Two halves from the profile's plane, fused, as Two sides (P4, above)
            addRevolution(generateSingleRevolutionSide(
                method,
                angle / 2.0,
                chosenFace,
                sketchshape.makeElementCopy(),
                base,
                pnt,
                dir,
                revolMode,
                true
            ));
            gp_Dir dir2 = dir;
            dir2.Reverse();
            addRevolution(generateSingleRevolutionSide(
                method,
                angle / 2.0,
                chosenFace,
                secondSideProfile(),
                base,
                pnt,
                dir2,
                revolMode
            ));
            fuseSideResults = true;
        }
        else if (method == RevolMethod::Angle || isThroughAll) {
            generateRevolution(result, sketchshape, gp_Ax1(pnt, dir), angle, 0.0, true, false, method);
            // One solid, as Two sides by two angles
            addRevolution(std::move(result));
        }
        else {
            // Each face of the profile on its own, both sides (ops#263); the sides and faces are
            // fused, since two faces' tools may overlap.
            const std::vector<TopoShape> faces = upToProfileFaces(sketchshape);
            const std::vector<TopoShape> secondFaces = upToProfileFaces(secondSideProfile());
            fuseSideResults = revolvesUpToFace(method, revolMode) || faces.size() > 1;
            gp_Ax1 axis(pnt, dir);
            // Use the profile's actual plane. The center of its axis-aligned bounding box is not
            // necessarily on that plane for an asymmetric tilted profile; using it as the mirror
            // origin made the angles unequal and could make BRepFeat fail.
            gp_Pln sketchPlane;
            if (!sketchshape.findPlane(sketchPlane)) {
                throw Base::RuntimeError("Could not determine the sketch plane!");
            }
            gp_Ax2 mirrorPlane(sketchPlane.Location(), sketchPlane.Axis().Direction());
            gp_Dir dir2 = dir;
            dir2.Reverse();
            const bool ownNamesPerFace = faces.size() > 1
                && getSelectedHistoryAlgorithm() == App::HistoryAlgorithm::V2;
            auto perFace = [&](TopoShape tool) {
                return ownNamesPerFace ? ownNamesWhereNamed(tool, getID()) : tool;
            };
            for (std::size_t i = 0; i < faces.size(); ++i) {
                TopoShape upToFace
                    = getRevolutionUpToFace(method, chosenFace, upToBase1, faces[i], axis);
                TopoShape side = tryToRevolveToFace(upToFace, axis, faces[i].makeElementCopy());
                if (side.isNull() || side.getShape().IsNull()) {
                    continue;
                }
                addRevolution(perFace(markSeam(side.makeElementCopy())));
                TopoShape mirroredUpToFace = secondSideUpToFace(
                    upToFace,
                    upToFace.makeElementMirror(mirrorPlane),
                    sketchPlane,
                    side,
                    [&](const TopoShape& face) {
                        return tryToRevolveToFace(face, axis, faces[i].makeElementCopy());
                    }
                );
                addRevolution(perFace(
                    tryToRevolveToFace(mirroredUpToFace, gp_Ax1(pnt, dir2), secondFaces[i])
                ));
            }
        }
    }
    else {
        addRevolution(generateSingleRevolutionSide(
            method,
            angle,
            chosenFace,
            sketchshape,
            upToBase1,
            pnt,
            dir,
            revolMode
        ));
    }

    if (revolutions.empty()) {
        return new App::DocumentObjectExecReturn(
            QT_TRANSLATE_NOOP("Exception", "No revolution geometry was generated")
        );
    }
    if (revolutions.size() == 1) {
        result = revolutions.front();
    }
    else if (fuseSideResults) {
        // Up-to-face tools may overlap. Fuse them so that the preview stays continuous before
        // PartDesign applies the final base operation.
        result.makeElementFuse(revolutions, Part::OpCodes::Revolve);
    }
    else {
        result.makeElementXor(revolutions, Part::OpCodes::Revolve);
    }

    // A tool with no solid, no volume or (turned by angles) not a valid solid is refused, never
    // applied as nothing: #113's Groove cut nothing from Case Base and reported success, where
    // Onshape removes 2.681 (FreeCAD-CH ops#640; refuse loudly, decision 418)
    {
        const bool upTo = revolvesUpToFace(method, revolMode)
            || (sideType == "Two sides" && revolvesUpToFace(method2, revolMode));
        const TopoDS_Shape& tool = result.getShape();
        const bool hasSolid = !tool.IsNull() && TopExp_Explorer(tool, TopAbs_SOLID).More();
        if (!hasSolid || std::fabs(solidVolume(tool).value) <= Precision::Confusion()
            || (!upTo && !BRepCheck_Analyzer(tool).IsValid())) {
            return new App::DocumentObjectExecReturn(QT_TRANSLATE_NOOP(
                "Exception",
                "The revolution of the profile is not a valid solid: nothing was revolved"
            ));
        }
    }

    // An up-to-face tool's fuse or cut with the base gave a wrong volume where a torus's seam
    // runs (ops#293: 487.95 for 487.09)
    setResult(
        base,
        result,
        revolvesUpToFace(method, revolMode)
            || (sideType == "Two sides" && revolvesUpToFace(method2, revolMode))
    );

    // eventually disable some settings that are not valid for the current method
    updateProperties();

    return App::DocumentObject::StdReturn;
}

TopoShape Revolved::fuseWithoutTolerance(
    const TopoShape& base,
    const TopoShape& tool,
    bool checkVolume
) const
{
    Part::KernelBudget::stopIfPastDeadline("The revolution's boolean without a tolerance");
    try {
        const TopoShape result = makeShape(base, tool, true);
        if (result.isNull() || result.countSubShapes(TopAbs_SOLID) != 1
            || !BRepCheck_Analyzer(result.getShape()).IsValid()) {
            return {};
        }
        // Every face of the tool, not only those with a pole on the base: a fuse can miss where the
        // two meet with the volume of a right one (ops#739). Samples on both sides of the base's
        // boundary, or nothing was shown
        Part::KernelBudget::stopIfPastDeadline("The check of the revolution's boolean");
        DecidedSamples decided;
        if (!toolAgreesAtPoles(base.getShape(), tool.getShape(), result.getShape(), true, &decided)
            || decided.inside == 0 || decided.outside == 0) {
            return {};
        }
        // The samples see the tool's faces only; the volume, material lost from the base elsewhere.
        // The volume bounds alone pass a fuse that added nothing or the whole tool
        // Not OCCT's own common: that one may raise the tolerances of the base, which is the previous
        // feature's shape (notes/occt-input-tolerances.md)
        const TopoShape common = makeTopoShape(false).makeElementBoolean(
            Part::OpCodes::Common,
            {base, tool},
            nullptr,
            0.0,
            Part::ElementMapPolicy::Drop,
            booleanInputCheck()
        );
        if (common.isNull()) {
            return {};
        }
        auto volume = [](const TopoDS_Shape& shape) {
            return Part::MassProperties::volume(shape, true);
        };
        const double toolVolume = volume(tool.getShape());
        const double expected = volume(base.getShape()) + toolVolume - volume(common.getShape());
        // the two documents hold it to 2.3e-4 of the tool's volume, the designed models to 1.2e-4
        if (std::abs(volume(result.getShape()) - expected) > 1e-3 * std::abs(toolVolume)) {
            return {};
        }
        if (checkVolume
            && !combinedWithinTolerance(result.getShape(), base.getShape(), tool.getShape())) {
            return {};
        }
        return result;
    }
    catch (const Standard_Failure&) {
        if (Part::KernelBudget::pastDeadline() || Part::KernelBudget::stopped()) {
            throw;
        }
    }
    catch (const Base::Exception&) {
        if (Base::Sequencer().wasCanceled() || Part::KernelBudget::pastDeadline()
            || Part::KernelBudget::stopped()) {
            throw;
        }
    }
    return {};
}

TopoShape Revolved::confirmedAtConeTip(
    const TopoShape& base,
    const TopoShape& tool,
    const TopoShape& first,
    bool withoutTolerance,
    bool splineBase
)
{
    splineBase = splineBase || splineConeLines;
    Part::KernelBudget::stopIfPastDeadline("The second opinion on the revolution's boolean");
    auto volume = [](const TopoShape& shape) {
        return Part::MassProperties::volume(shape.getShape(), true);
    };
    auto sound = [](const TopoShape& shape) {
        return !shape.isNull() && Part::KernelBudget::checkValid(shape.getShape());
    };
    // the same shape with B-spline surfaces: its intersections go through OCCT's walking
    // intersector, whose misses are others than the cones'
    auto splined = [this](const TopoShape& shape) {
        TopoShape converted = makeTopoShape(false);
        converted.setShape(BRepBuilderAPI_NurbsConvert(shape.getShape()).Shape());
        return converted;
    };
    // null where OCCT throws: such a try says nothing
    auto attempt = [](auto&& build) {
        try {
            return TopoShape(build());
        }
        catch (const Standard_Failure&) {
            if (Part::KernelBudget::pastDeadline() || Part::KernelBudget::stopped()) {
                throw;
            }
        }
        catch (const Base::Exception&) {
            if (Base::Sequencer().wasCanceled() || Part::KernelBudget::pastDeadline()
                || Part::KernelBudget::stopped()) {
                throw;
            }
        }
        return TopoShape();
    };

    // Compared inside a box round the tool, since outside it the boolean changes nothing: a whole
    // part's volume is known to about 1e-6 of it, which on a base of radius 100 is more than the
    // differences looked for. Compared whole, right results were refused there, and wrong ones
    // confirmed at radius 500
    Bnd_Box around;
    BRepBndLib::Add(tool.getShape(), around);
    if (around.IsVoid()) {
        return {};
    }
    around.Enlarge(1.0);
    TopoShape box = makeTopoShape(false);
    box.setShape(BRepPrimAPI_MakeBox(around.CornerMin(), around.CornerMax()).Shape());
    auto inBox = [&](const TopoShape& shape) {
        return attempt([&]() {
            return makeTopoShape(false).makeElementBoolean(
                Part::OpCodes::Common,
                {shape, box},
                nullptr,
                0.0,
                Part::ElementMapPolicy::Drop
            );
        });
    };
    const TopoShape baseInside = inBox(base);
    if (!sound(baseInside)) {
        return {};
    }

    // The tool is what differs from the first try's; in the retry it is no cone already, so the
    // base is. Two results that share the tool's cone must not confirm each other: they agreed on
    // a wrong volume at 5 of 135 designed models
    const bool inputsValid = booleanInputsValid;
    auto witnessOn = [&](const TopoShape& part) {
        return attempt([&]() {
            return splineBase ? makeShape(splined(part), tool, withoutTolerance)
                             : makeShape(part, splined(tool), withoutTolerance);
        });
    };
    TopoShape witness = witnessOn(baseInside);
    if (!sound(witness)) {
        // OCCT can lose the cavity of a cone wholly inside the part in the box, not in the whole one
        witness = inBox(witnessOn(base));
    }
    // makeShape() reports on its inputs: the witness's are not the feature's
    booleanInputsValid = inputsValid;
    if (!sound(witness)) {
        return {};
    }
    const double witnessVolume = volume(witness);
    const double toolVolume = std::abs(volume(tool));
    const bool intersects = getBooleanOperation() == BooleanOperation::Common;
    const double baseInsideVolume = volume(baseInside);
    // of the change too, not of the tool alone: a large tool that takes off little, and missed it
    const double change = intersects ? witnessVolume : witnessVolume - baseInsideVolume;
    const double baseVolume = volume(base);
    const double close =
        std::min(5e-5 * toolVolume, 1e-2 * std::abs(change) + 1e-9 * std::abs(baseVolume))
        + Precision::Confusion();
    // and the rest of the part as close as whole volumes are known: cutting a faulty result with the
    // box can heal it (1 of 82 wrong results, off by 3e-4 of the tool, looked right inside)
    // (an Intersect leaves nothing of it)
    const double restVolume = baseVolume - baseInsideVolume;
    const double baseOutside = intersects ? 0.0 : restVolume;
    const double coarse = 1e-6 * (std::abs(baseVolume) + toolVolume) + close;
    const unsigned long baseSolids = base.countSubShapes(TopAbs_SOLID);
    const unsigned long witnessSolids = witness.countSubShapes(TopAbs_SOLID);
    // A tool that only touches the base. The box's cut of a right result can fail there, and on a
    // part more than about 250 times the tool its whole volume was not trusted: a groove that
    // removes nothing was refused from a frustum of radius 14 on. Told without a size: the result
    // has the inputs' faces whole, so has the second opinion on the whole base, and the one in the
    // box has the volume that goes with it
    auto touchesOnly = [&](const TopoShape& shape) {
        const auto whole = wholeInputs(shape.getShape(), base.getShape(), tool.getShape());
        // an Intersect leaves the tool, a cut or a fuse at least the base
        if (!whole || whole->base == intersects || (intersects && !whole->tool)) {
            return false;
        }
        const bool additive = getAddSubType() == FeatureAddSub::Type::Additive;
        const double expected = !whole->tool ? 0.0
            : intersects || additive         ? toolVolume
                                             : -toolVolume;
        const double before = intersects ? 0.0 : std::abs(baseVolume);
        // never looser than above: a large tool's missed small cut is no touch
        const double slack = 1e-6 * toolVolume + Precision::Confusion();
        // the default integration: exact on these faces, where the adaptive one is good to 1e-6
        auto exact = [](const TopoShape& of) {
            return Part::MassProperties::readoutVolume(of.getShape());
        };
        if (std::abs(change - expected)
                > std::min(slack + 1e-9 * std::abs(baseInsideVolume), close)
            || std::abs(exact(shape) - (intersects ? 0.0 : exact(base)) - expected)
                > std::min(slack, close) + 1e-12 * before) {
            return false;
        }
        Part::KernelBudget::stopIfPastDeadline("The second opinion on the whole base");
        const TopoShape other = attempt([&]() { return splined(splineBase ? base : tool); });
        if (other.isNull()) {
            return false;
        }
        const TopoShape& otherBase = splineBase ? other : base;
        const TopoShape& otherTool = splineBase ? tool : other;
        const TopoShape again = attempt([&]() {
            return makeShape(otherBase, otherTool, withoutTolerance);
        });
        booleanInputsValid = inputsValid;
        return sound(again)
            && wholeInputs(again.getShape(), otherBase.getShape(), otherTool.getShape()) == whole;
    };
    auto agrees = [&](const TopoShape& shape) {
        if (!sound(shape)) {
            return false;
        }
        // Whole volumes as close as those in the box need no box. The cut with it can fail as well: a
        // cone that only touches the wall leaves the base as it was, and its cut lost 3 % of the box.
        // Not on a part so large that its volume's error could hide a fault, and only if the base's
        // part in the box and the rest of it make up the base
        const unsigned long solids = shape.countSubShapes(TopAbs_SOLID);
        if ((solids == baseSolids || solids == witnessSolids)
            && 2e-7 * std::abs(baseVolume) <= 5e-5 * toolVolume + Precision::Confusion()
            && std::abs(volume(shape) - witnessVolume - baseOutside) <= close) {
            const TopoShape rest = attempt([&]() {
                return makeTopoShape(false).makeElementBoolean(
                    Part::OpCodes::Cut,
                    {base, box},
                    nullptr,
                    0.0,
                    Part::ElementMapPolicy::Drop
                );
            });
            // nothing left: the base lies inside the box
            if (std::abs((rest.isNull() ? 0.0 : volume(rest)) - restVolume) <= close) {
                return true;
            }
        }
        const TopoShape inside = inBox(shape);
        if (sound(inside) && inside.countSubShapes(TopAbs_SOLID) == witnessSolids) {
            const double insideVolume = volume(inside);
            if (std::abs(insideVolume - witnessVolume) <= close
                && std::abs(volume(shape) - insideVolume - baseOutside) <= coarse) {
                return true;
            }
        }
        return touchesOnly(shape);
    };
    if (agrees(first)) {
        return first;
    }
    // A fuse with the tool first: OCCT then intersects along the tool's own lines, which all pass
    // through its tip. Right far more often, but not always
    if (splineBase || getAddSubType() != FeatureAddSub::Type::Additive
        || getBooleanOperation() == BooleanOperation::Common) {
        return {};
    }
    Part::KernelBudget::stopIfPastDeadline("The revolution's boolean with the tool first");
    const TopoShape turned = attempt([&]() {
        return makeTopoShape(false).makeElementFuse(
            {tool, base},
            nullptr,
            withoutTolerance ? 0.0 : -1.0
        );
    });
    if (!agrees(turned)) {
        return {};
    }
    Base::Console().log(
        "%s: OCCT's fuse was wrong where a cone's tip meets a conical face; built with the "
        "revolution first (ops#1607)\n",
        getFullLabel().c_str()
    );
    return turned;
}

TopoShape Revolved::confirmedForStep(
    const TopoShape& base,
    const TopoShape& tool,
    const TopoShape& result,
    bool withoutTolerance
)
{
    const bool fuse = getAddSubType() == FeatureAddSub::Type::Additive
        && getBooleanOperation() != BooleanOperation::Common;
    const bool conesMeet = coneTipByConicalFace(base.getShape(), tool.getShape(), false);
    auto agreesAtPoles = [&](const TopoShape& shape) {
        return toolAgreesAtPoles(base.getShape(), tool.getShape(), shape.getShape(), fuse);
    };
    const bool agrees = agreesAtPoles(result);
    if (agrees && !conesMeet) {
        return result;
    }
    // As setResult(): the second opinion, which must agree at the poles, too. Where the point check
    // refused the step's own result, that can still be right, near a tangent contact (ops#1048, review
    // r1). A Body's revolution then compares with its tool rebuilt from the profile, which a step can't
    // do: here two second opinions must confirm it, with the tool and with the base as B-splines
    TopoShape confirmed = confirmedAtConeTip(base, tool, result, withoutTolerance);
    if (!confirmed.isNull() && !agreesAtPoles(confirmed)) {
        const bool twice = !agrees && confirmed.getShape().IsSame(result.getShape())
            && !confirmedAtConeTip(base, tool, result, withoutTolerance, /*splineBase*/ true).isNull();
        if (!twice) {
            confirmed = TopoShape();
        }
    }
    auto volume = [](const TopoShape& shape) {
        return SolidVolume {Part::MassProperties::volume(shape.getShape(), true), 0.0};
    };
    if (confirmed.isNull()
        || !volumeIsPossible(
            volume(base),
            volume(tool),
            volume(confirmed),
            getAddSubType() == FeatureAddSub::Type::Additive,
            getBooleanOperation() == BooleanOperation::Common
        )) {
        throw Base::RuntimeError(
            conesMeet ? QT_TRANSLATE_NOOP(
                            "Exception",
                            "Could not combine the revolution with the base: where a cone's tip meets a "
                            "conical face, the result could not be confirmed. Move the tip away from "
                            "the face, or well into it"
                        )
                      : QT_TRANSLATE_NOOP(
                            "Exception",
                            "Could not combine the revolution with the base: the result does not follow "
                            "the revolution where its apex meets the base"
                        )
        );
    }
    return confirmed;
}

void Revolved::setResult(const TopoShape& base, const TopoShape& revolved, bool checkVolume)
{
    if (revolved.isNull()) {
        throw Base::RuntimeError(QT_TRANSLATE_NOOP("Exception", "Could not revolve the sketch!"));
    }
    // store shape before refinement
    this->rawShape = revolved;
    TopoShape result = refineShapeIfActive(revolved);
    // set the additive shape property for later usage in e.g. pattern
    this->AddSubShape.setValue(result);

    // FreeCAD-CH ops#654 S2: a studio owner computes only its tool, which its steps apply; its own
    // shape stays empty, so nothing sees it as a part
    if (runsAsStudioOwner(this)) {
        this->rawShape = TopoShape();
        this->Shape.setValue(TopoShape());
        return;
    }

    // A Remove or an Intersect with nothing before it makes nothing, never its tool as material,
    // as an Extrude's (ops#640 rank 20, H3); FeatureAddSub::recompute fails it, "Nothing to cut".
    // No raw result: a Refine-only change recomputes fully (FeatureRefine::onlyHaveRefined)
    if (base.isNull() && getAddSubType() == FeatureAddSub::Type::Subtractive) {
        this->rawShape = TopoShape();
        this->Shape.setValue(TopoShape());
        return;
    }

    if (!base.isNull()) {
        const TopoShape tool = result;
        // A fuse may be tried once more with no fuzzy tolerance (ops#1565)
        const bool mayRetry = getAddSubType() == FeatureAddSub::Type::Additive
            && getBooleanOperation() != BooleanOperation::Common && !splineConeLines
            && !skipPointCheck;
        auto logSecond = [this](const char* what) {
            Base::Console().log(
                "%s: the fuse with the automatic tolerance %s; built with none (ops#1565)\n",
                getFullLabel().c_str(),
                what
            );
        };
        bool withoutTolerance = false;  // the result is such a second try
        // Called where the first fuse threw: the second try's result, or the same exception again
        auto secondOrThrow = [&]() {
            // Esc and the memory ceiling stop the feature, though their flags may be cleared by now
            if (!mayRetry || Base::Sequencer().wasCanceled() || Part::KernelBudget::pastDeadline()
                || Part::KernelBudget::stopped()) {
                throw;
            }
            const TopoShape second = fuseWithoutTolerance(base, tool, checkVolume);
            if (second.isNull()) {
                throw;
            }
            logSecond("failed");
            withoutTolerance = true;
            return second;
        };
        try {
            result = makeShape(base, tool);
        }
        catch (const Standard_Failure&) {
            result = secondOrThrow();  // "BRep_API: command not done"
        }
        catch (const Base::CADKernelError&) {
            result = secondOrThrow();  // "BOPAlgo_AlertBuilderFailed"
        }
        // An Intersect that shares no volume with its base leaves the base as it was, healthy,
        // with Onshape's info (hands-on R7, ops#640 H3, as an Extrude's); no raw result is kept
        if (getBooleanOperation() == BooleanOperation::Common
            && (result.isNull() || !result.hasSubShape(TopAbs_SOLID))) {
            if (auto doc = getDocument(); doc && !SiblingOf.getValue()) {
                static const std::string text = "Selected tools and targets do not intersect";
                const char* previous = doc->getWarningDescription(this);
                doc->setWarning(
                    this,
                    previous && *previous ? std::string(previous) + "\n" + text : text
                );
            }
            this->rawShape = TopoShape();
            this->Shape.setValue(base);
            return;
        }
        // A correct fuse holds at least the larger of the two and at most both; a correct cut at
        // least the base less the tool and at most the base. Checked for every revolution, not
        // only up to a face: a thread's cap revolved one way into the thread fused to nothing,
        // no solid at all, Up-to-date (rehearsal 4; ops#640). Onshape builds it.
        {
            const bool intersects = getBooleanOperation() == BooleanOperation::Common;
            auto withinBounds = [&](SolidVolume baseVolume, SolidVolume toolVolume, SolidVolume volume) {
                return volumeIsPossible(
                    baseVolume,
                    toolVolume,
                    volume,
                    getAddSubType() == FeatureAddSub::Type::Additive,
                    intersects
                );
            };
            // Refused only by the adaptive integration's volumes: the default's whole-part volume
            // can be off by more than the slack where the part has helical faces of few spans (a
            // thread's cap revolved into its wall; ops#640 replica, rb30). Slower: only where the
            // first measure refuses
            auto precise = [](const TopoShape& shape) {
                return SolidVolume {Part::MassProperties::volume(shape.getShape(), true), 0.0};
            };
            if (!withinBounds(
                    checkedVolume(base.getShape(), constructedTool),
                    checkedVolume(tool.getShape(), constructedTool),
                    checkedVolume(result.getShape(), constructedTool)
                )
                && !withinBounds(precise(base), precise(tool), precise(result))) {
                // The automatic fuzzy tolerance grows with the part: where it reaches the size of
                // the tool's own tolerances, a thread's end cap on a large ring fused to nothing,
                // and the same two shapes fuse right with none (ops#1565). Only where the first try
                // is refused, so no revolution that builds today changes; not in
                // executeRevolved()'s reruns, which compare their volume with the first try's
                TopoShape second;
                if (mayRetry) {
                    second = fuseWithoutTolerance(base, tool, checkVolume);
                }
                if (second.isNull()
                    || !withinBounds(precise(base), precise(tool), precise(second))) {
                    throw Base::RuntimeError(QT_TRANSLATE_NOOP(
                        "Exception",
                        "Could not combine the revolution with the base: the result's volume is wrong"
                    ));
                }
                logSecond("has a wrong volume");
                withoutTolerance = true;
                result = second;
            }
            // OCCT missed where the tool's cone meets the base, inside the volume bounds
            // (ops#1048): refused here; the feature retries once with revolution surfaces
            // (executeRevolved()). First the same tool once more on the base with its touched
            // faces split at their periodic surfaces' u origin (ops#1324, periodicOriginEdges()):
            // taken only if it passes the same checks
            const bool fuse = getAddSubType() == FeatureAddSub::Type::Additive && !intersects;
            bool agrees = skipPointCheck
                || toolAgreesAtPoles(base.getShape(), tool.getShape(), result.getShape(), fuse);
            if (!agrees) {
                TopoShape retried;
                if (base.countSubShapes(TopAbs_SOLID) == 1) {
                    Part::KernelBudget::stopIfPastDeadline("The retry of the revolution's boolean");
                    try {
                        TopoShape origins = makeTopoShape(false);
                        origins.setShape(periodicOriginEdges(base.getShape(), tool.getShape()));
                        TopoShape imprinted = makeTopoShape(false);
                        std::vector<std::vector<TopoShape>> modified;
                        if (origins.countSubShapes(TopAbs_EDGE) > 0) {
                            imprinted.makeElementGeneralFuse(
                                {base, origins},
                                modified,
                                FuzzyTolerance.getValue()
                            );
                        }
                        const std::vector<TopoShape> solids = imprinted.isNull()
                            ? std::vector<TopoShape>()
                            : imprinted.getSubTopoShapes(TopAbs_SOLID);
                        // an edge imprinted inside the material, not on a face, is refused
                        bool internal = false;
                        if (solids.size() == 1) {
                            for (TopExp_Explorer edges(solids.front().getShape(), TopAbs_EDGE);
                                 edges.More() && !internal;
                                 edges.Next()) {
                                internal = edges.Current().Orientation() == TopAbs_INTERNAL;
                            }
                        }
                        // one solid in and out: a groove that rightly splits the body (Allow
                        // Compound) keeps the refusal
                        if (solids.size() == 1 && !internal) {
                            TopoShape candidate = makeShape(solids.front(), tool);
                            // the checks below, which then take it, too: a candidate they would
                            // refuse leaves the refusal as it was (review r1)
                            if (!candidate.isNull() && candidate.countSubShapes(TopAbs_SOLID) == 1
                                && BRepCheck_Analyzer(candidate.getShape()).IsValid()
                                && withinBounds(precise(base), precise(tool), precise(candidate))
                                && toolAgreesAtPoles(
                                    base.getShape(),
                                    tool.getShape(),
                                    candidate.getShape(),
                                    fuse
                                )
                                && (!checkVolume
                                    || combinedWithinTolerance(
                                        candidate.getShape(),
                                        base.getShape(),
                                        tool.getShape()
                                    ))) {
                                retried = candidate;
                            }
                        }
                    }
                    catch (Standard_Failure&) {
                        // the refusal below stands
                    }
                    catch (Base::Exception&) {
                        if (Base::Sequencer().wasCanceled()) {
                            throw;
                        }
                        // the refusal below stands
                    }
                }
                if (!retried.isNull()) {
                    Base::Console().warning(
                        "%s: OCCT missed where the revolution's apex meets the base; computed "
                        "again with the base's faces split at their periodic surfaces' origin "
                        "(built)\n",
                        getFullLabel().c_str()
                    );
                    result = retried;
                    agrees = true;
                }
            }
            // Two cones, a tip of one by the wall of the other: OCCT's result can be valid, inside
            // the bounds and right at every sample, and its volume wrong (ops#1607). Kept only if a
            // result that goes through another intersector has its volume
            const bool needsWitness = !skipPointCheck
                && coneTipByConicalFace(base.getShape(), tool.getShape(), splineConeLines);
            bool unconfirmed = false;
            if (agrees && needsWitness) {
                const TopoShape confirmed = confirmedAtConeTip(base, tool, result, withoutTolerance);
                unconfirmed = confirmed.isNull()
                    || !withinBounds(precise(base), precise(tool), precise(confirmed))
                    || !toolAgreesAtPoles(
                        base.getShape(),
                        tool.getShape(),
                        confirmed.getShape(),
                        fuse
                    );
                if (unconfirmed) {
                    agrees = false;
                }
                else {
                    result = confirmed;
                }
            }
            if (!agrees) {
                const bool rebuilds = !splineConeLines
                    // the base's tip by the tool's wall: no edge to rebuild (executeRevolved())
                    && !(unconfirmed && !profileConeLines);
                if (rebuilds) {
                    refusedVolume = precise(result).value;
                    refusedBaseVolume = precise(base).value;
                    // near a cone's tip the retry's 1e-3 is too wide to keep the first result by:
                    // there the second opinion must have its volume, too (a tool that only touches)
                    refusedValid = (!needsWitness
                                    || (!unconfirmed
                                        && confirmedAtConeTip(base, tool, result, withoutTolerance)
                                               .getShape()
                                               .IsSame(result.getShape())))
                        && BRepCheck_Analyzer(result.getShape()).IsValid();
                    refusedSolids = result.countSubShapes(TopAbs_SOLID);
                }
                // last: an abort above must not start the rebuild
                pointCheckRefused = rebuilds;
                if (unconfirmed) {
                    throw Base::RuntimeError(QT_TRANSLATE_NOOP(
                        "Exception",
                        "Could not combine the revolution with the base: where a cone's tip meets a "
                        "conical face, the result could not be confirmed. Move the tip away from "
                        "the face, or well into it"
                    ));
                }
                throw Base::RuntimeError(QT_TRANSLATE_NOOP(
                    "Exception",
                    "Could not combine the revolution with the base: the result does not follow "
                    "the revolution where its apex meets the base"
                ));
            }
            // the retry's B-spline tool can leave sliver faces where the first tool's result
            // was right but refused (review r1): its volume decides between the two
            // (executeRevolved()), and an invalid retried result is refused
            if (splineConeLines) {
                retriedVolume = precise(result).value;
                retriedSolids = result.countSubShapes(TopAbs_SOLID);
            }
            // the kept first result, computed again with the check off, is the one refused
            if (skipPointCheck
                && std::abs(precise(result).value - refusedVolume) > keptTolerance()) {
                throw Base::RuntimeError(QT_TRANSLATE_NOOP(
                    "Exception",
                    "Could not combine the revolution with the base: the result does not follow "
                    "the revolution where its apex meets the base"
                ));
            }
            if (splineConeLines && !BRepCheck_Analyzer(result.getShape()).IsValid()) {
                throw Base::RuntimeError(QT_TRANSLATE_NOOP(
                    "Exception",
                    "Could not combine the revolution with the base: rebuilt with revolution "
                    "surfaces at its apex, the result is not a valid solid"
                ));
            }
            if (checkVolume
                && !combinedWithinTolerance(result.getShape(), base.getShape(), tool.getShape())) {
                throw Base::RuntimeError(QT_TRANSLATE_NOOP(
                    "Exception",
                    "Could not combine the revolution with the base: the result's edges don't meet "
                    "within the precision of the base and the revolution"
                ));
            }
        }
        // store shape before refinement
        this->rawShape = result;
        result = refineShapeIfActive(result);
    }
    if (!isSingleSolidRuleSatisfied(result.getShape())) {
        throw Base::RuntimeError(QT_TRANSLATE_NOOP(
            "Exception",
            "Result has multiple solids: enable 'Allow Compound' in the active body."
        ));
    }
    result = getSolid(result);
    this->Shape.setValue(result);
}

// The tool up to a face is the sweep up to it (sweepUpToFace()), certified to be what first contact
// gives (certifyFirstContact()). Where the certificate refuses because first contact jumps inside the
// profile, the tool is built cell by cell between walls along the jumps (constructFirstContact(),
// ops#293 D2); where that fails too, the revolution fails, naming where first contact jumps: never a
// wrong solid without an error. Not BRepFeat's tool: up to a face it kept a piece
// past a second crossing, swept 357 degrees, cut by an extended surface, or lost the base's thin
// ribs (notes\revolution-upto-first-contact.md, sections 4 and 9). Up to planar and cylindrical
// faces of the base, Revolution and Groove, One side and Reversed, the sweep's fuse and cut with
// the base gave BRepFeat's volumes exactly, and valid solids (ops#293 round 5, the coincident-face
// probe).
TopoShape Revolved::tryToRevolveToFace(
    const TopoShape& upToFace,
    const gp_Ax1& axis,
    const TopoShape& sketchshape
) const
{
    // The callers pass one face at a time (upToProfileFaces, ops#263)
    if (sketchshape.countSubShapes(TopAbs_FACE) > 1) {
        throw Base::RuntimeError(
            "Revolution: Internal error: several profile faces passed to tryToRevolveToFace()"
        );
    }
    if (upToFace.isNull() || upToFace.getShape().ShapeType() != TopAbs_FACE) {
        throw Base::RuntimeError("Could not revolve the sketch!");
    }
    const TopoDS_Face reachable = reachableUpToFace(upToFace, sketchshape, axis);
    const double tolerance = profileCheckTolerance(sketchshape.getShape(), reachable);
    if (cutsThroughProfile(
            sketchshape,
            reachable,
            cutThroughTolerance(sketchshape.getShape(), reachable)
        )) {
        throw Base::RuntimeError(QT_TRANSLATE_NOOP(
            "Exception",
            "The up-to face cuts through the profile, so part of the profile can't revolve "
            "up to it"
        ));
    }
    if (returnsToProfile(sketchshape, axis)) {
        throw Base::RuntimeError(QT_TRANSLATE_NOOP(
            "Exception",
            "Could not revolve up to the face: the profile's circles about the axis come back to "
            "the profile's plane inside the profile, so its turn overlaps itself"
        ));
    }
    switch (profileReach(sketchshape, reachable, axis, tolerance)) {
        case ProfileReach::MeetsFace:
            break;
        case ProfileReach::MissesFace:
            throw Base::RuntimeError(QT_TRANSLATE_NOOP(
                "Exception",
                "Part of the profile never meets the up-to face as it revolves about the axis"
            ));
        case ProfileReach::CrossesGapFirst:
            throw Base::RuntimeError(QT_TRANSLATE_NOOP(
                "Exception",
                "Part of the profile passes through a gap in the up-to face before it meets "
                "the face as it revolves about the axis"
            ));
        case ProfileReach::PassesEdgeFirst:
            throw Base::RuntimeError(QT_TRANSLATE_NOOP(
                "Exception",
                "Part of the profile passes the edge of the up-to face before it meets the "
                "face as it revolves about the axis, while the rest of it stops at the face"
            ));
    }
    // The boolean of the sweep with the face is tried again with both turned about the axis, which
    // changes neither the sweep nor where it meets the face, only the coordinates the boolean works
    // in. Where a profile edge lies on the face and leaves it tangentially, the same sweep came out
    // with an edge of tolerance 0.54 in the sketch's frame and 1.5e-4 in the body's (ops#338); a
    // turn of 1 or 2 radians gave 8e-5 to 1.5e-4 in every case. Each try faces the same checks.
    //
    // Where the certificate refuses because first contact jumps inside the profile, the solid is
    // built between walls along the jumps instead (constructFirstContact(), ops#293 D2), and only
    // there: every sweep the certificate accepts stays the tool (decision 90, D2a). The same three
    // frames are tried on a boolean failure (a throw, an invalid solid, a tolerance that doesn't
    // hold); the construction's own refusal, after its walls were pushed farther, refuses at once.
    // Either way the refusal names the jump. The construction is named from the profile and the
    // face, its walls from the face's elements (section 15.17).
    const auto constructToFirstContact = [&](const TopoShape& upTo, const JumpRefused& jump) {
        for (const double turn : {0.0, 1.0, 2.0}) {
            gp_Trsf rotation;
            rotation.SetRotation(axis, turn);
            const TopLoc_Location there(rotation);
            const TopoShape profile = sketchshape.moved(there);
            const TopoShape face = upTo.moved(there);
            TopoShape solid;
            try {
                solid = constructFirstContact(makeTopoShape(), face, profile, axis, tolerance).named;
            }
            catch (const Standard_Failure&) {
                continue;
            }
            catch (const Base::Exception& refusal) {
                throw JumpRefused(std::string(jump.what()) + ". " + refusal.what());
            }
            if (!solid.isValid()
                || !toleranceHolds(solid.getShape(), {profile.getShape(), face.getShape()})) {
                continue;
            }
            constructedTool = true;
            return solid.moved(there.Inverted());
        }
        throw jump;
    };
    const auto sweepToFirstContact = [&](const TopoShape& upTo) {
        bool built = false;
        for (const double turn : {0.0, 1.0, 2.0}) {
            gp_Trsf rotation;
            rotation.SetRotation(axis, turn);
            const TopLoc_Location there(rotation);
            const TopoShape profile = sketchshape.moved(there);
            const TopoDS_Face face = TopoDS::Face(upTo.getShape().Moved(there));
            TopTools_IndexedMapOfShape faceParts;
            TopoShape sweep;
            try {
                sweep = sweepUpToFace(makeTopoShape(), profile, face, axis, tolerance, faceParts);
            }
            catch (const Standard_Failure&) {
                continue;
            }
            built = true;
            if (!sweep.isValid()
                || !toleranceHolds(sweep.getShape(), {profile.getShape(), face})) {
                continue;
            }
            try {
                certifyFirstContact(
                    sweep.getShape(),
                    faceParts,
                    face,
                    profile.getShape(),
                    axis,
                    tolerance
                );
            }
            catch (const JumpRefused& jump) {
                return constructToFirstContact(upTo, jump);
            }
            return sweep.moved(there.Inverted());
        }
        if (!built) {
            throw Base::RuntimeError(
                QT_TRANSLATE_NOOP("Exception", "Could not revolve up to the face")
            );
        }
        throw Base::RuntimeError(QT_TRANSLATE_NOOP(
            "Exception",
            "Could not revolve up to the face: the result's edges don't meet within the precision "
            "of the profile and the face"
        ));
    };
    // The sweep is split by the face as it is, so that its face parts are the base's. When the
    // face's seams are looser than their curves need (withExactSeams()), the split is made again
    // with the seams exact, and the two sweeps must agree. A seam merged with a sweep face it runs
    // nearly along passes the certificate, which takes a seam for no boundary (ops#293, q4: 39.04
    // instead of 13.35, or 0.036 short). Split by the exact copy alone, the tool's face parts no
    // longer matched the base's face, and the fuse with the base gave the base's volume alone.
    // The up-to face keeps its names where it is the face checked (a bounded face), for the walls'
    // names when the sweep is constructed where first contact jumps
    TopoShape sweep = sweepToFirstContact(
        reachable.IsSame(upToFace.getShape()) ? upToFace : TopoShape(reachable)
    );
    const TopoDS_Face exactSeams = withExactSeams(reachable);
    if (!exactSeams.IsNull()) {
        bool agree = false;
        try {
            const TopoShape exactSweep = sweepToFirstContact(TopoShape(exactSeams));
            const auto [volume, error] = checkedVolume(sweep.getShape(), constructedTool);
            const auto [exactVolume, exactError] =
                checkedVolume(exactSweep.getShape(), constructedTool);
            agree = std::fabs(volume - exactVolume)
                <= 1e-6 * (volume + exactVolume) + error + exactError + Precision::Confusion();
        }
        catch (const Base::Exception&) {
        }
        catch (const Standard_Failure&) {
        }
        if (!agree) {
            throw Base::RuntimeError(QT_TRANSLATE_NOOP(
                "Exception",
                "Could not revolve up to the face: the result's edges don't meet within the "
                "precision of the profile and the face"
            ));
        }
    }
    return sweep;
}

TopoShape Revolved::generateSingleRevolutionSide(
    RevolMethod method,
    double angle,
    const TopoShape& chosenFace,
    const TopoShape& sketchshape,
    const TopoShape& base,
    const gp_Pnt& pnt,
    const gp_Dir& dir,
    Part::RevolMode revolMode,
    bool markSeam
)
{
    TopoShape revolution = makeTopoShape();
    const bool isThroughAll = method == RevolMethod::ThroughAll
        && revolMode == Part::RevolMode::CutFromBase;

    if (method == RevolMethod::Angle || isThroughAll) {
        if (method == RevolMethod::Angle && std::fabs(angle) < Precision::Angular()) {
            return revolution;
        }
        generateRevolution(revolution, sketchshape, gp_Ax1(pnt, dir), angle, 0.0, false, false, method);
        if (markSeam) {
            markStartCap(revolution, sketchshape, "1");
        }
    }
    else if (
        method == RevolMethod::ToFirst
        || (method == RevolMethod::ToLast && revolMode == Part::RevolMode::FuseWithBase)
        || method == RevolMethod::ToFace
    ) {
        gp_Ax1 axis(pnt, dir);
        // Each face of the profile up to its own face (its own first or last one), fused (ops#263)
        const std::vector<TopoShape> faces = upToProfileFaces(sketchshape);
        // The own-names pass reads V2's sections only (PR 259 round 1)
        const bool ownNamesPerFace = faces.size() > 1
            && getSelectedHistoryAlgorithm() == App::HistoryAlgorithm::V2;
        std::vector<TopoShape> tools;
        for (const TopoShape& face : faces) {
            TopoShape upToFace = getRevolutionUpToFace(method, chosenFace, base, face, axis);
            TopoShape tool = tryToRevolveToFace(upToFace, axis, face);
            if (tool.isNull() || tool.getShape().IsNull()) {
                continue;
            }
            // Side 1's seam before the own-names pass, as Symmetric's
            if (markSeam) {
                markStartCap(tool, sketchshape, "1");
            }
            tools.push_back(ownNamesPerFace ? ownNamesWhereNamed(tool, getID()) : tool);
        }
        if (tools.size() == 1) {
            revolution = tools.front();
        }
        else if (tools.size() > 1) {
            revolution.makeElementFuse(tools, Part::OpCodes::Revolve);
        }
    }
    else {
        throw Base::RuntimeError(
            "ProfileBased: Internal error: Unknown method for generateSingleRevolutionSide()"
        );
    }

    return revolution;
}

TopoShape Revolved::getRevolutionUpToFace(
    RevolMethod method,
    const TopoShape& chosenFace,
    const TopoShape& base,
    const TopoShape& sketchshape,
    const gp_Ax1& axis
) const
{
    TopoShape upToFace;
    if (method == RevolMethod::ToFace) {
        if (chosenFace.isNull()) {
            throw Base::ValueError("SketchBased: No face selected");
        }
        upToFace = chosenFace;
    }
    else {
        getUpToFace(
            upToFace,
            base,
            sketchshape,
            method == RevolMethod::ToFirst ? "UpToFirst" : "UpToLast",
            axis
        );
    }
    return upToFace;
}

TopoShape Revolved::tryGetBaseShape() const
{
    TopoShape base = makeTopoShape(false);
    try {
        base = getBaseTopoShape();
    }
    catch (const Base::Exception&) {
        // fall back to support (for legacy features)
    }

    return base;
}

bool Revolved::suggestReversed()
{
    try {
        updateAxis();
    }
    catch (const Base::Exception&) {
        return false;
    }

    double angle = ProfileBased::getReversedAngle(Base.getValue(), Axis.getValue());
    return suggestReversedAngle(angle);
}

std::optional<bool> Revolved::suggestedReversed()
{
    // without an axis, getAxis leaves a null direction, and the angle reads 0: no suggestion
    if (!ReferenceAxis.getValue()) {
        return std::nullopt;
    }
    try {
        updateAxis();
    }
    catch (const Base::Exception&) {
        return std::nullopt;
    }

    bool computed = false;
    double angle = ProfileBased::getReversedAngle(Base.getValue(), Axis.getValue(), &computed);
    // an angle of 0 (the profile's centre on the axis, or the axis along its normal) suggests
    // neither way
    if (!computed || std::fabs(angle) < Precision::Confusion()) {
        return std::nullopt;
    }
    return suggestReversedAngle(angle);
}

double Revolved::getStartOffset() const
{
    const char* startType = StartType.getValueAsString();
    if (std::strcmp(startType, "Profile plane") == 0) {
        return 0.0;
    }
    if (std::strcmp(startType, "Offset") == 0) {
        return StartOffset.getValue();
    }

    const Base::Vector3d axisBase = Base.getValue();
    const Base::Vector3d axisDirection = Axis.getValue();
    gp_Ax1 axis(Base::convertTo<gp_Pnt>(axisBase), Base::convertTo<gp_Dir>(axisDirection));
    if (Reversed.getValue()) {
        axis.Reverse();
    }

    TopLoc_Location identity;
    return Base::toDegrees(getStartReferenceAngle(
        getTopoShapeVerifiedFace(),
        StartReference,
        axis,
        Base::toRadians(StartOffset.getValue()),
        identity
    ));
}

double Revolved::getStartReferenceAngle(
    const TopoShape& profileShape,
    const App::PropertyLinkSub& reference,
    const gp_Ax1& axis,
    double offset,
    const TopLoc_Location& invObjLoc
) const
{
    if (!reference.getValue()) {
        return 0.0;
    }

    TopoShape referenceShape;
    const auto& subValues = reference.getSubValues();
    if (reference.getValue()->isDerivedFrom<Part::Part2DObject>()) {
        if (!subValues.empty()) {
            const Part::ShapeOptions options = Part::ShapeOption::NeedSubElement
                | Part::ShapeOption::ResolveLink | Part::ShapeOption::Transform;
            referenceShape = Part::Feature::getTopoShape(
                reference.getValue(),
                options,
                subValues.front().c_str()
            );
        }
        if (!referenceShape.hasSubShape(TopAbs_FACE)) {
            referenceShape = getTopoShapeVerifiedFace(false, false, reference.getValue(), subValues);
        }
    }
    else {
        getUpToFaceFromLinkSub(referenceShape, reference);
    }
    referenceShape.move(invObjLoc);

    if (const auto angle = getPlanarStartReferenceAngle(profileShape, referenceShape, axis)) {
        return *angle + offset;
    }

    gp_Pnt orbitCenter;
    gp_Vec radial;
    if (!getProfileOrbit(profileShape, axis, orbitCenter, radial)) {
        throw Base::ValueError("Revolved: Cannot determine the profile path around the axis");
    }

    const auto faces = Part::findAllFacesCutBy(referenceShape, profileShape, axis);
    if (faces.empty()) {
        throw Base::ValueError("Revolved: Start reference does not intersect the profile path");
    }

    const auto nearest = std::ranges::min_element(faces, {}, &Part::cutTopoShapeFaces::distsq);
    return nearest->distsq / radial.Magnitude() + offset;
}

TopoShape Revolved::rotateProfileToStart(const TopoShape& profileShape, const gp_Ax1& axis, double angle)
{
    if (std::fabs(angle) < Precision::Angular()) {
        return profileShape;
    }

    TopoShape result = profileShape.makeElementCopy();
    gp_Trsf transform;
    transform.SetRotation(axis, angle);
    result.move(transform);
    return result;
}

void Revolved::updateAxis()
{
    App::DocumentObject* pcReferenceAxis = ReferenceAxis.getValue();
    const std::vector<std::string>& subReferenceAxis = ReferenceAxis.getSubValues();
    Base::Vector3d base;
    Base::Vector3d dir;
    getAxis(pcReferenceAxis, subReferenceAxis, base, dir, ForbiddenAxis::NotParallelWithNormal);

    Base.setValue(base);
    Axis.setValue(dir);
}

void Revolved::generateRevolution(
    TopoShape& revol,
    const TopoShape& sketchshape,
    const gp_Ax1& axis,
    double angle,
    double angle2,
    bool midplane,
    bool reversed,
    RevolMethod method
)
{
    if (method == RevolMethod::Angle || method == RevolMethod::TwoAngles
        || method == RevolMethod::ThroughAll) {
        double angleTotal = angle;
        double angleOffset = 0.;

        if (method == RevolMethod::TwoAngles) {
            // Rotate the face by `angle2`/`angle` to get "second" angle
            angleTotal += angle2;
            angleOffset = angle2 * -1.0;
        }
        else if (method == RevolMethod::ThroughAll) {
            angleTotal = 2 * std::numbers::pi;
        }
        else if (midplane) {
            // Rotate the face by half the angle to get Revolution symmetric to sketch plane
            angleOffset = -angle / 2;
        }

        if (std::fabs(angleTotal) < Precision::Angular()) {
            throw Base::ValueError("Cannot create a revolution with zero angle.");
        }

        gp_Ax1 revolAx(axis);
        if (reversed) {
            revolAx.Reverse();
        }

        TopoShape from = sketchshape;
        if (method == RevolMethod::TwoAngles || midplane) {
            gp_Trsf mov;
            mov.SetRotation(revolAx, angleOffset);
            TopLoc_Location loc(mov);
            from.move(loc);
        }

        // revolve the face to a solid
        // BRepPrimAPI is the only option that allows use of this shape for patterns.
        // See https://forum.freecad.org/viewtopic.php?f=8&t=70185&p=611673#p611673.
        revol = from;
        revol = revol.makeElementRevolve(revolAx, angleTotal);
        revol.Tag = -getID();
    }
    else {
        throw Base::RuntimeError(
            "ProfileBased: Internal error: Unknown method for generateRevolution()"
        );
    }
}

void Revolved::updateProperties()
{
    const std::string sideType = SideType.getValueAsString();
    const std::string method = Type.getValueAsString();
    const std::string method2 = Type2.getValueAsString();

    // UpToFace holds the face, the vertex or the part (ops#640 rank 21)
    auto upToFaceRead = [](const std::string& type) {
        return type == "UpToFace" || type == "UpToVertex" || type == "UpToShape";
    };
    bool isAngleEnabled = method == "Angle";
    bool isUpToFaceEnabled = upToFaceRead(method);
    bool isType2Enabled = sideType == "Two sides";
    bool isAngle2Enabled = isType2Enabled && (method2 == "Angle" || isLegacyTwoAngles(method2));
    bool isUpToFace2Enabled = isType2Enabled && upToFaceRead(method2);

    if (isLegacyTwoAngles(method)) {
        isAngleEnabled = true;
        isType2Enabled = true;
        isAngle2Enabled = true;
    }

    const bool isSymmetricAngleLike = sideType == "Symmetric"
        && (method == "Angle" || method == "ThroughAll");

    Angle.setReadOnly(!isAngleEnabled);
    Type2.setReadOnly(!isType2Enabled);
    Angle2.setReadOnly(!isAngle2Enabled);
    Midplane.setReadOnly(true);
    Reversed.setReadOnly(isSymmetricAngleLike);
    UpToFace.setReadOnly(!isUpToFaceEnabled);
    UpToFace2.setReadOnly(!isUpToFace2Enabled);

    const bool isStartOffsetEnabled = std::strcmp(StartType.getValueAsString(), "Profile plane") != 0;
    StartOffset.setReadOnly(!isStartOffsetEnabled);
    StartReference.setReadOnly(std::strcmp(StartType.getValueAsString(), "Reference") != 0);
}

void Revolved::onDocumentRestored()
{
    Base::StateLocker migrating(migratingDeprecatedProperties);

    if (isLegacyTwoAngles(Type.getValueAsString())) {
        Type.setValue("Angle");
        Type2.setValue("Angle");
        SideType.setValue("Two sides");
    }
    else {
        if (isLegacyTwoAngles(Type2.getValueAsString())) {
            Type2.setValue("Angle");
        }
        if (Midplane.getValue()) {
            Midplane.setValue(false);
            SideType.setValue("Symmetric");
        }
    }

    ProfileBased::onDocumentRestored();
}

}  // namespace PartDesign
