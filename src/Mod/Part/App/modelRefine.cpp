// SPDX-License-Identifier: LGPL-2.1-or-later

/***************************************************************************
 *   Copyright (c) 2011 Thomas Anderson <blobfish[at]gmx.com>              *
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
#include <atomic>
#include <cmath>
#include <cstdlib>
#include <memory>
#include <string>
#include <type_traits>
#include <utility>
#include <optional>
#include <vector>
#include <numbers>
#include <iterator>
#include <Bnd_Box.hxx>
#include <BRep_Builder.hxx>
#include <BRep_PointRepresentation.hxx>
#include <BRep_TEdge.hxx>
#include <BRep_TVertex.hxx>
#include <BRep_Tool.hxx>
#include <BRepAdaptor_Curve.hxx>
#include <BRepAdaptor_Surface.hxx>
#include <BRepBndLib.hxx>
#include <BRepLib.hxx>
#include <BRepLib_CheckCurveOnSurface.hxx>
#include <BRepLib_FuseEdges.hxx>
#include <BRepLib_MakeWire.hxx>
#include <BRepTools.hxx>
#include <BSplCLib.hxx>
#include <ElCLib.hxx>
#include <BRepBuilderAPI_MakeFace.hxx>
#include <BRepBuilderAPI_MakeSolid.hxx>
#include <BOPTools_AlgoTools.hxx>
#include <BRepBuilderAPI_Sewing.hxx>
#include <BRepCheck_Analyzer.hxx>
#include <BRepClass_FaceClassifier.hxx>
#include <BRepGProp.hxx>
#include <GCPnts_AbscissaPoint.hxx>
#include <gp_Pnt2d.hxx>
#include <gp_Vec2d.hxx>
#include <Geom2d_BSplineCurve.hxx>
#include <Geom2d_Curve.hxx>
#include <Geom2d_TrimmedCurve.hxx>
#include <Geom2dConvert_CompCurveToBSplineCurve.hxx>
#include <Geom_BSplineCurve.hxx>
#include <Geom_BSplineSurface.hxx>
#include <Geom_BezierCurve.hxx>
#include <Geom_Circle.hxx>
#include <Geom_Conic.hxx>
#include <Geom_ConicalSurface.hxx>
#include <Geom_Curve.hxx>
#include <Geom_CylindricalSurface.hxx>
#include <Geom_Ellipse.hxx>
#include <Geom_ElementarySurface.hxx>
#include <Geom_Line.hxx>
#include <Geom_Plane.hxx>
#include <Geom_RectangularTrimmedSurface.hxx>
#include <Geom_SurfaceOfRevolution.hxx>
#include <Geom_SphericalSurface.hxx>
#include <Geom_SurfaceOfLinearExtrusion.hxx>
#include <Geom_Surface.hxx>
#include <Geom_ToroidalSurface.hxx>
#include <Geom_TrimmedCurve.hxx>
#include <GeomAdaptor_Surface.hxx>
#include <GeomAPI_ProjectPointOnSurf.hxx>
#include <GeomProjLib.hxx>
#include <gp_Ax3.hxx>
#include <gp_Circ.hxx>
#include <gp_Cone.hxx>
#include <gp_Cylinder.hxx>
#include <gp_Pln.hxx>
#include <gp_Pnt.hxx>
#include <gp_Vec.hxx>
#include <gp_Torus.hxx>
#include <GProp_GProps.hxx>
#include <Precision.hxx>
#include <ShapeAnalysis_Curve.hxx>
#include <ShapeAnalysis_Shell.hxx>
#include <ShapeAnalysis_Surface.hxx>
#include <ShapeBuild_ReShape.hxx>
#include <ShapeFix_Face.hxx>
#include <ShapeFix_Wire.hxx>
#include <Standard_Version.hxx>
#include <NCollection_DataMap.hxx>
#include <TColgp_Array2OfPnt.hxx>
#include <TColgp_SequenceOfPnt.hxx>
#include <TColStd_Array1OfReal.hxx>
#include <TColStd_Array2OfReal.hxx>
#include <TopoDS.hxx>
#include <TopoDS_Vertex.hxx>
#include <TopoDS_Compound.hxx>
#include <TopoDS_Iterator.hxx>
#include <TopoDS_Shape.hxx>
#include <TopExp.hxx>
#include <BRepTools_WireExplorer.hxx>
#include <TopExp_Explorer.hxx>
#include <TopTools_ListOfShape.hxx>
#include <TopTools_IndexedMapOfShape.hxx>
#include <TopTools_IndexedDataMapOfShapeListOfShape.hxx>
#include <TopTools_DataMapOfShapeShape.hxx>
#include <TopTools_DataMapOfIntegerListOfShape.hxx>
#include <TopTools_DataMapOfIntegerShape.hxx>
#include <TopTools_MapOfShape.hxx>
#include <TopTools_ShapeMapHasher.hxx>

#include <Base/Console.h>
#include <App/ElementNamingUtils.h>

#include "MassProperties.h"
#include "modelRefine.h"
#include "KernelBudget.h"
#include "StepTimes.h"


using namespace ModelRefine;


void ModelRefine::getFaceEdges(const TopoDS_Face& face, EdgeVectorType& edges)
{
    TopExp_Explorer it;
    for (it.Init(face, TopAbs_EDGE); it.More(); it.Next()) {
        edges.push_back(TopoDS::Edge(it.Current()));
    }
}

void ModelRefine::boundaryEdges(
    const FaceVectorType& faces,
    EdgeVectorType& edgesOut,
    bool skipInternal
)
{
    // this finds all the boundary edges. Maybe more than one boundary.
    std::list<TopoDS_Edge> edges;
    FaceVectorType::const_iterator faceIt;
    for (faceIt = faces.begin(); faceIt != faces.end(); ++faceIt) {
        EdgeVectorType faceEdges;
        EdgeVectorType::iterator faceEdgesIt;
        getFaceEdges(*faceIt, faceEdges);
        for (faceEdgesIt = faceEdges.begin(); faceEdgesIt != faceEdges.end(); ++faceEdgesIt) {
            // An INTERNAL or EXTERNAL occurrence (its orientation cumulated with its wire's, as the
            // explorer gives it) bounds no region of its face. It is left out before the pairing,
            // so that it never cancels a real occurrence of the same edge (ops#1303 U-a2).
            if (skipInternal) {
                const TopAbs_Orientation orientation = faceEdgesIt->Orientation();
                if (orientation == TopAbs_INTERNAL || orientation == TopAbs_EXTERNAL) {
                    continue;
                }
            }
            bool foundSignal(false);
            std::list<TopoDS_Edge>::iterator edgesIt;
            for (edgesIt = edges.begin(); edgesIt != edges.end(); ++edgesIt) {
                if ((*edgesIt).IsSame(*faceEdgesIt)) {
                    edgesIt = edges.erase(edgesIt);
                    foundSignal = true;
                    break;
                }
            }
            if (!foundSignal) {
                edges.push_back(*faceEdgesIt);
            }
        }
    }

    edgesOut.reserve(edges.size());
    std::copy(edges.begin(), edges.end(), back_inserter(edgesOut));
}

TopoDS_Shell ModelRefine::removeFaces(const TopoDS_Shell& shell, const FaceVectorType& faces)
{
    ShapeBuild_ReShape rebuilder;
    FaceVectorType::const_iterator it;
    for (it = faces.begin(); it != faces.end(); ++it) {
        rebuilder.Remove(*it);
    }
    return TopoDS::Shell(rebuilder.Apply(shell));
}

namespace ModelRefine
{
class WireSort
{
public:
    bool operator()(const TopoDS_Wire& wire1, const TopoDS_Wire& wire2)
    {
        Bnd_Box box1, box2;
        BRepBndLib::Add(wire1, box1);
        BRepBndLib::Add(wire2, box2);
        // Note: This works because we can be sure that the wires do not intersect
        return box2.SquareExtent() < box1.SquareExtent();
    }
};
}  // namespace ModelRefine

////////////////////////////////////////////////////////////////////////////////////////////

void FaceTypeSplitter::addShell(const TopoDS_Shell& shellIn)
{
    shell = shellIn;
}

void FaceTypeSplitter::registerType(const GeomAbs_SurfaceType& type)
{
    typeMap.insert(SplitMapType::value_type(type, FaceVectorType()));
}

bool FaceTypeSplitter::hasType(const GeomAbs_SurfaceType& type) const
{
    return typeMap.find(type) != typeMap.end();
}

void FaceTypeSplitter::split()
{
    TopExp_Explorer shellIt;
    for (shellIt.Init(shell, TopAbs_FACE); shellIt.More(); shellIt.Next()) {
        TopoDS_Face tempFace(TopoDS::Face(shellIt.Current()));
        GeomAbs_SurfaceType currentType = FaceTypedBase::getFaceType(tempFace);
        SplitMapType::iterator mapIt = typeMap.find(currentType);
        if (mapIt == typeMap.end()) {
            continue;
        }
        (*mapIt).second.push_back(tempFace);
    }
}

const FaceVectorType& FaceTypeSplitter::getTypedFaceVector(const GeomAbs_SurfaceType& type) const
{
    if (this->hasType(type)) {
        return (*(typeMap.find(type))).second;
    }
    // error here.
    static FaceVectorType error;
    return error;
}

/////////////////////////////////////////////////////////////////////////////////////////////////////////

FaceAdjacencySplitter::FaceAdjacencySplitter(const TopoDS_Shell& shell)
{
    TopExp_Explorer shellIt;
    for (shellIt.Init(shell, TopAbs_FACE); shellIt.More(); shellIt.Next()) {
        TopTools_ListOfShape shapeList;
        TopExp_Explorer it;
        for (it.Init(shellIt.Current(), TopAbs_EDGE); it.More(); it.Next()) {
            shapeList.Append(it.Current());
        }
        faceToEdgeMap.Add(shellIt.Current(), shapeList);
    }
    TopExp::MapShapesAndAncestors(shell, TopAbs_EDGE, TopAbs_FACE, edgeToFaceMap);
}


void FaceAdjacencySplitter::split(const FaceVectorType& facesIn)
{
    facesInMap.Clear();
    processedMap.Clear();
    adjacencyArray.clear();

    FaceVectorType::const_iterator it;
    for (it = facesIn.begin(); it != facesIn.end(); ++it) {
        facesInMap.Add(*it);
    }
    // the reserve call guarantees the vector will never get "pushed back" in the
    // recursiveFind calls, thus invalidating the iterators. We can be sure of this as any one
    // matched set can't be bigger than the set passed in. if we have seg faults, we will
    // want to turn this tempFaces vector back into a std::list ensuring valid iterators
    // at the expense of std::find speed.
    FaceVectorType tempFaces;
    tempFaces.reserve(facesIn.size() + 1);

    for (it = facesIn.begin(); it != facesIn.end(); ++it) {
        // skip already processed shapes.
        if (processedMap.Contains(*it)) {
            continue;
        }

        tempFaces.clear();
        processedMap.Add(*it);
        recursiveFind(*it, tempFaces);
        if (tempFaces.size() > 1) {
            adjacencyArray.push_back(tempFaces);
        }
    }
}

void FaceAdjacencySplitter::recursiveFind(const TopoDS_Face& face, FaceVectorType& outVector)
{
    outVector.push_back(face);

    const TopTools_ListOfShape& edges = faceToEdgeMap.FindFromKey(face);
    TopTools_ListIteratorOfListOfShape edgeIt;
    for (edgeIt.Initialize(edges); edgeIt.More(); edgeIt.Next()) {
        const TopTools_ListOfShape& faces = edgeToFaceMap.FindFromKey(edgeIt.Value());
        TopTools_ListIteratorOfListOfShape faceIt;
        for (faceIt.Initialize(faces); faceIt.More(); faceIt.Next()) {
            if (!facesInMap.Contains(faceIt.Value())) {
                continue;
            }
            if (processedMap.Contains(faceIt.Value())) {
                continue;
            }
            processedMap.Add(faceIt.Value());
            recursiveFind(TopoDS::Face(faceIt.Value()), outVector);
        }
    }
}

//////////////////////////////////////////////////////////////////////////////////////////////////////

// The face's plane; with `straight`, also the plane of a wall extruded from a straight curve
// (straightExtrusion(), ops#1303 site L)
static Handle(Geom_Plane) getGeomPlane(const TopoDS_Face& faceIn, bool straight = true);

// FaceTypedPlane::isEqual() on the planes themselves: the first group face's plane, then the face's
static bool planesEqual(const gp_Pln& planeOne, const gp_Pln& planeTwo)
{
    // The distance first: it is the cheaper test, and most planes of a body differ by it
    return planeOne.Distance(planeTwo.Position().Location()) < Precision::Confusion()
        && planeOne.Position().Direction().IsParallel(
            planeTwo.Position().Direction(),
            Precision::Confusion()
        );
}

void FaceEqualitySplitter::split(const FaceVectorType& faces, FaceTypedBase* object)
{
    std::vector<FaceVectorType> tempVector;
    tempVector.reserve(faces.size());
    FaceVectorType::const_iterator faceIt;
    // FREECAD_CH_REFINE_PLANES=off groups planes through isEqual() as before, to compare
    static const bool planesOnce = [] {
#ifdef _MSC_VER
        char* value = nullptr;
        std::size_t size = 0;
        if (_dupenv_s(&value, &size, "FREECAD_CH_REFINE_PLANES") != 0 || !value) {
            return true;
        }
        const bool on = std::string(value) != "off";
        std::free(value);
        return on;
#else
        const char* value = std::getenv("FREECAD_CH_REFINE_PLANES");
        return !value || std::string(value) != "off";
#endif
    }();
    if (planesOnce && object->getType() == GeomAbs_Plane) {
        // The same groups as below, with each face's plane read once: isEqual() reads both
        // faces' surfaces (a copy of each, for a face with a location) at every comparison,
        // a third of a 14600-face pattern's time (ops#640, perf profile 6). A face without a
        // plane equals nothing, as in isEqual()
        std::vector<std::pair<bool, gp_Pln>> firstPlanes;
        firstPlanes.reserve(faces.size());
        for (faceIt = faces.begin(); faceIt != faces.end(); ++faceIt) {
            const Handle(Geom_Plane) surface = getGeomPlane(*faceIt);
            const bool hasPlane = !surface.IsNull();
            const gp_Pln plane = hasPlane ? surface->Pln() : gp_Pln();
            bool foundMatch = false;
            for (std::size_t k = 0; hasPlane && k < tempVector.size(); ++k) {
                if (firstPlanes[k].first && planesEqual(firstPlanes[k].second, plane)) {
                    tempVector[k].push_back(*faceIt);
                    foundMatch = true;
                    break;
                }
            }
            if (!foundMatch) {
                tempVector.emplace_back(1, *faceIt);
                firstPlanes.emplace_back(hasPlane, plane);
            }
        }
    }
    else {
        for (faceIt = faces.begin(); faceIt != faces.end(); ++faceIt) {
            bool foundMatch(false);
            std::vector<FaceVectorType>::iterator tempIt;
            for (tempIt = tempVector.begin(); tempIt != tempVector.end(); ++tempIt) {
                if (object->isEqual((*tempIt).front(), *faceIt)) {
                    (*tempIt).push_back(*faceIt);
                    foundMatch = true;
                    break;
                }
            }
            if (!foundMatch) {
                // (no reserve for the whole input in every group: with most surfaces different
                // that asked for faces x faces of memory)
                tempVector.emplace_back(1, *faceIt);
            }
        }
    }
    std::vector<FaceVectorType>::iterator it;
    for (it = tempVector.begin(); it != tempVector.end(); ++it) {
        if ((*it).size() < 2) {
            continue;
        }
        equalityVector.push_back(*it);
    }
}

/////////////////////////////////////////////////////////////////////////////////////////////////////////////////

// A linear extrusion of a circle, or of an ellipse whose two radii agree, along the curve's own
// normal is a circular cylinder (ops#1223, class M): a sketch's ellipse with equal radii padded,
// then mirrored, is two full turns of one wall that Onshape has as one face (Runner #14). OCCT keeps
// such a wall a Geom_SurfaceOfLinearExtrusion, which the refine has no type for. The cylinder, or
// null for every other surface: an ellipse with unequal radii, an extrusion off the normal (an
// elliptic cylinder), any other basis curve. The tolerances are FaceTypedCylinder::isEqual()'s
static Handle(Geom_CylindricalSurface) circularExtrusion(const Handle(Geom_Surface) & surfaceIn)
{
    Handle(Geom_Surface) surface = surfaceIn;
    const Handle(Geom_RectangularTrimmedSurface) trimmed
        = Handle(Geom_RectangularTrimmedSurface)::DownCast(surface);
    if (!trimmed.IsNull()) {
        surface = trimmed->BasisSurface();
    }
    const Handle(Geom_SurfaceOfLinearExtrusion) extrusion
        = Handle(Geom_SurfaceOfLinearExtrusion)::DownCast(surface);
    if (extrusion.IsNull()) {
        return {};
    }
    Handle(Geom_Curve) basis = extrusion->BasisCurve();
    const Handle(Geom_TrimmedCurve) trimmedCurve = Handle(Geom_TrimmedCurve)::DownCast(basis);
    if (!trimmedCurve.IsNull()) {
        basis = trimmedCurve->BasisCurve();
    }
    gp_Ax2 position;
    double radius = 0.0;
    const Handle(Geom_Circle) circle = Handle(Geom_Circle)::DownCast(basis);
    const Handle(Geom_Ellipse) ellipse = Handle(Geom_Ellipse)::DownCast(basis);
    if (!circle.IsNull()) {
        position = circle->Position();
        radius = circle->Radius();
    }
    else if (!ellipse.IsNull()
             && ellipse->MajorRadius() - ellipse->MinorRadius() <= Precision::Confusion()) {
        position = ellipse->Position();
        radius = ellipse->MajorRadius();
    }
    else {
        return {};
    }
    if (radius <= Precision::Confusion()
        || !extrusion->Direction().IsParallel(position.Direction(), Precision::Angular())) {
        return {};
    }
    return new Geom_CylindricalSurface(gp_Ax3(position), radius);
}

// A linear extrusion of a straight curve is a plane (ops#1303, site L): a sketch's spline whose
// poles lie on one line (Onshape's spline segments that evaluate straight) is a Geom_BSplineCurve,
// and OCCT keeps its prism a Geom_SurfaceOfLinearExtrusion, which the refine typed as nothing it
// merges; two such walls in line stayed two faces where Onshape has one plane (Case Base #82's Ant
// Logo, +14 faces). A B-spline or Bezier curve (here not rational, below) lies in the convex hull of
// its poles, so poles within Precision::Confusion() of the line through the first and the last put
// the whole basis curve, and the surface, on the plane; the poles going one way along that line
// (to within the same tolerance) keep the curve's tangent, and so the surface's normal
// C'(u) ^ D, on one side. The plane's normal is that one, so a face's orientation means the same on
// both. Null for every other surface: a curve off its line, a rational or periodic curve, a line
// along the extrusion direction
static Handle(Geom_Plane) straightExtrusion(const Handle(Geom_Surface) & surfaceIn)
{
    Handle(Geom_Surface) surface = surfaceIn;
    const Handle(Geom_RectangularTrimmedSurface) trimmed
        = Handle(Geom_RectangularTrimmedSurface)::DownCast(surface);
    if (!trimmed.IsNull()) {
        surface = trimmed->BasisSurface();
    }
    const Handle(Geom_SurfaceOfLinearExtrusion) extrusion
        = Handle(Geom_SurfaceOfLinearExtrusion)::DownCast(surface);
    if (extrusion.IsNull()) {
        return {};
    }
    Handle(Geom_Curve) basis = extrusion->BasisCurve();
    const Handle(Geom_TrimmedCurve) trimmedCurve = Handle(Geom_TrimmedCurve)::DownCast(basis);
    if (!trimmedCurve.IsNull()) {
        basis = trimmedCurve->BasisCurve();
    }
    std::vector<gp_Pnt> poles;
    gp_Pnt origin;
    gp_Dir line;
    const Handle(Geom_Line) straight = Handle(Geom_Line)::DownCast(basis);
    const Handle(Geom_BSplineCurve) bspline = Handle(Geom_BSplineCurve)::DownCast(basis);
    const Handle(Geom_BezierCurve) bezier = Handle(Geom_BezierCurve)::DownCast(basis);
    if (!straight.IsNull()) {
        origin = straight->Position().Location();
        line = straight->Position().Direction();
    }
    else {
        // A rational curve is refused: on the merged plane its pcurves are approximations (the
        // projection that BRep_Tool computes for a plane), and the face's area and the solid's
        // volume came out 6e-5 off (RefineStraightExtrusionTest.testRational); such a wall stays
        // as it was
        // A periodic curve is refused too: it wraps from its last pole back to its first, so it
        // runs along the line and back, and the surface's normal changes side
        if (!bspline.IsNull() && !bspline->IsRational() && !bspline->IsPeriodic()) {
            for (int index = 1; index <= bspline->NbPoles(); ++index) {
                poles.push_back(bspline->Pole(index));
            }
        }
        else if (!bezier.IsNull() && !bezier->IsRational()) {
            for (int index = 1; index <= bezier->NbPoles(); ++index) {
                poles.push_back(bezier->Pole(index));
            }
        }
        if (poles.size() < 2) {
            return {};
        }
        const gp_Vec span(poles.front(), poles.back());
        if (span.Magnitude() <= Precision::Confusion()) {
            return {};
        }
        origin = poles.front();
        line = gp_Dir(span);
        double reached = 0.0;
        for (const gp_Pnt& pole : poles) {
            const gp_Vec offset(origin, pole);
            const double along = offset.Dot(gp_Vec(line));
            if ((offset - gp_Vec(line) * along).Magnitude() > Precision::Confusion()
                || along < reached - Precision::Confusion()) {
                return {};
            }
            reached = std::max(reached, along);
        }
    }
    const gp_Dir direction = extrusion->Direction();
    if (line.IsParallel(direction, Precision::Angular())) {
        return {};
    }
    return new Geom_Plane(gp_Ax3(origin, line.Crossed(direction), line));
}

GeomAbs_SurfaceType FaceTypedBase::getFaceType(const TopoDS_Face& faceIn)
{
    Handle(Geom_Surface) surface = BRep_Tool::Surface(faceIn);
    GeomAdaptor_Surface surfaceTest(surface);
    const GeomAbs_SurfaceType type = surfaceTest.GetType();
    if (type == GeomAbs_SurfaceOfExtrusion && !circularExtrusion(surface).IsNull()) {
        return GeomAbs_Cylinder;
    }
    if (type == GeomAbs_SurfaceOfExtrusion && !straightExtrusion(surface).IsNull()) {
        return GeomAbs_Plane;
    }
    return type;
}

// A merged face is built on a copy of the input faces' surface. Its boundary edges are the
// input's own, and an edge keeps its pcurves per surface handle and location. On the input
// faces' own surface (what BRep_Tool::Surface returns for a location-free input), MakeFace and
// ShapeFix_Face would add or shift pcurves that the input faces use, and so corrupt the input in
// place, even when the merged face is then discarded and the input returned unrefined (ops#316).
// A located input already gets a transformed copy from BRep_Tool::Surface.
template<class T>
static Handle(T) copyOfSurface(const Handle(T) & surface)
{
    return surface.IsNull() ? surface : Handle(T)::DownCast(surface->Copy());
}

// Chains boundary edges into closed boundaries by their vertices of cumulated orientation; an
// open chain is dropped.
static void chainBoundaries(
    const EdgeVectorType& bEdges,
    std::vector<EdgeVectorType>& boundariesOut
)
{
    std::list<TopoDS_Edge> edges;
    std::copy(bEdges.begin(), bEdges.end(), back_inserter(edges));
    while (!edges.empty()) {
        TopoDS_Vertex destination = TopExp::FirstVertex(edges.front(), Standard_True);
        TopoDS_Vertex lastVertex = TopExp::LastVertex(edges.front(), Standard_True);
        EdgeVectorType boundary;
        boundary.push_back(edges.front());
        edges.pop_front();
        // single edge closed check.
        if (destination.IsSame(lastVertex)) {
            boundariesOut.push_back(boundary);
            continue;
        }

        bool closedSignal(false);
        std::list<TopoDS_Edge>::iterator it;
        for (it = edges.begin(); it != edges.end();) {
            TopoDS_Vertex currentVertex = TopExp::FirstVertex(*it, Standard_True);
            if (lastVertex.IsSame(currentVertex)) {
                boundary.push_back(*it);
                lastVertex = TopExp::LastVertex(*it, Standard_True);
                edges.erase(it);
                it = edges.begin();
                if (lastVertex.IsSame(destination)) {
                    closedSignal = true;
                    break;
                }
                continue;
            }
            ++it;
        }
        if (closedSignal) {
            boundariesOut.push_back(boundary);
        }
    }
}

void FaceTypedBase::boundarySplit(
    const FaceVectorType& facesIn,
    std::vector<EdgeVectorType>& boundariesOut
) const
{
    EdgeVectorType bEdges;
    boundaryEdges(facesIn, bEdges);
    chainBoundaries(bEdges, boundariesOut);
}


///////////////////////////////////////////////////////////////////////////////////////////////////////

FaceTypedPlane::FaceTypedPlane()
    : FaceTypedBase(GeomAbs_Plane)
{}

static Handle(Geom_Plane) getGeomPlane(const TopoDS_Face& faceIn, bool straight)
{
    Handle(Geom_Plane) planeSurfaceOut;
    Handle(Geom_Surface) surface = BRep_Tool::Surface(faceIn);
    if (!surface.IsNull()) {
        planeSurfaceOut = Handle(Geom_Plane)::DownCast(surface);
        if (planeSurfaceOut.IsNull()) {
            Handle(Geom_RectangularTrimmedSurface)
                trimmedSurface = Handle(Geom_RectangularTrimmedSurface)::DownCast(surface);
            if (!trimmedSurface.IsNull()) {
                planeSurfaceOut = Handle(Geom_Plane)::DownCast(trimmedSurface->BasisSurface());
            }
        }
        if (planeSurfaceOut.IsNull() && straight) {
            // a wall extruded from a straight curve (ops#1303, site L): grouped and merged on this
            // plane, the merged face built from the group's 3D edges
            planeSurfaceOut = straightExtrusion(surface);
        }
    }

    return planeSurfaceOut;
}

bool FaceTypedPlane::isEqual(const TopoDS_Face& faceOne, const TopoDS_Face& faceTwo) const
{
    Handle(Geom_Plane) planeSurfaceOne = getGeomPlane(faceOne);
    Handle(Geom_Plane) planeSurfaceTwo = getGeomPlane(faceTwo);
    if (planeSurfaceOne.IsNull() || planeSurfaceTwo.IsNull()) {
        return false;  // error?
    }

    return planesEqual(planeSurfaceOne->Pln(), planeSurfaceTwo->Pln());
}

GeomAbs_SurfaceType FaceTypedPlane::getType() const
{
    return GeomAbs_Plane;
}

namespace
{
double faceArea(const TopoDS_Shape& shape);
double readoutFaceArea(const TopoDS_Shape& shape);
bool coversGroup(
    const FaceVectorType& faces,
    const TopoDS_Face& face,
    double (*areaOf)(const TopoDS_Shape&) = faceArea
);

// What processOnce() reads right after buildFace(): whether the plane face was built directly.
// Per thread, as a refine can run on more than one thread at once
thread_local bool lastPlaneBuiltDirectly = false;

// Refine counters for the tests (Part.refineCounters())
std::atomic<unsigned long> directPlaneFacesCount {0};
std::atomic<unsigned long> sewnFacesCount {0};
std::atomic<unsigned long> cylinderRefusedCount {0};
std::atomic<unsigned long> cylinderKeptByGapsCount {0};
// The cylinder faces this thread's refines built and the check refused, leaving their groups split
// (ops#1323): BRepBuilderAPI_RefineModel::refusedCylinders() reads its change over one Build()
thread_local unsigned long cylinderNotKeptHere = 0;
// ModelRefine::refuseCylindersForTests()
thread_local bool refuseCylindersHere = false;

// Groups of at most this many wires get the shape check on their direct face; above it the
// check, whose cost grows with the square of the wires (93-119 s at 5600 wires), is skipped
// (ops#1144, notes/refine-mesh40-speed.md change 1)
constexpr std::size_t directCheckWires = 100;

// A merged plane with holes built directly (ops#1144): the group's own boundary edges, chained as
// boundarySplit() chains them, as the wires of a face on a copy of the first face's plane, with no
// ShapeFix_Face and no sewing. ShapeFix_Face plus its check cost 200 s on a face of 5700 wires;
// the direct face takes 1 s. Null when any guard misses: the old path then runs as before.
// Guards, each cheap and exact:
// - every group face on the first face's plane (axes parallel to 1e-12, every boundary vertex
//   within its tolerance of that plane; planesEqual() allows a tilt of 1e-7 rad measured at the
//   plane's origin) and with the same outward normal (planesEqual() groups opposite ones);
// - every boundary edge in a closed chain (boundarySplit() drops an open one), none INTERNAL or
//   EXTERNAL, none used more than twice in the group, and no boundary vertex starting two
//   boundary edges (touching wires);
// - every boundary edge with a 3D curve and not degenerated: a curve stored on the input's
//   surface does not apply on the copy;
// - the area signed as the group's (coversGroup()), and with few wires the shape check.
TopoDS_Face directPlaneFace(
    const FaceVectorType& faces,
    const std::vector<EdgeVectorType>& chains,
    const Handle(Geom_Plane) & firstPlane
)
{
    if (faces.empty() || firstPlane.IsNull() || chains.size() < 2) {
        return {};
    }
    const gp_Pln plane = firstPlane->Pln();
    const gp_Dir axis = plane.Axis().Direction();
    const bool firstDirect = plane.Direct();
    const bool firstReversed = faces.front().Orientation() == TopAbs_REVERSED;
    double tolerance = 0.0;
    TopTools_IndexedDataMapOfShapeListOfShape uses;
    for (const auto& face : faces) {
        if (face.Orientation() != TopAbs_FORWARD && face.Orientation() != TopAbs_REVERSED) {
            return {};
        }
        // a straight extrusion's plane (site L) is refused: its curves may lie up to its pole
        // tolerance off the group's plane, which only the vertices are checked against here, and
        // above directCheckWires nothing else checks; the old path sews and checks the face
        const Handle(Geom_Plane) own = getGeomPlane(face, false);
        if (own.IsNull()) {
            return {};
        }
        const gp_Dir ownAxis = own->Pln().Axis().Direction();
        if (!ownAxis.IsParallel(axis, 1e-12)) {
            return {};
        }
        // the outward normal: the surface's own, X x Y (the plane's axis, negated for a
        // left-handed plane, as a mirror makes it: ops#1516), negated for a REVERSED face
        const bool sameNormal = (ownAxis.Dot(axis) > 0.0) == (own->Pln().Direct() == firstDirect);
        const bool reversed = face.Orientation() == TopAbs_REVERSED;
        if (sameNormal != (reversed == firstReversed)) {
            return {};
        }
        tolerance = std::max(tolerance, BRep_Tool::Tolerance(face));
        for (TopExp_Explorer edges(face, TopAbs_EDGE); edges.More(); edges.Next()) {
            const TopoDS_Shape& edge = edges.Current();
            const int index = uses.FindIndex(edge);
            if (index == 0) {
                TopTools_ListOfShape list;
                list.Append(edge);
                uses.Add(edge, list);
            }
            else {
                uses.ChangeFromIndex(index).Append(edge);
            }
        }
    }
    std::size_t boundaryCount = 0;
    for (int index = 1; index <= uses.Extent(); ++index) {
        const int count = uses.FindFromIndex(index).Extent();
        if (count > 2) {
            return {};
        }
        if (count == 1) {
            ++boundaryCount;
        }
    }
    std::size_t chained = 0;
    TopTools_IndexedMapOfShape starts;
    for (const auto& chain : chains) {
        for (const auto& edge : chain) {
            ++chained;
            if (edge.Orientation() != TopAbs_FORWARD && edge.Orientation() != TopAbs_REVERSED) {
                return {};
            }
            if (BRep_Tool::Degenerated(edge)) {
                return {};
            }
            double first = 0.0;
            double last = 0.0;
            if (BRep_Tool::Curve(edge, first, last).IsNull()) {
                return {};
            }
            const TopoDS_Vertex start = TopExp::FirstVertex(edge, Standard_True);
            const int before = starts.Extent();
            if (starts.Add(start) <= before) {
                return {};  // a vertex that starts two boundary edges: touching wires
            }
            for (TopExp_Explorer vertices(edge, TopAbs_VERTEX); vertices.More(); vertices.Next()) {
                const TopoDS_Vertex& vertex = TopoDS::Vertex(vertices.Current());
                if (plane.Distance(BRep_Tool::Pnt(vertex)) > BRep_Tool::Tolerance(vertex)) {
                    return {};
                }
            }
        }
    }
    if (chained != boundaryCount) {
        return {};  // an open chain, or an edge used twice in one face left over
    }

    // the wires as chained, each with its Closed flag (BRep_Builder sets none; BRepLib_MakeWire
    // may swap vertices or copy edges), largest box first
    BRep_Builder builder;
    std::vector<std::pair<double, TopoDS_Wire>> wires;
    wires.reserve(chains.size());
    for (const auto& chain : chains) {
        TopoDS_Wire wire;
        builder.MakeWire(wire);
        Bnd_Box box;
        for (const auto& edge : chain) {
            builder.Add(wire, edge);
            BRepBndLib::Add(edge, box);
        }
        wire.Closed(Standard_True);
        wires.emplace_back(box.IsVoid() ? 0.0 : box.SquareExtent(), wire);
    }
    std::stable_sort(wires.begin(), wires.end(), [](const auto& one, const auto& two) {
        return one.first > two.first;
    });
    // on a copy of the first face's basis plane (ops#316), FORWARD; a REVERSED group's wires go in
    // reversed and the face is turned at the end, so its orientation is the first face's
    TopoDS_Face face;
    builder.MakeFace(face, copyOfSurface(firstPlane), std::max(tolerance, Precision::Confusion()));
    for (const auto& wire : wires) {
        builder.Add(face, firstReversed ? wire.second.Reversed() : TopoDS_Shape(wire.second));
    }
    if (firstReversed) {
        face.Reverse();
    }
    if (!coversGroup(faces, face)) {
        return {};
    }
    if (wires.size() <= directCheckWires && !Part::KernelBudget::checkValid(face)) {
        return {};
    }
    return face;
}
}  // namespace

bool FaceTypedPlane::builtDirectly() const
{
    return lastPlaneBuiltDirectly;
}

TopoDS_Face FaceTypedPlane::buildFace(const FaceVectorType& faces) const
{
    lastPlaneBuiltDirectly = false;
    std::vector<TopoDS_Wire> wires;

    std::vector<EdgeVectorType> splitEdges;
    this->boundarySplit(faces, splitEdges);
    if (splitEdges.empty()) {
        return {};
    }
    if (splitEdges.size() > 1) {
        // a plane with holes: built directly when every guard holds (above), else the old path
        TopoDS_Face direct;
        try {
            direct = directPlaneFace(faces, splitEdges, getGeomPlane(faces.front()));
        }
        catch (Standard_Failure&) {
            direct.Nullify();
        }
        if (!direct.IsNull()) {
            lastPlaneBuiltDirectly = true;
            return direct;
        }
    }
    std::vector<EdgeVectorType>::iterator splitIt;
    for (splitIt = splitEdges.begin(); splitIt != splitEdges.end(); ++splitIt) {
        BRepLib_MakeWire wireMaker;
        EdgeVectorType::iterator it;
        for (it = (*splitIt).begin(); it != (*splitIt).end(); ++it) {
            wireMaker.Add(*it);
        }
        TopoDS_Wire currentWire = wireMaker.Wire();
        wires.push_back(currentWire);
    }

    std::stable_sort(wires.begin(), wires.end(), ModelRefine::WireSort());

    BRepLib_MakeFace faceMaker(wires.at(0), Standard_True);
    if (faceMaker.Error() != BRepLib_FaceDone) {
        return {};
    }
    TopoDS_Face current = faceMaker.Face();
    if (wires.size() > 1) {
        // The face fix's search for self-intersecting wires (ShapeFix_IntersectionTool, under
        // ShapeFix_Wire's self-intersection mode) costs the square of the face's edges: on a plate
        // with a thousand pockets, 55 s of each of the two Perform()s below, nine tenths of the
        // refine (ops#1144). The wires come from the edges of valid faces, which cross nowhere, so
        // the fix runs without that search first; a face that fails the check then (a wire that
        // does cross, from a shape that was not valid) is fixed again with it, as before.
        // ShapeFix_Face::Add() adds the holes to the TShape of the face it was given, so each
        // attempt starts from its own face of the outer wire alone: the second attempt on the first
        // one's face would add every hole twice (review pr1144-r1 R1)
        const auto fixWithHoles = [&](bool selfIntersection) -> TopoDS_Face {
            TopoDS_Face base = current;
            if (selfIntersection) {
                BRepLib_MakeFace baseMaker(wires.at(0), Standard_True);
                if (baseMaker.Error() != BRepLib_FaceDone) {
                    return {};
                }
                base = baseMaker.Face();
            }
            ShapeFix_Face faceFix(base);
            faceFix.SetContext(new ShapeBuild_ReShape());
            if (!selfIntersection) {
                faceFix.FixWireTool()->FixSelfIntersectionMode() = 0;
            }
            for (size_t index(1); index < wires.size(); ++index) {
                faceFix.Add(wires.at(index));
            }
            faceFix.Perform();
            if (faceFix.Status(ShapeExtend_FAIL)) {
                return {};
            }
            faceFix.FixOrientation();
            faceFix.Perform();
            if (faceFix.Status(ShapeExtend_FAIL)) {
                return {};
            }
            return faceFix.Face();
        };
        TopoDS_Face fixed;
        try {
            fixed = fixWithHoles(false);
            if (!fixed.IsNull() && !Part::KernelBudget::checkValid(fixed)) {
                fixed.Nullify();
            }
        }
        catch (Standard_Failure&) {
            fixed.Nullify();
        }
        if (fixed.IsNull()) {
            fixed = fixWithHoles(true);
        }
        if (fixed.IsNull()) {
            return {};
        }
        current = fixed;
    }

    return current;
}

FaceTypedPlane& ModelRefine::getPlaneObject()
{
    static FaceTypedPlane object;
    return object;
}
/////////////////////////////////////////////////////////////////////////////////////////////////////////

FaceTypedCylinder::FaceTypedCylinder()
    : FaceTypedBase(GeomAbs_Cylinder)
{}

static Handle(Geom_CylindricalSurface) getGeomCylinder(const TopoDS_Face& faceIn)
{
    Handle(Geom_CylindricalSurface) cylinderSurfaceOut;
    Handle(Geom_Surface) surface = BRep_Tool::Surface(faceIn);
    if (!surface.IsNull()) {
        cylinderSurfaceOut = Handle(Geom_CylindricalSurface)::DownCast(surface);
        if (cylinderSurfaceOut.IsNull()) {
            Handle(Geom_RectangularTrimmedSurface)
                trimmedSurface = Handle(Geom_RectangularTrimmedSurface)::DownCast(surface);
            if (!trimmedSurface.IsNull()) {
                cylinderSurfaceOut = Handle(Geom_CylindricalSurface)::DownCast(
                    trimmedSurface->BasisSurface()
                );
            }
        }
        if (cylinderSurfaceOut.IsNull()) {
            // a wall extruded from a circle-like curve (ops#1223, class M): the merged face is
            // built on this cylinder from the group's 3D edges, as for any cylinder group
            cylinderSurfaceOut = circularExtrusion(surface);
        }
    }

    return cylinderSurfaceOut;
}

bool FaceTypedCylinder::isEqual(const TopoDS_Face& faceOne, const TopoDS_Face& faceTwo) const
{
    Handle(Geom_CylindricalSurface) surfaceOne = getGeomCylinder(faceOne);
    Handle(Geom_CylindricalSurface) surfaceTwo = getGeomCylinder(faceTwo);
    if (surfaceOne.IsNull() || surfaceTwo.IsNull()) {
        return false;  // probably need an error
    }
    gp_Cylinder cylinderOne = surfaceOne->Cylinder();
    gp_Cylinder cylinderTwo = surfaceTwo->Cylinder();

    if (fabs(cylinderOne.Radius() - cylinderTwo.Radius()) > Precision::Confusion()) {
        return false;
    }
    if (!cylinderOne.Axis().IsCoaxial(cylinderTwo.Axis(), Precision::Angular(), Precision::Confusion())
        && !cylinderOne.Axis().IsCoaxial(
            cylinderTwo.Axis().Reversed(),
            Precision::Angular(),
            Precision::Confusion()
        )) {
        return false;
    }

    return true;
}

GeomAbs_SurfaceType FaceTypedCylinder::getType() const
{
    return GeomAbs_Cylinder;
}

// Auxiliary method
const TopoDS_Face fixFace(const TopoDS_Face& f)
{
    static TopoDS_Face dummy;
    // Fix the face. Orientation doesn't seem to get fixed the first call.
    ShapeFix_Face faceFixer(f);
    faceFixer.SetContext(new ShapeBuild_ReShape());
    faceFixer.Perform();
    if (faceFixer.Status(ShapeExtend_FAIL)) {
        return dummy;
    }
    faceFixer.FixMissingSeam();
    faceFixer.SetContext(new ShapeBuild_ReShape());
    faceFixer.Perform();
    if (faceFixer.Status(ShapeExtend_FAIL)) {
        return dummy;
    }
    faceFixer.FixOrientation();
    faceFixer.SetContext(new ShapeBuild_ReShape());
    faceFixer.Perform();
    if (faceFixer.Status(ShapeExtend_FAIL)) {
        return dummy;
    }
    return faceFixer.Face();
}

namespace
{

// The angle a point turns about an axis, in the plane through the axis' location at right angles
// to it; nothing for a point on the axis
bool angleAbout(const gp_Ax3& frame, const gp_Pnt& point, double& angle)
{
    const gp_Vec d(frame.Location(), point);
    const double x = d.Dot(gp_Vec(frame.XDirection()));
    const double y = d.Dot(gp_Vec(frame.YDirection()));
    if (std::hypot(x, y) < Precision::Confusion()) {
        return false;
    }
    angle = std::atan2(y, x);
    return true;
}

// The angle a point turns about a torus' tube, in the half plane of the torus' axis through it
bool angleAboutTube(const gp_Torus& torus, const gp_Pnt& point, double& angle)
{
    const gp_Ax3& frame = torus.Position();
    double u = 0.0;
    if (!angleAbout(frame, point, u)) {
        return false;
    }
    const gp_Vec radial = gp_Vec(frame.XDirection()) * std::cos(u)
        + gp_Vec(frame.YDirection()) * std::sin(u);
    const gp_Pnt centre = frame.Location().Translated(radial * torus.MajorRadius());
    const gp_Vec d(centre, point);
    const double x = d.Dot(radial);
    const double y = d.Dot(gp_Vec(frame.Direction()));
    if (std::hypot(x, y) < Precision::Confusion()) {
        return false;
    }
    angle = std::atan2(y, x);
    return true;
}

// The angle a wire turns in all, by `angleOf` at points along each edge in the edge's direction
// (degenerated edges left out): about 0 for a wire that does not go round, about 2 pi for one that
// goes round once. Each step is taken under pi
template<typename AngleOf>
double wireTurn(const TopoDS_Wire& wire, const AngleOf& angleOf)
{
    constexpr int steps = 64;
    double total = 0.0;
    for (TopExp_Explorer xp(wire, TopAbs_EDGE); xp.More(); xp.Next()) {
        const TopoDS_Edge& edge = TopoDS::Edge(xp.Current());
        if (BRep_Tool::Degenerated(edge)) {
            continue;
        }
        BRepAdaptor_Curve curve(edge);
        double first = curve.FirstParameter();
        double last = curve.LastParameter();
        if (edge.Orientation() == TopAbs_REVERSED) {
            std::swap(first, last);
        }
        bool have = false;
        double previous = 0.0;
        for (int i = 0; i <= steps; ++i) {
            double angle = 0.0;
            if (!angleOf(curve.Value(first + (last - first) * i / steps), angle)) {
                continue;
            }
            if (have) {
                double step = angle - previous;
                while (step > std::numbers::pi) {
                    step -= 2.0 * std::numbers::pi;
                }
                while (step <= -std::numbers::pi) {
                    step += 2.0 * std::numbers::pi;
                }
                total += step;
            }
            previous = angle;
            have = true;
        }
    }
    return total;
}

}  // namespace

// Whether a wire goes round the cylinder's axis: the angle it turns about the axis, along each edge
// in the edge's direction (wireTurn()), is about 2 pi, not about 0. The old measure (an oriented
// length summed over the edges, their senses read by matching the curves' ends to 1e-7) read the
// boundary of a group across the cylinder's seam as going round (ops#1223, BACKUP - FM Otw Plug
// #19: a wall cut by a pocket, its two faces meeting on the seam; the wire turns 6e-7 rad), so the
// group was refused, as its faces were; reversed, it merged
bool wireEncirclesAxis(const TopoDS_Wire& wire, const Handle(Geom_CylindricalSurface) & cylinder)
{
    const gp_Ax3 frame = cylinder->Position();
    const double turn = wireTurn(wire, [&frame](const gp_Pnt& point, double& angle) {
        return angleAbout(frame, point, angle);
    });
    return std::fabs(turn) > std::numbers::pi;
}

// A merged face must stay within one period of the cylinder (2 pi in u). Merging the per-turn pieces
// of a wall between the turns of a thread gives one helical band whose pcurves span several periods
// and no seam edge; OCCT projects points to the principal period, finds them outside that face, and
// its booleans then drop the face's sections (FSLC #30: a revolve across such a wall overlapped nothing).
// Such a group is left as it was, the way ShapeUpgrade_UnifySameDomain leaves it.
// A face spanning the whole period needs a seam edge across it in that direction, as a band's (ops#1297).
// Without one its boundary touches itself, as a band notched up to its circle does at the notch's
// apex (class T): OCCT's booleans fail or come out invalid where a later tool touches that point,
// on such a face of OCCT's own too (a box with a corner at the apex), and come out invalid or off in
// volume where the face spans its surface's seam (a slab across a cone so notched: 124.449 against
// 177.975). The group stays in pieces, as ShapeUpgrade_UnifySameDomain leaves it, and those
// booleans are right. Checked in u, or in v round a torus' tube (`alongU` false)
static bool withinThePeriod(const TopoDS_Face& face, bool alongU)
{
    Standard_Real u0 = 0.0, u1 = 0.0, v0 = 0.0, v1 = 0.0;
    BRepTools::UVBounds(face, u0, u1, v0, v1);
    const double span = alongU ? u1 - u0 : v1 - v0;
    const double turn = 2.0 * std::numbers::pi;
    if (span < turn - 1e-6) {
        return true;
    }
    if (span > turn + Precision::PConfusion()) {
        return false;
    }
    // a seam across the period in this direction: its two curves on the face half a turn apart or more
    for (TopExp_Explorer xp(face, TopAbs_EDGE); xp.More(); xp.Next()) {
        const TopoDS_Edge& edge = TopoDS::Edge(xp.Current());
        if (!BRep_Tool::IsClosed(edge, face)) {
            continue;
        }
        Standard_Real first = 0.0, last = 0.0;
        const Handle(Geom2d_Curve) one
            = BRep_Tool::CurveOnSurface(TopoDS::Edge(edge.Oriented(TopAbs_FORWARD)), face, first, last);
        const Handle(Geom2d_Curve) two
            = BRep_Tool::CurveOnSurface(TopoDS::Edge(edge.Oriented(TopAbs_REVERSED)), face, first, last);
        if (one.IsNull() || two.IsNull()) {
            continue;
        }
        const gp_Pnt2d a = one->Value(0.5 * (first + last));
        const gp_Pnt2d b = two->Value(0.5 * (first + last));
        if (std::fabs(alongU ? a.X() - b.X() : a.Y() - b.Y()) > 0.5 * turn) {
            return true;
        }
    }
    return false;
}

static TopoDS_Face withinOnePeriod(const TopoDS_Face& face)
{
    if (face.IsNull() || !withinThePeriod(face, true)) {
        return TopoDS_Face();
    }
    return face;
}

namespace
{
// What a tolerance may become through a fuse of edges, or a merged face's build (ops#1051)
static double growthAllowed(double tolerance)
{
    return 10.0 * std::max(tolerance, 1e-6);
}

// The tolerances of a shape's edges and vertices: read before a fuse of edges, compared and put
// back after one that is undone (the face fix writes into what the fused shape shares with it)
struct Tolerances
{
    TopTools_IndexedMapOfShape shapes;
    std::vector<double> values;

    explicit Tolerances(const TopoDS_Shape& shape)
    {
        TopExp::MapShapes(shape, TopAbs_EDGE, shapes);
        TopExp::MapShapes(shape, TopAbs_VERTEX, shapes);
        values.reserve(shapes.Extent());
        for (int index = 1; index <= shapes.Extent(); ++index) {
            values.push_back(now(shapes(index)));
        }
    }
    static double now(const TopoDS_Shape& shape)
    {
        return shape.ShapeType() == TopAbs_EDGE ? BRep_Tool::Tolerance(TopoDS::Edge(shape))
                                                : BRep_Tool::Tolerance(TopoDS::Vertex(shape));
    }
    // `floor`: what any tolerance may reach (FaceTypedBSpline::buildFace())
    bool grew(double floor = 0.0) const
    {
        for (int index = 1; index <= shapes.Extent(); ++index) {
            if (now(shapes(index)) > std::max(growthAllowed(values[index - 1]), floor)) {
                return true;
            }
        }
        return false;
    }
    void putBack() const
    {
        for (int index = 1; index <= shapes.Extent(); ++index) {
            const TopoDS_Shape& shape = shapes(index);
            if (now(shape) == values[index - 1]) {
                continue;
            }
            if (shape.ShapeType() == TopAbs_EDGE) {
                Handle(BRep_TEdge)::DownCast(shape.TShape())->Tolerance(values[index - 1]);
            }
            else {
                Handle(BRep_TVertex)::DownCast(shape.TShape())->Tolerance(values[index - 1]);
            }
        }
    }
};

// What a face fix may rewrite in place on a shell's edges and vertices beyond their tolerances: an
// edge's curve representations (curves on surfaces added, replaced or re-ranged) and its flags, a
// vertex's place and its points on curves and surfaces. Read once and put back before a rerun of
// the uniter (ops#1334, Main Layer (1)): FF1010 Case #84's first pass moved vertices of three faces
// it did not merge, in place, and their tolerances were put back: the rerun, which merged nothing
// next to them, found them invalid (a vertex off its edge), and so did the first pass's check of
// the input, which then refused nothing. The move is BRepLib_MakeWire's, in a plane group's
// wire: an edge whose end vertex is not a wire vertex but lies within the tolerance of one, or
// holds one within its own, moves that wire vertex onto the centre of a sphere holding both
// tolerance spheres (BRep_Builder::UpdateVertex), and the group's merge was then refused
// (RefineRerunTest)
struct Representations
{
    struct Edge
    {
        Handle(BRep_TEdge) edge;
        std::decay_t<decltype(std::declval<BRep_TEdge>().Curves())> curves;
        bool sameParameter = false;
        bool sameRange = false;
    };
    // a point representation has no Copy(), and OCCT's builder sets its parameters in place: the
    // representations are kept with their parameters, which are put back with them (review r2 R1)
    struct Point
    {
        Handle(BRep_PointRepresentation) point;
        double parameter = 0.0;
        double parameter2 = 0.0;
    };
    struct Vertex
    {
        Handle(BRep_TVertex) vertex;
        std::vector<Point> points;
        gp_Pnt point;
    };
    std::vector<Edge> edges;
    std::vector<Vertex> vertices;

    explicit Representations(const TopoDS_Shape& shape)
    {
        TopTools_IndexedMapOfShape map;
        TopExp::MapShapes(shape, TopAbs_EDGE, map);
        edges.reserve(map.Extent());
        for (int index = 1; index <= map.Extent(); ++index) {
            Edge saved;
            saved.edge = Handle(BRep_TEdge)::DownCast(map(index).TShape());
            if (saved.edge.IsNull()) {
                continue;
            }
            for (const auto& curve : saved.edge->Curves()) {
                saved.curves.Append(curve->Copy());
            }
            saved.sameParameter = saved.edge->SameParameter();
            saved.sameRange = saved.edge->SameRange();
            edges.push_back(std::move(saved));
        }
        map.Clear();
        TopExp::MapShapes(shape, TopAbs_VERTEX, map);
        vertices.reserve(map.Extent());
        for (int index = 1; index <= map.Extent(); ++index) {
            Vertex saved;
            saved.vertex = Handle(BRep_TVertex)::DownCast(map(index).TShape());
            if (saved.vertex.IsNull()) {
                continue;
            }
            for (const auto& point : saved.vertex->Points()) {
                Point kept;
                kept.point = point;
                kept.parameter = point->Parameter();
                if (point->IsPointOnSurface()) {
                    kept.parameter2 = point->Parameter2();
                }
                saved.points.push_back(kept);
            }
            saved.point = saved.vertex->Pnt();
            vertices.push_back(std::move(saved));
        }
    }
    // each put back gets copies of its own curve representations and the saved parameters of its
    // point representations, so a later pass's in-place change never reaches them. The geometry the
    // curve representations hold (curves, curves on surfaces, surfaces) is shared, as it already is
    // with the shape the uniter's input was copied from: the face fixes replace it, they are not
    // known to change it in place (review r2 R2)
    void putBack() const
    {
        for (const auto& saved : edges) {
            auto& curves = saved.edge->ChangeCurves();
            curves.Clear();
            for (const auto& curve : saved.curves) {
                curves.Append(curve->Copy());
            }
            saved.edge->SameParameter(saved.sameParameter);
            saved.edge->SameRange(saved.sameRange);
            saved.edge->Modified(true);
        }
        for (const auto& saved : vertices) {
            auto& points = saved.vertex->ChangePoints();
            points.Clear();
            for (const auto& kept : saved.points) {
                kept.point->Parameter(kept.parameter);
                if (kept.point->IsPointOnSurface()) {
                    kept.point->Parameter2(kept.parameter2);
                }
                points.Append(kept.point);
            }
            saved.vertex->Pnt(saved.point);
            saved.vertex->Modified(true);
        }
    }
};
}  // namespace

// Two wires round the axis that touch at a vertex (ops#1223, class T): a band whose one end is a
// full circle and whose other end is notched up to that circle, so the notch's two sides meet on it
// (RCA Logo and FM Case Vial Well #92: a leg's lateral cut by a pocket). One face of the two is a
// face whose boundary touches itself there, which withinThePeriod() refuses (ops#1297), and as two
// wires of a band it comes out with no area or with curves off its edges: such a group is not merged
static bool touchAtAVertex(const TopoDS_Wire& one, const TopoDS_Wire& two)
{
    TopTools_IndexedMapOfShape vertices;
    TopExp::MapShapes(one, TopAbs_VERTEX, vertices);
    for (TopExp_Explorer xp(two, TopAbs_VERTEX); xp.More(); xp.Next()) {
        if (vertices.Contains(xp.Current())) {
            return true;
        }
    }
    return false;
}

// How far a face's area read inside its curves on the surface can miss, from gaps where its curves
// meet (ops#1323). At each vertex of each wire, in order, the curve ending there and the next one
// starting there may stand apart by up to twice the vertex's tolerance. OCCT integrates u from the
// face's least u across the domain and v along the curves, so a gap |dv| at u misses the strip
// r (u - umin) |dv|, and a gap in u misses nothing (FF1010 Case #38: a gap of 7.22e-4 in v at
// u = pi, umin 0, and the merged face read pi r times it, 0.0261 mm2, short). A gap past twice the
// tolerance counts nothing; a wire the explorer walks only in part, or an edge with no curve on the
// face, makes the face count nothing. The explorer is given no face, so it writes nothing into it.
static double curveGapSlack(const TopoDS_Face& face, double radius)
{
    const TopoDS_Face forward = TopoDS::Face(face.Oriented(TopAbs_FORWARD));
    double umin = 0.0, umax = 0.0, vmin = 0.0, vmax = 0.0;
    BRepTools::UVBounds(forward, umin, umax, vmin, vmax);
    double slack = 0.0;
    for (TopExp_Explorer xw(forward, TopAbs_WIRE); xw.More(); xw.Next()) {
        const TopoDS_Wire& wire = TopoDS::Wire(xw.Current());
        std::vector<std::pair<gp_Pnt2d, gp_Pnt2d>> ends;
        std::vector<TopoDS_Vertex> starts;
        for (BRepTools_WireExplorer xp(wire); xp.More(); xp.Next()) {
            const TopoDS_Edge& edge = xp.Current();
            double first = 0.0, last = 0.0;
            const Handle(Geom2d_Curve) curve = BRep_Tool::CurveOnSurface(edge, forward, first, last);
            if (curve.IsNull()) {
                return 0.0;
            }
            gp_Pnt2d from = curve->Value(first);
            gp_Pnt2d to = curve->Value(last);
            if (edge.Orientation() == TopAbs_REVERSED) {
                std::swap(from, to);
            }
            ends.emplace_back(from, to);
            starts.push_back(xp.CurrentVertex());
        }
        // the explorer, with no face, can stop short of a wire's last edges: every edge or none
        int count = 0;
        for (TopExp_Explorer xe(wire, TopAbs_EDGE); xe.More(); xe.Next()) {
            ++count;
        }
        if (ends.size() != static_cast<std::size_t>(count)) {
            return 0.0;
        }
        for (std::size_t index = 0; index < ends.size(); ++index) {
            const std::size_t next = (index + 1) % ends.size();
            const gp_Pnt2d& end = ends[index].second;
            const gp_Pnt2d& start = ends[next].first;
            const double dv = std::fabs(start.Y() - end.Y());
            const double gap = std::hypot(radius * (start.X() - end.X()), dv);
            if (gap <= Precision::Confusion()
                || gap > 2.0 * BRep_Tool::Tolerance(starts[next]) + Precision::Confusion()) {
                continue;
            }
            slack += radius * (std::max(start.X(), end.X()) - umin) * dv;
        }
    }
    return slack;
}

// A cylinder face built for a group outside the joined branch (which checks its own face): kept
// when valid, with no tolerance of the group's grown past growthAllowed(), and covering the group's
// area; else null, the group's tolerances put back. These branches returned their face unchecked.
// Once the wire test stopped throwing (ops#1323), groups that used to fail the whole refine reach
// them, and one (a full band over a partial one, sliver edges at the seam) came out 45 mm2 short of
// its 998 mm2 group (FF1010 Case #35). The area: coversGroup() with the adaptive readout, or a
// difference within the gaps of the curves at the vertices (curveGapSlack(), of the face and of its
// pieces; capped at 1e-4 of the area, coversGroup()'s cap). FF1010 Case #38's three rotated
// pattern copies carry a vertex of tolerance 7.27e-4 from the boolean (their pieces have the same):
// the merged face's curves stand 7.22e-4 apart there in v, and its area reads 0.0261 mm2 short
// (pi r times the gap), where a fine mesh of each merged face and of its pieces agree. A throw
// while checking refuses.
static TopoDS_Face keptCylinderFace(
    const FaceVectorType& faces,
    const Tolerances& before,
    const TopoDS_Face& face,
    double radius
)
{
    bool kept = false;
    try {
        kept = !refuseCylindersHere && !face.IsNull() && !before.grew()
            && BRepCheck_Analyzer(face).IsValid();
        if (kept && !coversGroup(faces, face, readoutFaceArea)) {
            double area = 0.0;
            double slack = curveGapSlack(face, radius);
            for (const auto& f : faces) {
                area += readoutFaceArea(f);
                slack += curveGapSlack(f, radius);
            }
            kept = std::fabs(readoutFaceArea(face) - area)
                <= 1e-7 * area + Precision::Confusion() + std::min(slack, 1e-4 * area);
            if (kept) {
                ++cylinderKeptByGapsCount;
            }
        }
    }
    catch (Standard_Failure&) {
        kept = false;
    }
    if (!kept) {
        if (!face.IsNull()) {
            ++cylinderRefusedCount;
            ++cylinderNotKeptHere;
        }
        before.putBack();
        return {};
    }
    return face;
}

static TopoDS_Compound groupCompound(const FaceVectorType& faces)
{
    TopoDS_Compound group;
    BRep_Builder builder;
    builder.MakeCompound(group);
    for (const auto& f : faces) {
        builder.Add(group, f);
    }
    return group;
}

namespace
{
void reprojectOnFace(const TopoDS_Face& face);  // below
bool raiseToGaps(const TopoDS_Face& face);      // below
}  // namespace

// The cylinder under a face, where its own surface is one (directly or trimmed); null for a wall
// read as a cylinder only through circularExtrusion(), whose parametrization differs
static Handle(Geom_CylindricalSurface) ownCylinder(const TopoDS_Face& face)
{
    const Handle(Geom_Surface) surface = BRep_Tool::Surface(face);
    Handle(Geom_CylindricalSurface) cylinder = Handle(Geom_CylindricalSurface)::DownCast(surface);
    if (cylinder.IsNull()) {
        const Handle(Geom_RectangularTrimmedSurface) trimmed
            = Handle(Geom_RectangularTrimmedSurface)::DownCast(surface);
        if (!trimmed.IsNull()) {
            cylinder = Handle(Geom_CylindricalSurface)::DownCast(trimmed->BasisSurface());
        }
    }
    return cylinder;
}

// Each boundary edge of the group gets, on the merged face's surface (a copy of the group's
// cylinder, so with its parametrization), the pcurve it has on its own input face, where that
// face's cylinder has the same placement and radius. That pcurve lies on the edge (it is the
// input's own); the face fix would otherwise project one, which can lie off an approximated edge
// past its tolerance (ops#1223 review pr622-r3 T1: a split wall that integration merged into a
// face BRepAlgoAPI_Check flags, refused by the exact check since 05b7dd285f; ops#1275: 6e-5 at
// radius 60). Edges whose input face lies on another placement keep the projection
static void seedPcurvesFromGroup(
    const FaceVectorType& faces,
    const Handle(Geom_CylindricalSurface)& surface
)
{
    EdgeVectorType edges;
    ModelRefine::boundaryEdges(faces, edges);
    TopTools_IndexedMapOfShape boundary;
    for (const auto& edge : edges) {
        boundary.Add(edge);
    }
    const gp_Ax3& frame = surface->Position();
    BRep_Builder builder;
    for (const auto& face : faces) {
        const Handle(Geom_CylindricalSurface) own = ownCylinder(face);
        if (own.IsNull() || std::fabs(own->Radius() - surface->Radius()) > Precision::Confusion()) {
            continue;
        }
        const gp_Ax3& ownFrame = own->Position();
        if (ownFrame.Location().Distance(frame.Location()) > Precision::Confusion()
            || !ownFrame.Direction().IsEqual(frame.Direction(), Precision::Angular())
            || !ownFrame.XDirection().IsEqual(frame.XDirection(), Precision::Angular())
            || ownFrame.Direct() != frame.Direct()) {
            continue;
        }
        for (TopExp_Explorer it(face, TopAbs_EDGE); it.More(); it.Next()) {
            const TopoDS_Edge& edge = TopoDS::Edge(it.Current());
            if (!boundary.Contains(edge) || BRep_Tool::Degenerated(edge)
                || BRep_Tool::IsClosed(edge, face)) {
                continue;
            }
            double first = 0.0, last = 0.0;
            const Handle(Geom2d_Curve) own2d = BRep_Tool::CurveOnSurface(edge, face, first, last);
            if (own2d.IsNull()) {
                continue;
            }
            // a copy: the face fix moves the merged face's pcurves in place, and the input face's
            // own curve object would move with it (review pr622-r4 T1: a seam-split tube's input
            // piece turned invalid, in the base feature and its saved file)
            const Handle(Geom2d_Curve) curve = Handle(Geom2d_Curve)::DownCast(own2d->Copy());
            builder.UpdateEdge(edge, curve, surface, TopLoc_Location(), BRep_Tool::Tolerance(edge));
            builder.Range(edge, surface, TopLoc_Location(), first, last);
        }
    }
}

TopoDS_Face FaceTypedCylinder::buildFace(const FaceVectorType& faces) const
{
    static TopoDS_Face dummy;
    std::vector<EdgeVectorType> boundaries;
    boundarySplit(faces, boundaries);
    if (boundaries.empty()) {
        return dummy;
    }

    // make wires
    std::vector<TopoDS_Wire> allWires;
    std::vector<EdgeVectorType>::iterator boundaryIt;
    for (boundaryIt = boundaries.begin(); boundaryIt != boundaries.end(); ++boundaryIt) {
        BRepLib_MakeWire wireMaker;
        EdgeVectorType::iterator it;
        for (it = (*boundaryIt).begin(); it != (*boundaryIt).end(); ++it) {
            wireMaker.Add(*it);
        }
        if (wireMaker.Error() != BRepLib_WireDone) {
            return dummy;
        }
        allWires.push_back(wireMaker.Wire());
    }
    if (allWires.empty()) {
        return dummy;
    }

    // Sort wires by size, that is, the innermost wire comes last
    std::stable_sort(allWires.begin(), allWires.end(), ModelRefine::WireSort());

    // Find outer boundary wires that cut the cylinder into segments. This will be the case f we
    // have removed the seam edges of a complete (360 degrees) cylindrical face
    Handle(Geom_CylindricalSurface) surface = getGeomCylinder(faces.at(0));
    if (surface.IsNull()) {
        return dummy;
    }
    surface = copyOfSurface(surface);
    std::vector<TopoDS_Wire> innerWires, encirclingWires;
    std::vector<TopoDS_Wire>::iterator wireIt;
    for (wireIt = allWires.begin(); wireIt != allWires.end(); ++wireIt) {
        if (wireEncirclesAxis(*wireIt, surface)) {
            encirclingWires.push_back(*wireIt);
        }
        else {
            innerWires.push_back(*wireIt);
        }
    }

    // Every branch builds on the pieces' own pcurves (seedPcurvesFromGroup(); the encircling ones
    // too since ops#1275). The face fix's curves on the new face can still lie off approximated
    // edges by more than their tolerance (BACKUP - FM Otw Plug #19's pair joined on its seam,
    // ops#1223: 1.4e-4 at 1.9e-5, a face BRepAlgoAPI_Check flags; the tee of ops#1275, two outer
    // boundaries: about 1e-6 of the radius, a refined up-to tool whose cut gives a second shell).
    // They are projected again and the tolerances raised to the exact gap; keptCylinderFace()
    // refuses a face that needs one past growthAllowed(), the group's tolerances put back
    auto onItsEdges = [&faces, &surface](const Tolerances& before, const TopoDS_Face& made) {
        TopoDS_Face face = withinOnePeriod(fixFace(made));
        if (!face.IsNull()) {
            reprojectOnFace(face);
            raiseToGaps(face);
        }
        return keptCylinderFace(faces, before, face, surface->Radius());
    };

    if (encirclingWires.empty()) {
        const Tolerances before(groupCompound(faces));
        seedPcurvesFromGroup(faces, surface);
        // We can use the result of the bounding box sort. First wire is the outer wire
        wireIt = allWires.begin();
        BRepBuilderAPI_MakeFace faceMaker(surface, *wireIt);
        if (!faceMaker.IsDone()) {
            return dummy;
        }

        // Add additional boundaries (inner wires).
        for (wireIt++; wireIt != allWires.end(); ++wireIt) {
            faceMaker.Add(*wireIt);
            if (!faceMaker.IsDone()) {
                return dummy;
            }
        }

        return onItsEdges(before, faceMaker.Face());
    }
    else {
        if (encirclingWires.size() != 2) {
            return dummy;
        }

        if (touchAtAVertex(encirclingWires.front(), encirclingWires.back())) {
            return dummy;
        }

        const Tolerances before(groupCompound(faces));
        seedPcurvesFromGroup(faces, surface);
        if (innerWires.empty()) {
            // We have just two outer boundaries
            BRepBuilderAPI_MakeFace faceMaker(surface, encirclingWires.front());
            if (!faceMaker.IsDone()) {
                return dummy;
            }
            faceMaker.Add(encirclingWires.back());
            if (!faceMaker.IsDone()) {
                return dummy;
            }

            return onItsEdges(before, faceMaker.Face());
        }
        else {
            // Add the inner wires first, because otherwise those that cut the seam edge will fail
            wireIt = innerWires.begin();
            BRepBuilderAPI_MakeFace faceMaker(surface, *wireIt, false);
            if (!faceMaker.IsDone()) {
                return dummy;
            }

            // Add additional boundaries (inner wires).
            for (wireIt++; wireIt != innerWires.end(); ++wireIt) {
                faceMaker.Add(*wireIt);
                if (!faceMaker.IsDone()) {
                    return dummy;
                }
            }

            // Add outer boundaries
            faceMaker.Add(encirclingWires.front());
            if (!faceMaker.IsDone()) {
                return dummy;
            }
            faceMaker.Add(encirclingWires.back());
            if (!faceMaker.IsDone()) {
                return dummy;
            }

            return onItsEdges(before, faceMaker.Face());
        }
    }
}

void FaceTypedCylinder::boundarySplit(
    const FaceVectorType& facesIn,
    std::vector<EdgeVectorType>& boundariesOut
) const
{
    // normal edges.
    EdgeVectorType normalEdges;
    ModelRefine::boundaryEdges(facesIn, normalEdges);

    std::list<TopoDS_Edge> sortedEdges;
    std::copy(normalEdges.begin(), normalEdges.end(), back_inserter(sortedEdges));

    while (!sortedEdges.empty()) {
        TopoDS_Vertex destination = TopExp::FirstVertex(sortedEdges.back(), Standard_True);
        TopoDS_Vertex lastVertex = TopExp::LastVertex(sortedEdges.back(), Standard_True);
        bool closedSignal(false);
        std::list<TopoDS_Edge> boundary;
        boundary.push_back(sortedEdges.back());
        sortedEdges.pop_back();

        if (destination.IsSame(lastVertex)) {
            // Single circular edge
            closedSignal = true;
        }
        else {
            std::list<TopoDS_Edge>::iterator sortedIt;
            for (sortedIt = sortedEdges.begin(); sortedIt != sortedEdges.end();) {
                TopoDS_Vertex currentVertex = TopExp::FirstVertex(*sortedIt, Standard_True);

                // Seam edges lie on top of each other. i.e. same. and we remove every match from
                // the list so we don't actually ever compare the same edge.
                if ((*sortedIt).IsSame(boundary.back())) {
                    ++sortedIt;
                    continue;
                }
                if (lastVertex.IsSame(currentVertex)) {
                    boundary.push_back(*sortedIt);
                    lastVertex = TopExp::LastVertex(*sortedIt, Standard_True);
                    if (lastVertex.IsSame(destination)) {
                        closedSignal = true;
                        sortedEdges.erase(sortedIt);
                        break;
                    }
                    sortedEdges.erase(sortedIt);
                    sortedIt = sortedEdges.begin();
                    continue;
                }
                ++sortedIt;
            }
        }
        if (closedSignal) {
            EdgeVectorType temp;
            std::copy(boundary.begin(), boundary.end(), std::back_inserter(temp));
            boundariesOut.push_back(temp);
        }
    }
}

FaceTypedCylinder& ModelRefine::getCylinderObject()
{
    static FaceTypedCylinder object;
    return object;
}

/////////////////////////////////////////////////////////////////////////////////////////////////////////

// Cones, tori and spheres (ops#931). Two adjacent faces on one such surface stayed two faces: a
// chamfer's cone after a mirror fuse, a revolve's cone cut across its seam, a fillet's torus in two
// pieces. Onshape has one face there. Faces are grouped by the surface in space (an axis in either
// direction: two rounds of one full round sweep the same torus about opposite axes), and the merged
// face is built on a copy of the first face's surface from the group's boundary, as the cylinder's.
// A group is left as it is unless the merged face is valid and has the group's area.
static double curveOnSurfaceGap(
    const Handle(Geom_Curve) & curve,
    const TopLoc_Location& location,
    double first,
    double last,
    const Handle(Geom2d_Curve) & curve2d,
    const Handle(Geom_Surface) & surface,
    const TopLoc_Location& where,
    double first2d,
    double last2d
);

namespace
{

double faceArea(const TopoDS_Shape& shape)
{
    GProp_GProps props;
    BRepGProp::SurfaceProperties(shape, props);
    return props.Mass();
}

// A free-form face's area by the readouts' adaptive integration (ops#1044). OCCT's default
// integration of a B-spline wall is 1e-7 to 4e-6 off, and differently for a face and for its
// pieces when they cover other knot spans: a right merge of the two halves of a wall split across
// its u knots then differed from the halves by 3 times the allowance. Adaptive, they agree to 1e-12
double readoutFaceArea(const TopoDS_Shape& shape)
{
    return Part::MassProperties::readoutArea(shape);
}

// The slack of a face's boundary in an area comparison (ops#1044): the sum over its edges (those
// in `only`, if given) of the gap between the edge's curve on this face and its 3D curve, times the
// edge's length. A face's area is integrated inside its curves on the surface. An approximated edge
// (a fillet's, an intersection's) has its curve there a little off its 3D curve, well inside its
// tolerance, and a merged face built on a copy of the surface gets its curves projected again, so
// the areas of a right merge differ by about this much. The curve is the one on this very face,
// with its location: such edges carry older curves on other copies of the surface. Negative where
// a gap cannot be read or exceeds the edge's tolerance
double boundarySlack(const TopoDS_Face& face, const TopTools_IndexedMapOfShape* only)
{
    TopLoc_Location where;
    const Handle(Geom_Surface) surface = BRep_Tool::Surface(face, where);
    if (surface.IsNull()) {
        return -1.0;
    }
    double slack = 0.0;
    for (TopExp_Explorer it(face, TopAbs_EDGE); it.More(); it.Next()) {
        const TopoDS_Edge& edge = TopoDS::Edge(it.Current());
        if (BRep_Tool::Degenerated(edge) || (only && !only->Contains(edge))) {
            continue;
        }
        TopLoc_Location location;
        double first = 0.0, last = 0.0;
        const Handle(Geom_Curve) curve = BRep_Tool::Curve(edge, location, first, last);
        double first2d = 0.0, last2d = 0.0;
        const Handle(Geom2d_Curve) curve2d = BRep_Tool::CurveOnSurface(edge, face, first2d, last2d);
        if (curve.IsNull() || curve2d.IsNull()) {
            return -1.0;
        }
        const double gap = curveOnSurfaceGap(
            curve, location, first, last, curve2d, surface, where, first2d, last2d
        );
        if (gap > BRep_Tool::Tolerance(edge)) {
            return -1.0;  // unreadable (1e100) or loose: no allowance for it
        }
        if (gap > 0.0) {
            slack += gap * GCPnts_AbscissaPoint::Length(BRepAdaptor_Curve(edge));
        }
    }
    return slack;
}

// The largest distance between an edge's 3D curve and its curve on the face, by OCCT's optimizing
// check (BRepLib_CheckCurveOnSurface, what BRepAlgoAPI_Check reports as InvalidCurveOnSurface), not
// at sample points; negative where it cannot be read
double exactCurveOnSurfaceGap(const TopoDS_Edge& edge, const TopoDS_Face& face)
{
    BRepLib_CheckCurveOnSurface check(edge, face);
    check.Perform();
    return check.IsDone() ? check.MaxDistance() : -1.0;
}

// On a face built on a surface of its own (reframedSphereFace()) each edge's curve on the face is
// the face fix's projection, which lies well off the edge between its sample points (review
// pr620-r1 T1: 1.6e-5 off a fillet corner's circle near its ends, 1.5e-6 at nine even samples).
// Each is projected again to 1e-9, moved by whole periods to start where the old one did, and kept
// only where the exact check reads it closer than the old one. Seam edges are left as they are
void reprojectOnFace(const TopoDS_Face& face)
{
    const Handle(Geom_Surface) surface = BRep_Tool::Surface(face);
    if (surface.IsNull()) {
        return;
    }
    BRep_Builder builder;
    for (TopExp_Explorer it(face, TopAbs_EDGE); it.More(); it.Next()) {
        const TopoDS_Edge& edge = TopoDS::Edge(it.Current());
        if (BRep_Tool::Degenerated(edge) || BRep_Tool::IsClosed(edge, face)) {
            continue;
        }
        double first = 0.0, last = 0.0;
        const Handle(Geom_Curve) curve = BRep_Tool::Curve(edge, first, last);
        double first2d = 0.0, last2d = 0.0;
        const Handle(Geom2d_Curve) old2d = BRep_Tool::CurveOnSurface(edge, face, first2d, last2d);
        if (curve.IsNull() || old2d.IsNull()) {
            continue;
        }
        const double oldGap = exactCurveOnSurfaceGap(edge, face);
        if (oldGap < 0.0) {
            continue;
        }
        double reached = 1e-9;
        const Handle(Geom2d_Curve) new2d
            = GeomProjLib::Curve2d(curve, first, last, surface, reached);
        if (new2d.IsNull()) {
            continue;
        }
        const gp_Pnt2d was = old2d->Value(first2d);
        const gp_Pnt2d now = new2d->Value(first);
        gp_Vec2d shift(0.0, 0.0);
        if (surface->IsUPeriodic()) {
            const double period = surface->UPeriod();
            shift.SetX(period * std::round((was.X() - now.X()) / period));
        }
        if (surface->IsVPeriodic()) {
            const double period = surface->VPeriod();
            shift.SetY(period * std::round((was.Y() - now.Y()) / period));
        }
        if (shift.Magnitude() > 0.0) {
            new2d->Translate(shift);
        }
        const double tolerance = BRep_Tool::Tolerance(edge);
        builder.UpdateEdge(edge, new2d, face, tolerance);
        builder.Range(edge, face, first, last);
        const double newGap = exactCurveOnSurfaceGap(edge, face);
        if (newGap < 0.0 || newGap >= oldGap) {
            builder.UpdateEdge(edge, old2d, face, tolerance);
            builder.Range(edge, face, first2d, last2d);
        }
    }
}

// The edge's tolerance (its vertices' at least as much) raised to its gap on the face by the exact
// check, a hair over it so a check that reads the same maximum again passes. Tolerances only grow
// (UpdateTolerance); an unreadable gap, or one past 1, is left as it is
bool raiseToGap(const TopoDS_Edge& edge, const TopoDS_Face& face)
{
    const double measured = exactCurveOnSurfaceGap(edge, face);
    const double gap = measured * (1.0 + 1e-3);
    if (measured < 0.0 || gap <= BRep_Tool::Tolerance(edge) || gap > 1.0) {
        return false;
    }
    BRep_Builder builder;
    builder.UpdateEdge(edge, gap);
    for (TopExp_Explorer xv(edge, TopAbs_VERTEX); xv.More(); xv.Next()) {
        builder.UpdateVertex(TopoDS::Vertex(xv.Current()), gap);
    }
    return true;
}

// Each edge of the face whose curve on the face lies off its 3D curve by more than its tolerance
// gets that gap as its tolerance (its vertices at least as much), by the exact check (review
// pr620-r1 T1: boundarySlack()'s nine samples read a tenth of the gap, and the face failed
// BRepAlgoAPI_Check). Tolerances only grow; an unreadable gap is left for coversGroup() to refuse
// True when one was raised
bool raiseToGaps(const TopoDS_Face& face)
{
    bool raised = false;
    if (BRep_Tool::Surface(face).IsNull()) {
        return raised;
    }
    for (TopExp_Explorer it(face, TopAbs_EDGE); it.More(); it.Next()) {
        const TopoDS_Edge& edge = TopoDS::Edge(it.Current());
        if (BRep_Tool::Degenerated(edge)) {
            continue;
        }
        raised = raiseToGap(edge, face) || raised;
    }
    return raised;
}

// The merged face covers the group: the same area, within 1e-7 of it plus the slack of the
// group's boundary edges on their own faces and on the merged face (ops#1044). Exact edges add
// nothing. The slack is capped at 1e-4 of the area, so a face built on the complement of a
// periodic surface is still caught. On the merged face the tolerance test of boundarySlack()
// cannot refuse (the face fix has already raised its edges' tolerances to cover their curves):
// there the cap is the guard
bool coversGroupBy(const FaceVectorType& faces, const TopoDS_Face& face, double (*areaOf)(const TopoDS_Shape&))
{
    double area = 0.0;
    for (const auto& f : faces) {
        area += areaOf(f);
    }
    const double difference = std::fabs(areaOf(face) - area);
    const double allowed = 1e-7 * area + Precision::Confusion();
    if (difference <= allowed) {
        return true;
    }
    EdgeVectorType edges;
    ModelRefine::boundaryEdges(faces, edges);
    TopTools_IndexedMapOfShape boundary;
    for (const auto& edge : edges) {
        boundary.Add(edge);
    }
    double slack = boundarySlack(face, nullptr);
    if (slack < 0.0) {
        return false;
    }
    for (const auto& f : faces) {
        const double own = boundarySlack(f, &boundary);
        if (own < 0.0) {
            return false;
        }
        slack += own;
    }
    return difference <= allowed + std::min(slack, 1e-4 * area);
}

// By OCCT's default integration first, as before; a face it refuses is read again by the readouts'
// adaptive integration (readoutFaceArea()). On a torus bounded by approximated edges the default is
// off by more than the slack: BACKUP - FM Otw Plug #19 (ops#1223), a round cut through by a pocket
// in two faces meeting on the seam, merged to a face 4e-7 of the area short by the default and
// 2e-10 off adaptively. Only refused faces pay for the adaptive reading. A face accepted only by it
// must also have every edge on it within the edge's tolerance by the exact check (the Boolean
// checker's measure): the default's refusal also caught faces whose curves lie off their edges, and
// two equal tori 8 apart, fused, merged into faces BRepAlgoAPI_Check flags (cycle on cbab11238b,
// RefineConeTorusSphereTest.testEqualToriWithOtherCentresStayApart)
bool coversGroup(const FaceVectorType& faces, const TopoDS_Face& face, double (*areaOf)(const TopoDS_Shape&))
{
    if (coversGroupBy(faces, face, areaOf)) {
        return true;
    }
    if (areaOf != &faceArea || !coversGroupBy(faces, face, readoutFaceArea)) {
        return false;
    }
    for (TopExp_Explorer it(face, TopAbs_EDGE); it.More(); it.Next()) {
        const TopoDS_Edge& edge = TopoDS::Edge(it.Current());
        if (BRep_Tool::Degenerated(edge)) {
            continue;
        }
        const double gap = exactCurveOnSurfaceGap(edge, face);
        if (gap < 0.0 || gap > BRep_Tool::Tolerance(edge)) {
            return false;
        }
    }
    return true;
}

// The face's oriented normal at (u, v), or a null vector where the surface is singular
gp_Vec orientedNormal(const TopoDS_Face& face, double u, double v, gp_Pnt& point)
{
    BRepAdaptor_Surface surface(face);
    gp_Vec du, dv;
    surface.D1(u, v, point, du, dv);
    gp_Vec normal = du.Crossed(dv);
    if (normal.Magnitude() <= Precision::Confusion() * Precision::Confusion()) {
        return {};
    }
    normal.Normalize();
    return face.Orientation() == TopAbs_REVERSED ? normal.Reversed() : normal;
}

// A point inside the face and its oriented normal there, from an 8 x 8 grid over its parameter
// range; false where no point of the grid is inside
bool interiorPoint(const TopoDS_Face& face, gp_Pnt& point, gp_Vec& normal)
{
    Standard_Real u0 = 0.0, u1 = 0.0, v0 = 0.0, v1 = 0.0;
    BRepTools::UVBounds(face, u0, u1, v0, v1);
    for (int i = 1; i < 8; ++i) {
        for (int j = 1; j < 8; ++j) {
            const double u = u0 + (u1 - u0) * i / 8.0;
            const double v = v0 + (v1 - v0) * j / 8.0;
            BRepClass_FaceClassifier classifier(face, gp_Pnt2d(u, v), Precision::PConfusion());
            if (classifier.State() != TopAbs_IN) {
                continue;
            }
            normal = orientedNormal(face, u, v, point);
            if (normal.Magnitude() > 0.5) {
                return true;
            }
        }
    }
    return false;
}

// The parameter moved by whole periods into [first, last], where it can be
double intoRange(double value, double first, double last, bool periodic, double period)
{
    if (!periodic || period <= 0.0) {
        return value;
    }
    while (value < first - Precision::PConfusion()) {
        value += period;
    }
    while (value > last + Precision::PConfusion()) {
        value -= period;
    }
    return value;
}

enum class Side
{
    Same,      // the merged face covers each checked point of the group, facing the same way
    Opposite,   // it covers them all, facing the other way
    Unknown,    // it misses one, or faces some each way
    Unchecked   // no point of the group could be checked
};

// Which way the merged face lies on the group (ops#1051): a point inside each face of the group
// must be inside the merged face, and the oriented normals there compared. The face bounded by
// the group's wires run the other way is the complement on a closed surface, or the same region
// facing the other way
Side sideOnGroup(const FaceVectorType& faces, const TopoDS_Face& face)
{
    const Handle(Geom_Surface) surface = BRep_Tool::Surface(face);
    if (surface.IsNull()) {
        return Side::Unknown;
    }
    ShapeAnalysis_Surface analysis(surface);
    Standard_Real u0 = 0.0, u1 = 0.0, v0 = 0.0, v1 = 0.0;
    BRepTools::UVBounds(face, u0, u1, v0, v1);
    int same = 0;
    int opposite = 0;
    for (const auto& f : faces) {
        gp_Pnt point;
        gp_Vec normal;
        if (!interiorPoint(f, point, normal)) {
            continue;
        }
        gp_Pnt2d uv = analysis.ValueOfUV(point, Precision::Confusion());
        if (analysis.Gap() > Precision::Confusion()) {
            return Side::Unknown;
        }
        const double u = intoRange(uv.X(), u0, u1, surface->IsUPeriodic(),
                                   surface->IsUPeriodic() ? surface->UPeriod() : 0.0);
        const double v = intoRange(uv.Y(), v0, v1, surface->IsVPeriodic(),
                                   surface->IsVPeriodic() ? surface->VPeriod() : 0.0);
        BRepClass_FaceClassifier classifier(face, gp_Pnt2d(u, v), Precision::PConfusion());
        if (classifier.State() != TopAbs_IN) {
            return Side::Unknown;
        }
        gp_Pnt on;
        const gp_Vec there = orientedNormal(face, u, v, on);
        if (there.Magnitude() < 0.5) {
            return Side::Unknown;
        }
        (there.Dot(normal) > 0.0 ? same : opposite)++;
    }
    if (same > 0 && opposite == 0) {
        return Side::Same;
    }
    if (opposite > 0 && same == 0) {
        return Side::Opposite;
    }
    return same == 0 && opposite == 0 ? Side::Unchecked : Side::Unknown;
}

// The merged face's centre of mass is the group's, within 1e-3 of the square root of the area
// (ops#1051): a complement of the same area has its centre a radius or so away, and a right merge
// differs by the boundary slack coversGroup() allows
bool sameCentre(const FaceVectorType& faces, const TopoDS_Face& face)
{
    GProp_GProps group;
    for (const auto& f : faces) {
        GProp_GProps props;
        BRepGProp::SurfaceProperties(f, props);
        group.Add(props);
    }
    if (group.Mass() <= 0.0) {
        return false;
    }
    GProp_GProps merged;
    BRepGProp::SurfaceProperties(face, merged);
    const double allowed = 1e-3 * std::sqrt(group.Mass()) + Precision::Confusion();
    return group.CentreOfMass().Distance(merged.CentreOfMass()) <= allowed;
}

enum class Revolved
{
    Cone,
    Torus,
    Sphere
};

// The face's elementary surface (a trimmed one's basis), or null
Handle(Geom_ElementarySurface) elementarySurface(const TopoDS_Face& face)
{
    Handle(Geom_Surface) surface = BRep_Tool::Surface(face);
    Handle(Geom_RectangularTrimmedSurface)
        trimmed = Handle(Geom_RectangularTrimmedSurface)::DownCast(surface);
    if (!trimmed.IsNull()) {
        surface = trimmed->BasisSurface();
    }
    return Handle(Geom_ElementarySurface)::DownCast(surface);
}

bool sameAxisLine(const gp_Ax1& one, const gp_Ax1& two)
{
    return one.IsCoaxial(two, Precision::Angular(), Precision::Confusion())
        || one.IsCoaxial(two.Reversed(), Precision::Angular(), Precision::Confusion());
}

bool sameLength(double one, double two)
{
    return std::fabs(one - two) <= Precision::Confusion();
}

bool revolvedEqual(Revolved kind, const TopoDS_Face& faceOne, const TopoDS_Face& faceTwo)
{
    switch (kind) {
        case Revolved::Cone: {
            auto one = Handle(Geom_ConicalSurface)::DownCast(elementarySurface(faceOne));
            auto two = Handle(Geom_ConicalSurface)::DownCast(elementarySurface(faceTwo));
            if (one.IsNull() || two.IsNull()) {
                return false;
            }
            // one double cone in space: the apex, the axis line and the half angle
            const gp_Cone c1 = one->Cone();
            const gp_Cone c2 = two->Cone();
            return c1.Apex().Distance(c2.Apex()) <= Precision::Confusion()
                && std::fabs(std::fabs(c1.SemiAngle()) - std::fabs(c2.SemiAngle()))
                <= Precision::Angular()
                && sameAxisLine(c1.Axis(), c2.Axis());
        }
        case Revolved::Torus: {
            auto one = Handle(Geom_ToroidalSurface)::DownCast(elementarySurface(faceOne));
            auto two = Handle(Geom_ToroidalSurface)::DownCast(elementarySurface(faceTwo));
            if (one.IsNull() || two.IsNull()) {
                return false;
            }
            const gp_Torus t1 = one->Torus();
            const gp_Torus t2 = two->Torus();
            return sameLength(t1.MajorRadius(), t2.MajorRadius())
                && sameLength(t1.MinorRadius(), t2.MinorRadius())
                && t1.Location().Distance(t2.Location()) <= Precision::Confusion()
                && sameAxisLine(t1.Axis(), t2.Axis());
        }
        case Revolved::Sphere: {
            auto one = Handle(Geom_SphericalSurface)::DownCast(elementarySurface(faceOne));
            auto two = Handle(Geom_SphericalSurface)::DownCast(elementarySurface(faceTwo));
            if (one.IsNull() || two.IsNull()) {
                return false;
            }
            return sameLength(one->Radius(), two->Radius())
                && one->Location().Distance(two->Location()) <= Precision::Confusion();
        }
    }
    return false;
}

// The UV range of a merged face stays within one period, as withinOnePeriod() for cylinders: in u
// for all three, in v too for a torus; a whole period only with a seam across it (withinThePeriod())
bool withinPeriods(const TopoDS_Face& face, Revolved kind)
{
    return withinThePeriod(face, true) && (kind != Revolved::Torus || withinThePeriod(face, false));
}

// `surface`: the surface to build on, or null for a copy of the first face's
TopoDS_Face buildRevolvedFaceOn(
    Revolved kind,
    const FaceVectorType& faces,
    const std::vector<EdgeVectorType>& boundaries,
    const Handle(Geom_ElementarySurface) & surface
)
{
    Handle(Geom_ElementarySurface) basis = surface;
    if (basis.IsNull()) {
        basis = elementarySurface(faces.at(0));
        if (basis.IsNull()) {
            return {};
        }
        basis = copyOfSurface(basis);
    }

    // The group's boundary without its degenerated edges (a cone's apex, a sphere's poles)
    std::vector<EdgeVectorType> kept;
    bool degenerated = false;
    for (const auto& boundary : boundaries) {
        bool all = true;
        bool some = false;
        for (const auto& edge : boundary) {
            const bool d = BRep_Tool::Degenerated(edge);
            all = all && d;
            some = some || d;
        }
        if (some && !all) {
            return {};  // a boundary running into an apex or a pole: not built here
        }
        degenerated = degenerated || some;
        if (!all) {
            kept.push_back(boundary);
        }
    }

    TopoDS_Face face;
    if (kept.empty()) {
        // No boundary but degenerated edges, or none at all: the group is the whole closed
        // surface (a sphere's or a torus' pieces). The surface's own face, on the first face's side
        if (kind == Revolved::Cone) {
            return {};
        }
        BRepBuilderAPI_MakeFace maker(basis, Precision::Confusion());
        if (!maker.IsDone()) {
            return {};
        }
        face = maker.Face();
        face.Orientation(faces.at(0).Orientation());
    }
    else {
        // A sphere cap round a pole (ops#1051): a hemisphere rounded over a rim in arcs is lunes
        // meeting at the pole. Their one other boundary, a wire round the axis, bounds the cap;
        // the face fix adds the pole and the seam
        bool cap = degenerated && kind == Revolved::Sphere && kept.size() == 1;
        if (cap) {
            // every degenerated edge at one and the same pole of the surface's frame (a group
            // with both poles is a lune; one with a degenerated edge elsewhere has its faces on
            // spheres of other frames)
            auto sphere = Handle(Geom_SphericalSurface)::DownCast(basis);
            const gp_Ax3 frame = sphere->Position();
            const gp_Vec up = gp_Vec(frame.Direction()) * sphere->Radius();
            const gp_Pnt north = frame.Location().Translated(up);
            const gp_Pnt south = frame.Location().Translated(-up);
            int atNorth = 0;
            int atSouth = 0;
            for (const auto& boundary : boundaries) {
                for (const auto& edge : boundary) {
                    if (!BRep_Tool::Degenerated(edge)) {
                        continue;
                    }
                    const TopoDS_Vertex vertex = TopExp::FirstVertex(edge);
                    const gp_Pnt point = BRep_Tool::Pnt(vertex);
                    const double tolerance = BRep_Tool::Tolerance(vertex) + Precision::Confusion();
                    if (point.Distance(north) <= tolerance) {
                        ++atNorth;
                    }
                    else if (point.Distance(south) <= tolerance) {
                        ++atSouth;
                    }
                    else {
                        cap = false;
                    }
                }
            }
            cap = cap && (atNorth == 0) != (atSouth == 0);
        }
        if (degenerated && !cap) {
            return {};  // a cap to an apex or a pole beside another boundary: not built here
        }
        std::vector<TopoDS_Wire> wires;
        for (const auto& boundary : kept) {
            BRepLib_MakeWire wireMaker;
            for (const auto& edge : boundary) {
                wireMaker.Add(edge);
            }
            if (wireMaker.Error() != BRepLib_WireDone) {
                return {};
            }
            wires.push_back(wireMaker.Wire());
        }
        std::stable_sort(wires.begin(), wires.end(), ModelRefine::WireSort());

        // Wires that go round the axis, or round a torus' tube, cut the surface into bands
        const gp_Ax3 frame = basis->Position();
        std::vector<TopoDS_Wire> inner, encircling;
        int roundAxis = 0;
        int roundTube = 0;
        for (const auto& wire : wires) {
            bool round = false;
            if (kind == Revolved::Torus) {
                const gp_Torus torus = Handle(Geom_ToroidalSurface)::DownCast(basis)->Torus();
                const double tube = wireTurn(wire, [&torus](const gp_Pnt& p, double& a) {
                    return angleAboutTube(torus, p, a);
                });
                if (std::fabs(tube) > std::numbers::pi) {
                    ++roundTube;
                    round = true;
                }
            }
            const double turn = wireTurn(wire, [&frame](const gp_Pnt& p, double& a) {
                return angleAbout(frame, p, a);
            });
            if (std::fabs(turn) > std::numbers::pi) {
                ++roundAxis;
                round = true;
            }
            (round ? encircling : inner).push_back(wire);
        }
        // the bands built: two wires round the axis (a cylinder's kind) or two round the tube (a
        // torus cut by two half planes of its axis), each going round one way only
        if (roundAxis > 0 && roundTube > 0) {
            return {};
        }
        if (cap && (encircling.size() != 1 || roundAxis != 1)) {
            return {};
        }
        // a band between two wires round the axis, as a cylinder's; a sphere's zones are not
        // built here
        if (!cap && !encircling.empty() && (encircling.size() != 2 || kind == Revolved::Sphere)) {
            return {};
        }
        // Two wires round the axis that touch at a vertex, as for a cylinder (touchAtAVertex(),
        // ops#1223 class T, ops#1297): a band whose one end circle is whole and whose other end is
        // notched up to it (BACKUP - FM Otw Plug #19: a pocket's two hyperbolas meeting on a cone's
        // end circle) is not merged; as two wires of a band the face came out invalid, or with
        // curves off its edges (review pr622-r1 T1: a cone notched at 135 degrees)
        if (!cap && encircling.size() == 2 && touchAtAVertex(encircling.front(), encircling.back())) {
            return {};
        }

        // The face from the wires as they run, or with each wire reversed (`reverse`). Which of
        // the two bounds the group depends on the orientation of the face the surface is copied
        // from and on the order of the group's forward and reversed pieces (ops#1051: a fillet's
        // torus in two pieces came out invalid with negative area as built, valid reversed;
        // ops#1122, NS88 Labyrinth #18: a round along one wall in two Forward faces on one torus)
        bool raised = false;  // the last attempt's raiseToGaps() raised a tolerance
        auto attempt = [&](bool reverse) -> TopoDS_Face {
            raised = false;
            auto run = [reverse](const TopoDS_Wire& wire) {
                return reverse ? TopoDS::Wire(wire.Reversed()) : wire;
            };
            std::vector<TopoDS_Wire> order;
            bool inside = true;
            if (cap) {
                // the wire's sense alone picks the side: MakeFace's own inside test turns a
                // wire round a sphere's axis to bound the cap away from the frame's south pole
                order.push_back(encircling.front());
                inside = false;
            }
            else if (encircling.empty()) {
                order = wires;
            }
            else {
                // the inner wires first, as for a cylinder: those across the seam fail otherwise
                order = inner;
                order.push_back(encircling.front());
                order.push_back(encircling.back());
                inside = false;
            }
            BRepBuilderAPI_MakeFace maker(basis, run(order.front()), inside);
            if (!maker.IsDone()) {
                return {};
            }
            for (std::size_t i = 1; i < order.size(); ++i) {
                maker.Add(run(order[i]));
                if (!maker.IsDone()) {
                    return {};
                }
            }
            TopoDS_Face built = fixFace(maker.Face());
            if (!built.IsNull()) {
                // every pcurve is the face fix's new projection, off its edge by more than the
                // edge's tolerance: on a surface of its own (reframedSphereFace()) 1.5e-6 against
                // 1e-7 on a fillet corner's octant (review pr620-r1 T1); on the group's own
                // cylinder, an approximated edge 1.4e-4 off at 1.9e-5 (BACKUP - FM Otw Plug #19's
                // pair joined on its seam, ops#1223). The curves are projected again, then each
                // edge's tolerance is raised to its measured gap, so coversGroup() reads the true
                // slack; the caller refuses growth past growthAllowed()
                reprojectOnFace(built);
                raised = raiseToGaps(built);
            }
            if (built.IsNull() || !withinPeriods(built, kind)
                || !BRepCheck_Analyzer(built).IsValid() || !coversGroup(faces, built)) {
                return {};
            }
            return built;
        };
        // The face must also lie where the group lies: on a closed surface the complement of the
        // group can have its area (a hemisphere's, half a torus'). It is turned to face as the
        // group does. The wires as they run come first, as always; there a face no point of the
        // group can be checked on is kept, as before. A try's face fix writes the tolerances it
        // raises into the group's own edges: they are put back before the next try, and a face
        // built the new ways (reversed, a cap) whose fix raised one of them past growthAllowed()
        // is refused. The seam and pole edges the fix adds to a cap come with its own 1e-5
        TopoDS_Compound group;
        BRep_Builder builder;
        builder.MakeCompound(group);
        for (const auto& f : faces) {
            builder.Add(group, f);
        }
        const Tolerances before(group);
        for (const bool reverse : {false, true}) {
            before.putBack();
            face = attempt(reverse);
            if (face.IsNull() || !sameCentre(faces, face)) {
                continue;
            }
            if ((reverse || cap || raised) && before.grew()) {
                continue;
            }
            switch (sideOnGroup(faces, face)) {
                case Side::Same:
                    return face;
                case Side::Opposite:
                    face.Reverse();
                    return face;
                case Side::Unchecked:
                    if (!reverse && !cap) {
                        return face;
                    }
                    break;
                case Side::Unknown:
                    break;
            }
        }
        before.putBack();
        return {};
    }
    if (face.IsNull() || !withinPeriods(face, kind) || !BRepCheck_Analyzer(face).IsValid()) {
        return {};
    }
    if (!coversGroup(faces, face)) {
        return {};
    }
    return face;
}

namespace
{
// The angle between a direction and the half great circle from `axis` through `towards` to minus
// `axis` (all unit vectors, `towards` square to `axis`)
double angleToHalfCircle(const gp_Vec& d, const gp_Vec& axis, const gp_Vec& towards)
{
    const double along = d.Dot(axis);
    const double out = d.Dot(towards);
    const double side = d.Dot(axis.Crossed(towards));
    if (out >= 0.0) {
        return std::asin(std::min(1.0, std::fabs(side)));
    }
    return std::acos(std::min(1.0, std::fabs(along)));
}
}  // namespace

// A sphere patch in pieces whose frame puts a pole on its boundary or its seam across it (ops#1223,
// class R): a fillet's corner sphere revolved about an axis through a corner of the patch, in two
// faces split along a quarter circle (Runner Clamp #10: three such corners, where Onshape has one
// face each). On the first face's frame the group is refused (a boundary running into a pole, a
// pole of another face's frame, a wire round the axis). The group is built instead on the same
// sphere framed with its axis square to the direction w from the centre to the group's centre of
// mass and its seam opposite w, as FilletFallback's cornerTool frames a corner. Of the axes square
// to w, the one farthest from the boundary is taken: the least angle from a boundary sample to
// either pole or to the seam's half circle is largest. The group is refused unless that angle is
// at least 10 degrees, so neither pole nor seam touches the patch. A quarter sphere in two octants
// (a 90-degree lune, ops#1344: its corners lie 90 degrees from w, and the 80-degree cone this
// replaces refused it) gets the axis w x corner, 45 degrees clear. A hemisphere's boundary holds
// every axis square to w and a sphere with a small hole crosses every seam, so both stay refused.
// The degenerated edges at the old poles are dropped from its boundary.
// Every check of the normal path applies; a face whose fix raised a tolerance of the group's past
// growthAllowed() is refused
TopoDS_Face reframedSphereFace(const FaceVectorType& faces, const std::vector<EdgeVectorType>& boundaries)
{
    auto sphere = Handle(Geom_SphericalSurface)::DownCast(elementarySurface(faces.at(0)));
    if (sphere.IsNull()) {
        return {};
    }
    GProp_GProps group;
    for (const auto& f : faces) {
        GProp_GProps props;
        BRepGProp::SurfaceProperties(f, props);
        group.Add(props);
    }
    const gp_Pnt centre = sphere->Location();
    if (group.Mass() <= 0.0) {
        return {};
    }
    const gp_Vec toMass(centre, group.CentreOfMass());
    if (toMass.Magnitude() < 1e-3 * sphere->Radius()) {
        return {};
    }
    const gp_Dir w(toMass);
    std::vector<EdgeVectorType> kept;
    std::vector<gp_Vec> samples;
    for (const auto& boundary : boundaries) {
        EdgeVectorType edges;
        for (const auto& edge : boundary) {
            if (BRep_Tool::Degenerated(edge)) {
                continue;
            }
            BRepAdaptor_Curve curve(edge);
            const double first = curve.FirstParameter();
            const double last = curve.LastParameter();
            constexpr int count = 8;
            for (int i = 0; i <= count; ++i) {
                const gp_Vec d(centre, curve.Value(first + i * (last - first) / count));
                if (d.Magnitude() < Precision::Confusion()) {
                    return {};
                }
                samples.push_back(d.Normalized());
            }
            edges.push_back(edge);
        }
        if (!edges.empty()) {
            kept.push_back(edges);
        }
    }
    if (kept.empty()) {
        return {};
    }
    // the axes square to w, a half turn of them (an axis and its opposite give the same poles and
    // seam), every degree
    const gp_Vec away = gp_Vec(w).Reversed();
    const gp_Dir any = w.IsParallel(gp::DZ(), 0.1) ? gp::DX() : gp::DZ();
    const gp_Vec e1 = gp_Vec(w).Crossed(gp_Vec(any)).Normalized();
    const gp_Vec e2 = gp_Vec(w).Crossed(e1);
    double bestClearance = -1.0;
    gp_Vec bestAxis = e1;
    constexpr int steps = 180;
    for (int k = 0; k < steps; ++k) {
        const double angle = k * std::numbers::pi / steps;
        const gp_Vec axis = e1 * std::cos(angle) + e2 * std::sin(angle);
        double clearance = std::numbers::pi;
        for (const auto& d : samples) {
            clearance = std::min(clearance, angleToHalfCircle(d, axis, away));
            if (clearance <= bestClearance) {
                break;
            }
        }
        if (clearance > bestClearance) {
            bestClearance = clearance;
            bestAxis = axis;
        }
    }
    if (bestClearance < 10.0 * std::numbers::pi / 180.0) {
        return {};
    }
    Handle(Geom_SphericalSurface) framed
        = new Geom_SphericalSurface(gp_Ax3(centre, gp_Dir(bestAxis), w.Reversed()), sphere->Radius());

    TopoDS_Compound compound;
    BRep_Builder builder;
    builder.MakeCompound(compound);
    for (const auto& f : faces) {
        builder.Add(compound, f);
    }
    const Tolerances before(compound);
    TopoDS_Face face = buildRevolvedFaceOn(Revolved::Sphere, faces, kept, framed);
    if (!face.IsNull() && before.grew()) {
        face.Nullify();
    }
    if (face.IsNull()) {
        before.putBack();
    }
    return face;
}

TopoDS_Face buildRevolvedFace(Revolved kind, const FaceVectorType& faces, const std::vector<EdgeVectorType>& boundaries)
{
    TopoDS_Face face = buildRevolvedFaceOn(kind, faces, boundaries, {});
    if (!face.IsNull()) {
        return face;
    }
    return kind == Revolved::Sphere ? reframedSphereFace(faces, boundaries) : face;
}

class FaceTypedRevolved: public FaceTypedBase
{
public:
    FaceTypedRevolved(GeomAbs_SurfaceType type, Revolved kind)
        : FaceTypedBase(type)
        , kind(kind)
    {}

    bool isEqual(const TopoDS_Face& faceOne, const TopoDS_Face& faceTwo) const override
    {
        try {
            return revolvedEqual(kind, faceOne, faceTwo);
        }
        catch (Standard_Failure&) {
            return false;
        }
    }

    GeomAbs_SurfaceType getType() const override
    {
        return surfaceType;
    }

    TopoDS_Face buildFace(const FaceVectorType& faces) const override
    {
        try {
            std::vector<EdgeVectorType> boundaries;
            boundarySplit(faces, boundaries);
            // every boundary edge in a closed boundary, else the group is left as it is
            EdgeVectorType edges;
            ModelRefine::boundaryEdges(faces, edges);
            std::size_t inBoundaries = 0;
            for (const auto& boundary : boundaries) {
                inBoundaries += boundary.size();
            }
            if (inBoundaries != edges.size()) {
                return {};
            }
            return buildRevolvedFace(kind, faces, boundaries);
        }
        catch (Standard_Failure&) {
            return {};
        }
    }

private:
    Revolved kind;
};

}  // namespace

static FaceTypedBase& getConeObject()
{
    static FaceTypedRevolved object(GeomAbs_Cone, Revolved::Cone);
    return object;
}

static FaceTypedBase& getTorusObject()
{
    static FaceTypedRevolved object(GeomAbs_Torus, Revolved::Torus);
    return object;
}

static FaceTypedBase& getSphereObject()
{
    static FaceTypedRevolved object(GeomAbs_Sphere, Revolved::Sphere);
    return object;
}

namespace
{
// The face's surface of revolution (a trimmed one's basis), or null
Handle(Geom_SurfaceOfRevolution) revolutionSurface(const TopoDS_Face& face)
{
    Handle(Geom_Surface) surface = BRep_Tool::Surface(face);
    Handle(Geom_RectangularTrimmedSurface)
        trimmed = Handle(Geom_RectangularTrimmedSurface)::DownCast(surface);
    if (!trimmed.IsNull()) {
        surface = trimmed->BasisSurface();
    }
    return Handle(Geom_SurfaceOfRevolution)::DownCast(surface);
}

// Two surfaces of revolution with the same parametrization: the same axis line and sense, and
// basis curves over the same range through the same points (nine samples). Curves on one are then
// curves on the other
bool sameRevolution(const Handle(Geom_SurfaceOfRevolution) & one, const Handle(Geom_SurfaceOfRevolution) & two)
{
    if (one.IsNull() || two.IsNull()) {
        return false;
    }
    if (one == two) {
        return true;
    }
    if (!one->Axis().IsCoaxial(two->Axis(), Precision::Angular(), Precision::Confusion())) {
        return false;
    }
    const Handle(Geom_Curve) c1 = one->BasisCurve();
    const Handle(Geom_Curve) c2 = two->BasisCurve();
    const double first = c1->FirstParameter();
    const double last = c1->LastParameter();
    if (Precision::IsInfinite(first) || Precision::IsInfinite(last)
        || std::fabs(first - c2->FirstParameter()) > Precision::PConfusion()
        || std::fabs(last - c2->LastParameter()) > Precision::PConfusion()) {
        return false;
    }
    constexpr int samples = 8;
    for (int i = 0; i <= samples; ++i) {
        const double t = first + i * (last - first) / samples;
        if (c1->Value(t).Distance(c2->Value(t)) > Precision::Confusion()) {
            return false;
        }
    }
    return true;
}

// The face's surface of linear extrusion (a trimmed one's basis) when its basis curve is a whole
// circle or ellipse (an elliptic cylinder, ops#1303 site U u2), else null. A trimmed basis curve is
// not taken: a copy of one piece's surface would keep its trim, and the other pieces' curves could
// fall outside it
Handle(Geom_SurfaceOfLinearExtrusion) extrusionSurface(const TopoDS_Face& face)
{
    Handle(Geom_Surface) surface = BRep_Tool::Surface(face);
    Handle(Geom_RectangularTrimmedSurface)
        trimmed = Handle(Geom_RectangularTrimmedSurface)::DownCast(surface);
    if (!trimmed.IsNull()) {
        surface = trimmed->BasisSurface();
    }
    const Handle(Geom_SurfaceOfLinearExtrusion) extrusion
        = Handle(Geom_SurfaceOfLinearExtrusion)::DownCast(surface);
    if (extrusion.IsNull()) {
        return {};
    }
    const Handle(Geom_Curve) basis = extrusion->BasisCurve();
    if (Handle(Geom_Circle)::DownCast(basis).IsNull() && Handle(Geom_Ellipse)::DownCast(basis).IsNull()) {
        return {};
    }
    return extrusion;
}

// Two such extrusions with the same parametrization: the same direction and sense, and basis
// curves through the same points at nine parameters round the period. Curves on one are then
// curves on the other. A basis moved along the direction, or turned in its plane, is another
// parametrization of the same surface, and is not taken
bool sameExtrusion(
    const Handle(Geom_SurfaceOfLinearExtrusion) & one,
    const Handle(Geom_SurfaceOfLinearExtrusion) & two
)
{
    if (one.IsNull() || two.IsNull()) {
        return false;
    }
    if (one == two) {
        return true;
    }
    if (!one->Direction().IsEqual(two->Direction(), Precision::Angular())) {
        return false;
    }
    const Handle(Geom_Curve) c1 = one->BasisCurve();
    const Handle(Geom_Curve) c2 = two->BasisCurve();
    constexpr int samples = 9;
    for (int i = 0; i < samples; ++i) {
        const double t = 2.0 * std::numbers::pi * i / samples;
        if (c1->Value(t).Distance(c2->Value(t)) > Precision::Confusion()) {
            return false;
        }
    }
    return true;
}

// Boundary loops that touch at a vertex, or one that passes a vertex twice (ops#1223 class T, as
// touchAtAVertex()): a band notched up to its other end's curve, whose one face would have a
// boundary that touches itself, or a bore's two loops chained through the notch's apex
// (notes/refine-classes-1223.md). Each vertex of a closed loop starts one of its edges
bool loopsTouch(const std::vector<EdgeVectorType>& loops)
{
    TopTools_IndexedMapOfShape starts;
    for (const auto& loop : loops) {
        for (const auto& edge : loop) {
            const TopoDS_Vertex start = TopExp::FirstVertex(edge, Standard_True);
            if (starts.Contains(start)) {
                return true;
            }
            starts.Add(start);
        }
    }
    return false;
}

// Pieces of one swept surface: a surface of revolution (ops#1334, FF1010 Case's Main Layer: a corner swept about an
// axis from a circle whose plane holds the axis and whose centre is not farther from it than its
// radius, so not a torus; in 45-degree sectors meeting the axis at an apex edge, and slivers a cut
// split off them). The uniter had no type for this surface, so the pieces stayed apart where
// Onshape has one face. Faces on surfaces with the same parametrization (sameRevolution()) are
// equal; a group is built on a copy of the first face's surface, every boundary edge (the apex's
// degenerated edges too) taking the curve it has on its own face, which is a curve on the copy.
// The face must stay within one period in u, be valid, cover the group's area, have the group's
// centre and lie on the group, as the revolved kinds' faces; a face whose fix raised a tolerance
// of the group's past growthAllowed() is refused. Or an extrusion of a whole circle or ellipse off
// its normal, an elliptic cylinder (ops#1303 site U u2, FGF Mesh Revised #18: a pipe's bore whose
// wall OCCT left in two faces split on the surface's seam, one face in Onshape), the same way with
// sameExtrusion(); its loops must not touch (loopsTouch(), class T)
template<class Surface>
class FaceTypedSwept: public FaceTypedBase
{
public:
    using SurfaceOf = Handle(Surface) (*)(const TopoDS_Face&);
    using Same = bool (*)(const Handle(Surface)&, const Handle(Surface)&);

    FaceTypedSwept(GeomAbs_SurfaceType type, SurfaceOf surfaceOf, Same same, bool touchRefused)
        : FaceTypedBase(type)
        , surfaceOf(surfaceOf)
        , same(same)
        , touchRefused(touchRefused)
    {}

    bool isEqual(const TopoDS_Face& faceOne, const TopoDS_Face& faceTwo) const override
    {
        try {
            return same(surfaceOf(faceOne), surfaceOf(faceTwo));
        }
        catch (Standard_Failure&) {
            return false;
        }
    }

    GeomAbs_SurfaceType getType() const override
    {
        return surfaceType;
    }

    TopoDS_Face buildFace(const FaceVectorType& faces) const override
    {
        TopoDS_Compound group;
        BRep_Builder builder;
        builder.MakeCompound(group);
        for (const auto& f : faces) {
            builder.Add(group, f);
        }
        const Tolerances before(group);
        Handle(Geom_Surface) surface;
        TopTools_IndexedMapOfShape seeded;
        try {
            TopoDS_Face face = build(faces, before, surface, seeded);
            if (!face.IsNull() && !before.grew()) {
                return face;
            }
        }
        catch (Standard_Failure&) {
        }
        before.putBack();
        // the curves put on the copy go again: the group's edges are the input's
        for (int index = 1; index <= seeded.Extent(); ++index) {
            const TopoDS_Edge& edge = TopoDS::Edge(seeded(index));
            builder.UpdateEdge(
                edge,
                Handle(Geom2d_Curve)(),
                surface,
                TopLoc_Location(),
                BRep_Tool::Tolerance(edge)
            );
        }
        return {};
    }

private:
    SurfaceOf surfaceOf;
    Same same;
    bool touchRefused;

    // A pole edge's curve on the copy surface and its range, as put back after a refused face
    struct PoleCurve
    {
        TopoDS_Edge edge;
        Handle(Geom2d_Curve) curve;
        double from = 0.0;
        double to = 0.0;
    };

    // The u interval a degenerated edge's curve on `surface` spans (u at its two ends, low first)
    static bool poleSpan(
        const TopoDS_Edge& edge,
        const Handle(Geom_Surface) & surface,
        std::pair<double, double>& span
    )
    {
        double from = 0.0, to = 0.0;
        const Handle(Geom2d_Curve) curve
            = BRep_Tool::CurveOnSurface(edge, surface, TopLoc_Location(), from, to);
        if (curve.IsNull()) {
            return false;
        }
        span = std::minmax(curve->Value(from).X(), curve->Value(to).X());
        return true;
    }

    // ops#1334: ShapeFix_Wire's FixShifted moves the curves of a piece lying a period off the
    // merged face's range (degenerated edges left alone), and FixLacking closes the gap left at that
    // piece's pole (a degenerated boundary edge) with a new degenerated edge, while the other
    // pieces' poles are kept. Which pole is new follows the pieces' order (a pipe's hole round at a
    // sharp bend, swept one way or the other), and a kept and a new pole edge differ (centre of
    // mass, name). Each new pole edge is replaced by the one group pole the face lacks at the same
    // vertex over the same u interval, which takes the new edge's curve on the face; `changed`
    // gets each such pole's curve as it was, for putBackPoles() if the face is refused. The face
    // as fixed, unchanged, when a new pole has no single such partner; null for a null face
    static TopoDS_Face ownPoles(
        const EdgeVectorType& edges,
        const Handle(Geom_Surface) & surface,
        const TopoDS_Face& face,
        std::vector<PoleCurve>& changed
    )
    {
        if (face.IsNull()) {
            return face;
        }
        TopTools_IndexedMapOfShape boundary;
        std::vector<TopoDS_Edge> poles;  // the group's own
        for (const auto& edge : edges) {
            boundary.Add(edge);
            if (BRep_Tool::Degenerated(edge)) {
                poles.push_back(edge);
            }
        }
        TopTools_IndexedMapOfShape kept;
        TopExp::MapShapes(face, TopAbs_EDGE, kept);
        constexpr double same = 1e-7;
        std::vector<std::pair<TopoDS_Edge, TopoDS_Edge>> pairs;  // new edge, group pole
        TopTools_IndexedMapOfShape taken;
        for (TopExp_Explorer it(face, TopAbs_EDGE); it.More(); it.Next()) {
            const TopoDS_Edge& edge = TopoDS::Edge(it.Current());
            if (!BRep_Tool::Degenerated(edge) || boundary.Contains(edge)) {
                continue;
            }
            std::pair<double, double> span;
            if (!poleSpan(edge, surface, span)) {
                return face;
            }
            const TopoDS_Edge* own = nullptr;
            int partners = 0;
            for (const auto& pole : poles) {
                std::pair<double, double> poleAt;
                if (kept.Contains(pole) || taken.Contains(pole)
                    || !TopExp::FirstVertex(pole).IsSame(TopExp::FirstVertex(edge))
                    || !poleSpan(pole, surface, poleAt)
                    || std::fabs(poleAt.first - span.first) > same
                    || std::fabs(poleAt.second - span.second) > same) {
                    continue;
                }
                own = &pole;
                ++partners;
            }
            if (partners != 1) {
                return face;
            }
            taken.Add(*own);
            pairs.emplace_back(edge, *own);
        }
        if (pairs.empty()) {
            return face;
        }
        Handle(ShapeBuild_ReShape) reshape = new ShapeBuild_ReShape();
        BRep_Builder builder;
        for (const auto& [edge, own] : pairs) {
            PoleCurve before;
            before.edge = own;
            before.curve = BRep_Tool::CurveOnSurface(
                own,
                surface,
                TopLoc_Location(),
                before.from,
                before.to
            );
            double from = 0.0, to = 0.0;
            const Handle(Geom2d_Curve) curve = BRep_Tool::CurveOnSurface(edge, face, from, to);
            if (curve.IsNull()) {
                putBackPoles(changed, surface);
                return face;
            }
            changed.push_back(before);
            builder.UpdateEdge(
                own,
                Handle(Geom2d_Curve)::DownCast(curve->Copy()),
                surface,
                TopLoc_Location(),
                BRep_Tool::Tolerance(own)
            );
            builder.Range(own, surface, TopLoc_Location(), from, to);
            reshape->Replace(edge.Oriented(TopAbs_FORWARD), own.Oriented(TopAbs_FORWARD));
        }
        const TopoDS_Shape result = reshape->Apply(face);
        if (result.IsNull() || result.ShapeType() != TopAbs_FACE) {
            putBackPoles(changed, surface);
            return face;
        }
        return TopoDS::Face(result);
    }

    // The pole curves ownPoles() replaced, put back as they were (the seeded ones)
    static void putBackPoles(std::vector<PoleCurve>& changed, const Handle(Geom_Surface) & surface)
    {
        BRep_Builder builder;
        for (const auto& pole : changed) {
            builder.UpdateEdge(
                pole.edge,
                pole.curve,
                surface,
                TopLoc_Location(),
                BRep_Tool::Tolerance(pole.edge)
            );
            if (!pole.curve.IsNull()) {
                builder.Range(pole.edge, surface, TopLoc_Location(), pole.from, pole.to);
            }
        }
        changed.clear();
    }

    TopoDS_Face build(
        const FaceVectorType& faces,
        const Tolerances& before,
        Handle(Geom_Surface) & copy,
        TopTools_IndexedMapOfShape& seeded
    ) const
    {
        const Handle(Surface) first = surfaceOf(faces.at(0));
        if (first.IsNull()) {
            return {};
        }
        std::vector<EdgeVectorType> boundaries;
        boundarySplit(faces, boundaries);
        EdgeVectorType edges;
        ModelRefine::boundaryEdges(faces, edges);
        std::size_t inBoundaries = 0;
        for (const auto& boundary : boundaries) {
            inBoundaries += boundary.size();
        }
        if (boundaries.empty() || inBoundaries != edges.size()) {
            return {};
        }
        if (touchRefused && loopsTouch(boundaries)) {
            return {};
        }
        const Handle(Surface) surface = Handle(Surface)::DownCast(first->Copy());
        copy = surface;

        // each boundary edge's curve on its own face, put on the copy
        TopTools_IndexedMapOfShape boundary;
        for (const auto& edge : edges) {
            boundary.Add(edge);
        }
        BRep_Builder builder;
        for (const auto& face : faces) {
            if (!same(surfaceOf(face), first)) {
                return {};
            }
            for (TopExp_Explorer it(face, TopAbs_EDGE); it.More(); it.Next()) {
                const TopoDS_Edge& edge = TopoDS::Edge(it.Current());
                if (!boundary.Contains(edge) || seeded.Contains(edge)) {
                    continue;
                }
                if (BRep_Tool::IsClosed(edge, face)) {
                    return {};  // a seam of a piece on the group's boundary: not built here
                }
                double from = 0.0, to = 0.0;
                const Handle(Geom2d_Curve) curve = BRep_Tool::CurveOnSurface(edge, face, from, to);
                if (curve.IsNull()) {
                    return {};
                }
                // a copy: the face fix moves the new face's curves in place, and the piece's own
                // curve must stay where it is (review pr622-r4 T1)
                builder.UpdateEdge(
                    edge,
                    Handle(Geom2d_Curve)::DownCast(curve->Copy()),
                    surface,
                    TopLoc_Location(),
                    BRep_Tool::Tolerance(edge)
                );
                builder.Range(edge, surface, TopLoc_Location(), from, to);
                seeded.Add(edge);
            }
        }
        if (seeded.Extent() != boundary.Extent()) {
            return {};
        }

        std::vector<TopoDS_Wire> wires;
        for (const auto& loop : boundaries) {
            BRepLib_MakeWire wireMaker;
            for (const auto& edge : loop) {
                wireMaker.Add(edge);
            }
            if (wireMaker.Error() != BRepLib_WireDone) {
                return {};
            }
            wires.push_back(wireMaker.Wire());
        }
        std::stable_sort(wires.begin(), wires.end(), ModelRefine::WireSort());

        // the wires as they run, or each reversed: which bounds the group depends on the pieces'
        // orientations, as for the revolved kinds (buildRevolvedFaceOn())
        for (const bool reverse : {false, true}) {
            before.putBack();
            auto run = [reverse](const TopoDS_Wire& wire) {
                return reverse ? TopoDS::Wire(wire.Reversed()) : wire;
            };
            BRepBuilderAPI_MakeFace maker(surface, run(wires.front()), true);
            if (!maker.IsDone()) {
                continue;
            }
            bool done = true;
            for (std::size_t i = 1; i < wires.size() && done; ++i) {
                maker.Add(run(wires[i]));
                done = maker.IsDone();
            }
            if (!done) {
                continue;
            }
            std::vector<PoleCurve> changed;
            TopoDS_Face face = ownPoles(edges, surface, fixFace(maker.Face()), changed);
            if (face.IsNull() || !withinThePeriod(face, true) || !BRepCheck_Analyzer(face).IsValid()
                || !coversGroup(faces, face) || !sameCentre(faces, face)) {
                putBackPoles(changed, surface);
                continue;
            }
            switch (sideOnGroup(faces, face)) {
                case Side::Same:
                    return face;
                case Side::Opposite:
                    face.Reverse();
                    return face;
                case Side::Unchecked:
                case Side::Unknown:
                    break;
            }
            putBackPoles(changed, surface);
        }
        return {};
    }
};
}  // namespace

static FaceTypedBase& getRevolutionObject()
{
    static FaceTypedSwept<Geom_SurfaceOfRevolution>
        object(GeomAbs_SurfaceOfRevolution, revolutionSurface, sameRevolution, false);
    return object;
}

static FaceTypedBase& getExtrusionObject()
{
    static FaceTypedSwept<Geom_SurfaceOfLinearExtrusion>
        object(GeomAbs_SurfaceOfExtrusion, extrusionSurface, sameExtrusion, true);
    return object;
}

// FreeCAD-CH (ops#931, review pri931-r1 F1): makeElementRefine's UnifySameDomain fallback merges
// cone, torus and sphere faces only where the face uniter would: each shell's faces of these kinds
// are grouped as FaceUniter::process() groups them (by kind, by surface, by adjacency), and the
// edges of every face in a group the uniter's buildFace refuses (a pointed cone, a sphere cap or
// zone, a closed surface with holes) are kept. A helix earlier in the body, which sends the
// refine to the fallback, then never decides whether such faces merge. A face with no equal
// neighbour is in no group (FaceAdjacencySplitter keeps groups of two or more), so there is
// nothing to merge it with; faces in no shell keep their edges (review pri931-r2).
void ModelRefine::revolvedEdgesToKeep(const TopoDS_Shape& shape, TopTools_MapOfShape& keep)
{
    FaceTypedBase* types[] = {&getConeObject(), &getTorusObject(), &getSphereObject()};
    auto keepFace = [&keep](const TopoDS_Shape& face) {
        for (TopExp_Explorer xe(face, TopAbs_EDGE); xe.More(); xe.Next()) {
            keep.Add(xe.Current());
        }
    };
    auto revolved = [&types](const TopoDS_Face& face) {
        const GeomAbs_SurfaceType kind = BRepAdaptor_Surface(face).GetType();
        for (FaceTypedBase* type : types) {
            if (type->getType() == kind) {
                return true;
            }
        }
        return false;
    };
    TopTools_MapOfShape inShell;
    for (TopExp_Explorer xs(shape, TopAbs_SHELL); xs.More(); xs.Next()) {
        const TopoDS_Shell& shell = TopoDS::Shell(xs.Current());
        FaceTypeSplitter splitter;
        splitter.addShell(shell);
        for (FaceTypedBase* type : types) {
            splitter.registerType(type->getType());
        }
        splitter.split();
        FaceAdjacencySplitter adjacencySplitter(shell);
        for (FaceTypedBase* type : types) {
            const FaceVectorType& typedFaces = splitter.getTypedFaceVector(type->getType());
            for (const TopoDS_Face& face : typedFaces) {
                inShell.Add(face);
            }
            FaceEqualitySplitter equalitySplitter;
            equalitySplitter.split(typedFaces, type);
            for (std::size_t e = 0; e < equalitySplitter.getGroupCount(); ++e) {
                adjacencySplitter.split(equalitySplitter.getGroup(e));
                for (std::size_t a = 0; a < adjacencySplitter.getGroupCount(); ++a) {
                    const FaceVectorType& group = adjacencySplitter.getGroup(a);
                    if (!type->buildFace(group).IsNull()) {
                        continue;
                    }
                    for (const TopoDS_Face& face : group) {
                        keepFace(face);
                    }
                }
            }
        }
    }
    for (TopExp_Explorer xf(shape, TopAbs_FACE); xf.More(); xf.Next()) {
        const TopoDS_Face& face = TopoDS::Face(xf.Current());
        if (!inShell.Contains(face) && revolved(face)) {
            keepFace(face);
        }
    }
}

/////////////////////////////////////////////////////////////////////////////////////////////////////////

// The conic edges BRepLib_FuseEdges avoids (FreeCAD Mantis 1450: first a sphere's edges, then every
// conic). The version guard is always true: OCC_VERSION_HEX is major << 16, so 0x7fffff is version
// 127. FreeCAD-CH (ops#1428): the circle edges in \a fusable are not avoided. They are the circle
// edges of the faces this refine merged on a solid's shell (FaceUniter::processOnce()); the fuse
// keeps a fused circle only where it is a whole circle (wholeCircleFuse())
#if OCC_VERSION_HEX <= 0x7fffff
void collectConicEdges(
    const TopoDS_Shell& shell,
    TopTools_IndexedMapOfShape& map,
    const TopTools_MapOfShape& fusable
)
{
    TopTools_IndexedMapOfShape edges;
    TopExp::MapShapes(shell, TopAbs_EDGE, edges);

    for (int index = 1; index <= edges.Extent(); ++index) {
        const TopoDS_Edge& currentEdge = TopoDS::Edge(edges.FindKey(index));
        if (currentEdge.IsNull()) {
            continue;
        }
        TopLoc_Location location;
        Standard_Real first, last;
        const Handle(Geom_Curve) & curve = BRep_Tool::Curve(currentEdge, location, first, last);
        if (curve.IsNull()) {
            continue;
        }
        if (curve->IsKind(STANDARD_TYPE(Geom_Conic))
            && !(curve->DynamicType() == STANDARD_TYPE(Geom_Circle) && fusable.Contains(currentEdge))) {
            map.Add(currentEdge);
        }
    }
}
#endif

// The circle an edge lies on, through trimmed curves, with the edge's location; null for any other
// curve
static Handle(Geom_Circle) circleOf(const TopoDS_Edge& edge, double& first, double& last)
{
    Handle(Geom_Curve) curve = BRep_Tool::Curve(edge, first, last);
    while (!curve.IsNull() && curve->IsKind(STANDARD_TYPE(Geom_TrimmedCurve))) {
        curve = Handle(Geom_TrimmedCurve)::DownCast(curve)->BasisCurve();
    }
    return Handle(Geom_Circle)::DownCast(curve);
}

// Whether an edge's curve is a circle itself (no located copy of the curve). A trimmed circle is
// not: collectConicEdges() never avoided those, so they are fused and named as before (skeptic r2,
// S1)
static bool isCircleEdge(const TopoDS_Edge& edge)
{
    TopLoc_Location location;
    double first {}, last {};
    const Handle(Geom_Curve) & curve = BRep_Tool::Curve(edge, location, first, last);
    return !curve.IsNull() && curve->DynamicType() == STANDARD_TYPE(Geom_Circle);
}

// Whether two circle edges lie on one circle as BRepLib_FuseEdges::SameSupport() takes it: radius
// and centre within Precision::Confusion(), axes parallel within Precision::Angular()
static bool sameCircle(const TopoDS_Edge& one, const TopoDS_Edge& two)
{
    double first {}, last {};
    const Handle(Geom_Circle) a = circleOf(one, first, last);
    const Handle(Geom_Circle) b = circleOf(two, first, last);
    if (a.IsNull() || b.IsNull()) {
        return false;
    }
    const gp_Circ ca = a->Circ();
    const gp_Circ cb = b->Circ();
    return std::abs(ca.Radius() - cb.Radius()) <= Precision::Confusion()
        && ca.Location().SquareDistance(cb.Location())
        <= Precision::Confusion() * Precision::Confusion()
        && ca.Axis().IsParallel(cb.Axis(), Precision::Angular());
}

// FreeCAD-CH (ops#1428): of the circle edges \a candidates (of a shell's merged faces), those in a
// chain BRepLib_FuseEdges would fuse into one whole circle. The walk is NextConnexEdge's: from an
// edge across each vertex of exactly two edges to the other one, when that is a candidate too, has
// the same faces (at most two) and lies on the same circle. A chain that comes back to its first
// edge, or whose two ends are one vertex (the seam's, with its third edge), is whole. Open chains
// (arcs) stay avoided, so the fuse never builds a group only to refuse it, and the faces beside an
// arc get no face fix (the skeptic's 5 and 6)
static void wholeCircleChains(
    const TopoDS_Shell& shell,
    const TopTools_MapOfShape& candidates,
    TopTools_MapOfShape& whole
)
{
    if (candidates.IsEmpty()) {
        return;
    }
    TopTools_IndexedDataMapOfShapeListOfShape vertexEdges;
    TopTools_IndexedDataMapOfShapeListOfShape edgeFaces;
    TopExp::MapShapesAndUniqueAncestors(shell, TopAbs_VERTEX, TopAbs_EDGE, vertexEdges);
    TopExp::MapShapesAndUniqueAncestors(shell, TopAbs_EDGE, TopAbs_FACE, edgeFaces);
    auto sameFaces = [&edgeFaces](const TopoDS_Shape& one, const TopoDS_Shape& two) {
        if (!edgeFaces.Contains(one) || !edgeFaces.Contains(two)) {
            return false;
        }
        const TopTools_ListOfShape& a = edgeFaces.FindFromKey(one);
        const TopTools_ListOfShape& b = edgeFaces.FindFromKey(two);
        if (a.Extent() != b.Extent() || a.Extent() > 2) {
            return false;
        }
        for (TopTools_ListIteratorOfListOfShape it(a); it.More(); it.Next()) {
            bool found = false;
            for (TopTools_ListIteratorOfListOfShape jt(b); jt.More() && !found; jt.Next()) {
                found = it.Value().IsSame(jt.Value());
            }
            if (!found) {
                return false;
            }
        }
        return true;
    };
    // the edge after `edge` across `vertex`, or null
    auto next = [&](const TopoDS_Shape& edge, const TopoDS_Shape& vertex) {
        TopoDS_Shape other;
        if (!vertexEdges.Contains(vertex)) {
            return other;
        }
        const TopTools_ListOfShape& edges = vertexEdges.FindFromKey(vertex);
        if (edges.Extent() != 2) {
            return other;
        }
        const TopoDS_Shape& candidate = edges.First().IsSame(edge) ? edges.Last() : edges.First();
        if (candidate.IsSame(edge) || !candidates.Contains(candidate) || !sameFaces(edge, candidate)
            || !sameCircle(TopoDS::Edge(edge), TopoDS::Edge(candidate))) {
            return other;
        }
        return candidate;
    };
    // the vertex of `edge` that is not `from`; null for a closed edge
    auto farEnd = [](const TopoDS_Shape& edge, const TopoDS_Shape& from) {
        TopoDS_Vertex start, end;
        TopExp::Vertices(TopoDS::Edge(edge), start, end);
        if (start.IsSame(end)) {
            return TopoDS_Shape();
        }
        return start.IsSame(from) ? TopoDS_Shape(end) : TopoDS_Shape(start);
    };
    TopTools_MapOfShape seen;
    for (TopTools_MapOfShape::Iterator it(candidates); it.More(); it.Next()) {
        const TopoDS_Shape& first = it.Key();
        if (seen.Contains(first)) {
            continue;
        }
        seen.Add(first);
        TopoDS_Vertex start, end;
        TopExp::Vertices(TopoDS::Edge(first), start, end);
        if (start.IsNull() || end.IsNull() || start.IsSame(end)) {
            continue;  // one closed edge: nothing to fuse
        }
        std::vector<TopoDS_Shape> chain {first};
        bool looped = false;
        TopoDS_Shape ends[2] = {start, end};
        for (int side = 0; side < 2 && !looped; ++side) {
            TopoDS_Shape edge = first;
            TopoDS_Shape vertex = ends[side];
            while (true) {
                const TopoDS_Shape following = next(edge, vertex);
                if (following.IsNull()) {
                    break;
                }
                if (following.IsSame(first)) {
                    looped = true;
                    break;
                }
                if (seen.Contains(following)) {
                    break;  // reached from the other side
                }
                seen.Add(following);
                chain.push_back(following);
                const TopoDS_Shape beyond = farEnd(following, vertex);
                if (beyond.IsNull()) {
                    break;
                }
                edge = following;
                vertex = beyond;
            }
            ends[side] = vertex;
        }
        if (chain.size() > 1 && (looped || ends[0].IsSame(ends[1]))) {
            for (const auto& edge : chain) {
                whole.Add(edge);
            }
        }
    }
}

// FreeCAD-CH (ops#1428): a fused circle is kept only when it is one whole circle made of whole
// pieces of it: the fused edge is closed and spans one period, the pieces' spans add up to one
// period, and each piece's middle lies on the fused circle. A fused open arc is not kept: a fillet
// or chamfer next to one long arc is built by OCCT differently from the same arc in pieces, and
// fails in cases it built from the pieces (ops#1303 fix B's four TestPartApp rows; Onshape holds
// such an arc as one edge too, so the arcs left in pieces are debt). The span checks also refuse a
// fuse over the complement of the pieces, which lies on the same circle and the same faces and so
// passes fusedEdgeFollowsItsFaces() (fix B's skeptic, B1)
static bool wholeCircleFuse(const TopoDS_Edge& fused, const TopTools_ListOfShape& pieces)
{
    try {
        double first {}, last {};
        const Handle(Geom_Circle) circle = circleOf(fused, first, last);
        if (circle.IsNull()) {
            return false;
        }
        const double period = 2.0 * std::numbers::pi;
        const double radius = circle->Radius();
        // an angle a length of Precision::Confusion() spans on the circle
        const double slack = 10.0 * Precision::Confusion() / std::max(radius, Precision::Confusion());
        TopoDS_Vertex start, end;
        TopExp::Vertices(fused, start, end);
        if (start.IsNull() || !start.IsSame(end) || std::abs(last - first - period) > slack) {
            return false;
        }
        const gp_Circ whole = circle->Circ();
        double total = 0.0;
        TopTools_ListIteratorOfListOfShape piece;
        for (piece.Initialize(pieces); piece.More(); piece.Next()) {
            const TopoDS_Edge& edge = TopoDS::Edge(piece.Value());
            double pieceFirst {}, pieceLast {};
            const Handle(Geom_Circle) pieceCircle = circleOf(edge, pieceFirst, pieceLast);
            if (pieceCircle.IsNull() || pieceLast <= pieceFirst) {
                return false;
            }
            total += pieceLast - pieceFirst;
            const gp_Pnt middle = pieceCircle->Value(0.5 * (pieceFirst + pieceLast));
            const gp_Pnt onWhole = ElCLib::Value(ElCLib::Parameter(whole, middle), whole);
            if (middle.Distance(onWhole)
                > std::max(BRep_Tool::Tolerance(edge), Precision::Confusion())) {
                return false;
            }
        }
        return std::abs(total - period) <= slack * pieces.Extent();
    }
    catch (const Standard_Failure&) {
        return false;
    }
}

// A seam is walked twice by its face's wire, with a pcurve for each pass. Fusing it
// rebuilds only one of them, leaving the wire unable to close.
// This is similar to collectConicEdges but for seam edges, which are always closed in their face.
static void collectSeamEdges(const TopoDS_Shell& shell, TopTools_IndexedMapOfShape& map)
{
    for (TopExp_Explorer fx(shell, TopAbs_FACE); fx.More(); fx.Next()) {
        const TopoDS_Face& face = TopoDS::Face(fx.Current());
        for (TopExp_Explorer ex(face, TopAbs_EDGE); ex.More(); ex.Next()) {
            const TopoDS_Edge edge = TopoDS::Edge(ex.Current());
            if (!edge.IsNull() && BRep_Tool::IsClosed(edge, face)) {
                map.Add(edge);
            }
        }
    }
}

// The fuse of edges, checked (ops#640, Case Base's Finger Hole after an exact Finger Grip Overhang
// Fillet 2). BRepLib_FuseEdges joins the 2D curves of the edges it fuses (UpdatePCurve): where
// the first edge's does not span the fused edge, it adds the others' whole, not over each edge's
// own range. Two spans of one B-spline on a wall, the first with a 2D curve of its own on the
// wall's plane and the second on a part of a longer one, gave an edge whose 2D curve ran back
// along the whole of the second: 7.98 mm off its 3D curve. The shape check passes that, because
// the face fix raises the edge's and its vertices' tolerance to cover the gap, and every later
// Boolean on the wall is wrong. So: a fused edge whose curve on a face leaves its 3D curve gets
// that curve joined again from its edges' own ranges; one that still leaves it is not fused; and
// a fuse after which any tolerance grew past growthAllowed() is undone for its edges.


// The largest distance of an edge's curve on one surface from its 3D curve, at the same parameter
static double curveOnSurfaceGap(
    const Handle(Geom_Curve) & curve,
    const TopLoc_Location& location,
    double first,
    double last,
    const Handle(Geom2d_Curve) & curve2d,
    const Handle(Geom_Surface) & surface,
    const TopLoc_Location& where,
    double first2d,
    double last2d
)
{
    constexpr double unknown = 1e100;
    try {
        const gp_Trsf toWorld = location.Transformation();
        const gp_Trsf surfaceToWorld = where.Transformation();
        double gap = 0.0;
        constexpr int samples = 9;
        for (int index = 0; index < samples; ++index) {
            const double at = static_cast<double>(index) / (samples - 1);
            const gp_Pnt on3d = curve->Value(first + (last - first) * at).Transformed(toWorld);
            const gp_Pnt2d uv = curve2d->Value(first2d + (last2d - first2d) * at);
            const gp_Pnt onFace = surface->Value(uv.X(), uv.Y()).Transformed(surfaceToWorld);
            gap = std::max(gap, on3d.Distance(onFace));
        }
        return gap;
    }
    catch (const Standard_Failure&) {
        return unknown;
    }
}

// The curve of a fused edge on one surface, joined from its edges' own curves there: each over
// its edge's own range, in the order of the parameter. Null where they don't adjoin
static Handle(Geom2d_Curve) joinedCurveOnSurface(
    const TopTools_ListOfShape& edges,
    const Handle(Geom_Surface) & surface,
    const TopLoc_Location& where,
    double first,
    double last
)
{
    struct Piece
    {
        double first;
        double last;
        Handle(Geom2d_Curve) curve;
    };
    try {
        std::vector<Piece> pieces;
        TopTools_ListIteratorOfListOfShape member;
        for (member.Initialize(edges); member.More(); member.Next()) {
            double pieceFirst = 0.0;
            double pieceLast = 0.0;
            const Handle(Geom2d_Curve) curve = BRep_Tool::CurveOnSurface(
                TopoDS::Edge(member.Value()),
                surface,
                where,
                pieceFirst,
                pieceLast
            );
            if (curve.IsNull()) {
                return {};
            }
            pieces.push_back({pieceFirst, pieceLast, curve});
        }
        std::sort(pieces.begin(), pieces.end(), [](const Piece& a, const Piece& b) {
            return a.first < b.first;
        });
        const double slack = 1e-9 * std::max(1.0, std::abs(last - first));
        if (pieces.empty() || std::abs(pieces.front().first - first) > slack
            || std::abs(pieces.back().last - last) > slack) {
            return {};
        }
        for (std::size_t index = 1; index < pieces.size(); ++index) {
            if (std::abs(pieces[index - 1].last - pieces[index].first) > slack) {
                return {};
            }
        }
        Geom2dConvert_CompCurveToBSplineCurve join(
            new Geom2d_TrimmedCurve(pieces[0].curve, pieces[0].first, pieces[0].last)
        );
        for (std::size_t index = 1; index < pieces.size(); ++index) {
            const Handle(Geom2d_BoundedCurve) next
                = new Geom2d_TrimmedCurve(pieces[index].curve, pieces[index].first, pieces[index].last);
            if (!join.Add(next, 1e-6, Standard_True)) {
                return {};
            }
        }
        const Handle(Geom2d_BSplineCurve) joined = join.BSplineCurve();
        if (joined.IsNull()) {
            return {};
        }
        if (std::abs(joined->FirstParameter() - first) > slack
            || std::abs(joined->LastParameter() - last) > slack) {
            TColStd_Array1OfReal knots(1, joined->NbKnots());
            joined->Knots(knots);
            BSplCLib::Reparametrize(first, last, knots);
            joined->SetKnots(knots);
        }
        return joined;
    }
    catch (const Standard_Failure&) {
        return {};
    }
}

// Whether a fused edge's curves on its faces follow its 3D curve within \a allowed, after
// joining again those that don't (above)
static bool fusedEdgeFollowsItsFaces(
    const TopoDS_Edge& fused,
    const TopTools_ListOfShape& edges,
    double allowed
)
{
    TopLoc_Location location;
    double first = 0.0;
    double last = 0.0;
    const Handle(Geom_Curve) curve = BRep_Tool::Curve(fused, location, first, last);
    if (curve.IsNull()) {
        return true;
    }
    struct OnSurface
    {
        Handle(Geom_Surface) surface;
        TopLoc_Location where;
    };
    auto gapOf = [&](int rank, OnSurface& on) {
        Handle(Geom2d_Curve) curve2d;
        double first2d = 0.0;
        double last2d = 0.0;
        BRep_Tool::CurveOnSurface(fused, curve2d, on.surface, on.where, first2d, last2d, rank);
        if (curve2d.IsNull() || on.surface.IsNull()) {
            return -1.0;
        }
        return curveOnSurfaceGap(
            curve,
            location,
            first,
            last,
            curve2d,
            on.surface,
            on.where,
            first2d,
            last2d
        );
    };
    std::vector<OnSurface> off;
    for (int rank = 1;; ++rank) {
        OnSurface on;
        const double gap = gapOf(rank, on);
        if (gap < 0.0) {
            break;
        }
        if (gap > allowed) {
            off.push_back(on);
        }
    }
    if (off.empty()) {
        return true;
    }
    BRep_Builder builder;
    for (const OnSurface& on : off) {
        const Handle(Geom2d_Curve) joined
            = joinedCurveOnSurface(edges, on.surface, on.where, first, last);
        if (joined.IsNull()) {
            return false;
        }
        builder.UpdateEdge(fused, joined, on.surface, on.where, BRep_Tool::Tolerance(fused));
    }
    for (int rank = 1;; ++rank) {
        OnSurface on;
        const double gap = gapOf(rank, on);
        if (gap < 0.0) {
            break;
        }
        if (gap > allowed) {
            return false;
        }
    }
    return true;
}

// FreeCAD-CH (ops#1223, review pr615-r1 T3): sewing a merged face back into its shell sets its
// edges' tolerances from their curves, and can set them under the gap of an edge's curve on a
// neighbouring face: a wall's contact edge beside a merged fillet blend went from 4.6e-5 to
// 1.9e-6 where its gap on the wall was 2.05e-6 (BOP's curve-on-surface check). The edge's
// tolerance is raised to cover its gap on every face it lies on, as BOP's check measures it, up to
// `allowed`
static void coverEdgeGap(
    const TopoDS_Edge& edge,
    const TopTools_IndexedDataMapOfShapeListOfShape& edgeFaces,
    double allowed
)
{
    if (!edgeFaces.Contains(edge)) {
        return;
    }
    // the measure BOP's check makes (BOPAlgo_ArgumentAnalyzer: ComputeTolerance against the edge's)
    double worst = 0.0;
    for (TopTools_ListIteratorOfListOfShape it(edgeFaces.FindFromKey(edge)); it.More(); it.Next()) {
        double distance = 0.0;
        double parameter = 0.0;
        try {
            if (BOPTools_AlgoTools::ComputeTolerance(TopoDS::Face(it.Value()), edge, distance, parameter)) {
                worst = std::max(worst, distance);
            }
        }
        catch (const Standard_Failure&) {
            return;
        }
    }
    const double wanted = std::min(1.001 * worst, allowed);
    if (wanted > BRep_Tool::Tolerance(edge)) {
        BRep_Builder().UpdateEdge(edge, wanted);
    }
}


FaceTypedBSpline::FaceTypedBSpline()
    : FaceTypedBase(GeomAbs_BSplineSurface)
{}

// B-spline surfaces of one kind: rationality, periodicity, closure and degrees
static bool bsplinesAlike(
    const Handle(Geom_BSplineSurface) & one,
    const Handle(Geom_BSplineSurface) & two
)
{
    if (one->IsURational() != two->IsURational()) {
        return false;
    }
    if (one->IsVRational() != two->IsVRational()) {
        return false;
    }
    if (one->IsUPeriodic() != two->IsUPeriodic()) {
        return false;
    }
    if (one->IsVPeriodic() != two->IsVPeriodic()) {
        return false;
    }
    if (one->IsUClosed() != two->IsUClosed()) {
        return false;
    }
    if (one->IsVClosed() != two->IsVClosed()) {
        return false;
    }
    if (one->UDegree() != two->UDegree()) {
        return false;
    }
    if (one->VDegree() != two->VDegree()) {
        return false;
    }

    return one->NbUPoles() == two->NbUPoles() && one->NbVPoles() == two->NbVPoles()
        && one->NbUKnots() == two->NbUKnots() && one->NbVKnots() == two->NbVKnots();
}

// The same surface: pole for pole, weight for weight, knot for knot. Knots are compared exactly,
// or within PConfusion of the knot range where `tolerant`
static bool bsplinesSame(
    const Handle(Geom_BSplineSurface) & one,
    const Handle(Geom_BSplineSurface) & two,
    bool tolerant
)
{
    if (!bsplinesAlike(one, two)) {
        return false;
    }

    // pole test
    int uPoleCountOne(one->NbUPoles());
    int vPoleCountOne(one->NbVPoles());
    int uPoleCountTwo(two->NbUPoles());
    int vPoleCountTwo(two->NbVPoles());

    if (uPoleCountOne != uPoleCountTwo || vPoleCountOne != vPoleCountTwo) {
        return false;
    }

    TColgp_Array2OfPnt polesOne(1, uPoleCountOne, 1, vPoleCountOne);
    TColgp_Array2OfPnt polesTwo(1, uPoleCountTwo, 1, vPoleCountTwo);
    one->Poles(polesOne);
    two->Poles(polesTwo);

    for (int indexU = 1; indexU <= uPoleCountOne; ++indexU) {
        for (int indexV = 1; indexV <= vPoleCountOne; ++indexV) {
            if (!(polesOne.Value(indexU, indexV)
                      .IsEqual(polesTwo.Value(indexU, indexV), Precision::Confusion()))) {
                return false;
            }
        }
    }

    // weight test: two rational surfaces on the same poles and knots with other weights are
    // other surfaces (ops#1044)
    if (one->IsURational() || one->IsVRational()) {
        TColStd_Array2OfReal weightsOne(1, uPoleCountOne, 1, vPoleCountOne);
        TColStd_Array2OfReal weightsTwo(1, uPoleCountTwo, 1, vPoleCountTwo);
        one->Weights(weightsOne);
        two->Weights(weightsTwo);
        for (int indexU = 1; indexU <= uPoleCountOne; ++indexU) {
            for (int indexV = 1; indexV <= vPoleCountOne; ++indexV) {
                const double w1 = weightsOne.Value(indexU, indexV);
                const double w2 = weightsTwo.Value(indexU, indexV);
                if (std::fabs(w1 - w2) > Precision::PConfusion() * std::max(1.0, std::fabs(w1))) {
                    return false;
                }
            }
        }
    }

    // knot test
    int uKnotCountOne(one->NbUKnots());
    int vKnotCountOne(one->NbVKnots());
    int uKnotCountTwo(two->NbUKnots());
    int vKnotCountTwo(two->NbVKnots());
    if (uKnotCountOne != uKnotCountTwo || vKnotCountOne != vKnotCountTwo) {
        return false;
    }
    TColStd_Array1OfReal uKnotsOne(1, uKnotCountOne);
    TColStd_Array1OfReal vKnotsOne(1, vKnotCountOne);
    TColStd_Array1OfReal uKnotsTwo(1, uKnotCountTwo);
    TColStd_Array1OfReal vKnotsTwo(1, vKnotCountTwo);
    one->UKnots(uKnotsOne);
    one->VKnots(vKnotsOne);
    two->UKnots(uKnotsTwo);
    two->VKnots(vKnotsTwo);
    // exact, or within PConfusion of the knot range for a reversed copy, whose knots are computed
    const double uTolerance = tolerant
        ? Precision::PConfusion() * (uKnotsOne.Value(uKnotCountOne) - uKnotsOne.Value(1))
        : 0.0;
    const double vTolerance = tolerant
        ? Precision::PConfusion() * (vKnotsOne.Value(vKnotCountOne) - vKnotsOne.Value(1))
        : 0.0;
    auto differ = [](double a, double b, double tolerance) {
        return tolerance > 0.0 ? std::fabs(a - b) > tolerance : a != b;
    };
    for (int indexU = 1; indexU <= uKnotCountOne; ++indexU) {
        if (differ(uKnotsOne.Value(indexU), uKnotsTwo.Value(indexU), uTolerance)) {
            return false;
        }
    }
    for (int indexV = 1; indexV <= vKnotCountOne; ++indexV) {
        if (differ(vKnotsOne.Value(indexV), vKnotsTwo.Value(indexV), vTolerance)) {
            return false;
        }
    }

    // Formulas:
    // Periodic:     knots=poles+2*degree-mult(1)+2
    // Non-periodic: knots=poles+degree+1
    auto getUKnotSequenceSize = [](Handle(Geom_BSplineSurface) surface) {
        int uPoleCount(surface->NbUPoles());
        int uDegree(surface->UDegree());
        if (surface->IsUPeriodic()) {
            int uMult1(surface->UMultiplicity(1));
            int size = uPoleCount + 2 * uDegree - uMult1 + 2;
            return size;
        }
        else {
            int size = uPoleCount + uDegree + 1;
            return size;
        }
    };
    auto getVKnotSequenceSize = [](Handle(Geom_BSplineSurface) surface) {
        int vPoleCount(surface->NbVPoles());
        int vDegree(surface->VDegree());
        if (surface->IsVPeriodic()) {
            int vMult1(surface->VMultiplicity(1));
            int size = vPoleCount + 2 * vDegree - vMult1 + 2;
            return size;
        }
        else {
            int size = vPoleCount + vDegree + 1;
            return size;
        }
    };

    // knot sequence.
    int uKnotSequenceOneCount(getUKnotSequenceSize(one));
    int vKnotSequenceOneCount(getVKnotSequenceSize(one));
    int uKnotSequenceTwoCount(getUKnotSequenceSize(two));
    int vKnotSequenceTwoCount(getVKnotSequenceSize(two));
    if (uKnotSequenceOneCount != uKnotSequenceTwoCount
        || vKnotSequenceOneCount != vKnotSequenceTwoCount) {
        return false;
    }
    TColStd_Array1OfReal uKnotSequenceOne(1, uKnotSequenceOneCount);
    TColStd_Array1OfReal vKnotSequenceOne(1, vKnotSequenceOneCount);
    TColStd_Array1OfReal uKnotSequenceTwo(1, uKnotSequenceTwoCount);
    TColStd_Array1OfReal vKnotSequenceTwo(1, vKnotSequenceTwoCount);
    one->UKnotSequence(uKnotSequenceOne);
    one->VKnotSequence(vKnotSequenceOne);
    two->UKnotSequence(uKnotSequenceTwo);
    two->VKnotSequence(vKnotSequenceTwo);
    for (int indexU = 1; indexU <= uKnotSequenceOneCount; ++indexU) {
        if (differ(uKnotSequenceOne.Value(indexU), uKnotSequenceTwo.Value(indexU), uTolerance)) {
            return false;
        }
    }
    for (int indexV = 1; indexV <= vKnotSequenceOneCount; ++indexV) {
        if (differ(vKnotSequenceOne.Value(indexV), vKnotSequenceTwo.Value(indexV), vTolerance)) {
            return false;
        }
    }
    return true;
}

// Which reversal of `two` is `one` (ops#1044): 1 in u, 2 in v, 3 both, 0 none. A wall symmetric
// about a mirror plane (a loft of symmetric sections) is its own mirror image run backwards, so a
// mirror fuse of its halves gives two faces on one surface whose poles are each other's reversed.
// OCCT's own reversal carries weights and multiplicities and shifts a periodic surface's poles
static int bsplineReversal(
    const Handle(Geom_BSplineSurface) & one,
    const Handle(Geom_BSplineSurface) & two
)
{
    if (!bsplinesAlike(one, two)) {
        return 0;
    }
    const bool periodic = one->IsUPeriodic() || one->IsVPeriodic();
    for (int flip = 1; flip <= 3; ++flip) {
        const bool inU = (flip & 1) != 0;
        const bool inV = (flip & 2) != 0;
        // a screen without a copy: a reversal takes a non-periodic surface's first pole to a corner
        if (!periodic
            && !one->Pole(1, 1).IsEqual(
                two->Pole(inU ? two->NbUPoles() : 1, inV ? two->NbVPoles() : 1),
                Precision::Confusion()
            )) {
            continue;
        }
        Handle(Geom_BSplineSurface) reversed = Handle(Geom_BSplineSurface)::DownCast(two->Copy());
        if (inU) {
            reversed->UReverse();
        }
        if (inV) {
            reversed->VReverse();
        }
        if (bsplinesSame(one, reversed, true)) {
            return flip;
        }
    }
    return 0;
}

bool FaceTypedBSpline::isEqual(const TopoDS_Face& faceOne, const TopoDS_Face& faceTwo) const
{
    try {
        Handle(Geom_BSplineSurface)
            surfaceOne = Handle(Geom_BSplineSurface)::DownCast(BRep_Tool::Surface(faceOne));
        Handle(Geom_BSplineSurface)
            surfaceTwo = Handle(Geom_BSplineSurface)::DownCast(BRep_Tool::Surface(faceTwo));

        if (surfaceOne.IsNull() || surfaceTwo.IsNull()) {
            return false;
        }
        return bsplinesSame(surfaceOne, surfaceTwo, false)
            || bsplineReversal(surfaceOne, surfaceTwo) != 0;
    }
    catch (Standard_Failure& e) {
        std::ostringstream stream;
        if (e.GetMessageString()) {
            stream << "FaceTypedBSpline::isEqual: OCC Error: " << e.GetMessageString() << std::endl;
        }
        else {
            stream << "FaceTypedBSpline::isEqual: Unknown OCC Error" << std::endl;
        }
        Base::Console().message(stream.str().c_str());
    }
    catch (...) {
        std::ostringstream stream;
        stream << "FaceTypedBSpline::isEqual: Unknown Error" << std::endl;
        Base::Console().message(stream.str().c_str());
    }

    return false;
}

GeomAbs_SurfaceType FaceTypedBSpline::getType() const
{
    return GeomAbs_BSplineSurface;
}

// The first and last rows of poles in a direction (0: U) agree to Precision::Confusion(), their
// weights to 1e-12: the surface closes there, whether OCCT's exact test says so or not
static bool endRowsMeet(const Handle(Geom_BSplineSurface) & surface, int direction)
{
    const int rows = direction == 0 ? surface->NbVPoles() : surface->NbUPoles();
    for (int index = 1; index <= rows; ++index) {
        const int i0 = direction == 0 ? 1 : index;
        const int j0 = direction == 0 ? index : 1;
        const int i1 = direction == 0 ? surface->NbUPoles() : index;
        const int j1 = direction == 0 ? index : surface->NbVPoles();
        if (surface->Pole(i0, j0).Distance(surface->Pole(i1, j1)) > Precision::Confusion()
            || std::fabs(surface->Weight(i0, j0) - surface->Weight(i1, j1))
                > 1e-12 * std::max(1.0, surface->Weight(i0, j0))) {
            return false;
        }
    }
    return true;
}

// A group across the seam of a B-spline surface that closes in a direction but is clamped there,
// not periodic (ops#1120: a full revolution as one Bezier patch, its end pole rows 4e-14 apart, so
// OCCT's own closure test, which wants them equal to gp::Resolution(), says open). The pieces lie
// at the two ends of the parameter range; the merged face's wire runs on past the end, where a
// clamped surface is extrapolated, not wrapped: the face fix raises the edges' tolerances to the
// gap and the face is off the pieces (a strip across a NURBS cylinder's seam: 2 % of its area).
// Built on a periodic copy, the same parameters wrap onto the surface itself. Returns `surface`
// itself unless every face of the group is on a B-spline surface with no degenerated edge, the
// group reaches both ends of a direction that is not periodic and leaves a gap between them, the
// end rows of poles and weights agree to Precision::Confusion() (they are then made equal), the
// ends are clamped, the other direction does not close unless periodic, the seam is smooth (the
// rows next to the ends in proportion, see below) and the periodic copy evaluates as the clamped
// one.
// The reversed kind (a member on the surface run backwards) is not converted
static Handle(Geom_BSplineSurface) periodicAcrossSeam(
    const FaceVectorType& faces,
    const Handle(Geom_BSplineSurface) & surface
)
{
    if (faces.size() < 2 || surface.IsNull()) {
        return surface;
    }
    double first[2] = {0.0, 0.0};
    double last[2] = {0.0, 0.0};
    surface->Bounds(first[0], last[0], first[1], last[1]);
    std::vector<std::pair<double, double>> spans[2];
    for (const auto& face : faces) {
        if (!BRep_Tool::Surface(face)->IsKind(STANDARD_TYPE(Geom_BSplineSurface))) {
            return surface;
        }
        // a face with a degenerated edge (an apex, a pole) is left as it is (review pr1120-r3 M1:
        // a wall crossing its axis inside its parameter range, as a cone past its apex, has no row
        // of one point for the test below to see; the merged face lost the apex edge and came out
        // valid and silently off, under the area cap of process())
        for (TopExp_Explorer edges(face, TopAbs_EDGE); edges.More(); edges.Next()) {
            if (BRep_Tool::Degenerated(TopoDS::Edge(edges.Current()))) {
                return surface;
            }
        }
        double u0 = 0.0, u1 = 0.0, v0 = 0.0, v1 = 0.0;
        BRepTools::UVBounds(face, u0, u1, v0, v1);
        spans[0].emplace_back(u0, u1);
        spans[1].emplace_back(v0, v1);
    }
    for (int direction = 0; direction < 2; ++direction) {
        const bool periodic = direction == 0 ? surface->IsUPeriodic() : surface->IsVPeriodic();
        if (periodic) {
            continue;
        }
        // the group reaches both ends and leaves a gap between them (a whole ring is left as it
        // is: it is built without a seam and is whole only after sewing, see process(). Built on
        // the periodic copy, New 90 deg Bend #16's ring comes out one valid face with no tolerance
        // grown, as Onshape's, but #18's fuse then fails on an unmerged neighbour: ops#1432)
        const double slack = Precision::PConfusion() * std::max(1.0, last[direction] - first[direction]);
        std::vector<std::pair<double, double>>& span = spans[direction];
        std::sort(span.begin(), span.end());
        bool reachesBoth = span.front().first <= first[direction] + slack;
        bool gap = false;
        double reach = span.front().second;
        for (std::size_t index = 1; index < span.size(); ++index) {
            gap = gap || span[index].first > reach + slack;
            reach = std::max(reach, span[index].second);
        }
        reachesBoth = reachesBoth && reach >= last[direction] - slack;
        if (!reachesBoth || !gap) {
            continue;
        }
        const int rows = direction == 0 ? surface->NbVPoles() : surface->NbUPoles();
        if (!endRowsMeet(surface, direction)) {
            continue;
        }
        // a wall closed but clamped in the other direction too is left as it is (review pr1120-r2
        // L1: a torus clamped both ways, its whole ring in the other direction, failed the refine)
        const int other = 1 - direction;
        if (!(other == 0 ? surface->IsUPeriodic() : surface->IsVPeriodic())
            && endRowsMeet(surface, other)) {
            continue;
        }
        // the ends are clamped (the derivation below needs it)
        const int degree = direction == 0 ? surface->UDegree() : surface->VDegree();
        const int knots = direction == 0 ? surface->NbUKnots() : surface->NbVKnots();
        auto multiplicity = [&](int index) {
            return direction == 0 ? surface->UMultiplicity(index) : surface->VMultiplicity(index);
        };
        if (multiplicity(1) != degree + 1 || multiplicity(knots) != degree + 1) {
            continue;
        }
        // and the seam is smooth everywhere along it (review pr1120-r1 R1: a sampled test missed
        // a crease between its samples). With the end rows equal (P0, weights b), the row next to
        // each end with weights a common multiple of the end row's (k b at the start, k' b at the
        // end) and the pole differences P1 - P0 one common positive multiple of Pn - Pn-1, the
        // derivative across the seam at any parameter is sum N b (P1 - P0) times k at the start and
        // k' / that multiple at the end (the weight terms cancel, as sum N b (P0 - S) = 0 for the
        // surface point S): parallel. A creased closed wall keeps its seam as an edge. Every
        // difference is to be longer than Precision::Confusion() (review pr1120-r2 S1: a wall
        // reaching the axis, a dome, has rows of one point there, which no test can judge) and
        // parallel to 1e-6 of its own length (R2: an absolute bound passed any crease once the
        // poles next to the seam were close)
        const int count = direction == 0 ? surface->NbUPoles() : surface->NbVPoles();
        auto pole = [&](int along, int index) {
            return direction == 0 ? surface->Pole(along, index) : surface->Pole(index, along);
        };
        auto weight = [&](int along, int index) {
            return direction == 0 ? surface->Weight(along, index) : surface->Weight(index, along);
        };
        bool closes = count >= 3;
        double start = 0.0;
        double end = 0.0;
        double ratio = 0.0;
        double longest = 0.0;
        for (int index = 1; closes && index <= rows; ++index) {
            const gp_Vec ds(pole(1, index), pole(2, index));
            const gp_Vec de(pole(count - 1, index), pole(count, index));
            const double ks = weight(2, index) / weight(1, index);
            const double ke = weight(count - 1, index) / weight(count, index);
            if (index == 1) {
                start = ks;
                end = ke;
            }
            if (de.Magnitude() > longest) {
                longest = de.Magnitude();
                ratio = ds.Dot(de) / de.SquareMagnitude();
            }
            closes = ds.Magnitude() > Precision::Confusion() && de.Magnitude() > Precision::Confusion()
                && std::fabs(ks - start) <= 1e-12 * start && std::fabs(ke - end) <= 1e-12 * end;
        }
        closes = closes && ratio > 0.0;
        for (int index = 1; closes && index <= rows; ++index) {
            const gp_Vec ds(pole(1, index), pole(2, index));
            const gp_Vec de(pole(count - 1, index), pole(count, index));
            closes = (ds - de * ratio).Magnitude() <= 1e-6 * ds.Magnitude();
        }
        if (!closes) {
            continue;
        }
        try {
            Handle(Geom_BSplineSurface) result = copyOfSurface(surface);
            for (int index = 1; index <= rows; ++index) {
                const int i0 = direction == 0 ? 1 : index;
                const int j0 = direction == 0 ? index : 1;
                const int i1 = direction == 0 ? result->NbUPoles() : index;
                const int j1 = direction == 0 ? index : result->NbVPoles();
                result->SetPole(i1, j1, result->Pole(i0, j0), result->Weight(i0, j0));
            }
            if (direction == 0) {
                result->SetUPeriodic();
            }
            else {
                result->SetVPeriodic();
            }
            double worst = 0.0;
            for (int i = 0; i <= 8; ++i) {
                for (int j = 0; j <= 8; ++j) {
                    const double u = first[0] + (last[0] - first[0]) * i / 8.0;
                    const double v = first[1] + (last[1] - first[1]) * j / 8.0;
                    worst = std::max(worst, surface->Value(u, v).Distance(result->Value(u, v)));
                }
            }
            if (worst <= Precision::Confusion()) {
                return result;
            }
        }
        catch (Standard_Failure&) {
        }
    }
    return surface;
}

// The B-spline group's face as built, unchecked (FaceTypedBSpline::buildFace() checks it)
static TopoDS_Face buildBSplineFace(const FaceVectorType& faces)
{
    // A group with a member on the first one's surface run backwards (ops#1044) is built with the
    // guards of buildRevolvedFace(); a group of index-equal faces is built as it always was
    bool reversed = false;
    {
        Handle(Geom_BSplineSurface)
            first = Handle(Geom_BSplineSurface)::DownCast(BRep_Tool::Surface(faces.at(0)));
        for (std::size_t index = 1; !first.IsNull() && index < faces.size(); ++index) {
            Handle(Geom_BSplineSurface)
                other = Handle(Geom_BSplineSurface)::DownCast(BRep_Tool::Surface(faces[index]));
            if (!other.IsNull() && !bsplinesSame(first, other, false)) {
                reversed = true;
                break;
            }
        }
    }
    if (reversed) {
        try {
            // every boundary edge in a closed boundary, else the group is left as it is; the
            // boundary leaves out INTERNAL and EXTERNAL edges (ops#1303 U-a2), in the count too
            EdgeVectorType edges;
            ModelRefine::boundaryEdges(faces, edges, true);
            std::vector<EdgeVectorType> boundaries;
            chainBoundaries(edges, boundaries);
            std::size_t inBoundaries = 0;
            for (const auto& boundary : boundaries) {
                inBoundaries += boundary.size();
            }
            if (boundaries.empty() || inBoundaries != edges.size()) {
                return {};
            }
            std::vector<TopoDS_Wire> wires;
            for (const auto& boundary : boundaries) {
                BRepLib_MakeWire wireMaker;
                for (const auto& edge : boundary) {
                    wireMaker.Add(edge);
                }
                if (wireMaker.Error() != BRepLib_WireDone) {
                    return {};
                }
                wires.push_back(wireMaker.Wire());
            }
            std::stable_sort(wires.begin(), wires.end(), ModelRefine::WireSort());
            Handle(Geom_BSplineSurface) surface = copyOfSurface(
                Handle(Geom_BSplineSurface)::DownCast(BRep_Tool::Surface(faces.at(0)))
            );
            if (surface.IsNull()) {
                return {};
            }
            BRepBuilderAPI_MakeFace faceMaker(surface, wires.front());
            if (!faceMaker.IsDone()) {
                return {};
            }
            for (std::size_t index = 1; index < wires.size(); ++index) {
                faceMaker.Add(wires[index]);
                if (!faceMaker.IsDone()) {
                    return {};
                }
            }
            ShapeFix_Face faceFixer(faceMaker.Face());
            faceFixer.SetContext(new ShapeBuild_ReShape());
            faceFixer.Perform();
            if (faceFixer.Status(ShapeExtend_FAIL)) {
                return {};
            }
            faceFixer.FixOrientation();
            faceFixer.Perform();
            if (faceFixer.Status(ShapeExtend_FAIL)) {
                return {};
            }
            const TopoDS_Face face = faceFixer.Face();
            if (face.IsNull() || !BRepCheck_Analyzer(face).IsValid()
                || !coversGroup(faces, face, readoutFaceArea)) {
                return {};
            }
            return face;
        }
        catch (Standard_Failure&) {
            return {};
        }
    }

    std::vector<TopoDS_Wire> wires;

    // An INTERNAL edge (a dangling leftover of a split) has no vertex of cumulated orientation,
    // so it would chain as a closed boundary of its own, which ShapeFix_Wire leaves without a
    // pcurve on the copied surface: FixOrientation() then threw on its void 2D box (ops#1303 U-a2).
    // It bounds no region of the face, so the boundary leaves it out, and EXTERNAL edges too.
    EdgeVectorType boundaryEdgesOnly;
    ModelRefine::boundaryEdges(faces, boundaryEdgesOnly, true);
    std::vector<EdgeVectorType> splitEdges;
    chainBoundaries(boundaryEdgesOnly, splitEdges);
    if (splitEdges.empty()) {
        return {};
    }
    std::vector<EdgeVectorType>::iterator splitIt;
    for (splitIt = splitEdges.begin(); splitIt != splitEdges.end(); ++splitIt) {
        BRepLib_MakeWire wireMaker;
        EdgeVectorType::iterator it;
        for (it = (*splitIt).begin(); it != (*splitIt).end(); ++it) {
            wireMaker.Add(*it);
        }
        TopoDS_Wire currentWire = wireMaker.Wire();
        wires.push_back(currentWire);
    }

    std::stable_sort(wires.begin(), wires.end(), ModelRefine::WireSort());

    // make face from surface and outer wire.
    Handle(Geom_BSplineSurface) surface = copyOfSurface(
        Handle(Geom_BSplineSurface)::DownCast(BRep_Tool::Surface(faces.at(0)))
    );
    if (!surface) {
        return {};
    }
    surface = periodicAcrossSeam(faces, surface);
    std::vector<TopoDS_Wire>::iterator wireIt;
    wireIt = wires.begin();
    BRepBuilderAPI_MakeFace faceMaker(surface, *wireIt);
    if (!faceMaker.IsDone()) {
        return {};
    }

    // add additional boundaries.
    for (wireIt++; wireIt != wires.end(); ++wireIt) {
        faceMaker.Add(*wireIt);
        if (!faceMaker.IsDone()) {
            return {};
        }
    }

    // fix newly constructed face. Orientation doesn't seem to get fixed the first call.
    ShapeFix_Face faceFixer(faceMaker.Face());
    faceFixer.SetContext(new ShapeBuild_ReShape());
    faceFixer.Perform();
    if (faceFixer.Status(ShapeExtend_FAIL)) {
        return {};
    }
    faceFixer.FixOrientation();
    faceFixer.Perform();
    if (faceFixer.Status(ShapeExtend_FAIL)) {
        return {};
    }

    return faceFixer.Face();
}

// The worst tolerance of a shape's edges and vertices
static double worstTolerance(const TopoDS_Shape& shape)
{
    double worst = 0.0;
    for (TopExp_Explorer xe(shape, TopAbs_EDGE); xe.More(); xe.Next()) {
        worst = std::max(worst, BRep_Tool::Tolerance(TopoDS::Edge(xe.Current())));
    }
    for (TopExp_Explorer xv(shape, TopAbs_VERTEX); xv.More(); xv.Next()) {
        worst = std::max(worst, BRep_Tool::Tolerance(TopoDS::Vertex(xv.Current())));
    }
    return worst;
}

// A B-spline group's face, refused when its build grew a tolerance (ops#1432), as cylinders are
// (keptCylinderFace(), which checks the group's own only): when an edge or vertex of the group grew
// past growthAllowed() of its own, or one of the face's own (the face fix's new ones too) is past
// growthAllowed() of the group's worst, either never below 1e-4. A refused, failed or throwing
// build puts back what its face fix changed in place on the group's edges and vertices: their
// tolerances, and their curves on surfaces and the vertices' places (Representations: a curve the
// fix added on the refused surface would otherwise stay on the edge, off it by the raised
// tolerance, for a later same-parameter fix to find). The rule refuses a build that grew, though
// the sewing or the fuse of edges may replace some of the grown edges later: a raise on an input
// edge that stays is kept by everything after it. New 90 deg Bend #16: a ring of a clamped closed
// wall (three pieces, two of them all the way round) was built on the clamped surface, extrapolated
// past its end; the face was valid and kept its area, its edges and its neighbours' about a
// thousand times their own, and #18's fuse onto it failed. The same ring split by a plane: the face
// came out so far off that the sewing gave no shell, the refine failed, and the shell kept the
// raised tolerances (process())
TopoDS_Face FaceTypedBSpline::buildFace(const FaceVectorType& faces) const
{
    // the seam and pole edges the face fix adds come with 1e-5, and the curves are projected onto
    // the copied surface: a group of exact edges (1e-7, so growthAllowed() 1e-5) would lose its
    // merge to that (review r32-r2 R1)
    constexpr double bsplineToleranceFloor = 1e-4;
    const TopoDS_Compound group = groupCompound(faces);
    const Tolerances before(group);
    const Representations representations(group);
    double worst = 0.0;
    for (double value : before.values) {
        worst = std::max(worst, value);
    }
    auto putBack = [&]() {
        before.putBack();
        representations.putBack();
    };
    TopoDS_Face face;
    try {
        face = buildBSplineFace(faces);
    }
    catch (...) {
        putBack();
        throw;
    }
    if (face.IsNull() || before.grew(bsplineToleranceFloor)
        || worstTolerance(face) > std::max(growthAllowed(worst), bsplineToleranceFloor)) {
        putBack();
        return {};
    }
    return face;
}

FaceTypedBSpline& ModelRefine::getBSplineObject()
{
    static FaceTypedBSpline object;
    return object;
}

/////////////////////////////////////////////////////////////////////////////////////////////////////////

FaceUniter::FaceUniter(const TopoDS_Shell& shellIn, bool wholeCircles)
    : wholeCircles(wholeCircles)
    , modifiedSignal(false)
{
    workShell = shellIn;
}

// A merged B-spline face is checked in the finished shell, after sewing, the fuse of edges and
// their face fixes (ops#1106): a face that is not valid there, or whose area moved off its group's
// by more than coversGroup()'s cap, puts its group on the refused list, and the shell is united
// again from the start without merging that group. Its validity and area are not checked as built:
// a group on a closed surface is built without its seam and comes out whole only after sewing (its
// tolerances are, in FaceTypedBSpline::buildFace(), ops#1432). One bad group
// used to make the whole refine invalid; FeatureRefine then kept the feature unrefined, and every
// later feature that merged the same faces too
bool FaceUniter::process()
{
    if (workShell.IsNull()) {
        return false;
    }
    const TopoDS_Shell input = workShell;
    inputShell = input;
    // a pass's face fixes raise the tolerances of the input's own edges and vertices in place; a
    // rerun starts from the input's, or a refused group keeps its attempt's (ops#1120: 125 times
    // its edges' own on a group built across a seam and refused)
    const Tolerances tolerances(input);
    const Representations representations(input);
    refusedFaces.clear();
    for (int pass = 0;; ++pass) {
        Part::KernelBudget::StepTimer onceStep("refine.uniter.processOnce");
        const bool once = processOnce();
        onceStep.stop();
        if (!once) {
            // every caller keeps the shell as it was, which the pass's face fixes changed in place
            // (ops#1432)
            tolerances.putBack();
            representations.putBack();
            return false;
        }
        const std::size_t refused = refusedFaces.size();
        // whether the input was valid before this pass: its face fixes change the input's edges and
        // vertices in place, so they are put back for the check and the pass's state after it
        const auto inputWasValid = [&]() {
            const Tolerances passTolerances(input);
            const Representations passRepresentations(input);
            tolerances.putBack();
            representations.putBack();
            bool valid = false;
            try {
                Part::KernelBudget::StepTimer step("refine.uniter.inputCheck");
                valid = BRepCheck_Analyzer(input).IsValid();
            }
            catch (Standard_Failure&) {
            }
            passTolerances.putBack();
            passRepresentations.putBack();
            return valid;
        };
        Part::KernelBudget::StepTimer badStep("refine.uniter.badMergeFaces");
        const FaceVectorType bad = badMergeFaces(inputWasValid);
        badStep.stop();
        refusedFaces.insert(refusedFaces.end(), bad.begin(), bad.end());
        // each pass refuses at least one more group; FeatureRefine's check stays the backstop
        if (refusedFaces.size() == refused || pass >= 8) {
            return true;
        }
        workShell = input;
        tolerances.putBack();
        representations.putBack();
        modifiedSignal = false;
    }
}

// A cylinder group whose face fails, in sub-groups that build (ops#1334, class T). A group is all
// or nothing: 8_ Seal, Inner's band shares a circle with the first of nine one-turn strips of a
// thread, so the adjacency puts the band into the strips' group; nine turns are past one period
// (withinOnePeriod()), the group fails, and the band stays split with them, where the band and that
// strip alone merge. In the group's order (the shell's face order, so the same every time), each
// face not yet used starts a set, and each other unused face of the group that shares an edge with
// the set is added when the set with it builds, until none can be; every set of two or more is
// built once more and merged, the rest stay. Two strips never build together (two turns), so the
// band goes with the first strip it meets in that order. A trial's face is thrown away and the
// tolerances its fix raised are put back. Groups of more than 16 faces stay whole or nothing (a
// group of n costs up to n squared builds)
std::vector<std::pair<FaceVectorType, TopoDS_Face>>
FaceUniter::grownCylinderGroups(const FaceVectorType& group)
{
    std::vector<std::pair<FaceVectorType, TopoDS_Face>> merges;
    const std::size_t count = group.size();
    if (count <= 2 || count > 16) {
        return merges;
    }
    TopoDS_Compound compound;
    BRep_Builder builder;
    builder.MakeCompound(compound);
    for (const auto& face : group) {
        builder.Add(compound, face);
    }
    // put back to after the last set merged: its face's fix raised tolerances it shares with the
    // group, and a later trial must not undo them
    auto tolerances = std::make_unique<Tolerances>(compound);
    std::vector<TopTools_IndexedMapOfShape> edges(count);
    for (std::size_t index = 0; index < count; ++index) {
        TopExp::MapShapes(group[index], TopAbs_EDGE, edges[index]);
    }
    auto touches = [&edges](std::size_t one, std::size_t two) {
        for (int index = 1; index <= edges[one].Extent(); ++index) {
            if (edges[two].Contains(edges[one](index))) {
                return true;
            }
        }
        return false;
    };
    FaceTypedBase& cylinder = getCylinderObject();
    std::vector<bool> used(count, false);
    for (std::size_t start = 0; start < count; ++start) {
        if (used[start]) {
            continue;
        }
        used[start] = true;
        std::vector<std::size_t> members {start};
        bool grown = true;
        while (grown) {
            grown = false;
            for (std::size_t next = 0; next < count; ++next) {
                if (used[next]
                    || std::none_of(members.begin(), members.end(), [&](std::size_t member) {
                           return touches(member, next);
                       })) {
                    continue;
                }
                FaceVectorType trial;
                for (std::size_t member : members) {
                    trial.push_back(group[member]);
                }
                trial.push_back(group[next]);
                const bool builds = !cylinder.buildFace(trial).IsNull();
                tolerances->putBack();
                if (builds) {
                    members.push_back(next);
                    used[next] = true;
                    grown = true;
                }
            }
        }
        if (members.size() < 2) {
            continue;
        }
        FaceVectorType faces;
        for (std::size_t member : members) {
            faces.push_back(group[member]);
        }
        const TopoDS_Face face = cylinder.buildFace(faces);
        if (!face.IsNull()) {
            merges.emplace_back(faces, face);
            tolerances = std::make_unique<Tolerances>(compound);
        }
        else {
            tolerances->putBack();
        }
    }
    return merges;
}

// The faces of the groups whose merge spoiled the finished shell (ops#1106, ops#1334). After the
// builds the sewing (which also rewrites sub-shapes of faces it did not merge) and the fuse of
// edges with its face fix still change faces, and their checks read 3D points only: a curve on a
// periodic surface one period off, or a wire that no longer closes in (u, v), passes them. FF1010
// Case #84 (Main Layer) came out with two invalid faces, one of them of a type the uniter never
// builds, and FeatureRefine then kept the unrefined shape: all ten merges were lost for one bad
// face. So, in the finished shell:
// - each merged face (found through the list of modifications) must be valid; a B-spline one also
//   covers its group's area, as before;
// - each other face that is not one of the input's (the sewing or the fuse changed it) and not a
//   plane must be valid, unless the input already had an invalid face; for one that is not, every
//   merged face sharing an edge with it is refused, or, with none, every one sharing a vertex.
// A refused group stays as it was on the rerun, and with all its merged neighbours refused a
// spoiled face's edges are neither free for the sewing nor fusable, so it comes out as it went in.
// A refused cylinder group counts as not kept here, so makeElementRefine's UnifySameDomain
// fallback gets its turn
FaceVectorType FaceUniter::badMergeFaces(const std::function<bool()>& inputWasValid) const
{
    FaceVectorType bad;
    if (!modifiedSignal || sewnMerges.empty()) {
        return bad;
    }
    std::vector<TopoDS_Shape> results(sewnMerges.size());
    TopTools_IndexedMapOfShape resultFaces;
    std::vector<bool> refuse(sewnMerges.size(), false);
    for (std::size_t index = 0; index < sewnMerges.size(); ++index) {
        const SewnMerge& merge = sewnMerges[index];
        TopoDS_Shape result = merge.face;
        for (const auto& pair : modifiedShapes) {
            if (pair.first.IsSame(merge.group.front())) {
                result = pair.second;
                break;
            }
        }
        if (result.IsNull() || result.ShapeType() != TopAbs_FACE) {
            continue;
        }
        results[index] = result;
        resultFaces.Add(result);
        try {
            bool kept = BRepCheck_Analyzer(result).IsValid();
            if (kept && merge.bspline) {
                double area = 0.0;
                for (const auto& face : merge.group) {
                    area += readoutFaceArea(face);
                }
                kept = std::fabs(readoutFaceArea(result) - area) <= 1e-4 * area;
            }
            refuse[index] = !kept;
        }
        catch (Standard_Failure&) {
            refuse[index] = true;
        }
    }

    // the faces the sewing or the fuse changed, not merged here and not planes
    TopTools_IndexedMapOfShape inputFaces;
    TopExp::MapShapes(inputShell, TopAbs_FACE, inputFaces);
    bool inputValid = true;
    std::vector<TopoDS_Face> spoiled;
    for (TopExp_Explorer xf(workShell, TopAbs_FACE); xf.More(); xf.Next()) {
        const TopoDS_Face& face = TopoDS::Face(xf.Current());
        if (inputFaces.Contains(face) || resultFaces.Contains(face)) {
            continue;
        }
        const Handle(Geom_Surface) surface = BRep_Tool::Surface(face);
        if (surface.IsNull() || GeomAdaptor_Surface(surface).GetType() == GeomAbs_Plane) {
            continue;
        }
        bool valid = false;
        try {
            valid = BRepCheck_Analyzer(face).IsValid();
        }
        catch (Standard_Failure&) {
        }
        if (!valid) {
            spoiled.push_back(face);
        }
    }
    if (!spoiled.empty()) {
        inputValid = inputWasValid();
    }
    if (inputValid && !spoiled.empty()) {
        for (const auto& face : spoiled) {
            for (TopAbs_ShapeEnum kind : {TopAbs_EDGE, TopAbs_VERTEX}) {
                TopTools_IndexedMapOfShape own;
                TopExp::MapShapes(face, kind, own);
                bool found = false;
                for (std::size_t index = 0; index < results.size(); ++index) {
                    if (results[index].IsNull()) {
                        continue;
                    }
                    for (TopExp_Explorer xs(results[index], kind); xs.More(); xs.Next()) {
                        if (own.Contains(xs.Current())) {
                            refuse[index] = true;
                            found = true;
                            break;
                        }
                    }
                }
                if (found) {
                    break;
                }
            }
        }
    }
    for (std::size_t index = 0; index < sewnMerges.size(); ++index) {
        if (!refuse[index]) {
            continue;
        }
        const FaceVectorType& group = sewnMerges[index].group;
        bad.insert(bad.end(), group.begin(), group.end());
        if (sewnMerges[index].cylinder) {
            ++cylinderNotKeptHere;
        }
    }
    return bad;
}

bool FaceUniter::processOnce()
{
    modifiedShapes.clear();
    deletedShapes.clear();
    sewnMerges.clear();
    typeObjects.clear();
    typeObjects.push_back(&getPlaneObject());
    typeObjects.push_back(&getCylinderObject());
    typeObjects.push_back(&getConeObject());
    typeObjects.push_back(&getTorusObject());
    typeObjects.push_back(&getSphereObject());
    typeObjects.push_back(&getRevolutionObject());
    typeObjects.push_back(&getExtrusionObject());
    typeObjects.push_back(&getBSplineObject());
    // add more face types.

    senseChecked = false;
    bool checkFinalShell = false;
    ModelRefine::FaceTypeSplitter splitter;
    Part::KernelBudget::StepTimer typeStep("refine.once.typeSplit");
    splitter.addShell(workShell);
    std::vector<FaceTypedBase*>::iterator typeIt;
    for (typeIt = typeObjects.begin(); typeIt != typeObjects.end(); ++typeIt) {
        splitter.registerType((*typeIt)->getType());
    }
    splitter.split();

    ModelRefine::FaceVectorType facesToRemove;
    ModelRefine::FaceVectorType facesToSew;
    // plane faces built directly (FaceTypedPlane::builtDirectly()): they go into the shell in place
    // of their groups, unsewn (ops#1144)
    std::vector<std::pair<FaceVectorType, TopoDS_Face>> inPlace;

    typeStep.stop();
    Part::KernelBudget::StepTimer groupStep("refine.once.groups");
    ModelRefine::FaceAdjacencySplitter adjacencySplitter(workShell);

    for (typeIt = typeObjects.begin(); typeIt != typeObjects.end(); ++typeIt) {
        ModelRefine::FaceVectorType typedFaces = splitter.getTypedFaceVector((*typeIt)->getType());
        ModelRefine::FaceEqualitySplitter equalitySplitter;
        equalitySplitter.split(typedFaces, *typeIt);
        for (std::size_t indexEquality(0); indexEquality < equalitySplitter.getGroupCount();
             ++indexEquality) {
            adjacencySplitter.split(equalitySplitter.getGroup(indexEquality));
            //            std::cout << "      adjacency group count: " <<
            //            adjacencySplitter.getGroupCount() << std::endl;
            for (std::size_t adjacentIndex(0); adjacentIndex < adjacencySplitter.getGroupCount();
                 ++adjacentIndex) {
                //                    std::cout << "         face count is: " <<
                //                    adjacencySplitter.getGroup(adjacentIndex).size() << std::endl;
                const FaceVectorType& candidates = adjacencySplitter.getGroup(adjacentIndex);
                const bool refused = std::any_of(
                    candidates.begin(),
                    candidates.end(),
                    [this](const TopoDS_Face& face) {
                        return std::any_of(
                            refusedFaces.begin(),
                            refusedFaces.end(),
                            [&face](const TopoDS_Face& other) { return other.IsSame(face); }
                        );
                    }
                );
                if (refused) {
                    continue;
                }
                std::vector<std::pair<FaceVectorType, TopoDS_Face>> merges;
                TopoDS_Face whole = (*typeIt)->buildFace(candidates);
                if (!whole.IsNull()) {
                    merges.emplace_back(candidates, whole);
                }
                else if (*typeIt == &getCylinderObject()) {
                    merges = grownCylinderGroups(candidates);
                }
                for (const auto& [faces, newFace] : merges) {
                    const bool direct = *typeIt == &getPlaneObject()
                        && getPlaneObject().builtDirectly();
                    if (!direct) {
                        sewnMerges.push_back(
                            {faces,
                             newFace,
                             *typeIt == &getBSplineObject(),
                             *typeIt == &getCylinderObject()}
                        );
                    }
                    // the created face should have the same orientation as the input faces
                    if (!faces.empty() && newFace.Orientation() != faces[0].Orientation()) {
                        checkFinalShell = true;
                    }
                    if (direct) {
                        inPlace.emplace_back(faces, newFace);
                    }
                    else {
                        facesToSew.push_back(newFace);
                        facesToRemove.insert(facesToRemove.end(), faces.begin(), faces.end());
                    }
                    // the first shape will be marked as modified, i.e. replaced by newFace, all
                    // others are marked as deleted jrheinlaender: IMHO this is not correct because
                    // references to the deleted faces will be broken, whereas they should be
                    // replaced by references to the new face. To achieve this all shapes should be
                    // marked as modified, producing one single new face. This is the inverse
                    // behaviour to faces that are split e.g. by a boolean cut, where one old shape
                    // is marked as modified, producing multiple new shapes
                    for (const auto& f : faces) {
                        modifiedShapes.emplace_back(f, newFace);
                    }
                }
            }
        }
    }
    groupStep.stop();
    Part::KernelBudget::StepTimer assembleStep("refine.once.assemble");
    if (!facesToSew.empty() || !inPlace.empty()) {
        modifiedSignal = true;
        // every face of the shell is a merged one: the shell's sense is checked below
        bool emptyShell = true;
        if (!inPlace.empty()) {
            emptyShell = !placeFaces(inPlace, facesToRemove, facesToSew);
        }
        bool noFaceLeft = false;
        if (!facesToSew.empty()) {
            workShell = ModelRefine::removeFaces(workShell, facesToRemove);
            noFaceLeft = true;
            TopExp_Explorer xp;
            for (xp.Init(workShell, TopAbs_FACE); xp.More(); xp.Next()) {
                noFaceLeft = false;
                break;
            }
            if (inPlace.empty()) {
                emptyShell = noFaceLeft;
            }
        }
        sewnFacesCount += facesToSew.size();
        directPlaneFacesCount += inPlace.size();
        TopTools_IndexedMapOfShape directFaces;
        for (const auto& placed : inPlace) {
            directFaces.Add(placed.second);
        }

        // the sewing, when the merged faces were sewn: its modified faces are the merged faces of
        // the shell (ops#1428)
        std::unique_ptr<BRepBuilderAPI_Sewing> sewing;
        const BRepBuilderAPI_Sewing* sewn = nullptr;
        if (facesToSew.empty()) {
            // only direct faces: the shell has them in place, and nothing is sewn
        }
        else if (!noFaceLeft || facesToSew.size() > 1) {
            sewing = std::make_unique<BRepBuilderAPI_Sewing>();
            BRepBuilderAPI_Sewing& sew = *sewing;
            sewn = sewing.get();
            sew.Add(workShell);
            FaceVectorType::iterator sewIt;
            for (sewIt = facesToSew.begin(); sewIt != facesToSew.end(); ++sewIt) {
                sew.Add(*sewIt);
            }
            {
                Part::KernelBudget::StepTimer sewStep("refine.once.sew");
                sew.Perform();
            }

            // update the list of modifications: every pair, not the first one sewing changed
            // (ops#1044). The first group's pairs were updated and every later group's kept
            // its face from before sewing, which is not in the result; that face was then named
            // as generated from its edges, and a reference to it broke. A B-spline wall merged
            // with a hole across its seam showed it: the hole's halves merge first, and sewing
            // changes both merged faces.
            for (auto& it : modifiedShapes) {
                if (sew.IsModified(it.second)) {
                    it.second = sew.Modified(it.second);
                }
            }

            TopExp_Explorer workShellExplorer;
            std::vector<TopAbs_ShapeEnum> types = {TopAbs_FACE, TopAbs_EDGE, TopAbs_VERTEX};

            // track any modifications created by the reShape operation in the sewer
            for (TopAbs_ShapeEnum& type : types) {
                workShellExplorer.Init(workShell, type);

                for (; workShellExplorer.More(); workShellExplorer.Next()) {
                    const TopoDS_Shape& workShellSubShape = workShellExplorer.Value();

                    if (sew.IsModifiedSubShape(workShellSubShape)) {
                        // we add a modified shape entry even if `workShellSubShape` is already
                        // present as a key for extra info to give the topological naming method.
                        modifiedShapes.emplace_back(
                            workShellSubShape,
                            sew.ModifiedSubShape(workShellSubShape)
                        );
                    }
                }
            }

            try {
                // Sewing hands back a face's INTERNAL vertex (one on none of its edges: a
                // revolved thread cap crossing the wall, rehearsal 5 rb43 at FSLC #31) as a free
                // vertex beside the shell, in a compound. That compound is the shell, and its merge
                // stands; the loose vertex is left out. A compound with anything else (two shells,
                // a free face or edge) stays a failure
                TopoDS_Shape sewed = sew.SewedShape();
                if (!sewed.IsNull() && sewed.ShapeType() == TopAbs_COMPOUND) {
                    TopoDS_Shape shell;
                    int shells = 0;
                    bool others = false;
                    for (TopoDS_Iterator member(sewed); member.More(); member.Next()) {
                        if (member.Value().ShapeType() == TopAbs_SHELL) {
                            ++shells;
                            shell = member.Value();
                        }
                        else if (member.Value().ShapeType() != TopAbs_VERTEX) {
                            others = true;
                        }
                    }
                    if (shells == 1 && !others) {
                        sewed = shell;
                    }
                }
                workShell = TopoDS::Shell(sewed);
            }
            catch (Standard_Failure&) {
                return false;
            }
            // The merged faces' edges cover their gaps on every face again (coverEdgeGap)
            TopTools_IndexedDataMapOfShapeListOfShape edgeFaces;
            TopExp::MapShapesAndAncestors(workShell, TopAbs_EDGE, TopAbs_FACE, edgeFaces);
            for (const auto& sewnFace : facesToSew) {
                const TopoDS_Shape face = sew.IsModified(sewnFace) ? sew.Modified(sewnFace) : sewnFace;
                for (TopExp_Explorer edges(face, TopAbs_EDGE); edges.More(); edges.Next()) {
                    const TopoDS_Edge& edge = TopoDS::Edge(edges.Current());
                    coverEdgeGap(edge, edgeFaces, 10.0 * std::max(BRep_Tool::Tolerance(edge), 1e-5));
                }
            }
        }
        else {
            // workShell has no more faces and we add exactly one face
            BRep_Builder builder;
            builder.MakeShell(workShell);
            FaceVectorType::iterator sewIt;
            for (sewIt = facesToSew.begin(); sewIt != facesToSew.end(); ++sewIt) {
                builder.Add(workShell, *sewIt);
            }
        }

        // ops#1428: on a solid's shell, the circle edges of the faces merged here may be fused
        TopTools_MapOfShape fusableCircles;
        if (wholeCircles) {
            TopTools_IndexedMapOfShape mergedFaces;
            for (const auto& face : facesToSew) {
                mergedFaces.Add(face);
                if (sewn && sewn->IsModified(face)) {
                    mergedFaces.Add(sewn->Modified(face));
                }
            }
            for (int index = 1; index <= directFaces.Extent(); ++index) {
                mergedFaces.Add(directFaces(index));
                // sewing in the same pass may replace a direct face too (the skeptic's 7)
                if (sewn && sewn->IsModified(directFaces(index))) {
                    mergedFaces.Add(sewn->Modified(directFaces(index)));
                }
            }
            TopTools_MapOfShape candidates;
            for (TopExp_Explorer xf(workShell, TopAbs_FACE); xf.More(); xf.Next()) {
                if (!mergedFaces.Contains(xf.Current())) {
                    continue;
                }
                for (TopExp_Explorer xe(xf.Current(), TopAbs_EDGE); xe.More(); xe.Next()) {
                    if (isCircleEdge(TopoDS::Edge(xe.Current()))) {
                        candidates.Add(xe.Current());
                    }
                }
            }
            wholeCircleChains(workShell, candidates, fusableCircles);
        }
        // a group with a circle edge that only this change lets the fuse take: the checks and the
        // naming below are for such groups alone, so every fuse made before is made as before (a
        // circle on a trimmed curve is no Geom_Conic and was never avoided: the skeptic's 3)
        auto newCircleGroup = [&fusableCircles](const TopTools_ListOfShape& edges) {
            for (TopTools_ListIteratorOfListOfShape member(edges); member.More(); member.Next()) {
                if (fusableCircles.Contains(member.Value())) {
                    return true;
                }
            }
            return false;
        };
        TopTools_IndexedMapOfShape map;
#if OCC_VERSION_HEX <= 0x7fffff
        collectConicEdges(workShell, map, fusableCircles);
#endif
        collectSeamEdges(workShell, map);
        // The fuse, checked (above, "The fuse of edges, checked"): run again without the edges
        // whose fused edge fails, until none does
        Part::KernelBudget::StepTimer fuseStep("refine.once.fuseEdges");
        const Tolerances before(workShell);
        std::unique_ptr<BRepLib_FuseEdges> fuser;
        TopTools_DataMapIteratorOfDataMapOfShapeShape mapIt;
        while (true) {
            Part::KernelBudget::StepTimer passStep("fuse.pass");
            Part::KernelBudget::StepTimer findStep("fuse.find");
            fuser = std::make_unique<BRepLib_FuseEdges>(workShell);
            fuser->AvoidEdges(map);
            TopTools_DataMapOfIntegerListOfShape fusedEdges;
            TopTools_DataMapOfIntegerShape resultEdges;
            fuser->Edges(fusedEdges);
            fuser->ResultEdges(resultEdges);
            findStep.stop();
            Part::KernelBudget::StepTimer followStep("fuse.follows");
            const int avoided = map.Extent();
            auto avoid = [&map](const TopTools_ListOfShape& edges) {
                TopTools_ListIteratorOfListOfShape member;
                for (member.Initialize(edges); member.More(); member.Next()) {
                    map.Add(member.Value());
                }
            };
            auto inputTolerance = [](const TopTools_ListOfShape& edges) {
                double tolerance = 0.0;
                TopTools_ListIteratorOfListOfShape member;
                for (member.Initialize(edges); member.More(); member.Next()) {
                    tolerance = std::max(tolerance, BRep_Tool::Tolerance(TopoDS::Edge(member.Value())));
                }
                return tolerance;
            };
            // Before the substitution and the face fix: each fused edge's curves on its faces
            TopTools_DataMapIteratorOfDataMapOfIntegerListOfShape group;
            for (group.Initialize(fusedEdges); group.More(); group.Next()) {
                // a fused circle is kept only as a whole circle (ops#1428)
                if (resultEdges.IsBound(group.Key()) && newCircleGroup(group.Value())
                    && !wholeCircleFuse(TopoDS::Edge(resultEdges(group.Key())), group.Value())) {
                    avoid(group.Value());
                    continue;
                }
                if (resultEdges.IsBound(group.Key())
                    && !fusedEdgeFollowsItsFaces(
                        TopoDS::Edge(resultEdges(group.Key())),
                        group.Value(),
                        growthAllowed(inputTolerance(group.Value()))
                    )) {
                    avoid(group.Value());
                }
            }
            followStep.stop();
            if (map.Extent() != avoided) {
                continue;
            }
            // A pass that holds a whole circle fused here: what its face fix rewrites in place on
            // the shell's edges and vertices is put back with the tolerances when its circles are
            // dropped (ops#1428, skeptic r2 S2). The face fix has run in no pass before this one,
            // so the rerun starts where integration's first face fix starts
            TopTools_MapOfShape newFused;
            for (group.Initialize(fusedEdges); group.More(); group.Next()) {
                if (resultEdges.IsBound(group.Key()) && newCircleGroup(group.Value())) {
                    newFused.Add(resultEdges(group.Key()));
                }
            }
            std::optional<Representations> pristine;
            if (!newFused.IsEmpty()) {
                pristine.emplace(workShell);
            }
            Part::KernelBudget::StepTimer facesStep("fuse.faces");
            TopTools_DataMapOfShapeShape fixedFaces;
            fuser->Faces(fixedFaces);
            facesStep.stop();
            Part::KernelBudget::StepTimer fixStep("fuse.faceFix");
            for (mapIt.Initialize(fixedFaces); mapIt.More(); mapIt.Next()) {
                ShapeFix_Face faceFixer(TopoDS::Face(mapIt.Value()));
                if (directFaces.Contains(mapIt.Key())) {
                    // a direct face's wires are its group's own edges, oriented and crossing
                    // nowhere: the orientation fix classifies every wire against the others (28 s
                    // of 30 on a face of 5700 wires) and the self-intersection search is quadratic
                    // too (ops#1144 step 0)
                    faceFixer.FixOrientationMode() = 0;
                    faceFixer.FixWireTool()->FixSelfIntersectionMode() = 0;
                }
                faceFixer.Perform();
            }
            fixStep.stop();
            Part::KernelBudget::StepTimer raiseStep("fuse.raiseToGap");
            // Each fused edge's tolerance covers its gap on each fixed face, by the exact check:
            // fusedEdgeFollowsItsFaces() reads nine samples and allows growthAllowed(), and the
            // face fix leaves a gap a hair over the tolerance (ops#1223 class R: a hole's two
            // sphere-cylinder edges, fused once the sphere's pieces merge, 1.16e-7 off the
            // cylinder at tolerance 1e-7, and BRepAlgoAPI_Check flagged the face). Raised here,
            // so the check below refuses a fuse that needs more than growthAllowed()
            for (group.Initialize(fusedEdges); group.More(); group.Next()) {
                if (!resultEdges.IsBound(group.Key())) {
                    continue;
                }
                const TopoDS_Edge fused = TopoDS::Edge(resultEdges(group.Key()));
                // a line or a circle on a plane lies on it exactly: no check (a plate's thousands
                // of fused edges, ops#1144)
                double first {}, last {};
                const Handle(Geom_Curve) curve = BRep_Tool::Curve(fused, first, last);
                const bool conic = !curve.IsNull()
                    && (curve->DynamicType() == STANDARD_TYPE(Geom_Line)
                        || curve->DynamicType() == STANDARD_TYPE(Geom_Circle));
                for (mapIt.Initialize(fixedFaces); mapIt.More(); mapIt.Next()) {
                    const TopoDS_Face& face = TopoDS::Face(mapIt.Value());
                    if (conic
                        && BRep_Tool::Surface(face)->DynamicType() == STANDARD_TYPE(Geom_Plane)) {
                        continue;
                    }
                    for (TopExp_Explorer xe(face, TopAbs_EDGE); xe.More(); xe.Next()) {
                        if (xe.Current().IsSame(fused)) {
                            raiseToGap(TopoDS::Edge(xe.Current()), face);
                            break;
                        }
                    }
                }
            }
            raiseStep.stop();
            Part::KernelBudget::StepTimer grownStep("fuse.grown");
            // After them: no tolerance grew, of a fused edge or of anything the shape had
            std::vector<const TopTools_ListOfShape*> grown;
            bool newCircles = false;
            for (group.Initialize(fusedEdges); group.More(); group.Next()) {
                if (!resultEdges.IsBound(group.Key())) {
                    continue;
                }
                newCircles = newCircles || newCircleGroup(group.Value());
                if (BRep_Tool::Tolerance(TopoDS::Edge(resultEdges(group.Key())))
                    > growthAllowed(inputTolerance(group.Value()))) {
                    grown.push_back(&group.Value());
                }
            }
            // A face fixed next to a fused circle that no longer checks valid (other than a direct
            // face, whose wires are its group's own): badMergeFaces() would refuse the merges that
            // touch it, so the circles are dropped first instead (ops#1428, skeptic r2 S3)
            bool spoiled = false;
            if (newCircles) {
                for (mapIt.Initialize(fixedFaces); mapIt.More() && !spoiled; mapIt.Next()) {
                    if (directFaces.Contains(mapIt.Key())) {
                        continue;
                    }
                    const TopoDS_Face& face = TopoDS::Face(mapIt.Value());
                    bool holds = false;
                    for (TopExp_Explorer xe(face, TopAbs_EDGE); xe.More() && !holds; xe.Next()) {
                        holds = newFused.Contains(xe.Current());
                    }
                    if (!holds) {
                        continue;
                    }
                    try {
                        spoiled = !Part::KernelBudget::checkValid(face);
                    }
                    catch (const Standard_Failure&) {
                        spoiled = true;
                    }
                }
            }
            bool grew = false;
            bool dropCircles = false;
            if (newCircles && (!grown.empty() || before.grew() || spoiled)) {
                // Any growth with a whole circle fused: the circles are avoided first (ops#1428;
                // ops#1303 fix B's review r1 F1, and the skeptic's 4). Their face fix may be what
                // grew a line's fuse or the shell, and avoiding that would drop a fuse made before
                // circles were fused. When it grows again without them, the rule below holds
                for (group.Initialize(fusedEdges); group.More(); group.Next()) {
                    if (resultEdges.IsBound(group.Key()) && newCircleGroup(group.Value())) {
                        avoid(group.Value());
                    }
                }
                grew = true;
                dropCircles = true;
            }
            else {
                for (const TopTools_ListOfShape* edges : grown) {
                    avoid(*edges);
                    grew = true;
                }
                if (!grew && before.grew()) {
                    // not one fused edge's own: none of this fuse is kept
                    for (group.Initialize(fusedEdges); group.More(); group.Next()) {
                        avoid(group.Value());
                    }
                    grew = true;
                }
            }
            if (!grew || map.Extent() == avoided) {
                break;
            }
            before.putBack();
            if (dropCircles && pristine) {
                pristine->putBack();
            }
        }
        BRepLib_FuseEdges& edgeFuse = *fuser;
        TopTools_DataMapOfShapeShape affectedFaces;
        edgeFuse.Faces(affectedFaces);
        workShell = TopoDS::Shell(edgeFuse.Shape());
        fuseStep.stop();

        // A difference of orientation between original and fused faces was previously detected
        // or every face was replaced, so sewing chose the shell's sense from the new faces alone
        if (checkFinalShell || emptyShell) {
            // BRep_Tool::IsClosed: ShapeAnalysis_Shell's HasFreeEdges() reads what
            // CheckOrientedShells() found, and after LoadShells() alone it called every shell
            // closed: an open shell's volume, a sign of noise, then turned its merged face over
            // (review pr1051-r2 R1)
            if (BRep_Tool::IsClosed(workShell)) {
                // the shell is closed: its volume takes the sign of the input's when that is closed
                // too, else it is made positive. OCCT's default integration can give a long curved
                // B-spline face's solid the wrong sign (ops#414). A void's shell has a negative
                // volume: forced positive, or sewn from merged faces only, it came back turned
                // outward, an invalid solid with the void's volume added (review pr1051-r1 V1)
                const bool inward = !inputShell.IsNull() && BRep_Tool::IsClosed(inputShell)
                    && Part::MassProperties::volume(inputShell) < 0;
                if ((Part::MassProperties::volume(workShell) < 0) != inward) {
                    workShell = TopoDS::Shell(workShell.Reversed());
                }
                senseChecked = true;
            }
            else if (checkFinalShell) {
                // an open shell, as before (the old check let it through as closed): made positive.
                // One whose every face was replaced keeps the sense sewing gave it
                if (Part::MassProperties::volume(workShell) < 0) {
                    workShell = TopoDS::Shell(workShell.Reversed());
                }
            }
        }
        Part::KernelBudget::StepTimer modsStep("refine.once.modifications");
        // update the list of modifications
        TopTools_DataMapOfShapeShape faceMap;
        edgeFuse.Faces(faceMap);
        for (mapIt.Initialize(faceMap); mapIt.More(); mapIt.Next()) {
            bool isModifiedShape = false;
            for (auto& it : modifiedShapes) {
                if (mapIt.Key().IsSame(it.second)) {
                    // Note: IsEqual() for some reason does not work
                    it.second = mapIt.Value();
                    isModifiedShape = true;
                }
            }
            if (!isModifiedShape) {
                // Catch faces that were not united but whose boundary was changed (probably because
                // several adjacent faces were united)
                // See https://sourceforge.net/apps/mantisbt/free-cad/view.php?id=873
                modifiedShapes.emplace_back(mapIt.Key(), mapIt.Value());
            }
        }
        // Handle edges that were fused. See
        // https://sourceforge.net/apps/mantisbt/free-cad/view.php?id=873
        TopTools_DataMapOfIntegerListOfShape oldEdges;
        TopTools_DataMapOfIntegerShape newEdges;
        edgeFuse.Edges(oldEdges);
        edgeFuse.ResultEdges(newEdges);
        // A fused circle's pieces may be sewing's copies, logged above as each original edge's
        // modification: those pairs go on to the fused circle, as the faces' pairs do. Unchained,
        // the mapper finds neither the copy in the input nor the original's copy in the result,
        // names the circle from its faces, and a reference to a piece breaks (ops#1428; ops#1303
        // fix B, row 10). Whole circles only: every other fuse is named as before
        NCollection_DataMap<TopoDS_Shape, std::vector<std::size_t>, TopTools_ShapeMapHasher> pairsByResult;
        TopTools_DataMapIteratorOfDataMapOfIntegerListOfShape edgeMapIt;
        for (edgeMapIt.Initialize(oldEdges); edgeMapIt.More(); edgeMapIt.Next()) {
            if (newEdges.IsBound(edgeMapIt.Key()) && newCircleGroup(edgeMapIt.Value())) {
                for (std::size_t index = 0; index < modifiedShapes.size(); ++index) {
                    const TopoDS_Shape& result = modifiedShapes[index].second;
                    if (!result.IsNull() && result.ShapeType() == TopAbs_EDGE) {
                        if (!pairsByResult.IsBound(result)) {
                            pairsByResult.Bind(result, std::vector<std::size_t>());
                        }
                        pairsByResult.ChangeFind(result).push_back(index);
                    }
                }
                break;
            }
        }
        for (edgeMapIt.Initialize(oldEdges); edgeMapIt.More(); edgeMapIt.Next()) {
            const TopTools_ListOfShape& edges = edgeMapIt.Value();
            int idx = edgeMapIt.Key();
            const bool circle = newEdges.IsBound(idx) && newCircleGroup(edges);
            TopTools_ListIteratorOfListOfShape edgeIt;
            for (edgeIt.Initialize(edges); edgeIt.More(); edgeIt.Next()) {
                if (newEdges.IsBound(idx)) {
                    if (circle && pairsByResult.IsBound(edgeIt.Value())) {
                        for (std::size_t index : pairsByResult.Find(edgeIt.Value())) {
                            modifiedShapes[index].second = newEdges(idx);
                        }
                    }
                    modifiedShapes.emplace_back(edgeIt.Value(), newEdges(idx));
                }
            }
            // TODO: Handle vertices that have disappeared in the fusion of the edges
        }
    }
    return true;
}

// The direct plane faces go into the shell in place of their groups (ops#1144): the shell's faces
// in their order, each group's merged face where the group's first face was, none of the group's
// other faces. Sewing replaced nothing on such a shell (a 22927-face body: every face and edge of
// the sewn shell was one of this one's) and took 423 s. The faces are the explorer's, with the
// shell's orientation and location composed, which is the frame the group faces and so the merged
// faces are in; the new shell is FORWARD with no location, as sewing's output is. A group with a
// face that occurs twice in the shell is sewn instead. False when no face of the shell is left
// that is in no group (the old "empty shell": the sense is then checked)
bool FaceUniter::placeFaces(
    std::vector<std::pair<FaceVectorType, TopoDS_Face>>& inPlace,
    FaceVectorType& facesToRemove,
    FaceVectorType& facesToSew
)
{
    TopTools_IndexedDataMapOfShapeListOfShape occurrences;
    for (TopExp_Explorer xp(workShell, TopAbs_FACE); xp.More(); xp.Next()) {
        const int index = occurrences.FindIndex(xp.Current());
        if (index == 0) {
            TopTools_ListOfShape list;
            list.Append(xp.Current());
            occurrences.Add(xp.Current(), list);
        }
        else {
            occurrences.ChangeFromIndex(index).Append(xp.Current());
        }
    }
    TopTools_DataMapOfShapeShape firstFaces;
    TopTools_IndexedMapOfShape groupFaces;
    for (auto it = inPlace.begin(); it != inPlace.end();) {
        const bool twice = std::any_of(it->first.begin(), it->first.end(), [&](const TopoDS_Face& face) {
            const int index = occurrences.FindIndex(face);
            return index == 0 || occurrences.FindFromIndex(index).Extent() != 1;
        });
        if (twice) {
            facesToSew.push_back(it->second);
            facesToRemove.insert(facesToRemove.end(), it->first.begin(), it->first.end());
            it = inPlace.erase(it);
            continue;
        }
        firstFaces.Bind(it->first.front(), it->second);
        for (const auto& face : it->first) {
            groupFaces.Add(face);
        }
        ++it;
    }
    TopTools_IndexedMapOfShape sewnFaces;
    for (const auto& face : facesToRemove) {
        sewnFaces.Add(face);
    }
    BRep_Builder builder;
    TopoDS_Shell shell;
    builder.MakeShell(shell);
    bool unmergedLeft = false;
    for (TopExp_Explorer xp(workShell, TopAbs_FACE); xp.More(); xp.Next()) {
        const TopoDS_Shape& face = xp.Current();
        if (firstFaces.IsBound(face)) {
            builder.Add(shell, firstFaces(face));
        }
        else if (!groupFaces.Contains(face)) {
            builder.Add(shell, face);
            unmergedLeft = unmergedLeft || !sewnFaces.Contains(face);
        }
    }
    shell.Closed(BRep_Tool::IsClosed(shell));
    workShell = shell;
    return unmergedLeft;
}

void ModelRefine::refineCounters(unsigned long& directPlaneFaces, unsigned long& sewnFaces)
{
    directPlaneFaces = directPlaneFacesCount.load();
    sewnFaces = sewnFacesCount.load();
}

void ModelRefine::cylinderCheckCounters(unsigned long& refused, unsigned long& keptByGaps)
{
    refused = cylinderRefusedCount.load();
    keptByGaps = cylinderKeptByGapsCount.load();
}

bool ModelRefine::refuseCylindersForTests(bool on)
{
    const bool was = refuseCylindersHere;
    refuseCylindersHere = on;
    return was;
}

void FaceUniter::fixOrientation(const TopoDS_Shell& shell)
{
    // a shell whose sense process() set from the input's volume keeps it: the orientation flags
    // alone turned a void's shell rebuilt from merged faces outward again (review pr1051-r1 V1)
    if (senseChecked) {
        return;
    }
    if (shell.Orientation() != workShell.Orientation()) {
        workShell.Reverse();
    }
}

/////////////////////////////////////////////////////////////////////////////////////////////////////////

// BRepBuilderAPI_RefineModel implement a way to log all modifications on the faces

namespace
{
// Adds the members of `shape` of the given type, recursing into its sub-compounds only
void addFreeMembers(
    const TopoDS_Shape& shape,
    TopAbs_ShapeEnum type,
    BRep_Builder& builder,
    TopoDS_Compound& comp
)
{
    for (TopoDS_Iterator it(shape); it.More(); it.Next()) {
        const TopoDS_Shape& member = it.Value();
        if (member.IsNull()) {
            continue;
        }
        if (member.ShapeType() == TopAbs_COMPOUND) {
            addFreeMembers(member, type, builder, comp);
        }
        else if (member.ShapeType() == type) {
            builder.Add(comp, member);
        }
    }
}
}  // namespace

Part::BRepBuilderAPI_RefineModel::BRepBuilderAPI_RefineModel(const TopoDS_Shape& shape)
{
    myShape = shape;
    Build();
}

#if OCC_VERSION_HEX >= 0x070600
void Part::BRepBuilderAPI_RefineModel::Build(const Message_ProgressRange&)
#else
void Part::BRepBuilderAPI_RefineModel::Build()
#endif
{
    if (myShape.IsNull()) {
        throw Standard_Failure("Cannot remove splitter from empty shape");
    }
    const unsigned long notKeptBefore = cylinderNotKeptHere;

    if (myShape.ShapeType() == TopAbs_SOLID) {
        const TopoDS_Solid& solid = TopoDS::Solid(myShape);
        BRepBuilderAPI_MakeSolid mkSolid;
        TopExp_Explorer it;
        for (it.Init(solid, TopAbs_SHELL); it.More(); it.Next()) {
            const TopoDS_Shell& currentShell = TopoDS::Shell(it.Current());
            ModelRefine::FaceUniter uniter(currentShell, true);
            if (uniter.process()) {
                if (uniter.isModified()) {
                    const TopoDS_Shell& newShell = uniter.getShell();
                    mkSolid.Add(newShell);
                    LogModifications(uniter);
                }
                else {
                    mkSolid.Add(currentShell);
                }
            }
            else {
                throw Standard_Failure("Removing splitter failed");
            }
        }
        myShape = mkSolid.Solid();
    }
    else if (myShape.ShapeType() == TopAbs_SHELL) {
        const TopoDS_Shell& shell = TopoDS::Shell(myShape);
        ModelRefine::FaceUniter uniter(shell, false);
        if (uniter.process()) {
            // TODO: Why not check for uniter.isModified()?
            myShape = uniter.getShell();
            LogModifications(uniter);
        }
        else {
            throw Standard_Failure("Removing splitter failed");
        }
    }
    else if (myShape.ShapeType() == TopAbs_COMPOUND) {
        BRep_Builder builder;
        TopoDS_Compound comp;
        builder.MakeCompound(comp);

        TopExp_Explorer xp;
        // solids
        for (xp.Init(myShape, TopAbs_SOLID); xp.More(); xp.Next()) {
            const TopoDS_Solid& solid = TopoDS::Solid(xp.Current());
            BRepTools_ReShape reshape;
            TopExp_Explorer it;
            int countShells = 0;
            for (it.Init(solid, TopAbs_SHELL); it.More(); it.Next()) {
                countShells++;
                const TopoDS_Shell& currentShell = TopoDS::Shell(it.Current());
                ModelRefine::FaceUniter uniter(currentShell, true);
                if (uniter.process()) {
                    if (uniter.isModified()) {
                        if (countShells > 1) {
                            uniter.fixOrientation(currentShell);
                        }
                        const TopoDS_Shell& newShell = uniter.getShell();
                        reshape.Replace(currentShell, newShell);
                        LogModifications(uniter);
                    }
                }
                else {
                    // kept as it was; the caller may try another way (makeElementRefine)
                    mySkippedShells = true;
                }
            }
            builder.Add(comp, reshape.Apply(solid));
        }
        // free shells
        for (xp.Init(myShape, TopAbs_SHELL, TopAbs_SOLID); xp.More(); xp.Next()) {
            const TopoDS_Shell& shell = TopoDS::Shell(xp.Current());
            ModelRefine::FaceUniter uniter(shell, false);
            if (uniter.process()) {
                builder.Add(comp, uniter.getShell());
                LogModifications(uniter);
            }
            else {
                // kept as it was (it used to be dropped from the result)
                builder.Add(comp, shell);
                mySkippedShells = true;
            }
        }
        // the rest: the compound's own faces, wires, edges and vertices, in that order. Only the
        // compound's members (its sub-compounds' too), not an explorer's "not under an X": a
        // solid's or a face's INTERNAL vertex is under no edge, and was added again as a free
        // vertex beside its solid (a thread's vertex touching the face it was fused onto,
        // FSLC #30), which made every later fuse with the body "not allowed" (ops#640)
        for (TopAbs_ShapeEnum type : {TopAbs_FACE, TopAbs_WIRE, TopAbs_EDGE, TopAbs_VERTEX}) {
            addFreeMembers(myShape, type, builder, comp);
        }

        myShape = comp;
    }

    myRefusedCylinders = cylinderNotKeptHere != notKeptBefore;
    Done();
}

void Part::BRepBuilderAPI_RefineModel::LogModifications(const ModelRefine::FaceUniter& uniter)
{
    const std::vector<ShapePairType>& modShapes = uniter.getModifiedShapes();
    for (const auto& it : modShapes) {
        TopTools_ListOfShape list;
        list.Append(it.second);
        myModified.Bind(it.first, list);
    }
    const ShapeVectorType& delShapes = uniter.getDeletedShapes();
    for (const auto& it : delShapes) {
        myDeleted.Append(it);
    }
}

const TopTools_ListOfShape& Part::BRepBuilderAPI_RefineModel::Modified(const TopoDS_Shape& S)
{
    if (myModified.IsBound(S)) {
        return myModified.Find(S);
    }
    else {
        return myEmptyList;
    }
}

Standard_Boolean Part::BRepBuilderAPI_RefineModel::IsDeleted(const TopoDS_Shape& S)
{
    TopTools_ListIteratorOfListOfShape it;
    for (it.Initialize(myDeleted); it.More(); it.Next()) {
        if (it.Value().IsSame(S)) {
            return Standard_True;
        }
    }

    return Standard_False;
}
