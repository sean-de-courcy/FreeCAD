// SPDX-License-Identifier: LGPL-2.1-or-later
/****************************************************************************
 *                                                                          *
 *   Copyright (c) 2022 Zheng, Lei <realthunder.dev@gmail.com>              *
 *   Copyright (c) 2023 FreeCAD Project Association                         *
 *                                                                          *
 *   This file is part of FreeCAD.                                          *
 *                                                                          *
 *   FreeCAD is free software: you can redistribute it and/or modify it     *
 *   under the terms of the GNU Lesser General Public License as            *
 *   published by the Free Software Foundation, either version 2.1 of the   *
 *   License, or (at your option) any later version.                        *
 *                                                                          *
 *   FreeCAD is distributed in the hope that it will be useful, but         *
 *   WITHOUT ANY WARRANTY; without even the implied warranty of             *
 *   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU       *
 *   Lesser General Public License for more details.                        *
 *                                                                          *
 *   You should have received a copy of the GNU Lesser General Public       *
 *   License along with FreeCAD. If not, see                                *
 *   <https://www.gnu.org/licenses/>.                                       *
 *                                                                          *
 ***************************************************************************/

#include <BRepBuilderAPI_ModifyShape.hxx>
#include <BRepTools_Modification.hxx>
#include <GeomLib_IsPlanarSurface.hxx>
#include <GeomProjLib.hxx>
#include <Geom_BSplineCurve.hxx>
#include <Geom_BSplineSurface.hxx>
#include <Geom_BezierCurve.hxx>
#include <Geom_BezierSurface.hxx>
#include <Geom_Line.hxx>
#include <Geom_Conic.hxx>
#include <Geom_TrimmedCurve.hxx>
#include <Geom_RectangularTrimmedSurface.hxx>
#include <Geom_SurfaceOfLinearExtrusion.hxx>
#include <ShapeAnalysis_Surface.hxx>
#include <ShapeFix_Edge.hxx>
#include <ElCLib.hxx>
#include <GeomAPI.hxx>
#include <gce_MakeCirc.hxx>
#include <Geom_Circle.hxx>
#include <Geom_CylindricalSurface.hxx>
#include <Geom_ConicalSurface.hxx>
#include <Geom_SphericalSurface.hxx>
#include <GeomAPI_IntSS.hxx>
#include <GeomConvert_CompCurveToBSplineCurve.hxx>
#include <Geom_BoundedCurve.hxx>
#include <gp_Cone.hxx>
#include <gp_Cylinder.hxx>
#include <gp_Sphere.hxx>
#include <gp_Pnt2d.hxx>
#include <TopTools_IndexedDataMapOfShapeListOfShape.hxx>
#include <gp_Lin.hxx>
#include <algorithm>
#include <Geom2d_TrimmedCurve.hxx>
#include <Geom2d_Line.hxx>
#include <functional>
#include <BRepTools_ReShape.hxx>
#include <BRepTools_History.hxx>
#include <array>
#include <cmath>
#include <numbers>
#include <charconv>
#include <chrono>
#include <cstdlib>
#include <fstream>
#include <mutex>
#include <string>
#include <cctype>
#include <cstring>
#include <map>
#include <set>
#include <exception>
#include <limits>
#include <memory>
#include <numeric>
#include <optional>
#include <sstream>
#include <tuple>
#include <unordered_set>
#include <vector>

#ifndef _Standard_Version_HeaderFile
# include <Standard_Version.hxx>
#endif

#include <BRepAdaptor_Curve.hxx>
#include <BRepAdaptor_CompCurve.hxx>
#if OCC_VERSION_HEX < 0x070600
# include <BRepAdaptor_HCurve.hxx>
# include <BRepAdaptor_HCompCurve.hxx>
#endif

#include <Base/Profiler.h>
#include <BRepAlgoAPI_Defeaturing.hxx>
#include <BRepAlgoAPI_Splitter.hxx>
#include <BRepBndLib.hxx>
#include <BRepBuilderAPI_MakeWire.hxx>
#include <BRepCheck_Analyzer.hxx>
#include <BRepExtrema_DistShapeShape.hxx>
#include <BRepFill.hxx>
#include <BRepFill_Generator.hxx>
#include <BOPTools_AlgoTools3D.hxx>
#include <BRepAdaptor_Surface.hxx>
#include <BRepIntCurveSurface_Inter.hxx>
#include <BRepTopAdaptor_FClass2d.hxx>
#include <BRepTools.hxx>
#include <IntTools_Context.hxx>
#include <IntTools_FClass2d.hxx>
#include <BRep_Builder.hxx>
#include <BRep_Tool.hxx>
#include <Mod/Part/App/FCBRepAlgoAPI_BooleanOperation.h>
#include <Mod/Part/App/FCBRepAlgoAPI_Common.h>
#include <Mod/Part/App/FCBRepAlgoAPI_Cut.h>
#include <Mod/Part/App/FCBRepAlgoAPI_Fuse.h>
#include <Mod/Part/App/FCBRepAlgoAPI_Section.h>
#include <BRepBuilderAPI_Copy.hxx>
#include <BRepBuilderAPI_FindPlane.hxx>
#include <Geom_Plane.hxx>
#include <Geom_Curve.hxx>
#include <Geom_Surface.hxx>
#include <gp.hxx>
#include <GeomAPI_ProjectPointOnCurve.hxx>
#include <GeomAPI_ProjectPointOnSurf.hxx>
#include <GeomLProp_SLProps.hxx>
#include <BRepBuilderAPI_GTransform.hxx>
#include <BRepBuilderAPI_MakeEdge.hxx>
#include <BRepBuilderAPI_MakeFace.hxx>
#include <BRepBuilderAPI_MakeSolid.hxx>
#include <BRepBuilderAPI_MakeVertex.hxx>
#include <BRepBuilderAPI_NurbsConvert.hxx>
#include <BRepBuilderAPI_Transform.hxx>
#include <BRepFilletAPI_MakeChamfer.hxx>
#include <BRepFilletAPI_MakeFillet.hxx>
#include <BRepLib.hxx>
#include <BRepOffsetAPI_DraftAngle.hxx>
#include <BRepOffsetAPI_MakeFilling.hxx>
#include <BRepOffsetAPI_MakePipe.hxx>
#include <BRepOffsetAPI_MakeEvolved.hxx>
#include <BRepOffsetAPI_MakeThickSolid.hxx>
#include <BRepPrimAPI_MakeRevol.hxx>
#include <BRepPrimAPI_MakePrism.hxx>
#include <BRepProj_Projection.hxx>
#include <BRepTools_WireExplorer.hxx>
#include <GCPnts_QuasiUniformDeflection.hxx>
#include <Geom2d_Curve.hxx>
#include <Geom2dAdaptor_Curve.hxx>
#include <BndLib_Add2dCurve.hxx>
#include <BRepAlgoAPI_Common.hxx>
#include <BRepAlgoAPI_Cut.hxx>
#include <BRepPrimAPI_MakeBox.hxx>
#include <Bnd_Box.hxx>
#include <Bnd_Box2d.hxx>
#include <GeomConvert.hxx>
#include <GeomFill_BezierCurves.hxx>
#include <GeomFill_BSplineCurves.hxx>
#include <Precision.hxx>
#include <TColStd_Array1OfReal.hxx>
#include <BRepGProp.hxx>
#include <GProp_GProps.hxx>
#include <TopExp.hxx>
#include <TopExp_Explorer.hxx>
#include <TopoDS_Iterator.hxx>
#include <TopTools_DataMapOfShapeInteger.hxx>
#include <TopTools_DataMapOfShapeListOfShape.hxx>
#include <TopTools_IndexedMapOfShape.hxx>
#include <BRepOffsetAPI_MakePipeShell.hxx>
#include <ShapeAnalysis_FreeBounds.hxx>
#include <ShapeBuild_ReShape.hxx>
#include <ShapeConstruct_Curve.hxx>
#include <ShapeUpgrade_ShellSewing.hxx>
#include <ShapeUpgrade_UnifySameDomain.hxx>
#include <TopTools_MapOfShape.hxx>
#include <StdFail_NotDone.hxx>
#include <Standard_OutOfMemory.hxx>
#include <OSD_Exception.hxx>
#include <OSD_Signal.hxx>
#include <TopTools_HSequenceOfShape.hxx>
#include <ShapeFix_Face.hxx>
#include <ShapeFix_Shape.hxx>
#include <ShapeFix_Solid.hxx>
#include <ShapeFix_ShapeTolerance.hxx>
#include <gp.hxx>
#include <gp_Ax3.hxx>
#include <gp_Pln.hxx>
#include <gp_Vec2d.hxx>
#include <BRepFill_CompatibleWires.hxx>

#include <boost/algorithm/string/predicate.hpp>

#include <utility>

#include <OSD_Parallel.hxx>

#include <FCConfig.h>

#include "modelRefine.h"
#include "CrossSection.h"
#include "FilletFallback.h"
#include "RollingBallBlend.h"
#include "BlendSeamJoin.h"
#include "MassProperties.h"
#include "TopoShape.h"
#include "TopoShapeOpCode.h"
#include "TopoShapeRepair.h"
#include "TopoShapeCache.h"
#include "TopoShapeMapper.h"
#include "TopoShapeMatch.h"
#include "NamingHash.h"
#include "NameSetOrder.h"
#include "FaceMaker.h"
#include "Geometry.h"
#include "BRepOffsetAPI_MakeOffsetFix.h"
#include "PipeShellApproximation.h"
#include "KernelBudget.h"
#include "KernelBudgetUncounted.h"
#include "StepTimes.h"
#include "ValidFaces.h"
#include "PrismUntilPick.h"
#include "ProgressIndicator.h"
#include "ShapeAnalysis_FreeBoundsFix.h"
#include "SweepFrenet.h"

#include <App/Application.h>
#include <App/Document.h>
#include <App/ElementMap.h>
#include <App/ElementNamingUtils.h>
#include <App/ElementSolver.h>
#include <App/NameTable.h>
#include <Base/BoundBox.h>
#include <Base/Exception.h>
#include <Base/Sequencer.h>
#include <Base/Tools.h>
#include <SignalException.h>
#include <ShapeAnalysis_FreeBoundsProperties.hxx>
#include <BRepFeat_MakeRevol.hxx>

#include "Tools.h"

FC_LOG_LEVEL_INIT("TopoShape", true, true)  // NOLINT

#if OCC_VERSION_HEX >= 0x070600
using Adaptor3d_HCurve = Adaptor3d_Curve;
using BRepAdaptor_HCurve = BRepAdaptor_Curve;
using BRepAdaptor_HCompCurve = BRepAdaptor_CompCurve;
#endif

namespace Part
{

static void expandCompound(const TopoShape& shape, std::vector<TopoShape>& res)
{
    if (shape.isNull()) {
        FC_THROWM(NullShapeException, "Null input shape");
    }
    if (shape.getShape().ShapeType() != TopAbs_COMPOUND) {
        res.push_back(shape);
        return;
    }
    for (auto& s : shape.getSubTopoShapes()) {
        expandCompound(s, res);
    }
}

namespace
{
/// A name in the form of a map that interns or not (ops#6), as ElementMap::setElementName stores it
Data::MappedName toMapForm(const Data::MappedName& name, bool interned)
{
    auto& table = Data::NameTable::instance();
    if (interned) {
        std::string text = name.toString();
        std::string form = table.toInterned(text);
        return form == text ? name : Data::MappedName(form);
    }
    if (name.find(std::string(1, Data::NameTable::Marker)) < 0) {
        return name;
    }
    return Data::MappedName(table.toPlain(name.toString()));
}

/// The names of an input, in this shape's form, so that a builder's uniqueness counts see one
/// form when its inputs differ in it (a plain and an interned document's shapes)
void toMapForm(
    std::vector<std::pair<Data::MappedName, Data::ElementIDRefs>>& names,
    const TopoShape& input,
    const TopoShape& result
)
{
    if (input.getInternNames() == result.getInternNames()) {
        return;
    }
    for (auto& entry : names) {
        entry.first = toMapForm(entry.first, result.getInternNames());
    }
}

/// A shape built from an interned input interns its names too (ops#6): the document's switch
/// reaches every shape built from its features' shapes, along with the algorithm
void inheritInternNames(TopoShape& result, const TopoShape& input)
{
    if (input.getInternNames() && !result.getInternNames()) {
        result.setInternNames(true);
    }
}

void inheritInternNames(TopoShape& result, const std::vector<TopoShape>& inputs)
{
    for (const auto& input : inputs) {
        inheritInternNames(result, input);
    }
}
}  // namespace

void TopoShape::initCache(int reset) const
{
    if (reset > 0 || !_cache || _cache->isTouched(_Shape)) {
        if (_parentCache) {
            _parentCache.reset();
            _subLocation.Identity();
        }
        _cache = std::make_shared<TopoShapeCache>(_Shape);
    }
}

Data::ElementMapPtr TopoShape::resetElementMap(Data::ElementMapPtr elementMap)
{
    // Ancestry::clear() emptied only the unread topoShapes vector, removed for ops#1303,
    // so a cache that is kept needs nothing here.
    if (!(_cache && elementMap != this->elementMap(false))) {
        initCache();
    }
    if (elementMap) {
        _cache->cachedElementMap = elementMap;
        _cache->subLocation.Identity();
        _cache->selectedHistoryAlgorithm = getHistoryAlgorithm();
        _subLocation.Identity();
        _parentCache.reset();
    }
    return Data::ComplexGeoData::resetElementMap(elementMap);
}

void TopoShape::dropElementNaming()
{
    resetElementMap();
    Tag = 0;
    Hasher = nullptr;
    initCache(1);
}

void TopoShape::flushElementMap() const
{
    initCache();
    if (!elementMap(false) && this->_cache) {
        if (this->_cache->cachedElementMap) {
            const_cast<TopoShape*>(this)->resetElementMap(this->_cache->cachedElementMap);
        }
        else if (this->_parentCache) {
            // The parent's algorithm is this shape's, copied when it was taken from the parent
            // (TopoShapeCache::Ancestry::_getTopoShape). The cache's own copy is set only with
            // an element map, so for a parent without one it says V2 even in V1 (ops#30).
            TopoShape parent(
                this->Tag,
                this->Hasher,
                this->_parentCache->shape,
                getHistoryAlgorithm()
            );
            parent._cache = _parentCache;
            parent.flushElementMap();
            TopoShape self(
                this->Tag,
                this->Hasher,
                this->_Shape.Located(this->_subLocation * this->_cache->subLocation),
                getHistoryAlgorithm()
            );
            self._cache = _cache;
            self.setHistoryAlgorithm(parent.getHistoryAlgorithm());
            self.mapSubElement(parent);
            this->_parentCache.reset();
            this->_subLocation.Identity();
            const_cast<TopoShape*>(this)->resetElementMap(self.elementMap());
        }
    }
}

void TopoShape::setShape(const TopoDS_Shape& shape, bool resetElementMap)
{
    if (resetElementMap) {
        this->resetElementMap();
    }
    else if (_cache && _cache->isTouched(shape)) {
        this->flushElementMap();
    }
    //_Shape._Shape = shape; // TODO: Replace the next line with this once ShapeProtector is
    // available.
    _Shape = shape;
    if (_cache) {
        initCache();
    }
}


TopoDS_Shape& TopoShape::move(TopoDS_Shape& tds, const TopLoc_Location& location)
{
#if OCC_VERSION_HEX < 0x070600
    tds.Move(location);
#else
    tds.Move(location, false);
#endif
    return tds;
}

TopoDS_Shape TopoShape::moved(const TopoDS_Shape& tds, const TopLoc_Location& location)
{
#if OCC_VERSION_HEX < 0x070600
    return tds.Moved(location);
#else
    return tds.Moved(location, false);
#endif
}

TopoDS_Shape& TopoShape::move(TopoDS_Shape& tds, const gp_Trsf& transfer)
{
#if OCC_VERSION_HEX < 0x070600
    static constexpr double scalePrecision {1e-14};
    if (std::abs(transfer.ScaleFactor()) > scalePrecision)
#else
    if (std::abs(transfer.ScaleFactor()) > TopLoc_Location::ScalePrec())
#endif
    {
        auto transferCopy(transfer);
        transferCopy.SetScaleFactor(1.0);
        tds.Move(transferCopy);
    }
    else {
        tds.Move(transfer);
    }
    return tds;
}

TopoDS_Shape TopoShape::moved(const TopoDS_Shape& tds, const gp_Trsf& transfer)
{
    TopoDS_Shape sCopy(tds);
    return move(sCopy, transfer);
}

TopoDS_Shape& TopoShape::locate(TopoDS_Shape& tds, const TopLoc_Location& loc)
{
    tds.Location(TopLoc_Location());
    return move(tds, loc);
}

TopoDS_Shape TopoShape::located(const TopoDS_Shape& tds, const TopLoc_Location& loc)
{
    auto sCopy(tds);
    sCopy.Location(TopLoc_Location());
    return moved(sCopy, loc);
}

TopoDS_Shape& TopoShape::locate(TopoDS_Shape& tds, const gp_Trsf& transfer)
{
    tds.Location(TopLoc_Location());
    return move(tds, transfer);
}

TopoDS_Shape TopoShape::located(const TopoDS_Shape& tds, const gp_Trsf& transfer)
{
    auto sCopy(tds);
    sCopy.Location(TopLoc_Location());
    return moved(sCopy, transfer);
}

void TopoShape::operator=(const TopoShape& sh)
{
    if (this != &sh) {
        // Drop the old map and take the shape without setShape(), which built a cache for the old
        // and one for the new shape that the next lines dropped (ops#1145): only the map is reset.
        Data::ComplexGeoData::resetElementMap();
        this->_Shape = sh.getShape();
        this->Tag = sh.Tag;
        this->Hasher = sh.Hasher;
        this->_cache = sh._cache;
        this->_parentCache = sh._parentCache;
        this->_subLocation = sh._subLocation;
        setHistoryAlgorithm(sh.getHistoryAlgorithm());
        setInternNames(sh.getInternNames());
        resetElementMap(sh.elementMap(false));
    }
}

int TopoShape::findShape(const TopoDS_Shape& subshape) const
{
    initCache();
    return _cache->findShape(_Shape, subshape);
}


TopoDS_Shape TopoShape::findShape(const char* name) const
{
    if (!name) {
        return {};
    }

    Data::MappedElement res = getElementName(name);
    if (!res.index) {
        return {};
    }

    auto idx = shapeTypeAndIndex(name);
    if (idx.second == 0) {
        return {};
    }
    initCache();
    return _cache->findShape(_Shape, idx.first, idx.second);
}

TopoDS_Shape TopoShape::findShape(TopAbs_ShapeEnum type, int idx) const
{
    initCache();
    return _cache->findShape(_Shape, type, idx);
}

std::vector<TopoShape> TopoShape::findSubShapesWithSharedVertex(
    const TopoShape& subshape,
    std::vector<std::string>* names,
    Data::SearchOptions options,
    double tol,
    double atol
) const
{
    bool checkGeometry = options.testFlag(Data::SearchOption::CheckGeometry);
    bool singleSearch = options.testFlag(Data::SearchOption::SingleResult);
    std::vector<TopoShape> res;
    if (subshape.isNull() || this->isNull()) {
        return res;
    }
    double tol2 = tol * tol;
    int index = 0;
    TopAbs_ShapeEnum shapeType = subshape.shapeType();

    // This is an intentionally recursive method, which will exit after looking through all
    // ancestors.
    auto searchCompositeShape = [&](TopAbs_ShapeEnum childType) {  // NOLINT (misc-no-recu2rsive)
        unsigned long count = subshape.countSubShapes(childType);
        if (!count) {
            return;
        }
        auto first = subshape.getSubTopoShape(childType, 1);
        for (const auto& child : findSubShapesWithSharedVertex(first, nullptr, options, tol, atol)) {
            for (int idx : findAncestors(child.getShape(), shapeType)) {
                auto shape = getSubTopoShape(shapeType, idx);
                if (shape.countSubShapes(childType) != count) {
                    continue;
                }
                bool found = true;
                for (unsigned long i = 2; i < count; ++i) {
                    if (shape
                            .findSubShapesWithSharedVertex(
                                subshape.getSubTopoShape(childType, i),
                                nullptr,
                                options,
                                tol,
                                atol
                            )
                            .empty()) {
                        found = false;
                        break;
                    }
                }
                if (found) {
                    res.push_back(shape);
                    if (names) {
                        names->push_back(shapeName(shapeType) + std::to_string(idx));
                    }
                    if (singleSearch) {
                        return;
                    }
                }
            }
        }
    };

    switch (shapeType) {
        case TopAbs_WIRE:
            searchCompositeShape(TopAbs_EDGE);
            break;
        case TopAbs_SHELL:
            searchCompositeShape(TopAbs_FACE);
            break;
        case TopAbs_SOLID:
            searchCompositeShape(TopAbs_SHELL);
            break;
        case TopAbs_COMPSOLID:
            searchCompositeShape(TopAbs_SOLID);
            break;
        case TopAbs_COMPOUND:
            // special treatment of single sub-shape compound, that is, search
            // its extracting the compound
            if (countSubShapes(TopAbs_SHAPE) == 1) {
                return findSubShapesWithSharedVertex(
                    subshape.getSubTopoShape(TopAbs_SHAPE, 1),
                    names,
                    options,
                    tol,
                    atol
                );
            }
            else if (unsigned long count = countSubShapes(TopAbs_SHAPE)) {
                // For multi-sub-shape compound, only search for compound with the same
                // structure
                int idx = 0;
                for (const auto& compound : getSubTopoShapes(shapeType)) {
                    ++idx;
                    if (compound.countSubShapes(TopAbs_SHAPE) != count) {
                        continue;
                    }
                    int i = 0;
                    bool found = true;
                    for (const auto& s : compound.getSubTopoShapes(TopAbs_SHAPE)) {
                        ++i;
                        auto ss = subshape.getSubTopoShape(TopAbs_SHAPE, i);
                        if (ss.isNull() && s.isNull()) {
                            continue;
                        }
                        auto options2 = options;
                        options2.setFlag(Data::SearchOption::SingleResult);
                        if (
                            ss.isNull() || s.isNull() || ss.shapeType() != s.shapeType()
                            || ss.findSubShapesWithSharedVertex(s, nullptr, options2, tol, atol).empty()
                        ) {
                            found = false;
                            break;
                        }
                    }
                    if (found) {
                        if (names) {
                            names->push_back(shapeName(shapeType) + std::to_string(idx));
                        }
                        res.push_back(compound);
                        if (singleSearch) {
                            return res;
                        }
                    }
                }
            }
            break;
        case TopAbs_VERTEX:
            // Vertex search will do comparison with tolerance to account for
            // rounding error inccured through transformation.
            for (auto& shape : getSubShapes(TopAbs_VERTEX)) {
                ++index;
                if (BRep_Tool::Pnt(TopoDS::Vertex(shape))
                        .SquareDistance(BRep_Tool::Pnt(TopoDS::Vertex(subshape.getShape())))
                    <= tol2) {
                    if (names) {
                        names->push_back(std::string("Vertex") + std::to_string(index));
                    }
                    res.push_back(getSubTopoShape(TopAbs_VERTEX, index));
                    if (singleSearch) {
                        return res;
                    }
                }
            }
            break;
        case TopAbs_EDGE:
        case TopAbs_FACE: {
            std::unique_ptr<Geometry> geom;
            bool isLine = false;
            bool isPlane = false;

            std::vector<TopoDS_Shape> vertices;
            TopoShape wire(getHistoryAlgorithm());
            if (shapeType == TopAbs_FACE) {
                wire = subshape.splitWires();
                vertices = wire.getSubShapes(TopAbs_VERTEX);
            }
            else {
                vertices = subshape.getSubShapes(TopAbs_VERTEX);
            }

            if (vertices.empty() || checkGeometry) {
                geom = Geometry::fromShape(subshape.getShape(), true);
                if (!geom) {
                    return res;
                }
                if (shapeType == TopAbs_EDGE) {
                    isLine
                        = (geom->isDerivedFrom<GeomLine>() || geom->isDerivedFrom<GeomLineSegment>());
                }
                else {
                    isPlane = geom->isDerivedFrom<GeomPlane>();
                }
            }

            auto compareGeometry = [&](const TopoShape& s, bool strict) {
                std::unique_ptr<Geometry> g2(Geometry::fromShape(s.getShape(), true));
                if (!g2) {
                    return false;
                }
                if (isLine && !strict) {
                    // For lines, don't compare geometry, just check the
                    // vertices below instead, because the exact same edge
                    // may have different geometrical representation.
                    if (!g2->isDerivedFrom<GeomLine>() && !g2->isDerivedFrom<GeomLineSegment>()) {
                        return false;
                    }
                }
                else if (isPlane && !strict) {
                    // For planes, don't compare geometry either, so that
                    // we don't need to worry about orientation and so on.
                    // Just check the edges.
                    if (!g2->isDerivedFrom<GeomPlane>()) {
                        return false;
                    }
                }
                else if (!g2 || !g2->isSame(*geom, tol, atol)) {
                    return false;
                }
                return true;
            };

            if (vertices.empty()) {
                // Probably an infinite shape, so we have to search by geometry
                int idx = 0;
                for (auto& shape : getSubTopoShapes(shapeType)) {
                    ++idx;
                    if (!shape.countSubShapes(TopAbs_VERTEX) && compareGeometry(shape, true)) {
                        if (names) {
                            names->push_back(shapeName(shapeType) + std::to_string(idx));
                        }
                        res.push_back(shape);
                        if (singleSearch) {
                            return res;
                        }
                    }
                }
                break;
            }

            // The basic idea of shape search is about the same for both edge and face.
            // * Search the first vertex, which is done with tolerance.
            // * Find the ancestor shape of the found vertex
            // * Compare each vertex of the ancestor shape and the input shape
            // * Perform geometry comparison of the ancestor and input shape.
            //      * For face, perform addition geometry comparison of each edge.
            std::unordered_set<TopoShape, ShapeHasher, ShapeHasher> shapeSet;
            for (auto& vert :
                 findSubShapesWithSharedVertex(vertices[0], nullptr, options, tol, atol)) {
                for (auto idx : findAncestors(vert.getShape(), shapeType)) {
                    auto shape = getSubTopoShape(shapeType, idx);
                    if (!shapeSet.insert(shape).second) {
                        continue;
                    }
                    TopoShape otherWire(getHistoryAlgorithm());
                    std::vector<TopoDS_Shape> otherVertices;
                    if (shapeType == TopAbs_FACE) {
                        otherWire = shape.splitWires();
                        if (wire.countSubShapes(TopAbs_EDGE)
                            != otherWire.countSubShapes(TopAbs_EDGE)) {
                            continue;
                        }
                        otherVertices = otherWire.getSubShapes(TopAbs_VERTEX);
                    }
                    else {
                        otherVertices = shape.getSubShapes(TopAbs_VERTEX);
                    }
                    if (otherVertices.size() != vertices.size()) {
                        continue;
                    }
                    if (checkGeometry && !compareGeometry(shape, false)) {
                        continue;
                    }
                    unsigned ind = 0;
                    bool matched = true;
                    for (auto& vertex : vertices) {
                        bool found = false;
                        for (unsigned inner = 0; inner < otherVertices.size(); ++inner) {
                            auto& vertex1 = otherVertices[ind];
                            if (++ind == otherVertices.size()) {
                                ind = 0;
                            }
                            if (BRep_Tool::Pnt(TopoDS::Vertex(vertex))
                                    .SquareDistance(BRep_Tool::Pnt(TopoDS::Vertex(vertex1)))
                                <= tol2) {
                                found = true;
                                break;
                            }
                        }
                        if (!found) {
                            matched = false;
                            break;
                        }
                    }
                    if (!matched) {
                        continue;
                    }

                    if (shapeType == TopAbs_FACE && checkGeometry) {
                        // Is it really necessary to check geometries of each edge of a face?
                        // Right now we only do outer wire check
                        auto otherEdges = otherWire.getSubShapes(TopAbs_EDGE);
                        std::vector<std::unique_ptr<Geometry>> geos;
                        geos.resize(otherEdges.size());
                        bool matched2 = true;
                        unsigned i = 0;
                        auto edges = wire.getSubShapes(TopAbs_EDGE);
                        for (auto& edge : edges) {
                            std::unique_ptr<Geometry> geom2(Geometry::fromShape(edge, true));
                            if (!geom2) {
                                matched2 = false;
                                break;
                            }
                            bool isLine2 = false;
                            gp_Pnt pt1, pt2;
                            if (geom2->isDerivedFrom<GeomLine>()
                                || geom2->isDerivedFrom<GeomLineSegment>()) {
                                pt1 = BRep_Tool::Pnt(TopExp::FirstVertex(TopoDS::Edge(edge)));
                                pt2 = BRep_Tool::Pnt(TopExp::LastVertex(TopoDS::Edge(edge)));
                                isLine2 = true;
                            }
                            // We will tolerate on edge reordering
                            bool found = false;
                            for (unsigned j = 0; j < otherEdges.size(); j++) {
                                auto& e1 = otherEdges[i];
                                auto& g1 = geos[i];
                                if (++i >= otherEdges.size()) {
                                    i = 0;
                                }
                                if (!g1) {
                                    g1 = Geometry::fromShape(e1, true);
                                    if (!g1) {
                                        break;
                                    }
                                }
                                if (isLine2) {
                                    if (g1->isDerivedFrom<GeomLine>()
                                        || g1->isDerivedFrom<GeomLineSegment>()) {
                                        auto p1 = BRep_Tool::Pnt(TopExp::FirstVertex(TopoDS::Edge(e1)));
                                        auto p2 = BRep_Tool::Pnt(TopExp::LastVertex(TopoDS::Edge(e1)));
                                        if ((p1.SquareDistance(pt1) <= tol2
                                             && p2.SquareDistance(pt2) <= tol2)
                                            || (p1.SquareDistance(pt2) <= tol2
                                                && p2.SquareDistance(pt1) <= tol2)) {
                                            found = true;
                                            break;
                                        }
                                    }
                                    continue;
                                }

                                if (g1->isSame(*geom2, tol, atol)) {
                                    found = true;
                                    break;
                                }
                            }
                            if (!found) {
                                matched2 = false;
                                break;
                            }
                        }
                        if (!matched2) {
                            continue;
                        }
                    }
                    if (names) {
                        names->push_back(shapeName(shapeType) + std::to_string(idx));
                    }
                    res.push_back(shape);
                }
            }
            break;
        }
        default:
            break;
    }
    return res;
}

int TopoShape::findAncestor(const TopoDS_Shape& subshape, TopAbs_ShapeEnum type) const
{
    initCache();
    return _cache->findShape(_Shape, _cache->findAncestor(_Shape, subshape, type));
}

TopoDS_Shape TopoShape::findAncestorShape(const TopoDS_Shape& subshape, TopAbs_ShapeEnum type) const
{
    initCache();
    return _cache->findAncestor(_Shape, subshape, type);
}

std::vector<int> TopoShape::findAncestors(const TopoDS_Shape& subshape, TopAbs_ShapeEnum type) const
{
    const auto& shapes = findAncestorsShapes(subshape, type);
    std::vector<int> ret;
    ret.reserve(shapes.size());
    for (const auto& shape : shapes) {
        ret.push_back(findShape(shape));
    }
    return ret;
}

std::vector<TopoDS_Shape> TopoShape::findAncestorsShapes(
    const TopoDS_Shape& subshape,
    TopAbs_ShapeEnum type
) const
{
    initCache();
    std::vector<TopoDS_Shape> shapes;
    _cache->findAncestor(_Shape, subshape, type, &shapes);
    return shapes;
}

// The following lines should be used for now to replace the original macros (in the future we can
// refactor to use std::source_location and eliminate the use of the macros entirely).
//     FC_THROWM(NullShapeException, "Null shape");
//     FC_THROWM(NullShapeException, "Null input shape");
//     FC_WARN("Null input shape");  // NOLINT
//
// The original macros:
// #define HANDLE_NULL_SHAPE _HANDLE_NULL_SHAPE("Null shape",true)
// #define HANDLE_NULL_INPUT _HANDLE_NULL_SHAPE("Null input shape",true)
// #define WARN_NULL_INPUT _HANDLE_NULL_SHAPE("Null input shape",false)

bool TopoShape::hasPendingElementMap() const
{
    return !elementMap(false) && this->_cache
        && (this->_parentCache || this->_cache->cachedElementMap);
}

bool TopoShape::canMapElement(const TopoShape& other) const
{
    if (isNull() || other.isNull() || this == &other || other.Tag == -1 || Tag == -1) {
        return false;
    }
    if ((other.Tag == 0) && !other.elementMap(false) && !other.hasPendingElementMap()) {
        return false;
    }
    initCache();
    other.initCache();
    _cache->relations.clear();
    return true;
}

namespace
{
size_t checkSubshapeCount(
    const TopoShape& topoShape1,
    const TopoShape& topoShape2,
    TopAbs_ShapeEnum elementType
)
{
    auto count = topoShape1.countSubShapes(elementType);
    auto other = topoShape2.countSubShapes(elementType);
    if (count != other) {
        FC_WARN("sub shape mismatch");  // NOLINT
        if (count > other) {
            count = other;
        }
    }
    return count;
}

}  // namespace

void TopoShape::setupChild(
    Data::ElementMap::MappedChildElements& child,
    TopAbs_ShapeEnum elementType,
    const TopoShape& topoShape,
    size_t shapeCount,
    const char* op
)
{
    child.indexedName = Data::IndexedName::fromConst(TopoShape::shapeName(elementType).c_str(), 1);
    child.offset = 0;
    child.count = static_cast<int>(shapeCount);
    child.elementMap = topoShape.elementMap();
    if (this->Tag != topoShape.Tag) {
        child.tag = topoShape.Tag;
    }
    else {
        child.tag = 0;
    }
    if (op) {
        child.postfix = op;
    }
}

void TopoShape::copyElementMap(const TopoShape& topoShape, const char* op)
{
    if (topoShape.isNull() || isNull()) {
        return;
    }
    std::vector<Data::ElementMap::MappedChildElements> children;
    std::array<TopAbs_ShapeEnum, 3> elementTypes = {TopAbs_VERTEX, TopAbs_EDGE, TopAbs_FACE};
    for (const auto elementType : elementTypes) {
        auto count = checkSubshapeCount(*this, topoShape, elementType);
        if (count == 0) {
            continue;
        }
        children.emplace_back();
        auto& child = children.back();
        setupChild(child, elementType, topoShape, count, op);
    }
    resetElementMap();
    inheritInternNames(*this, topoShape);
    if (!Hasher) {
        Hasher = topoShape.Hasher;
    }
    setMappedChildElements(children);
}

namespace
{
/// appendElementSection() with the section's mapper flags given
void appendSection(
    TopoShape& shape,
    long tag,
    const char* op,
    const std::string& index,
    const std::vector<std::string>& flags
)
{
    if (shape.getHistoryAlgorithm() != App::HistoryAlgorithm::V2 || shape.isNull()
        || !shape.hasElementMap()) {
        return;
    }
    const std::vector<Data::MappedName> noNames;
    std::vector<std::tuple<Data::IndexedName, Data::MappedName, Data::ElementIDRefs>> names;
    std::vector<std::pair<Data::IndexedName, Data::MappedName>> aliases;
    for (const auto type : {TopAbs_VERTEX, TopAbs_EDGE, TopAbs_FACE}) {
        const auto& typeName = TopoShape::shapeName(type);
        const std::string section = Data::NAME_SECTION_DELIMINATOR
            + Data::MappedName::makeEncodedSection(
                {},
                noNames,
                std::to_string(tag),
                op,
                index,
                typeName[0],
                std::string("0"),
                flags,
                noNames
            );
        const auto count = static_cast<int>(shape.countSubShapes(type));
        for (int i = 1; i <= count; ++i) {
            auto element = Data::IndexedName::fromConst(typeName.c_str(), i);
            // In the element's order, so its first name stays first
            for (auto& [name, sids] : shape.getElementMappedNames(element)) {
                Data::MappedName newName(name);
                newName.append(section.c_str());
                names.emplace_back(element, newName, sids);
            }
            for (Data::MappedName& alias : shape.getElementAliases(element)) {
                alias.append(section.c_str());
                aliases.emplace_back(element, alias);
            }
        }
    }
    // A new map: the old one may be shared, e.g. with the shape this one is a copy of
    shape.resetElementMap(std::make_shared<Data::ElementMap>());
    for (const auto& [element, name, sids] : names) {
        shape.setElementName(element, name, shape.Tag, &sids);
    }
    for (const auto& [element, alias] : aliases) {
        shape.addElementAlias(element, alias);
    }
}
}  // namespace

TopoShape& TopoShape::appendElementSection(long tag, const char* op, const std::string& index)
{
    appendSection(*this, tag, op, index, {Data::MAPPER_FLAG_MODIFIED});
    return *this;
}


// TODO: Refactor mapSubElementTypeForShape to reduce complexity
void TopoShape::mapSubElementTypeForShape(
    const TopoShape& other,
    TopAbs_ShapeEnum type,
    const char* op,
    int count,
    bool forward,
    bool& warned
)
{
    const App::HistoryAlgorithm& historyVersion = getHistoryAlgorithm();
    auto& shapeMap = _cache->getAncestry(type);
    auto& otherMap = other._cache->getAncestry(type);
    const char* shapeType = shapeName(type).c_str();

    // 1-indexed for readability (e.g. there is no "Edge0", we started at "Edge1", etc.)
    for (int outerCounter = 1; outerCounter <= count; ++outerCounter) {
        int innerCounter {0};
        int index {0};
        if (forward) {
            innerCounter = outerCounter;
            index = shapeMap.find(_Shape, otherMap.find(other._Shape, outerCounter));
            if (index == 0) {
                continue;
            }
        }
        else {
            index = outerCounter;
            innerCounter = otherMap.find(other._Shape, shapeMap.find(_Shape, outerCounter));
            if (innerCounter == 0) {
                continue;
            }
        }
        Data::IndexedName element = Data::IndexedName::fromConst(shapeType, index);
        std::vector<std::pair<Data::MappedName, Data::ElementIDRefs>> mappedNames
            = other.getElementMappedNames(element);  // don't get unmapped.

        if (mappedNames.empty()) {
            if (historyVersion == App::HistoryAlgorithm::V1) {
                mappedNames.push_back({Data::MappedName(element), {}});
            }
            else if (historyVersion == App::HistoryAlgorithm::V2) {
                mappedNames.push_back(
                    {Data::MappedName::makeUnmappedName(
                         {element.toString()},
                         other.Tag,
                         op,
                         (*element.getType())
                     ),
                     {}}
                );
            }
        }

        for (auto& mappedName : mappedNames) {
            auto& name = mappedName.first;
            auto& sids = mappedName.second;
            if (!sids.empty()) {
                if (!Hasher) {
                    Hasher = sids[0].getHasher();
                }
                else if (!sids[0].isFromSameHasher(Hasher)) {
                    if (!warned) {
                        warned = true;
                        FC_LOG("hasher mismatch: dropping the string IDs of names from another "
                               "string table");  // NOLINT
                    }
                    sids.clear();
                }
            }
            char elementType {shapeName(type)[0]};

            std::ostringstream ss;
            ensureElementMap()->encodeElementName(elementType, name, ss, &sids, Tag, op, other.Tag);
            elementMap()->setElementName(element, name, Tag, &sids);
        }
    }
}

void TopoShape::mapSubElementForShape(const TopoShape& other, const char* op)
{
    inheritInternNames(*this, other);
    bool warned = false;
    static const std::array<TopAbs_ShapeEnum, 3> types = {TopAbs_VERTEX, TopAbs_EDGE, TopAbs_FACE};

    for (auto type : types) {
        auto& shapeMap = _cache->getAncestry(type);
        auto& otherMap = other._cache->getAncestry(type);
        if ((shapeMap.empty()) || (otherMap.empty())) {
            continue;
        }

        bool forward {false};
        int count {0};
        if (otherMap.count() <= shapeMap.count()) {
            forward = true;
            count = otherMap.count();
        }
        else {
            forward = false;
            count = shapeMap.count();
        }
        mapSubElementTypeForShape(other, type, op, count, forward, warned);
    }
}

void TopoShape::mapSubElement(
    const TopoShape& other,
    const char* op,
    bool forceHasher,
    IncludedNameMap* nameMap
)
{
    if (!canMapElement(other)) {
        return;
    }
    inheritInternNames(*this, other);

    if (!getElementMapSize(false) && this->_Shape.IsPartner(other._Shape)) {
        if (!this->Hasher) {
            this->Hasher = other.Hasher;
        }
        copyElementMap(other, op);
        return;
    }

    bool warned = false;
    static const std::array<TopAbs_ShapeEnum, 3> types = {TopAbs_VERTEX, TopAbs_EDGE, TopAbs_FACE};
    const App::HistoryAlgorithm& historyVersion = getHistoryAlgorithm();
    size_t shapeHash = std::hash<TopoDS_Shape> {}(getShape());

    auto checkHasher = [this](const TopoShape& other) {
        if (Hasher) {
            if (other.Hasher != Hasher) {
                // The input has another string table (hasher) than this shape, e.g. another
                // document's, or none. The user can't act on it, so it goes only to the log
                // (ops#151, upstream issue 24567). Retagging the input to this hasher instead of
                // switching would keep this shape's names valid: ops#201.
                if (!getElementMapSize(false)) {
                    FC_LOG("hasher mismatch: the shape takes the string table of its input");
                }
                else {
                    // FC_THROWM(Base::RuntimeError, "hasher mismatch");
                    FC_LOG(
                        "hasher mismatch: the shape takes the string table of its input while "
                        "it already has element names"
                    );
                }
                Hasher = other.Hasher;
            }
        }
        else {
            Hasher = other.Hasher;
        }
    };

    TopoDS_Shape mappedShape;

    for (auto type : types) {
        auto& shapeMap = _cache->getAncestry(type);
        auto& otherMap = other._cache->getAncestry(type);
        if (!shapeMap.count() || !otherMap.count()) {
            continue;
        }
        if (!forceHasher && other.Hasher) {
            forceHasher = true;
            checkHasher(other);
        }
        const char* shapetype = shapeName(type).c_str();
        std::ostringstream ss;

        bool forward;
        int count;
        if (otherMap.count() <= shapeMap.count()) {
            forward = true;
            count = otherMap.count();
        }
        else {
            forward = false;
            count = shapeMap.count();
        }
        for (int k = 1; k <= count; ++k) {
            int i, idx;
            if (forward) {
                mappedShape = otherMap.find(other._Shape, k);
                i = k;
                idx = shapeMap.find(_Shape, mappedShape);
                if (!idx) {
                    continue;
                }
            }
            else {
                mappedShape = shapeMap.find(_Shape, k);
                idx = k;
                i = otherMap.find(other._Shape, mappedShape);
                if (!i) {
                    continue;
                }
            }
            Data::IndexedName element = Data::IndexedName::fromConst(shapetype, idx);
            Data::IndexedName otherElement = Data::IndexedName::fromConst(shapetype, i);
            std::vector<std::pair<Data::MappedName, Data::ElementIDRefs>> mappedNames
                = other.getElementMappedNames(otherElement);  // don't get unmapped.

            if (mappedNames.empty()) {
                if (historyVersion == App::HistoryAlgorithm::V1) {
                    mappedNames.push_back({Data::MappedName(otherElement), {}});
                }
                else if (historyVersion == App::HistoryAlgorithm::V2) {
                    mappedNames.push_back(
                        {Data::MappedName::makeUnmappedName(
                             {otherElement.toString()},
                             other.Tag,
                             op,
                             element.getType()[0]
                         ),
                         {}}
                    );
                }
            }

            if (historyVersion == App::HistoryAlgorithm::V2) {
                // Before the name map records the first one (the seed of a V2 builder)
                toMapForm(mappedNames, other, *this);
            }

            if (historyVersion == App::HistoryAlgorithm::V2) {
                // The element as it was: its second names stay with it (ops#1506)
                for (const Data::MappedName& alias : other.getElementAliases(otherElement)) {
                    addElementAlias(element, alias);
                }
            }

            if (mappedNames.size()) {
                for (auto& v : mappedNames) {
                    auto& name = v.first;
                    auto& sids = v.second;
                    if (sids.size()) {
                        if (!Hasher) {
                            Hasher = sids[0].getHasher();
                        }
                        else if (!sids[0].isFromSameHasher(Hasher)) {
                            if (!warned) {
                                warned = true;
                                FC_LOG("hasher mismatch: dropping the string IDs of names from "
                                       "another string table");
                            }
                            sids.clear();
                        }
                    }
                    ss.str("");

                    if (historyVersion == App::HistoryAlgorithm::V1) {
                        ensureElementMap()
                            ->encodeElementName(shapetype[0], name, ss, &sids, Tag, op, other.Tag);
                    }
                    ensureElementMap()->setElementName(element, name, Tag, &sids);
                }

                if (nameMap) {
                    (*nameMap)[mappedShape] = {shapeHash, mappedNames.front().first};
                }
            }
        }
    }
}

void TopoShape::mapSubElementsTo(
    std::vector<TopoShape>& shapes,
    const char* op,
    IncludedNameMap* nameMap
) const
{
    for (auto& shape : shapes) {
        shape.mapSubElement(*this, op, false, nameMap);
    }
}

std::vector<Data::ElementMap::MappedChildElements> TopoShape::createChildMap(
    size_t count,
    const std::vector<TopoShape>& shapes,
    const char* op
)
{
    std::vector<Data::ElementMap::MappedChildElements> children;
    children.reserve(count * (size_t)3);
    std::array<TopAbs_ShapeEnum, 3> types = {TopAbs_VERTEX, TopAbs_EDGE, TopAbs_FACE};
    for (const auto topAbsType : types) {
        size_t offset = 0;
        for (auto& topoShape : shapes) {
            if (topoShape.isNull()) {
                continue;
            }
            auto subShapeCount = topoShape.countSubShapes(topAbsType);
            if (subShapeCount == 0) {
                continue;
            }
            children.emplace_back();
            auto& child = children.back();
            child.indexedName
                = Data::IndexedName::fromConst(TopoShape::shapeName(topAbsType).c_str(), 1);
            child.offset = static_cast<int>(offset);
            offset += subShapeCount;
            child.count = static_cast<int>(subShapeCount);
            child.elementMap = topoShape.elementMap();
            child.tag = topoShape.Tag;
            if (op) {
                child.postfix = op;
            }
        }
    }
    return children;
}

namespace
{
// ops#45: child ranges give each child of a compound the next countSubShapes(type) indexes. When a
// child shares a sub-shape with an earlier one, TopExp skips it in the compound, so the later
// indexes are off (e.g. a group of a box and a link to one of its faces). The counts add up
// exactly when nothing is shared. Otherwise the ranges still fit if every index they reach holds
// the child's own element; a range that runs past the end (a child wholly shared with earlier
// ones) only names nothing there.
bool childRangesFit(const TopoShape& compound, const std::vector<TopoShape>& children)
{
    for (auto type : {TopAbs_VERTEX, TopAbs_EDGE, TopAbs_FACE}) {
        const int total = compound.countSubShapes(type);
        int sum = 0;
        for (const auto& child : children) {
            if (!child.isNull()) {
                sum += child.countSubShapes(type);
            }
        }
        if (sum == total) {
            continue;
        }
        int offset = 0;
        for (const auto& child : children) {
            if (child.isNull()) {
                continue;
            }
            const int count = child.countSubShapes(type);
            for (int index = 1; index <= count && offset + index <= total; ++index) {
                if (!compound.getSubShape(type, offset + index, true)
                         .IsSame(child.getSubShape(type, index, true))) {
                    return false;
                }
            }
            offset += count;
        }
    }
    return true;
}
}  // namespace

void TopoShape::mapCompoundSubElements(const std::vector<TopoShape>& shapes, const char* op)
{
    int count = 0;
    for (auto& topoShape : shapes) {
        if (topoShape.isNull()) {
            continue;
        }
        ++count;
        auto subshape = getSubShape(TopAbs_SHAPE, count, /*silent = */ true);
        if (!subshape.IsPartner(topoShape._Shape)) {
            return;  // Not a partner shape, don't do any mapping at all
        }
    }
    if (!childRangesFit(*this, shapes)) {
        mapSubElement(shapes, op);  // maps each child by shape
        return;
    }
    auto children {createChildMap(count, shapes, op)};
    inheritInternNames(*this, shapes);
    setMappedChildElements(children);
}

void TopoShape::mapSubElement(const std::vector<TopoShape>& shapes, const char* op, IncludedNameMap* nameMap)
{
    if (shapes.empty()) {
        return;
    }
    inheritInternNames(*this, shapes);

    if (shapeType(true) == TopAbs_COMPOUND) {
        int count = 0;
        for (auto& s : shapes) {
            if (s.isNull()) {
                continue;
            }
            if (!getSubShape(TopAbs_SHAPE, ++count, true).IsPartner(s._Shape)) {
                count = 0;
                break;
            }
        }
        if (count && !childRangesFit(*this, shapes)) {
            count = 0;  // the children share sub-shapes: map each one by shape below
        }
        if (count) {
            std::vector<Data::ElementMap::MappedChildElements> children;
            children.reserve(count * 3);
            TopAbs_ShapeEnum types[] = {TopAbs_VERTEX, TopAbs_EDGE, TopAbs_FACE};
            for (unsigned i = 0; i < sizeof(types) / sizeof(types[0]); ++i) {
                int offset = 0;
                for (auto& s : shapes) {
                    if (s.isNull()) {
                        continue;
                    }
                    int count = s.countSubShapes(types[i]);
                    if (!count) {
                        continue;
                    }
                    children.emplace_back();
                    auto& child = children.back();
                    child.indexedName = Data::IndexedName::fromConst(shapeName(types[i]).c_str(), 1);
                    child.offset = offset;
                    offset += count;
                    child.count = count;
                    child.elementMap = s.elementMap();
                    child.tag = s.Tag;
                    if (op) {
                        child.postfix = op;
                    }
                }
            }
            setMappedChildElements(children);
            return;
        }
    }

    for (auto& shape : shapes) {
        mapSubElement(shape, op, false, nameMap);
    }
}

std::vector<TopoDS_Shape> TopoShape::getSubShapes(TopAbs_ShapeEnum type, TopAbs_ShapeEnum avoid) const
{
    std::vector<TopoDS_Shape> ret;
    if (isNull()) {
        return ret;
    }
    if (avoid != TopAbs_SHAPE) {
        for (TopExp_Explorer exp(getShape(), type, avoid); exp.More(); exp.Next()) {
            ret.push_back(exp.Current());
        }
        return ret;
    }
    initCache();
    auto& ancestry = _cache->getAncestry(type);
    int count = ancestry.count();
    ret.reserve(count);
    for (int i = 1; i <= count; ++i) {
        ret.push_back(ancestry.find(_Shape, i));
    }
    return ret;
}

std::vector<TopoShape> TopoShape::getSubTopoShapes(TopAbs_ShapeEnum type, TopAbs_ShapeEnum avoid) const
{
    if (isNull()) {
        return std::vector<TopoShape>();
    }
    initCache();

    auto res = _cache->getAncestry(type).getTopoShapes(*this);
    if (avoid != TopAbs_SHAPE && hasSubShape(avoid)) {
        for (auto it = res.begin(); it != res.end();) {
            if (_cache->findAncestor(_Shape, it->getShape(), avoid).IsNull()) {
                ++it;
            }
            else {
                it = res.erase(it);
            }
        }
    }
    return res;
}

std::vector<TopoShape> TopoShape::getOrderedEdges(MapElement mapElement) const
{
    if (isNull()) {
        return std::vector<TopoShape>();
    }

    std::vector<TopoShape> shapes;
    if (shapeType() == TopAbs_WIRE) {
        BRepTools_WireExplorer xp(TopoDS::Wire(getShape()));
        while (xp.More()) {
            shapes.push_back(TopoShape(getHistoryAlgorithm(), xp.Current()));
            xp.Next();
        }
    }
    else {
        //        INIT_SHAPE_CACHE();
        initCache();
        for (const auto& w : getSubShapes(TopAbs_WIRE)) {
            BRepTools_WireExplorer xp(TopoDS::Wire(w));
            while (xp.More()) {
                shapes.push_back(TopoShape(getHistoryAlgorithm(), xp.Current()));
                xp.Next();
            }
        }
    }
    if (mapElement == MapElement::map) {
        mapSubElementsTo(shapes);
    }
    return shapes;
}

std::vector<TopoShape> TopoShape::getOrderedVertexes(MapElement mapElement) const
{
    if (isNull()) {
        return std::vector<TopoShape>();
    }

    std::vector<TopoShape> shapes;

    auto collect = [&](const TopoDS_Shape& s) {
        auto wire = TopoDS::Wire(s);
        BRepTools_WireExplorer xp(wire);
        while (xp.More()) {
            shapes.push_back(TopoShape(getHistoryAlgorithm(), xp.CurrentVertex()));
            xp.Next();
        }
        // special treatment for open wires
        TopoDS_Vertex Vfirst, Vlast;
        TopExp::Vertices(wire, Vfirst, Vlast);
        if (!Vfirst.IsNull() && !Vlast.IsNull()) {
            if (!Vfirst.IsSame(Vlast)) {
                shapes.push_back(TopoShape(getHistoryAlgorithm(), Vlast));
            }
        }
    };

    if (shapeType() == TopAbs_WIRE) {
        collect(getShape());
    }
    else {
        //        INIT_SHAPE_CACHE();
        initCache();
        for (const auto& s : getSubShapes(TopAbs_WIRE)) {
            collect(s);
        }
    }
    if (mapElement == MapElement::map) {
        mapSubElementsTo(shapes);
    }
    return shapes;
}

struct ShapeInfo
{
    const TopoDS_Shape& shape;
    TopoShapeCache::Ancestry& cache;
    TopAbs_ShapeEnum type;
    const char* shapetype;

    ShapeInfo(const TopoDS_Shape& shape, TopAbs_ShapeEnum type, TopoShapeCache::Ancestry& cache)
        : shape(shape)
        , cache(cache)
        , type(type)
        , shapetype(TopoShape::shapeName(type).c_str())
    {}

    [[nodiscard]] int count() const
    {
        return cache.count();
    }

    TopoDS_Shape find(int index)
    {
        return cache.find(shape, index);
    }

    int find(const TopoDS_Shape& subshape)
    {
        return cache.find(shape, subshape);
    }
};

////////////////////////////////////////
// makESHAPE -> makeShapeWithElementMap
///////////////////////////////////////

namespace
{
// The order of the members of a fallback list (UPP, LOW, PRJ) that share their names and are
// told apart only by an index (ops#378). The result's indexes follow the order in which OCCT
// stores sub-shapes, which can differ between platforms and OCCT versions (a round hole's four
// bend arcs in a Pipe: Windows and macOS store them in opposite orders). Instead, an UPP member's
// place is read in the parameterization of its reference, the first element in the list's name
// order that isn't a plane: a rigid motion of the inputs, a dimension edit or a tilt through an
// axis-aligned position moves the members and the reference together, so the order holds. The
// shape's own coordinates come last, and are all that LOW and PRJ members have (no reference).

/// One component of an element's order key: a value, and the period that wraps it (0: none).
struct OrderValue
{
    double value = 0;
    double period = 0;
};
/// The components of a key in order of precedence; every member of a list has the same number.
using OrderValues = std::vector<OrderValue>;

/// An element's point (its centre of mass; a vertex: its point; a degenerate edge: its vertex)
/// and its length or area, `mass`.
gp_Pnt elementPoint(const TopoDS_Shape& element, double& mass)
{
    mass = 0;
    if (element.ShapeType() == TopAbs_VERTEX) {
        return BRep_Tool::Pnt(TopoDS::Vertex(element));
    }
    if (element.ShapeType() == TopAbs_EDGE && BRep_Tool::Degenerated(TopoDS::Edge(element))) {
        const TopoDS_Vertex vertex = TopExp::FirstVertex(TopoDS::Edge(element));
        return vertex.IsNull() ? gp_Pnt() : BRep_Tool::Pnt(vertex);
    }
    GProp_GProps props;
    if (TopExp_Explorer(element, TopAbs_FACE).More()) {
        BRepGProp::SurfaceProperties(element, props);
    }
    else {
        BRepGProp::LinearProperties(element, props);
    }
    mass = props.Mass();
    return props.CentreOfMass();
}

/// The parameters of `element` on `face`, of which it is a sub-shape: an edge, at the midpoint of
/// its pcurve; a vertex, the smallest (`u` first) over the pcurves of the face's edges that end
/// there. An edge closed on the face (a seam) has two pcurves, and `CurveOnSurface` picks one by
/// the edge's orientation, which follows the storage order: the seam takes the smaller of the
/// two, as a vertex on it does. Not finite when no pcurve is found.
gp_Pnt2d parametersOnFace(const TopoDS_Face& face, const TopoDS_Shape& element)
{
    const double none = std::numeric_limits<double>::quiet_NaN();
    bool found = false;
    gp_Pnt2d smallest(none, none);
    auto consider = [&](const gp_Pnt2d& candidate) {
        if (!found || candidate.X() < smallest.X()
            || (candidate.X() == smallest.X() && candidate.Y() < smallest.Y())) {
            smallest = candidate;
            found = true;
        }
    };
    auto onPcurve = [&](const TopoDS_Edge& edge, auto parameterOf) {
        double first = 0;
        double last = 0;
        Handle(Geom2d_Curve) pcurve = BRep_Tool::CurveOnSurface(edge, face, first, last);
        if (!pcurve.IsNull()) {
            consider(pcurve->Value(parameterOf(first, last)));
        }
    };
    if (element.ShapeType() == TopAbs_EDGE) {
        const TopoDS_Edge edge = TopoDS::Edge(element);
        auto midpoint = [](double first, double last) {
            return (first + last) / 2;
        };
        onPcurve(edge, midpoint);
        if (BRep_Tool::IsClosed(edge, face)) {
            onPcurve(TopoDS::Edge(edge.Reversed()), midpoint);
        }
    }
    else if (element.ShapeType() == TopAbs_VERTEX) {
        // The explorer meets a seam once per orientation, so both of its pcurves count
        for (TopExp_Explorer edges(face, TopAbs_EDGE); edges.More(); edges.Next()) {
            const TopoDS_Edge edge = TopoDS::Edge(edges.Current());
            for (TopExp_Explorer vertexes(edge, TopAbs_VERTEX); vertexes.More(); vertexes.Next()) {
                if (vertexes.Current().IsSame(element)) {
                    const double parameter
                        = BRep_Tool::Parameter(TopoDS::Vertex(vertexes.Current()), edge);
                    onPcurve(edge, [parameter](double, double) { return parameter; });
                }
            }
        }
    }
    return smallest;
}

/// The parameter of `vertex` on `edge`; not finite when it doesn't bound the edge.
double parameterOnEdge(const TopoDS_Edge& edge, const TopoDS_Shape& vertex)
{
    for (TopExp_Explorer vertexes(edge, TopAbs_VERTEX); vertexes.More(); vertexes.Next()) {
        if (vertexes.Current().IsSame(vertex)) {
            return BRep_Tool::Parameter(TopoDS::Vertex(vertexes.Current()), edge);
        }
    }
    return std::numeric_limits<double>::quiet_NaN();
}

/// Where `vertex`, generated where `edge` crosses `face`, lies on the edge (ops#468): `in` where
/// the edge's curve, in the direction of its parameter, enters the face's side of the face (it
/// runs against the face's normal, the face's orientation counted), `out` where it leaves it;
/// empty where the vertex lies off the curve or the surface, or the curve runs along the face
/// there. A hole crossing an edge twice makes one of each, and an edit that moves the hole keeps
/// each crossing's side.
std::string crossingSide(
    const TopoDS_Shape& vertex,
    const TopoDS_Shape& edge,
    const TopoDS_Shape& face
)
{
    if (vertex.IsNull() || vertex.ShapeType() != TopAbs_VERTEX || edge.IsNull()
        || edge.ShapeType() != TopAbs_EDGE || face.IsNull() || face.ShapeType() != TopAbs_FACE) {
        return {};
    }
    const gp_Pnt point = BRep_Tool::Pnt(TopoDS::Vertex(vertex));
    const double tolerance = BRep_Tool::Tolerance(TopoDS::Vertex(vertex)) + Precision::Confusion();
    double first = 0;
    double last = 0;
    const Handle(Geom_Curve) curve = BRep_Tool::Curve(TopoDS::Edge(edge), first, last);
    const Handle(Geom_Surface) surface = BRep_Tool::Surface(TopoDS::Face(face));
    if (curve.IsNull() || surface.IsNull()) {
        return {};
    }
    GeomAPI_ProjectPointOnCurve onCurve(point, curve, first, last);
    if (onCurve.NbPoints() == 0
        || onCurve.LowerDistance() > tolerance + BRep_Tool::Tolerance(TopoDS::Edge(edge))) {
        return {};
    }
    GeomAPI_ProjectPointOnSurf onSurface(point, surface);
    if (onSurface.NbPoints() == 0
        || onSurface.LowerDistance() > tolerance + BRep_Tool::Tolerance(TopoDS::Face(face))) {
        return {};
    }
    gp_Pnt curvePoint;
    gp_Vec tangent;
    curve->D1(onCurve.LowerDistanceParameter(), curvePoint, tangent);
    double u = 0;
    double v = 0;
    onSurface.LowerDistanceParameters(u, v);
    GeomLProp_SLProps props(surface, u, v, 1, Precision::Confusion());
    if (tangent.Magnitude() < gp::Resolution() || !props.IsNormalDefined()) {
        return {};
    }
    gp_Dir normal = props.Normal();
    if (face.Orientation() == TopAbs_REVERSED) {
        normal.Reverse();
    }
    // Below this the curve runs along the face: no side to tell
    constexpr double alongTheFace = 1e-4;
    const double cosine = gp_Dir(tangent).Dot(normal);
    if (std::abs(cosine) < alongTheFace) {
        return {};
    }
    return cosine < 0 ? Data::ROLE_CROSSING_IN : Data::ROLE_CROSSING_OUT;
}

/// The mapper flag of a twin placed on a closed first-source edge (PLAN decision 206): its place
/// counts from the edge's seam, which an edit can turn past the twins with the geometry unchanged,
/// so the solver keeps a reference to it only where its element holds the old place unchanged
/// (`closedTwinFlag`, ElementSolver.cpp). Kept out of ElementNamingUtils.h, which rebuilds the tree.
constexpr const char* closedTwinFlag = "CLS";

/// A member's discriminating fields in its group (`naming-class-A.md` M2, I-A1 and I-A2): its
/// Index, its DuplicateCount, whether its name carries ORD, and whether it carries the closed
/// edge's flag (closedTwinFlag).
struct TwinPlace
{
    std::string index = "0";
    std::string duplicateCount = "0";
    bool ordered = false;
    bool closed = false;
};

/// The mapper flags a place adds after the stage's own: ORD, then the closed edge's flag.
void addPlaceFlags(const TwinPlace& place, std::vector<std::string>& flags)
{
    if (place.ordered) {
        flags.emplace_back(Data::MAPPER_FLAG_ORDERED);
    }
    if (place.closed) {
        flags.emplace_back(closedTwinFlag);
    }
}

/// The place `k` among `n` twins as DuplicateCount carries it, `<k>of<n>` (ops#468, the size
/// rule): the count is in every twin's name, so a change in how many there are renames them all
/// and never passes a name to another twin.
std::string placeAmong(std::size_t k, std::size_t n)
{
    return std::to_string(k) + "of" + std::to_string(n);
}

/// The places of `count` members told apart by nothing but their order (twinOrder's), in that
/// order: a lone member `0`, as before; twins Index `0` and `<k>of<n>`, with ORD if `ordered`, so
/// that the solver takes them for twins (counter siblings) and re-checks an exact hit that moved.
/// Twins in the maker's order (twinOrder's `makerOrder`, decision 158 Q1) go without ORD
/// (decision 173 (2)): that order follows the profile and the spine through a rigid motion, so a
/// moved exact hit on one of them is the same twin, as on `integration`. Twins placed on a closed
/// first-source edge (twinOrder's `closedSource`) carry the closed edge's flag too. `counted`
/// gives a lone member the count too (`0of1`): it is the one left of a group whose other members
/// Connected Names told apart, so its lone `0` would be the name of the group's member when it is
/// alone (a helix's turn 1 in one turn, the last turn in two: batch 4's T1, ops#640).
std::vector<TwinPlace> twinPlaces(
    std::size_t count,
    bool ordered = true,
    bool closed = false,
    bool counted = false
)
{
    std::vector<TwinPlace> places(count);
    if (count > 1 || (counted && count == 1)) {
        for (std::size_t k = 0; k < count; ++k) {
            places[k].duplicateCount = placeAmong(k, count);
            places[k].ordered = ordered;
            places[k].closed = closed;
        }
    }
    return places;
}

/// The places of vertexes generated where `edge` crosses `face` (the group's first source, and its
/// first face source; the face may be null), `vertexes` in their canonical order (twinOrder's)
/// (ops#468). Each is named by its side of the face (crossingSide), a role, in Index, lone ones
/// included, and with `<k>of<n>` among the vertexes on the same side when there are several. Where
/// a side can't be told for one of them, none has one (I-A6), and they take twinPlaces. Every
/// name told by a role carries ORD: the role flips when an edit reverses the edge's curve with
/// the geometry unchanged (a MultiFuse's inputs reordered), and the flag is what sends a moved
/// exact hit on it to the solver's twin check (the role-sibling clause, `naming-class-A.md` 4.1).
/// On a closed edge (`closed`, twinOrder's `closedSource`), the vertexes on one side with others
/// carry the closed edge's flag, as twins (PLAN decision 206).
std::vector<TwinPlace> crossingPlaces(
    const std::vector<TopoDS_Shape>& vertexes,
    const TopoDS_Shape& edge,
    const TopoDS_Shape& face,
    bool closed = false
)
{
    std::vector<std::string> sides;
    for (const auto& vertex : vertexes) {
        sides.push_back(crossingSide(vertex, edge, face));
        if (sides.back().empty()) {
            return twinPlaces(vertexes.size(), true, closed);
        }
    }
    std::map<std::string, std::size_t> onSide;
    for (const auto& side : sides) {
        ++onSide[side];
    }
    std::map<std::string, std::size_t> before;
    std::vector<TwinPlace> places;
    for (const auto& side : sides) {
        const std::size_t k = before[side]++;
        TwinPlace place;
        place.index = side;
        place.duplicateCount = onSide[side] > 1 ? placeAmong(k, onSide[side]) : "0";
        place.ordered = true;
        place.closed = closed && onSide[side] > 1;
        places.push_back(place);
    }
    return places;
}

/// The key of a member of a fallback list: its place on the list's `reference` (a face: its `u`
/// and `v`; an edge, for a vertex named from edges: its parameter; null: none), then its length
/// or area, then its point in `frame`, the frame of the shape being named. Members that the
/// reference doesn't tell apart are told apart by the last components; coincident members tie
/// and keep the result's order, which no name tells apart anyway.
OrderValues elementOrderValues(
    const TopoDS_Shape& element,
    const TopoDS_Shape& reference,
    const TopLoc_Location& frame
)
{
    OrderValues values;
    if (!reference.IsNull() && reference.ShapeType() == TopAbs_FACE) {
        const TopoDS_Face face = TopoDS::Face(reference);
        const gp_Pnt2d parameters = parametersOnFace(face, element);
        const BRepAdaptor_Surface surface(face, Standard_False);
        values.push_back({parameters.X(), surface.IsUPeriodic() ? surface.UPeriod() : 0});
        values.push_back({parameters.Y(), surface.IsVPeriodic() ? surface.VPeriod() : 0});
    }
    else if (!reference.IsNull() && reference.ShapeType() == TopAbs_EDGE) {
        values.push_back({parameterOnEdge(TopoDS::Edge(reference), element)});
    }
    double mass = 0;
    const gp_Pnt point = elementPoint(element, mass).Transformed(frame.Transformation());
    values.push_back({mass});
    values.push_back({point.X()});
    values.push_back({point.Y()});
    values.push_back({point.Z()});
    return values;
}

/// Each member's rank per component of its key: sorted by value, members closer than
/// `10 * Precision::Confusion()` to their neighbour share a rank (no grid, so a near-tie can't
/// straddle a cell boundary); a periodic component also chains the values at the end of its
/// period to those at its start. Members compare by their ranks, lexicographically. Values that
/// aren't finite (no pcurve, an unbounded element) share the last rank, after the wrap-around.
std::vector<std::vector<long>> rankByGaps(const std::vector<OrderValues>& keys)
{
    const double tolerance = 10 * Precision::Confusion();
    std::vector<std::vector<long>> ranks(keys.size());
    if (keys.empty()) {
        return ranks;
    }
    std::size_t components = keys.front().size();
    for (const auto& key : keys) {
        components = std::min(components, key.size());
    }
    std::vector<std::size_t> order;
    std::vector<long> rankOf(keys.size());
    for (std::size_t component = 0; component < components; ++component) {
        auto valueOf = [&](std::size_t member) {
            return keys[member][component].value;
        };
        // The finite values sorted; the others after them, in no order
        order.clear();
        for (std::size_t member = 0; member < keys.size(); ++member) {
            if (std::isfinite(valueOf(member))) {
                order.push_back(member);
            }
        }
        const std::size_t finite = order.size();
        std::stable_sort(order.begin(), order.end(), [&](std::size_t left, std::size_t right) {
            return valueOf(left) < valueOf(right);
        });
        long rank = 0;
        for (std::size_t k = 0; k < finite; ++k) {
            if (k > 0 && valueOf(order[k]) - valueOf(order[k - 1]) > tolerance) {
                ++rank;
            }
            rankOf[order[k]] = rank;
        }
        const double period = finite > 0 ? keys[order.front()][component].period : 0;
        if (period > 0 && rank > 0
            && valueOf(order.front()) + period - valueOf(order[finite - 1]) <= tolerance) {
            for (std::size_t member : order) {
                if (rankOf[member] == rank) {
                    rankOf[member] = 0;
                }
            }
        }
        for (std::size_t member = 0; member < keys.size(); ++member) {
            if (!std::isfinite(valueOf(member))) {
                rankOf[member] = finite > 0 ? rank + 1 : 0;
            }
        }
        for (std::size_t member = 0; member < keys.size(); ++member) {
            ranks[member].push_back(rankOf[member]);
        }
    }
    return ranks;
}

/// The members' order by their ranks (rankByGaps), compared lexicographically; ties keep the
/// order the members are given in.
std::vector<std::size_t> orderByRanks(const std::vector<std::vector<long>>& ranks)
{
    std::vector<std::size_t> order(ranks.size());
    std::iota(order.begin(), order.end(), 0);
    std::stable_sort(order.begin(), order.end(), [&ranks](std::size_t left, std::size_t right) {
        return ranks[left] < ranks[right];
    });
    return order;
}

/// Projections of many points onto one curve or surface (FreeCAD-CH, ops#895). GeomAPI's
/// one-point constructors build Extrema's grid of the geometry again for every point, which took
/// time in the square of the pieces where a split's many pieces lie on one long face (a helix's
/// 30 turns: 3.5 s of twinOrder). Initialized once, with the same bounds and tolerances as those
/// constructors (the curve's or the surface's own, or the range given; for a surface the
/// tolerance Precision::Confusion(): review pr895-r2, T-A), so the same answers.
class Projector
{
public:
    Projector(const Handle(Geom_Curve)& curve, double first, double last)
        : curve(curve)
    {
        if (!curve.IsNull()) {
            onCurve.Init(curve, first, last);
        }
    }
    explicit Projector(const Handle(Geom_Curve)& curve)
        : Projector(
              curve,
              curve.IsNull() ? 0.0 : curve->FirstParameter(),
              curve.IsNull() ? 0.0 : curve->LastParameter()
          )
    {}
    explicit Projector(const Handle(Geom_Surface)& surface)
        : surface(surface)
    {
        if (!surface.IsNull()) {
            double u1 = 0;
            double u2 = 0;
            double v1 = 0;
            double v2 = 0;
            surface->Bounds(u1, u2, v1, v2);
            onSurface.Init(surface, u1, u2, v1, v2, Precision::Confusion());
        }
    }
    bool onACurve() const
    {
        return !curve.IsNull();
    }
    /// The nearest point's distance, or -1 for none; its parameters in `u` (and `v`)
    double project(const gp_Pnt& point, double& u, double& v)
    {
        if (!curve.IsNull()) {
            onCurve.Perform(point);
            if (onCurve.NbPoints() == 0) {
                return -1.0;
            }
            u = onCurve.LowerDistanceParameter();
            return onCurve.LowerDistance();
        }
        if (!surface.IsNull()) {
            onSurface.Perform(point);
            if (onSurface.NbPoints() == 0) {
                return -1.0;
            }
            onSurface.LowerDistanceParameters(u, v);
            return onSurface.LowerDistance();
        }
        return -1.0;
    }

private:
    Handle(Geom_Curve) curve;
    Handle(Geom_Surface) surface;
    GeomAPI_ProjectPointOnCurve onCurve;
    GeomAPI_ProjectPointOnSurf onSurface;
};

/// True if `member` lies on the curve or surface of `source` (an edge or a face): points of the
/// member itself are on the source's geometry within their tolerances, at its ends as well as
/// inside it, so that a member that only crosses the source doesn't pass (a vertex: its point; an
/// edge: its ends and the middle of its range; a face: its vertexes and the middle of its (u, v)
/// bounds). A member of a higher dimension than the source (a face swept from an edge) never lies
/// on it.
bool liesOn(const TopoDS_Shape& member, const TopoDS_Shape& source, Projector* shared = nullptr)
{
    std::vector<std::pair<gp_Pnt, double>> points;  // with the member's tolerance there
    switch (member.ShapeType()) {
        case TopAbs_VERTEX:
            points.emplace_back(
                BRep_Tool::Pnt(TopoDS::Vertex(member)),
                BRep_Tool::Tolerance(TopoDS::Vertex(member))
            );
            break;
        case TopAbs_EDGE: {
            if (source.ShapeType() != TopAbs_EDGE && source.ShapeType() != TopAbs_FACE) {
                return false;
            }
            const BRepAdaptor_Curve curve(TopoDS::Edge(member));
            const double tolerance = BRep_Tool::Tolerance(TopoDS::Edge(member));
            for (double parameter :
                 {curve.FirstParameter(),
                  (curve.FirstParameter() + curve.LastParameter()) / 2,
                  curve.LastParameter()}) {
                points.emplace_back(curve.Value(parameter), tolerance);
            }
            break;
        }
        case TopAbs_FACE: {
            if (source.ShapeType() != TopAbs_FACE) {
                return false;
            }
            double uMin = 0;
            double uMax = 0;
            double vMin = 0;
            double vMax = 0;
            BRepTools::UVBounds(TopoDS::Face(member), uMin, uMax, vMin, vMax);
            const BRepAdaptor_Surface surface(TopoDS::Face(member));
            points.emplace_back(
                surface.Value((uMin + uMax) / 2, (vMin + vMax) / 2),
                BRep_Tool::Tolerance(TopoDS::Face(member))
            );
            for (TopExp_Explorer it(member, TopAbs_VERTEX); it.More(); it.Next()) {
                const TopoDS_Vertex& vertex = TopoDS::Vertex(it.Current());
                points.emplace_back(BRep_Tool::Pnt(vertex), BRep_Tool::Tolerance(vertex));
            }
            break;
        }
        default:
            return false;
    }
    Handle(Geom_Curve) curve;
    Handle(Geom_Surface) surface;
    double sourceTolerance = 0;
    if (source.ShapeType() == TopAbs_EDGE) {
        double first = 0;
        double last = 0;
        curve = BRep_Tool::Curve(TopoDS::Edge(source), first, last);
        sourceTolerance = BRep_Tool::Tolerance(TopoDS::Edge(source));
        if (curve.IsNull()) {
            return false;
        }
    }
    else {
        surface = BRep_Tool::Surface(TopoDS::Face(source));
        sourceTolerance = BRep_Tool::Tolerance(TopoDS::Face(source));
        if (surface.IsNull()) {
            return false;
        }
    }
    std::optional<Projector> own;
    if (!shared) {
        if (!curve.IsNull()) {
            own.emplace(curve);
        }
        else {
            own.emplace(surface);
        }
    }
    Projector& projector = shared ? *shared : *own;
    for (const auto& [point, memberTolerance] : points) {
        if (!std::isfinite(point.X()) || !std::isfinite(point.Y()) || !std::isfinite(point.Z())) {
            return false;
        }
        const double tolerance = 10 * Precision::Confusion() + memberTolerance + sourceTolerance;
        double u = 0;
        double v = 0;
        const double distance = projector.project(point, u, v);
        if (distance < 0 || distance > tolerance) {
            return false;
        }
    }
    return true;
}

/// The canonical order of the members of a group told apart by their place alone (I-A3,
/// `naming-class-A.md` M2 (c)), as indexes into `members`, which come in the maker's order: by
/// each member's parameter on the first of `sources` if that is an edge (the pave order along it,
/// made explicit), else by its (u, v) on the first face among `sources`, then by its length or
/// area and its point in `frame`, the frame of the shape being named. A member is placed on a
/// source by projecting its point (a vertex's; an edge's or a face's centre of mass) onto the
/// source's curve or surface: members are the result's elements, not the source's sub-shapes.
/// The maker's order is kept where a place on the source means nothing (decision 158 Q1): the
/// first source is a vertex (PipeShell's end edges, swept from the spine's end), or a member
/// doesn't lie on the source's curve or surface (a pipe's leg faces, swept from the profile
/// circle), as for members placed on a closed edge, its vertexes (NamingMap::build's exception)
/// and its pieces (decision 204): their parameter counts from the edge's seam, which an edit can
/// move past one of them, so they keep the maker's order, with ORD. Ordering such
/// members by their coordinates would rename them under a rigid motion; the maker's order is
/// the profile's and the spine's; `makerOrder`, if given, is set for these two cases. Ties keep
/// the order given. Elsewhere the twins' names carry ORD (twinPlaces), so the solver re-checks a
/// twin's exact hit that moved. `closedSource`, if given, is set for members on a closed edge:
/// their names carry the closed edge's flag too (PLAN decision 206).
std::vector<std::size_t> twinOrder(
    const std::vector<TopoDS_Shape>& members,
    const std::vector<TopoDS_Shape>& sources,
    const TopLoc_Location& frame,
    bool* makerOrder = nullptr,
    bool* closedSource = nullptr
)
{
    if (makerOrder) {
        *makerOrder = false;
    }
    if (closedSource) {
        *closedSource = false;
    }
    std::vector<std::size_t> given(members.size());
    std::iota(given.begin(), given.end(), 0);
    if (members.size() < 2) {
        return given;
    }
    if (!sources.empty() && !sources.front().IsNull()
        && sources.front().ShapeType() == TopAbs_VERTEX) {
        if (makerOrder) {
            *makerOrder = true;
        }
        return given;
    }
    TopoDS_Shape edge;
    TopoDS_Shape face;
    if (!sources.empty() && !sources.front().IsNull()
        && sources.front().ShapeType() == TopAbs_EDGE) {
        edge = sources.front();
    }
    else {
        for (const auto& source : sources) {
            if (!source.IsNull() && source.ShapeType() == TopAbs_FACE) {
                face = source;
                break;
            }
        }
    }
    const TopoDS_Shape& placedOn = edge.IsNull() ? face : edge;
    if (!placedOn.IsNull()) {
        // liesOn's projections, on the whole curve or surface of the source, made once
        std::optional<Projector> onSource;
        if (!edge.IsNull()) {
            double from = 0;
            double to = 0;
            if (const Handle(Geom_Curve) geometry = BRep_Tool::Curve(TopoDS::Edge(edge), from, to);
                !geometry.IsNull()) {
                onSource.emplace(geometry);
            }
        }
        else if (const Handle(Geom_Surface) geometry = BRep_Tool::Surface(TopoDS::Face(face));
                 !geometry.IsNull()) {
            onSource.emplace(geometry);
        }
        for (const auto& member : members) {
            if (!liesOn(member, placedOn, onSource ? &*onSource : nullptr)) {
                if (makerOrder) {
                    *makerOrder = true;
                }
                return given;
            }
        }
    }
    Handle(Geom_Curve) curve;
    double first = 0;
    double last = 0;
    if (!edge.IsNull()) {
        TopoDS_Vertex start;
        TopoDS_Vertex end;
        TopExp::Vertices(TopoDS::Edge(edge), start, end);
        // A closed edge's parameter counts from its seam, which an edit moves without moving the
        // members (a sketch's circle turned): its vertexes and its pieces keep the maker's order,
        // with ORD (PLAN decision 204; PR 390 round 2's groove across a pad's rim) and the
        // closed edge's flag (decision 206)
        if (!start.IsNull() && start.IsSame(end)) {
            if (closedSource) {
                *closedSource = true;
            }
            return given;
        }
        curve = BRep_Tool::Curve(TopoDS::Edge(edge), first, last);
    }
    Handle(Geom_Surface) surface;
    if (!face.IsNull()) {
        surface = BRep_Tool::Surface(TopoDS::Face(face));
    }
    const double none = std::numeric_limits<double>::quiet_NaN();
    std::vector<OrderValues> keys;
    keys.reserve(members.size());
    std::optional<Projector> projector;
    if (!curve.IsNull()) {
        projector.emplace(curve, first, last);
    }
    else if (!surface.IsNull()) {
        projector.emplace(surface);
    }
    for (const auto& member : members) {
        double mass = 0;
        const gp_Pnt point = elementPoint(member, mass);
        OrderValues values;
        if (!curve.IsNull()) {
            double u = none;
            double v = none;
            values.push_back(
                {projector->project(point, u, v) >= 0 ? u : none,
                 curve->IsPeriodic() ? curve->Period() : 0}
            );
        }
        else if (!surface.IsNull()) {
            double u = none;
            double v = none;
            if (projector->project(point, u, v) < 0) {
                u = none;
                v = none;
            }
            values.push_back({u, surface->IsUPeriodic() ? surface->UPeriod() : 0});
            values.push_back({v, surface->IsVPeriodic() ? surface->VPeriod() : 0});
        }
        const gp_Pnt inFrame = point.Transformed(frame.Transformation());
        values.push_back({mass});
        values.push_back({inFrame.X()});
        values.push_back({inFrame.Y()});
        values.push_back({inFrame.Z()});
        keys.push_back(std::move(values));
    }
    return orderByRanks(rankByGaps(keys));
}

/// True if the order of a fallback list's members is no key by I-A3, so that their names carry
/// ORD (`naming-class-A.md` M2 (b) (i) and (ii)): `keys` are the members' elementOrderValues on
/// `reference`, `ranks` their rankByGaps and `order` the members sorted by them. That is where two
/// members next to each other in the order are told apart (i) only by their points in the frame
/// (their places on the reference and their lengths or areas tie), by nothing at all, or on the
/// reference where one of them has no place on it (no pcurve), or (ii) by a periodic parameter of
/// a reference closed in that direction (a whole cylinder's or torus's face, a closed edge), where
/// a member's parameter can jump by the period with the members unmoved. An order told by a
/// parameter of an open reference, or by length or area, is rigid-motion invariant: the size in
/// the names is then the whole net.
bool fallbackOrderIsNoKey(
    const std::vector<OrderValues>& keys,
    const std::vector<std::vector<long>>& ranks,
    const std::vector<std::size_t>& order,
    const TopoDS_Shape& reference
)
{
    std::size_t onReference = 0;
    std::array<bool, 2> closed {false, false};
    if (!reference.IsNull() && reference.ShapeType() == TopAbs_FACE) {
        onReference = 2;
        double uMin = 0;
        double uMax = 0;
        double vMin = 0;
        double vMax = 0;
        BRepTools::UVBounds(TopoDS::Face(reference), uMin, uMax, vMin, vMax);
        const double tolerance = 10 * Precision::PConfusion();
        const BRepAdaptor_Surface surface(TopoDS::Face(reference), Standard_False);
        closed[0] = surface.IsUPeriodic() && uMax - uMin >= surface.UPeriod() - tolerance;
        closed[1] = surface.IsVPeriodic() && vMax - vMin >= surface.VPeriod() - tolerance;
    }
    else if (!reference.IsNull() && reference.ShapeType() == TopAbs_EDGE) {
        onReference = 1;
        TopoDS_Vertex start;
        TopoDS_Vertex end;
        TopExp::Vertices(TopoDS::Edge(reference), start, end);
        closed[0] = !start.IsNull() && start.IsSame(end);
    }
    for (std::size_t k = 1; k < order.size(); ++k) {
        const auto& left = ranks[order[k - 1]];
        const auto& right = ranks[order[k]];
        std::size_t component = 0;
        while (component < left.size() && left[component] == right[component]) {
            ++component;
        }
        if (component == left.size() || component > onReference) {
            return true;  // (i): a tie, or told apart by the frame's coordinates only
        }
        if (component < onReference) {
            const OrderValue& leftValue = keys[order[k - 1]][component];
            const OrderValue& rightValue = keys[order[k]][component];
            if (!std::isfinite(leftValue.value) || !std::isfinite(rightValue.value)) {
                return true;  // (i): a member with no place on the reference
            }
            if (leftValue.period > 0 && closed[component]) {
                return true;  // (ii)
            }
        }
    }
    return false;
}
}  // namespace

struct NameKey
{
    Data::MappedName name;
    long tag = 0;
    int shapetype = 0;

    NameKey() = default;
    explicit NameKey(Data::MappedName n)
        : name(std::move(n))
    {}
    NameKey(int type, Data::MappedName n)
        : name(std::move(n))
    {
        // Order the shape type from vertex < edge < face < other.  We'll rely
        // on this for sorting when we name the geometry element.
        switch (type) {
            case TopAbs_VERTEX:
                shapetype = 0;
                break;
            case TopAbs_EDGE:
                shapetype = 1;
                break;
            case TopAbs_FACE:
                shapetype = 2;
                break;
            default:
                shapetype = 3;
        }
    }
    bool operator<(const NameKey& other) const
    {
        if (shapetype < other.shapetype) {
            return true;
        }
        if (shapetype > other.shapetype) {
            return false;
        }
        if (tag < other.tag) {
            return true;
        }
        if (tag > other.tag) {
            return false;
        }
        return name < other.name;
    }
};

struct NameInfo
{
    int index {};
    Data::ElementIDRefs sids;
    const char* shapetype {};
};

struct DelayedModifiedEntry
{
    std::vector<std::pair<Data::MappedName, Data::ElementIDRefs>> incomingElementMappedNames;
    Data::IndexedName modifiedElementIndexedName;
    TopoDS_Shape modifiedElement;

    DelayedModifiedEntry(
        std::vector<std::pair<Data::MappedName, Data::ElementIDRefs>> newIncomingElementMappedNames,
        Data::IndexedName newModifiedElementIndexedName,
        TopoDS_Shape newModifiedElement
    )
        : incomingElementMappedNames(newIncomingElementMappedNames)
        , modifiedElementIndexedName(newModifiedElementIndexedName)
        , modifiedElement(newModifiedElement) {};
};

struct NamingMapValue
{
    NamingMapValue() = default;

    std::vector<std::pair<Data::MappedName, Data::ElementIDRefs>> incomingElementMappedNames;
    Data::IndexedName incomingElementIndexName;
    TopoDS_Shape incomingElementShape;
    TopoShape incomingParentShape;
    size_t incomingParentShapeHash;

    bool operator==(const NamingMapValue& other) const
    {
        return other.incomingElementShape.IsSame(incomingElementShape);
    }
};

struct NamingMapKey
{
    NamingMapKey(const TopoDS_Shape& theNewElementShape, const Data::IndexedName& theNewElementName)
        : newElementShape(theNewElementShape)
        , newElementName(theNewElementName) {};

    TopoDS_Shape newElementShape;
    Data::IndexedName newElementName;
};

/** The elements of a result, each with the source elements it was modified or generated from,
 * grouped by those sources.
 *
 * Names are written while iterating the groups, so their order is defined (ops#19, ops#378): the
 * members of a group by type (face, edge, vertex), then in the order they were first added, which
 * is their order in the modified or generated list of their first shared source, the maker's
 * history; the groups in the order of their first members. A member told apart from the others
 * only by its index then gets the same index whatever order OCCT stores the result's sub-shapes
 * in, and keeps it through the edits that leave the maker's lists alone (a rigid motion, a
 * dimension edit, a tilt). The groups' order decides no index (the Connected Name maps are
 * complete before any group is named, and the counters restart per group); it only orders the
 * duplicate counter ElementMap::setElementName gives when two elements get one mapped name. The
 * hash maps here only look up; their hashes are seeded under FREECAD_NAMING_HASH_SEED
 * (NamingHash.h), which must leave the names unchanged.
 */
class NamingMap
{
public:
    /// The members (result elements) of a group, and their shared sources.
    using Group = std::pair<std::vector<NamingMapKey>, std::vector<NamingMapValue>>;

    void add(
        const TopoDS_Shape& newShape,
        Data::IndexedName newShapeIndexName,
        Data::IndexedName mapShapeIndexName,
        const TopoDS_Shape& mapElementShape,
        const std::vector<std::pair<Data::MappedName, Data::ElementIDRefs>>& mapElementMappedNames,
        const TopoShape& incomingShape
    )
    {
        isBuilt = false;
        groups.clear();

        auto res = entryIndex.try_emplace(newShapeIndexName, entries.size());
        if (res.second) {
            entries.emplace_back(
                NamingMapKey {newShape, newShapeIndexName},
                std::vector<NamingMapValue> {}
            );
        }

        NamingMapValue newValue;

        newValue.incomingElementMappedNames = mapElementMappedNames;
        newValue.incomingElementIndexName = mapShapeIndexName;
        newValue.incomingParentShapeHash = shapeHasher(incomingShape.getShape());
        newValue.incomingElementShape = mapElementShape;
        newValue.incomingParentShape = incomingShape;

        entries[res.first->second].second.push_back(newValue);
    };

    void build()
    {
        groups.clear();

        // Members with the same sources (IsSame, in the same order) form a group. The map only
        // finds the groups whose sources hash alike.
        std::unordered_map<std::size_t, std::vector<std::size_t>> groupsBySourcesHash;

        for (const auto& [key, sources] : entries) {
            auto& candidates = groupsBySourcesHash[sourcesHash(sources)];
            auto match = std::find_if(candidates.begin(), candidates.end(), [&](std::size_t groupIdx) {
                return groups[groupIdx].second == sources;
            });

            if (match == candidates.end()) {
                candidates.push_back(groups.size());
                groups.emplace_back(std::vector<NamingMapKey> {key}, sources);
            }
            else {
                groups[*match].first.push_back(key);
            }
        }

        // The members of a group by type; the sort is stable, so within a type they keep the
        // order of their first shared source's list (ops#378). Except vertexes generated along a
        // closed edge: a maker lists them along the edge from its seam, so the list's order
        // turns over when one of them passes the seam (a section's chord end going round a
        // cylinder's circle), and they keep the result's order instead, as before ops#378
        // (fork PR 355 round 3)
        for (auto& group : groups) {
            const bool closedEdgeSource = isClosedEdge(group.second.front().incomingElementShape);
            std::stable_sort(
                group.first.begin(),
                group.first.end(),
                [closedEdgeSource](const NamingMapKey& left, const NamingMapKey& right) {
                    const int typeOrder = typeCompare(left.newElementName, right.newElementName);
                    if (typeOrder != 0) {
                        return typeOrder < 0;
                    }
                    return closedEdgeSource
                        && std::strcmp(left.newElementName.getType(), "Vertex") == 0
                        && left.newElementName.getIndex() < right.newElementName.getIndex();
                }
            );
        }

        isBuilt = true;
    };

    const std::vector<Group>& getGroups()
    {
        if (!isBuilt) {
            build();
        }

        return groups;
    };

private:
    /// Faces, then edges, then vertices (then any other type, by name): below 0 if `left`'s type
    /// comes first, 0 for the same type.
    static int typeCompare(const Data::IndexedName& left, const Data::IndexedName& right)
    {
        auto rank = [](const Data::IndexedName& name) {
            static constexpr std::array<const char*, 3> types {"Face", "Edge", "Vertex"};
            for (std::size_t i = 0; i < types.size(); i++) {
                if (std::strcmp(name.getType(), types[i]) == 0) {
                    return i;
                }
            }
            return types.size();
        };

        const std::size_t leftRank = rank(left);
        const std::size_t rightRank = rank(right);
        if (leftRank != rightRank) {
            return leftRank < rightRank ? -1 : 1;
        }
        return std::strcmp(left.getType(), right.getType());
    }

    /// An edge that starts and ends at the same vertex (a full circle, a closed B-spline)
    static bool isClosedEdge(const TopoDS_Shape& shape)
    {
        if (shape.IsNull() || shape.ShapeType() != TopAbs_EDGE) {
            return false;
        }
        TopoDS_Vertex first;
        TopoDS_Vertex last;
        TopExp::Vertices(TopoDS::Edge(shape), first, last);
        return !first.IsNull() && first.IsSame(last);
    }

    std::size_t sourcesHash(const std::vector<NamingMapValue>& sources) const
    {
        std::size_t hash = sources.size();
        for (const NamingMapValue& source : sources) {
            // The hash combine used by boost. std::hash<TopoDS_Shape> agrees with IsSame.
            hash ^= shapeHasher(source.incomingElementShape) + 0x9e3779b9 + (hash << 6) + (hash >> 2);
        }
        return namingHash(hash);
    }

    /// Result elements with their sources, in the order they were first added.
    std::vector<std::pair<NamingMapKey, std::vector<NamingMapValue>>> entries {};
    std::unordered_map<Data::IndexedName, std::size_t, NamingHasher<Data::IndexedNameHasher>>
        entryIndex {};
    std::vector<Group> groups {};

    std::hash<TopoDS_Shape> shapeHasher;

    bool isBuilt = false;
};


namespace
{
bool holdsInternedName(const std::string& name)
{
    return name.find(Data::NameTable::Marker) != std::string::npos;
}

/// Sorted by the bytes of the expansions, without duplicates. Equal expansions are duplicates
/// whatever their forms; the first of them in the input stays.
void sortByExpansion(std::vector<std::pair<std::string, std::size_t>>& texts)
{
    const auto& table = Data::NameTable::instance();
    std::stable_sort(texts.begin(), texts.end(), [&table](const auto& left, const auto& right) {
        return table.compareExpanded(left.first, right.first) < 0;
    });
    texts.erase(
        std::unique(
            texts.begin(),
            texts.end(),
            [&table](const auto& left, const auto& right) {
                return table.compareExpanded(left.first, right.first) == 0;
            }
        ),
        texts.end()
    );
}
}  // namespace

void sortNameSet(std::vector<Data::MappedName>& names)
{
    static const char marker[] = {Data::NameTable::Marker, 0};
    if (std::ranges::none_of(names, [](const Data::MappedName& name) {
            return name.find(marker) >= 0;
        })) {
        std::sort(names.begin(), names.end());
        names.erase(std::unique(names.begin(), names.end()), names.end());
        return;
    }
    std::vector<std::pair<std::string, std::size_t>> texts;
    texts.reserve(names.size());
    for (std::size_t i = 0; i < names.size(); ++i) {
        texts.emplace_back(names[i].toString(), i);
    }
    sortByExpansion(texts);
    std::vector<Data::MappedName> sorted;
    sorted.reserve(texts.size());
    for (const auto& text : texts) {
        sorted.push_back(names[text.second]);
    }
    names = std::move(sorted);
}

void sortNameSet(std::vector<std::string>& names)
{
    if (std::ranges::none_of(names, holdsInternedName)) {
        std::sort(names.begin(), names.end());
        names.erase(std::unique(names.begin(), names.end()), names.end());
        return;
    }
    std::vector<std::pair<std::string, std::size_t>> texts;
    texts.reserve(names.size());
    for (std::size_t i = 0; i < names.size(); ++i) {
        texts.emplace_back(names[i], i);
    }
    sortByExpansion(texts);
    std::vector<std::string> sorted;
    sorted.reserve(texts.size());
    for (auto& text : texts) {
        sorted.push_back(std::move(text.first));
    }
    names = std::move(sorted);
}

namespace
{
/** The names that are an element's own history, for the marks of its pieces (ops#640).
 *
 * A piece's name is its element's name before, plus a section whose Connected Names are the
 * neighbours that tell the pieces apart. A neighbour named from the element itself (the edge a
 * dress-up or a refine leaves on a face is named from that face) holds the element's name as it
 * was then: an earlier state, a prefix of the name now. Taken as a mark it writes that history
 * out again, so the full form of the name multiplies with every split (x2.6 per split with one
 * such neighbour each; a face split seven times reached 0.5 GB). Such a mark says nothing the
 * name's own prefix doesn't say, so it is no mark: holds() is true for it.
 *
 * Every earlier state of an element starts with the element's first name, its root: the name
 * before any section was added. So a name holds an earlier state exactly if it refers, at any
 * depth, to the root. The test walks the names' references in the name table (interned form),
 * each node once, and never writes a name out. A node no deeper than the shallowest root can't
 * refer to one, so the walk stops there: it goes through the part of a neighbour's history
 * that is younger than the element, not through all of it.
 *
 * The table is the process's for a shape that interns its names. A shape that doesn't gets a
 * table of its own (\a table), so that its names aren't added to the process's: the IDs are
 * those of the contents, the same in every table. A name kept inline after an ID collision
 * (NameTable.h) has no reference to follow: the rule then doesn't see it, as before this rule.
 */
class OwnHistory
{
public:
    explicit OwnHistory(Data::NameTable& table)
        : table(table)
    {}

    /// Adds the element's name \a name: its root is the name without the sections added to it.
    /// Every name is added before the first holds().
    void add(std::string_view name)
    {
        std::string text = table.toInterned(name);
        for (;;) {
            const std::size_t bar = Data::NameTable::lastTopLevelBar(text);
            if (bar == std::string::npos) {
                break;
            }
            const auto prefix = Data::NameTable::parseRef(std::string_view(text).substr(0, bar));
            if (!prefix) {
                return;  // a prefix kept inline (an ID collision): no root to look for
            }
            auto content = table.lookup(*prefix);
            if (!content) {
                addRoot(*prefix, 0);  // an unknown node: its depth isn't known
                return;
            }
            text = std::move(*content);
        }
        if (const auto bare = Data::NameTable::parseRef(text)) {
            addRoot(*bare, table.depth(*bare));
            return;
        }
        int depth = 1;
        for (const Data::NameId& ref : refsOf(text)) {
            const int below = table.depth(ref);
            if (below == 0) {
                depth = 0;
                break;
            }
            depth = std::max(depth, below + 1);
        }
        addRoot(table.idOf(text), depth);
    }

    /// True if \a name holds one of the added names as it was at some time
    bool holds(std::string_view name)
    {
        if (roots.empty()) {
            return false;
        }
        const std::vector<Data::NameId> refs = refsOf(table.toInterned(name));
        return std::ranges::any_of(refs, [this](const Data::NameId& id) {
            return reaches(id);
        });
    }

private:
    struct IdHash
    {
        std::size_t operator()(const Data::NameId& id) const
        {
            std::size_t value = 0;
            std::memcpy(&value, id.bytes().data(), sizeof(value));
            return value;
        }
    };
    struct Frame
    {
        Data::NameId id;
        std::vector<Data::NameId> refs;
        std::size_t next = 0;
    };

    static std::vector<Data::NameId> refsOf(std::string_view text)
    {
        // Every `~` starts a reference: it occurs nowhere else in a name
        std::vector<Data::NameId> refs;
        for (std::size_t pos = text.find(Data::NameTable::Marker); pos != std::string_view::npos;
             pos = text.find(Data::NameTable::Marker, pos + 1)) {
            if (auto id = Data::NameTable::parseRef(text.substr(pos, Data::NameTable::RefLength))) {
                refs.push_back(*id);
            }
        }
        return refs;
    }

    std::vector<Data::NameId> refsOfNode(const Data::NameId& id) const
    {
        auto content = table.lookup(id);
        return content ? refsOf(*content) : std::vector<Data::NameId> {};
    }

    // \a depth: the root's depth in the table (NameTable::depth()), 0 if it isn't known
    void addRoot(const Data::NameId& id, int depth)
    {
        if (depth == 0) {
            depthsKnown = false;
        }
        else if (roots.empty() || depth < shallowestRoot) {
            shallowestRoot = depth;
        }
        roots.insert(id);
    }

    // True if the node \a id is too shallow to refer to a root: a node is deeper than every
    // node it refers to
    bool tooShallow(const Data::NameId& id) const
    {
        if (!depthsKnown) {
            return false;
        }
        const int depth = table.depth(id);
        return depth != 0 && depth <= shallowestRoot;
    }

    // True if the node \a start is a root or refers to one at any depth. Without recursion:
    // histories can be deep.
    bool reaches(const Data::NameId& start)
    {
        if (roots.count(start) != 0) {
            return true;
        }
        if (auto known = reached.find(start); known != reached.end()) {
            return known->second;
        }
        if (tooShallow(start)) {
            return false;
        }
        std::vector<Frame> stack;
        stack.push_back({start, refsOfNode(start)});
        while (!stack.empty()) {
            Frame& frame = stack.back();
            bool found = false;
            bool deeper = false;
            while (frame.next < frame.refs.size()) {
                const Data::NameId ref = frame.refs[frame.next];
                if (roots.count(ref) != 0) {
                    found = true;
                    break;
                }
                if (auto known = reached.find(ref); known != reached.end()) {
                    if (known->second) {
                        found = true;
                        break;
                    }
                    ++frame.next;
                    continue;
                }
                if (tooShallow(ref)) {
                    ++frame.next;
                    continue;
                }
                stack.push_back({ref, refsOfNode(ref)});  // `frame` is no longer valid
                deeper = true;
                break;
            }
            if (deeper) {
                continue;
            }
            if (found) {
                // every node on the way down refers to it too
                for (const Frame& above : stack) {
                    reached[above.id] = true;
                }
                return true;
            }
            reached[frame.id] = false;
            stack.pop_back();
            if (!stack.empty()) {
                ++stack.back().next;
            }
        }
        return false;
    }

    Data::NameTable& table;
    std::unordered_set<Data::NameId, IdHash> roots;
    std::unordered_map<Data::NameId, bool, IdHash> reached;
    int shallowestRoot = 0;
    bool depthsKnown = true;
};
}  // namespace

const std::string& modPostfix()
{
    static std::string postfix(Data::POSTFIX_MOD);
    return postfix;
}

const std::string& modgenPostfix()
{
    static std::string postfix(Data::POSTFIX_MODGEN);
    return postfix;
}

const std::string& genPostfix()
{
    static std::string postfix(Data::POSTFIX_GEN);
    return postfix;
}

const std::string& upperPostfix()
{
    static std::string postfix(Data::POSTFIX_UPPER);
    return postfix;
}

const std::string& lowerPostfix()
{
    static std::string postfix(Data::POSTFIX_LOWER);
    return postfix;
}

// TODO: Refactor checkForParallelOrCoplanar to reduce complexity
void checkForParallelOrCoplanar(
    const TopoDS_Shape& newShape,
    const ShapeInfo& newInfo,
    std::vector<TopoDS_Shape>& newShapes,
    const gp_Pln& pln,
    int& parallelFace,
    int& coplanarFace,
    int& checkParallel
)
{
    for (TopExp_Explorer xp(newShape, newInfo.type); xp.More(); xp.Next()) {
        newShapes.push_back(xp.Current());

        if ((parallelFace < 0 || coplanarFace < 0) && checkParallel > 0) {
            // Specialized checking for high level mapped
            // face that are either coplanar or parallel
            // with the source face, which are common in
            // operations like extrusion. Once found, the
            // first coplanar face will assign an index of
            // INT_MIN+1, and the first parallel face
            // INT_MIN. The purpose of these special
            // indexing is to make the name more stable for
            // those generated faces.
            //
            // For example, the top or bottom face of an
            // extrusion will be named using the extruding
            // face. With a fixed index, the name is no
            // longer affected by adding/removing of holes
            // inside the extruding face/sketch.
            gp_Pln plnOther;
            if (TopoShape(newShapes.back()).findPlane(plnOther)) {
                if (pln.Axis().IsParallel(plnOther.Axis(), Precision::Angular())) {
                    if (coplanarFace < 0) {
                        gp_Vec vec(pln.Axis().Location(), plnOther.Axis().Location());
                        Standard_Real D1 = gp_Vec(pln.Axis().Direction()).Dot(vec);
                        if (D1 < 0) {
                            D1 = -D1;
                        }
                        Standard_Real D2 = gp_Vec(plnOther.Axis().Direction()).Dot(vec);
                        if (D2 < 0) {
                            D2 = -D2;
                        }
                        if (D1 <= Precision::Confusion() && D2 <= Precision::Confusion()) {
                            coplanarFace = (int)newShapes.size();
                            continue;
                        }
                    }
                    if (parallelFace < 0) {
                        parallelFace = (int)newShapes.size();
                    }
                }
            }
        }
    }
}

// TODO: Refactor makeShapeWithElementMap to reduce complexity
namespace
{
/** The second names (aliases, ops#1506, `notes/orphan-alias-1506.md` A1-A3) of \a result, named by
 * \a mapper from \a inputs: they never touch a name.
 *
 * - An input element with aliases and one modified image: the image carries them. An element
 *   the result has as it is got them in mapSubElement(). Several images get none (A5).
 * - A face or edge the mapper matched to a source without history (MapperOrphanFaces): the names
 *   the source's history would have given it. One image takes the source's names as they are;
 *   each of several takes them with a split piece's section (MOD and ORF), numbered in the result's
 *   order.
 *   The number is only there to keep the texts apart: the solver never compares a piece's alias
 *   whole, only asks what it is a piece of (NameAncestry::isPieceOf()).
 */
void nameSecond(
    TopoShape& result,
    const TopoShape::Mapper& mapper,
    const std::vector<TopoShape>& inputs,
    const char* op,
    long masterTag
)
{
    const auto elementOf = [&result](const TopoDS_Shape& image) {
        const int index = result.findShape(image);
        return index == 0
            ? Data::IndexedName()
            : Data::IndexedName::fromConst(TopoShape::shapeName(image.ShapeType()).c_str(), index);
    };
    // A name an element holds is no other's second name
    const auto give = [&result](const Data::IndexedName& element, const Data::MappedName& alias) {
        if (!result.getIndexedName(alias)) {
            result.addElementAlias(element, alias);
        }
    };
    const auto* orphans = dynamic_cast<const MapperOrphanFaces*>(&mapper);
    for (const TopoShape& input : inputs) {
        if (input.isNull()) {
            continue;
        }
        for (const Data::IndexedName& source : input.getAliasedElements()) {
            const TopoDS_Shape shape = input.getSubShape(source.toString().c_str(), true);
            if (shape.IsNull()) {
                continue;
            }
            const std::vector<TopoDS_Shape> made = mapper.modified(shape);
            if (made.size() != 1 || made.front().ShapeType() != shape.ShapeType()) {
                continue;
            }
            if (const Data::IndexedName element = elementOf(made.front())) {
                for (const Data::MappedName& alias : input.getElementAliases(source)) {
                    give(element, alias);
                }
            }
        }
        if (!orphans || !orphans->hasImages()) {
            continue;
        }
        for (const auto type : {TopAbs_EDGE, TopAbs_FACE}) {
            const std::string& typeName = TopoShape::shapeName(type);
            const auto count = static_cast<int>(input.countSubShapes(type));
            for (int i = 1; i <= count; ++i) {
                const std::vector<TopoDS_Shape> images = orphans->imagesOf(input.getSubShape(type, i));
                if (images.empty()) {
                    continue;
                }
                const auto source = Data::IndexedName::fromConst(typeName.c_str(), i);
                std::vector<Data::MappedName> names;
                for (const auto& [name, sids] : input.getElementMappedNames(source)) {
                    names.push_back(name);
                }
                if (names.empty()) {
                    names.push_back(Data::MappedName::makeUnmappedName(
                        {source.toString()},
                        input.Tag,
                        op,
                        typeName[0]
                    ));
                }
                // The source's own second names go with it, as with a modified face
                for (const Data::MappedName& alias : input.getElementAliases(source)) {
                    names.push_back(alias);
                }
                for (std::size_t k = 0; k < images.size(); ++k) {
                    const Data::IndexedName element = elementOf(images[k]);
                    if (!element) {
                        continue;
                    }
                    for (const Data::MappedName& name : names) {
                        if (images.size() == 1) {
                            give(element, name);
                            continue;
                        }
                        Data::MappedName piece(name);
                        piece.append(Data::NAME_SECTION_DELIMINATOR);
                        piece.append(
                            Data::MappedName::makeEncodedSection(
                                std::vector<std::string> {},
                                std::vector<Data::MappedName> {},
                                std::to_string(masterTag),
                                op,
                                std::string("0"),
                                typeName[0],
                                std::to_string(k) + "of" + std::to_string(images.size()),
                                std::vector<std::string> {
                                    Data::MAPPER_FLAG_MODIFIED,
                                    Data::MAPPER_FLAG_ORPHAN_PIECE
                                },
                                std::vector<Data::MappedName> {}
                            )
                                .c_str()
                        );
                        give(element, piece);
                    }
                }
            }
        }
    }
}
}  // namespace

TopoShape& TopoShape::makeShapeWithElementMap(
    const TopoDS_Shape& shape,
    const Mapper& mapper,
    const std::vector<TopoShape>& shapes,
    const char* op,
    ElementMapPolicy elementMapPolicy
)
{
    ZoneScoped;
    KernelBudget::PhaseTimer phase(KernelBudget::Phase::ElementMap);

    setShape(shape);
    if (shape.IsNull()) {
        FC_THROWM(NullShapeException, "Null shape");
    }

    if (elementMapPolicy == ElementMapPolicy::Drop) {
        dropElementNaming();
        return *this;
    }

    if (shapes.empty()) {
        return *this;
    }

    size_t canMap = 0;
    for (auto& incomingShape : shapes) {
        if (canMapElement(incomingShape)) {
            ++canMap;
        }
    }
    if (canMap == 0U) {
        return *this;
    }
    inheritInternNames(*this, shapes);
    if (canMap != shapes.size() && FC_LOG_INSTANCE.isEnabled(FC_LOGLEVEL_LOG)) {
        FC_WARN("Not all input shapes are mappable");  // NOLINT
    }

    if (!op) {
        op = Part::OpCodes::Maker;
    }
    std::string _op = op;
    _op += '_';

    initCache();
    ShapeInfo vertexInfo(_Shape, TopAbs_VERTEX, _cache->getAncestry(TopAbs_VERTEX));
    ShapeInfo edgeInfo(_Shape, TopAbs_EDGE, _cache->getAncestry(TopAbs_EDGE));
    ShapeInfo faceInfo(_Shape, TopAbs_FACE, _cache->getAncestry(TopAbs_FACE));

    std::array<ShapeInfo*, 3> infos = {&vertexInfo, &edgeInfo, &faceInfo};

    std::array<ShapeInfo*, TopAbs_SHAPE> infoMap {};
    infoMap[TopAbs_VERTEX] = &vertexInfo;
    infoMap[TopAbs_EDGE] = &edgeInfo;
    infoMap[TopAbs_WIRE] = &edgeInfo;
    infoMap[TopAbs_FACE] = &faceInfo;
    infoMap[TopAbs_SHELL] = &faceInfo;
    infoMap[TopAbs_SOLID] = &faceInfo;
    infoMap[TopAbs_COMPOUND] = &faceInfo;
    infoMap[TopAbs_COMPSOLID] = &faceInfo;

    const App::HistoryAlgorithm& selectedHistoryVersion = getHistoryAlgorithm();

    if (selectedHistoryVersion == App::HistoryAlgorithm::V1) {
        mapSubElement(shapes);  // Intentionally leave the op off here

        std::ostringstream ss;
        std::string postfix;
        Data::MappedName newName;

        std::map<Data::IndexedName, std::map<NameKey, NameInfo>> newNames;

        // First, collect names from other shapes that generates or modifies the
        // new shape
        for (auto& pinfo : infos) {  // Walk Vertexes, then Edges, then Faces
            auto& info = *pinfo;
            for (const auto& incomingShape : shapes) {
                if (!canMapElement(incomingShape)) {
                    continue;
                }
                auto& otherMap = incomingShape._cache->getAncestry(info.type);
                if (otherMap.empty()) {
                    continue;
                }
                for (int i = 1; i <= otherMap.count(); i++) {
                    const auto& otherElement = otherMap.find(incomingShape._Shape, i);
                    // Find all new objects that are a modification of the old object
                    Data::ElementIDRefs sids;
                    NameKey key(
                        info.type,
                        incomingShape
                            .getMappedName(Data::IndexedName::fromConst(info.shapetype, i), true, &sids)
                    );

                    int newShapeCounter = 0;
                    for (auto& newShape : mapper.modified(otherElement)) {
                        ++newShapeCounter;
                        if (newShape.ShapeType() >= TopAbs_SHAPE) {
                            // NOLINTNEXTLINE
                            FC_ERR(
                                "unknown modified shape type " << newShape.ShapeType() << " from "
                                                               << info.shapetype << i
                            );
                            continue;
                        }
                        auto& newInfo = *infoMap.at(newShape.ShapeType());
                        if (newInfo.type != newShape.ShapeType()) {
                            if (FC_LOG_INSTANCE.isEnabled(FC_LOGLEVEL_LOG)) {
                                // TODO: it seems modified shape may report higher
                                // level shape type just like generated shape below.
                                // Maybe we shall do the same for name construction.
                                // NOLINTNEXTLINE
                                FC_WARN(
                                    "modified shape type " << shapeName(newShape.ShapeType())
                                                           << " mismatch with " << info.shapetype << i
                                );
                            }
                            continue;
                        }
                        int newShapeIndex = newInfo.find(newShape);
                        if (newShapeIndex == 0) {
                            // This warning occurs in makeElementRevolve. It generates
                            // some shape from a vertex that never made into the
                            // final shape. There may be incomingShape cases there.
                            if (FC_LOG_INSTANCE.isEnabled(FC_LOGLEVEL_LOG)) {
                                // NOLINTNEXTLINE
                                FC_WARN(
                                    "Cannot find " << op << " modified " << newInfo.shapetype
                                                   << " from " << info.shapetype << i
                                );
                            }
                            continue;
                        }

                        Data::IndexedName element
                            = Data::IndexedName::fromConst(newInfo.shapetype, newShapeIndex);
                        if (getMappedName(element)) {
                            continue;
                        }

                        key.tag = incomingShape.Tag;
                        auto& name_info = newNames[element][key];
                        name_info.sids = sids;
                        name_info.index = newShapeCounter;
                        name_info.shapetype = info.shapetype;
                    }

                    int checkParallel = -1;
                    gp_Pln pln;

                    // Find all new objects that were generated from an old object
                    // (e.g. a face generated from an edge)
                    newShapeCounter = 0;
                    for (auto& newShape : mapper.generated(otherElement)) {
                        if (newShape.ShapeType() >= TopAbs_SHAPE) {
                            // NOLINTNEXTLINE
                            FC_ERR(
                                "unknown generated shape type " << newShape.ShapeType() << " from "
                                                                << info.shapetype << i
                            );
                            continue;
                        }

                        int parallelFace = -1;
                        int coplanarFace = -1;
                        auto& newInfo = *infoMap.at(newShape.ShapeType());
                        std::vector<TopoDS_Shape> newShapes;
                        int shapeOffset = 0;
                        if (newInfo.type == newShape.ShapeType()) {
                            newShapes.push_back(newShape);
                        }
                        else {
                            // It is possible for the maker to report generating a
                            // higher level shape, such as shell or solid. For
                            // example, when extruding, OCC will report the
                            // extruding face generating the entire solid. However,
                            // it will also report the edges of the extruding face
                            // generating the side faces. In this case, too much
                            // information is bad for us. We don't want the name of
                            // the side face (and its edges) to be coupled with
                            // incomingShape (unrelated) edges in the extruding face.
                            //
                            // shapeOffset below is used to make sure the higher
                            // level mapped names comes late after sorting. We'll
                            // ignore those names if there are more precise mapping
                            // available.
                            shapeOffset = 3;

                            if (info.type == TopAbs_FACE && checkParallel < 0) {
                                if (!TopoShape(otherElement).findPlane(pln)) {
                                    checkParallel = 0;
                                }
                                else {
                                    checkParallel = 1;
                                }
                            }
                            checkForParallelOrCoplanar(
                                newShape,
                                newInfo,
                                newShapes,
                                pln,
                                parallelFace,
                                coplanarFace,
                                checkParallel
                            );
                        }
                        key.shapetype += shapeOffset;
                        for (auto& workingShape : newShapes) {
                            ++newShapeCounter;
                            int workingShapeIndex = newInfo.find(workingShape);
                            if (workingShapeIndex == 0) {
                                if (FC_LOG_INSTANCE.isEnabled(FC_LOGLEVEL_LOG)) {
                                    // NOLINTNEXTLINE
                                    FC_WARN(
                                        "Cannot find " << op << " generated " << newInfo.shapetype
                                                       << " from " << info.shapetype << i
                                    );
                                }
                                continue;
                            }

                            Data::IndexedName element
                                = Data::IndexedName::fromConst(newInfo.shapetype, workingShapeIndex);
                            auto mapped = getMappedName(element);
                            if (mapped) {
                                continue;
                            }

                            key.tag = incomingShape.Tag;
                            auto& name_info = newNames[element][key];
                            name_info.sids = sids;
                            if (newShapeCounter == parallelFace) {
                                name_info.index = std::numeric_limits<int>::min();
                            }
                            else if (newShapeCounter == coplanarFace) {
                                name_info.index = std::numeric_limits<int>::min() + 1;
                            }
                            else {
                                name_info.index = -newShapeCounter;
                            }
                            name_info.shapetype = info.shapetype;
                        }
                        key.shapetype -= shapeOffset;
                    }
                }
            }
        }

        // We shall first exclude those names generated from high level mapping. If
        // there are still any unnamed elements left after we go through the process
        // below, we set delayed=true, and start using those excluded names.
        bool delayed = false;

        while (true) {
            constexpr int intMin = std::numeric_limits<int>::min();

            // Construct the names for modification/generation info collected in
            // the previous step
            for (auto itName = newNames.begin(), itNext = itName; itNext != newNames.end();
                 itName = itNext) {
                // We treat the first modified/generated source shape name specially.
                // If case there are more than one source shape. We hash the first
                // source name separately, and then obtain the second string id by
                // hashing all the source names together.  We then use the second
                // string id as the postfix for our name.
                //
                // In this way, we can associate the same source that are modified by
                // multiple other shapes.

                ++itNext;

                auto& element = itName->first;
                auto& names = itName->second;
                const auto& first_key = names.begin()->first;
                auto& first_info = names.begin()->second;

                if (!delayed && first_key.shapetype >= 3 && first_info.index > intMin + 1) {
                    // This name is mapped from high level (shell, solid, etc.)
                    // Delay till next round.
                    //
                    // index>INT_MAX+1 is for checking generated coplanar and
                    // parallel face mapping, which has special fixed index to make
                    // name stable.  These names are not delayed.
                    continue;
                }
                if (!delayed && getMappedName(element)) {
                    newNames.erase(itName);
                    continue;
                }

                int name_type = first_info.index > 0 ? 1 : 2;  // index>0 means modified, or else
                                                               // generated
                Data::MappedName first_name = first_key.name;

                Data::ElementIDRefs sids(first_info.sids);

                postfix.clear();
                if (names.size() > 1) {
                    ss.str("");
                    ss << '(';
                    bool first = true;
                    auto it = names.begin();
                    int count = 0;
                    for (++it; it != names.end(); ++it) {
                        auto& other_key = it->first;
                        if (other_key.shapetype >= 3 && first_key.shapetype < 3) {
                            // shapetype>=3 means it's a high level mapping (e.g. a face
                            // generates a solid). We don't want that if there are more
                            // precise low level mapping available. See comments above
                            // for more details.
                            break;
                        }
                        if (first) {
                            first = false;
                        }
                        else {
                            ss << '|';
                        }
                        auto& other_info = it->second;
                        std::ostringstream ss2;
                        if (other_info.index != 1) {
                            // 'K' marks the additional source shape of this
                            // generate (or modified) shape.
                            ss2 << elementMapPrefix() << 'K';
                            if (other_info.index == intMin) {
                                ss2 << '0';
                            }
                            else if (other_info.index == intMin + 1) {
                                ss2 << "00";
                            }
                            else {
                                // The same source shape may generate or modify
                                // more than one shape. The index here marks the
                                // position it is reported by OCC. Including the
                                // index here is likely to degrade name stablilty,
                                // but is unfortunately a necessity to avoid
                                // duplicate names.
                                ss2 << other_info.index;
                            }
                        }
                        Data::MappedName other_name = other_key.name;

                        ensureElementMap()->encodeElementName(
                            *other_info.shapetype,
                            other_name,
                            ss2,
                            &sids,
                            Tag,
                            nullptr,
                            other_key.tag
                        );
                        ss << other_name;
                        if ((name_type == 1 && other_info.index < 0)
                            || (name_type == 2 && other_info.index > 0)) {
                            if (FC_LOG_INSTANCE.isEnabled(FC_LOGLEVEL_LOG)) {
                                FC_WARN("element is both generated and modified");  // NOLINT
                            }
                            name_type = 0;
                        }
                        sids += other_info.sids;
                        // To avoid the name becoming to long, just put some limit here
                        if (++count == 4) {
                            break;
                        }
                    }
                    if (!first) {
                        ss << ')';
                        if (Hasher) {
                            sids.push_back(Hasher->getID(ss.str().c_str()));
                            ss.str("");
                            ss << sids.back().toString();
                        }
                        postfix = ss.str();
                    }
                }

                ss.str("");
                if (name_type == 2) {
                    ss << genPostfix();
                }
                else if (name_type == 1) {
                    ss << modPostfix();
                }
                else {
                    ss << modgenPostfix();
                }
                if (first_info.index == intMin) {
                    ss << '0';
                }
                else if (first_info.index == intMin + 1) {
                    ss << "00";
                }
                else if (abs(first_info.index) > 1) {
                    ss << abs(first_info.index);
                }
                ss << postfix;

                ensureElementMap()
                    ->encodeElementName(element[0], first_name, ss, &sids, Tag, op, first_key.tag);
                elementMap()->setElementName(element, first_name, Tag, &sids);
                if (!delayed && first_key.shapetype < 3) {
                    newNames.erase(itName);
                }
            }

            // The reverse pass. Starting from the highest level element, i.e.
            // Face, for any element that are named, assign names for its lower unnamed
            // elements. For example, if Edge1 is named E1, and its vertexes are not
            // named, then name them as E1;U1, E1;U2, etc.
            //
            // In order to make the name as stable as possible, we may assign multiple
            // names (which must be sorted, because we may use the first one to name
            // upper element in the final pass) to lower element if it appears in
            // multiple higher elements, e.g. same edge in multiple faces.

            for (size_t infoIndex = infos.size() - 1; infoIndex != 0; --infoIndex) {
                std::map<Data::IndexedName, std::map<Data::MappedName, NameInfo, Data::ElementNameComparator>>
                    names;
                auto& info = *infos.at(infoIndex);
                auto& next = *infos.at(infoIndex - 1);
                int elementCounter = 1;
                auto it = newNames.end();
                if (delayed) {
                    it = newNames.upper_bound(Data::IndexedName::fromConst(info.shapetype, 0));
                }
                for (;; ++elementCounter) {
                    Data::IndexedName element;
                    if (!delayed) {
                        if (elementCounter > info.count()) {
                            break;
                        }
                        element = Data::IndexedName::fromConst(info.shapetype, elementCounter);
                        if (newNames.count(element) != 0U) {
                            continue;
                        }
                    }
                    else if (
                        it == newNames.end()
                        || !boost::starts_with(it->first.getType(), info.shapetype)
                    ) {
                        break;
                    }
                    else {
                        element = it->first;
                        ++it;
                        elementCounter = element.getIndex();
                        if (elementCounter == 0 || elementCounter > info.count()) {
                            continue;
                        }
                    }
                    Data::ElementIDRefs sids;
                    Data::MappedName mapped = getMappedName(element, false, &sids);
                    if (!mapped) {
                        continue;
                    }

                    TopTools_IndexedMapOfShape submap;
                    TopExp::MapShapes(info.find(elementCounter), next.type, submap);
                    for (int submapIndex = 1, infoCounter = 1; submapIndex <= submap.Extent();
                         ++submapIndex) {
                        ss.str("");
                        int elementIndex = next.find(submap(submapIndex));
                        assert(elementIndex);
                        Data::IndexedName indexedName
                            = Data::IndexedName::fromConst(next.shapetype, elementIndex);
                        if (getMappedName(indexedName)) {
                            continue;
                        }
                        auto& infoRef = names[indexedName][mapped];
                        infoRef.index = infoCounter++;
                        infoRef.sids = sids;
                    }
                }
                // Assign the actual names
                for (auto& [indexedName, nameInfoMap] : names) {
                    // Do we really want multiple names for an element in this case?
                    // If not, we just pick the name in the first sorting order here.
                    auto& nameInfoMapEntry = *nameInfoMap.begin();
                    {
                        auto& nameInfo = nameInfoMapEntry.second;
                        auto& sids = nameInfo.sids;
                        newName = nameInfoMapEntry.first;
                        ss.str("");
                        ss << upperPostfix();
                        if (nameInfo.index > 1) {
                            ss << nameInfo.index;
                        }

                        ensureElementMap()
                            ->encodeElementName(indexedName[0], newName, ss, &sids, Tag, op);
                        elementMap()->setElementName(indexedName, newName, Tag, &sids);
                    }
                }
            }

            // The forward pass. For any elements that are not named, try construct its
            // name from the lower elements
            bool hasUnnamed = false;
            for (size_t ifo = 1; ifo < infos.size(); ++ifo) {
                auto& info = *infos.at(ifo);
                auto& prev = *infos.at(ifo - 1);
                for (int i = 1; i <= info.count(); ++i) {
                    Data::IndexedName element = Data::IndexedName::fromConst(info.shapetype, i);
                    if (getMappedName(element)) {
                        continue;
                    }

                    Data::ElementIDRefs sids;
                    std::map<Data::MappedName, Data::IndexedName, Data::ElementNameComparator> names;
                    TopExp_Explorer xp;
                    if (info.type == TopAbs_FACE) {
                        xp.Init(BRepTools::OuterWire(TopoDS::Face(info.find(i))), TopAbs_EDGE);
                    }
                    else {
                        xp.Init(info.find(i), prev.type);
                    }
                    for (; xp.More(); xp.Next()) {
                        int previousElementIndex = prev.find(xp.Current());
                        assert(previousElementIndex);
                        Data::IndexedName prevElement
                            = Data::IndexedName::fromConst(prev.shapetype, previousElementIndex);
                        if (!delayed && (newNames.count(prevElement) != 0U)) {
                            names.clear();
                            break;
                        }
                        Data::ElementIDRefs sid;
                        Data::MappedName name = getMappedName(prevElement, false, &sid);
                        if (!name) {
                            // only assign name if all lower elements are named
                            if (FC_LOG_INSTANCE.isEnabled(FC_LOGLEVEL_LOG)) {
                                FC_WARN("unnamed lower element " << prevElement);  // NOLINT
                            }
                            names.clear();
                            break;
                        }
                        auto res = names.emplace(name, prevElement);
                        if (res.second) {
                            sids += sid;
                        }
                        else if (prevElement != res.first->second) {
                            // The seam edge will appear twice, which is normal. We
                            // only warn if the mapped element names are different.
                            // NOLINTNEXTLINE
                            FC_WARN(
                                "lower element " << prevElement << " and " << res.first->second
                                                 << " has duplicated name " << name << " for "
                                                 << info.shapetype << i
                            );
                        }
                    }
                    if (names.empty()) {
                        hasUnnamed = true;
                        continue;
                    }
                    auto it = names.begin();
                    newName = it->first;
                    if (names.size() == 1) {
                        ss << lowerPostfix();
                    }
                    else {
                        bool first = true;
                        ss.str("");
                        if (!Hasher) {
                            ss << lowerPostfix();
                        }
                        ss << '(';
                        int count = 0;
                        for (++it; it != names.end(); ++it) {
                            if (first) {
                                first = false;
                            }
                            else {
                                ss << '|';
                            }
                            ss << it->first;

                            // To avoid the name becoming to long, just put some limit here
                            if (++count == 4) {
                                break;
                            }
                        }
                        ss << ')';
                        if (Hasher) {
                            sids.push_back(Hasher->getID(ss.str().c_str()));
                            ss.str("");
                            ss << lowerPostfix() << sids.back().toString();
                        }
                    }

                    ensureElementMap()->encodeElementName(element[0], newName, ss, &sids, Tag, op);
                    elementMap()->setElementName(element, newName, Tag, &sids);
                }
            }
            if (!hasUnnamed || delayed || newNames.empty()) {
                break;
            }
            delayed = true;
        }
    }
    else if (selectedHistoryVersion == App::HistoryAlgorithm::V2) {
        // The order rule (ops#19): a loop that writes names iterates in a defined order (the
        // inputs' order, the result's index order, or byte order of names). Hash containers only
        // look up, count or group. A list field that holds a set of names (Linked Names,
        // Connected Names) is sorted by bytes and has no duplicates.
        constexpr int MAXIMUM_REMAPPED_INCOMING_NAMES = 3;

        std::hash<TopoDS_Shape> shapeHasher;
        IncludedNameMap includedModifiedNameMap;
        mapSubElement(shapes, nullptr, &includedModifiedNameMap);  // Intentionally leave the op off here

        // This algorithm has some edgecase detection from the V1 Algorithm, which is why it looks a
        // little bit copypasted.
        // The frame of the shape being named, which its own location (e.g. a Part feature's
        // placement) doesn't move: the fallback lists' order keys end with coordinates taken
        // there (ops#378).
        const TopLoc_Location frame = _Shape.Location().Inverted();
        NamingMap generatedNamingMap;
        NamingMap modifiedNamingMap;

        const std::map<std::string, TopAbs_ShapeEnum> upperMapTypes {
            {"Edge", TopAbs_FACE},
            {"Face", TopAbs_EDGE},
            {"Vertex", TopAbs_FACE}
        };
        const std::map<std::string, TopAbs_ShapeEnum> lowerMapTypes {
            {"Edge", TopAbs_VERTEX},
            {"Face", TopAbs_EDGE}
        };
        // Used by the last fallback only, when no ancestor of the upperMapTypes type is named
        const std::map<std::string, TopAbs_ShapeEnum> secondUpperMapTypes {
            {"Vertex", TopAbs_EDGE}
        };

        long masterTag = Tag;

        if (masterTag == 0) {
            for (const auto& incomingShape : shapes) {
                if (incomingShape.Tag != 0) {
                    masterTag = incomingShape.Tag;
                    break;
                }
            }
            // A document feature should build its result with its own tag
            // (Part::Feature::makeTopoShape). If one doesn't, its own sections carry an
            // input's tag (ops#32): log it, so such a site shows up.
            if (masterTag != 0 && FC_LOG_INSTANCE.isEnabled(FC_LOGLEVEL_LOG)) {
                const auto documents = App::GetApplication().getDocuments();
                if (std::ranges::any_of(documents, [](const App::Document* document) {
                        return document->testStatus(App::Document::Recomputing);
                    })) {
                    FC_LOG("V2 result without a tag during a recompute, op " << op
                           << ": its sections take the input tag " << masterTag);
                }
            }
        }

        std::unordered_multiset<Data::MappedName, Data::MappedNameHasher> usedProjectedLinkedNames;
        // The projected elements without marks or a counter, named from their source's front name
        // alone, in the order they were named: the projections of one front name are twins, and
        // once all are known get the count into their names (I-A2, below the loop)
        struct ProjectedPiece
        {
            Data::IndexedName element;
            TopoDS_Shape shape;
            TopoDS_Shape source;
            Data::MappedName frontName;
            Data::MappedName given;  ///< the name it was given in the loop
            std::vector<std::string> flags;
        };
        std::vector<ProjectedPiece> projectedPieces;
        std::unordered_set<Data::IndexedName, Data::IndexedNameHasher> allGeneratedShapes;

        // A far cap that is one of several pieces of its profile face's cap is told apart by its
        // marks, the inputs' elements that bound it, as a modified element by its neighbours
        // (ops#360, PR 340 round 1), and pieces with the same marks by the duplicate counter
        // (round 2). Its section carries MOD with PRJ: a reference to a piece is
        // not the cap in one piece that an edit leaves, nor the other way round (the solver's
        // top agreement compares the flags), as a split face's piece isn't the face made whole.
        // The same for a piece of a far edge the up-to shape cuts (ops#386)
        const auto* upToSplit = dynamic_cast<const UpToSplitMapper*>(&mapper);
        // The front name of an input's element, as the loop below reads it
        auto inputName = [&](const TopoDS_Shape& element) {
            for (const auto& incomingShape : shapes) {
                int index = canMapElement(incomingShape) ? incomingShape.findShape(element) : 0;
                if (index == 0) {
                    continue;
                }
                const std::string& type = shapeName(element.ShapeType());
                Data::IndexedName name = Data::IndexedName::fromConst(type.c_str(), index);
                Data::MappedName mapped = incomingShape.getMappedName(name);
                if (!mapped) {
                    mapped = Data::MappedName::makeUnmappedName(
                        {name.toString()},
                        incomingShape.Tag,
                        op,
                        type[0]
                    );
                }
                if (incomingShape.getInternNames() != getInternNames()) {
                    mapped = toMapForm(mapped, getInternNames());
                }
                return mapped;
            }
            return Data::MappedName();
        };

        // These loops generate names with the Modified and Generated methods of the Maker class.
        // This will miss some shapes, so in the next stage we will find names with the IsPartner method.
        for (auto& info : infos) {
            std::string stringSubshapeType {info->shapetype};

            for (const auto& incomingShape : shapes) {
                size_t incomingShapeHash = shapeHasher(incomingShape.getShape());

                if (!canMapElement(incomingShape)) {
                    continue;
                }

                auto& otherMap = incomingShape._cache->getAncestry(info->type);
                if (otherMap.empty()) {
                    continue;
                }

                for (int i = 1; i <= otherMap.count(); i++) {
                    const auto& incomingShapeElement = otherMap.find(incomingShape._Shape, i);
                    Data::IndexedName incomingShapeElementIndexedName
                        = Data::IndexedName::fromConst(info->shapetype, i);
                    auto incomingShapeElementMappedNames = incomingShape.getElementMappedNames(
                        incomingShapeElementIndexedName
                    );

                    if (incomingShapeElementMappedNames.empty()) {
                        incomingShapeElementMappedNames.push_back(
                            {Data::MappedName::makeUnmappedName(
                                 {incomingShapeElementIndexedName.toString()},
                                 incomingShape.Tag,
                                 op,
                                 (*incomingShapeElementIndexedName.getType())
                             ),
                             {}}
                        );
                    }
                    // In the result's form, as the seed's name map records them
                    toMapForm(incomingShapeElementMappedNames, incomingShape, *this);

                    // Use copies here, because if we store a reference to `modified`, then call the
                    // `generated` method, the `modified` reference will change to the `generated`
                    // values.
                    std::vector<TopoDS_Shape> modifiedShapes = mapper.modified(incomingShapeElement);
                    std::vector<TopoDS_Shape> generatedShapes = mapper.generated(incomingShapeElement);
                    std::vector<TopoDS_Shape> projectedShapes = mapper.projected(incomingShapeElement);

                    size_t modifiedShapesSize = modifiedShapes.size();

                    for (size_t modifiedI = 0; modifiedI < modifiedShapesSize; modifiedI++) {
                        auto& modifiedShape = modifiedShapes[modifiedI];

                        if (modifiedShape.ShapeType() >= TopAbs_SHAPE) {
                            continue;
                        }

                        auto& newInfo = *infoMap.at(modifiedShape.ShapeType());
                        if (newInfo.type != modifiedShape.ShapeType()) {
                            continue;
                        }

                        int modifiedShapeIndex = newInfo.find(modifiedShape);
                        if (modifiedShapeIndex == 0) {
                            continue;
                        }

                        Data::IndexedName element
                            = Data::IndexedName::fromConst(newInfo.shapetype, modifiedShapeIndex);

                        includedModifiedNameMap[modifiedShape]
                            = {incomingShapeHash, incomingShapeElementMappedNames.front().first};

                        if (modifiedShapesSize == 1) {
                            // Since indexed names can have multiple MappedNames assigned to them,
                            // we want to make sure we include as many as three of them in the new
                            // ElementMap for reliability sake.
                            for (size_t incomingMappedNameIdx = 0;
                                 (incomingMappedNameIdx < incomingShapeElementMappedNames.size()
                                  && incomingMappedNameIdx < MAXIMUM_REMAPPED_INCOMING_NAMES);
                                 incomingMappedNameIdx++) {
                                ensureElementMap()->setElementName(
                                    element,
                                    incomingShapeElementMappedNames[incomingMappedNameIdx].first,
                                    masterTag
                                );
                            }
                        }
                        else {
                            modifiedNamingMap.add(
                                modifiedShape,
                                element,
                                incomingShapeElementIndexedName,
                                incomingShapeElement,
                                incomingShapeElementMappedNames,
                                incomingShape
                            );
                        }
                    }

                    for (size_t projectedI = 0; projectedI < projectedShapes.size(); projectedI++) {
                        auto& projectedShape = projectedShapes[projectedI];

                        if (projectedShape.ShapeType() >= TopAbs_SHAPE) {
                            continue;
                        }

                        auto& newInfo = *infoMap.at(projectedShape.ShapeType());
                        if (newInfo.type != projectedShape.ShapeType()) {
                            continue;
                        }

                        int projectedShapeIndex = newInfo.find(projectedShape);

                        if (projectedShapeIndex == 0) {
                            continue;
                        }

                        Data::IndexedName element
                            = Data::IndexedName::fromConst(newInfo.shapetype, projectedShapeIndex);

                        if (getMappedName(element)) {
                            // A face of the up-to shape that the split leaves whole is a far cap
                            // all the same: it has the face's name from mapSubElement, which
                            // stood for a piece of another cap once the piece grew to cover the
                            // face (ops#360, PR 340 round 2)
                            if (!upToSplit || !upToSplit->isFarCap(projectedShape)) {
                                continue;
                            }
                            ensureElementMap()->erase(element);
                        }

                        const Data::MappedName& frontName = incomingShapeElementMappedNames.front().first;

                        std::vector<Data::MappedName> marks;
                        if (upToSplit) {
                            for (const TopoDS_Shape& mark : upToSplit->marksOf(projectedShape)) {
                                if (Data::MappedName name = inputName(mark)) {
                                    marks.push_back(name);
                                }
                            }
                            sortNameSet(marks);
                        }
                        // A marked piece's marks tell it apart, or with them the duplicate
                        // counter the mapper gives it (round 2): its index is 0
                        const auto index = static_cast<int>(
                            marks.empty() ? usedProjectedLinkedNames.count(frontName) : 0
                        );
                        const int counter = upToSplit ? upToSplit->counterOf(projectedShape) : 0;
                        std::vector<std::string> flags {Data::MAPPER_FLAG_PROJECTION};
                        if (!marks.empty()) {
                            flags.emplace_back(Data::MAPPER_FLAG_MODIFIED);
                        }
                        // A piece told apart only by its place among its twins: a reference to
                        // it never goes, at the solver's tier 1, to a piece that isn't one (the
                        // bottom twin left alone when the top one goes), since the top sections'
                        // flags disagree (round 2)
                        if (counter != 0) {
                            flags.emplace_back(Data::MAPPER_FLAG_ORDERED);
                        }

                        const Data::MappedName given = ensureElementMap()->setElementName(
                            element,
                            Data::MappedName(
                                Data::MappedName::makeEncodedSection(
                                    {},
                                    {frontName},
                                    masterTag,
                                    op,
                                    index,
                                    newInfo.shapetype[0],
                                    counter,
                                    flags,
                                    marks
                                )
                            ),
                            masterTag
                        );

                        if (marks.empty()) {
                            usedProjectedLinkedNames.insert(frontName);
                            if (counter == 0) {
                                projectedPieces.push_back(
                                    {element, projectedShape, incomingShapeElement, frontName, given, flags}
                                );
                            }
                        }
                    }

                    for (size_t generatedI = 0; generatedI < generatedShapes.size(); generatedI++) {
                        const TopoDS_Shape& generatedShape = generatedShapes[generatedI];

                        if (generatedShape.ShapeType() >= TopAbs_SHAPE) {
                            continue;
                        }

                        auto& newInfo = *infoMap.at(generatedShape.ShapeType());
                        if (newInfo.type != generatedShape.ShapeType()) {
                            continue;
                        }

                        int generatedShapeIndex = newInfo.find(generatedShape);
                        if (generatedShapeIndex == 0) {
                            continue;
                        }

                        Data::IndexedName generatedShapeIndexedName
                            = Data::IndexedName::fromConst(newInfo.shapetype, generatedShapeIndex);

                        if (getMappedName(generatedShapeIndexedName)) {
                            continue;
                        }

                        generatedNamingMap.add(
                            generatedShape,
                            generatedShapeIndexedName,
                            incomingShapeElementIndexedName,
                            incomingShapeElement,
                            incomingShapeElementMappedNames,
                            incomingShape
                        );

                        std::string otherElementMapName
                            = incomingShape.getMappedName(incomingShapeElementIndexedName).toString();

                        allGeneratedShapes.insert(generatedShapeIndexedName);
                    }
                }
            }
        }

        // The projections of one front name without marks (a far cap split by a seam the refine
        // doesn't join, ops#386) are twins: in twinOrder's order on their source, Index `0`, with
        // the count in DuplicateCount and ORD (none in the maker's order: twinPlaces), as the
        // generated and modified stages' twins (the size rule, I-A2). Named in the loop with their arrival count, so that the stages after
        // see them named; renamed here, the element's other names kept in their order.
        {
            std::vector<std::vector<std::size_t>> twins;
            std::unordered_map<Data::MappedName, std::size_t, Data::MappedNameHasher> twinsOf;
            for (std::size_t i = 0; i < projectedPieces.size(); ++i) {
                auto found = twinsOf.try_emplace(projectedPieces[i].frontName, twins.size());
                if (found.second) {
                    twins.emplace_back();
                }
                twins[found.first->second].push_back(i);
            }
            for (const auto& group : twins) {
                if (group.size() < 2) {
                    continue;
                }
                std::vector<TopoDS_Shape> shapes;
                for (std::size_t i : group) {
                    shapes.push_back(projectedPieces[i].shape);
                }
                bool makerOrder = false;
                bool closed = false;
                const std::vector<std::size_t> order = twinOrder(
                    shapes,
                    {projectedPieces[group.front()].source},
                    frame,
                    &makerOrder,
                    &closed
                );
                const std::vector<TwinPlace> places
                    = twinPlaces(order.size(), !makerOrder, closed);
                for (std::size_t k = 0; k < order.size(); ++k) {
                    const ProjectedPiece& piece = projectedPieces[group[order[k]]];
                    std::vector<std::string> flags = piece.flags;
                    addPlaceFlags(places[k], flags);
                    const Data::MappedName renamed(Data::MappedName::makeEncodedSection(
                        {},
                        std::vector<Data::MappedName> {piece.frontName},
                        std::to_string(static_cast<int>(masterTag)),
                        op,
                        places[k].index,
                        piece.element.getType()[0],
                        places[k].duplicateCount,
                        flags,
                        std::vector<Data::MappedName> {}
                    ));
                    auto names = getElementMappedNames(piece.element);
                    const auto secondNames = getElementAliases(piece.element);
                    ensureElementMap()->erase(piece.element);
                    for (auto& [name, sids] : names) {
                        ensureElementMap()->setElementName(
                            piece.element,
                            name == piece.given ? renamed : name,
                            masterTag,
                            &sids
                        );
                    }
                    for (const Data::MappedName& secondName : secondNames) {
                        addElementAlias(piece.element, secondName);
                    }
                }
            }
        }

        modifiedNamingMap.build();

        std::vector<std::pair<const Data::IndexedName*, std::vector<const Data::MappedName*>>>
            modifiedConnectedElementVector;
        // Counted by name, not by where the name is kept: two faces with one name are one name,
        // which tells no piece apart (ops#431). Only looked up, never iterated.
        std::unordered_map<Data::MappedName, unsigned int, Data::MappedNameHasher>
            allModifiedConnectedElementNames;
        // For OwnHistory, in a shape that doesn't intern its names: made at the first split
        std::unique_ptr<Data::NameTable> plainHistoryTable;

        // NamingMap::Group: pair<std::vector<NamingMapKey>, std::vector<NamingMapValue>>
        for (const auto& modifiedShapeEntry : modifiedNamingMap.getGroups()) {
            if (modifiedShapeEntry.second.size() != 1) {
                continue;
            }

            const NamingMapValue& mapValue = modifiedShapeEntry.second.front();
            const auto& incomingElementMappedNames = mapValue.incomingElementMappedNames;

            auto lowerMapTypeEntry = lowerMapTypes.find(
                modifiedShapeEntry.first.front().newElementName.getType()
            );

            auto upperMapTypeEntry = upperMapTypes.find(
                modifiedShapeEntry.first.front().newElementName.getType()
            );

            if (lowerMapTypeEntry != lowerMapTypes.end() && upperMapTypeEntry != upperMapTypes.end()) {
                ShapeInfo* upperMap = infoMap[upperMapTypeEntry->second];

                // A neighbour named from this element as it was (a dress-up's edge on the
                // face) is no mark: it would write the element's history out once more in
                // every piece's name, which then multiplies per split (ops#640, OwnHistory)
                if (!getInternNames() && !plainHistoryTable) {
                    plainHistoryTable = std::make_unique<Data::NameTable>();
                }
                OwnHistory ownHistory(
                    plainHistoryTable ? *plainHistoryTable : Data::NameTable::instance()
                );
                for (size_t incomingMappedNameIdx = 0;
                     (incomingMappedNameIdx < incomingElementMappedNames.size()
                      && incomingMappedNameIdx < MAXIMUM_REMAPPED_INCOMING_NAMES);
                     incomingMappedNameIdx++) {
                    ownHistory.add(incomingElementMappedNames[incomingMappedNameIdx].first.toString());
                }

                for (const Part::NamingMapKey& elementKey : modifiedShapeEntry.first) {
                    TopTools_IndexedMapOfShape lowerMap;
                    TopExp::MapShapes(elementKey.newElementShape, lowerMapTypeEntry->second, lowerMap);

                    std::unordered_set<Data::MappedName, Data::MappedNameHasher> connectedElementsSet;
                    std::vector<const Data::MappedName*> connectedElements;

                    for (int lowerIdx = 1; lowerIdx <= lowerMap.Extent(); lowerIdx++) {
                        std::vector<const Data::MappedName*> foundNames;
                        const TopoDS_Shape& lowerShape = lowerMap(lowerIdx);
                        auto lowerModifiedShapeMapIterator = includedModifiedNameMap.find(lowerShape);

                        // check to see if the lower element was directly included in one of the
                        // incoming shapes
                        if (lowerModifiedShapeMapIterator != includedModifiedNameMap.end()) {
                            foundNames.push_back(&lowerModifiedShapeMapIterator->second.second);
                        }

                        if (upperMap != nullptr) {
                            const std::vector<int> ancestors
                                = findAncestors(lowerShape, upperMapTypeEntry->second);

                            // One upper name per lower element, to keep names short: of the
                            // ancestors named from another input, the smallest name in
                            // sortNameSet's order, never the first in the result's order of
                            // its faces, which OCCT may store in another order (ops#431)
                            std::vector<const Data::MappedName*> qualifying;
                            for (const int& ancestorIdx : ancestors) {
                                const TopoDS_Shape& ancestor = upperMap->find(ancestorIdx);
                                auto upperModifiedShapeMapIterator = includedModifiedNameMap.find(
                                    ancestor
                                );

                                if (upperModifiedShapeMapIterator != includedModifiedNameMap.end()
                                    && upperModifiedShapeMapIterator->second.first
                                        != mapValue.incomingParentShapeHash) {
                                    qualifying.push_back(&upperModifiedShapeMapIterator->second.second);
                                }
                            }
                            if (!qualifying.empty()) {
                                std::vector<Data::MappedName> sorted;
                                for (const Data::MappedName* name : qualifying) {
                                    sorted.push_back(*name);
                                }
                                sortNameSet(sorted);
                                foundNames.push_back(*std::find_if(
                                    qualifying.begin(),
                                    qualifying.end(),
                                    [&sorted](const Data::MappedName* name) {
                                        return *name == sorted.front();
                                    }
                                ));
                            }
                        }

                        for (const Data::MappedName* foundName : foundNames) {
                            if (foundName != nullptr && connectedElementsSet.count(*foundName) == 0
                                && !ownHistory.holds(foundName->toString())) {
                                connectedElementsSet.insert(*foundName);
                                connectedElements.push_back(foundName);

                                auto allConnectedElementIterator
                                    = allModifiedConnectedElementNames.try_emplace(*foundName, 0);

                                if (!allConnectedElementIterator.second) {
                                    allConnectedElementIterator.first->second += 1;
                                }
                            }
                        }
                    }

                    modifiedConnectedElementVector.emplace_back(
                        &elementKey.newElementName,
                        connectedElements
                    );
                }

                // Each piece's Connected Names that no other piece has. The pieces left without
                // any are told apart by their place among the group's pieces of their type: in
                // twinOrder's order on the source, with the count (the size rule, I-A2), and with
                // ORD unless that is the maker's order (twinPlaces); a lone one `0`, as before.
                std::vector<std::vector<Data::MappedName>> filteredConnectedElementsOf(
                    modifiedConnectedElementVector.size()
                );
                std::map<char, std::vector<std::size_t>> placedMembers;
                for (std::size_t i = 0; i < modifiedConnectedElementVector.size(); ++i) {
                    auto& filtered = filteredConnectedElementsOf[i];
                    for (const Data::MappedName* name : modifiedConnectedElementVector[i].second) {
                        auto allConnectedElementIterator = allModifiedConnectedElementNames.find(*name);

                        if (allConnectedElementIterator != allModifiedConnectedElementNames.end()
                            && allConnectedElementIterator->second == 0) {
                            filtered.push_back(*name);
                        }
                    }
                    if (filtered.empty()) {
                        placedMembers[*modifiedConnectedElementVector[i].first->getType()].push_back(i);
                    }
                    else {
                        sortNameSet(filtered);
                    }
                }
                std::vector<TwinPlace> places(modifiedConnectedElementVector.size());
                for (const auto& [type, indexes] : placedMembers) {
                    std::vector<TopoDS_Shape> shapes;
                    for (std::size_t i : indexes) {
                        shapes.push_back(modifiedShapeEntry.first[i].newElementShape);
                    }
                    bool makerOrder = false;
                    bool closed = false;
                    const std::vector<std::size_t> order = twinOrder(
                        shapes,
                        {mapValue.incomingElementShape},
                        frame,
                        &makerOrder,
                        &closed
                    );
                    const std::vector<TwinPlace> typePlaces
                        = twinPlaces(order.size(), !makerOrder, closed);
                    for (std::size_t k = 0; k < order.size(); ++k) {
                        places[indexes[order[k]]] = typePlaces[k];
                    }
                }

                for (std::size_t entry = 0; entry < modifiedConnectedElementVector.size(); ++entry) {
                    const auto& modifiedConnectedElementEntry = modifiedConnectedElementVector[entry];
                    const std::vector<Data::MappedName>& filteredConnectedElements
                        = filteredConnectedElementsOf[entry];
                    const TwinPlace& place = places[entry];
                    std::vector<std::string> flags {Data::MAPPER_FLAG_MODIFIED};
                    addPlaceFlags(place, flags);

                    // Since indexed names can have multiple MappedNames assigned to them,
                    // we want to make sure we include as many as three of them in the new
                    // ElementMap for reliability sake.
                    for (size_t incomingMappedNameIdx = 0;
                         (incomingMappedNameIdx < incomingElementMappedNames.size()
                          && incomingMappedNameIdx < MAXIMUM_REMAPPED_INCOMING_NAMES);
                         incomingMappedNameIdx++) {
                        Data::MappedName newName {
                            incomingElementMappedNames[incomingMappedNameIdx].first
                        };

                        newName.append(Data::NAME_SECTION_DELIMINATOR);
                        newName.append(
                            Data::MappedName::makeEncodedSection(
                                {},
                                std::vector<Data::MappedName> {},
                                std::to_string(static_cast<int>(masterTag)),
                                op,
                                place.index,
                                modifiedConnectedElementEntry.first->getType()[0],
                                place.duplicateCount,
                                flags,
                                filteredConnectedElements
                            )
                                .c_str()
                        );

                        ensureElementMap()->setElementName(
                            *modifiedConnectedElementEntry.first,
                            newName,
                            masterTag
                        );
                    }
                }

                modifiedConnectedElementVector.clear();
                allModifiedConnectedElementNames.clear();
            }
        }

        // key is the new generated shape, value is a pair where the first value is the `IndexedName`
        // of the key, and the second is the `DecodedMappedSection` associated with the key.
        std::unordered_map<TopoDS_Shape, Data::DecodedMappedSection, ShapeHasher, ShapeHasher>
            namedGeneratedShapes;
        // In the order of the generated groups.
        std::vector<std::pair<std::vector<NamingMapKey>, Data::DecodedMappedSection>>
            delayedGeneratedMap;
        // Per entry of delayedGeneratedMap: the group's first shared source if it is an edge, and
        // its first face source (null if none), for its vertexes' sides (crossingPlaces), and
        // its sources, for its members' order (twinOrder)
        std::vector<std::pair<TopoDS_Shape, TopoDS_Shape>> delayedCrossingSources;
        std::vector<std::vector<TopoDS_Shape>> delayedSources;
        auto sourceShapes = [](const std::vector<NamingMapValue>& sources) {
            std::vector<TopoDS_Shape> shapes;
            for (const NamingMapValue& source : sources) {
                shapes.push_back(source.incomingElementShape);
            }
            return shapes;
        };
        auto crossingSources = [](const std::vector<NamingMapValue>& sources) {
            std::pair<TopoDS_Shape, TopoDS_Shape> result;
            const TopoDS_Shape& first = sources.front().incomingElementShape;
            if (first.IsNull() || first.ShapeType() != TopAbs_EDGE) {
                return result;
            }
            result.first = first;
            for (const NamingMapValue& source : sources) {
                const TopoDS_Shape& shape = source.incomingElementShape;
                if (!shape.IsNull() && shape.ShapeType() == TopAbs_FACE) {
                    result.second = shape;
                    break;
                }
            }
            return result;
        };

        generatedNamingMap.build();

        // NamingMap::Group: pair<std::vector<NamingMapKey>, std::vector<NamingMapValue>>
        for (const auto& generatedShapeEntry : generatedNamingMap.getGroups()) {
            std::vector<Data::MappedName> linkedNames;

            for (const NamingMapValue& generatedInfo : generatedShapeEntry.second) {
                if (generatedInfo.incomingElementMappedNames.size()) {
                    linkedNames.push_back(generatedInfo.incomingElementMappedNames.front().first);
                }
            }

            sortNameSet(linkedNames);

            if (linkedNames.size()) {
                Data::DecodedMappedSection newNameSection;
                size_t generatedShapes = generatedShapeEntry.first.size();

                for (const Data::MappedName& linkedName : linkedNames) {
                    newNameSection.linkedNames.push_back(linkedName.toString());
                }

                // Filled for the whole group before the member loop, so that no member (an
                // already named first one included) decides the others' fields (R8). The type
                // is each member's own (ops#46).
                newNameSection.iterationTag = std::to_string(masterTag);
                newNameSection.opCode = op;
                newNameSection.index = "0";
                newNameSection.duplicateCount = "0";
                newNameSection.mapperFlags = {Data::MAPPER_FLAG_GENERATED};

                // A vertex where an edge crosses a face takes its side into this provisional
                // section too (`naming-class-A.md` M2 (a')): the edges generated from the same
                // sources are then told apart by their end vertexes' names, not by a counter (a
                // hole's rim in two pieces split at its seam vertex). Where a side can't be told
                // for one vertex of the group, none takes one (I-A6).
                const auto [crossedEdge, crossingFace] = crossingSources(generatedShapeEntry.second);
                std::vector<std::string> provisionalSides(generatedShapes);
                if (!crossedEdge.IsNull()) {
                    for (size_t i = 0; i < generatedShapes; i++) {
                        const NamingMapKey& member = generatedShapeEntry.first[i];
                        if (std::strcmp(member.newElementName.getType(), "Vertex") != 0) {
                            continue;
                        }
                        provisionalSides[i]
                            = crossingSide(member.newElementShape, crossedEdge, crossingFace);
                        if (provisionalSides[i].empty()) {
                            provisionalSides.assign(generatedShapes, {});
                            break;
                        }
                    }
                }

                for (size_t i = 0; i < generatedShapes; i++) {
                    const Data::IndexedName& generatedElementName
                        = generatedShapeEntry.first[i].newElementName;
                    const TopoDS_Shape& generatedElementShape
                        = generatedShapeEntry.first[i].newElementShape;

                    if (getMappedName(generatedElementName)) {
                        continue;
                    }

                    newNameSection.elementType = (*generatedElementName.getType());

                    // we put all generated elements in here, even if it was just mapped above.
                    // we do this so we can look up those values later.
                    Data::DecodedMappedSection provisionalSection = newNameSection;
                    if (!provisionalSides[i].empty()) {
                        provisionalSection.index = provisionalSides[i];
                    }
                    namedGeneratedShapes[generatedElementShape] = provisionalSection;
                }

                // if the source shapes create more than one resultant shapes, then wait to map
                // it so we can collect the proper `ConnectedElements`.
                if (generatedShapes == 1) {
                    newNameSection.elementType
                        = (*generatedShapeEntry.first[0].newElementName.getType());
                    if (newNameSection.elementType == 'V' && !crossedEdge.IsNull()) {
                        const TwinPlace place = crossingPlaces(
                            {generatedShapeEntry.first[0].newElementShape},
                            crossedEdge,
                            crossingFace
                        ).front();
                        newNameSection.index = place.index;
                        newNameSection.duplicateCount = place.duplicateCount;
                        if (place.ordered) {
                            newNameSection.mapperFlags.emplace_back(Data::MAPPER_FLAG_ORDERED);
                        }
                    }
                    ensureElementMap()->setElementName(
                        generatedShapeEntry.first[0].newElementName,
                        Data::MappedName(Data::MappedName::makeEncodedSection(newNameSection)),
                        masterTag
                    );
                }
                else if (generatedShapes > 1) {
                    delayedGeneratedMap.emplace_back(generatedShapeEntry.first, newNameSection);
                    delayedCrossingSources.emplace_back(crossedEdge, crossingFace);
                    delayedSources.push_back(sourceShapes(generatedShapeEntry.second));
                }
            }
        }

        std::unordered_map<TopoDS_Shape, std::vector<std::string>, ShapeHasher, ShapeHasher>
            generatedConnectedElementMap;
        std::unordered_multiset<std::string> allGeneratedConnectedElementNames;

        // pair<std::vector<NamingMapKey>, Data::DecodedMappedSection>
        for (std::size_t entryIndex = 0; entryIndex < delayedGeneratedMap.size(); ++entryIndex) {
            const auto& delayedGeneratedEntry = delayedGeneratedMap[entryIndex];
            for (const Part::NamingMapKey& elementKey : delayedGeneratedEntry.first) {
                const Data::IndexedName& elementIndexName = elementKey.newElementName;
                const TopoDS_Shape& elementShape = elementKey.newElementShape;

                if (getMappedName(elementIndexName)) {
                    continue;
                }

                auto lowerMapTypeEntry = lowerMapTypes.find(elementIndexName.getType());

                if (lowerMapTypeEntry != lowerMapTypes.end()) {
                    TopExp_Explorer xp;
                    xp.Init(elementShape, lowerMapTypeEntry->second);

                    for (; xp.More(); xp.Next()) {
                        const TopoDS_Shape& foundSubshape = xp.Current();
                        auto namedGeneratedIterator = namedGeneratedShapes.find(foundSubshape);

                        if (namedGeneratedIterator != namedGeneratedShapes.end()) {
                            std::string encodedMappedSection = Data::MappedName::makeEncodedSection(
                                namedGeneratedIterator->second
                            );

                            generatedConnectedElementMap[elementShape].push_back(encodedMappedSection);
                            allGeneratedConnectedElementNames.insert(encodedMappedSection);

                            continue;
                        }

                        auto namedModifiedIterator = includedModifiedNameMap.find(foundSubshape);

                        if (namedModifiedIterator != includedModifiedNameMap.end()) {
                            std::string foundModifiedName
                                = namedModifiedIterator->second.second.toString();

                            generatedConnectedElementMap[elementShape].push_back(foundModifiedName);
                            allGeneratedConnectedElementNames.insert(foundModifiedName);
                        }
                    }
                }
            }

            // pair<const TopoDS_Shape, std::vector<Data::DecodedMappedSection>>
            for (auto& connectedElementKey : generatedConnectedElementMap) {
                std::vector<std::string> finalConnectedElementsList;

                for (const std::string& connectedElementSection : connectedElementKey.second) {
                    if (allGeneratedConnectedElementNames.count(connectedElementSection) <= 1) {
                        finalConnectedElementsList.push_back(connectedElementSection);
                    }
                }

                sortNameSet(finalConnectedElementsList);
                connectedElementKey.second = finalConnectedElementsList;
            }

            // The members without Connected Names are told apart by their place among the
            // group's members of their type (the type tells types apart, ops#46): in twinOrder's
            // order, with the count (the size rule, I-A2), and with ORD unless that is the
            // maker's order (twinPlaces); a lone one `0`, as before. Vertexes generated along an edge that a face crosses (a hole crossing it
            // twice) are named by their side of the face, `in` and `out` (ops#468), lone ones
            // included: when an edit changes how many there are (the hole's seam leaving the
            // edge or reaching it), a name never passes to the other crossing.
            // A member left alone without Connected Names while others of its type have them
            // keeps the count (`0of1`, twinPlaces' `counted`): its lone `0` is the name the
            // group's member has when the edit leaves it alone (a helix of one turn, a pipe
            // along one edge), so a reference would pass between them silently (batch 4's T1).
            const std::vector<NamingMapKey>& members = delayedGeneratedEntry.first;
            std::map<char, std::vector<std::size_t>> placedMembers;
            std::map<char, std::size_t> membersOfType;
            for (std::size_t i = 0; i < members.size(); ++i) {
                ++membersOfType[*members[i].newElementName.getType()];
                auto it = generatedConnectedElementMap.find(members[i].newElementShape);
                if (it == generatedConnectedElementMap.end() || it->second.empty()) {
                    placedMembers[*members[i].newElementName.getType()].push_back(i);
                }
            }
            std::vector<TwinPlace> places(members.size());
            const auto& [crossedEdge, crossingFace] = delayedCrossingSources[entryIndex];
            for (const auto& [type, indexes] : placedMembers) {
                std::vector<TopoDS_Shape> shapes;
                for (std::size_t i : indexes) {
                    shapes.push_back(members[i].newElementShape);
                }
                bool makerOrder = false;
                bool closed = false;
                const std::vector<std::size_t> order
                    = twinOrder(shapes, delayedSources[entryIndex], frame, &makerOrder, &closed);
                std::vector<TopoDS_Shape> ordered;
                for (std::size_t k : order) {
                    ordered.push_back(shapes[k]);
                }
                const bool counted = membersOfType[type] > indexes.size();
                if (counted && indexes.size() == 1) {
                    // A lone member's order says nothing: its flags (ORD, the closed edge's) are
                    // those of its group's members of its type, as twins of more turns have them
                    std::vector<TopoDS_Shape> all;
                    for (const NamingMapKey& member : members) {
                        if (*member.newElementName.getType() == type) {
                            all.push_back(member.newElementShape);
                        }
                    }
                    twinOrder(all, delayedSources[entryIndex], frame, &makerOrder, &closed);
                }
                const std::vector<TwinPlace> typePlaces = type == 'V' && !crossedEdge.IsNull()
                    ? crossingPlaces(ordered, crossedEdge, crossingFace, closed)
                    : twinPlaces(ordered.size(), !makerOrder, closed, counted);
                for (std::size_t k = 0; k < order.size(); ++k) {
                    places[indexes[order[k]]] = typePlaces[k];
                }
            }

            for (std::size_t i = 0; i < members.size(); ++i) {
                const Data::IndexedName& elementIndexName = members[i].newElementName;
                const TopoDS_Shape& elementShape = members[i].newElementShape;
                Data::DecodedMappedSection elementMappedSection = delayedGeneratedEntry.second;
                std::vector<std::string> connectedElements;
                auto it = generatedConnectedElementMap.find(elementShape);

                if (it != generatedConnectedElementMap.end()) {
                    connectedElements = it->second;
                }

                elementMappedSection.elementType = (*elementIndexName.getType());

                if (connectedElements.size()) {
                    elementMappedSection.connectedElements = connectedElements;
                }
                else {
                    elementMappedSection.index = places[i].index;
                    elementMappedSection.duplicateCount = places[i].duplicateCount;
                    addPlaceFlags(places[i], elementMappedSection.mapperFlags);
                }

                ensureElementMap()->setElementName(
                    elementIndexName,
                    Data::MappedName(Data::MappedName::makeEncodedSection(elementMappedSection)),
                    masterTag
                );
            }

            generatedConnectedElementMap.clear();
            allGeneratedConnectedElementNames.clear();
        }

        // Per element type: the type tells the members of lists of different types apart. Only
        // looked up, never iterated.
        std::map<char, std::unordered_multiset<std::vector<Data::MappedName>, Data::MappedNameHasher>>
            usedUpperNames;
        std::map<char, std::unordered_multiset<std::vector<Data::MappedName>, Data::MappedNameHasher>>
            usedLowerNames;
        std::map<char, std::unordered_multiset<Data::MappedName, Data::MappedNameHasher>>
            usedPartnerNames;
        std::array<ShapeInfo*, 3> topologyMapElementOrder = {&faceInfo, &edgeInfo, &vertexInfo};

        // Now let's map any unmapped shapes with the IsPartner and ancestor method. A pass names
        // faces, then edges, then vertices, so a face named by nothing but its outer wire's edges
        // stays unnamed when those edges get their names only in this pass (UPP). A second pass
        // names what the first left, from the names the first gave; it changes no name (ops#25:
        // one of two coincident pieces of a split face, which has no history).
        //
        // The members of one partner or list (of one type) are twins, told apart by their place
        // among them: Index `0` and `<k>of<n>` in DuplicateCount (the size rule, I-A2), a lone
        // member `0`. An element's partner and lists come only from elements of other types, so
        // each type's lists are collected first and the places given after, per list in the
        // order of the members' places (elementOrderValues), not of their indexes in the result,
        // which follow OCCT's sub-shape order (ops#378: a round hole's bend arcs in a Pipe). An
        // UPP member's place is read on its reference, the first ancestor in the list's name
        // order that isn't a plane; an UPP list named only from planes keeps the result's order.
        // LOW and PRJ members have no reference, and are ordered by their length or area and
        // their coordinates. A list carries ORD only where its order is no key by I-A3
        // (fallbackOrderIsNoKey; `naming-class-A.md` M2 (b)). A member a second pass names from
        // a list the first pass named counts on after it.
        enum class Fallback
        {
            Partner,
            Upper,
            Lower
        };
        struct FallbackName
        {
            int index;
            Fallback kind;
            std::vector<Data::MappedName> names;
            TopoDS_Shape reference;  ///< UPP: the first named ancestor not a plane; else null
        };
        for (int pass = 0; pass < 2; ++pass) {
            bool unnamedLeft = false;
            for (const auto& info : topologyMapElementOrder) {
                std::string stringSubshapeType {info->shapetype};

                auto upperMapTypeEntry = upperMapTypes.find(stringSubshapeType);
                std::vector<FallbackName> fallbackNames;

                for (int mainI = 1; mainI <= info->count(); mainI++) {
                    bool wasMapped = false;
                    const auto& mainElement = info->find(mainI);
                    Data::IndexedName mainElementIndexedName
                        = Data::IndexedName::fromConst(info->shapetype, mainI);

                    if (getMappedName(mainElementIndexedName)) {
                        continue;
                    }

                    for (const auto& incomingShape : shapes) {
                        if (pass > 0) {
                            break;  // the second pass finds no new partner
                        }
                        if (!canMapElement(incomingShape)) {
                            continue;
                        }
                        auto& otherMap = incomingShape._cache->getAncestry(info->type);
                        if (otherMap.empty()) {
                            continue;
                        }
                        for (int otherI = 1; otherI <= otherMap.count(); otherI++) {
                            const auto& incomingElement
                                = otherMap.find(incomingShape._Shape, otherI);

                            if (incomingElement.IsPartner(mainElement)) {
                                Data::IndexedName incomingShapeIndexedName
                                    = Data::IndexedName::fromConst(info->shapetype, otherI);

                                Data::MappedName incomingShapeMapName = incomingShape.getMappedName(
                                    incomingShapeIndexedName
                                );

                                // An input without an element map (e.g. a Part::Plane) still
                                // gives its partner a name, as in the Modified/Generated stage.
                                if (!incomingShapeMapName) {
                                    incomingShapeMapName = Data::MappedName::makeUnmappedName(
                                        {incomingShapeIndexedName.toString()},
                                        incomingShape.Tag,
                                        op,
                                        (*incomingShapeIndexedName.getType())
                                    );
                                }

                                if (incomingShapeMapName
                                    && incomingShape.getInternNames() != getInternNames()) {
                                    incomingShapeMapName
                                        = toMapForm(incomingShapeMapName, getInternNames());
                                }

                                if (incomingShapeMapName) {
                                    fallbackNames.push_back(
                                        {mainI, Fallback::Partner, {incomingShapeMapName}, {}}
                                    );
                                    wasMapped = true;
                                    break;
                                }
                            }
                        }
                    }

                    if (!wasMapped && upperMapTypeEntry != upperMapTypes.end()) {
                        std::vector<Data::MappedName> linkedUpperNames;
                        std::vector<std::pair<Data::MappedName, TopoDS_Shape>> namedAncestors;
                        auto linkAncestorNames = [&](TopAbs_ShapeEnum ancestorType) {
                            for (const auto& ancestor :
                                 findAncestorsShapes(mainElement, ancestorType)) {
                                Data::IndexedName ancestorIndexName = Data::IndexedName::fromConst(
                                    shapeName(ancestorType).c_str(),
                                    findShape(ancestor)
                                );
                                Data::MappedName ancestorMappedName
                                    = getMappedName(ancestorIndexName);

                                if (ancestorMappedName
                                    && std::find(
                                           linkedUpperNames.begin(),
                                           linkedUpperNames.end(),
                                           ancestorMappedName
                                       ) == linkedUpperNames.end()) {
                                    linkedUpperNames.push_back(ancestorMappedName);
                                    namedAncestors.emplace_back(ancestorMappedName, ancestor);
                                }
                            }
                        };

                        linkAncestorNames(upperMapTypeEntry->second);

                        // A vertex without a named face (a result without faces, or a free edge's
                        // end) is named from its edges, as V1 does (ops#21).
                        auto secondUpperMapTypeEntry = secondUpperMapTypes.find(stringSubshapeType);
                        if (linkedUpperNames.empty()
                            && secondUpperMapTypeEntry != secondUpperMapTypes.end()) {
                            linkAncestorNames(secondUpperMapTypeEntry->second);
                        }

                        sortNameSet(linkedUpperNames);

                        if (linkedUpperNames.size()) {
                            // The list's reference: the ancestor of its first name that isn't
                            // a plane, chosen by name, never by the result's sub-shape order. A
                            // plane OCCT builds for a sketch's face has its axes along the
                            // world's whatever the sketch's turn, so on it the order would be
                            // the world's (fork PR 355 round 3). A list named only from planes
                            // has no reference and keeps the result's order, as before ops#378:
                            // any key on a plane or on the shape's coordinates swaps such a pair
                            // under a turn of the whole model (fork PR 355 round 4)
                            TopoDS_Shape reference;
                            for (const auto& listName : linkedUpperNames) {
                                const auto named = std::find_if(
                                    namedAncestors.begin(),
                                    namedAncestors.end(),
                                    [&listName](const auto& entry) {
                                        return entry.first == listName;
                                    }
                                );
                                if (named == namedAncestors.end()) {
                                    continue;
                                }
                                const TopoDS_Shape& ancestor = named->second;
                                if (ancestor.ShapeType() != TopAbs_FACE
                                    || BRepAdaptor_Surface(TopoDS::Face(ancestor), Standard_False)
                                            .GetType()
                                        != GeomAbs_Plane) {
                                    reference = ancestor;
                                    break;
                                }
                            }
                            fallbackNames.push_back(
                                {mainI, Fallback::Upper, std::move(linkedUpperNames), reference}
                            );
                            continue;
                        }

                        auto lowerMapTypeEntry = lowerMapTypes.find(stringSubshapeType);

                        if (lowerMapTypeEntry != lowerMapTypes.end()) {
                            std::vector<Data::MappedName> linkedLowerNames;

                            TopExp_Explorer xp;
                            if (stringSubshapeType == "Face") {
                                // just explore thru the outer wire of a face.
                                xp.Init(
                                    BRepTools::OuterWire(TopoDS::Face(mainElement)),
                                    lowerMapTypeEntry->second
                                );
                            }
                            else {
                                xp.Init(mainElement, lowerMapTypeEntry->second);
                            }

                            for (; xp.More(); xp.Next()) {
                                Data::IndexedName lowerSubshapeIndexName;
                                TopoDS_Shape foundLowerSubshape = xp.Current();
                                ShapeInfo*& lowerSubshapeInfo
                                    = infoMap.at(lowerMapTypeEntry->second);

                                if (lowerSubshapeInfo->type == lowerMapTypeEntry->second) {
                                    lowerSubshapeIndexName = Data::IndexedName::fromConst(
                                        shapeName(lowerMapTypeEntry->second).c_str(),
                                        lowerSubshapeInfo->find(foundLowerSubshape)
                                    );
                                }

                                if (lowerSubshapeIndexName) {
                                    Data::MappedName lowerSubshapeName = getMappedName(
                                        lowerSubshapeIndexName
                                    );

                                    if (lowerSubshapeName
                                        && std::find(
                                               linkedLowerNames.begin(),
                                               linkedLowerNames.end(),
                                               lowerSubshapeName
                                           ) == linkedLowerNames.end()) {
                                        linkedLowerNames.push_back(lowerSubshapeName);
                                    }
                                }
                            }

                            sortNameSet(linkedLowerNames);

                            if (linkedLowerNames.size()) {
                                fallbackNames.push_back(
                                    {mainI, Fallback::Lower, std::move(linkedLowerNames), {}}
                                );
                                continue;
                            }
                        }
                    }

                    if (!wasMapped) {
                        unnamedLeft = true;  // named neither by a partner nor by UPP or LOW
                    }
                }

                // The members of each partner or list, in the result's order of their first
                // member; the lists' order decides no index.
                std::vector<std::vector<std::size_t>> lists;
                std::array<std::unordered_map<std::vector<Data::MappedName>, std::size_t, Data::MappedNameHasher>, 3>
                    listIndex;
                for (std::size_t i = 0; i < fallbackNames.size(); ++i) {
                    auto& lookup = listIndex[static_cast<std::size_t>(fallbackNames[i].kind)];
                    auto found = lookup.try_emplace(fallbackNames[i].names, lists.size());
                    if (found.second) {
                        lists.emplace_back();
                    }
                    lists[found.first->second].push_back(i);
                }

                const char type = *info->shapetype;
                for (auto& list : lists) {
                    const FallbackName& first = fallbackNames[list.front()];
                    const bool resultOrder = first.kind == Fallback::Upper
                        && first.reference.IsNull();  // named only from planes
                    bool ordered = false;
                    if (list.size() > 1 && !resultOrder) {
                        std::vector<OrderValues> keys;
                        keys.reserve(list.size());
                        for (std::size_t i : list) {
                            keys.push_back(elementOrderValues(
                                info->find(fallbackNames[i].index),
                                fallbackNames[i].reference,
                                frame
                            ));
                        }
                        const std::vector<std::vector<long>> ranks = rankByGaps(keys);
                        std::vector<std::size_t> order(list.size());
                        std::iota(order.begin(), order.end(), 0);
                        // Stable: coincident members keep the result's order.
                        std::stable_sort(
                            order.begin(),
                            order.end(),
                            [&ranks](std::size_t left, std::size_t right) {
                                return ranks[left] < ranks[right];
                            }
                        );
                        std::vector<std::size_t> sorted;
                        sorted.reserve(list.size());
                        for (std::size_t k : order) {
                            sorted.push_back(list[k]);
                        }
                        list = std::move(sorted);
                        ordered = fallbackOrderIsNoKey(keys, ranks, order, first.reference);
                    }

                    // The members named before from the list's partner or names (an earlier
                    // pass's), and with this list's, how many there are
                    std::size_t before = 0;
                    switch (first.kind) {
                        case Fallback::Partner:
                            before = usedPartnerNames[type].count(first.names.front());
                            break;
                        case Fallback::Upper:
                            before = usedUpperNames[type].count(first.names);
                            break;
                        case Fallback::Lower:
                            before = usedLowerNames[type].count(first.names);
                            break;
                    }
                    const std::size_t count = before + list.size();

                    for (std::size_t position = 0; position < list.size(); ++position) {
                        const FallbackName& fallback = fallbackNames[list[position]];
                        const char* flag = nullptr;
                        switch (fallback.kind) {
                            case Fallback::Partner:
                                usedPartnerNames[type].insert(fallback.names.front());
                                flag = Data::MAPPER_FLAG_PROJECTION;
                                break;
                            case Fallback::Upper:
                                usedUpperNames[type].insert(fallback.names);
                                flag = Data::MAPPER_FLAG_UPPER;
                                break;
                            case Fallback::Lower:
                                usedLowerNames[type].insert(fallback.names);
                                flag = Data::MAPPER_FLAG_LOWER;
                                break;
                        }
                        std::vector<std::string> flags {flag};
                        if (count > 1 && ordered) {
                            flags.emplace_back(Data::MAPPER_FLAG_ORDERED);
                        }
                        Data::MappedName newName = Data::MappedName(
                            Data::MappedName::makeEncodedSection(
                                {},
                                fallback.names,
                                std::to_string(static_cast<int>(masterTag)),
                                op,
                                "0",
                                type,
                                count > 1 ? placeAmong(before + position, count) : "0",
                                flags
                            )
                        );
                        ensureElementMap()->setElementName(
                            Data::IndexedName::fromConst(info->shapetype, fallback.index),
                            newName,
                            masterTag
                        );
                    }
                }
            }
            if (!unnamedLeft) {
                break;
            }
        }

        nameSecond(*this, mapper, shapes, op, masterTag);
    }

    return *this;
}

namespace
{
void addShapesToBuilder(const std::vector<TopoShape>& shapes, BRep_Builder& builder, TopoDS_Compound& comp)
{
    int count = 0;
    for (auto& topoShape : shapes) {
        if (topoShape.isNull()) {
            FC_WARN("Null input shape");  // NOLINT
            continue;
        }
        builder.Add(comp, topoShape.getShape());
        ++count;
    }
    if (count == 0) {
        FC_THROWM(NullShapeException, "Null shape");
    }
}
}  // namespace

// TODO: Can this be consolidated with getSubShape()?  Empty Parm Logic is a little different.
TopoShape TopoShape::getSubTopoShape(const char* Type, bool silent) const
{
    if (!Type || !Type[0]) {
        switch (shapeType(true)) {
            case TopAbs_COMPOUND:
            case TopAbs_COMPSOLID:
                if (countSubShapes(TopAbs_SOLID) == 1) {
                    return getSubTopoShape(TopAbs_SOLID, 1);
                }
                if (countSubShapes(TopAbs_SHELL) == 1) {
                    return getSubTopoShape(TopAbs_SHELL, 1);
                }
                if (countSubShapes(TopAbs_FACE) == 1) {
                    return getSubTopoShape(TopAbs_FACE, 1);
                }
                if (countSubShapes(TopAbs_WIRE) == 1) {
                    return getSubTopoShape(TopAbs_WIRE, 1);
                }
                if (countSubShapes(TopAbs_EDGE) == 1) {
                    return getSubTopoShape(TopAbs_EDGE, 1);
                }
                if (countSubShapes(TopAbs_VERTEX) == 1) {
                    return getSubTopoShape(TopAbs_VERTEX, 1);
                }
                break;
            default:
                break;
        }
        return *this;
    }

    Data::MappedElement mapped = getElementName(Type);
    if (!mapped.index && boost::starts_with(Type, elementMapPrefix())) {
        if (!silent) {
            FC_THROWM(Base::CADKernelError, "Mapped element not found: " << Type);
        }
        return TopoShape(getHistoryAlgorithm());
    }
    auto res = shapeTypeAndIndex(mapped.index);
    if (res.second <= 0) {
        if (!silent) {
            FC_THROWM(Base::ValueError, "Invalid shape name " << (Type ? Type : ""));
        }
        return TopoShape(getHistoryAlgorithm());
    }
    return getSubTopoShape(res.first, res.second, silent);
}

// TODO: Can this be consolidated with getSubShape()?  We use ancestry; other uses current shape.
TopoShape TopoShape::getSubTopoShape(TopAbs_ShapeEnum type, int idx, bool silent) const
{
    if (isNull()) {
        if (!silent) {
            FC_THROWM(NullShapeException, "null shape");
        }
        return TopoShape(getHistoryAlgorithm());
    }
    if (idx <= 0) {
        if (!silent) {
            FC_THROWM(Base::ValueError, "Invalid shape index " << idx);
        }
        return TopoShape(getHistoryAlgorithm());
    }
    if (type < 0 || type > TopAbs_SHAPE) {
        if (!silent) {
            FC_THROWM(Base::ValueError, "Invalid shape type " << type);
        }
        return TopoShape(getHistoryAlgorithm());
    }
    initCache();
    auto& shapeMap = _cache->getAncestry(type);
    if (idx > shapeMap.count()) {
        if (!silent) {
            FC_THROWM(Base::IndexError, "Shape index " << idx << " out of bound " << shapeMap.count());
        }
        return TopoShape(getHistoryAlgorithm());
    }

    return shapeMap.getTopoShape(*this, idx);
}

TopoShape& TopoShape::makeElementEvolve(
    const TopoShape& spine,
    const TopoShape& profile,
    JoinType join,
    CoordinateSystem axeProf,
    MakeSolid solid,
    Spine profOnSpine,
    double tol,
    const char* op
)
{
    if (!op) {
        op = Part::OpCodes::Evolve;
    }
    if (tol == 0.0) {
        tol = 1e-6;
    }

    GeomAbs_JoinType joinType;
    switch (join) {
        case JoinType::tangent:
            joinType = GeomAbs_Tangent;
            break;
        case JoinType::intersection:
            joinType = GeomAbs_Intersection;
            break;
        default:
            joinType = GeomAbs_Arc;
            break;
    }

    TopoDS_Shape spineShape;
    if (spine.countSubShapes(TopAbs_FACE) > 0) {
        spineShape = spine.getSubShape(TopAbs_FACE, 1);
    }
    else if (spine.countSubShapes(TopAbs_WIRE) > 0) {
        spineShape = spine.getSubShape(TopAbs_WIRE, 1);
    }
    else if (spine.countSubShapes(TopAbs_EDGE) > 0) {
        spineShape = BRepBuilderAPI_MakeWire(TopoDS::Edge(spine.getSubShape(TopAbs_EDGE, 1))).Wire();
    }
    if (spineShape.IsNull() || !BRepBuilderAPI_FindPlane(spineShape).Found()) {
        FC_THROWM(Base::CADKernelError, "Expect the spine to be a planar wire or face");
    }

    TopoDS_Shape profileShape;
    if (profile.countSubShapes(TopAbs_FACE) > 0 || profile.countSubShapes(TopAbs_WIRE) > 0) {
        profileShape = profile.getSubShape(TopAbs_WIRE, 1);
    }
    else if (profile.countSubShapes(TopAbs_EDGE) > 0) {
        profileShape
            = BRepBuilderAPI_MakeWire(TopoDS::Edge(profile.getSubShape(TopAbs_EDGE, 1))).Wire();
    }
    if (profileShape.IsNull() || !BRepBuilderAPI_FindPlane(profileShape).Found()) {
        if (profileShape.IsNull() || profile.countSubShapes(TopAbs_EDGE) > 1
            || !profile.getSubTopoShape(TopAbs_EDGE, 1).isLinearEdge()) {
            FC_THROWM(Base::CADKernelError, "Expect the profile to be a planar wire or a face or a line");
        }
    }
    if (spineShape.ShapeType() == TopAbs_FACE) {
        BRepOffsetAPI_MakeEvolved maker(
            TopoDS::Face(spineShape),
            TopoDS::Wire(profileShape),
            joinType,
            axeProf == CoordinateSystem::global ? Standard_True : Standard_False,
            solid == MakeSolid::makeSolid ? Standard_True : Standard_False,
            profOnSpine == Spine::on ? Standard_True : Standard_False,
            tol
        );
        return makeElementShape(maker, {spine, profile}, op);
    }
    else {
        BRepOffsetAPI_MakeEvolved maker(
            TopoDS::Wire(spineShape),
            TopoDS::Wire(profileShape),
            joinType,
            axeProf == CoordinateSystem::global ? Standard_True : Standard_False,
            solid == MakeSolid::makeSolid ? Standard_True : Standard_False,
            profOnSpine == Spine::on ? Standard_True : Standard_False,
            tol
        );
        return makeElementShape(maker, {spine, profile}, op);
    }
}

TopoShape& TopoShape::makeElementRuledSurface(
    const std::vector<TopoShape>& shapes,
    int orientation,
    const char* op
)
{
    if (!op) {
        op = Part::OpCodes::RuledSurface;
    }

    if (shapes.size() != 2) {
        FC_THROWM(Base::CADKernelError, "Wrong number of input shapes");
    }

    std::vector<TopoShape> curves(2);
    int i = 0;
    for (auto& s : shapes) {
        if (s.isNull()) {
            FC_THROWM(NullShapeException, "Null input shape");
        }
        auto type = s.shapeType();
        if (type == TopAbs_WIRE || type == TopAbs_EDGE) {
            curves[i++] = s;
            continue;
        }
        auto countOfWires = s.countSubShapes(TopAbs_WIRE);
        if (countOfWires > 1) {
            curves[i++] = s.getSubTopoShape(TopAbs_WIRE, 1);
            continue;
        }
        auto countOfEdges = s.countSubShapes(TopAbs_EDGE);
        if (countOfEdges == 0) {
            FC_THROWM(Base::CADKernelError, "Input shape has no edge");
        }
        if (countOfEdges == 1) {
            curves[i++] = s.getSubTopoShape(TopAbs_EDGE, 1);
            continue;
        }
        curves[i] = s.makeElementWires();
        if (curves[i].isNull()) {
            FC_THROWM(NullShapeException, "Null input shape");
        }
        if (curves[i].shapeType() != TopAbs_WIRE) {
            FC_THROWM(Base::CADKernelError, "Input shape forms more than one wire");
        }
        ++i;
    }

    if (curves[0].shapeType() != curves[1].shapeType()) {
        for (auto& curve : curves) {
            if (curve.shapeType() == TopAbs_EDGE) {
                curve = curve.makeElementWires();
            }
        }
    }

    auto& S1 = curves[0];
    auto& S2 = curves[1];
    bool isWire = S1.shapeType() == TopAbs_WIRE;

    // https://forum.freecad.org/viewtopic.php?f=8&t=24052
    //
    // if both shapes are sub-elements of one common shape then the fill
    // algorithm leads to problems if the shape has set a placement. The
    // workaround is to copy the sub-shape
    S1.setTransform(S1.getTransform());
    S2.setTransform(S2.getTransform());

    if (orientation == 0) {
        // Automatic
        Handle(Adaptor3d_HCurve) a1;
        Handle(Adaptor3d_HCurve) a2;
        if (!isWire) {
            BRepAdaptor_HCurve adapt1(TopoDS::Edge(S1.getShape()));
            BRepAdaptor_HCurve adapt2(TopoDS::Edge(S2.getShape()));
            a1 = new BRepAdaptor_HCurve(adapt1);
            a2 = new BRepAdaptor_HCurve(adapt2);
        }
        else {
            BRepAdaptor_HCompCurve adapt1(TopoDS::Wire(S1.getShape()));
            BRepAdaptor_HCompCurve adapt2(TopoDS::Wire(S2.getShape()));
            a1 = new BRepAdaptor_HCompCurve(adapt1);
            a2 = new BRepAdaptor_HCompCurve(adapt2);
        }

        if (!a1.IsNull() && !a2.IsNull()) {
            // get end points of 1st curve
            gp_Pnt p1 = a1->Value(0.9 * a1->FirstParameter() + 0.1 * a1->LastParameter());
            gp_Pnt p2 = a1->Value(0.1 * a1->FirstParameter() + 0.9 * a1->LastParameter());
            if (S1.getShape().Orientation() == TopAbs_REVERSED) {
                std::swap(p1, p2);
            }

            // get end points of 2nd curve
            gp_Pnt p3 = a2->Value(0.9 * a2->FirstParameter() + 0.1 * a2->LastParameter());
            gp_Pnt p4 = a2->Value(0.1 * a2->FirstParameter() + 0.9 * a2->LastParameter());
            if (S2.getShape().Orientation() == TopAbs_REVERSED) {
                std::swap(p3, p4);
            }

            // Form two triangles (P1,P2,P3) and (P4,P3,P2) and check their normals.
            // If the dot product is negative then it's assumed that the resulting face
            // is twisted, hence the 2nd edge is reversed.
            gp_Vec v1(p1, p2);
            gp_Vec v2(p1, p3);
            gp_Vec n1 = v1.Crossed(v2);

            gp_Vec v3(p4, p3);
            gp_Vec v4(p4, p2);
            gp_Vec n2 = v3.Crossed(v4);

            if (n1.Dot(n2) < 0) {
                S2.setShape(S2.getShape().Reversed(), false);
            }
        }
    }
    else if (orientation == 2) {
        // Reverse
        S2.setShape(S2.getShape().Reversed(), false);
    }

    TopoDS_Shape ruledShape;
    if (!isWire) {
        ruledShape = BRepFill::Face(TopoDS::Edge(S1.getShape()), TopoDS::Edge(S2.getShape()));
    }
    else {
        ruledShape = BRepFill::Shell(TopoDS::Wire(S1.getShape()), TopoDS::Wire(S2.getShape()));
    }

    // Both BRepFill::Face() and Shell() modifies the original input edges
    // without any API to provide relationship to the output edges. So we have
    // to use searchSubShape() to build the relationship by ourselves.

    TopoShape res(getHistoryAlgorithm(), ruledShape.Located(TopLoc_Location()));
    std::vector<TopoShape> edges;
    for (const auto& c : curves) {
        for (const auto& e : c.getSubTopoShapes(TopAbs_EDGE)) {
            auto found = res.findSubShapesWithSharedVertex(e);
            if (found.size() > 0) {
                found.front().resetElementMap(e.elementMap());
                edges.push_back(found.front());
            }
        }
    }
    // Use empty mapper and let makeShapeWithElementMap name the created surface with lower
    // elements.
    return makeShapeWithElementMap(res.getShape(), Mapper(), edges, op);
}

TopoShape& TopoShape::makeElementCompound(
    const std::vector<TopoShape>& shapes,
    const char* op,
    SingleShapeCompoundCreationPolicy policy,
    ElementMapPolicy elementMapPolicy
)
{
    if (policy == SingleShapeCompoundCreationPolicy::returnShape && shapes.size() == 1) {
        *this = shapes[0];
        if (elementMapPolicy == ElementMapPolicy::Drop) {
            dropElementNaming();
        }
        return *this;
    }

    BRep_Builder builder;
    TopoDS_Compound comp;
    builder.MakeCompound(comp);

    if (shapes.empty()) {
        setShape(comp, false);
        if (elementMapPolicy == ElementMapPolicy::Drop) {
            dropElementNaming();
        }
        return *this;
    }
    addShapesToBuilder(shapes, builder, comp);
    setShape(comp, false);

    if (elementMapPolicy == ElementMapPolicy::Drop) {
        dropElementNaming();
    }
    else {
        initCache();
        mapSubElement(shapes, op);
    }
    return *this;
}

static std::vector<TopoShape> prepareProfiles(const std::vector<TopoShape>& shapes, size_t offset = 0)
{
    std::vector<TopoShape> ret;
    for (size_t i = offset; i < shapes.size(); ++i) {
        auto shape = shapes[i];
        if (shape.isNull()) {
            FC_THROWM(NullShapeException, "Null input shape");
        }
        if (shape.countSubShapes(TopAbs_FACE) == 1) {
            shape = shape.getSubTopoShape(TopAbs_FACE, 1).splitWires();
        }
        else if (shape.countSubShapes(TopAbs_WIRE) == 0 && shape.countSubShapes(TopAbs_EDGE) > 0) {
            shape = shape.makeElementWires();
        }

        if (shape.countSubShapes(TopAbs_WIRE) == 1) {
            ret.push_back(shape.getSubTopoShape(TopAbs_WIRE, 1));
            continue;
        }
        else if (shape.countSubShapes(TopAbs_VERTEX) == 1) {
            ret.push_back(shape.getSubTopoShape(TopAbs_VERTEX, 1));
            continue;
        }

        FC_THROWM(Base::CADKernelError, "Profile shape is not a single vertex, edge, wire nor face.");
    }
    if (ret.empty()) {
        FC_THROWM(Base::CADKernelError, "No profile");
    }
    return ret;
}

namespace
{
// A sweep's ends, corners and lateral edges (ops#375). MakePipeShell reports the edges and
// vertices of the sections it places at the spine's vertices (the start and end wires, and the
// wire at each corner) as generated from those vertices, so a square's four start edges were all
// `<spine vertex>;SWP;<n>;E;GEN`, told apart only by the counter n, in the wire's order. A
// profile edit that adds an edge before another (a chamfer at a corner) shifted the counters, and
// references on start, corner and end edges moved silently to a neighbour.
// - Ends. As in a PartDesign Pipe (ops#351, FeaturePipe.cpp's MapperPipeShellEnds): one end
//   wire's edges and vertices are the first section's modified (its own names), the other's the
//   last section's projected (`PRJ`). The end that keeps the first section's names is the one
//   behind its plane: the shell's start when the spine runs along the plane's normal where it
//   meets the section, its end when the spine runs against it (fork PR 352 round 3). The normal
//   is the plane's, turned towards the section's own Z axis (a sketch's normal), so the rule
//   holds wherever the profile sits on the spine and whichever way the spine is drawn. Turning
//   the profile over (reversing its placement's Z) swaps the ends' names: no rule can hold both
//   that and a reversed spine without a fixed direction in space, which a spine turned across
//   it would swap instead (ops repo notes\ops375-sweep-end-names.md, round 3). Earlier
//   rounds gave the profile's names to the end it lies at, which an interior profile has none
//   of: it handed them to the nearer end, and moving it across the spine's middle swapped the
//   ends (round 1); then the ends there were named after the spine's end vertices (round 2),
//   and an edit taking the profile across the pipe's 3D tolerance from an end renamed them all,
//   and references broke; reversing the spine swapped them.
//   When that rule can't tell (a point section, a profile without a plane, or one whose plane
//   holds the spine's tangent), round 2's applies: the profile's names to the end it lies at,
//   within the 3D tolerance; otherwise the end wires are generated from the spine's end
//   vertices, and from the section elements whose side faces or lateral edges they bound (an
//   end edge named after its spine vertex and profile edge, an end vertex after its spine
//   vertex and profile vertex; from the spine vertex alone a counter told them apart, and a
//   chamfer on the profile moved them silently).
// - Corners. The spine's other vertices generate no edges or vertices, so the edges at a corner
//   are named after the side faces they bound (`UPP`), whose names hold the spine's edge and the
//   profile's. Faces keep their history: a round corner's faces are the profile edges' too.
// - Lateral edges (a section vertex swept along one leg) are also generated from the spine edge
//   (or round corner's vertex) whose side faces they bound, so each is named after its section
//   vertex and that spine element, as a side face is after its profile edge and spine edge.
//   MakePipeShell reports them as generated from the section vertex alone, and they were told
//   apart by leg order, the first leg's taking the start vertex's name once there were two legs:
//   adding a leg at the far end, or deleting the last, moved references silently (fork PR 352
//   round 1).
class MapperSweepEnds: public MapperMaker
{
public:
    /// \a spine is the spine as given and as a wire, last (their vertices may differ),
    /// \a sections the sections added to \a pipe, a wire or a vertex each, \a tolerance the
    /// pipe's 3D tolerance. Built before MakeSolid(), after which a point section's ends are
    /// null.
    MapperSweepEnds(
        BRepOffsetAPI_MakePipeShell& pipe,
        const std::vector<TopoDS_Shape>& spine,
        const std::vector<TopoShape>& sections,
        double tolerance
    )
        : MapperMaker(pipe)
    {
        for (const TopoDS_Shape& shape : spine) {
            TopExp::MapShapes(shape, TopAbs_VERTEX, spineVertices);
            TopExp::MapShapes(shape, TopAbs_EDGE, spineEdges);
        }
        // A section's vertex keeps the edges it sweeps, should a section share it with the spine
        for (const TopoShape& section : sections) {
            TopExp::MapShapes(section.getShape(), TopAbs_VERTEX, sectionVertices);
            TopExp::MapShapes(section.getShape(), TopAbs_EDGE, sectionEdges);
        }
        for (int i = 1; i <= sectionVertices.Extent(); ++i) {
            for (const TopoDS_Shape& element : pipe.Generated(sectionVertices(i))) {
                if (element.ShapeType() == TopAbs_EDGE) {
                    laterals.Add(element);
                }
            }
        }
        const TopoDS_Shape& first = sections.front().getShape();
        const TopoDS_Shape& last = sections.back().getShape();
        TopTools_IndexedMapOfShape startElements;
        TopTools_IndexedMapOfShape endElements;
        if (!pipe.FirstShape().IsNull()) {
            TopExp::MapShapes(pipe.FirstShape(), startElements);
        }
        if (!pipe.LastShape().IsNull()) {
            TopExp::MapShapes(pipe.LastShape(), endElements);
        }
        // A point section is an end's apex, wherever the other sections' planes face
        const bool point = std::ranges::any_of(sections, [](const TopoShape& section) {
            return section.getShape().ShapeType() == TopAbs_VERTEX;
        });
        std::optional<bool> reversed;
        if (!point) {
            reversed = againstNormal(TopoDS::Wire(spine.back()), first);
        }
        if (!reversed) {
            double kept = distanceTo(first, pipe.FirstShape());
            double swapped = distanceTo(first, pipe.LastShape());
            const double atOwnEnd = std::min(kept, swapped);
            // One profile: its distances alone (the two sections' terms would be the same on
            // both sides, and nothing would ever swap)
            if (!last.IsSame(first)) {
                kept += distanceTo(last, pipe.LastShape());
                swapped += distanceTo(last, pipe.FirstShape());
            }
            reversed = swapped + Precision::Confusion() < kept;
            if (atOwnEnd > tolerance) {
                for (const TopTools_IndexedMapOfShape* end : {&startElements, &endElements}) {
                    for (int i = 1; i <= end->Extent(); ++i) {
                        const TopAbs_ShapeEnum type = end->FindKey(i).ShapeType();
                        if (type == TopAbs_EDGE || type == TopAbs_VERTEX) {
                            spineEndElements.Add(end->FindKey(i));
                        }
                    }
                }
                return;
            }
        }
        const TopTools_IndexedMapOfShape& own = *reversed ? endElements : startElements;
        const TopTools_IndexedMapOfShape& other = *reversed ? startElements : endElements;
        bindEnds(pipe, first, own, nullptr, starts);
        // With a closed spine the shell ends where it starts: those elements keep the first
        // section's names
        bindEnds(pipe, last, other, &own, ends);
    }

    const std::vector<TopoDS_Shape>& modified(const TopoDS_Shape& s) const override
    {
        MapperMaker::modified(s);
        if (const TopTools_ListOfShape* elements = starts.Seek(s)) {
            for (const TopoDS_Shape& element : *elements) {
                _res.push_back(element);
            }
        }
        return _res;
    }

    const std::vector<TopoDS_Shape>& generated(const TopoDS_Shape& s) const override
    {
        MapperMaker::generated(s);
        if (spineVertices.Contains(s) && !sectionVertices.Contains(s)) {
            std::erase_if(_res, [this](const TopoDS_Shape& element) {
                return (element.ShapeType() == TopAbs_EDGE || element.ShapeType() == TopAbs_VERTEX)
                    && !spineEndElements.Contains(element);
            });
        }
        if (spineVertices.Contains(s) || spineEdges.Contains(s)) {
            // The lateral edges that bound the side faces this spine element generated
            addBounding(TopAbs_FACE, TopAbs_EDGE, laterals);
        }
        if (spineEndElements.IsEmpty()) {
            return _res;
        }
        // Away from the profile, the end wires' elements are generated from their spine end
        // vertex and from the section element they bound
        if (spineVertices.Contains(s)) {
            // The end wire's vertices, which MakePipeShell reports from no spine vertex
            addBounding(TopAbs_EDGE, TopAbs_VERTEX, spineEndElements);
        }
        else if (sectionEdges.Contains(s)) {
            // The end edges that bound this section edge's side faces
            addBounding(TopAbs_FACE, TopAbs_EDGE, spineEndElements);
        }
        else if (sectionVertices.Contains(s)) {
            // The end vertices that end this section vertex's lateral edges
            addBounding(TopAbs_EDGE, TopAbs_VERTEX, spineEndElements);
        }
        return _res;
    }

    const std::vector<TopoDS_Shape>& projected(const TopoDS_Shape& s) const override
    {
        _res.clear();
        if (const TopTools_ListOfShape* elements = ends.Seek(s)) {
            for (const TopoDS_Shape& element : *elements) {
                _res.push_back(element);
            }
        }
        return _res;
    }

private:
    /// Adds to the result the elements of type \a lower in \a among that bound its elements of
    /// type \a upper
    void addBounding(
        TopAbs_ShapeEnum upper,
        TopAbs_ShapeEnum lower,
        const TopTools_IndexedMapOfShape& among
    ) const
    {
        TopTools_IndexedMapOfShape bounding;
        for (const TopoDS_Shape& element : _res) {
            if (element.ShapeType() == upper) {
                TopExp::MapShapes(element, lower, bounding);
            }
        }
        for (int i = 1; i <= bounding.Extent(); ++i) {
            const TopoDS_Shape& element = bounding(i);
            if (among.Contains(element)
                && std::ranges::none_of(_res, [&](const TopoDS_Shape& found) {
                       return found.IsSame(element);
                   })) {
                _res.push_back(element);
            }
        }
    }

    /// Whether \a spine runs against the normal of \a section's plane where it passes nearest
    /// the section's centre, the normal turned towards the section's Z axis (its placement's,
    /// a sketch's normal); none when the section has no plane, its plane holds that Z axis or
    /// the spine's tangent there
    static std::optional<bool> againstNormal(const TopoDS_Wire& spine, const TopoDS_Shape& section)
    {
        TopExp_Explorer firstEdge(section, TopAbs_EDGE);
        if (!firstEdge.More()) {
            return std::nullopt;
        }
        BRepBuilderAPI_FindPlane findPlane(section);
        if (!findPlane.Found()) {
            return std::nullopt;
        }
        gp_Dir normal = findPlane.Plane()->Axis().Direction();
        const gp_Dir axis = gp::DZ().Transformed(firstEdge.Current().Location().Transformation());
        const double facing = normal.Dot(axis);
        if (std::abs(facing) < 0.5) {
            return std::nullopt;
        }
        if (facing < 0) {
            normal.Reverse();
        }
        GProp_GProps properties;
        BRepGProp::LinearProperties(section, properties);
        const TopoDS_Vertex centre = BRepBuilderAPI_MakeVertex(properties.CentreOfMass());
        // The nearest edge, the earlier one along the spine on a tie (a vertex between two)
        double nearest = std::numeric_limits<double>::infinity();
        gp_Vec tangent;
        for (BRepTools_WireExplorer it(spine); it.More(); it.Next()) {
            const TopoDS_Edge& edge = it.Current();
            BRepExtrema_DistShapeShape distance(centre, edge);
            if (!distance.IsDone() || distance.NbSolution() == 0
                || distance.Value() >= nearest - Precision::Confusion()) {
                continue;
            }
            double parameter = 0;
            if (distance.SupportTypeShape2(1) == BRepExtrema_IsOnEdge) {
                distance.ParOnEdgeS2(1, parameter);
            }
            else if (distance.SupportTypeShape2(1) == BRepExtrema_IsVertex) {
                parameter = BRep_Tool::Parameter(TopoDS::Vertex(distance.SupportOnShape2(1)), edge);
            }
            else {
                continue;
            }
            gp_Pnt point;
            gp_Vec derivative;
            BRepAdaptor_Curve(edge).D1(parameter, point, derivative);
            if (derivative.Magnitude() < Precision::Confusion()) {
                continue;
            }
            if (edge.Orientation() == TopAbs_REVERSED) {
                derivative.Reverse();
            }
            nearest = distance.Value();
            tangent = derivative.Normalized();
        }
        if (std::isinf(nearest)) {
            return std::nullopt;
        }
        const double along = tangent.Dot(gp_Vec(normal));
        if (std::abs(along) < 0.1) {
            return std::nullopt;
        }
        return along < 0;
    }

    /// How far \a section lies from the shell's end \a end: the mean over its vertices of the
    /// distance to the nearest vertex of the end, so that each section weighs the same whatever
    /// its number of vertices; infinite when either has none
    static double distanceTo(const TopoDS_Shape& section, const TopoDS_Shape& end)
    {
        constexpr double none = std::numeric_limits<double>::infinity();
        if (section.IsNull() || end.IsNull()) {
            return none;
        }
        TopTools_IndexedMapOfShape sectionVertices;
        TopTools_IndexedMapOfShape endVertices;
        TopExp::MapShapes(section, TopAbs_VERTEX, sectionVertices);
        TopExp::MapShapes(end, TopAbs_VERTEX, endVertices);
        if (sectionVertices.IsEmpty() || endVertices.IsEmpty()) {
            return none;
        }
        double sum = 0;
        for (int i = 1; i <= sectionVertices.Extent(); ++i) {
            const gp_Pnt at = BRep_Tool::Pnt(TopoDS::Vertex(sectionVertices(i)));
            double nearest = none;
            for (int j = 1; j <= endVertices.Extent(); ++j) {
                nearest = std::min(
                    nearest,
                    at.Distance(BRep_Tool::Pnt(TopoDS::Vertex(endVertices(j))))
                );
            }
            sum += nearest;
        }
        return sum / sectionVertices.Extent();
    }

    /// Binds each edge and vertex of \a section to the elements of one end of the shell,
    /// \a endElements, that the side faces or edges it generated hold; a point section to the
    /// end's vertex
    static void bindEnds(
        BRepOffsetAPI_MakePipeShell& pipe,
        const TopoDS_Shape& section,
        const TopTools_IndexedMapOfShape& endElements,
        const TopTools_IndexedMapOfShape* skip,
        TopTools_DataMapOfShapeListOfShape& bound
    )
    {
        if (section.IsNull()) {
            return;
        }
        auto take = [&](const TopoDS_Shape& element, TopTools_ListOfShape& found) {
            if (endElements.Contains(element) && !(skip && skip->Contains(element))) {
                found.Append(element);
            }
        };
        if (section.ShapeType() == TopAbs_VERTEX) {
            TopTools_ListOfShape found;
            for (int i = 1; i <= endElements.Extent(); ++i) {
                if (!endElements(i).IsNull() && endElements(i).ShapeType() == TopAbs_VERTEX) {
                    take(endElements(i), found);
                }
            }
            if (found.Extent() == 1) {
                bound.Bind(section, found);
            }
            return;
        }
        for (TopAbs_ShapeEnum type : {TopAbs_EDGE, TopAbs_VERTEX}) {
            TopTools_IndexedMapOfShape elements;
            TopExp::MapShapes(section, type, elements);
            for (int i = 1; i <= elements.Extent(); ++i) {
                TopTools_IndexedMapOfShape candidates;
                for (const TopoDS_Shape& side : pipe.Generated(elements(i))) {
                    TopExp::MapShapes(side, type, candidates);
                }
                TopTools_ListOfShape found;
                for (int j = 1; j <= candidates.Extent(); ++j) {
                    take(candidates(j), found);
                }
                if (!found.IsEmpty()) {
                    bound.Bind(elements(i), found);
                }
            }
        }
    }

    TopTools_IndexedMapOfShape spineVertices;
    TopTools_IndexedMapOfShape spineEdges;
    TopTools_IndexedMapOfShape sectionVertices;
    TopTools_IndexedMapOfShape sectionEdges;
    /// The edges the section vertices sweep
    TopTools_IndexedMapOfShape laterals;
    /// The end wires' edges and vertices when the first section doesn't lie at its end: the
    /// spine's end vertices keep generating them, and so do the section elements they bound
    TopTools_IndexedMapOfShape spineEndElements;
    TopTools_DataMapOfShapeListOfShape starts;
    TopTools_DataMapOfShapeListOfShape ends;
};
}  // namespace

TopoShape& TopoShape::makeElementPipeShell(
    const std::vector<TopoShape>& shapes,
    const MakeSolid make_solid,
    const Standard_Boolean isFrenet,
    TransitionMode transition,
    const char* op,
    double tol3d,
    double tolBound,
    double tolAngular
)
{
    if (!op) {
        op = Part::OpCodes::PipeShell;
    }

    if (shapes.size() < 2) {
        FC_THROWM(Base::CADKernelError, "Not enough input shapes");
    }

    auto spine = shapes.front().makeElementWires();
    if (spine.isNull()) {
        FC_THROWM(NullShapeException, "Null input shape");
    }
    if (spine.getShape().ShapeType() != TopAbs_WIRE) {
        FC_THROWM(Base::CADKernelError, "Spine shape cannot form a single wire");
    }

    BRepOffsetAPI_MakePipeShell mkPipeShell(TopoDS::Wire(spine.getShape()));
    BRepBuilderAPI_TransitionMode transMode;
    switch (transition) {
        case TransitionMode::RightCorner:
            transMode = BRepBuilderAPI_RightCorner;
            break;
        case TransitionMode::RoundCorner:
            transMode = BRepBuilderAPI_RoundCorner;
            break;
        default:
            transMode = BRepBuilderAPI_Transformed;
            break;
    }
    mkPipeShell.SetTransitionMode(transMode);
    if (tol3d != 0.0 || tolBound != 0.0 || tolAngular != 0.0) {
        if (tol3d == 0.0) {
            tol3d = 1e-4;
        }
        if (tolBound == 0.0) {
            tolBound = 1e-4;
        }
        if (tolAngular == 0.0) {
            tolAngular = 1e-2;
        }
        mkPipeShell.SetTolerance(tol3d, tolBound, tolAngular);
    }
    // OCCT's default caps left long planar spines off the main planes up to 0.15 mm loose (ops#448)
    PipeShellApproximation::set(mkPipeShell);

    const std::vector<TopoShape> profiles = prepareProfiles(shapes, 1);
    std::vector<TopoDS_Shape> sections;
    for (auto& sh : profiles) {
        sections.push_back(sh.getShape());
    }
    // Frenet's trihedron turns over at an inflection inside a spine edge (ops#421)
    const double pipeTolerance = tol3d != 0.0 ? tol3d : 1e-4;
    const SweepFrenet::Mode mode = SweepFrenet::setMode(
        mkPipeShell,
        TopoDS::Wire(spine.getShape()),
        sections,
        isFrenet,
        pipeTolerance
    );
    for (auto& sh : profiles) {
        mkPipeShell.Add(sh.getShape());
    }

    if (!mkPipeShell.IsReady()) {
        FC_THROWM(Base::CADKernelError, "shape is not ready to build");
    }
    else {
#if OCC_VERSION_HEX >= 0x070600
        mkPipeShell.Build(std::make_unique<Part::ProgressIndicator>()->Start());
#else
        mkPipeShell.Build();
#endif
    }

    // Shape() builds the pipe, which the mapper's FirstShape(), LastShape() and Generated() need.
    // The mapper reads the ends before MakeSolid(): after it, a point section's are null.
    mkPipeShell.Shape();
    SweepFrenet::checkBuilt(mkPipeShell.Shape(), mode, pipeTolerance);
    // MakePipeShell's default 3D tolerance (BRepOffsetAPI_MakePipeShell::SetTolerance) unless set
    const MapperSweepEnds mapper(
        mkPipeShell,
        {shapes.front().getShape(), spine.getShape()},
        profiles,
        tol3d != 0.0 ? tol3d : 1e-4
    );

    if (make_solid == MakeSolid::makeSolid) {
        mkPipeShell.MakeSolid();
    }

    const TopoDS_Shape built = mkPipeShell.Shape();
    return makeShapeWithElementMap(built, mapper, shapes, op);
}

namespace
{
// ops#49: BRepOffset_MakeOffset (Offset, Thickness) lists the result's faces in an order that
// changes from run to run when it adds arc faces (Join = Arc), while each face keeps the order of
// its own edges, vertexes and wires. Element indexes follow the face order, and so does the index
// that tells apart elements named after the same faces (partner, UPP and LOW names). So the faces
// are put in a canonical order before naming: by the first source element (faces, then edges,
// then vertexes, by index) whose history holds them, then by a geometric key. Only the containers
// are rebuilt: the faces and everything below them stay the same shapes, so the mapper still
// finds them.
struct FaceOrderKey
{
    int rank = std::numeric_limits<int>::max();
    std::array<long long, 4> geometry {};

    bool operator<(const FaceOrderKey& other) const
    {
        return std::tie(rank, geometry) < std::tie(other.rank, other.geometry);
    }
};

class CanonicalFaceOrder
{
public:
    CanonicalFaceOrder(const TopoShape::Mapper& mapper, const TopoShape& source)
    {
        int rank = 0;
        for (auto type : {TopAbs_FACE, TopAbs_EDGE, TopAbs_VERTEX}) {
            for (const auto& element : source.getSubShapes(type)) {
                // modified() and generated() share their result vector: read one at a time.
                for (const auto& image : mapper.modified(element)) {
                    claim(image, rank);
                }
                for (const auto& image : mapper.generated(element)) {
                    claim(image, rank);
                }
                ++rank;
            }
        }
    }

    /// The shape with the faces of each container in canonical order, or the shape itself if
    /// they already are.
    TopoDS_Shape apply(const TopoDS_Shape& shape)
    {
        return apply(shape, TopLoc_Location()).first;
    }

private:
    void claim(const TopoDS_Shape& image, int rank)
    {
        for (TopExp_Explorer xp(image, TopAbs_FACE); xp.More(); xp.Next()) {
            if (!ranks.IsBound(xp.Current())) {
                ranks.Bind(xp.Current(), rank);
            }
        }
    }

    FaceOrderKey faceKey(const TopoDS_Shape& face) const
    {
        FaceOrderKey key;
        if (const int* rank = ranks.Seek(face)) {
            key.rank = *rank;
        }
        GProp_GProps props;
        BRepGProp::SurfaceProperties(face, props);
        const gp_Pnt center = props.CentreOfMass();
        const double grid = 10 * Precision::Confusion();
        const std::array<double, 4> values {center.X(), center.Y(), center.Z(), props.Mass()};
        for (size_t i = 0; i < values.size(); ++i) {
            key.geometry[i] = std::llround(values[i] / grid);
        }
        return key;
    }

    /// `above` is the location of the shape's container. Returns the rebuilt shape and the
    /// smallest key of its faces.
    std::pair<TopoDS_Shape, FaceOrderKey> apply(const TopoDS_Shape& shape, const TopLoc_Location& above)
    {
        if (shape.ShapeType() == TopAbs_FACE) {
            return {shape, faceKey(shape.Moved(above))};
        }
        if (shape.ShapeType() > TopAbs_FACE) {
            return {shape, FaceOrderKey()};
        }
        const TopLoc_Location here = above * shape.Location();
        std::vector<TopoDS_Shape> original;
        std::vector<std::pair<TopoDS_Shape, FaceOrderKey>> children;
        bool changed = false;
        // The children as stored in the container, without its orientation and location.
        for (TopoDS_Iterator it(shape, Standard_False, Standard_False); it.More(); it.Next()) {
            original.push_back(it.Value());
            children.push_back(apply(it.Value(), here));
            changed = changed || !children.back().first.IsEqual(it.Value());
        }
        std::stable_sort(children.begin(), children.end(), [](const auto& a, const auto& b) {
            return a.second < b.second;
        });
        FaceOrderKey first = children.empty() ? FaceOrderKey() : children.front().second;
        for (size_t i = 0; !changed && i < children.size(); ++i) {
            changed = !children[i].first.IsEqual(original[i]);
        }
        if (!changed) {
            return {shape, first};
        }
        // Add the children to a copy at the identity, where the builder stores them as given,
        // then give the copy the container's orientation and location.
        TopoDS_Shape result = shape.EmptyCopied();
        result.Orientation(TopAbs_FORWARD);
        result.Location(TopLoc_Location());
        BRep_Builder builder;
        for (const auto& child : children) {
            builder.Add(result, child.first);
        }
        result.Closed(shape.Closed());
        result.Orientable(shape.Orientable());
        result.Infinite(shape.Infinite());
        result.Convex(shape.Convex());
        result.Orientation(shape.Orientation());
        result.Location(shape.Location());
        return {result, first};
    }

    TopTools_DataMapOfShapeInteger ranks;
};

TopoDS_Shape canonicalFaceOrder(
    const TopoDS_Shape& result,
    const TopoShape::Mapper& mapper,
    const TopoShape& source
)
{
    return CanonicalFaceOrder(mapper, source).apply(result);
}
}  // namespace

TopoShape& TopoShape::makeElementOffset(
    const TopoShape& shape,
    double offset,
    double tol,
    bool intersection,
    bool selfInter,
    short offsetMode,
    JoinType join,
    FillType fill,
    const char* op
)
{
    if (!op) {
        op = Part::OpCodes::Offset;
    }

    BRepOffsetAPI_MakeOffsetShape mkOffset;
    mkOffset.PerformByJoin(
        shape.getShape(),
        offset,
        tol,
        BRepOffset_Mode(offsetMode),
        intersection ? Standard_True : Standard_False,
        selfInter ? Standard_True : Standard_False,
        GeomAbs_JoinType(join)
    );

    if (!mkOffset.IsDone()) {
        FC_THROWM(Base::CADKernelError, "BRepOffsetAPI_MakeOffsetShape not done");
    }

    TopoShape res(Tag, Hasher, getHistoryAlgorithm());
    MapperMaker mapper(mkOffset);
    res.makeShapeWithElementMap(canonicalFaceOrder(mkOffset.Shape(), mapper, shape), mapper, {shape}, op);
    if (shape.hasSubShape(TopAbs_SOLID) && !res.hasSubShape(TopAbs_SOLID)) {
        try {
            res = res.makeElementSolid();
        }
        catch (Standard_Failure& e) {
            FC_WARN("failed to make solid: " << e.GetMessageString());
        }
    }
    if (fill == FillType::noFill) {
        *this = res;
        return *this;
    }

    // get perimeter wire of original shape.
    // Wires returned seem to have edges in connection order.
    ShapeAnalysis_FreeBoundsProperties freeCheck(shape.getShape());
    freeCheck.Perform();
    if (freeCheck.NbClosedFreeBounds() < 1) {
        FC_THROWM(Base::CADKernelError, "no closed bounds");
    }

    BRep_Builder builder;
    std::vector<TopoShape> shapes;
    for (int index = 1; index <= freeCheck.NbClosedFreeBounds(); ++index) {
        TopoShape originalWire(
            shape.Tag,
            shape.Hasher,
            freeCheck.ClosedFreeBound(index)->FreeBound(),
            getHistoryAlgorithm()
        );
        originalWire.mapSubElement(shape);
        const BRepAlgo_Image& img = mkOffset.MakeOffset().OffsetEdgesFromShapes();

        // build offset wire.
        TopoDS_Wire offsetWire;
        builder.MakeWire(offsetWire);
        for (const auto& s : originalWire.getSubShapes(TopAbs_EDGE)) {
            if (!img.HasImage(s)) {
                FC_THROWM(Base::CADKernelError, "no image for shape");
            }
            const TopTools_ListOfShape& currentImage = img.Image(s);
            TopTools_ListIteratorOfListOfShape listIt;
            int edgeCount(0);
            TopoDS_Edge mappedEdge;
            for (listIt.Initialize(currentImage); listIt.More(); listIt.Next()) {
                if (listIt.Value().ShapeType() != TopAbs_EDGE) {
                    continue;
                }
                edgeCount++;
                mappedEdge = TopoDS::Edge(listIt.Value());
            }

            if (edgeCount != 1) {
                std::ostringstream stream;
                stream << "wrong edge count: " << edgeCount << std::endl;
                FC_THROWM(Base::CADKernelError, stream.str().c_str());
            }
            builder.Add(offsetWire, mappedEdge);
        }
        std::vector<TopoShape> wires;
        wires.push_back(originalWire);
        wires.push_back(TopoShape(Tag, Hasher, offsetWire, getHistoryAlgorithm()));
        wires.back().mapSubElement(res);

        // It would be nice if we could get thruSections to build planar faces
        // in all areas possible, so we could run through refine. I tried setting
        // ruled to standard_true, but that didn't have the desired affect.
        BRepOffsetAPI_ThruSections aGenerator;
        aGenerator.AddWire(TopoDS::Wire(originalWire.getShape()));
        aGenerator.AddWire(offsetWire);
#if OCC_VERSION_HEX >= 0x070600
        aGenerator.Build(std::make_unique<Part::ProgressIndicator>()->Start());
#else
        aGenerator.Build();
#endif
        if (!aGenerator.IsDone()) {
            FC_THROWM(Base::CADKernelError, "ThruSections failed");
        }

        shapes.push_back(
            TopoShape(Tag, Hasher, getHistoryAlgorithm()).makeElementShape(aGenerator, wires)
        );
    }

    TopoShape perimeterCompound(Tag, Hasher, getHistoryAlgorithm());
    perimeterCompound.makeElementCompound(shapes, op);

    // still had to sew. not using the passed in parameter for sew.
    // Sew has it's own default tolerance. Opinions?
    BRepBuilderAPI_Sewing sewTool;
    sewTool.Add(shape.getShape());
    sewTool.Add(perimeterCompound.getShape());
    sewTool.Add(res.getShape());
    sewTool.Perform();  // Perform Sewing

    TopoDS_Shape outputShape = sewTool.SewedShape();
    if ((outputShape.ShapeType() == TopAbs_SHELL) && (outputShape.Closed())) {
        BRepBuilderAPI_MakeSolid solidMaker(TopoDS::Shell(outputShape));
        if (solidMaker.IsDone()) {
            TopoDS_Solid temp = solidMaker.Solid();
            // contrary to the occ docs the return value OrientCloseSolid doesn't
            // indicate whether the shell was open or not. It returns true with an
            // open shell and we end up with an invalid solid.
            if (MassProperties::orientClosedSolid(temp)) {
                outputShape = temp;
            }
        }
    }

    shapes.clear();
    shapes.push_back(shape);
    shapes.push_back(res);
    shapes.push_back(perimeterCompound);
    *this = TopoShape(Tag, Hasher, getHistoryAlgorithm())
                .makeShapeWithElementMap(outputShape, MapperSewing(sewTool), shapes, op);
    return *this;
}

TopoShape& TopoShape::makeElementOffsetFace(
    const TopoShape& shape,
    double offset,
    double innerOffset,
    JoinType joinType,
    JoinType innerJoinType,
    const char* op
)
{
    if (std::abs(innerOffset) < Precision::Confusion() && std::abs(offset) < Precision::Confusion()) {
        *this = shape;
        return *this;
    }

    if (shape.isNull()) {
        FC_THROWM(Base::ValueError, "makeOffsetFace: input shape is null!");
    }
    if (!shape.hasSubShape(TopAbs_FACE)) {
        FC_THROWM(Base::ValueError, "makeOffsetFace: no face found");
    }

    std::vector<TopoShape> res;
    for (auto& face : shape.getSubTopoShapes(TopAbs_FACE)) {
        std::vector<TopoShape> wires;
        TopoShape outerWire = face.splitWires(&wires, ReorientForward);
        if (wires.empty()) {
            res.push_back(makeElementOffset2D(
                face,
                offset,
                joinType,
                FillType::noFill,
                OpenResult::noOpenResult,
                false,
                op
            ));
            continue;
        }
        if (outerWire.isNull()) {
            FC_THROWM(Base::CADKernelError, "makeOffsetFace: missing outer wire!");
        }

        if (std::abs(offset) > Precision::Confusion()) {
            outerWire = outerWire.makeElementOffset2D(
                offset,
                joinType,
                FillType::noFill,
                OpenResult::noOpenResult,
                false,
                op
            );
        }

        if (std::abs(innerOffset) > Precision::Confusion()) {
            TopoShape innerWires(0, Hasher, getHistoryAlgorithm());
            innerWires.makeElementCompound(wires, "", SingleShapeCompoundCreationPolicy::returnShape);
            innerWires = innerWires.makeElementOffset2D(
                innerOffset,
                innerJoinType,
                FillType::noFill,
                OpenResult::noOpenResult,
                true,
                op
            );
            wires = innerWires.getSubTopoShapes(TopAbs_WIRE);
        }
        wires.push_back(outerWire);
        gp_Pln pln;
        res.push_back(
            TopoShape(0, Hasher, getHistoryAlgorithm())
                .makeElementFace(wires, nullptr, nullptr, face.findPlane(pln) ? &pln : nullptr)
        );
    }
    return makeElementCompound(res, "", SingleShapeCompoundCreationPolicy::returnShape);
}

TopoShape& TopoShape::makeElementOffset2D(
    const TopoShape& shape,
    double offset,
    JoinType joinType,
    FillType fill,
    OpenResult allowOpenResult,
    bool intersection,
    const char* op
)
{
    if (!op) {
        op = Part::OpCodes::Offset2D;
    }

    if (shape.isNull()) {
        FC_THROWM(Base::ValueError, "makeOffset2D: input shape is null!");
    }


    // OUTLINE OF MAKEOFFSET2D
    // * Prepare shapes to process
    // ** if _Shape is a compound, recursively call this routine for all subcompounds
    // ** if intrsection, dump all non-compound children into shapes to process; otherwise call this
    // routine recursively for all children
    // ** if _shape isn't a compound, dump it straight to shapes to process
    // * Test for shape types, and convert them all to wires
    // * find plane
    // * OCC call (BRepBuilderAPI_MakeOffset)
    // * postprocessing (facemaking):
    // ** convert offset result back to faces, if inputs were faces
    // ** OR do offset filling:
    // *** for closed wires, simply feed source wires + offset wires to smart facemaker
    // *** for open wires, try to connect source anf offset result by creating new edges (incomplete
    // implementation)
    // ** actual call to FaceMakerBullseye, unified for all facemaking.

    std::vector<TopoShape> shapesToProcess;
    std::vector<TopoShape> shapesToReturn;
    SingleShapeCompoundCreationPolicy outputPolicy = SingleShapeCompoundCreationPolicy::returnShape;
    if (shape.getShape().ShapeType() == TopAbs_COMPOUND) {
        if (!intersection) {
            // simply recursively process the children, independently
            for (TopoDS_Iterator it(shape.getShape()); it.More(); it.Next()) {
                shapesToReturn.push_back(
                    TopoShape(getHistoryAlgorithm(), it.Value())
                        .makeElementOffset2D(offset, joinType, fill, allowOpenResult, intersection, op)
                );
                outputPolicy = SingleShapeCompoundCreationPolicy::forceCompound;
            }
        }
        else {
            // collect non-compounds from this compound for collective offset. Process other shapes
            // independently.
            for (auto& s : shape.getSubTopoShapes()) {
                if (s.getShape().ShapeType() == TopAbs_COMPOUND) {
                    // recursively process subcompounds
                    shapesToReturn.push_back(
                        TopoShape(Tag, Hasher, getHistoryAlgorithm())
                            .makeElementOffset2D(s, offset, joinType, fill, allowOpenResult, intersection, op)
                    );
                    outputPolicy = SingleShapeCompoundCreationPolicy::forceCompound;
                }
                else {
                    shapesToProcess.push_back(s);
                }
            }
        }
    }
    else {
        shapesToProcess.push_back(shape);
    }

    if (shapesToProcess.size() > 0) {
        TopoShape res(Tag, Hasher, getHistoryAlgorithm());

        // although 2d offset supports offsetting a face directly, it seems there is
        // no way to do a collective offset of multiple faces. So, we are doing it
        // by getting all wires from the faces, and applying offsets to them, and
        // reassembling the faces later.
        std::vector<TopoShape> sourceWires;
        bool haveWires = false;
        bool haveFaces = false;
        for (auto& s : shapesToProcess) {
            const auto& sh = s.getShape();
            switch (sh.ShapeType()) {
                case TopAbs_EDGE:
                    sourceWires.push_back(s.makeElementWires());
                    haveWires = true;
                    break;
                case TopAbs_WIRE:
                    sourceWires.push_back(s);
                    haveWires = true;
                    break;
                case TopAbs_FACE: {
                    std::ranges::copy(s.getSubTopoShapes(TopAbs_WIRE), std::back_inserter(sourceWires));

                    haveFaces = true;
                } break;
                default:
                    FC_THROWM(
                        Base::TypeError,
                        "makeOffset2D: input shape is not an edge, wire or face or compound "
                        "of those."
                    );
                    break;
            }
        }
        if (haveWires && haveFaces) {
            FC_THROWM(
                Base::TypeError,
                "makeOffset2D: collective offset of a mix of wires and faces is not supported"
            );
        }
        if (haveFaces) {
            allowOpenResult = OpenResult::noOpenResult;
        }

        // find plane.
        gp_Pln workingPlane;
        if (!TopoShape(getHistoryAlgorithm())
                 .makeElementCompound(sourceWires, "", SingleShapeCompoundCreationPolicy::returnShape)
                 .findPlane(workingPlane)) {
            FC_THROWM(Base::CADKernelError, "makeOffset2D: wires are nonplanar or noncoplanar");
        }

        // do the offset..
        TopoShape offsetShape;
        if (fabs(offset) > Precision::Confusion()) {
            BRepOffsetAPI_MakeOffsetFix mkOffset(
                GeomAbs_JoinType(joinType),
                allowOpenResult == OpenResult::allowOpenResult
            );
            for (auto& w : sourceWires) {
                mkOffset.AddWire(TopoDS::Wire(w.getShape()));
            }
            try {
#if defined(__GNUC__) && defined(FC_OS_LINUX)
                Base::SignalException se;
#endif
                mkOffset.Perform(offset);
            }
            catch (Standard_Failure&) {
                throw;
            }
            catch (...) {
                FC_THROWM(
                    Base::CADKernelError,
                    "BRepOffsetAPI_MakeOffset has crashed! (Unknown exception caught)"
                );
            }
            if (mkOffset.Shape().IsNull()) {
                FC_THROWM(NullShapeException, "makeOffset2D: result of offsetting is null!");
            }

            // Copying shape to fix strange orientation behavior, OCC7.0.0. See bug #2699
            //  http://www.freecad.org/tracker/view.php?id=2699
            // Built on this shape's tag and algorithm, not the input's: the offset's own sections
            // carry the caller's tag (ops#32).
            offsetShape = TopoShape(Tag, Hasher, getHistoryAlgorithm())
                              .makeElementShape(mkOffset, shape, op)
                              .makeElementCopy();
        }
        else {
            offsetShape = TopoShape(Tag, Hasher, getHistoryAlgorithm())
                              .makeElementCompound(
                                  sourceWires,
                                  0,
                                  SingleShapeCompoundCreationPolicy::returnShape
                              );
        }

        std::vector<TopoShape> offsetWires;
        // interestingly, if wires are removed, empty compounds are returned by MakeOffset (as of
        // OCC 7.0.0) so, we just extract all nesting
        expandCompound(offsetShape, offsetWires);
        if (offsetWires.empty()) {
            FC_THROWM(Base::CADKernelError, "makeOffset2D: offset result has no wires.");
        }

        std::vector<TopoShape> wiresForMakingFaces;
        if (fill == FillType::noFill) {
            if (haveFaces) {
                wiresForMakingFaces
                    .insert(wiresForMakingFaces.end(), offsetWires.begin(), offsetWires.end());
            }
            else {
                shapesToReturn.insert(shapesToReturn.end(), offsetWires.begin(), offsetWires.end());
            }
        }
        else {
            // fill offset
            if (fabs(offset) < Precision::Confusion()) {
                FC_THROWM(Base::ValueError, "makeOffset2D: offset distance is zero. Can't fill offset.");
            }

            // filling offset. There are three major cases to consider:
            //  1. source wires and result wires are closed (simplest) -> make face
            //  from source wire + offset wire
            //
            //  2. source wire is open, but offset wire is closed (if not
            //  allowOpenResult). -> throw away source wire and make face right from
            //  offset result.
            //
            //  3. source and offset wire are both open (note that there may be
            //  closed islands in offset result) -> need connecting offset result to
            //  source wire with new edges

            // first, lets split apart closed and open wires.
            std::vector<TopoShape> closedWires;
            std::vector<TopoShape> openWires;
            for (auto& w : sourceWires) {
                if (BRep_Tool::IsClosed(TopoDS::Wire(w.getShape()))) {
                    closedWires.push_back(w);
                }
                else {
                    openWires.push_back(w);
                }
            }
            for (auto& w : offsetWires) {
                if (BRep_Tool::IsClosed(TopoDS::Wire(w.getShape()))) {
                    closedWires.push_back(w);
                }
                else {
                    openWires.push_back(w);
                }
            }

            wiresForMakingFaces
                .insert(wiresForMakingFaces.end(), closedWires.begin(), closedWires.end());
            if (allowOpenResult == OpenResult::noOpenResult || openWires.size() == 0) {
                // just ignore all open wires
            }
            else {
                // We need to connect open wires to form closed wires.

                // for now, only support offsetting one open wire -> there should be exactly two
                // open wires for connecting
                if (openWires.size() != 2) {
                    FC_THROWM(
                        Base::CADKernelError,
                        "makeOffset2D: collective offset with filling of multiple wires is "
                        "not supported yet."
                    );
                }

                TopoShape openWire1 = openWires.front();
                TopoShape openWire2 = openWires.back();

                // find open vertices
                BRepTools_WireExplorer xp;
                xp.Init(TopoDS::Wire(openWire1.getShape()));
                TopoDS_Vertex v1 = xp.CurrentVertex();
                for (; xp.More(); xp.Next()) {
                };
                TopoDS_Vertex v2 = xp.CurrentVertex();

                // find open vertices
                xp.Init(TopoDS::Wire(openWire2.getShape()));
                TopoDS_Vertex v3 = xp.CurrentVertex();
                for (; xp.More(); xp.Next()) {
                };
                TopoDS_Vertex v4 = xp.CurrentVertex();

                // check
                if (v1.IsNull()) {
                    FC_THROWM(NullShapeException, "v1 is null");
                }
                if (v2.IsNull()) {
                    FC_THROWM(NullShapeException, "v2 is null");
                }
                if (v3.IsNull()) {
                    FC_THROWM(NullShapeException, "v3 is null");
                }
                if (v4.IsNull()) {
                    FC_THROWM(NullShapeException, "v4 is null");
                }

                // assemble new wire

                // we want the connection order to be
                // v1 -> openWire1 -> v2 -> (new edge) -> v4 -> openWire2(rev) -> v3 -> (new edge)
                // -> v1 let's check if it's the case. If not, we reverse one wire and swap its
                // endpoints.

                if (fabs(gp_Vec(BRep_Tool::Pnt(v2), BRep_Tool::Pnt(v3)).Magnitude() - fabs(offset))
                    <= BRep_Tool::Tolerance(v2) + BRep_Tool::Tolerance(v3)) {
                    openWire2._Shape.Reverse();
                    std::swap(v3, v4);
                    v3.Reverse();
                    v4.Reverse();
                }
                else if (
                    (fabs(gp_Vec(BRep_Tool::Pnt(v2), BRep_Tool::Pnt(v4)).Magnitude() - fabs(offset))
                     <= BRep_Tool::Tolerance(v2) + BRep_Tool::Tolerance(v4))
                ) {
                    // orientation is as expected, nothing to do
                }
                else {
                    FC_THROWM(
                        Base::CADKernelError,
                        "makeOffset2D: fill offset: failed to establish open vertex relationship."
                    );
                }

                // now directions of open wires are aligned. Finally. make new wire!
                BRepBuilderAPI_MakeWire mkWire;
                // add openWire1
                BRepTools_WireExplorer it;
                for (it.Init(TopoDS::Wire(openWire1.getShape())); it.More(); it.Next()) {
                    mkWire.Add(it.Current());
                }
                // add first joining edge
                mkWire.Add(BRepBuilderAPI_MakeEdge(v2, v4).Edge());
                // add openWire2, in reverse order
                openWire2._Shape.Reverse();
                for (it.Init(TopoDS::Wire(openWire2.getShape())); it.More(); it.Next()) {
                    mkWire.Add(it.Current());
                }
                // add final joining edge
                mkWire.Add(BRepBuilderAPI_MakeEdge(v3, v1).Edge());
#if OCC_VERSION_HEX >= 0x070600
                mkWire.Build(std::make_unique<Part::ProgressIndicator>()->Start());
#else
                mkWire.Build();
#endif
                wiresForMakingFaces.push_back(
                    TopoShape(Tag, Hasher, getHistoryAlgorithm()).makeElementShape(mkWire, openWires, op)
                );
            }
        }

        // make faces
        if (wiresForMakingFaces.size() > 0) {
            TopoShape face(0, Hasher, getHistoryAlgorithm());
            face.makeElementFace(wiresForMakingFaces, nullptr, nullptr, &workingPlane);
            expandCompound(face, shapesToReturn);
        }
    }

    return makeElementCompound(shapesToReturn, op, outputPolicy);
}

namespace
{
// The fallback for a shell OCCT refuses because the faces it keeps fall apart once the removed
// face is gone (BRepOffset_NotConnectedShell; ops#640, F46): a box shelled from a top face with a
// blind pocket, whose walls and floor reach the box's other faces only through that face. Each
// group of kept faces bounds a solid together with the removed face's wires it ends on: the
// outer wire (with the wires of through holes, whose walls join the box's group) closes the box
// with its pockets filled, an inner wire closes the pocket's hollow (or a boss standing on the
// face). Each of those is shelled by OCCT from its closing face, connected
// now (a hollow the other way round, since its material is outside it), and the shell is their
// union, clipped to the solid inward (bands of neighbouring groups may overlap or reach into a
// hollow) and kept off it outward. Only one planar removed face is handled; anything else
// returns a null shape and OCCT's own failure stands.

// The kept faces, grouped by shared edges once <removed> is gone.
std::vector<std::vector<TopoDS_Face>> keptFaceGroups(const TopoDS_Shape& shape, const TopoDS_Face& removed)
{
    TopTools_IndexedMapOfShape faces;
    TopExp::MapShapes(shape, TopAbs_FACE, faces);
    TopTools_IndexedDataMapOfShapeListOfShape edgeFaces;
    TopExp::MapShapesAndAncestors(shape, TopAbs_EDGE, TopAbs_FACE, edgeFaces);
    std::vector<int> group(faces.Extent() + 1, -1);
    std::vector<std::vector<TopoDS_Face>> groups;
    for (int start = 1; start <= faces.Extent(); ++start) {
        if (group[start] >= 0 || faces(start).IsSame(removed)) {
            continue;
        }
        const int id = static_cast<int>(groups.size());
        groups.emplace_back();
        std::vector<int> stack {start};
        group[start] = id;
        while (!stack.empty()) {
            const TopoDS_Face face = TopoDS::Face(faces(stack.back()));
            stack.pop_back();
            groups.back().push_back(face);
            for (TopExp_Explorer xp(face, TopAbs_EDGE); xp.More(); xp.Next()) {
                const TopTools_ListOfShape* neighbours = edgeFaces.Seek(xp.Current());
                if (!neighbours) {
                    continue;
                }
                for (TopTools_ListIteratorOfListOfShape it(*neighbours); it.More(); it.Next()) {
                    const int index = faces.FindIndex(it.Value());
                    if (index && group[index] < 0 && !it.Value().IsSame(removed)) {
                        group[index] = id;
                        stack.push_back(index);
                    }
                }
            }
        }
    }
    return groups;
}

// The face in <shape> that is the same as <face>, oriented as <shape> has it.
TopoDS_Face sameFaceIn(const TopoDS_Shape& shape, const TopoDS_Shape& face)
{
    for (TopExp_Explorer xp(shape, TopAbs_FACE); xp.More(); xp.Next()) {
        if (xp.Current().IsSame(face)) {
            return TopoDS::Face(xp.Current());
        }
    }
    return {};
}

TopoShape makeThickSolidByGroups(
    const TopoShape& self,
    const TopoShape& shape,
    const TopTools_ListOfShape& remFace,
    double offset,
    double tol,
    bool intersection,
    bool selfInter,
    short offsetMode,
    JoinType join,
    const char* op
)
{
    try {
        if (remFace.Extent() != 1) {
            return {};
        }
        const TopoDS_Face removed = TopoDS::Face(remFace.First());
        if (BRepAdaptor_Surface(removed).GetType() != GeomAbs_Plane) {
            return {};
        }
        // the wires as the face's surface has them: the outer one counterclockwise
        std::vector<TopoDS_Wire> wires;
        for (TopExp_Explorer xp(removed.Oriented(TopAbs_FORWARD), TopAbs_WIRE); xp.More(); xp.Next()) {
            wires.push_back(TopoDS::Wire(xp.Current()));
        }
        const auto groups = keptFaceGroups(shape.getShape(), removed);
        if (wires.size() < 2 || groups.size() < 2 || groups.size() > wires.size()) {
            return {};
        }
        const TopoDS_Wire outer = BRepTools::OuterWire(removed);
        Handle(Geom_Surface) surface = BRep_Tool::Surface(removed);
        // Each wire borders one group; a group may own several (a through hole's walls join the
        // box's group through the bottom, so the hole's wire is the box's too).
        std::vector<std::vector<TopoDS_Wire>> owned(groups.size());
        for (const auto& wire : wires) {
            TopTools_IndexedMapOfShape wireEdges;
            TopExp::MapShapes(wire, TopAbs_EDGE, wireEdges);
            int found = -1;
            for (std::size_t g = 0; g < groups.size(); ++g) {
                bool touches = false;
                for (const auto& face : groups[g]) {
                    for (TopExp_Explorer xp(face, TopAbs_EDGE); xp.More() && !touches; xp.Next()) {
                        touches = wireEdges.Contains(xp.Current());
                    }
                    if (touches) {
                        break;
                    }
                }
                if (touches) {
                    if (found >= 0) {
                        return {};  // a wire bordering two groups
                    }
                    found = static_cast<int>(g);
                }
            }
            if (found < 0) {
                return {};
            }
            owned[found].push_back(wire);
        }
        // A closing face as the removed face has it, or the other way round
        auto asRemoved = [&](const TopoDS_Face& face, bool same) {
            return same == (removed.Orientation() == TopAbs_FORWARD) ? face
                                                                      : TopoDS::Face(face.Reversed());
        };
        std::vector<TopoShape> pieces;
        for (std::size_t found = 0; found < groups.size(); ++found) {
            if (owned[found].empty()) {
                return {};
            }
            // The closing faces, on the removed face's plane: for the group of the outer wire,
            // one bounded by it with the group's other wires as holes; for any other group, one
            // per wire, bounded by it alone.
            std::vector<TopoDS_Face> closings;
            bool ownsOuter = false;
            for (const auto& wire : owned[found]) {
                ownsOuter = ownsOuter || wire.IsSame(outer);
            }
            if (ownsOuter) {
                BRepBuilderAPI_MakeFace mkFace(surface, outer, true);
                for (const auto& wire : owned[found]) {
                    if (!wire.IsSame(outer)) {
                        mkFace.Add(wire);
                    }
                }
                if (!mkFace.IsDone()) {
                    return {};
                }
                ShapeFix_Face fixFace(mkFace.Face());
                fixFace.FixOrientation();
                closings.push_back(asRemoved(fixFace.Face(), true));
            }
            else {
                for (const auto& wire : owned[found]) {
                    BRepBuilderAPI_MakeFace mkFace(surface, TopoDS::Wire(wire.Reversed()), true);
                    if (!mkFace.IsDone()) {
                        return {};
                    }
                    ShapeFix_Face fixFace(mkFace.Face());
                    fixFace.FixOrientation();
                    closings.push_back(asRemoved(fixFace.Face(), false));
                }
            }
            BRep_Builder builder;
            TopoDS_Shell shell;
            builder.MakeShell(shell);
            for (const auto& face : groups[found]) {
                builder.Add(shell, face);
            }
            for (const auto& closing : closings) {
                builder.Add(shell, closing);
            }
            ShapeFix_Solid fixSolid;
            TopoDS_Solid solid = fixSolid.SolidFromShell(shell);
            if (solid.IsNull() || !BRepCheck_Analyzer(solid).IsValid()) {
                return {};
            }
            // a hollow when the group's faces face into the piece, as they faced out of the solid
            const TopoDS_Face sample = sameFaceIn(solid, groups[found].front());
            const TopoDS_Face sampleInShape = sameFaceIn(shape.getShape(), groups[found].front());
            if (sample.IsNull() || sampleInShape.IsNull()) {
                return {};
            }
            const bool hollow = sample.Orientation() != sampleInShape.Orientation();
            TopTools_ListOfShape openings;
            for (const auto& closing : closings) {
                const TopoDS_Face opening = sameFaceIn(solid, closing);
                if (opening.IsNull()) {
                    return {};
                }
                openings.Append(opening);
            }
            BRepOffsetAPI_MakeThickSolid mkThick;
            mkThick.MakeThickSolidByJoin(
                solid,
                openings,
                hollow ? -offset : offset,
                tol,
                BRepOffset_Mode(offsetMode),
                intersection,
                selfInter,
                GeomAbs_JoinType(join)
            );
            if (!mkThick.IsDone() || mkThick.Shape().IsNull()) {
                return {};
            }
            // OCCT can hand the piece back as it was (an open face beside a step, ops#811):
            // that is no band, and the shell it would give is the solid unshelled. Only an
            // inward band is told from its piece by volume (it is a part of it); an outward
            // one may well have its piece's volume (a 6 x 6 x 8 hollow, walls of 1: 288 each).
            if ((hollow ? -offset : offset) < 0) {
                GProp_GProps before;
                GProp_GProps after;
                BRepGProp::VolumeProperties(solid, before);
                BRepGProp::VolumeProperties(mkThick.Shape(), after);
                if (after.Mass() - before.Mass() >= -1e-7 * std::fabs(before.Mass())) {
                    return {};
                }
            }
            TopoShape piece(self.Tag, self.Hasher, self.getHistoryAlgorithm());
            piece.setShape(solid);
            piece.mapSubElement(shape);
            TopoShape band(self.Tag, self.Hasher, self.getHistoryAlgorithm());
            MapperMaker mapper(mkThick);
            band.makeShapeWithElementMap(mkThick.Shape(), mapper, {piece}, op);
            if (!band.hasSubShape(TopAbs_SOLID) || !band.isValid()) {
                return {};
            }
            pieces.push_back(band);
        }
        TopoShape bands(self.Tag, self.Hasher, self.getHistoryAlgorithm());
        bands.makeElementFuse(pieces, op);
        TopoShape result(self.Tag, self.Hasher, self.getHistoryAlgorithm());
        if (offset < 0) {
            result.makeElementBoolean(Part::OpCodes::Common, {bands, shape}, op);
        }
        else {
            result.makeElementCut({bands, shape}, op);
        }
        // The shell may fall apart as the kept faces do: a pocket's cup stands free in the
        // open box unless its walls reach the box's.
        if (result.isNull() || !result.hasSubShape(TopAbs_SOLID) || !result.isValid()) {
            return {};
        }
        return result;
    }
    catch (Standard_Failure& e) {
        FC_WARN("thick solid by groups failed: " << e.GetMessageString());
    }
    catch (Base::Exception& e) {
        FC_WARN("thick solid by groups failed: " << e.what());
    }
    return {};
}
// The fallback for an inward shell OCCT's thick-solid builder does not build (ops#811): the
// solid handed back as it was given, valid and without a cavity, or the kept faces falling
// apart where makeThickSolidByGroups() has no answer. The builder offsets the kept faces and
// closes the cavity with what is left of each removed face, so it has no answer where the
// cavity needs more of that face's surface than the face covers: beside a step the cavity runs
// on under the step's wall, and its ceiling there lies on the removed face's own plane,
// continued into the solid.
// The cavity is built as a solid of its own instead: the whole solid offset inward (all offset
// faces intersected, corners sharp, as Onshape's are) with the removed faces held at offset 0,
// so that OCCT extends and trims them like any other offset face. The shell is the solid
// without it. That covers leaning walls, chamfers at the open face, removed faces that touch,
// pockets and bosses on the open face, each beside a step or not.
// The result is taken only where the kept faces keep their walls: no face of the cavity closer
// to a kept face than the thickness. (A step lower than the thickness loses its wall's offset
// face, and the cavity runs on under its top, leaving a roof thinner than asked; a round on the
// open face's edge smaller than the thickness loses the wall beside it.) Around an open face
// that distance is no measure: beside a step the cavity runs under the wall within the
// thickness of its foot, in Onshape's shell too, and under a step exactly as high as the
// thickness it passes the wall's foot altogether. So a face touching a removed face is held
// only where it lies farther than the thickness from that face's edges, measured along the
// removed face's normal and across it. And the cavity must open through each removed face
// (OCCT's offset can come back as a fragment of it), and each of its faces must lie by the
// kept face it is the offset of (OCCT can leave one untrimmed across the cavity). A kept face
// meeting a removed face at a vertex only is refused before anything is built. Anything else
// returns a null shape.

// BRepOffsetAPI_MakeOffsetShape's join algorithm with an offset of their own for some faces
class OffsetShapeWithFaceOffsets: public BRepOffsetAPI_MakeOffsetShape
{
public:
    void perform(
        const TopoDS_Shape& shape,
        double offset,
        double tol,
        bool selfInter,
        const TopTools_ListOfShape& faces,
        double faceOffset
    )
    {
        NotDone();
        myLastUsedAlgo = OffsetAlgo_JOIN;
        myOffsetShape.Initialize(
            shape,
            offset,
            tol,
            BRepOffset_Skin,
            Standard_True,
            selfInter ? Standard_True : Standard_False,
            GeomAbs_Intersection,
            Standard_False
        );
        for (TopTools_ListIteratorOfListOfShape it(faces); it.More(); it.Next()) {
            myOffsetShape.SetOffsetOnFace(TopoDS::Face(it.Value()), faceOffset);
        }
        myOffsetShape.MakeOffsetShape();
        if (!myOffsetShape.IsDone()) {
            return;
        }
        myShape = myOffsetShape.Shape();
        Done();
    }
};

TopoShape makeThickSolidByFaceOffsets(
    const TopoShape& self,
    const TopoShape& shape,
    const TopTools_ListOfShape& remFace,
    double offset,
    double tol,
    bool selfInter,
    short offsetMode,
    const char* op
)
{
    try {
        if (offset >= 0 || BRepOffset_Mode(offsetMode) != BRepOffset_Skin) {
            return {};
        }
        const double thickness = -offset;
        TopTools_IndexedDataMapOfShapeListOfShape vertexFaces;
        TopExp::MapShapesAndAncestors(shape.getShape(), TopAbs_VERTEX, TopAbs_FACE, vertexFaces);
        TopTools_MapOfShape removed;
        TopTools_MapOfShape besideRemoved;  // the faces touching a removed face
        for (TopTools_ListIteratorOfListOfShape it(remFace); it.More(); it.Next()) {
            removed.Add(it.Value());
            for (TopExp_Explorer xp(it.Value(), TopAbs_VERTEX); xp.More(); xp.Next()) {
                const TopTools_ListOfShape* touching = vertexFaces.Seek(xp.Current());
                if (!touching) {
                    return {};
                }
                for (TopTools_ListIteratorOfListOfShape face(*touching); face.More(); face.Next()) {
                    besideRemoved.Add(face.Value());
                }
            }
        }
        // A kept face that meets a removed face at a vertex and along no edge (the tilted top
        // of a step that comes down to the open face's level at one corner, or at the wall
        // behind a half-round step) is where OCCT's offset comes back as a fragment or leaves
        // that face's offset untrimmed across the cavity, a wedge of material under the open
        // face. The checks below catch the large cases only, so this is refused outright.
        {
            TopTools_IndexedDataMapOfShapeListOfShape edgeFaces;
            TopExp::MapShapesAndAncestors(shape.getShape(), TopAbs_EDGE, TopAbs_FACE, edgeFaces);
            TopTools_MapOfShape byEdge;
            for (TopTools_ListIteratorOfListOfShape it(remFace); it.More(); it.Next()) {
                for (TopExp_Explorer xp(it.Value(), TopAbs_EDGE); xp.More(); xp.Next()) {
                    const TopTools_ListOfShape* sharing = edgeFaces.Seek(xp.Current());
                    if (!sharing) {
                        continue;
                    }
                    for (TopTools_ListIteratorOfListOfShape face(*sharing); face.More(); face.Next()) {
                        byEdge.Add(face.Value());
                    }
                }
            }
            for (TopTools_MapIteratorOfMapOfShape it(besideRemoved); it.More(); it.Next()) {
                if (!byEdge.Contains(it.Key())) {
                    return {};
                }
            }
        }
        // Not on KernelBudget's worker: where this offset crashes inside OCCT, the main thread
        // gets an exception and the worker would end the process.
        OffsetShapeWithFaceOffsets mkOffset;
        mkOffset.perform(shape.getShape(), offset, tol, selfInter, remFace, 0.0);
        if (!mkOffset.IsDone() || mkOffset.Shape().IsNull()) {
            return {};
        }
        TopoShape cavity(self.Tag, self.Hasher, self.getHistoryAlgorithm());
        MapperMaker mapper(mkOffset);
        cavity.makeShapeWithElementMap(mkOffset.Shape(), mapper, {shape}, op);
        if (!cavity.hasSubShape(TopAbs_SOLID)) {
            cavity = cavity.makeElementSolid();
        }
        if (!cavity.hasSubShape(TopAbs_SOLID) || !cavity.isValid()) {
            return {};
        }
        {
            GProp_GProps props;
            BRepGProp::VolumeProperties(cavity.getShape(), props);
            if (props.Mass() <= 0) {
                return {};
            }
        }
        // what the removed faces became: where the cavity opens
        TopTools_MapOfShape images;
        for (TopTools_ListIteratorOfListOfShape it(remFace); it.More(); it.Next()) {
            int found = 0;
            for (bool generated : {true, false}) {
                // a copy: the maker hands out one list for both
                const TopTools_ListOfShape list = generated ? mkOffset.Generated(it.Value())
                                                            : mkOffset.Modified(it.Value());
                for (TopTools_ListIteratorOfListOfShape gen(list); gen.More(); gen.Next()) {
                    if (gen.Value().ShapeType() == TopAbs_FACE
                        && cavity.findShape(gen.Value())) {
                        images.Add(gen.Value());
                        ++found;
                    }
                }
            }
            if (!found) {
                return {};  // the face's image is gone: the cavity would not open there
            }
        }
        // The cavity opens through every removed face: OCCT's offset can come back as a
        // fragment, a closed pocket somewhere under the removed face's plane.
        for (TopTools_ListIteratorOfListOfShape it(remFace); it.More(); it.Next()) {
            BRepAlgoAPI_Common opening(it.Value(), cavity.getShape());
            if (!opening.IsDone() || opening.HasErrors()) {
                return {};
            }
            GProp_GProps whole;
            GProp_GProps open;
            BRepGProp::SurfaceProperties(it.Value(), whole);
            BRepGProp::SurfaceProperties(opening.Shape(), open);
            if (!TopExp_Explorer(opening.Shape(), TopAbs_FACE).More()
                || open.Mass() <= 1e-9 * whole.Mass()) {
                return {};
            }
        }
        // Each face of the cavity lies by the kept face it is the offset of: OCCT's offset can
        // leave one untrimmed, running on across the cavity as a slab of material (the tilted
        // top of a small half-round step). Where offset faces meet in a sharp corner they run
        // on past their own face, by the thickness at a right angle, so three times that is
        // allowed.
        for (TopExp_Explorer xp(shape.getShape(), TopAbs_FACE); xp.More(); xp.Next()) {
            if (removed.Contains(xp.Current())) {
                continue;
            }
            Bnd_Box own;
            const TopTools_ListOfShape offsets = mkOffset.Generated(xp.Current());
            for (TopTools_ListIteratorOfListOfShape gen(offsets); gen.More(); gen.Next()) {
                if (gen.Value().ShapeType() != TopAbs_FACE || !cavity.findShape(gen.Value())) {
                    continue;
                }
                if (own.IsVoid()) {
                    BRepBndLib::AddOptimal(xp.Current(), own, Standard_False, Standard_False);
                    own.Enlarge(3 * thickness);
                }
                Bnd_Box offsetBox;
                BRepBndLib::AddOptimal(gen.Value(), offsetBox, Standard_False, Standard_False);
                if (offsetBox.IsVoid() || own.IsOut(offsetBox.CornerMin())
                    || own.IsOut(offsetBox.CornerMax())) {
                    return {};
                }
            }
        }
        // Every kept face keeps its wall. A face touching a removed face is held only where it
        // is farther than the thickness from that face's edges: outside boxes along each edge
        // (along its chords, where it is curved), as wide as twice the thickness across the
        // removed face and along its normal. Along the normal that is the measure: the removed
        // face's surface runs on under a wall rising from it, and the wall is nearer to it
        // than the thickness only where it is nearer to that surface.
        struct Around
        {
            TopoDS_Shape solid;
            Bnd_Box box;
        };
        std::vector<Around> aroundOpenings;
        for (TopTools_ListIteratorOfListOfShape it(remFace); it.More(); it.Next()) {
            const TopoDS_Face face = TopoDS::Face(it.Value());
            const BRepAdaptor_Surface surface(face);
            for (TopExp_Explorer xp(face, TopAbs_EDGE); xp.More(); xp.Next()) {
                const TopoDS_Edge edge = TopoDS::Edge(xp.Current());
                if (BRep_Tool::Degenerated(edge)) {
                    continue;
                }
                const BRepAdaptor_Curve curve(edge);
                const bool straight = curve.GetType() == GeomAbs_Line;
                const double sag = straight ? 0.0 : 0.1 * thickness;
                std::vector<double> at {curve.FirstParameter(), curve.LastParameter()};
                if (!straight) {
                    GCPnts_QuasiUniformDeflection chords(curve, sag);
                    if (!chords.IsDone() || chords.NbPoints() < 2) {
                        return {};
                    }
                    at.clear();
                    for (int i = 1; i <= chords.NbPoints(); ++i) {
                        at.push_back(chords.Parameter(i));
                    }
                }
                double first = 0.0;
                double last = 0.0;
                Handle(Geom2d_Curve) onFace = BRep_Tool::CurveOnSurface(edge, face, first, last);
                if (onFace.IsNull()) {
                    return {};
                }
                const double half = thickness + sag;
                for (std::size_t i = 0; i + 1 < at.size(); ++i) {
                    const gp_Pnt from = curve.Value(at[i]);
                    const gp_Pnt to = curve.Value(at[i + 1]);
                    if (from.Distance(to) <= Precision::Confusion()) {
                        continue;
                    }
                    const gp_Dir along(gp_Vec(from, to));
                    // the removed face's normal at the chord's middle
                    const gp_Pnt2d uv = onFace->Value((at[i] + at[i + 1]) / 2);
                    gp_Pnt point;
                    gp_Vec du;
                    gp_Vec dv;
                    surface.D1(uv.X(), uv.Y(), point, du, dv);
                    const gp_Vec normal = du.Crossed(dv);
                    if (normal.Magnitude() <= gp::Resolution()
                        || normal.IsParallel(gp_Vec(along), Precision::Angular())) {
                        return {};
                    }
                    const gp_Ax2 axes(from, along, gp_Dir(normal));
                    const gp_Pnt corner = from.Translated(
                        -half
                        * (gp_Vec(axes.Direction()) + gp_Vec(axes.XDirection())
                           + gp_Vec(axes.YDirection()))
                    );
                    Around around;
                    around.solid = BRepPrimAPI_MakeBox(
                                       gp_Ax2(corner, axes.Direction(), axes.XDirection()),
                                       2 * half,
                                       2 * half,
                                       from.Distance(to) + 2 * half
                    ).Shape();
                    BRepBndLib::Add(around.solid, around.box, Standard_False);
                    aroundOpenings.push_back(around);
                }
            }
        }
        struct CavityFace
        {
            TopoDS_Shape face;
            Bnd_Box box;
        };
        std::vector<CavityFace> cavityFaces;
        for (TopExp_Explorer xp(cavity.getShape(), TopAbs_FACE); xp.More(); xp.Next()) {
            CavityFace entry {xp.Current(), Bnd_Box()};
            BRepBndLib::Add(entry.face, entry.box, Standard_False);
            cavityFaces.push_back(entry);
        }
        const double least = thickness - std::max(1e-6, 1e-5 * thickness);
        for (TopExp_Explorer xp(shape.getShape(), TopAbs_FACE); xp.More(); xp.Next()) {
            if (removed.Contains(xp.Current())) {
                continue;
            }
            // the cavity's faces nearer to <held> than the thickness
            auto tooNear = [&cavityFaces, thickness, least](const TopoDS_Shape& held) {
                Bnd_Box reach;
                BRepBndLib::Add(held, reach, Standard_False);
                reach.Enlarge(thickness);
                for (const auto& entry : cavityFaces) {
                    if (reach.IsOut(entry.box)) {
                        continue;
                    }
                    BRepExtrema_DistShapeShape distance(entry.face, held);
                    if (!distance.IsDone() || distance.Value() < least) {
                        return true;
                    }
                }
                return false;
            };
            if (!tooNear(xp.Current())) {
                continue;
            }
            if (!besideRemoved.Contains(xp.Current())) {
                return {};
            }
            // by an open face: only the part away from its edges is held
            Bnd_Box own;
            BRepBndLib::Add(xp.Current(), own, Standard_False);
            TopTools_ListOfShape tools;
            for (const auto& around : aroundOpenings) {
                if (!own.IsOut(around.box)) {
                    tools.Append(around.solid);
                }
            }
            if (tools.IsEmpty()) {
                return {};
            }
            TopTools_ListOfShape faces;
            faces.Append(xp.Current());
            BRepAlgoAPI_Cut away;
            away.SetArguments(faces);
            away.SetTools(tools);
            away.Build();
            if (!away.IsDone() || away.HasErrors()) {
                return {};
            }
            if (TopExp_Explorer(away.Shape(), TopAbs_FACE).More() && tooNear(away.Shape())) {
                return {};
            }
        }
        TopoShape result(self.Tag, self.Hasher, self.getHistoryAlgorithm());
        result.makeElementCut({shape, cavity}, op);
        if (result.isNull() || !result.hasSubShape(TopAbs_SOLID) || !result.isValid()) {
            return {};
        }
        // the solid itself, as OCCT's shell is one, where the cut leaves a single one
        if (result.countSubShapes(TopAbs_SOLID) == 1 && result.shapeType() != TopAbs_SOLID) {
            result = result.getSubTopoShape(TopAbs_SOLID, 1);
        }
        return result;
    }
    catch (Standard_Failure& e) {
        FC_WARN("thick solid by face offsets failed: " << e.GetMessageString());
    }
    catch (Base::Exception& e) {
        FC_WARN("thick solid by face offsets failed: " << e.what());
    }
    return {};
}
}  // namespace

// Set where makeElementThickSolid built the Intersection join for an outward Arc shell OCCT left
// invalid (ops#807); read and cleared by Part::Thickness, which warns of it.
thread_local bool thickSolidJoinFallback = false;

TopoShape& TopoShape::makeElementThickSolid(
    const TopoShape& shape,
    const std::vector<TopoShape>& faces,
    double offset,
    double tol,
    bool intersection,
    bool selfInter,
    short offsetMode,
    JoinType join,
    const char* op
)
{
    if (!op) {
        op = Part::OpCodes::Thicken;
    }
    Part::thickSolidJoinFallback = false;

    // we do not offer tangent join type
    switch (join) {
        case JoinType::arc:
        case JoinType::intersection:
            break;
        default:
            join = JoinType::intersection;
    }

    if (shape.isNull()) {
        FC_THROWM(NullShapeException, "Null shape");
    }

    if (faces.empty()) {
        FC_THROWM(NullShapeException, "Null input shape");
    }

    if (fabs(offset) <= 2 * tol) {
        *this = shape;
        return *this;
    }

    TopTools_ListOfShape remFace;
    for (auto& face : faces) {
        if (face.isNull()) {
            FC_THROWM(NullShapeException, "Null input shape");
        }
        if (!shape.findShape(face.getShape())) {
            FC_THROWM(Base::CADKernelError, "face does not belong to the shape");
        }
        remFace.Append(face.getShape());
    }
    // On a worker under the feature's time limit (kernel safety S1)
    auto build = [&shape, &remFace, offset, tol, offsetMode, selfInter](
                     bool withIntersection,
                     JoinType joinType
                 ) {
        auto maker = std::make_shared<BRepOffsetAPI_MakeThickSolid>();
        KernelBudget::run(
            "The thickness",
            [maker, base = shape.getShape(), remFace, offset, tol, offsetMode, withIntersection, selfInter, joinType](
                const Message_ProgressRange& range
            ) {
                maker->MakeThickSolidByJoin(
                    base,
                    remFace,
                    offset,
                    tol,
                    BRepOffset_Mode(offsetMode),
                    withIntersection ? Standard_True : Standard_False,
                    selfInter ? Standard_True : Standard_False,
                    GeomAbs_JoinType(joinType),
                    Standard_False,
                    range
                );
            },
            KernelBudget::Inputs::Shared
        );
        return maker;
    };
    // OCCT can hand back the solid as it was, valid and without a cavity (the Intersection join
    // with a hole near a side wall; the intersecting mode with a hole's wall tangent to one; an
    // open face that is a piece of a plane beside a step). From the intersecting mode that is
    // never taken for the shell, and from the plain one it is a reason to try the other
    // (ops#795); where both give it, the shell is composed, or refused (ops#811, below).
    auto volumeOf = [](const TopoDS_Shape& solid) {
        GProp_GProps props;
        BRepGProp::VolumeProperties(solid, props);
        return props.Mass();
    };
    const double volumeBefore = volumeOf(shape.getShape());
    // An inward shell is a part of the solid: one that is no smaller has no cavity either (a
    // round on the open face's outer edge beside a step comes back larger, ops#811).
    auto unchanged = [&volumeOf, volumeBefore, offset](BRepOffsetAPI_MakeThickSolid& maker) {
        if (!maker.IsDone() || maker.Shape().IsNull()) {
            return false;
        }
        const double change = volumeOf(maker.Shape()) - volumeBefore;
        const double least = 1e-7 * std::fabs(volumeBefore);
        return offset < 0 ? change >= -least : std::fabs(change) <= least;
    };
    auto built = [&unchanged](BRepOffsetAPI_MakeThickSolid& maker) {
        return maker.IsDone() && !maker.Shape().IsNull() && !unchanged(maker)
            && KernelBudget::checkValid(maker.Shape());
    };
    auto mkThickPtr = build(intersection, join);
    // Offset faces that are not neighbours can meet: the wall around a hole reaches the shell's
    // side wall once the hole is closer to it than its radius and twice the thickness. OCCT
    // trims each offset face only by its neighbours unless told to intersect them all, and then
    // returns an invalid shell or none (ops#795). That mode is tried where the plain one fails;
    // where it fails too, the plain mode's failure is the one reported.
    const bool fallsApart = !mkThickPtr->IsDone()
        && mkThickPtr->MakeOffset().Error() == BRepOffset_NotConnectedShell;
    bool good = !fallsApart && built(*mkThickPtr);
    if (!intersection && !fallsApart && !good) {
        auto withAll = build(true, join);
        if (built(*withAll)) {
            mkThickPtr = withAll;
            good = true;
        }
    }
    // OCCT's Arc join gives an invalid outward shell, in both modes, where an open face has a
    // hole with sharp corners (a rectangular through pocket: ops#807). Onshape's outward shell
    // keeps sharp corners anyway (oracle 25, SL1), so there the Intersection join is built
    // instead. Inward, or where that fails too, the Arc join's failure is the one reported.
    if (offset > 0 && join == JoinType::arc && !fallsApart && !good) {
        // The Intersection join extends curved neighbours instead of rounding them: its result is
        // taken only where it stays within the solid's box grown by the thickness.
        // Both boxes from the geometry alone (no display mesh, no tolerances), the margin the
        // thickness and a relative slack.
        auto boxOf = [](const TopoDS_Shape& solid) {
            Bnd_Box box;
            BRepBndLib::AddOptimal(solid, box, Standard_False, Standard_False);
            return box;
        };
        const Bnd_Box before = boxOf(shape.getShape());
        const double margin = offset + std::max(1e-4 * offset, 10 * tol);
        auto within = [&boxOf, &before, margin](const TopoDS_Shape& solid) {
            const Bnd_Box box = boxOf(solid);
            if (box.IsVoid() || before.IsVoid()) {
                return false;
            }
            double x0, y0, z0, x1, y1, z1, X0, Y0, Z0, X1, Y1, Z1;
            box.Get(x0, y0, z0, x1, y1, z1);
            before.Get(X0, Y0, Z0, X1, Y1, Z1);
            return x0 >= X0 - margin && y0 >= Y0 - margin && z0 >= Z0 - margin
                && x1 <= X1 + margin && y1 <= Y1 + margin && z1 <= Z1 + margin;
        };
        for (bool withIntersection : {intersection, !intersection}) {
            auto sharp = build(withIntersection, JoinType::intersection);
            if (built(*sharp) && within(sharp->Shape())) {
                mkThickPtr = sharp;
                good = true;
                Part::thickSolidJoinFallback = true;
                FC_WARN("thickness: the Arc join gives no valid outward shell here; built with the "
                        "Intersection join (sharp corners)");
                break;
            }
        }
    }
    BRepOffsetAPI_MakeThickSolid& mkThick = *mkThickPtr;
    // Only where OCCT refuses for the kept faces falling apart: every shell OCCT builds stays
    // its own (ops#640, F46).
    if (!mkThick.IsDone() && mkThick.MakeOffset().Error() == BRepOffset_NotConnectedShell) {
        TopoShape byGroups = makeThickSolidByGroups(
            *this,
            shape,
            remFace,
            offset,
            tol,
            intersection,
            selfInter,
            offsetMode,
            join,
            op
        );
        if (!byGroups.isNull()) {
            *this = byGroups;
            return *this;
        }
    }
    // Inward, where OCCT builds no shell (it fails, its result is invalid, or it hands the
    // solid back as its own shell), the cavity is built with the removed faces held in place
    // and cut from the solid (ops#811): Onshape shells an L-block from its step's top whole.
    // Where that has no answer either, OCCT's own failure is the one reported, and the solid
    // handed back is never the result: the feature fails rather than show the solid as
    // shelled. Outward the volume tells nothing (a 6 x 6 x 8 box's band of 1 has the box's
    // 288), so that result stands as before.
    if (offset < 0 && !good) {
        TopoShape composed
            = makeThickSolidByFaceOffsets(*this, shape, remFace, offset, tol, selfInter, offsetMode, op);
        if (!composed.isNull()
            && volumeOf(composed.getShape()) - volumeBefore < -1e-7 * std::fabs(volumeBefore)) {
            *this = composed;
            return *this;
        }
        if (unchanged(mkThick)) {
            throw Standard_Failure(
                "thick solid: the walls run into each other and no shell was built"
            );
        }
    }
    MapperMaker mapper(mkThick);
    return makeShapeWithElementMap(
        canonicalFaceOrder(mkThick.Shape(), mapper, shape),
        mapper,
        {shape},
        op
    );
}


TopoShape& TopoShape::makeElementWires(
    const TopoShape& shape,
    const char* op,
    double tol,
    ConnectionPolicy policy,
    TopoShapeMap* output,
    ElementMapPolicy elementMapPolicy
)
{
    return makeElementWires(std::vector<TopoShape> {shape}, op, tol, policy, output, elementMapPolicy);
}


TopoShape& TopoShape::makeElementWires(
    const std::vector<TopoShape>& shapes,
    const char* op,
    double tol,
    ConnectionPolicy policy,
    TopoShapeMap* output,
    ElementMapPolicy elementMapPolicy
)
{
    if (!op) {
        op = Part::OpCodes::Wire;
    }
    if (tol < Precision::Confusion()) {
        tol = Precision::Confusion();
    }

    if (policy == ConnectionPolicy::requireSharedVertex) {
        // Can't use ShapeAnalysis_FreeBounds if not shared. It seems the output
        // edges are modified somehow, and it is not obvious how to map the
        // resulting edges.
        Handle(TopTools_HSequenceOfShape) hEdges = new TopTools_HSequenceOfShape();
        Handle(TopTools_HSequenceOfShape) hWires = new TopTools_HSequenceOfShape();
        for (const auto& shape : shapes) {
            for (const auto& edge : shape.getSubShapes(TopAbs_EDGE)) {
                hEdges->Append(edge);
            }
        }
        if (hEdges->Length() == 0) {
            FC_THROWM(NullShapeException, "Null shape");
        }
        Part::Fix_ShapeAnalysis_FreeBounds_ConnectEdgesToWires(hEdges, tol, Standard_True, hWires);
        if (hWires->Length() == 0) {
            FC_THROWM(NullShapeException, "Null shape");
        }

        std::vector<TopoShape> wires;
        for (int i = 1; i <= hWires->Length(); i++) {
            auto wire = hWires->Value(i);
            if (elementMapPolicy == ElementMapPolicy::Drop) {
                wires.emplace_back(wire);
            }
            else {
                wires.emplace_back(Tag, Hasher, wire);
                wires.back().mapSubElement(shapes, op);
            }
        }
        return makeElementCompound(
            wires,
            "",
            SingleShapeCompoundCreationPolicy::returnShape,
            elementMapPolicy
        );
    }

    std::vector<TopoShape> wires;
    std::list<TopoShape> edgeList;

    for (const auto& shape : shapes) {
        for (const auto& e : shape.getSubTopoShapes(TopAbs_EDGE)) {
            edgeList.emplace_back(e);
        }
    }

    std::vector<TopoShape> edges;
    edges.reserve(edgeList.size());
    wires.reserve(edgeList.size());

    // sort them together to wires
    while (!edgeList.empty()) {
        BRepBuilderAPI_MakeWire mkWire;
        // add and erase first edge
        edges.clear();
        edges.push_back(edgeList.front());
        mkWire.Add(TopoDS::Edge(edges.back().getShape()));
        edges.back().setShape(mkWire.Edge(), false);
        if (output) {
            (*output)[edges.back()] = edgeList.front();
        }
        edgeList.pop_front();

        // current new wire. V1 starts it bare, as upstream does: with this shape's hasher,
        // mapSubElement() would add an empty tag section after `op` to every name (ops#44)
        TopoShape new_wire = getHistoryAlgorithm() == App::HistoryAlgorithm::V1
            ? TopoShape {0, App::StringHasherRef(), mkWire.Wire(), App::HistoryAlgorithm::V1}
            : TopoShape {Tag, Hasher, mkWire.Wire(), getHistoryAlgorithm()};

        // try to connect each edge to the wire, the wire is complete if no more edges are
        // connectible
        bool found = true;
        while (found) {
            found = false;
            for (auto it = edgeList.begin(); it != edgeList.end(); ++it) {
                mkWire.Add(TopoDS::Edge(it->getShape()));
                if (mkWire.Error() != BRepBuilderAPI_DisconnectedWire) {
                    // edge added ==> remove it from list
                    found = true;
                    edges.push_back(*it);
                    // MakeWire will replace vertex of connected edge, which
                    // effectively creat a new edge. So we need to update the
                    // shape in order to preserve element mapping.
                    edges.back().setShape(mkWire.Edge(), false);
                    if (output) {
                        (*output)[edges.back()] = *it;
                    }
                    edgeList.erase(it);
                    new_wire.setShape(mkWire.Wire(), false);
                    break;
                }
            }
        }

        if (elementMapPolicy == ElementMapPolicy::Propagate) {
            new_wire.mapSubElement(edges, op);
        }
        new_wire.fix();

        wires.push_back(new_wire);
    }
    return makeElementCompound(
        wires,
        nullptr,
        SingleShapeCompoundCreationPolicy::returnShape,
        elementMapPolicy
    );
}

namespace
{


struct EdgePoints
{
    gp_Pnt v1, v2;
    std::list<TopoShape>::iterator it;
    const TopoShape* edge;
    bool closed {false};

    EdgePoints(std::list<TopoShape>::iterator it, double tol)
        : it(it)
        , edge(&*it)
    {
        TopExp_Explorer xp(it->getShape(), TopAbs_VERTEX);
        v1 = BRep_Tool::Pnt(TopoDS::Vertex(xp.Current()));
        xp.Next();
        if (xp.More()) {
            v2 = BRep_Tool::Pnt(TopoDS::Vertex(xp.Current()));
            closed = (v2.SquareDistance(v1) <= tol);
        }
        else {
            v2 = v1;
            closed = true;
        }
    }
};

}  // namespace

TopoShape TopoShape::reverseEdge(const TopoShape& edge)
{
    Standard_Real first = NAN;
    Standard_Real last = NAN;
    const Handle(Geom_Curve) & curve = BRep_Tool::Curve(TopoDS::Edge(edge.getShape()), first, last);
    first = curve->ReversedParameter(first);
    last = curve->ReversedParameter(last);
    TopoShape res(edge.getHistoryAlgorithm(), BRepBuilderAPI_MakeEdge(curve->Reversed(), last, first));
    auto edgeName = Data::IndexedName::fromConst("Edge", 1);
    if (auto mapped = edge.getMappedName(edgeName)) {
        res.elementMap()->setElementName(edgeName, mapped, res.Tag);
    }
    auto v1Name = Data::IndexedName::fromConst("Vertex", 1);
    auto v2Name = Data::IndexedName::fromConst("Vertex", 2);
    auto v1 = edge.getMappedName(v1Name);
    auto v2 = edge.getMappedName(v2Name);
    if (v1 && v2) {
        res.elementMap()->setElementName(v1Name, v2, res.Tag);
        res.elementMap()->setElementName(v2Name, v1, res.Tag);
    }
    else if (v1 && edge.countSubShapes(TopAbs_EDGE) == 1) {
        // It's possible an edge has only one vertex, so no need to reverse
        // the name
        res.elementMap()->setElementName(v1Name, v1, res.Tag);
    }
    else if (v1) {
        res.elementMap()->setElementName(v2Name, v1, res.Tag);
    }
    else if (v2) {
        res.elementMap()->setElementName(v1Name, v2, res.Tag);
    }
    return res;
};

std::deque<TopoShape> TopoShape::sortEdges(std::list<TopoShape>& edges, bool keepOrder, double tol)
{
    if (tol < Precision::Confusion()) {
        tol = Precision::Confusion();
    }
    double tol3d = tol * tol;

    std::list<EdgePoints> edgePoints;
    for (auto it = edges.begin(); it != edges.end(); ++it) {
        edgePoints.emplace_back(it, tol3d);
    }

    std::deque<TopoShape> sorted;
    if (edgePoints.empty()) {
        return sorted;
    }

    gp_Pnt first;
    gp_Pnt last;
    first = edgePoints.front().v1;
    last = edgePoints.front().v2;

    sorted.push_back(*edgePoints.front().edge);
    edges.erase(edgePoints.front().it);
    if (edgePoints.front().closed) {
        return sorted;
    }

    edgePoints.erase(edgePoints.begin());

    while (!edgePoints.empty()) {
        // search for adjacent edge
        std::list<EdgePoints>::iterator pEI;
        for (pEI = edgePoints.begin(); pEI != edgePoints.end(); ++pEI) {
            if (pEI->closed) {
                continue;
            }

            if (keepOrder && sorted.size() == 1) {
                if (pEI->v2.SquareDistance(first) <= tol3d || pEI->v1.SquareDistance(first) <= tol3d) {
                    sorted[0] = reverseEdge(sorted[0]);
                    std::swap(first, last);
                }
            }

            if (pEI->v1.SquareDistance(last) <= tol3d) {
                last = pEI->v2;
                sorted.push_back(*pEI->edge);
                edges.erase(pEI->it);
                edgePoints.erase(pEI);
                pEI = edgePoints.begin();
                break;
            }
            if (pEI->v2.SquareDistance(first) <= tol3d) {
                sorted.push_front(*pEI->edge);
                first = pEI->v1;
                edges.erase(pEI->it);
                edgePoints.erase(pEI);
                pEI = edgePoints.begin();
                break;
            }
            if (pEI->v2.SquareDistance(last) <= tol3d) {
                last = pEI->v1;
                sorted.push_back(reverseEdge(*pEI->edge));
                edges.erase(pEI->it);
                edgePoints.erase(pEI);
                pEI = edgePoints.begin();
                break;
            }
            if (pEI->v1.SquareDistance(first) <= tol3d) {
                first = pEI->v2;
                sorted.push_front(reverseEdge(*pEI->edge));
                edges.erase(pEI->it);
                edgePoints.erase(pEI);
                pEI = edgePoints.begin();
                break;
            }
        }

        if ((pEI == edgePoints.end()) || (last.SquareDistance(first) <= tol3d)) {
            // no adjacent edge found or polyline is closed
            return sorted;
        }
    }

    return sorted;
}

TopoShape& TopoShape::makeElementOrderedWires(
    const std::vector<TopoShape>& shapes,
    const char* op,
    double tol,
    TopoShapeMap* output
)
{
    if (!op) {
        op = Part::OpCodes::Wire;
    }
    if (tol < Precision::Confusion()) {
        tol = Precision::Confusion();
    }

    std::vector<TopoShape> wires;
    std::list<TopoShape> edgeList;

    auto shape = TopoShape(getHistoryAlgorithm())
                     .makeElementCompound(shapes, "", SingleShapeCompoundCreationPolicy::returnShape);
    for (auto& edge : shape.getSubTopoShapes(TopAbs_EDGE)) {
        edgeList.push_back(edge);
    }

    while (!edgeList.empty()) {
        BRepBuilderAPI_MakeWire mkWire;
        std::vector<TopoShape> edges;
        for (auto& edge : sortEdges(edgeList, true, tol)) {
            edges.push_back(edge);
            mkWire.Add(TopoDS::Edge(edge.getShape()));
            // MakeWire will replace vertex of connected edge, which
            // effectively creat a new edge. So we need to update the shape
            // in order to preserve element mapping.
            edges.back().setShape(mkWire.Edge(), false);
            if (output) {
                (*output)[edges.back()] = edge;
            }
        }
        wires.emplace_back(mkWire.Wire());
        wires.back().mapSubElement(edges, op);
    }
    return makeElementCompound(wires, nullptr, SingleShapeCompoundCreationPolicy::returnShape);
}

bool TopoShape::_makeElementTransform(
    const TopoShape& shape,
    const Base::Matrix4D& mat,
    const char* op,
    CheckScale checkScale,
    CopyType copy
)
{
    if (checkScale == CheckScale::checkScale) {
        auto scaleType = mat.hasScale();
        if (scaleType != Base::ScaleType::NoScaling && scaleType != Base::ScaleType::Uniform) {
            makeElementGTransform(shape, mat, op, copy);
            return true;
        }
    }
    makeElementTransform(shape, convert(mat), op, copy);
    return false;
}

TopoShape& TopoShape::makeElementTransform(
    const TopoShape& shape,
    const gp_Trsf& trsf,
    const char* op,
    CopyType copy
)
{
    if (copy == CopyType::noCopy) {
        // OCCT checks the ScaleFactor against gp::Resolution() which is DBL_MIN!!!
        copy = trsf.ScaleFactor() * trsf.HVectorialPart().Determinant() < 0.
                || Abs(Abs(trsf.ScaleFactor()) - 1) > Precision::Confusion()
            ? CopyType::copy
            : CopyType::noCopy;
    }
    TopoShape tmp(shape);
    if (copy == CopyType::copy) {
        if (shape.isNull()) {
            FC_THROWM(NullShapeException, "Null input shape");
        }

        BRepBuilderAPI_Transform mkTrf(shape.getShape(), trsf, Standard_True);
        // TODO: calling Moved() is to make sure the shape has some Location,
        // which is necessary for STEP export to work. However, if we reach
        // here, it probably means BRepBuilderAPI_Transform has modified
        // underlying shapes (because of scaling), it will break compound child
        // parent relationship anyway. In short, STEP import/export will most
        // likely break badly if there is any scaling involved
        tmp.setShape(mkTrf.Shape().Moved(gp_Trsf()), false);
    }
    else {
        tmp.move(trsf);
    }

    if (op || (shape.Tag && shape.Tag != Tag)) {
        setShape(tmp._Shape);
        initCache();
        if (!Hasher) {
            Hasher = tmp.Hasher;
        }
        copyElementMap(tmp, op);
    }
    else {
        *this = tmp;
    }
    return *this;
}

// A plane under a general transform is a plane. BRepBuilderAPI_GTransform turns every surface into
// a B-spline, a plane into a bilinear patch (degree 1 x 1, 2 x 2 poles): the same points, but a
// face that is no plane to anything that reads its type (a profile or cap face picked by its
// plane, a refine's merge with a coplanar plane face, a comparison by surface type: FMCVW Case
// Base's Under-Acrylic Carveout, whose profile is the flat cap of a tool scaled per axis and cut
// from the part, ops#640). Each such patch that is a parallelogram gets its plane again, in
// place: the plane has the patch's own normal (u x v), so the face's orientation stands, and a
// plane's 2D curves are computed where they are read.
// Also called by TopoShape::transformGShape() (TopoShape.cpp), the transform the Python shape and
// the Scale feature use.
void planesAfterGTransform(const TopoDS_Shape& shape)
{
    BRep_Builder builder;
    for (TopExp_Explorer it(shape, TopAbs_FACE); it.More(); it.Next()) {
        const TopoDS_Face& face = TopoDS::Face(it.Current());
        TopLoc_Location location;
        const Handle(Geom_BSplineSurface) patch
            = Handle(Geom_BSplineSurface)::DownCast(BRep_Tool::Surface(face, location));
        if (patch.IsNull() || patch->UDegree() != 1 || patch->VDegree() != 1
            || patch->NbUPoles() != 2 || patch->NbVPoles() != 2 || patch->IsURational()
            || patch->IsVRational()) {
            continue;
        }
        const gp_Pnt origin = patch->Pole(1, 1);
        const gp_Vec alongU(origin, patch->Pole(2, 1));
        const gp_Vec alongV(origin, patch->Pole(1, 2));
        const gp_Vec normal = alongU.Crossed(alongV);
        const double size = std::max(alongU.Magnitude(), alongV.Magnitude());
        // a parallelogram: the fourth pole where the other three put it
        const gp_Pnt fourth = origin.Translated(alongU + alongV);
        if (size <= Precision::Confusion() || normal.Magnitude() <= 1e-12 * size * size
            || fourth.Distance(patch->Pole(2, 2)) > 1e-12 * std::max(1.0, size)) {
            continue;
        }
        const Handle(Geom_Plane) plane = new Geom_Plane(gp_Ax3(origin, gp_Dir(normal), gp_Dir(alongU)));
        builder.UpdateFace(face, plane, location, BRep_Tool::Tolerance(face));
    }
}

TopoShape& TopoShape::makeElementGTransform(
    const TopoShape& shape,
    const Base::Matrix4D& mat,
    const char* op,
    CopyType copy
)
{
    if (shape.isNull()) {
        FC_THROWM(NullShapeException, "Null input shape");
    }

    // if(!op) op = Part::OpCodes::Gtransform;
    gp_GTrsf matrix;
    matrix.SetValue(1, 1, mat[0][0]);
    matrix.SetValue(2, 1, mat[1][0]);
    matrix.SetValue(3, 1, mat[2][0]);
    matrix.SetValue(1, 2, mat[0][1]);
    matrix.SetValue(2, 2, mat[1][1]);
    matrix.SetValue(3, 2, mat[2][1]);
    matrix.SetValue(1, 3, mat[0][2]);
    matrix.SetValue(2, 3, mat[1][2]);
    matrix.SetValue(3, 3, mat[2][2]);
    matrix.SetValue(1, 4, mat[0][3]);
    matrix.SetValue(2, 4, mat[1][3]);
    matrix.SetValue(3, 4, mat[2][3]);

    // geometric transformation
    TopoShape tmp(shape);
    BRepBuilderAPI_GTransform mkTrf(shape.getShape(), matrix, copy == CopyType::copy);
    const TopoDS_Shape transformed = mkTrf.Shape();
    planesAfterGTransform(transformed);
    tmp.setShape(transformed, false);
    if (op || (shape.Tag && shape.Tag != Tag)) {
        setShape(tmp._Shape);
        initCache();
        if (!Hasher) {
            Hasher = tmp.Hasher;
        }
        copyElementMap(tmp, op);
    }
    else {
        *this = tmp;
    }
    return *this;
}

TopoShape& TopoShape::makeElementCopy(
    const TopoShape& shape,
    const char* op,
    bool copyGeom,
    bool copyMesh,
    ElementMapPolicy elementMapPolicy
)
{
    if (shape.isNull()) {
        return *this;
    }

    TopoShape tmp(shape);
    tmp.setShape(BRepBuilderAPI_Copy(shape.getShape(), copyGeom, copyMesh).Shape(), false);

    if (elementMapPolicy == ElementMapPolicy::Drop) {
        setShape(tmp._Shape);
        dropElementNaming();
        return *this;
    }

    if (op || (shape.Tag && shape.Tag != Tag)) {
        setShape(tmp._Shape);
        initCache();
        if (!Hasher) {
            Hasher = tmp.Hasher;
        }
        copyElementMap(tmp, op);
    }
    else {
        *this = tmp;
    }
    return *this;
}

const std::vector<TopoDS_Shape>& MapperSewing::modified(const TopoDS_Shape& s) const
{
    _res.clear();
    try {
        const auto& shape = maker.Modified(s);
        if (!shape.IsNull() && !shape.IsSame(s)) {
            _res.push_back(shape);
        }
        else {
            const auto& sshape = maker.ModifiedSubShape(s);
            if (!sshape.IsNull() && !sshape.IsSame(s)) {
                _res.push_back(sshape);
            }
        }
    }
    catch (const Standard_Failure& e) {
        if (FC_LOG_INSTANCE.isEnabled(FC_LOGLEVEL_LOG)) {
            FC_WARN("Exception on shape mapper: " << e.GetMessageString());
        }
    }
    return _res;
}

struct MapperThruSections: MapperMaker
{
    TopoShape firstProfile;
    TopoShape lastProfile;

    MapperThruSections(BRepOffsetAPI_ThruSections& tmaker, const std::vector<TopoShape>& profiles)
        : MapperMaker(tmaker)
    {
        if (!tmaker.FirstShape().IsNull()) {
            firstProfile = profiles.front();
        }
        if (!tmaker.LastShape().IsNull()) {
            lastProfile = profiles.back();
        }
    }
    const std::vector<TopoDS_Shape>& generated(const TopoDS_Shape& s) const override
    {
        MapperMaker::generated(s);
        if (!_res.empty()) {
            return _res;
        }
        try {
            auto& tmaker = dynamic_cast<BRepOffsetAPI_ThruSections&>(maker);
            auto shape = tmaker.GeneratedFace(s);
            if (!shape.IsNull()) {
                _res.push_back(shape);
            }
            if (firstProfile.getShape().IsSame(s) || firstProfile.findShape(s)) {
                _res.push_back(tmaker.FirstShape());
            }
            else if (lastProfile.getShape().IsSame(s) || lastProfile.findShape(s)) {
                _res.push_back(tmaker.LastShape());
            }
        }
        catch (const Standard_Failure& e) {
            if (FC_LOG_INSTANCE.isEnabled(FC_LOGLEVEL_LOG)) {
                FC_WARN("Exception on shape mapper: " << e.GetMessageString());
            }
        }
        return _res;
    }
};

// The mapper of the BRepFeat makers' up-to results: a Pad's up-to-face (BRepFeat_MakePrism) and,
// since ops#240, a Revolution's or Groove's (BRepFeat_MakeRevol). The V2 mapper works from shape
// identity alone: the sources' edges and vertices that are still the same shapes in the result.
struct MapperPrism: MapperMaker
{
    App::HistoryAlgorithm historyAlgorithm = App::HistoryAlgorithm::V2;

    // members for V1 algorithm mapper
    std::unordered_map<TopoDS_Shape, TopoDS_Shape, ShapeHasher, ShapeHasher> vertexMap;
    ShapeMapper::ShapeMap edgeMap;

    // members for V2 algorithm mapper. The claims are made in source order (ops#19); the maps only
    // look up, and generatedElements' hashes are seeded (NamingHash.h) to keep it that way.
    std::unordered_map<TopoDS_Shape, TopoDS_Shape, ShapeHasher, ShapeHasher> projectedElements;
    std::unordered_map<TopoDS_Shape, TopoDS_Shape, NamingHasher<ShapeHasher>, ShapeHasher>
        generatedElements;

    // `maker` is a BRepFeat maker, or in V2 any maker whose result holds the sources' edges and
    // vertices as they are (a plain prism of a profile face: makeElementPrismUntil()'s closed
    // form, ops#640): the V2 mapper names from the result's shape. Of the maker's history only
    // MapperMaker::modified() is asked, and a plain prism modifies nothing
    MapperPrism(
        BRepBuilderAPI_MakeShape& maker,
        const TopoShape& upTo,
        const std::vector<TopoShape>& sourceTopoShapes,
        const App::HistoryAlgorithm& historyVersion
    )
        : MapperMaker(maker)
        , historyAlgorithm(historyVersion)
    {
        ZoneScoped;
        (void)upTo;

        if (historyAlgorithm == App::HistoryAlgorithm::V1) {
            std::vector<TopoShape> shapes;
            if (auto* form = dynamic_cast<BRepFeat_Form*>(&maker)) {
                for (TopTools_ListIteratorOfListOfShape it(form->FirstShape()); it.More(); it.Next()) {
                    shapes.push_back(it.Value());
                }
            }

            if (shapes.size()) {
                // It seems that BRepFeat_MakePrism::newEdges() does not return
                // edges generated by extruding the profile vertices. The following
                // code assumes BRepFeat_MakePrism::myFShape is the profile, and
                // FirstShape() returns the corresponding faces in the new shape,
                // i.e. the bottom profile, and add all edges that shares a
                // vertex with the profiles as new edges.

                std::unordered_set<TopoDS_Shape, ShapeHasher, ShapeHasher> edgeSet;
                TopoShape bottom;
                bottom.makeElementCompound(
                    shapes,
                    nullptr,
                    TopoShape::SingleShapeCompoundCreationPolicy::returnShape
                );
                TopoShape shape(maker.Shape());
                for (auto& vertex : bottom.getSubShapes(TopAbs_VERTEX)) {
                    for (auto& e : shape.findAncestorsShapes(vertex, TopAbs_EDGE)) {
                        // Make sure to not visit the same edge twice.
                        // And check only edge that are not found in the bottom profile
                        if (!edgeSet.insert(e).second && !bottom.findShape(e)) {
                            auto otherVertex = TopExp::FirstVertex(TopoDS::Edge(e));
                            if (otherVertex.IsSame(vertex)) {
                                otherVertex = TopExp::LastVertex(TopoDS::Edge(e));
                            }
                            vertexMap[vertex] = otherVertex;
                        }
                    }
                }

                // Now map each edge in the bottom profile to the extrueded top
                // profile. vertexMap created above gives us each pair of vertexes
                // of the bottom and top profile. We use it to find the
                // corresponding edges in the top profile, what an extra criteria
                // for disambiguation. That is, the pair of edges (bottom and top)
                // must belong to the same face.
                for (auto& edge : bottom.getSubShapes(TopAbs_EDGE)) {
                    std::vector<int> indices;
                    auto first = TopExp::FirstVertex(TopoDS::Edge(edge));
                    auto last = TopExp::LastVertex(TopoDS::Edge(edge));
                    auto itFirst = vertexMap.find(first);
                    auto itLast = vertexMap.find(last);
                    if (itFirst == vertexMap.end() || itLast == vertexMap.end()) {
                        continue;
                    }
                    std::vector<TopoShape> faces;
                    for (int idx : shape.findAncestors(edge, TopAbs_FACE)) {
                        faces.push_back(shape.getSubTopoShape(TopAbs_FACE, idx));
                    }
                    if (faces.empty()) {
                        continue;
                    }
                    for (int idx : shape.findAncestors(itFirst->second, TopAbs_EDGE)) {
                        auto e = shape.getSubTopoShape(TopAbs_EDGE, idx);
                        if (!e.findShape(itLast->second)) {
                            continue;
                        }
                        for (auto& face : faces) {
                            if (!face.findShape(e.getShape())) {
                                continue;
                            }
                            auto& entry = edgeMap[edge];
                            if (entry.shapeSet.insert(e.getShape()).second) {
                                entry.shapes.push_back(e.getShape());
                            }
                        }
                    }
                }
            }
        }
        else if (historyAlgorithm == App::HistoryAlgorithm::V2) {
            // Source edges and vertices with their shapes in the result, in source order: type
            // (face, edge, vertex), input, index in the input. Which source claims which result
            // element below depends on this order.
            std::vector<std::pair<TopoDS_Shape, TopoDS_Shape>> sourceElementRemap;
            std::unordered_map<TopoDS_Shape, std::size_t, NamingHasher<ShapeHasher>, ShapeHasher>
                sourceElementRemapIndex;
            // generatedElements' entries in the order they were claimed
            std::vector<std::pair<TopoDS_Shape, TopoDS_Shape>> generatedElementsInOrder;
            std::unordered_map<TopoDS_Shape, TopoDS_Shape, ShapeHasher, ShapeHasher> lowerSourceToFaceMap;
            std::unordered_set<TopoDS_Shape, ShapeHasher, ShapeHasher> allMappedElements;
            std::array<TopAbs_ShapeEnum, 3> mapTypes = {TopAbs_FACE, TopAbs_EDGE, TopAbs_VERTEX};
            const TopoDS_Shape& extrudedShape = maker.Shape();

            TopTools_IndexedDataMapOfShapeListOfShape edgeToFaceMap;
            TopTools_IndexedDataMapOfShapeListOfShape vertexToEdgeMap;

            for (const TopAbs_ShapeEnum& type : mapTypes) {
                TopTools_IndexedMapOfShape extrudedShapeMap;
                TopExp::MapShapes(extrudedShape, type, extrudedShapeMap);

                for (const TopoShape& sourceTopoShape : sourceTopoShapes) {
                    TopTools_IndexedMapOfShape sourceShapeMap;
                    TopExp::MapShapes(sourceTopoShape.getShape(), type, sourceShapeMap);

                    for (int sourceElementIdx = 1; sourceElementIdx <= sourceShapeMap.Extent();
                         sourceElementIdx++) {
                        const TopoDS_Shape& sourceShape = sourceShapeMap(sourceElementIdx);

                        allMappedElements.insert(sourceShape);

                        if (sourceShape.ShapeType() == TopAbs_FACE) {
                            TopTools_IndexedMapOfShape faceEdgeMap;
                            TopExp::MapShapes(sourceShape, TopAbs_EDGE, faceEdgeMap);

                            for (int sourceEdgeIdx = 1; sourceEdgeIdx <= faceEdgeMap.Extent();
                                 sourceEdgeIdx++) {
                                auto emplaceIterator = lowerSourceToFaceMap.try_emplace(
                                    faceEdgeMap(sourceEdgeIdx),
                                    sourceShape
                                );

                                if (!emplaceIterator.second) {
                                    // don't allow duplicates
                                    lowerSourceToFaceMap.erase(emplaceIterator.first);
                                }
                            }
                        }
                        else {
                            for (int extrudedElementIdx = 1;
                                 extrudedElementIdx <= extrudedShapeMap.Extent();
                                 extrudedElementIdx++) {
                                const TopoDS_Shape& currentExtrusionShape = extrudedShapeMap(
                                    extrudedElementIdx
                                );

                                if (currentExtrusionShape.IsSame(sourceShape)) {
                                    allMappedElements.insert(sourceShape);
                                    auto remapIterator = sourceElementRemapIndex.try_emplace(
                                        sourceShape,
                                        sourceElementRemap.size()
                                    );
                                    if (remapIterator.second) {
                                        sourceElementRemap.emplace_back(
                                            sourceShape,
                                            currentExtrusionShape
                                        );
                                    }
                                    else {
                                        sourceElementRemap[remapIterator.first->second].second
                                            = currentExtrusionShape;
                                    }
                                    break;
                                }
                            }
                        }
                    }
                }
            }

            TopExp::MapShapesAndAncestors(extrudedShape, TopAbs_EDGE, TopAbs_FACE, edgeToFaceMap);

            TopExp::MapShapesAndAncestors(extrudedShape, TopAbs_VERTEX, TopAbs_EDGE, vertexToEdgeMap);

            // map extruded shapes (edge -> face, vertex -> edge)
            for (const auto& sourceShapeEntry : sourceElementRemap) {
                const TopAbs_ShapeEnum type = sourceShapeEntry.first.ShapeType();
                const TopTools_ListOfShape* ancestors = nullptr;

                if (type == TopAbs_EDGE) {
                    ancestors = &edgeToFaceMap.FindFromKey(sourceShapeEntry.second);
                }
                else if (type == TopAbs_VERTEX) {
                    ancestors = &vertexToEdgeMap.FindFromKey(sourceShapeEntry.second);
                }

                if (ancestors != nullptr) {
                    TopTools_ListOfShape::Iterator ancestorsIterator {*ancestors};

                    for (; ancestorsIterator.More(); ancestorsIterator.Next()) {
                        const TopoDS_Shape& ancestor = ancestorsIterator.Value();

                        if (allMappedElements.count(ancestor) == 0) {
                            generatedElements[sourceShapeEntry.first] = ancestor;
                            generatedElementsInOrder.emplace_back(sourceShapeEntry.first, ancestor);
                            allMappedElements.insert(ancestor);

                            break;
                        }
                    }
                }
            }

            for (const auto& generatedElementEntry : generatedElementsInOrder) {
                TopTools_IndexedMapOfShape projectedElementMap;
                TopExp::MapShapes(
                    generatedElementEntry.second,
                    generatedElementEntry.first.ShapeType(),
                    projectedElementMap
                );

                for (int projectedShapeIdx = 1; projectedShapeIdx <= projectedElementMap.Extent();
                     projectedShapeIdx++) {
                    const TopoDS_Shape& projectedShape = projectedElementMap(projectedShapeIdx);

                    if (allMappedElements.count(projectedShape) == 0) {
                        projectedElements[generatedElementEntry.first] = projectedShape;
                        allMappedElements.insert(projectedShape);

                        if (projectedShape.ShapeType() == TopAbs_EDGE) {
                            const auto& edgeToFaceIterator = lowerSourceToFaceMap.find(
                                generatedElementEntry.first
                            );

                            if (edgeToFaceIterator != lowerSourceToFaceMap.end()) {
                                const TopTools_ListOfShape& faceAncestors
                                    = edgeToFaceMap.FindFromKey(projectedShape);
                                TopTools_ListOfShape::Iterator faceAncestorsIterator {faceAncestors};

                                for (; faceAncestorsIterator.More(); faceAncestorsIterator.Next()) {
                                    const TopoDS_Shape& projectedFace = faceAncestorsIterator.Value();

                                    if (allMappedElements.count(projectedFace) == 0) {
                                        projectedElements[edgeToFaceIterator->second] = projectedFace;
                                        allMappedElements.insert(projectedFace);
                                    }
                                }
                            }
                        }

                        break;
                    }
                }
            }
        }
    }
    const std::vector<TopoDS_Shape>& generated(const TopoDS_Shape& s) const override
    {
        _res.clear();

        if (historyAlgorithm == App::HistoryAlgorithm::V1) {
            switch (s.ShapeType()) {
                case TopAbs_VERTEX: {
                    auto it = vertexMap.find(s);
                    if (it != vertexMap.end()) {
                        _res.push_back(it->second);
                        return _res;
                    }
                    break;
                }
                case TopAbs_EDGE: {
                    auto it = edgeMap.find(s);
                    if (it != edgeMap.end()) {
                        return it->second.shapes;
                    }
                    break;
                }
                default:
                    break;
            }
            MapperMaker::generated(s);
        }
        else if (historyAlgorithm == App::HistoryAlgorithm::V2) {
            auto generatedMapIterator = generatedElements.find(s);

            if (generatedMapIterator != generatedElements.end()
                && !generatedMapIterator->second.IsNull()) {
                _res.push_back(generatedMapIterator->second);
            }
        }

        return _res;
    }

    const std::vector<TopoDS_Shape>& projected(const TopoDS_Shape& s) const override
    {
        _res.clear();

        if (historyAlgorithm == App::HistoryAlgorithm::V2) {
            auto projectedMapIterator = projectedElements.find(s);

            if (projectedMapIterator != projectedElements.end()
                && !projectedMapIterator->second.IsNull()) {
                _res.push_back(projectedMapIterator->second);
            }
        }

        return _res;
    };
};

TopoShape& TopoShape::makeElementFilledFace(
    const std::vector<TopoShape>& _shapes,
    const BRepFillingParams& params,
    const char* op
)
{
    if (!op) {
        op = Part::OpCodes::FilledFace;
    }
    BRepOffsetAPI_MakeFilling maker(
        params.degree,
        params.ptsoncurve,
        params.numiter,
        params.anisotropy,
        params.tol2d,
        params.tol3d,
        params.tolG1,
        params.tolG2,
        params.maxdeg,
        params.maxseg
    );

    if (!params.surface.isNull() && params.surface.getShape().ShapeType() == TopAbs_FACE) {
        maker.LoadInitSurface(TopoDS::Face(params.surface.getShape()));
    }

    std::vector<TopoShape> shapes;
    for (auto& s : _shapes) {
        expandCompound(s, shapes);
    }

    TopoShapeMap output;
    auto getOrder = [&](const TopoDS_Shape& s) {
        auto it = params.orders.find(s);
        if (it == params.orders.end()) {
            auto iter = output.find(s);
            if (iter != output.end()) {
                it = params.orders.find(iter->second.getShape());
            }
        }
        if (it != params.orders.end()) {
            return static_cast<GeomAbs_Shape>(it->second);
        }
        return GeomAbs_C0;
    };

    auto getSupport = [&](const TopoDS_Shape& s) {
        TopoDS_Face support;
        auto it = params.supports.find(s);
        if (it == params.supports.end()) {
            auto iter = output.find(s);
            if (iter != output.end()) {
                it = params.supports.find(iter->second.getShape());
            }
        }
        if (it != params.supports.end()) {
            if (!it->second.IsNull() && it->second.ShapeType() == TopAbs_FACE) {
                support = TopoDS::Face(it->second);
            }
        }
        return support;
    };

    auto findBoundary = [](std::vector<TopoShape>& shapes) -> TopoShape {
        // Find a wire (preferably a closed one) to be used as the boundary.
        int i = -1;
        int boundIdx = -1;
        for (auto& s : shapes) {
            ++i;
            if (s.isNull() || !s.hasSubShape(TopAbs_EDGE) || s.shapeType() != TopAbs_WIRE) {
                continue;
            }
            if (BRep_Tool::IsClosed(TopoDS::Wire(s.getShape()))) {
                boundIdx = i;
                break;
            }
            else if (boundIdx < 0) {
                boundIdx = i;
            }
        }
        if (boundIdx >= 0) {
            auto res = shapes[boundIdx];
            shapes.erase(shapes.begin() + boundIdx);
            return res;
        }
        return TopoShape();
    };

    TopoShape bound;
    std::vector<TopoShape> wires;
    if (params.boundary_begin >= 0 && params.boundary_end > params.boundary_begin
        && params.boundary_end <= (int)shapes.size()) {
        if (params.boundary_end - 1 != params.boundary_begin
            || shapes[params.boundary_begin].shapeType() != TopAbs_WIRE) {
            std::vector<TopoShape> edges;
            edges.insert(
                edges.end(),
                shapes.begin() + params.boundary_begin,
                shapes.begin() + params.boundary_end
            );
            wires = TopoShape(0, Hasher, getHistoryAlgorithm())
                        .makeElementWires(edges, "", 0.0, ConnectionPolicy::mergeWithTolerance, &output)
                        .getSubTopoShapes(TopAbs_WIRE);
            shapes.erase(shapes.begin() + params.boundary_begin, shapes.begin() + params.boundary_end);
        }
    }
    else {
        bound = findBoundary(shapes);
        if (bound.isNull()) {
            // If no boundary is found, then try to build one.
            std::vector<TopoShape> edges;
            for (auto it = shapes.begin(); it != shapes.end();) {
                if (it->shapeType(true) == TopAbs_EDGE) {
                    edges.push_back(*it);
                    it = shapes.erase(it);
                }
                else {
                    ++it;
                }
            }
            if (edges.size()) {
                wires = TopoShape(0, Hasher, getHistoryAlgorithm())
                            .makeElementWires(edges, "", 0.0, ConnectionPolicy::mergeWithTolerance, &output)
                            .getSubTopoShapes(TopAbs_WIRE);
            }
        }
    }

    if (bound.isNull()) {
        bound = findBoundary(wires);
    }

    if (bound.isNull()) {
        FC_THROWM(Base::CADKernelError, "No boundary wire");
    }

    // Since we've only selected one wire for boundary, return all the
    // other edges in shapes to be added as non boundary constraints
    shapes.insert(shapes.end(), wires.begin(), wires.end());

    // Must fix wire connection to avoid OCC crash in BRepFill_Filling.cxx WireFromList()
    // https://github.com/Open-Cascade-SAS/OCCT/blob/1c96596ae7ba120a678021db882857e289c73947/src/BRepFill/BRepFill_Filling.cxx#L133
    // The reason of crash is because the wire connection tolerance is too big.
    // The crash can be fixed by simply checking itl.More() before calling Remove().
    bound.fix(Precision::Confusion(), Precision::Confusion(), Precision::Confusion());

    for (const auto& e : bound.getOrderedEdges()) {
        maker.Add(
            TopoDS::Edge(e.getShape()),
            getSupport(e.getShape()),
            getOrder(e.getShape()),
            /*IsBound*/ Standard_True
        );
    }

    for (const auto& s : shapes) {
        if (s.isNull()) {
            continue;
        }
        const auto& sh = s.getShape();
        if (sh.ShapeType() == TopAbs_WIRE) {
            for (const auto& e : s.getSubShapes(TopAbs_EDGE)) {
                maker.Add(
                    TopoDS::Edge(e),
                    getSupport(e),
                    getOrder(e),
                    /*IsBound*/ Standard_False
                );
            }
        }
        else if (sh.ShapeType() == TopAbs_EDGE) {
            maker.Add(
                TopoDS::Edge(sh),
                getSupport(sh),
                getOrder(sh),
                /*IsBound*/ Standard_False
            );
        }
        else if (sh.ShapeType() == TopAbs_FACE) {
            maker.Add(TopoDS::Face(sh), getOrder(sh));
        }
        else if (sh.ShapeType() == TopAbs_VERTEX) {
            maker.Add(BRep_Tool::Pnt(TopoDS::Vertex(sh)));
        }
    }

#if OCC_VERSION_HEX >= 0x070600
    maker.Build(std::make_unique<Part::ProgressIndicator>()->Start());
#else
    maker.Build();
#endif
    if (!maker.IsDone()) {
        FC_THROWM(Base::CADKernelError, "Failed to created face by filling edges");
    }
    return makeElementShape(maker, _shapes, op);
}

// TODO:  This method does not appear to ever be called in the codebase, and it is probably
// broken, because using TopoShape() with no parameters means the result will not have an
// element Map.
// TopoShape& TopoShape::makeElementSolid(const std::vector<TopoShape>& shapes, const char* op)
//{
//    return makeElementSolid(TopoShape().makeElementCompound(shapes), op);
//}

TopoShape& TopoShape::makeElementSolid(const TopoShape& shape, const char* op)
{
    if (!op) {
        op = Part::OpCodes::Solid;
    }

    if (shape.isNull()) {
        FC_THROWM(NullShapeException, "Null shape");
    }

    // first, if we were given a compsolid, try making a solid out of it
    TopoDS_CompSolid compsolid;
    int count = 0;
    for (const auto& s : shape.getSubShapes(TopAbs_COMPSOLID)) {
        ++count;
        compsolid = TopoDS::CompSolid(s);
        if (count > 1) {
            break;
        }
    }
    if (count == 0) {
        // no compsolids. Get shells...
        BRepBuilderAPI_MakeSolid mkSolid;
        count = 0;
        for (const auto& s : shape.getSubShapes(TopAbs_SHELL)) {
            ++count;
            mkSolid.Add(TopoDS::Shell(s));
        }

        if (count == 0) {  // no shells?
            FC_THROWM(Base::CADKernelError, "No shells or compsolids found in shape");
        }

        if (!mkSolid.IsDone()) {
            FC_THROWM(Base::CADKernelError, "Failed to create a solid in makeElementSolid!");
        }

        makeElementShape(mkSolid, shape, op);

        TopoDS_Solid solid = TopoDS::Solid(_Shape);
        MassProperties::orientClosedSolid(solid);
        setShape(solid, false);
    }
    else if (count == 1) {
        BRepBuilderAPI_MakeSolid mkSolid(compsolid);
        makeElementShape(mkSolid, shape, op);
    }
    else {  // if (count > 1)
        FC_THROWM(
            Base::CADKernelError,
            "Only one compsolid can be accepted. "
            "Provided shape has more than one compsolid."
        );
    }
    return *this;
}

TopoShape& TopoShape::makeElementMirror(const TopoShape& shape, const gp_Ax2& ax2, const char* op)
{
    if (!op) {
        op = Part::OpCodes::Mirror;
    }

    if (shape.isNull()) {
        FC_THROWM(NullShapeException, "Null shape");
    }
    gp_Trsf mat;
    mat.SetMirror(ax2);
    // Note: Do NOT extract and pre-multiply the shape's Location/Placement here.
    // BRepBuilderAPI_Transform correctly handles shapes with Location already.
    // Pre-multiplying would double-apply the placement, causing incorrect results
    // for shapes with non-identity Placement. See GitHub issue #20834.
    BRepBuilderAPI_Transform mkTrf(shape.getShape(), mat);
    return makeElementShape(mkTrf, shape, op);
}

TopoShape& TopoShape::makeElementSlice(
    const TopoShape& shape,
    const Base::Vector3d& dir,
    double distance,
    const char* op
)
{
    if (shape.isNull()) {
        FC_THROWM(NullShapeException, "Null shape");
    }
    TopoCrossSection cs(dir.x, dir.y, dir.z, shape, op);
    TopoShape res = cs.slice(1, distance);
    setShape(res._Shape);
    Hasher = res.Hasher;
    resetElementMap(res.elementMap());
    return *this;
}

TopoShape& TopoShape::makeElementSlices(
    const TopoShape& shape,
    const Base::Vector3d& dir,
    const std::vector<double>& distances,
    const char* op
)
{
    std::vector<TopoShape> wires;
    TopoCrossSection cs(dir.x, dir.y, dir.z, shape, op);
    int index = 0;
    for (auto& distance : distances) {
        cs.slice(++index, distance, wires);
    }
    return makeElementCompound(wires, op, SingleShapeCompoundCreationPolicy::returnShape);
}

TopoShape& TopoShape::replaceElementShape(
    const TopoShape& shape,
    const std::vector<std::pair<TopoShape, TopoShape>>& s
)
{
    if (shape.isNull()) {
        FC_THROWM(NullShapeException, "Null shape");
    }
    BRepTools_ReShape reshape;
    std::vector<TopoShape> shapes;
    shapes.reserve(s.size() + 1);
    for (auto& v : s) {
        if (v.first.isNull() || v.second.isNull()) {
            FC_THROWM(NullShapeException, "Null input shape");
        }
        reshape.Replace(v.first.getShape(), v.second.getShape());
        shapes.push_back(v.second);
    }
    // TODO:  This does not work when replacing a shape in a compound.  Should we replace with
    // something else?
    //  Note that remove works with a compound.
    shapes.push_back(shape);
    setShape(reshape.Apply(shape.getShape(), TopAbs_SHAPE));
    mapSubElement(shapes);
    return *this;
}

TopoShape& TopoShape::removeElementShape(const TopoShape& shape, const std::vector<TopoShape>& s)
{
    if (shape.isNull()) {
        FC_THROWM(NullShapeException, "Null shape");
    }
    BRepTools_ReShape reshape;
    for (auto& sh : s) {
        if (sh.isNull()) {
            FC_THROWM(NullShapeException, "Null input shape");
        }
        reshape.Remove(sh.getShape());
    }
    setShape(reshape.Apply(shape.getShape(), TopAbs_SHAPE));
    mapSubElement(shape);
    return *this;
}

namespace
{
/** Builds a fillet or chamfer maker: true when OCCT fails with StdFail_NotDone (ops#300) or another
 * of its errors (ops#999: Standard_ProgramError from TopOpeBRepDS where a round ends on a wall tangent
 * to its end plane), the failures the exact construction may build instead. Out of memory propagates.
 * A read of the null page inside OCCT's build is one of its errors (ops#1221,
 * KernelBudget::buildCatchingNullReads()): Standard_ProgramError, or "not done" where OCCT's own
 * handler took it.
 * @param error Receives what OCCT threw, if it threw
 * @param contour Receives the edges of the maker's contours, read before the build
 * @param nullRead Receives whether OCCT read the null page, and where that left the maker
 */
bool buildDressUpFailed(
    BRepFilletAPI_LocalOperation& maker,
    std::exception_ptr& error,
    std::vector<TopoDS_Shape>& contour,
    KernelBudget::NullRead& nullRead
)
{
    for (int i = 1; i <= maker.NbContours(); ++i) {
        for (int j = 1; j <= maker.NbEdges(i); ++j) {
            contour.push_back(maker.Edge(i, j));
        }
    }
    try {
        KernelBudget::buildCatchingNullReads([&maker]() { maker.Build(); }, nullRead);
    }
    catch (const Standard_OutOfMemory&) {
        throw;
    }
    catch (const OSD_Signal&) {
        // A signal turned into an exception (Part::SignalException on Linux): no failure to retry
        throw;
    }
    catch (const OSD_Exception&) {
        throw;
    }
    catch (const Standard_Failure&) {
        error = std::current_exception();
        return true;
    }
    return !maker.IsDone();
}

/** Whether OCCT built the dress-up invalid without an error (ops#297), which the exact construction
 * may build instead. If it doesn't, the invalid result is returned as before, noted with the
 * construction's reason (FilletFallback::noteInvalidResult()): the feature's check
 * (Part::checkDressUp()) repairs it or fails, and the Python API raises (decision 418, ops#640).
 * Checked where the maker changed its input \a base (KernelBudget::checkValidChanged(): the faces
 * it made or changed and their neighbours, its shells and solids whole; perf profile 3, ops#640).
 */
bool builtInvalid(BRepFilletAPI_LocalOperation& maker, const TopoDS_Shape& base)
{
    return !KernelBudget::checkValidChanged(maker.Shape(), base);
}

/** Raises OCCT's error for a maker that failed, as before the exact construction: what it threw,
 * or StdFail_NotDone, with why the exact construction refused appended (ops#601): "BRep_API:
 * command not done (exact construction refused: <reason>)". The maker must not be built again:
 * ChFi3d crashes on a second build after a failed one.
 */
[[noreturn]] void raiseDressUpError(
    const BRepBuilderAPI_MakeShape& maker,
    const std::exception_ptr& error,
    const std::string& reason
)
{
    std::string message = "BRep_API: command not done";
    try {
        if (error) {
            std::rethrow_exception(error);
        }
        maker.Check();
    }
    catch (const StdFail_NotDone& e) {
        if (reason.empty()) {
            throw;
        }
        if (e.GetMessageString() && *e.GetMessageString()) {
            message = e.GetMessageString();
        }
    }
    catch (const Standard_OutOfMemory&) {
        throw;
    }
    catch (const OSD_Signal&) {
        throw;
    }
    catch (const OSD_Exception&) {
        throw;
    }
    catch (const Standard_Failure& e) {
        // ops#999: another of OCCT's errors (Standard_ProgramError) keeps its class and text in
        // the message, with the construction's reason as for StdFail_NotDone
        if (reason.empty()) {
            throw;
        }
        message = std::string(e.ExceptionType()) + " "
            + (e.GetMessageString() ? e.GetMessageString() : "");
    }
    if (!reason.empty()) {
        message += " (exact construction refused: " + reason + ")";
    }
    throw StdFail_NotDone(message.c_str());
}

/** The chamfer's error where an edge ends in a cusp and the exact construction refused: names the
 * selected edges that end in one by their names in \a shape ("Edge5, Edge7"). */
[[noreturn]] void raiseCuspError(
    const TopoShape& shape,
    const std::vector<TopoShape>& edges,
    const TopoShape& input,
    const std::vector<TopoShape>& inputEdges,
    const std::string& reason
)
{
    std::vector<TopoDS_Shape> picked;
    picked.reserve(inputEdges.size());
    for (const auto& edge : inputEdges) {
        picked.push_back(edge.getShape());
    }
    std::vector<std::size_t> which;
    FilletFallback::endsInCusp(input.getShape(), picked, &which);
    std::string names;
    for (const std::size_t i : which) {
        if (i >= edges.size()) {
            continue;
        }
        names += (names.empty() ? "" : ", ") + TopoShape::shapeName(TopAbs_EDGE)
            + std::to_string(shape.findShape(edges[i].getShape()));
    }
    FC_THROWM(
        Base::CADKernelError,
        "The chamfer of " << (names.empty() ? std::string("an edge") : names)
                          << " ends in a cusp, where OCCT's chamfer differs from Onshape's; its exact "
                             "construction refused: "
                          << reason
    );
}

/// The error for OCCT's valid result that changes the volume the wrong way (ops#762)
[[noreturn]] void raiseWrongWayError(const char* what, const std::string& how, const std::string& reason)
{
    FC_THROWM(
        Base::CADKernelError,
        what << " as OCCT builds it " << how << "; its exact construction refused: " << reason
    );
}

/// How many makeElementFillet()/makeElementChamfer() calls are open on this thread: 1 in the
/// outermost one, more in a stage's own dress-up (ops#1485)
thread_local int openDressUps = 0;  // NOLINT(cppcoreguidelines-avoid-non-const-global-variables)

/// Counts the dress-up it is made in as open while it lives
struct OpenDressUp
{
    OpenDressUp()
    {
        ++openDressUps;
    }
    ~OpenDressUp()
    {
        --openDressUps;
    }
    OpenDressUp(const OpenDressUp&) = delete;
    OpenDressUp& operator=(const OpenDressUp&) = delete;
    OpenDressUp(OpenDressUp&&) = delete;
    OpenDressUp& operator=(OpenDressUp&&) = delete;
};

/// Takes fullRoundNote out of a refusal's reason, and whether it was there (ops#1595)
bool takeFullRoundNote(std::string& reason)
{
    const std::string note = FilletFallback::fullRoundNote;
    bool found = false;
    for (size_t at = reason.find(note); at != std::string::npos; at = reason.find(note, at)) {
        reason.erase(at, note.size());
        found = true;
    }
    return found;
}

/** The warning where OCCT's result, invalid as built and made valid only by the touches' cut, stands
 * although a check refuses it and every construction refused (ops#1485 way 2): before the cut such a
 * result was not checked, and the feature repaired it into a solid
 */
std::string touchCutKeptWarning(const char* what, const std::string& why, const std::string& reason)
{
    return std::string(what)
        + " is OCCT's result where a hole touches its band, kept as it was built before the "
          "touches were cut although "
        + why + ", which may not be Onshape's; its exact construction refused: " + reason;
}

[[noreturn]] void raiseThinFaceError(const char* what, const std::string& reason)
{
    FC_THROWM(
        Base::CADKernelError,
        what << " would leave a face of zero width (a face it consumes whole, or a sliver "
                "narrower than its tolerance), and its exact construction refused: "
             << reason
    );
}

/// What the worker made of a dress-up (kernel safety S1)
struct DressUpOutcome
{
    bool failed {false};
    bool thin {false};
    /// The result is invalid: as cut where touchCut holds a cut, else OCCT's own result
    bool invalid {false};
    /// OCCT's result with the touches of its edges cut (Part::cutTouches(), ops#1471), measured in
    /// place of OCCT's own so that both sides of a touch take the same route; empty without one
    Part::TouchCut touchCut;
    /// OCCT's own result, uncut, is invalid
    bool rawInvalid {false};
    /// A chamfer whose edge ends in a cusp (FilletFallback::endsInCusp()), whether OCCT's result
    /// is valid or not: the exact construction, or an error that names the edge (kernel layer
    /// step 1, ops#640)
    bool cusp {false};
    /// A fillet with a concave arc ending where its tangent chain turns convex at a vertex of 4
    /// edges (FilletFallback::endsInOverflow()): the exact construction, or an error
    bool turns {false};
    /// An arc whose two ends lie on one plane that misses its axis, its tool closing into a ring
    /// past them (FilletFallback::endsInRing(), ops#888): OCCT's result, valid or not, is not
    /// Onshape's; the exact construction, or an error
    bool ring {false};
    /// OCCT's valid result changes the volume the wrong way (FilletFallback::wrongWay(), ops#762):
    /// the exact construction, or an error with this text
    std::string wrongWay;
    std::exception_ptr occtError;
    /// OCCT's maker read the null page while it built (ops#1221): its failure
    KernelBudget::NullRead nullRead {KernelBudget::NullRead::None};
    bool constructed {false};
    /// buildDressUp() asked the construction at the limit after OCCT (not the preferred route
    /// alone): where the touch limit (ops#1471 R1) may be asked after it
    bool limitAsked {false};
    /// Constructed before OCCT ran (FilletFallback::preferConstruction()): the maker wasn't built
    bool preferred {false};
    /// Constructed before OCCT ran by the vertex mitres' scope (FilletFallback::mitreVertices(),
    /// ops#1136): preferred is set too
    bool vertexMitred {false};
    /// Why the vertex mitres' scope refused, where it was asked: appended to reason where today's
    /// route refuses too
    std::string vertexMitreReason;
    /// The preferred construction refused, its rim rounds because another part of the body lies
    /// within their reach (Construction::rimBlocked): OCCT's round would run through that part,
    /// so the maker wasn't built and the caller raises an error
    bool blocked {false};
    /// OCCT built a result, but the selection has a reflex corner with a circle
    /// (FilletFallback::reflexCircleCorner()), where its rounds don't meet in Onshape's mitre:
    /// the exact construction, or an error
    bool reflexFirst {false};
    /// The mitre corners' scope was asked on OCCT's invalid result (ops#941), and refused or
    /// built a mitre that was off: the reverse order's result is not asked again
    bool mitreAsked {false};
    /// OCCT's result is invalid and the construction built it only with the wider scope
    /// (ops#989): the reverse order's valid result, which stood before, still comes first
    bool widerAfterInvalid {false};
    /// OCCT's result is valid, and the feature's own check refused it on an earlier build of the
    /// same selection (FilletFallback::RefusedResultScope, ops#990): the construction, else OCCT's
    bool refused {false};
    FilletFallback::Construction construction;
    /// The construction's refusal named a full round (FilletFallback::fullRoundNote, ops#1595)
    bool fullRound {false};
    std::string reason;
};

/** What a constant-radius fillet's outermost makeElementFillet() on this thread left for the
 * feature's verdict (FilletFallback::contractUnmet(), ops#1303 step 8): the route's input, the
 * contour (the selection on it plus the maker's contours) and the radius measured against */
struct ContractContext
{
    bool set {false};
    TopoDS_Shape input;
    /// The shape makeElementFillet() returned: where the feature's repair changed it (dropped a
    /// fin or loose parts), sign and rho are read on this one (fx 9)
    TopoDS_Shape returned;
    std::vector<TopoDS_Shape> contour;
    double radius {0.0};
    std::string by;
    std::size_t selected {0};
    /// Other copies of \a input a route built on, its subshapes in the same order (15.19)
    std::vector<TopoDS_Shape> copies;
    /// Where \a input is a copy the route built on (15.18): the base and contour train 11 measured
    /// against, which a refusal is measured against again (15.22: no new refusals)
    TopoDS_Shape original;
    std::vector<TopoDS_Shape> originalContour;
};
thread_local ContractContext lastContract;  // NOLINT(cppcoreguidelines-avoid-non-const-global-variables)
/// The context the last verdict on this thread consumed, kept for the feature's later replacements
/// of the shape it judged (step 9: report-only verdicts on them; cleared by the next outermost scope)
thread_local ContractContext judgedContract;  // NOLINT(cppcoreguidelines-avoid-non-const-global-variables)

/// An environment variable's value, empty when unset
std::string contractEnv(const char* name)
{
#ifdef _MSC_VER
    char* value = nullptr;
    std::size_t size = 0;
    if (_dupenv_s(&value, &size, name) != 0 || !value) {
        return {};
    }
    std::string result(value);
    std::free(value);
    return result;
#else
    const char* value = std::getenv(name);  // NOLINT(concurrency-mt-unsafe)
    return value ? std::string(value) : std::string();
#endif
}

/// The report file (FREECAD_CH_FILLET_CONTRACT), empty when unset
const std::string& contractPath()
{
    static const std::string value = contractEnv("FREECAD_CH_FILLET_CONTRACT");
    return value;
}

/// The fillet's contract is enforced (step 8), unless FREECAD_CH_FILLET_CONTRACT_ENFORCE is 0
/// (diagnostic runs only)
bool contractEnforced()
{
    static const bool value = contractEnv("FREECAD_CH_FILLET_CONTRACT_ENFORCE") != "0";
    return value;
}

/// FREECAD_CH_FILLET_CONTRACT_SCALE: the sizes measured against, times this (the sensitivity
/// runs: a round built at 1.05 r measured as one of r); default 1
double contractScale()
{
    static const double value = [] {
        const std::string p = contractEnv("FREECAD_CH_FILLET_CONTRACT_SCALE");
        const double v = p.empty() ? 1.0 : std::atof(p.c_str());
        return v > 0 ? v : 1.0;
    }();
    return value;
}

/** FilletFallback::contractMeasure() of \a shape against \a from on exact copies of both and of
 * the contour (one copy keeps the faces they share), so that nothing the feature goes on to use is
 * touched, under KernelBudget::UncountedTime, a null-page read caught; never throws. The sizes
 * are as measured against (scaled by the caller). \a wholeChecked: \a shape has passed a check of all
 * of it, which contractMeasure() then doesn't repeat. */
std::string measureContractCopy(
    const TopoDS_Shape& shape,
    const TopoDS_Shape& from,
    const std::vector<TopoDS_Shape>& contour,
    bool fillet,
    double size1,
    double size2,
    int chamferMode,
    const std::vector<double>& distances,
    bool wholeChecked = false
)
{
    // Not counted against the feature's time limit, so no later rung runs differently
    const KernelBudget::UncountedTime uncounted;
    try {
        BRep_Builder builder;
        TopoDS_Compound pair;
        builder.MakeCompound(pair);
        builder.Add(pair, from);
        builder.Add(pair, shape);
        for (const auto& edge : contour) {
            builder.Add(pair, edge);
        }
        const TopoDS_Shape copy = KernelBudget::exactCopy(pair);
        std::vector<TopoDS_Shape> parts;
        for (TopoDS_Iterator it(copy); it.More(); it.Next()) {
            parts.push_back(it.Value());
        }
        if (parts.size() != contour.size() + 2) {
            return "copy failed";
        }
        std::string measures = "copy failed";
        const std::vector<TopoDS_Shape> copiedContour(parts.begin() + 2, parts.end());
        // A read of the null page in OCCT is its error, not a crash (on Windows no other guard
        // runs here)
        KernelBudget::NullRead read = KernelBudget::NullRead::None;
        KernelBudget::buildCatchingNullReads(
            [&] {
                measures = FilletFallback::contractMeasure(
                    parts[1],
                    parts[0],
                    copiedContour,
                    fillet,
                    size1,
                    size2,
                    fillet ? -1 : chamferMode,
                    distances,
                    wholeChecked
                );
            },
            read
        );
        if (read != KernelBudget::NullRead::None) {
            return "measure read null";
        }
        return measures;
    }
    catch (...) {
        return "measure faulted";
    }
}

/** The dress-up contract's run (notes/fillet-contract-design.md, ops#1303). Report-only where the
 * environment variable FREECAD_CH_FILLET_CONTRACT names a file: every fillet and chamfer appends
 * one line per OCCT build (buildDressUp(): its result as the maker made it, measured at once on an
 * exact copy, with today's predictors' flags) and one for what it returned, with the
 * post-condition's measures (FilletFallback::contractMeasure()). For a constant-radius fillet,
 * always (step 8): the outermost scope leaves the route's input and contour for the feature's
 * verdict on what it gets (FilletFallback::contractUnmet()), nothing measured here. It never
 * throws and never changes a result or a route; its time doesn't count toward the feature's
 * limit (logged per line).
 */
class ContractScope
{
public:
    ContractScope(
        const TopoShape& result,
        const TopoShape& base,
        const std::vector<TopoShape>& edges,
        bool fillet,
        double size1,
        double size2,
        int chamferMode
    )
        : on(!path().empty() || (fillet && contractEnforced()))
        , result(result)
        , fillet(fillet)
        , size1(size1)
        , size2(size2)
        , chamferMode(chamferMode)
        , exceptions(std::uncaught_exceptions())
    {
        // A new outermost fillet or chamfer: an earlier one's context is never judged on its result
        if (!innermost) {
            lastContract = ContractContext();
            judgedContract = ContractContext();
        }
        if (!on) {
            return;
        }
        this->base = base.getShape();
        for (const auto& edge : edges) {
            this->edges.push_back(edge.getShape());
        }
        outer = innermost;
        depth = outer ? outer->depth + 1 : 0;
        innermost = this;
    }
    /// The copy the route's makers start from (FilletFallback::makerInput): a construction keeps
    /// that copy's untouched faces, so a result that shares none with the attempt's input is
    /// measured against it, as an OCCT attempt is against its input (ops#1303 15.18)
    void started(const TopoShape& input)
    {
        if (on) {
            routeInput = input.getShape();
        }
    }
    /// Another copy of the innermost scope's base that a route builds on (the mitre run-ons',
    /// buildAcrossRecess()'s, the exact mitre's), its subshapes in the base's order (15.19).
    /// Called on the route's own thread, never in a worker
    static bool noteCopy(const TopoDS_Shape& copy)
    {
        ContractScope* scope = innermost;
        if (!scope || copy.IsNull() || !scope->on) {
            return false;
        }
        scope->copies.push_back(copy);
        return true;
    }
    /// \a contour, edges of \a of, as \a copy's edges at the same indices, in their orientation;
    /// false when an edge is not \a of's, the face, edge or vertex counts differ, or a mapped edge
    /// is not geometrically the same (the measure would read them as foreign)
    static bool edgesOn(
        const std::vector<TopoDS_Shape>& contour,
        const TopoDS_Shape& of,
        const TopoDS_Shape& copy,
        std::vector<TopoDS_Shape>& mapped
    )
    {
        for (TopAbs_ShapeEnum kind : {TopAbs_FACE, TopAbs_VERTEX}) {
            TopTools_IndexedMapOfShape a;
            TopTools_IndexedMapOfShape b;
            TopExp::MapShapes(of, kind, a);
            TopExp::MapShapes(copy, kind, b);
            if (a.Extent() != b.Extent()) {
                return false;
            }
        }
        TopTools_IndexedMapOfShape from;
        TopTools_IndexedMapOfShape to;
        TopExp::MapShapes(of, TopAbs_EDGE, from);
        TopExp::MapShapes(copy, TopAbs_EDGE, to);
        if (from.Extent() != to.Extent()) {
            return false;
        }
        // The same curve range, ends and middle (a BinTools copy has new curve handles)
        auto sameEdge = [](const TopoDS_Edge& a, const TopoDS_Edge& b) {
            if (BRep_Tool::Degenerated(a) != BRep_Tool::Degenerated(b)) {
                return false;
            }
            if (BRep_Tool::Degenerated(a)) {
                return true;
            }
            double fa = 0.0;
            double la = 0.0;
            double fb = 0.0;
            double lb = 0.0;
            const Handle(Geom_Curve) ca = BRep_Tool::Curve(a, fa, la);
            const Handle(Geom_Curve) cb = BRep_Tool::Curve(b, fb, lb);
            if (ca.IsNull() || cb.IsNull() || std::abs(fa - fb) > 1e-7 || std::abs(la - lb) > 1e-7) {
                return false;
            }
            for (double t : {0.0, 0.5, 1.0}) {
                if (ca->Value(fa + (la - fa) * t).Distance(cb->Value(fb + (lb - fb) * t)) > 1e-7) {
                    return false;
                }
            }
            return true;
        };
        mapped.clear();
        for (const auto& edge : contour) {
            const int index = from.FindIndex(edge);
            if (index <= 0 || !sameEdge(TopoDS::Edge(from(index)), TopoDS::Edge(to(index)))) {
                return false;
            }
            mapped.push_back(to(index).Oriented(edge.Orientation()));
        }
        return true;
    }
    static bool sharesFace(const TopoDS_Shape& shape, const TopoDS_Shape& input)
    {
        if (input.IsNull() || shape.IsNull()) {
            return false;
        }
        TopTools_IndexedMapOfShape faces;
        TopExp::MapShapes(input, TopAbs_FACE, faces);
        for (TopExp_Explorer x(shape, TopAbs_FACE); x.More(); x.Next()) {
            if (faces.Contains(x.Current())) {
                return true;
            }
        }
        return false;
    }
    ContractScope(const ContractScope&) = delete;
    ContractScope& operator=(const ContractScope&) = delete;
    ContractScope(ContractScope&&) = delete;
    ContractScope& operator=(ContractScope&&) = delete;

    ~ContractScope()
    {
        if (!on) {
            return;
        }
        innermost = outer;
        try {
            Part::SignalException sig;
            writeFinal();
        }
        catch (...) {  // NOLINT(bugprone-empty-catch): report-only, never a result's failure
        }
    }

    /// buildDressUp(), on the caller's thread after its worker returned: OCCT's result as its
    /// maker made it, measured now on an exact copy (it is edited later, and a maker is never
    /// touched once its worker may be abandoned)
    static void record(
        const std::shared_ptr<BRepFilletAPI_LocalOperation>& maker,
        const TopoShape& input,
        const DressUpOutcome& out
    )
    {
        ContractScope* s = innermost;
        if (!s || !maker) {
            return;
        }
        try {
            Part::SignalException sig;
            s->record(*maker, input.getShape(), out);
        }
        catch (...) {  // NOLINT(bugprone-empty-catch)
        }
    }

private:
    static const std::string& path()
    {
        return contractPath();
    }

    static double scale()
    {
        return contractScale();
    }

    static std::string flags(const DressUpOutcome& out)
    {
        std::string labels;
        auto add = [&](bool set, const char* name) {
            if (set) {
                labels += (labels.empty() ? "" : ",") + std::string(name);
            }
        };
        add(out.failed, "failed");
        add(out.nullRead != KernelBudget::NullRead::None, "nullRead");
        add(out.preferred, "preferred");
        add(out.vertexMitred, "vertexMitred");
        add(out.blocked, "blocked");
        add(out.thin, "thin");
        add(out.invalid, "invalid");
        add(out.rawInvalid && !out.invalid, "rawInvalid");
        add(out.cusp, "cusp");
        add(out.turns, "turns");
        add(out.ring, "ring");
        add(out.reflexFirst, "reflex");
        add(!out.wrongWay.empty(), "wrongWay");
        add(out.refused, "refused");
        add(out.mitreAsked, "mitreAsked");
        add(out.widerAfterInvalid, "widerAfterInvalid");
        add(out.constructed, "constructed");
        return labels.empty() ? "-" : labels;
    }

    std::string head(const char* which, const char* by, const std::string& labels) const
    {
        std::ostringstream text;
        text.precision(6);
        text << (fillet ? "fillet" : "chamfer") << '\t' << depth << '\t' << which << '\t' << by
             << '\t' << edges.size() << '\t' << size1 << '\t' << size2 << '\t' << labels;
        return text.str();
    }

    std::string measure(
        const TopoDS_Shape& shape,
        const TopoDS_Shape& from,
        const std::vector<TopoDS_Shape>& contour,
        const std::vector<double>& distances = {}
    ) const
    {
        const auto start = std::chrono::steady_clock::now();
        // Measured against sizes scaled for the sensitivity runs
        std::vector<double> scaled = distances;
        for (double& d : scaled) {
            d *= scale();
        }
        const std::string measures = measureContractCopy(
            shape,
            from,
            contour,
            fillet,
            size1 * scale(),
            chamferMode == 2 ? size2 : size2 * scale(),
            chamferMode,
            scaled
        );
        const auto ms = std::chrono::duration_cast<std::chrono::milliseconds>(
                            std::chrono::steady_clock::now() - start
        )
                            .count();
        return measures + '\t' + std::to_string(ms) + "ms";
    }

    void record(BRepFilletAPI_LocalOperation& maker, const TopoDS_Shape& input, const DressUpOutcome& out)
    {
        ++attempts;
        const std::string labels = flags(out);
        lastLabels = labels;
        lastConstructed = out.constructed;
        const std::string which = "occt" + std::to_string(attempts);
        // Never where the worker returned before OCCT's build, or where its build faulted
        if (out.failed || out.preferred || out.blocked
            || out.nullRead != KernelBudget::NullRead::None || !maker.IsDone()) {
            rows += head(which.c_str(), "none", labels) + '\n';
            return;
        }
        const TopoDS_Shape raw = maker.Shape();
        if (raw.IsNull()) {
            rows += head(which.c_str(), "none", labels) + '\n';
            return;
        }
        // The selection on the maker's input, a copy of the base with its subshapes in the same
        // order, and the maker's contours
        TopTools_IndexedMapOfShape baseEdges;
        TopTools_IndexedMapOfShape inputEdges;
        TopExp::MapShapes(base, TopAbs_EDGE, baseEdges);
        TopExp::MapShapes(input, TopAbs_EDGE, inputEdges);
        std::vector<TopoDS_Shape> contour;
        for (const auto& edge : edges) {
            const int index = inputEdges.Contains(edge) ? inputEdges.FindIndex(edge)
                                                        : baseEdges.FindIndex(edge);
            if (index > 0 && index <= inputEdges.Extent()) {
                contour.push_back(inputEdges(index));
            }
        }
        for (int i = 1; i <= maker.NbContours(); ++i) {
            for (int j = 1; j <= maker.NbEdges(i); ++j) {
                contour.push_back(maker.Edge(i, j));
            }
        }
        // An equal-distance chamfer's distance per edge as the maker was given it (a chain's
        // setbacks, or the size on the uniform retry; fx 3); 0 where not read
        std::vector<double> distances;
        const auto* chamfer = dynamic_cast<const BRepFilletAPI_MakeChamfer*>(&maker);
        if (!fillet && chamferMode == 0 && chamfer) {
            for (const auto& edge : contour) {
                const int ic = chamfer->Contour(TopoDS::Edge(edge));
                double d = 0.0;
                if (ic > 0 && chamfer->IsSymetric(ic)) {
                    chamfer->GetDist(ic, d);
                }
                else if (ic > 0 && chamfer->IsTwoDistances(ic)) {
                    // makeElementChamfer adds an equal distance as two equal ones
                    double d1 = 0.0;
                    double d2 = 0.0;
                    chamfer->Dists(ic, d1, d2);
                    d = std::abs(d1 - d2) <= 1e-12 * std::max(1.0, std::abs(d1)) ? d1 : 0.0;
                }
                distances.push_back(d);
            }
        }
        // The final line is measured against the route's input: OCCT's result shares its faces
        lastInput = input;
        lastContour = contour;
        lastDistances = distances;
        raws.push_back(raw);
        inputs.push_back(input);
        contours.push_back(contour);
        distanceSets.push_back(distances);
        if (!path().empty()) {
            rows += head(which.c_str(), "occt", labels) + '\t'
                + measure(raw, input, contour, distances) + '\n';
        }
    }

    void writeFinal()
    {
        const bool report = !path().empty();
        if (std::uncaught_exceptions() > exceptions) {
            rows += head("final", "error", lastLabels) + '\n';
        }
        else if (!result.isNull()) {
            const TopoDS_Shape& shape = result.getShape();
            const bool same = std::any_of(raws.begin(), raws.end(), [&](const TopoDS_Shape& raw) {
                return shape.IsSame(raw);
            });
            const char* by = same ? "occt" : (lastConstructed ? "constructed" : "other");
            takeAttemptOf(shape);
            // What the result is measured against: the chosen attempt's input, else the feature's
            // base; when the result shares no face with that, a copy of it the route built on and
            // shares one with, the contour at the same edge indices (15.18, 15.19)
            const TopoDS_Shape& was = lastInput.IsNull() ? base : lastInput;
            const std::vector<TopoDS_Shape>& wasAlong = lastInput.IsNull() ? edges : lastContour;
            TopoDS_Shape from = was;
            std::vector<TopoDS_Shape> along = wasAlong;
            const bool verdict = fillet && depth == 0 && contractEnforced()
                && std::abs(size1 - size2) <= 1e-9 && size1 > 0;
            if ((report || verdict) && !sharesFace(shape, was)) {
                std::vector<TopoDS_Shape> candidates {routeInput};
                candidates.insert(candidates.end(), copies.begin(), copies.end());
                for (const auto& copy : candidates) {
                    std::vector<TopoDS_Shape> mapped;
                    if (!copy.IsNull() && !copy.IsSame(was) && sharesFace(shape, copy)
                        && edgesOn(wasAlong, was, copy, mapped)) {
                        from = copy;
                        along = mapped;
                        break;
                    }
                }
            }
            // Step 8: what the feature's verdict measures its result against, from the outermost
            // constant-radius fillet only
            if (verdict) {
                lastContract.set = true;
                lastContract.input = from;
                lastContract.contour = along;
                lastContract.original = from.IsSame(was) ? TopoDS_Shape() : was;
                lastContract.originalContour
                    = from.IsSame(was) ? std::vector<TopoDS_Shape>() : wasAlong;
                lastContract.returned = shape;
                lastContract.radius = size1;
                lastContract.by = by;
                lastContract.selected = edges.size();
            }
            // OCCT's result after the fork's own steps on it (seam joins, canonical faces) is
            // measured again: it is what the feature gets
            if (report) {
                rows += head("final", by, lastLabels) + '\t'
                    + (lastInput.IsNull() ? measure(shape, from, along)
                                          : measure(shape, from, along, lastDistances))
                    + '\n';
            }
        }
        if (!report) {
            return;
        }
        static std::mutex lock;
        const std::lock_guard<std::mutex> guard(lock);
        std::ofstream file(path(), std::ios::app);
        file << rows;
    }

    static thread_local ContractScope* innermost;
    bool on;
    const TopoShape& result;
    TopoDS_Shape base;
    std::vector<TopoDS_Shape> edges;
    bool fillet;
    double size1;
    double size2;
    int chamferMode;
    int exceptions;
    int depth {0};
    int attempts {0};
    ContractScope* outer {nullptr};
    /// ops#1303 step 9: the attempt the result came from, so a rejected later attempt (the
    /// reverse-order retry on its own copy) is never what the result is measured against: the
    /// attempt whose raw result shares the most faces with it, else the last one, as before (a
    /// result that shares no face with any, the construction's)
    void takeAttemptOf(const TopoDS_Shape& shape)
    {
        if (raws.empty()) {
            return;
        }
        TopTools_IndexedMapOfShape faces;
        TopExp::MapShapes(shape, TopAbs_FACE, faces);
        std::size_t best = raws.size() - 1;
        int most = 0;
        for (std::size_t k = 0; k < raws.size(); ++k) {
            if (shape.IsSame(raws[k])) {
                best = k;
                break;
            }
            int shared = 0;
            for (TopExp_Explorer xf(raws[k], TopAbs_FACE); xf.More(); xf.Next()) {
                shared += faces.Contains(xf.Current()) ? 1 : 0;
            }
            if (shared > most) {
                most = shared;
                best = k;
            }
        }
        lastInput = inputs[best];
        lastContour = contours[best];
        lastDistances = distanceSets[best];
    }

    std::vector<TopoDS_Shape> raws;
    std::vector<TopoDS_Shape> inputs;
    std::vector<std::vector<TopoDS_Shape>> contours;
    std::vector<std::vector<double>> distanceSets;
    TopoDS_Shape routeInput;
    std::vector<TopoDS_Shape> copies;
    TopoDS_Shape lastInput;
    std::vector<TopoDS_Shape> lastContour;
    std::vector<double> lastDistances;
    std::string lastLabels {"-"};
    bool lastConstructed {false};
    std::string rows;
};

thread_local ContractScope* ContractScope::innermost = nullptr;

/// One field of a contract line as a number (the part before an "@"), or none ("n/a", text)
std::optional<double> contractNumber(const std::string& field)
{
    const std::string text = field.substr(0, field.find('@'));
    if (text.empty()) {
        return std::nullopt;
    }
    char* end = nullptr;
    const double value = std::strtod(text.c_str(), &end);
    if (end != text.c_str() + text.size() || !std::isfinite(value)) {
        return std::nullopt;
    }
    return value;
}

}  // namespace

std::vector<std::string> FilletFallback::contractVerdict(const std::string& measures, double radius)
{
    std::vector<std::string> f;
    std::size_t from = 0;
    while (true) {
        const std::size_t tab = measures.find('\t', from);
        f.push_back(measures.substr(from, tab == std::string::npos ? std::string::npos : tab - from));
        if (tab == std::string::npos) {
            break;
        }
        from = tab + 1;
    }
    const bool error = std::any_of(f.begin(), f.end(), [](const std::string& x) {
        return x.rfind("error", 0) == 0;
    });
    // Up to the sampled columns and the section's; a measure that could not run is no verdict
    if (error || f.size() < 22 || (f[0] != "valid" && f[0] != "invalid")) {
        return {"unmeasured"};
    }
    const double scale = std::max(radius, 1.0);
    std::vector<std::string> why;
    const auto angle = contractNumber(f[17]);
    const auto centre = contractNumber(f[18]);
    const auto ball = contractNumber(f[19]);
    if (angle && *angle > contractAngle) {
        why.emplace_back("angle");
    }
    if (centre && *centre > contractAnalytic * scale) {
        why.emplace_back("centre");
    }
    if (ball && *ball > contractAnalytic * scale) {
        why.emplace_back("ball");
    }
    // Approximated new faces (B-spline blends), judged at 1e-2 r (fx 7)
    if (f.size() > 24 && std::count(f[24].begin(), f[24].end(), '/') == 1) {
        const std::size_t slash = f[24].find('/');
        const auto approxCentre = contractNumber(f[24].substr(0, slash));
        const auto approxBall = contractNumber(f[24].substr(slash + 1));
        if (approxCentre && *approxCentre > contractApproximated * scale) {
            why.emplace_back("centre~");
        }
        if (approxBall && *approxBall > contractApproximated * scale) {
            why.emplace_back("ball~");
        }
    }
    // rho on closed contours straight in the section; one-sided where a face is one-rail or
    // unowned (class A: a wall shorter than the round) or stations are clipped ("c<n>", fx 7)
    const bool straight = f[21] != "curved";
    const auto rho = contractNumber(f[9]);
    int own[3] = {0, 0, 0};
    if (std::count(f[12].begin(), f[12].end(), '/') == 2) {
        const char* at = f[12].c_str();
        for (int& n : own) {
            char* end = nullptr;
            n = static_cast<int>(std::strtol(at, &end, 10));
            at = *end == '/' ? end + 1 : end;
        }
    }
    const double tolerance = own[1] == 0 && own[2] == 0 ? contractRim : 1e-2;
    bool clippedStations = false;
    if (const std::size_t plus = f[5].rfind('+'); plus != std::string::npos) {
        const std::size_t c = f[5].find('c', plus);
        clippedStations = c != std::string::npos && c > plus + 1 && c + 1 < f[5].size()
            && std::all_of(f[5].begin() + static_cast<std::ptrdiff_t>(plus) + 1,
                           f[5].begin() + static_cast<std::ptrdiff_t>(c),
                           [](char x) { return std::isdigit(static_cast<unsigned char>(x)); })
            && std::all_of(f[5].begin() + static_cast<std::ptrdiff_t>(c) + 1, f[5].end(), [](char x) {
                   return std::isdigit(static_cast<unsigned char>(x));
               });
    }
    const bool clipped = own[1] > 0 || own[2] > 0 || clippedStations;
    if (f[5].rfind("closed", 0) == 0 && straight && rho
        && (*rho - 1 > tolerance || (!clipped && 1 - *rho > tolerance))) {
        why.emplace_back("rho");
    }
    if (f[11] == "WRONG") {
        why.emplace_back("sign");
    }
    if (f[2] != "agree") {
        why.emplace_back("disagree");
    }
    if (f[0] != "valid" || f[1] != "valid") {
        why.emplace_back("invalid");
    }
    return why;
}

namespace
{
/// \a shape's solids only, where it has solids and anything else (loose faces, wires, edges,
/// vertices of a base with Allow Compound, which the repair drops): they are no part of the round,
/// and a loose face the input holds and the result does not reads as a change in volume (fx 9,
/// testFilletDropsTheLoosePartsOfABaseFeature)
TopoDS_Shape contractSolids(const TopoDS_Shape& shape)
{
    if (shape.IsNull()) {
        return shape;
    }
    TopTools_IndexedMapOfShape solids;
    TopExp::MapShapes(shape, TopAbs_SOLID, solids);
    if (solids.IsEmpty()) {
        return shape;
    }
    TopTools_IndexedMapOfShape faces;
    TopExp::MapShapes(shape, TopAbs_FACE, faces);
    TopTools_IndexedMapOfShape inSolids;
    TopTools_IndexedMapOfShape solidVertices;
    for (int i = 1; i <= solids.Extent(); ++i) {
        TopExp::MapShapes(solids(i), TopAbs_FACE, inSolids);
        TopExp::MapShapes(solids(i), TopAbs_VERTEX, solidVertices);
    }
    TopTools_IndexedMapOfShape vertices;
    TopExp::MapShapes(shape, TopAbs_VERTEX, vertices);
    if (faces.Extent() == inSolids.Extent() && vertices.Extent() == solidVertices.Extent()) {
        return shape;
    }
    if (solids.Extent() == 1) {
        return solids(1);
    }
    BRep_Builder builder;
    TopoDS_Compound kept;
    builder.MakeCompound(kept);
    for (int i = 1; i <= solids.Extent(); ++i) {
        builder.Add(kept, solids(i));
    }
    return kept;
}
}  // namespace

namespace
{

/// FREECAD_CH_FILLET_CONTRACT_ENFORCE=all: every verdict written is enforced, an unmeasured one
/// too (step 9; trial runs only: its verdict lines are a later PR's change list)
bool contractEnforceAll()
{
    static const bool value = contractEnv("FREECAD_CH_FILLET_CONTRACT_ENFORCE") == "all";
    return value;
}

/// The verdict on \a input against \a context, its report line labelled \a label. \a late: a
/// shape the feature made after the verdict, so the returned-shape rule (fx 9) does not apply;
/// \a roundOnly: its change in volume is not the round's (a run-out cut), so sign and rho are
/// not judged. \a unmeasured is set where the measure could not run.
std::string contractJudge(
    const ContractContext& context,
    const TopoDS_Shape& input,
    const char* label,
    bool late,
    bool roundOnly,
    bool& unmeasured
)
{
    unmeasured = false;
    const TopoDS_Shape result = contractSolids(input);
    if (result.IsNull()) {
        return {};
    }
    const auto start = std::chrono::steady_clock::now();
    const double r = context.radius * contractScale();
    // A result that shares no face with the input, built on another copy of it (buildAcrossRecess
    // after the scope): measured against that copy, the contour at the same indices (15.19)
    TopoDS_Shape from = context.input;
    std::vector<TopoDS_Shape> contour = context.contour;
    if (!context.copies.empty() && !ContractScope::sharesFace(result, context.input)) {
        for (const auto& copy : context.copies) {
            std::vector<TopoDS_Shape> mapped;
            if (ContractScope::sharesFace(result, copy)
                && ContractScope::edgesOn(context.contour, context.input, copy, mapped)) {
                from = copy;
                contour = mapped;
                break;
            }
        }
    }
    const TopoDS_Shape inputSolids = contractSolids(context.input);  // the returned shape's base
    // The measure and its verdict against \a against along \a along, with the returned-shape rule
    auto judgeAgainst = [&](const TopoDS_Shape& against,
                            const std::vector<TopoDS_Shape>& along,
                            std::string& measures,
                            std::vector<std::string>& why) {
        try {
            Part::SignalException sig;
            // A verdict that isn't late is on the shape Part::checkDressUp() has just passed,
            // whole; its solids alone (a base's loose parts left out) are another shape, checked
            // here
            const bool wholeChecked = !late && result.IsSame(input);
            measures = measureContractCopy(result, against, along, true, r, r, -1, {}, wholeChecked);
            why = FilletFallback::contractVerdict(measures, r);
            // The repair dropped a fin or loose parts that the input has too: the change in volume
            // is the round's on the shape makeElementFillet returned, so sign and rho are read
            // there; rails, centre, ball and validity stay on what the feature gets (fx 9). That
            // shape is the one before the repair, which no check has passed
            if (!late && !context.returned.IsNull() && !context.returned.IsSame(input)
                && std::any_of(why.begin(), why.end(), [](const std::string& w) {
                       return w == "sign" || w == "rho";
                   })) {
                const std::string returned = measureContractCopy(
                    contractSolids(context.returned),
                    against,
                    along,
                    true,
                    r,
                    r,
                    -1,
                    {}
                );
                const std::vector<std::string> whyReturned
                    = FilletFallback::contractVerdict(returned, r);
                if (whyReturned.empty() || whyReturned.front() != "unmeasured") {
                    why.erase(
                        std::remove_if(
                            why.begin(),
                            why.end(),
                            [](const std::string& w) { return w == "sign" || w == "rho"; }
                        ),
                        why.end()
                    );
                    for (const auto& w : whyReturned) {
                        if (w == "sign" || w == "rho") {
                            why.push_back(w);
                        }
                    }
                    measures += "\treturned\t" + returned;
                }
            }
        }
        catch (...) {
            why = {"unmeasured"};
        }
        if (roundOnly) {
            why.erase(
                std::remove_if(
                    why.begin(),
                    why.end(),
                    [](const std::string& w) { return w == "sign" || w == "rho"; }
                ),
                why.end()
            );
        }
    };
    std::string measures;
    std::vector<std::string> why;
    judgeAgainst(from.IsSame(context.input) ? inputSolids : contractSolids(from), contour, measures, why);
    // ops#1303 15.22: measured against a copy the route built on (15.18, 15.19), a refusal stands
    // only where train 11's measure, against the base it measured, refuses too: the copy makes the
    // measure cheaper and never refuses a round that measure passed (MANDATE R3)
    const bool onCopy = !from.IsSame(context.input) || !context.original.IsNull();
    if (onCopy && !why.empty() && why.front() != "unmeasured") {
        const bool fromInput = context.original.IsNull();
        std::string again;
        std::vector<std::string> whyAgain;
        judgeAgainst(
            contractSolids(fromInput ? context.input : context.original),
            fromInput ? context.contour : context.originalContour,
            again,
            whyAgain
        );
        measures += "\toriginal\t" + again;
        if (whyAgain.empty() || whyAgain.front() == "unmeasured") {
            why.clear();
        }
    }
    if (!contractPath().empty()) {
        const auto ms = std::chrono::duration_cast<std::chrono::milliseconds>(
                            std::chrono::steady_clock::now() - start
        )
                            .count();
        std::ostringstream line;
        line.precision(6);
        line << "fillet\t0\t" << label << '\t' << context.by << '\t' << context.selected << '\t'
             << context.radius << '\t' << context.radius << '\t';
        for (std::size_t i = 0; i < why.size(); ++i) {
            line << (i ? "," : "") << why[i];
        }
        line << (why.empty() ? "-" : "") << '\t' << measures << '\t' << ms << "ms\n";
        static std::mutex lock;
        const std::lock_guard<std::mutex> guard(lock);
        std::ofstream file(contractPath(), std::ios::app);
        file << line.str();
    }
    if (why.empty() || why.front() == "unmeasured") {
        unmeasured = !why.empty();
        return {};
    }
    std::vector<std::string> said;
    for (const auto& w : why) {
        if (w == "angle") {
            said.emplace_back("its round does not meet a face it joins tangentially");
        }
        else if ((w == "centre" || w == "centre~")
                 && std::find(said.begin(), said.end(), "its round is not a ball's of its radius")
                     == said.end()) {
            said.emplace_back("its round is not a ball's of its radius");
        }
        else if ((w == "ball" || w == "ball~")
                 && std::find(said.begin(), said.end(), "its round is off the ball's surface")
                     == said.end()) {
            said.emplace_back("its round is off the ball's surface");
        }
        else if (w == "rho") {
            said.emplace_back("the material it changes along a closed edge loop is not the round's");
        }
        else if (w == "sign") {
            said.emplace_back("it adds material where its edges call for removing it, or the reverse");
        }
        else if (w == "disagree" || w == "invalid") {
            if (std::find(said.begin(), said.end(), "its result is not a valid solid") == said.end()) {
                said.emplace_back("its result is not a valid solid");
            }
        }
    }
    std::string text = "The fillet's result is not the round of its radius: ";
    for (std::size_t i = 0; i < said.size(); ++i) {
        text += (i ? "; " : "") + said[i];
    }
    return text + " (dress-up contract: " + [&] {
        std::string list;
        for (std::size_t i = 0; i < why.size(); ++i) {
            list += (i ? "," : "") + why[i];
        }
        return list;
    }() + ")";
}

const char* const contractUnmeasuredText
    = "The fillet's result could not be checked against the round of its radius (dress-up "
      "contract: unmeasured)";
}  // namespace

std::string FilletFallback::contractUnmet(const TopoDS_Shape& input)
{
    if (!lastContract.set || contractSolids(input).IsNull()) {
        lastContract = ContractContext();
        return {};
    }
    ContractContext context = std::move(lastContract);
    lastContract = ContractContext();
    bool unmeasured = false;
    std::string text = contractJudge(context, input, "verdict", false, false, unmeasured);
    // ops#1303 step 9: kept for the route's later verdicts only where they run (a normal run
    // holds no shape past the feature's verdict)
    judgedContract = !contractPath().empty() || contractEnforceAll() ? std::move(context)
                                                                     : ContractContext();
    // ops#1303, ops#1471 (MANDATE R3): a measure that could not run says nothing about the
    // solid, so "unmeasured" is in the report line only and the solid stays
    if (unmeasured && contractEnforceAll()) {
        return contractUnmeasuredText;
    }
    return text;
}

void FilletFallback::contractForget()
{
    judgedContract = ContractContext();
}

std::shared_ptr<void> FilletFallback::keepContractState()
{
    struct Kept
    {
        ContractContext last = lastContract;
        ContractContext judged = judgedContract;
        ~Kept()
        {
            lastContract = std::move(last);
            judgedContract = std::move(judged);
        }
    };
    return std::make_shared<Kept>();
}

void FilletFallback::contractNoteCopy(const TopoDS_Shape& copy)
{
    if (copy.IsNull() || ContractScope::noteCopy(copy)) {
        return;
    }
    if (lastContract.set) {
        lastContract.copies.push_back(copy);  // Part::Fillet, before its verdict
    }
    else if (judgedContract.set) {
        judgedContract.copies.push_back(copy);  // PartDesign, contractLate("recess")
    }
}

std::string FilletFallback::contractLate(const TopoDS_Shape& shape, const char* route, bool roundOnly)
{
    if (!judgedContract.set || (contractPath().empty() && !contractEnforceAll())) {
        return {};
    }
    bool unmeasured = false;
    const std::string label = std::string("verdict-") + route;
    std::string text = contractJudge(judgedContract, shape, label.c_str(), true, roundOnly, unmeasured);
    if (!contractEnforceAll()) {
        return {};
    }
    return unmeasured ? std::string(contractUnmeasuredText) : text;
}

bool FilletFallback::rebuildRefused(
    TopoShape& rebuilt,
    const TopoShape& base,
    const std::vector<TopoShape>& edges,
    double radius,
    const Recorder& recorder,
    bool keepLooseParts,
    std::shared_ptr<const Data::MakerReplacements>& mitred,
    const char* op,
    const std::function<bool(const TopoShape&)>& more
)
{
    if (recorder.built() || edges.empty() || !(radius > 0)) {
        return false;
    }
    takeCornerBlend();  // ops#1536: the refused build's corner-blend note is for a result nobody keeps
    TopoShape again = rebuilt;
    try {
        RefusedResultScope refusedScope;
        again.makeElementFillet(base, edges, radius, radius, op);
    }
    catch (const Base::Exception&) {
        again = TopoShape();
    }
    catch (const Standard_Failure&) {
        again = TopoShape();
    }
    auto mitredAgain = takeMitred();
    // An invalid result OCCT returned under the scope is no rebuild (decision 418)
    takeInvalidResult();
    if (!recorder.built() || again.isNull()) {
        return false;
    }
    // The checks throw as they do on the first build (the feature's time limit, Esc)
    if (!checkDressUp(again, base, keepLooseParts ? LooseParts::keep : LooseParts::drop)
        || !contractUnmet(again.getShape()).empty()
        || !filledPocket(again, base, edges, radius).empty()
        || (!recorder.rolledOn() && !lostMaterial(again, base, edges, radius).empty())
        || (more && !more(again))) {
        return false;
    }
    rebuilt = again;
    mitred = std::move(mitredAgain);
    return true;
}

namespace
{

/** Builds a fillet or chamfer maker under the feature's time limit, on a worker thread
 * (KernelBudget::run()): OCCT's build, the checks of its result, and where OCCT failed or built
 * an unusable result, the exact construction. All of it on plain shapes; the caller names the
 * result. On a timeout or Esc it throws, and the maker is left to the abandoned worker.
 */
std::shared_ptr<DressUpOutcome> buildDressUp(
    const std::shared_ptr<BRepFilletAPI_LocalOperation>& maker,
    const TopoShape& input,
    const std::vector<TopoShape>& inputEdges,
    const FilletFallback::Request& request,
    const char* what,
    bool prefer = false,
    bool reflex = false,
    bool mergedJointFirst = false,
    bool vertexMitre = false
)
{
    auto outcome = std::make_shared<DressUpOutcome>();
    // Read on the caller's thread: the build below runs on a worker
    const bool refusedScope = request.kind == FilletFallback::Kind::Fillet
        && FilletFallback::RefusedResultScope::active();
    // ops#1385 rule G-c: the fillet witness's build, as FREECAD_TEST_FILLET_NO_VERTEX_MITRE's
    const bool noMitreScope = request.kind == FilletFallback::Kind::Fillet
        && FilletFallback::NoVertexMitreScope::active();
    std::vector<TopoDS_Shape> edges;
    edges.reserve(inputEdges.size());
    for (const auto& edge : inputEdges) {
        edges.push_back(edge.getShape());
    }
    KernelBudget::run(
        what,
        [maker,
         base = input.getShape(),
         edges,
         request = FilletFallback::Request(request),
         outcome,
         prefer,
         reflex,
         mergedJointFirst,
         vertexMitre,
         refusedScope,
         noMitreScope,
         name = std::string(what)](const Message_ProgressRange& range) mutable {
            // ops#1496: the constructions read the run's cancel
            FilletFallback::CancelScope cancel(range);
            DressUpOutcome& out = *outcome;
            if (vertexMitre) {
                // ops#1136: where two picked edges meet at a vertex, Onshape's rounds meet in a
                // crease, never in OCCT's corner blend: the vertex mitres' scope first, on the
                // maker's contour (the selection with what tangent propagation adds). Where it
                // refuses, everything below runs as without it
                FilletFallback::Request mitreRequest = request;
                std::vector<TopoDS_Shape> contour;
                for (int i = 1; i <= maker->NbContours(); ++i) {
                    for (int j = 1; j <= maker->NbEdges(i); ++j) {
                        const TopoDS_Shape& edge = maker->Edge(i, j);
                        mitreRequest.contour.push_back(edge);
                        auto same = [&](const TopoDS_Shape& e) {
                            return e.IsSame(edge);
                        };
                        if (std::none_of(contour.begin(), contour.end(), same)) {
                            contour.push_back(edge);
                        }
                    }
                }
                if (contour.empty()) {
                    contour = edges;
                }
                mitreRequest.vertexMitre = true;
                mitreRequest.overhangFuzzy = false;
                FilletFallback::Construction mitred;
                // Tests only (ops#1385): a file saved without the mitres, as a build before
                // fork PR 646 saved it, for the naming migration's designed tests
                static const bool noVertexMitre = [] {
#ifdef _MSC_VER
                    char* value = nullptr;
                    std::size_t size = 0;
                    if (_dupenv_s(&value, &size, "FREECAD_TEST_FILLET_NO_VERTEX_MITRE") != 0
                        || !value) {
                        return false;
                    }
                    std::free(value);
                    return true;
#else
                    return std::getenv("FREECAD_TEST_FILLET_NO_VERTEX_MITRE") != nullptr;
#endif
                }();
                if (noVertexMitre || noMitreScope) {
                    out.vertexMitreReason = noVertexMitre ? "FREECAD_TEST_FILLET_NO_VERTEX_MITRE"
                                                          : "the fillet witness (ops#1385)";
                }
                else if (FilletFallback::construct(
                        base,
                        contour,
                        mitreRequest,
                        mitred,
                        &out.vertexMitreReason
                    )) {
                    out.construction = std::move(mitred);
                    out.constructed = true;
                    out.preferred = true;
                    out.vertexMitred = true;
                    return;
                }
                if (out.vertexMitreReason.empty()) {
                    out.vertexMitreReason = "refused";
                }
                FC_LOG("dress-up: the vertex mitres refused: " << out.vertexMitreReason);
            }
            if (prefer) {
                // OCCT's result would be valid but wrong (a tight wall arc): the construction
                // first, OCCT only if it refuses
                for (int i = 1; i <= maker->NbContours(); ++i) {
                    for (int j = 1; j <= maker->NbEdges(i); ++j) {
                        request.contour.push_back(maker->Edge(i, j));
                    }
                }
                // (ops#1053: without the further, fuzzy tries under an overhang: where it refuses,
                // OCCT's result stood before)
                const bool fuzzyPreferred = request.overhangFuzzy;
                request.overhangFuzzy = false;
                out.preferred
                    = FilletFallback::construct(base, edges, request, out.construction, &out.reason);
                request.overhangFuzzy = fuzzyPreferred;
                if (out.preferred) {
                    out.constructed = true;
                    return;
                }
                if (out.construction.rimBlocked) {
                    out.blocked = true;
                    return;
                }
                request.contour.clear();
                // ops#942: the ellipse kind is the preferred construction's alone; OCCT's checks
                // below analyse the edges as before
                request.varyingAngle = false;
            }
            if (mergedJointFirst && !prefer) {
                // ops#1082 L1: a fillet through a merged joint is two exact rounds, as Onshape's;
                // OCCT's is one. The construction by Booleans first (Request::mergedJointOnly),
                // taken only where it built through the joint; where it refuses, everything below
                // runs exactly as without the joint
                FilletFallback::Request joint(request);
                joint.mergedJointOnly = true;
                joint.overhangFuzzy = false;
                for (int i = 1; i <= maker->NbContours(); ++i) {
                    for (int j = 1; j <= maker->NbEdges(i); ++j) {
                        joint.contour.push_back(maker->Edge(i, j));
                    }
                }
                if (FilletFallback::construct(base, edges, joint, out.construction, &out.reason)) {
                    out.preferred = true;
                    out.constructed = true;
                    return;
                }
                FC_LOG("a fillet through a merged joint stays OCCT's: " << out.reason);
                out.construction = FilletFallback::Construction();
                out.reason.clear();
            }
            out.failed = buildDressUpFailed(*maker, out.occtError, request.contour, out.nullRead);
            if (out.nullRead != KernelBudget::NullRead::None) {
                // Its failure even where an OCCT catch inside the build took the read and carried
                // on to a result: that result was never what OCCT builds unfaulted (review r1 T1)
                out.failed = true;
                Base::Console().message(
                    "%s: OCCT's maker read a null pointer while it built: taken as its failure\n",
                    name.c_str()
                );
                // Left where it read, or its build ended by the error: kept, never destroyed or
                // read again (as runWorker() keeps a faulted work's captures). Where OCCT's own
                // handler took the read, its build ended "not done" as after any of its errors
                if (out.nullRead == KernelBudget::NullRead::Abandoned || out.occtError) {
                    // NOLINTNEXTLINE(cppcoreguidelines-owning-memory)
                    static_cast<void>(new std::shared_ptr<BRepFilletAPI_LocalOperation>(maker));
                }
            }
            // A face of zero width (ops#298): the exact construction builds it at the limit
            out.thin = !out.failed && !FilletFallback::thinFace(maker->Shape(), base).IsNull();
            out.invalid = !out.failed && !out.thin && builtInvalid(*maker, base);
            out.rawInvalid = out.invalid;
            // ops#1471: the touches cut first, and the result measured as cut, so that OCCT's
            // invalid result where the band's edge touches a hole exactly (made valid by the cut)
            // goes the way its valid result a little off the touch goes
            if (!out.failed && !out.thin) {
                // Checked on the faces the dress-up changed only (the whole-shape check is what
                // checkValidChanged() spares); a cut that leaves them invalid is dropped
                out.touchCut = Part::cutTouches(maker->Shape(), base, false);
                if (out.touchCut.count) {
                    if (KernelBudget::checkValidChanged(out.touchCut.shape, base)) {
                        out.invalid = false;
                    }
                    else {
                        out.touchCut = Part::TouchCut();
                    }
                }
            }
            // Case Base #76: at a cusp OCCT's chamfer can be valid and wrong (oracle 17 Q-CUSP:
            // removing ten times Onshape's volume, a face running out of the body)
            out.cusp = !out.failed && !out.thin && request.kind == FilletFallback::Kind::Chamfer
                && FilletFallback::endsInCusp(base, edges);
            out.turns = !out.failed && !out.thin && !out.invalid
                && FilletFallback::endsInOverflow(base, edges, request);
            out.ring = !out.failed && !out.thin && FilletFallback::endsInRing(base, edges, request);
            // At a reflex corner with a circle OCCT's valid result is wrong (fillet-tight-arc 8: a
            // patch, or a misplaced mitre): the construction builds it, below the limit too. (Where
            // the preferred construction above refused, its reason stands)
            out.reflexFirst = reflex && !out.failed && !out.thin && !out.invalid && !out.turns;
            if (!out.failed && !out.thin && !out.invalid && !out.cusp && !out.turns && !out.ring) {
                out.wrongWay = FilletFallback::wrongWay(
                    out.touchCut.count ? out.touchCut.shape : maker->Shape(),
                    base,
                    edges,
                    request
                );
            }
            // ops#990: the feature refused OCCT's valid result on an earlier build
            out.refused = refusedScope && !out.failed && !out.thin && !out.invalid;
            // ops#1485 part 1: where OCCT's result was invalid and only the touches' cut made it
            // valid, the checks above are judged on the cut result, but a flagged result keeps the
            // tries the invalid route had before the cut (the mitre corners' scope, the wider
            // scope, then the fuzzy tries), so that every construction such a file built still
            // builds
            const bool cutValid = out.rawInvalid && !out.invalid;
            const bool asInvalid = out.invalid || cutValid;
            if ((out.failed || out.thin || out.invalid || out.cusp || out.turns || out.reflexFirst
                 || out.ring || !out.wrongWay.empty() || out.refused)
                && !prefer) {
                // ops#941: OCCT's invalid result where its rounds meet in a mitre at a line's and
                // an arc's corner (one of its narrow bands of radius): the mitre corners' scope
                // first (it refuses before any Boolean unless the selection is closed loops of
                // them), then the construction as below
                std::vector<FilletFallback::MitreCorner> mitres;
                if (asInvalid && !out.cusp && (cutValid || !out.turns) && !out.ring
                    && FilletFallback::mitreCircleCorner(base, edges, request, &mitres)) {
                    FilletFallback::Request mitreRequest = request;
                    mitreRequest.mitreOnly = true;
                    out.mitreAsked = true;
                    out.constructed = FilletFallback::construct(
                        base,
                        edges,
                        mitreRequest,
                        out.construction,
                        &out.reason
                    );
                    if (out.constructed) {
                        // Its own mitre measured, as where OCCT's valid result is replaced
                        const auto own = FilletFallback::mitreOff(
                            out.construction.shape,
                            base,
                            mitres,
                            request.size1
                        );
                        if (own.found() && own.worst() <= FilletFallback::mitreThreshold(request.size1)) {
                            return;
                        }
                        out.constructed = false;
                        out.construction = FilletFallback::Construction();
                        out.reason = "the construction's own mitre is off its rounds";
                    }
                    FC_LOG("fillet mitre: OCCT's result is invalid, the mitre corners refused: "
                           << out.reason);
                }
                // Below the limit too: OCCT's result there is not Onshape's (a reflex corner with
                // a circle; an arc's tool closing into a ring, ops#888)
                if (reflex || out.ring) {
                    request.limitOnly = false;
                }
                // ops#888: the wider scope only where OCCT built nothing usable, or where its
                // result is known not to be Onshape's (an arc's tool closing into a ring)
                request.widerScope = out.failed || out.thin || out.ring || out.refused;
                // A cut tool past both its faces (ops#888 A1): only where OCCT built nothing
                // usable, so that no result OCCT builds today moves
                request.pastBothFaces = out.failed || out.thin;
                // ops#1053 (review pr1053-r2 T6): where the wider scope below may be asked, the
                // further, fuzzy tries under an overhang come after it, so that a result the wider
                // scope built before still stands
                const bool widerLater = (out.reflexFirst
                                         || (asInvalid && !out.mitreAsked
                                             && request.kind == FilletFallback::Kind::Fillet))
                    && !request.widerScope;
                const bool fuzzyBefore = request.overhangFuzzy;
                request.overhangFuzzy = fuzzyBefore && !widerLater;
                out.limitAsked = true;
                out.constructed
                    = FilletFallback::construct(base, edges, request, out.construction, &out.reason);
                request.overhangFuzzy = fuzzyBefore;
                // ops#883 C: at a reflex corner with a circle OCCT's valid result is refused
                // anyway, so where the construction refused, once more with the wider scope
                // (concave fills that meet along their intersection, a fill kept over its wall
                // beside a notch: NS44 Vial Well Atrium #136). Only after a refusal, so nothing
                // that builds today moves; where this one refuses too, both reasons are given.
                // ops#989: likewise where OCCT's result is invalid, which fails the feature: at a
                // limit OCCT can return an invalid shape where it fails outright on the same
                // geometry after a round trip, so the rules of the wider scope (an arc's end plane
                // that misses its axis, Runner #21) are asked there too. Built so, the reverse
                // order's valid result, which stood before, still comes first
                const bool invalidWider = asInvalid && !out.mitreAsked
                    && request.kind == FilletFallback::Kind::Fillet;
                if (!out.constructed && (out.reflexFirst || invalidWider) && !request.widerScope) {
                    const std::string firstReason = out.reason;
                    request.widerScope = true;
                    // (ops#1053: the route under an overhang reads no scope, and its fuzzy tries
                    // were asked above on the same edges)
                    request.overhangFuzzy = false;
                    out.constructed = FilletFallback::construct(
                        base,
                        edges,
                        request,
                        out.construction,
                        &out.reason
                    );
                    request.overhangFuzzy = fuzzyBefore;
                    if (!out.constructed) {
                        out.reason = firstReason + " (with the wider scope: " + out.reason + ")";
                    }
                    else if (!out.reflexFirst && out.invalid) {
                        // (Not where the cut made it valid: the reverse order never took a
                        // flagged second build, ops#1485)
                        out.widerAfterInvalid = true;
                    }
                    // ... and then the first scope with the further, fuzzy tries (ops#1053, T6).
                    // Also where the wider scope built only by more points of the run-off check
                    // (ops#1139): that try came after this one's refusal before, so where this
                    // one builds, its result stands
                    if (out.constructed && out.construction.morePoints && fuzzyBefore) {
                        request.widerScope = false;
                        FilletFallback::Construction fuzzy;
                        std::string fuzzyReason;
                        const bool built = FilletFallback::construct(
                            base,
                            edges,
                            request,
                            fuzzy,
                            &fuzzyReason
                        );
                        // (not one built only by the retry of what a round removes, which
                        // is newer than more points: ops#1254)
                        if (built && fuzzy.fuzzy && !fuzzy.fuzzyRemoval) {
                            out.construction = std::move(fuzzy);
                        }
                        else {
                            request.widerScope = true;
                        }
                    }
                    if (!out.constructed && fuzzyBefore) {
                        const std::string widerReason = out.reason;
                        request.widerScope = false;
                        out.constructed = FilletFallback::construct(
                            base,
                            edges,
                            request,
                            out.construction,
                            &out.reason
                        );
                        if (!out.constructed || !out.construction.fuzzy) {
                            // (Only a fuzzy try can build what refused before: else the reasons
                            // stand as they were; this try's own is logged, ops#1254)
                            FC_LOG("dress-up: the try with the fuzzy routes "
                                    << (out.constructed ? "built nothing new" : "refused")
                                    << (out.constructed ? std::string() : ": " + out.reason));
                            out.constructed = false;
                            out.construction = FilletFallback::Construction();
                            // (But for what the very last try is asked by, ops#1471)
                            const bool surplus = out.reason.find(FilletFallback::surplusNote)
                                != std::string::npos;
                            out.reason = widerReason;
                            if (surplus) {
                                out.reason += FilletFallback::surplusNote;
                            }
                        }
                    }
                }
                // ops#1215: last, where OCCT failed outright and every try above refused because a
                // Boolean stage left a tool's face on a face next to its edge (a round as high as
                // its wall, its far side landing on the wall's far edges within Parasolid's
                // resolution): once more with such cuts redone with a fuzzy value. Built so, every
                // route that built the dress-up before is asked first (Construction::contactFuzzy).
                // Not at a reflex corner, a ring or a wrong-way pick, whose own routes and errors
                // come after
                if (out.failed && !out.constructed && !out.reflexFirst && !out.ring && !out.turns
                    && out.wrongWay.empty() && fuzzyBefore
                    && out.reason.find(FilletFallback::contactLeftRefusal) != std::string::npos) {
                    FilletFallback::Request last = request;
                    last.overhangFuzzy = false;  // (asked above on the same edges)
                    last.morePoints = false;
                    last.contactFuzzy = true;
                    FilletFallback::Construction fuzzy;
                    std::string fuzzyReason;
                    if (FilletFallback::construct(base, edges, last, fuzzy, &fuzzyReason)) {
                        out.constructed = true;
                        out.construction = std::move(fuzzy);
                    }
                    else {
                        FC_LOG("fillet: the last try with fuzzy cuts refused too: " << fuzzyReason);
                    }
                }
                // ops#1053: built only by a further, fuzzy try under an overhang: where OCCT's
                // result is invalid, the reverse order's valid result, which stood before, still
                // comes first (as for the wider scope above)
                if (out.invalid && out.constructed
                    && (out.construction.fuzzy || out.construction.morePoints)) {
                    out.widerAfterInvalid = true;
                }
            }
            // ops#1595: whether this construction's own refusal named a full round, not the vertex
            // mitres', which run on OCCT's whole contours. The note is for fullRoundBuilds() alone:
            // no message or warning shows it
            out.fullRound = takeFullRoundNote(out.reason);
            takeFullRoundNote(out.vertexMitreReason);
            // ops#1136: the vertex mitres' refusal goes with today's, where that refused too
            if (!out.constructed && !out.vertexMitreReason.empty()) {
                const std::string mitres = "the vertex mitres refused: " + out.vertexMitreReason;
                out.reason = out.reason.empty() ? mitres : out.reason + "; " + mitres;
            }
        }
    );
    ContractScope::record(maker, input, *outcome);
    return outcome;
}

/// An arc's dress-up that closes into a ring past its end plane (DressUpOutcome::ring), where the
/// construction refused: OCCT's result is not Onshape's, and is never returned
[[noreturn]] void raiseRingError(const char* what, const std::string& reason)
{
    FC_THROWM(
        Base::CADKernelError,
        what << " runs on across the plane at its arc's ends (the section reaches inside the "
                "plane's distance from the arc's axis), where Onshape's surface carries on across "
                "it and OCCT's does not; its exact construction refused: "
             << reason
    );
}

/// Names the exact construction into result: false, with the reason, if that fails
bool finishConstruction(TopoShape& result, DressUpOutcome& outcome, const TopoShape& input, const char* op)
{
    if (!outcome.constructed) {
        return false;
    }
    try {
        FilletFallback::finish(result, outcome.construction, input, op);
        return true;
    }
    catch (const Standard_Failure& e) {
        outcome.reason = std::string("OCCT: ") + e.GetMessageString();
    }
    catch (const Base::Exception& e) {
        outcome.reason = e.what();
    }
    return false;
}

void makeRoundCanonical(TopoShape& round, const TopoShape& base, double radius);

/// Whether OCCT's invalid result stays for the feature's own repair, or no time is left to try another
bool keepsInvalid(
    BRepFilletAPI_LocalOperation& invalidMaker,
    const TopoShape& input,
    double canonicalRadius
)
{
    // The result's own corrections, then the feature's check, repair many invalid results
    // (makeRoundCanonical(), Part::checkDressUp()): those stay. Where the corrections refuse,
    // today's route (buildAcrossRecess() or the error) stands too. Not tried here: PartDesign's
    // arc run-ons before its check (FeatureFillet.cpp), which act only on a mitre record
    TopoShape trial(invalidMaker.Shape());
    try {
        if (canonicalRadius > 0) {
            makeRoundCanonical(trial, input, canonicalRadius);
        }
        if (Part::checkDressUp(trial, input, Part::LooseParts::drop)) {
            return true;
        }
    }
    catch (const Standard_Failure&) {
        return true;
    }
    catch (const Base::Exception&) {
        return true;
    }
    return KernelBudget::pastDeadline();
}

/** FreeCAD-CH ops#1471 R1 (notes/dressup-band-plan-1471.md): the exact construction once more with
 * the touch limit (Request::touchLimit), where every route refused and the dress-up would raise
 * (OCCT failed: invalidMaker null), or would return OCCT's invalid result (invalidMaker its maker)
 * that the feature's repair can't make valid either, as tried on a copy here. A band whose edge
 * touches a hole within tolerance, which OCCT and the limit's rules both refuse. Its result is
 * named into result; false leaves everything as it was, and the caller's error or note stands
 */
bool touchLimitBuilds(
    TopoShape& result,
    const TopoShape& input,
    const std::vector<TopoShape>& inputEdges,
    const FilletFallback::Request& request,
    const DressUpOutcome& asked,
    BRepFilletAPI_LocalOperation* invalidMaker,
    double canonicalRadius,
    const char* op,
    const char* what
)
{
    // Only after the construction at the limit refused (not where the preferred route or the
    // chamfer's varying angle stood in for it): R1 relaxes that one refusal
    if (!asked.limitAsked || request.varyingAngle) {
        return false;
    }
    if (invalidMaker && keepsInvalid(*invalidMaker, input, canonicalRadius)) {
        return false;
    }
    bool held = false;
    FilletFallback::Request touch(request);
    touch.touchLimit = &held;
    touch.limitOnly = true;
    // As buildDressUp() asks it where OCCT failed
    touch.widerScope = touch.widerScope || !invalidMaker;
    touch.pastBothFaces = touch.pastBothFaces || !invalidMaker;
    touch.overhangFuzzy = false;
    std::vector<TopoDS_Shape> edges;
    edges.reserve(inputEdges.size());
    for (const auto& edge : inputEdges) {
        edges.push_back(edge.getShape());
    }
    auto outcome = std::make_shared<DressUpOutcome>();
    KernelBudget::run(
        what,
        [base = input.getShape(), edges, touch, outcome](const Message_ProgressRange& range) {
            // ops#1496: the constructions read the run's cancel
            FilletFallback::CancelScope cancel(range);
            outcome->constructed = FilletFallback::construct(
                base,
                edges,
                touch,
                outcome->construction,
                &outcome->reason
            );
        }
    );
    if (!outcome->constructed || !held) {
        FC_LOG(what << ": the touch limit refused too: "
                    << (outcome->constructed ? "no touch put a strip at the limit" : outcome->reason));
        return false;
    }
    if (!finishConstruction(result, *outcome, input, op)) {
        return false;
    }
    FC_LOG(what << ": built by the exact construction where a hole touches its band within "
                   "tolerance (ops#1471)"
                << (invalidMaker ? "; the repair warnings above were its trial of OCCT's result" : ""));
    return true;
}

/** FreeCAD-CH ops#1471: the exact construction a very last time with the rules of
 * Request::lastTries, where the fillet would raise (OCCT failed: invalidMaker null) or return OCCT's
 * invalid result (invalidMaker its maker), and a refusal named one of those rules. After every other
 * route, so nothing that builds without them moves; not for a stage's own fillet, whose refusal
 * leads to other routes. Its result is named into result; false leaves everything as it was
 */
bool lastTriesBuild(
    TopoShape& result,
    const TopoShape& input,
    const std::vector<TopoShape>& inputEdges,
    const FilletFallback::Request& request,
    const DressUpOutcome& asked,
    BRepFilletAPI_LocalOperation* invalidMaker,
    double canonicalRadius,
    const char* op
)
{
    if (openDressUps > 1 || asked.constructed || !asked.limitAsked
        || (asked.reason.find(FilletFallback::cornerTouchNote) == std::string::npos
            && asked.reason.find(FilletFallback::surplusNote) == std::string::npos)) {
        return false;
    }
    if (invalidMaker
        && (FilletFallback::runOnsFollow() || keepsInvalid(*invalidMaker, input, canonicalRadius))) {
        return false;
    }
    FilletFallback::Request last(request);
    last.lastTries = true;
    // As buildDressUp() asks it where OCCT failed
    last.limitOnly = !asked.reflexFirst && !asked.ring;
    last.widerScope = true;
    last.pastBothFaces = last.pastBothFaces || !invalidMaker;
    std::vector<TopoDS_Shape> edges;
    edges.reserve(inputEdges.size());
    for (const auto& edge : inputEdges) {
        edges.push_back(edge.getShape());
    }
    auto outcome = std::make_shared<DressUpOutcome>();
    KernelBudget::run(
        "The fillet",
        [base = input.getShape(), edges, last, outcome](const Message_ProgressRange& range) {
            // ops#1496: the constructions read the run's cancel
            FilletFallback::CancelScope cancel(range);
            outcome->constructed = FilletFallback::construct(
                base,
                edges,
                last,
                outcome->construction,
                &outcome->reason
            );
        }
    );
    if (!outcome->constructed) {
        FC_LOG("fillet: the last tries refused too: " << outcome->reason);
        return false;
    }
    FC_LOG("fillet: built by the last tries, after: " << asked.reason);
    return finishConstruction(result, *outcome, input, op);
}

/** FreeCAD-CH ops#1595 (notes/fillet-full-round-cut-1595.md): the exact construction once more
 * where OCCT failed, every other route refused and a refusal named a full round (fullRoundNote): a
 * wall twice the radius wide to within an ulp, where the one cut by all the tools left one tool's
 * material or face behind. That cut is redone with a fuzzy value (Request::fullRound). After
 * lastTriesBuild(), so nothing that builds without it moves; not for a stage's own fillet. Its
 * result is named into result; false leaves everything as it was. The contour is OCCT's: a chain
 * that runs on onto an edge not picked still refuses
 */
bool fullRoundBuilds(
    TopoShape& result,
    const TopoShape& input,
    const std::vector<TopoShape>& inputEdges,
    const std::vector<TopoDS_Shape>& contour,
    const FilletFallback::Request& request,
    const DressUpOutcome& asked,
    const char* op
)
{
    if (openDressUps > 1 || !asked.failed || asked.constructed || !asked.limitAsked
        || asked.reflexFirst || asked.ring || asked.turns || !asked.wrongWay.empty()
        || !asked.fullRound) {
        return false;
    }
    FilletFallback::Request last(request);
    last.contactFuzzy = true;
    last.fullRound = true;
    last.contour = contour;
    last.overhangFuzzy = false;
    // As buildDressUp() asks it where OCCT failed
    last.limitOnly = true;
    last.widerScope = true;
    last.pastBothFaces = true;
    std::vector<TopoDS_Shape> edges;
    edges.reserve(inputEdges.size());
    for (const auto& edge : inputEdges) {
        edges.push_back(edge.getShape());
    }
    auto outcome = std::make_shared<DressUpOutcome>();
    KernelBudget::run(
        "The fillet",
        [base = input.getShape(), edges, last, outcome](const Message_ProgressRange& range) {
            // ops#1496: the constructions read the run's cancel
            FilletFallback::CancelScope cancel(range);
            outcome->constructed = FilletFallback::construct(
                base,
                edges,
                last,
                outcome->construction,
                &outcome->reason
            );
        }
    );
    if (!outcome->constructed) {
        FC_LOG("fillet: the full round's try refused too: " << outcome->reason);
        return false;
    }
    FC_LOG("fillet: a full round built by its cut with a fuzzy value, after: " << asked.reason);
    return finishConstruction(result, *outcome, input, op);
}

/// OCCT's contours, each in its order, as the maker reports them after Add()
std::vector<std::vector<TopoDS_Shape>> makerContours(BRepFilletAPI_LocalOperation& maker)
{
    std::vector<std::vector<TopoDS_Shape>> contours;
    for (int i = 1; i <= maker.NbContours(); ++i) {
        contours.emplace_back();
        for (int j = 1; j <= maker.NbEdges(i); ++j) {
            contours.back().push_back(maker.Edge(i, j));
        }
    }
    return contours;
}

/** FreeCAD-CH ops#1051 step 1 (notes/class-c-chamfer-round-1051.md 8.1): a count-only log line
 * per OCCT contour along which the faces' angle varies, where OCCT's own chamfer is returned. OCCT
 * keeps both legs at w at every section; Onshape's legs follow the angle, by about
 * e = w (tan(hi / 2) / tan(lo / 2) - 1) over the contour's lowest and highest angle. Changes
 * nothing: whether such a contour refuses is decided on the sweep's count.
 */
void logVaryingContours(
    const TopoShape& input,
    BRepFilletAPI_MakeChamfer& maker,
    const std::vector<TopoShape>& inputEdges,
    ChamferType type,
    double size1,
    double size2,
    const char* path
)
{
    auto curveKind = [](GeomAbs_CurveType kind) {
        switch (kind) {
            case GeomAbs_Line:
                return "line";
            case GeomAbs_Circle:
                return "circle";
            case GeomAbs_Ellipse:
                return "ellipse";
            case GeomAbs_BSplineCurve:
                return "bspline";
            case GeomAbs_BezierCurve:
                return "bezier";
            default:
                return "other";
        }
    };
    auto surfaceKind = [](GeomAbs_SurfaceType kind) {
        switch (kind) {
            case GeomAbs_Plane:
                return "plane";
            case GeomAbs_Cylinder:
                return "cylinder";
            case GeomAbs_Cone:
                return "cone";
            case GeomAbs_Sphere:
                return "sphere";
            case GeomAbs_Torus:
                return "torus";
            case GeomAbs_BSplineSurface:
                return "bspline";
            case GeomAbs_SurfaceOfRevolution:
                return "revolution";
            case GeomAbs_SurfaceOfExtrusion:
                return "extrusion";
            default:
                return "other";
        }
    };
    try {
        const auto contours = makerContours(maker);
        for (std::size_t c = 0; c < contours.size(); ++c) {
            const auto& contour = contours[c];
            double lowest = 0.0;
            double highest = 0.0;
            if (!FilletFallback::angleRange(input.getShape(), contour, lowest, highest)
                || highest - lowest <= 1e-7) {
                continue;
            }
            const char* kind = type == ChamferType::equalDistance ? "equal"
                : type == ChamferType::twoDistances               ? "two-distances"
                                                                  : "distance-angle";
            std::ostringstream e;
            if (type == ChamferType::distanceAngle || lowest <= 0.0 || highest >= std::numbers::pi) {
                e << "n/a";
            }
            else {
                const double w = type == ChamferType::twoDistances ? std::max(size1, size2) : size1;
                e << w * (std::tan(highest / 2) / std::tan(lowest / 2) - 1.0);
            }
            int listed = 0;
            std::set<std::string> curves;
            std::set<std::string> faces;
            for (const auto& edge : contour) {
                if (std::any_of(inputEdges.begin(), inputEdges.end(), [&](const TopoShape& in) {
                        return in.getShape().IsSame(edge);
                    })) {
                    ++listed;
                }
                curves.insert(curveKind(BRepAdaptor_Curve(TopoDS::Edge(edge)).GetType()));
                for (const auto& face : input.findAncestorsShapes(edge, TopAbs_FACE)) {
                    faces.insert(surfaceKind(BRepAdaptor_Surface(TopoDS::Face(face)).GetType()));
                }
            }
            auto join = [](const std::set<std::string>& names) {
                std::string out;
                for (const auto& name : names) {
                    out += (out.empty() ? "" : "+") + name;
                }
                return out;
            };
            FC_LOG("class C stop: contour " << c + 1 << " spread_deg "
                                            << Base::toDegrees(highest - lowest) << " lo_deg "
                                            << Base::toDegrees(lowest) << " hi_deg "
                                            << Base::toDegrees(highest) << " w " << size1 << " w2 "
                                            << size2 << " e " << e.str() << " type " << kind
                                            << " path " << path << " edges " << contour.size()
                                            << " listed " << listed << " curves " << join(curves)
                                            << " faces " << join(faces));
        }
    }
    catch (const Standard_Failure&) {
    }
    catch (const Base::Exception&) {
    }
}

/** FreeCAD-CH (ops#953): whether one of OCCT's contours ends at a vertex where OCCT 8.0.1's fillet
 * and chamfer builder reads an edge it never set, an access violation (notes/fillet-pinched-vertex-953.md).
 * At a contour's end V, the edges at V of the end edge's two faces, other than the end edge, are
 * where the round's end lands; where one other face holds both (it touches itself at V) and V has
 * 5 faces or more, `ChFi3d_Builder::PerformIntersectionAtEnd` takes its one-corner branch, written
 * for 3 faces, and copies `Edge[2]`, which only 4 faces set (ChFi3d_Builder_C1.cxx 2153-2168,
 * 2575-2579, 2955). Read on the maker's contours before it builds.
 * Also (ops#1239) a contour end where one of the end edge's own two faces touches itself: there
 * the builder reads a face it never set (`Face[2]`, ChFi3d_Builder_C1.cxx 2556), at any face count.
 *
 * @param where If not null and the answer is true, receives the vertex, for the error message
 * @param ownFace If not null, receives whether it is the end edge's own face that touches itself
 */
bool pinchedContourEnd(
    const TopoDS_Shape& base,
    const std::vector<std::vector<TopoDS_Shape>>& contours,
    std::string* where,
    bool* ownFace = nullptr
)
{
    if (ownFace) {
        *ownFace = false;
    }
    TopTools_IndexedDataMapOfShapeListOfShape vertexFaces;
    TopTools_IndexedDataMapOfShapeListOfShape edgeFaces;
    TopExp::MapShapesAndUniqueAncestors(base, TopAbs_VERTEX, TopAbs_FACE, vertexFaces);
    TopExp::MapShapesAndUniqueAncestors(base, TopAbs_EDGE, TopAbs_FACE, edgeFaces);
    auto hasVertex = [](const TopoDS_Shape& edge, const TopoDS_Shape& vertex) {
        for (TopExp_Explorer it(edge, TopAbs_VERTEX); it.More(); it.Next()) {
            if (it.Current().IsSame(vertex)) {
                return true;
            }
        }
        return false;
    };
    // Whether a face of the edge has more than 2 different edges at the vertex: its outline
    // passes there twice. A seam of that face, or a degenerated edge, bounds nothing there and
    // is not counted, as the construction's classify() leaves them out (review pr1239pf-r1 L-1:
    // a cylinder's rim split at its seam's vertex is no pinch)
    auto sideFacePinched = [&](const TopoDS_Shape& edge, const TopoDS_Shape& vertex) {
        for (const auto& side : edgeFaces.FindFromKey(edge)) {
            TopTools_IndexedMapOfShape atVertex;
            for (TopExp_Explorer ed(side, TopAbs_EDGE); ed.More(); ed.Next()) {
                const TopoDS_Edge& other = TopoDS::Edge(ed.Current());
                if (!other.IsSame(edge)
                    && (BRep_Tool::Degenerated(other)
                        || BRep_Tool::IsClosed(other, TopoDS::Face(side)))) {
                    continue;
                }
                if (hasVertex(ed.Current(), vertex)) {
                    atVertex.Add(ed.Current());
                }
            }
            if (atVertex.Extent() > 2) {
                return true;
            }
        }
        return false;
    };
    for (const auto& contour : contours) {
        for (const auto& end : contour) {
            for (TopExp_Explorer vx(end, TopAbs_VERTEX); vx.More(); vx.Next()) {
                const TopoDS_Shape& vertex = vx.Current();
                // An end of the contour: on this edge only (a closed contour has none)
                int on = 0;
                for (const auto& edge : contour) {
                    on += hasVertex(edge, vertex) ? 1 : 0;
                }
                if (on != 1 || !vertexFaces.Contains(vertex) || !edgeFaces.Contains(end)) {
                    continue;
                }
                // FreeCAD-CH (ops#1239): one of the end edge's own faces touches itself at the
                // vertex (more than 2 of its edges there, as the overhang face where a fuse's
                // corner spot merged, E1). The walk round the vertex stops at that face and
                // leaves `Face[2]` unset, and with 5 edges there `PerformIntersectionAtEnd` reads
                // it (ChFi3d_Builder_C1.cxx 2550-2556), whatever the vertex's face count and
                // whether another contour reaches the vertex too
                if (sideFacePinched(end, vertex)) {
                    if (ownFace) {
                        *ownFace = true;
                    }
                    if (where) {
                        const gp_Pnt at = BRep_Tool::Pnt(TopoDS::Vertex(vertex));
                        std::ostringstream text;
                        text << "at (" << at.X() << ", " << at.Y() << ", " << at.Z() << ")";
                        *where = text.str();
                    }
                    return true;
                }
                if (vertexFaces.FindFromKey(vertex).Extent() < 5) {
                    continue;
                }
                // OCCT's one stripe at the vertex (ChFi3d_Builder::PerformFilletOnVertex, case 1):
                // where another contour reaches it too, its corner code runs, which reads no such edge
                bool another = false;
                for (const auto& other : contours) {
                    if (&other == &contour) {
                        continue;
                    }
                    for (const auto& edge : other) {
                        another = another || hasVertex(edge, vertex);
                    }
                }
                if (another) {
                    continue;
                }
                const TopTools_ListOfShape& sides = edgeFaces.FindFromKey(end);
                if (sides.Extent() != 2) {
                    continue;
                }
                // Each side's other edges at the vertex, and the faces beyond them
                std::vector<TopTools_IndexedMapOfShape> beyond(2);
                int k = 0;
                for (const auto& side : sides) {
                    for (TopExp_Explorer ed(side, TopAbs_EDGE); ed.More(); ed.Next()) {
                        const TopoDS_Shape& arc = ed.Current();
                        if (arc.IsSame(end) || !hasVertex(arc, vertex) || !edgeFaces.Contains(arc)) {
                            continue;
                        }
                        for (const auto& face : edgeFaces.FindFromKey(arc)) {
                            if (!face.IsSame(sides.First()) && !face.IsSame(sides.Last())) {
                                beyond[k].Add(face);
                            }
                        }
                    }
                    ++k;
                }
                for (int i = 1; i <= beyond[0].Extent(); ++i) {
                    if (beyond[1].Contains(beyond[0](i))) {
                        if (where) {
                            const gp_Pnt at = BRep_Tool::Pnt(TopoDS::Vertex(vertex));
                            std::ostringstream text;
                            text << "at (" << at.X() << ", " << at.Y() << ", " << at.Z() << ")";
                            *where = text.str();
                        }
                        return true;
                    }
                }
            }
        }
    }
    return false;
}

/** A dress-up over a kink in one of OCCT's contours (FilletFallback::kinkedContour(), ops#762),
 * where OCCT's valid result leaves a tooth: the exact construction alone, below the limit too,
 * under the feature's time limit. It rounds the selection and what OCCT's contours add to it
 * along tangent chains proper (runs: the contours cut at their kinks), not past a kink, where
 * Onshape's propagation does not carry on either. Named into result.
 * With widerAfter (a fillet over a kink, ops#1471), a selection the plain request refuses is tried
 * once more with Request::widerScope, as the route without a kink does where OCCT gives nothing
 * usable (an arc that ends tangentially on its floor's border, ops#898 cause P). Only after the
 * refusal, so nothing the plain request builds moves; both under the one time limit. Not where a
 * rounded edge ends at an edge of these contours that is not rounded: the wider scope runs an arc on
 * past the kink to the next wall's plane, and Onshape's end there is not known. What still
 * differs from that route: the strips are checked below the limit too (limitOnly off), the contour
 * is cut at its kinks, and there is no tool past both faces (pastBothFaces), no fuzzy retry of the
 * wider scope and no touch limit. A chamfer needs none of it: its cusp end is in the plain scope.
 *
 * @return Whether it was built and named: if not, reason says why
 */
bool constructOverKink(
    TopoShape& result,
    const TopoShape& input,
    const std::vector<TopoShape>& inputEdges,
    FilletFallback::Request request,
    const std::vector<std::vector<TopoDS_Shape>>& runs,
    const char* what,
    const char* op,
    std::string& reason,
    bool widerAfter = false
)
{
    struct Alone
    {
        FilletFallback::Construction construction;
        std::string reason;
        bool built = false;
    };
    request.limitOnly = false;
    request.contour.clear();
    std::vector<TopoDS_Shape> edges;
    TopTools_IndexedMapOfShape rounded;
    for (const auto& edge : inputEdges) {
        if (rounded.Add(edge.getShape()) > static_cast<int>(edges.size())) {
            edges.push_back(edge.getShape());
        }
    }
    const int picked = rounded.Extent();
    for (const auto& run : runs) {
        const bool chained = std::any_of(run.begin(), run.end(), [&](const TopoDS_Shape& edge) {
            const int index = rounded.FindIndex(edge);
            return index > 0 && index <= picked;
        });
        for (const auto& edge : run) {
            if (chained && rounded.Add(edge) > static_cast<int>(edges.size())) {
                edges.push_back(edge);
            }
        }
    }
    request.contour = edges;
    if (widerAfter) {
        TopTools_IndexedMapOfShape vertices;
        for (const auto& edge : edges) {
            TopExp::MapShapes(edge, TopAbs_VERTEX, vertices);
        }
        const auto endsThere = [&](const TopoDS_Shape& edge) {
            if (rounded.Contains(edge)) {
                return false;
            }
            for (TopExp_Explorer it(edge, TopAbs_VERTEX); it.More(); it.Next()) {
                if (vertices.Contains(it.Current())) {
                    return true;
                }
            }
            return false;
        };
        widerAfter = std::none_of(runs.begin(), runs.end(), [&](const auto& run) {
            return std::any_of(run.begin(), run.end(), endsThere);
        });
    }
    auto alone = std::make_shared<Alone>();
    KernelBudget::run(
        what,
        [base = input.getShape(), edges, request, widerAfter, alone](
            const Message_ProgressRange& range
        ) {
            // ops#1496: the constructions read the run's cancel
            FilletFallback::CancelScope cancel(range);
            alone->built = FilletFallback::construct(
                base,
                edges,
                request,
                alone->construction,
                &alone->reason
            );
            if (alone->built || !widerAfter || range.UserBreak()) {
                return;
            }
            FilletFallback::Request wider = request;
            wider.widerScope = true;
            FilletFallback::Construction construction;
            std::string widerReason;
            alone->built = FilletFallback::construct(base, edges, wider, construction, &widerReason);
            if (alone->built) {
                alone->construction = std::move(construction);
            }
            else if (widerReason != alone->reason) {
                alone->reason += " (with the wider scope: " + widerReason + ")";
            }
        }
    );
    takeFullRoundNote(alone->reason);  // (no full round's try follows: not for the message)
    if (alone->built) {
        try {
            FilletFallback::finish(result, alone->construction, input, op);
            return true;
        }
        catch (const Standard_Failure& e) {
            alone->reason = std::string("OCCT: ") + e.GetMessageString();
        }
        catch (const Base::Exception& e) {
            alone->reason = e.what();
        }
    }
    reason = alone->reason;
    return false;
}

// FreeCAD-CH (Case Base #163 Fillet 6, rb164/rb166; ops#640): where a round's wall has a gap (a hole
// through the wall dipping below the round's contact line), OCCT builds the stretch over the gap as
// a rational B-spline that runs up to a few hundredths of a millimetre off the cylinder its two
// neighbouring stripes lie on. Onshape keeps the one exact cylinder, trimmed by the gap's faces.
// Recognised: a new B-spline face of the round between exactly two new stripes on one cylinder of
// the round's radius, meeting each in a cross-section, and within a tenth of the radius of that
// cylinder. It takes the cylinder; its other edges become the cylinder's exact intersections with
// their other faces (a plane tangent along the axis: the contact line). The topology and its order
// stay OCCT's, so the names stay. Unrecognised: OCCT's result, as before. Recognised and failing a
// check: the fillet refuses (decision 418), since OCCT's result there is valid and wrong.
//
// FreeCAD-CH (ops#1051, mechanism A): a lone round. Where OCCT extends a round's cylinder to meet
// an obstacle at its end, it converts it to a rational B-spline that is the cylinder exactly (FGC
// Triptych, Labyrinth, Case Base Vial Well: degree 2 x 2, on the cylinder to 3e-13). Onshape's face
// is a Cylinder. Kept a B-spline, a later fill trimmed over a wall the round cut away gets the
// prism's side over the B-spline edge, a SurfaceOfExtrusion that refine never merges with the round
// (one face too many per fill). Recognised (with `lone`): a new B-spline face with no stripe of the
// round beside it, all of whose samples lie on one cylinder of the round's radius within
// Precision::Confusion. It takes the cylinder, and its B-spline edges the exact intersections
// (circles on the planes square to the axis, lines along it). The geometry doesn't move. A lone
// face that can't be made exact keeps OCCT's B-spline (it is exact already): never a refusal.
class RoundCanonicalModification: public BRepTools_Modification
{
public:
    RoundCanonicalModification(const TopoDS_Shape& result,
                               const TopoDS_Shape& base,
                               double radius,
                               bool lone = false)
        : radius(radius)
        , lone(lone)
    {
        TopTools_IndexedMapOfShape baseFaces;
        TopExp::MapShapes(base, TopAbs_FACE, baseFaces);
        TopTools_IndexedDataMapOfShapeListOfShape edgeFaces;
        TopExp::MapShapesAndAncestors(result, TopAbs_EDGE, TopAbs_FACE, edgeFaces);
        for (TopExp_Explorer it(result, TopAbs_FACE); it.More(); it.Next()) {
            const TopoDS_Face& face = TopoDS::Face(it.Current());
            if (baseFaces.Contains(face)) {
                continue;
            }
            const BRepAdaptor_Surface old(face, Standard_False);
            if (old.GetType() != GeomAbs_BSplineSurface && old.GetType() != GeomAbs_BezierSurface) {
                continue;
            }
            recognise(face, old, baseFaces, edgeFaces);
        }
    }

    bool isEmpty() const
    {
        return surfaces.empty();
    }

    /// Whether a lone round (above) was recognised
    bool hasLone() const
    {
        return loneCount > 0;
    }

    /// Why a recognised face could not be made exact (empty if every one was)
    const std::string& failure() const
    {
        return why;
    }

    /// The largest distance of a recognised face from its cylinder, as OCCT built it
    double deviation() const
    {
        return worst;
    }

    Standard_Boolean NewSurface(const TopoDS_Face& face,
                                Handle(Geom_Surface)& surface,
                                TopLoc_Location& location,
                                Standard_Real& tolerance,
                                Standard_Boolean& reverseWires,
                                Standard_Boolean& reverseFace) override
    {
        const auto found = surfaces.find(face.TShape().get());
        if (found == surfaces.end()) {
            return Standard_False;
        }
        BRep_Tool::Surface(face, location);
        surface = Handle(Geom_Surface)::DownCast(
            found->second->Transformed(location.Inverted().Transformation()));
        tolerance = BRep_Tool::Tolerance(face);
        reverseWires = Standard_False;
        reverseFace = Standard_False;
        return Standard_True;
    }

    Standard_Boolean NewCurve(const TopoDS_Edge& edge,
                              Handle(Geom_Curve)& curve,
                              TopLoc_Location& location,
                              Standard_Real& tolerance) override
    {
        const auto found = curves.find(edge.TShape().get());
        if (found == curves.end()) {
            return Standard_False;
        }
        double first {}, last {};
        BRep_Tool::Curve(edge, location, first, last);
        curve = Handle(Geom_Curve)::DownCast(
            found->second.curve->Transformed(location.Inverted().Transformation()));
        tolerance = BRep_Tool::Tolerance(edge);
        return Standard_True;
    }

    Standard_Boolean NewPoint(const TopoDS_Vertex&, gp_Pnt&, Standard_Real&) override
    {
        return Standard_False;
    }

    Standard_Boolean NewCurve2d(const TopoDS_Edge& edge,
                                const TopoDS_Face& face,
                                const TopoDS_Edge&,
                                const TopoDS_Face&,
                                Handle(Geom2d_Curve)& curve2d,
                                Standard_Real& tolerance) override
    {
        const auto surface = surfaces.find(face.TShape().get());
        const auto curve = curves.find(edge.TShape().get());
        if (surface == surfaces.end() && curve == curves.end()) {
            return Standard_False;
        }
        // Both in global coordinates: a pcurve doesn't depend on the frame they share
        Handle(Geom_Surface) onSurface;
        if (surface != surfaces.end()) {
            onSurface = surface->second;
        }
        else {
            TopLoc_Location location;
            onSurface = BRep_Tool::Surface(face, location);
            if (onSurface.IsNull()) {
                return Standard_False;
            }
            if (!location.IsIdentity()) {
                onSurface = Handle(Geom_Surface)::DownCast(
                    onSurface->Transformed(location.Transformation()));
            }
        }
        Handle(Geom_Curve) along;
        double first {}, last {};
        if (curve != curves.end()) {
            along = curve->second.curve;
            first = curve->second.first;
            last = curve->second.last;
        }
        else {
            TopLoc_Location location;
            along = BRep_Tool::Curve(edge, location, first, last);
            if (along.IsNull()) {
                return Standard_False;
            }
            if (!location.IsIdentity()) {
                along = Handle(Geom_Curve)::DownCast(along->Transformed(location.Transformation()));
            }
        }
        curve2d = GeomProjLib::Curve2d(along, first, last, onSurface);
        if (curve2d.IsNull()) {
            return Standard_False;
        }
        // Into the period the face's other pcurves are in: the old pcurve's on an old surface, the
        // middle's on the new cylinder
        gp_Pnt2d reference;
        bool hasReference = false;
        if (surface != surfaces.end()) {
            reference = gp_Pnt2d(references.at(face.TShape().get()), 0);
            hasReference = true;
        }
        else {
            double f {}, l {};
            const Handle(Geom2d_Curve) was = BRep_Tool::CurveOnSurface(edge, face, f, l);
            if (!was.IsNull()) {
                reference = was->Value((f + l) / 2);
                hasReference = true;
            }
        }
        if (hasReference) {
            const gp_Pnt2d at = curve2d->Value((first + last) / 2);
            gp_Vec2d shift(0, 0);
            if (onSurface->IsUPeriodic()) {
                const double period = onSurface->UPeriod();
                shift.SetX(std::round((reference.X() - at.X()) / period) * period);
            }
            if (surface == surfaces.end() && onSurface->IsVPeriodic()) {
                const double period = onSurface->VPeriod();
                shift.SetY(std::round((reference.Y() - at.Y()) / period) * period);
            }
            if (shift.Magnitude() > 0.0) {
                curve2d->Translate(shift);
            }
        }
        tolerance = BRep_Tool::Tolerance(edge);
        return Standard_True;
    }

    Standard_Boolean NewParameter(const TopoDS_Vertex& vertex,
                                  const TopoDS_Edge& edge,
                                  Standard_Real& parameter,
                                  Standard_Real& tolerance) override
    {
        const auto found = curves.find(edge.TShape().get());
        if (found == curves.end()) {
            return Standard_False;
        }
        TopoDS_Vertex first, last;
        TopExp::Vertices(edge, first, last);
        parameter = vertex.IsSame(first) ? found->second.first : found->second.last;
        tolerance = BRep_Tool::Tolerance(vertex);
        return Standard_True;
    }

    GeomAbs_Shape Continuity(const TopoDS_Edge& edge,
                             const TopoDS_Face& face1,
                             const TopoDS_Face& face2,
                             const TopoDS_Edge&,
                             const TopoDS_Face&,
                             const TopoDS_Face&) override
    {
        return BRep_Tool::Continuity(edge, face1, face2);
    }

private:
    struct NewEdge
    {
        Handle(Geom_Curve) curve;  // global
        double first {};
        double last {};
    };

    /// The distance of a point from the cylinder's surface
    double offCylinder(const gp_Cylinder& cylinder, const gp_Pnt& point) const
    {
        return std::abs(gp_Lin(cylinder.Axis()).Distance(point) - cylinder.Radius());
    }

    /// The edge's 3D curve in global coordinates, and its range
    static Handle(Geom_Curve) globalCurve(const TopoDS_Edge& edge, double& first, double& last)
    {
        TopLoc_Location location;
        Handle(Geom_Curve) curve = BRep_Tool::Curve(edge, location, first, last);
        if (!curve.IsNull() && !location.IsIdentity()) {
            curve = Handle(Geom_Curve)::DownCast(curve->Transformed(location.Transformation()));
        }
        return curve;
    }

    void recognise(const TopoDS_Face& face,
                   const BRepAdaptor_Surface& old,
                   const TopTools_IndexedMapOfShape& baseFaces,
                   const TopTools_IndexedDataMapOfShapeListOfShape& edgeFaces)
    {
        // The neighbouring stripes: new faces on one cylinder of the radius
        std::set<const TopoDS_TShape*> stripes;
        std::optional<gp_Cylinder> cylinder;
        std::vector<TopoDS_Edge> others;
        for (TopExp_Explorer e(face, TopAbs_EDGE); e.More(); e.Next()) {
            const TopoDS_Edge& edge = TopoDS::Edge(e.Current());
            if (BRep_Tool::Degenerated(edge) || !edgeFaces.Contains(edge)) {
                return;
            }
            bool onStripe = false;
            for (const TopoDS_Shape& other : edgeFaces.FindFromKey(edge)) {
                if (other.IsSame(face) || baseFaces.Contains(other)) {
                    continue;
                }
                const BRepAdaptor_Surface surface(TopoDS::Face(other), Standard_False);
                if (surface.GetType() != GeomAbs_Cylinder
                    || std::abs(surface.Cylinder().Radius() - radius) > Precision::Confusion()) {
                    continue;
                }
                const gp_Cylinder found = surface.Cylinder();
                if (!cylinder) {
                    cylinder = found;
                }
                else if (!cylinder->Axis().IsParallel(found.Axis(), Precision::Angular())
                         || gp_Lin(cylinder->Axis()).Distance(found.Location())
                             > Precision::Confusion()) {
                    return;  // stripes of another round
                }
                stripes.insert(other.TShape().get());
                onStripe = true;
                // A cross-section of the cylinder: every point at one place along the axis
                double first {}, last {};
                const Handle(Geom_Curve) curve = globalCurve(edge, first, last);
                if (curve.IsNull()) {
                    return;
                }
                const gp_Ax1 axis = cylinder->Axis();
                const double at = gp_Vec(axis.Location(), curve->Value(first)).Dot(gp_Vec(axis.Direction()));
                for (int k = 0; k <= 8; ++k) {
                    const gp_Pnt point = curve->Value(first + (last - first) * k / 8);
                    if (std::abs(gp_Vec(axis.Location(), point).Dot(gp_Vec(axis.Direction())) - at)
                            > Precision::Confusion()
                        || offCylinder(*cylinder, point) > Precision::Confusion()) {
                        return;
                    }
                }
            }
            if (!onStripe) {
                others.push_back(edge);
            }
        }
        if (!cylinder && stripes.empty() && lone) {
            recogniseLone(face, old, others, edgeFaces);
            return;
        }
        if (!cylinder || stripes.size() != 2) {
            return;
        }
        // Near the cylinder all over: the round, approximated
        double u1 {}, u2 {}, v1 {}, v2 {};
        BRepTools::UVBounds(face, u1, u2, v1, v2);
        double off = 0.0;
        for (int i = 0; i <= 20; ++i) {
            for (int j = 0; j <= 20; ++j) {
                off = std::max(
                    off,
                    offCylinder(*cylinder, old.Value(u1 + (u2 - u1) * i / 20, v1 + (v2 - v1) * j / 20)));
            }
        }
        if (off > 0.1 * radius) {
            return;
        }
        // Recognised from here: a failure is the fillet's refusal
        worst = std::max(worst, off);
        Handle(Geom_CylindricalSurface) exact;
        double u {};
        if (!orientedCylinder(old, u1, u2, v1, v2, *cylinder, exact, u)) {
            return;
        }
        for (const TopoDS_Edge& edge : others) {
            if (!exactEdge(edge, face, *cylinder, exact, edgeFaces, curves, false)) {
                return;
            }
        }
        surfaces[face.TShape().get()] = exact;
        references[face.TShape().get()] = u;
    }

    /// The cylinder as a surface on the face's side, and a u of the face's period on it
    bool orientedCylinder(const BRepAdaptor_Surface& old,
                          double u1,
                          double u2,
                          double v1,
                          double v2,
                          const gp_Cylinder& cylinder,
                          Handle(Geom_CylindricalSurface)& exact,
                          double& u)
    {
        gp_Pnt middle;
        gp_Vec du, dv;
        old.D1((u1 + u2) / 2, (v1 + v2) / 2, middle, du, dv);
        exact = new Geom_CylindricalSurface(cylinder);
        double v {};
        GeomAPI_ProjectPointOnSurf onExact(middle, exact);
        if (!onExact.IsDone() || onExact.NbPoints() == 0) {
            why = "the round's face has no point on its cylinder";
            return false;
        }
        onExact.LowerDistanceParameters(u, v);
        gp_Pnt point;
        gp_Vec eu, ev;
        exact->D1(u, v, point, eu, ev);
        if (du.Crossed(dv).Dot(eu.Crossed(ev)) < 0) {
            exact->UReverse();  // the face keeps its side
            GeomAPI_ProjectPointOnSurf again(middle, exact);
            again.LowerDistanceParameters(u, v);
        }
        return true;
    }

    /** A lone round (ops#1051, the class comment): the cylinder through a cross-section of the
     * face, taken if every sample of the face lies on it within Precision::Confusion. A face that
     * isn't one, or can't be made exact, is left as OCCT built it, with no failure recorded
     */
    void recogniseLone(const TopoDS_Face& face,
                       const BRepAdaptor_Surface& old,
                       const std::vector<TopoDS_Edge>& edges,
                       const TopTools_IndexedDataMapOfShapeListOfShape& edgeFaces)
    {
        double u1 {}, u2 {}, v1 {}, v2 {};
        BRepTools::UVBounds(face, u1, u2, v1, v2);
        if (u2 - u1 <= Precision::PConfusion() || v2 - v1 <= Precision::PConfusion()) {
            return;
        }
        auto sample = [&](double s, double t) {
            return old.Value(u1 + (u2 - u1) * s, v1 + (v2 - v1) * t);
        };
        std::optional<gp_Cylinder> cylinder;
        for (int across = 0; across < 2 && !cylinder; ++across) {
            // The iso line across the middle of the other parameter: a circle of the radius where
            // it is the round's cross-section (three points on a ruling are on a line: no circle)
            auto at = [&](double s) {
                return across == 0 ? sample(s, 0.5) : sample(0.5, s);
            };
            try {
                gce_MakeCirc circle(at(0.1), at(0.5), at(0.9));
                if (!circle.IsDone()
                    || std::abs(circle.Value().Radius() - radius) > Precision::Confusion()) {
                    continue;
                }
                // The seam half a turn from the face's middle, so the face doesn't run across it
                // (review pr546-r1f: from the circle's own X it fell inside the face)
                const gp_Ax1 axis = circle.Value().Axis();
                const gp_Pnt middle = sample(0.5, 0.5);
                const gp_Vec along(axis.Direction());
                const gp_Pnt foot = axis.Location().Translated(
                    along * gp_Vec(axis.Location(), middle).Dot(along));
                const gp_Vec outward(foot, middle);
                if (outward.Magnitude() <= Precision::Confusion()) {
                    continue;
                }
                const gp_Cylinder candidate(
                    gp_Ax3(axis.Location(), axis.Direction(), gp_Dir(outward.Reversed())),
                    radius);
                double off = 0.0;
                for (int i = 0; i <= 20 && off <= Precision::Confusion(); ++i) {
                    for (int j = 0; j <= 20 && off <= Precision::Confusion(); ++j) {
                        off = std::max(off, offCylinder(candidate, sample(i / 20.0, j / 20.0)));
                    }
                }
                if (off <= Precision::Confusion()) {
                    cylinder = candidate;
                }
            }
            catch (const Standard_Failure&) {
                continue;
            }
        }
        if (!cylinder) {
            return;
        }
        const std::string before = why;
        Handle(Geom_CylindricalSurface) exact;
        double u {};
        std::map<const TopoDS_TShape*, NewEdge> staged;
        bool made = orientedCylinder(old, u1, u2, v1, v2, *cylinder, exact, u);
        for (const TopoDS_Edge& edge : edges) {
            if (!made) {
                break;
            }
            if (curves.count(edge.TShape().get()) == 0) {
                made = exactEdge(edge, face, *cylinder, exact, edgeFaces, staged, true);
            }
        }
        if (!made) {
            FC_LOG("a lone round kept as OCCT's B-spline on its cylinder: " << why);
            why = before;
            return;
        }
        curves.insert(staged.begin(), staged.end());
        surfaces[face.TShape().get()] = exact;
        references[face.TShape().get()] = u;
        ++loneCount;
    }

    /** The cylinder's ruling or cross-section the curve (on the cylinder) runs along within
     * Precision::Confusion, or null. Both are made from the cylinder itself: a circle fitted through
     * samples of OCCT's edge came out up to 2e-7 off in radius, past the edge tolerance, and the
     * rebuilt shape was invalid over a band of radii (review pr546-r1f T1). On a cylinder the only
     * lines are its rulings and the only circles its cross-sections
     */
    static Handle(Geom_Curve)
    lineOrCircle(const Handle(Geom_Curve)& curve, double first, double last, const gp_Cylinder& cylinder)
    {
        auto at = [&](double s) {
            return curve->Value(first + (last - first) * s);
        };
        const gp_Pnt origin = cylinder.Location();
        const gp_Dir direction = cylinder.Axis().Direction();
        const gp_Vec along(direction);
        auto height = [&](const gp_Pnt& point) {
            return gp_Vec(origin, point).Dot(along);
        };
        auto foot = [&](double h) {
            return origin.Translated(along * h);
        };
        constexpr int samples = 16;
        double mean = 0.0;
        for (int k = 0; k <= samples; ++k) {
            mean += height(at(double(k) / samples));
        }
        mean /= samples + 1;
        const gp_Pnt start = at(0.0);
        gp_Vec outward(foot(height(start)), start);
        if (outward.Magnitude() <= Precision::Confusion()) {
            return {};
        }
        outward.Normalize();
        if (start.Distance(at(1.0)) > Precision::Confusion()) {
            // A ruling: the line along the axis through the cylinder's point beside the start
            const gp_Lin ruling(foot(height(start)).Translated(outward * cylinder.Radius()),
                                direction);
            bool straight = true;
            for (int k = 1; k < samples && straight; ++k) {
                straight = ruling.Distance(at(double(k) / samples)) <= Precision::Confusion();
            }
            if (straight) {
                return new Geom_Line(ruling.Position());
            }
        }
        // A cross-section: every sample at one height, the circle of the cylinder's radius there
        for (int k = 0; k <= samples; ++k) {
            if (std::abs(height(at(double(k) / samples)) - mean) > Precision::Confusion()) {
                return {};
            }
        }
        // Its origin half a turn from the edge's middle: a vertex is never on the seam
        const gp_Pnt middle = at(0.5);
        const gp_Vec toMiddle(foot(height(middle)), middle);
        if (toMiddle.Magnitude() <= Precision::Confusion()) {
            return {};
        }
        return new Geom_Circle(gp_Ax2(foot(mean), direction, gp_Dir(toMiddle.Reversed())),
                               cylinder.Radius());
    }

    /// Whether the curve is a free form (a B-spline, a Bezier, an offset or other)
    static bool freeForm(const TopoDS_Edge& edge)
    {
        switch (BRepAdaptor_Curve(edge).GetType()) {
            case GeomAbs_Line:
            case GeomAbs_Circle:
            case GeomAbs_Ellipse:
            case GeomAbs_Hyperbola:
            case GeomAbs_Parabola:
                return false;
            default:
                return true;
        }
    }

    /** The edge's curve on the cylinder: kept if it lies on it, else the exact intersection, into
     * `into`. With `analytic` (a lone round), a free-form curve on the cylinder is replaced by the
     * intersection too, as its basis line or conic where it is one
     */
    bool exactEdge(const TopoDS_Edge& edge,
                   const TopoDS_Face& face,
                   const gp_Cylinder& cylinder,
                   const Handle(Geom_CylindricalSurface)& exact,
                   const TopTools_IndexedDataMapOfShapeListOfShape& edgeFaces,
                   std::map<const TopoDS_TShape*, NewEdge>& into,
                   bool analytic)
    {
        double first {}, last {};
        const Handle(Geom_Curve) curve = globalCurve(edge, first, last);
        if (curve.IsNull()) {
            why = "an edge of the round has no 3D curve";
            return false;
        }
        bool on = true;
        for (int k = 0; k <= 16 && on; ++k) {
            on = offCylinder(cylinder, curve->Value(first + (last - first) * k / 16))
                <= Precision::Confusion();
        }
        if (on && !(analytic && freeForm(edge))) {
            return true;  // only its pcurve on the new surface changes
        }
        TopoDS_Face other;
        for (const TopoDS_Shape& candidate : edgeFaces.FindFromKey(edge)) {
            if (!candidate.IsSame(face)) {
                other = TopoDS::Face(candidate);
            }
        }
        if (other.IsNull()) {
            why = "an edge of the round has one face";
            return false;
        }
        TopoDS_Vertex start, end;
        TopExp::Vertices(edge, start, end);
        const gp_Pnt from = BRep_Tool::Pnt(start);
        const gp_Pnt to = BRep_Tool::Pnt(end);
        const gp_Pnt middle = curve->Value((first + last) / 2);
        Handle(Geom_Curve) best;
        if (on && analytic) {
            // A free-form curve on the cylinder that is a line or a circle: that line or circle
            // (where the face beside is tangent to the cylinder, as a slot's arc the round rolls
            // onto, an intersection would be ill-conditioned)
            best = lineOrCircle(curve, first, last, cylinder);
        }
        const BRepAdaptor_Surface surface(other);  // global
        if (best.IsNull() && surface.GetType() == GeomAbs_Plane) {
            // A plane tangent to the cylinder along the axis: the contact line
            const gp_Pln plane = surface.Plane();
            const gp_Dir axis = cylinder.Axis().Direction();
            const gp_Pnt centre = cylinder.Location();
            const double distance = plane.Distance(centre);
            if (std::abs(plane.Axis().Direction().Dot(axis)) < Precision::Angular()
                && std::abs(distance - cylinder.Radius()) < Precision::Confusion()) {
                const gp_Vec normal(plane.Axis().Direction());
                const double side = gp_Vec(plane.Location(), centre).Dot(normal);
                best = new Geom_Line(centre.Translated(normal * -side), axis);
            }
        }
        if (best.IsNull()) {
            TopLoc_Location location;
            Handle(Geom_Surface) otherSurface = BRep_Tool::Surface(other, location);
            if (!location.IsIdentity()) {
                otherSurface = Handle(Geom_Surface)::DownCast(
                    otherSurface->Transformed(location.Transformation()));
            }
            GeomAPI_IntSS intersection(exact, otherSurface, Precision::Confusion());
            if (!intersection.IsDone()) {
                why = "the round's cylinder doesn't intersect a face beside it";
                return false;
            }
            best = chain(intersection, from, to, curve, first, last);
        }
        if (best.IsNull()) {
            why = "the round's cylinder doesn't meet a face beside it";
            return false;
        }
        if (analytic) {
            // The line or conic itself, not a stretch of it: the vertices' parameters are on it
            const Handle(Geom_TrimmedCurve) trimmed = Handle(Geom_TrimmedCurve)::DownCast(best);
            if (!trimmed.IsNull()
                && (trimmed->BasisCurve()->IsKind(STANDARD_TYPE(Geom_Line))
                    || trimmed->BasisCurve()->IsKind(STANDARD_TYPE(Geom_Conic)))) {
                best = trimmed->BasisCurve();
            }
        }
        // The vertices stay: they are on the exact stripes
        double a {}, b {};
        if (!parameterOn(best, from, a) || !parameterOn(best, to, b)) {
            why = "a vertex of the round is off its exact edge";
            return false;
        }
        if (b < a) {
            if (best->IsPeriodic()) {
                b += best->Period();
            }
            else {
                best = best->Reversed();
                if (!parameterOn(best, from, a) || !parameterOn(best, to, b)) {
                    why = "a vertex of the round is off its exact edge";
                    return false;
                }
            }
        }
        if (analytic && best->IsPeriodic()
            && best->Value((a + b) / 2).Distance(middle) > 0.1 * radius + worst) {
            // A circle that runs the other way round from OCCT's edge: from a to b is the rest
            best = best->Reversed();
            if (!parameterOn(best, from, a) || !parameterOn(best, to, b)) {
                why = "a vertex of the round is off its exact edge";
                return false;
            }
            if (b < a) {
                b += best->Period();
            }
        }
        // The same stretch as OCCT's edge: the old middle is near the new one
        if (best->Value((a + b) / 2).Distance(middle) > 0.1 * radius + worst) {
            why = "the round's exact edge runs elsewhere than OCCT's";
            return false;
        }
        into[edge.TShape().get()] = NewEdge {best, a, b};
        return true;
    }

    /** The intersection's branches that run along OCCT's edge, joined from one vertex to the other:
     * the intersection of two cylinders comes in branches split where it turns (Case Base #163's
     * hole: two, at the hole's lowest line). Null if they don't make one curve between the vertices.
     */
    Handle(Geom_Curve) chain(const GeomAPI_IntSS& intersection,
                             const gp_Pnt& from,
                             const gp_Pnt& to,
                             const Handle(Geom_Curve)& old,
                             double first,
                             double last) const
    {
        const double reach = 0.1 * radius + worst;
        const double joint = 10 * Precision::Confusion();
        // The branches along the old edge: their middles close to it
        std::vector<Handle(Geom_BoundedCurve)> along;
        for (int i = 1; i <= intersection.NbLines(); ++i) {
            const Handle(Geom_Curve) line = intersection.Line(i);
            const Handle(Geom_BoundedCurve) bounded = Handle(Geom_BoundedCurve)::DownCast(line);
            if (bounded.IsNull()) {
                continue;
            }
            const gp_Pnt middle
                = line->Value((line->FirstParameter() + line->LastParameter()) / 2);
            GeomAPI_ProjectPointOnCurve onOld(middle, old, first, last);
            if (onOld.NbPoints() > 0 && onOld.LowerDistance() < reach) {
                along.push_back(bounded);
            }
        }
        // One branch through both vertices (a closed one, or one running past them): the nearest
        Handle(Geom_Curve) single;
        double nearest = std::numeric_limits<double>::max();
        for (int i = 1; i <= intersection.NbLines(); ++i) {
            const Handle(Geom_Curve) branch = intersection.Line(i);
            double a {}, b {};
            if (!parameterOn(branch, from, a) || !parameterOn(branch, to, b)) {
                continue;
            }
            const gp_Pnt middle = old->Value((first + last) / 2);
            GeomAPI_ProjectPointOnCurve onBranch(middle, branch);
            if (onBranch.NbPoints() > 0 && onBranch.LowerDistance() < nearest) {
                nearest = onBranch.LowerDistance();
                single = branch;
            }
        }
        if (!single.IsNull()) {
            return single;
        }
        // Else from the start vertex, branch by branch, to the end vertex
        gp_Pnt at = from;
        Handle(Geom_BSplineCurve) joined;
        std::vector<bool> used(along.size(), false);
        for (std::size_t step = 0; step < along.size() && at.Distance(to) > joint; ++step) {
            bool found = false;
            for (std::size_t i = 0; i < along.size() && !found; ++i) {
                if (used[i]) {
                    continue;
                }
                Handle(Geom_BoundedCurve) branch = along[i];
                if (branch->EndPoint().Distance(at) < joint) {
                    branch = Handle(Geom_BoundedCurve)::DownCast(branch->Reversed());
                }
                if (branch->StartPoint().Distance(at) >= joint) {
                    continue;
                }
                used[i] = true;
                found = true;
                at = branch->EndPoint();
                if (joined.IsNull()) {
                    joined = GeomConvert::CurveToBSplineCurve(branch);
                }
                else {
                    GeomConvert_CompCurveToBSplineCurve join(joined);
                    if (!join.Add(branch, joint)) {
                        return {};
                    }
                    joined = join.BSplineCurve();
                }
            }
            if (!found) {
                return {};
            }
        }
        if (joined.IsNull() || at.Distance(to) > joint) {
            return {};
        }
        return joined;
    }

    /// The point's parameter on the curve, if it is on it
    static bool parameterOn(const Handle(Geom_Curve)& curve, const gp_Pnt& point, double& parameter)
    {
        GeomAPI_ProjectPointOnCurve projection(point, curve);
        if (projection.NbPoints() == 0 || projection.LowerDistance() > 10 * Precision::Confusion()) {
            return false;
        }
        parameter = projection.LowerDistanceParameter();
        return true;
    }

    double radius;
    bool lone;
    int loneCount {0};
    double worst {0.0};
    std::string why;
    std::map<const TopoDS_TShape*, Handle(Geom_Surface)> surfaces;  // global
    std::map<const TopoDS_TShape*, double> references;              // a u of the face's period
    std::map<const TopoDS_TShape*, NewEdge> curves;
};

class RoundCanonicalMaker: public BRepBuilderAPI_ModifyShape
{
public:
    RoundCanonicalMaker(const TopoDS_Shape& shape, const Handle(BRepTools_Modification)& modification)
    {
        myModification = modification;
        DoModif(shape);
    }
};

/// The shape rebuilt with the modification's exact faces into the round: empty on success, else
/// why it can't be (the round unchanged)
std::string rebuildRoundCanonical(TopoShape& round,
                                  const TopoDS_Shape& shape,
                                  const Handle(RoundCanonicalModification) & modification)
{
    std::string why = modification->failure();
    if (why.empty()) {
        try {
            RoundCanonicalMaker maker(shape, modification);
            const TopoDS_Shape result = maker.IsDone() ? maker.Shape() : TopoDS_Shape();
            if (result.IsNull()) {
                why = "OCCT couldn't rebuild it";
            }
            else if (!BRepCheck_Analyzer(result).IsValid()) {
                why = "the rebuilt shape is invalid";
            }
            for (const TopAbs_ShapeEnum kind : {TopAbs_FACE, TopAbs_EDGE, TopAbs_VERTEX}) {
                if (!why.empty()) {
                    break;
                }
                TopTools_IndexedMapOfShape before;
                TopTools_IndexedMapOfShape after;
                TopExp::MapShapes(shape, kind, before);
                TopExp::MapShapes(result, kind, after);
                if (before.Extent() != after.Extent()) {
                    why = "the rebuilt shape has another topology";
                    break;
                }
                for (int i = 1; i <= before.Extent(); ++i) {
                    if (!maker.ModifiedShape(before(i)).IsSame(after(i))) {
                        why = "the rebuilt shape has another order";
                        break;
                    }
                }
            }
            if (why.empty()) {
                // The volume moves by about the gap's stretch times its deviation, not more
                GProp_GProps was, now;
                BRepGProp::VolumeProperties(shape, was);
                BRepGProp::VolumeProperties(result, now);
                double area = 0.0;
                for (TopExp_Explorer it(shape, TopAbs_FACE); it.More(); it.Next()) {
                    GProp_GProps face;
                    BRepGProp::SurfaceProperties(it.Current(), face);
                    area = std::max(area, face.Mass());
                }
                const double bound
                    = 2 * modification->deviation() * area + 1e-6 * std::abs(was.Mass());
                if (std::abs(now.Mass() - was.Mass()) > bound) {
                    why = "the exact stretch moves the volume more than its deviation explains";
                }
            }
            if (why.empty()) {
                round.setShape(result, false);
                return {};
            }
        }
        catch (const Standard_Failure& e) {
            why = std::string("OCCT: ") + e.GetMessageString();
        }
    }
    return why.empty() ? std::string("OCCT couldn't rebuild it") : why;
}

/// The round's stretches over a gap in its wall, and its lone rounds, as their exact cylinders
/// (above): the result is unchanged where nothing is recognised; refused (CADKernelError) where a
/// recognised stretch over a gap can't be made exact with the same topology. Lone rounds that keep
/// the rebuild from passing stay OCCT's B-splines (exact already), and the rest is tried without
void makeRoundCanonical(TopoShape& round, const TopoShape& base, double radius)
{
    const TopoDS_Shape shape = round.getShape();
    if (shape.IsNull() || radius <= 0) {
        return;
    }
    Handle(RoundCanonicalModification) modification
        = new RoundCanonicalModification(shape, base.getShape(), radius, true);
    if (modification->hasLone()) {
        if (modification->failure().empty()) {
            const std::string why = rebuildRoundCanonical(round, shape, modification);
            if (why.empty()) {
                return;
            }
            FC_LOG("the fillet's lone rounds kept as OCCT's B-splines on their cylinders: " << why);
        }
        modification = new RoundCanonicalModification(shape, base.getShape(), radius);
    }
    if (modification->isEmpty() && modification->failure().empty()) {
        return;
    }
    const std::string why = rebuildRoundCanonical(round, shape, modification);
    if (why.empty()) {
        return;
    }
    FC_THROWM(
        Base::CADKernelError,
        "The fillet's round runs across a gap in its wall, where OCCT builds it up to "
            << modification->deviation()
            << " mm off its cylinder; making that stretch exact, as Onshape's, failed: " << why
    );
}

// FreeCAD-CH (ops#640, decision 425): a constant-radius blend is the surface a ball of that radius
// sweeps while it touches both walls. OCCT's fillet is that only where the walls' normals lie in
// the plane normal to the edge; on a twisted wall its surface is off by 1e-3 mm and more, and each
// seam between two blend faces lands elsewhere (Case Base #103 against Onshape). After OCCT's
// fillet is named, the blend faces of every chain RollingBallBlend recognises get the ball's
// geometry. The topology and its order stay, so the element map (the names) is kept as it is. A
// recognised chain that cannot be corrected fails the fillet: never OCCT's faces handed back
// silently (the kernel contract, decision 418).
/// The faces the maker generated from the edges, in order, each once
std::vector<TopoDS_Face> filletBlendFaces(
    BRepFilletAPI_MakeFillet& maker,
    const std::vector<TopoDS_Shape>& edges
)
{
    std::vector<TopoDS_Face> blends;
    for (const auto& edge : edges) {
        for (TopTools_ListIteratorOfListOfShape it(maker.Generated(edge)); it.More(); it.Next()) {
            if (it.Value().ShapeType() == TopAbs_FACE
                && std::none_of(blends.begin(), blends.end(), [&](const TopoDS_Face& face) {
                       return face.IsSame(it.Value());
                   })) {
                blends.push_back(TopoDS::Face(it.Value()));
            }
        }
    }
    return blends;
}

/** FreeCAD-CH (ops#1223, class R): OCCT cuts a walked blend where a wall's seam ends on its contour;
 * pieces of a curve's blend are B-spline surfaces the refine can't merge. Each group that meets
 * exactly is put on one joined surface (the topology and the subshape order stay, so the element
 * map does), and the refine merges it as it merges a torus's halves. Only inside a
 * BlendSeamJoin::Scope, which a PartDesign Fillet opens when its own refine runs. `blends` are the
 * maker's faces; they come back as they are in the result
 */
void joinFilletBlendSeams(TopoShape& fillet, std::vector<TopoDS_Face>& blends)
{
    // Only for a PartDesign Fillet whose own refine will merge and name the groups (ruling (i))
    BlendSeamJoin::Scope* scope = BlendSeamJoin::Scope::current();
    if (!scope) {
        return;
    }
    const BlendSeamJoin::Report report = BlendSeamJoin::join(fillet.getShape(), blends);
    if (report.declined > 0) {
        FC_LOG("fillet blend seams: " << report.declined << " joints or groups not joined, the last: "
                                      << report.reason);
    }
    if (report.shape.IsNull()) {
        return;
    }
    fillet.setShape(report.shape, false);
    blends = report.blendFaces;
    scope->record(report);
    FC_LOG("fillet blend seams joined: " << report.groups << " groups (" << report.rings << " rings) of "
                                         << report.faces << " faces, off OCCT's by "
                                         << report.deviation << " mm");
}

/// \a touched: buildDressUp() cut a touch in this result (ops#1471), the one case whose declined
/// split contact is reported
void makeFilletRollingBall(
    TopoShape& fillet,
    const std::vector<TopoDS_Face>& blends,
    double radius,
    bool touched
)
{
    const RollingBallBlend::Report report
        = RollingBallBlend::correct(fillet.getShape(), blends, radius);
    if (report.outcome == RollingBallBlend::Outcome::Corrected) {
        fillet.setShape(report.shape, false);
        FC_LOG(
            "The fillet's blend is corrected to a rolling ball: " << report.faces << " faces, ball residual "
                << report.residualBefore << " -> " << report.residualAfter << " mm, a seam moved by "
                << report.seamMove << " mm"
        );
    }
    else if (report.outcome == RollingBallBlend::Outcome::Refused) {
        FC_THROWM(
            Base::CADKernelError,
            "The fillet's blend is not the surface of a rolling ball (off by "
                << report.residualBefore << " mm), and its correction refused: " << report.reason
        );
    }
    if (!touched || report.outcome == RollingBallBlend::Outcome::Refused) {
        return;
    }
    // A hole touching the band splits its contact edge there (cutTouches): the correction doesn't
    // move a vertex another edge holds, so OCCT's blend stays on that run (ops#1471). Only where the
    // cut ran: a contact split at a T-junction with no touch declines the same way, quietly as before
    // (review r1 2). OCCT's own split of a touch (dz < 0) stays quiet too. One warning per run so
    // declined, also where the feature's other runs were corrected (ops#1485)
    const char* split = "a contact edge split at a vertex";
    bool warned = false;
    for (const std::string& why : report.declined) {
        if (why.find(split) != std::string::npos) {
            FC_WARN("The fillet's blend is left as OCCT built it on one run, not corrected to a "
                    "rolling ball: "
                    << why);
            warned = true;
        }
    }
    if (!warned && report.outcome == RollingBallBlend::Outcome::NotMine
        && report.reason.find(split) != std::string::npos) {
        FC_WARN("The fillet's blend is left as OCCT built it, not corrected to a rolling ball: "
                << report.reason);
    }
}
}  // namespace

namespace
{
/// Set while the rim split rounds its rest on its stage: the split by coverage doesn't run there,
/// so that a rest which failed there still falls through to the whole selection (review r1, T3)
thread_local bool inRimSplitRest = false;

/** ops#952 (NS88 Labyrinth Fillet 3): a fillet whose selection mixes edges OCCT fails on, which
 * the exact construction builds, with edges the construction doesn't cover (a line on an extruded
 * ellipse), which OCCT builds alone. Built as one unit it fails both ways; the two groups one
 * after the other build. Asked only once everything else has failed. The covered group is
 * rounded first, the rest on its result, as the rim split does. Only where the groups don't meet:
 * no vertex in common, and the rest changes the volume on the first group's result by what it
 * changes on the base alone, so the order of the two can't show. Else false: the feature's error
 * stands
 */
bool roundCoveredSplit(
    TopoShape& result,
    const TopoShape& shape,
    const std::vector<TopoShape>& edges,
    const std::vector<bool>& covered,
    double radius,
    const char* op,
    const char* how = "by coverage",
    double precision = 0.0
);

bool roundCoveredFirst(
    TopoShape& result,
    const TopoShape& shape,
    const std::vector<TopoShape>& edges,
    const TopoShape& input,
    const std::vector<TopoShape>& inputEdges,
    double radius,
    const char* op,
    const FilletFallback::Request& request
)
{
    // On the maker's copy, which the request's face tolerances are of; its edges are the
    // selection's, in the same order
    std::vector<TopoDS_Shape> plain;
    for (const auto& edge : inputEdges) {
        plain.push_back(edge.getShape());
    }
    FilletFallback::Request single = request;
    single.contour.clear();
    const std::vector<bool> covered = FilletFallback::coveredEdges(input.getShape(), plain, single);
    // A line on an extruded wall counted as the rest, as before ops#1045 covered it (sk1045
    // change 7): asked alone where everything counted as covered (the construction refused the
    // whole, asked only once it has), and again where the split with it covered fails: the groups
    // then meet at the wall's edge, as with its rim picked too, where the old split built (review
    // pr1045-r1, L1)
    const std::vector<bool> asBefore
        = FilletFallback::coveredEdges(input.getShape(), plain, single, false);
    if (!std::all_of(covered.begin(), covered.end(), [](bool c) { return c; })
        && roundCoveredSplit(result, shape, edges, covered, radius, op)) {
        return true;
    }
    return asBefore != covered && roundCoveredSplit(result, shape, edges, asBefore, radius, op);
}

/** ops#1114 (NS88 Labyrinth and NS88 Divided Labyrinth #18): a fillet whose selection is several
 * separate loops, one with a reflex corner with a circle (reflexFirst), where the construction
 * refused the whole selection only for an edge kind it doesn't cover in another loop. The reflex
 * rule is limited to the connected groups of picked edges that hold such a corner: those groups
 * are rounded as one pick (the construction, as a feature picking only them), the other groups as
 * another (as a feature picking only them), one after the other through roundCoveredSplit(), with
 * its checks (lost material, both orders, the order must not show). Asked only once the whole
 * selection was refused. No corner group, or no other group: false, the feature's error stands
 * (so the inner picks never split again)
 */
bool roundReflexGroupsFirst(
    TopoShape& result,
    const TopoShape& shape,
    const std::vector<TopoShape>& edges,
    double radius,
    const char* op
)
{
    const size_t n = edges.size();
    if (n < 2) {
        return false;
    }
    // The groups: edges sharing a vertex on the shape, transitively
    std::vector<size_t> parent(n);
    std::iota(parent.begin(), parent.end(), size_t {0});
    std::function<size_t(size_t)> root = [&](size_t i) {
        return parent[i] == i ? i : (parent[i] = root(parent[i]));
    };
    TopTools_IndexedMapOfShape vertices;
    std::vector<std::vector<int>> vertexEdges;
    for (size_t i = 0; i < n; ++i) {
        for (TopExp_Explorer xv(edges[i].getShape(), TopAbs_VERTEX); xv.More(); xv.Next()) {
            const int k = vertices.Add(xv.Current());
            if (k > static_cast<int>(vertexEdges.size())) {
                vertexEdges.resize(k);
            }
            for (int j : vertexEdges[k - 1]) {
                parent[root(static_cast<size_t>(j))] = root(i);
            }
            vertexEdges[k - 1].push_back(static_cast<int>(i));
        }
    }
    std::map<size_t, std::vector<size_t>> groups;
    for (size_t i = 0; i < n; ++i) {
        groups[root(i)].push_back(i);
    }
    if (groups.size() < 2) {
        return false;
    }
    // A reflex corner needs two picked edges at one vertex: it lies in one group
    std::vector<bool> inCorner(n, false);
    bool anyCorner = false;
    bool anyOther = false;
    for (const auto& [key, members] : groups) {
        std::vector<TopoDS_Shape> plain;
        for (size_t i : members) {
            plain.push_back(edges[i].getShape());
        }
        const bool corner = FilletFallback::reflexCircleCorner(shape.getShape(), plain);
        for (size_t i : members) {
            inCorner[i] = corner;
        }
        (corner ? anyCorner : anyOther) = true;
    }
    if (!anyCorner || !anyOther) {
        return false;
    }
    // The construction's corner, built on the base and on the rest's result, measures alike only
    // to about 5e-6 of the change: its faces are trimmed by an approximated curve where a torus
    // meets a cylinder (ops#1114, review pr1114-r1 T1: the orders differed by 6.6e-6 of the
    // change on a PartDesign model, by 4e-8 on another)
    return roundCoveredSplit(result, shape, edges, inCorner, radius, op, "by reflex groups", 2e-5);
}

/// roundCoveredFirst() with the selection's coverage given: the covered group first, then the rest
/// (how names the caller in the log; precision, how closely its groups measure)
bool roundCoveredSplit(
    TopoShape& result,
    const TopoShape& shape,
    const std::vector<TopoShape>& edges,
    const std::vector<bool>& covered,
    double radius,
    const char* op,
    const char* how,
    double precision
)
{
    if (covered.size() != edges.size()) {
        return false;
    }
    std::vector<TopoShape> first;
    std::vector<TopoShape> rest;
    for (size_t i = 0; i < edges.size(); ++i) {
        (covered[i] ? first : rest).push_back(edges[i]);
    }
    if (inRimSplitRest || first.empty() || rest.empty()) {
        return false;
    }
    TopTools_IndexedMapOfShape firstVertices;
    for (const auto& edge : first) {
        TopExp::MapShapes(edge.getShape(), TopAbs_VERTEX, firstVertices);
    }
    for (const auto& edge : rest) {
        for (TopExp_Explorer xv(edge.getShape(), TopAbs_VERTEX); xv.More(); xv.Next()) {
            if (firstVertices.Contains(xv.Current())) {
                FC_LOG("fillet " << how << ": the groups meet at a vertex");
                return false;
            }
        }
    }
    // Measured by the default integration, and where that says the order shows, again
    // adaptively: on faces a construction bounded by rational B-spline rails (a varying-angle
    // chamfer's, ops#942) the default is off by about 1000 times the allowance below while the
    // shapes agree to 5e-7 (review pr509-r7 L1)
    bool adaptive = false;
    auto volume = [&adaptive](const TopoShape& s) {
        if (adaptive) {
            return MassProperties::volume(s.getShape(), true);
        }
        GProp_GProps props;
        BRepGProp::VolumeProperties(s.getShape(), props);
        return props.Mass();
    };
    try {
        TopoShape alone(result.Tag, result.Hasher, result.getHistoryAlgorithm());
        alone.makeElementFillet(shape, rest, radius, radius, op);
        if (!FilletFallback::takeInvalidResult().empty()) {
            return false;
        }
        TopoShape stage(result.Tag, result.Hasher, result.getHistoryAlgorithm());
        stage.makeElementFillet(shape, first, radius, radius, op);
        if (!FilletFallback::takeInvalidResult().empty()) {
            return false;
        }
        std::vector<TopoShape> later;
        // The rest's edges on the first group's result: the same edge, or its copy where a face
        // next to it was rebuilt (ends and middle where they were; exactly one such edge)
        auto pointsOf = [](const TopoDS_Edge& edge) {
            BRepAdaptor_Curve curve(edge);
            const double a = curve.FirstParameter();
            const double b = curve.LastParameter();
            return std::array<gp_Pnt, 3> {curve.Value(a), curve.Value((a + b) / 2), curve.Value(b)};
        };
        // ops#1303 (notes/fillet-speed-033-138-1303.md, F): the edges of each shape looked on,
        // read once, and their points measured once each, on first use: getSubShape() copied the
        // shape and named the sub-shape for every edge, once per edge looked for. The same
        // edges in the same order (getSubShapes() reads the same map), measured where they were
        struct EdgesOn
        {
            std::vector<TopoDS_Shape> edges;
            std::vector<std::optional<std::array<gp_Pnt, 3>>> points;
        };
        EdgesOn edgesOnStage;
        EdgesOn edgesOnAlone;
        auto copyOn = [&](const TopoShape& on, EdgesOn& read, const TopoDS_Edge& edge) {
            int index = on.findShape(edge);
            if (index > 0) {
                return index;
            }
            const auto want = pointsOf(edge);
            const double tolerance = std::max(Precision::Confusion(), BRep_Tool::Tolerance(edge));
            int found = 0;
            const int count = on.countSubShapes(TopAbs_EDGE);
            if (read.edges.empty()) {
                read.edges = on.getSubShapes(TopAbs_EDGE);
                read.points.resize(read.edges.size());
            }
            const bool mapped = static_cast<int>(read.edges.size()) == count;
            for (int i = 1; i <= count; ++i) {
                std::array<gp_Pnt, 3> read1;
                const std::array<gp_Pnt, 3>* slot = &read1;
                if (mapped) {
                    auto& kept = read.points[i - 1];
                    if (!kept) {
                        kept = pointsOf(TopoDS::Edge(read.edges[i - 1]));
                    }
                    slot = &*kept;
                }
                else {
                    read1 = pointsOf(TopoDS::Edge(on.getSubShape(TopAbs_EDGE, i)));
                }
                const auto& have = *slot;
                const bool same = have[1].Distance(want[1]) <= tolerance
                    && ((have[0].Distance(want[0]) <= tolerance
                         && have[2].Distance(want[2]) <= tolerance)
                        || (have[0].Distance(want[2]) <= tolerance
                            && have[2].Distance(want[0]) <= tolerance));
                if (same) {
                    if (found > 0) {
                        return 0;
                    }
                    found = i;
                }
            }
            if (found > 0) {
                KernelBudget::stepCount("fillet.split.edgeByPoints", 1);
            }
            return found;
        };
        for (const auto& edge : rest) {
            const int index = copyOn(stage, edgesOnStage, TopoDS::Edge(edge.getShape()));
            if (index <= 0) {
                FC_LOG("fillet " << how << ": an edge of the rest is not on the first group's result");
                return false;
            }
            later.push_back(stage.getSubTopoShape(TopAbs_EDGE, index));
        }
        TopoShape built(result.Tag, result.Hasher, result.getHistoryAlgorithm());
        built.makeElementFillet(stage, later, radius, radius, op);
        if (!FilletFallback::takeInvalidResult().empty()) {
            return false;
        }
        // The feature's lost-material check skips a result the construction rolled on over a
        // tangent edge (Recorder::rolledOn()): the rest's OCCT round is checked here (review r1,
        // T2)
        if (const std::string lost = Part::lostMaterial(built, stage, later, radius); !lost.empty()) {
            FC_LOG("fillet " << how << ": the rest " << lost);
            return false;
        }
        // The other order builds too, to the same volume: two groups whose bands meet build in
        // one order only, or differ (review r1, T1)
        std::vector<TopoShape> firstLater;
        for (const auto& edge : first) {
            const int index = copyOn(alone, edgesOnAlone, TopoDS::Edge(edge.getShape()));
            if (index <= 0) {
                FC_LOG("fillet " << how << ": an edge of the first group is not on the rest's result");
                return false;
            }
            firstLater.push_back(alone.getSubTopoShape(TopAbs_EDGE, index));
        }
        TopoShape reverse(result.Tag, result.Hasher, result.getHistoryAlgorithm());
        reverse.makeElementFillet(alone, firstLater, radius, radius, op);
        if (!FilletFallback::takeInvalidResult().empty()) {
            return false;
        }
        double base = 0.0;
        double onBase = 0.0;
        double onStage = 0.0;
        double vBuilt = 0.0;
        double vReverse = 0.0;
        auto orderShows = [&]() {
            // Each solid measured once a pass (review pr509-r8: the cost of a refusal)
            base = volume(shape);
            vBuilt = volume(built);
            onBase = volume(alone) - base;
            onStage = vBuilt - volume(stage);
            vReverse = volume(reverse);
            const double change = std::abs(vBuilt - base);
            // precision: how closely the caller's groups measure, relative to the change
            const double allowance = std::max(
                {1e-6 * std::abs(onBase), 1e-9 * std::abs(base), precision * change}
            );
            return !(std::abs(onStage - onBase) <= allowance)
                || !(std::abs(vReverse - vBuilt) <= std::max(allowance, 1e-7 * change));
        };
        bool shows = orderShows();
        if (shows) {
            adaptive = true;
            shows = orderShows();
        }
        if (shows) {
            FC_LOG("fillet " << how << ": the rest changes " << onStage << " on the first group's "
                   "result, " << onBase << " on the base; the other order "
                   << vReverse - base << " against " << vBuilt - base);
            return false;
        }
        FC_LOG("fillet " << how << ": " << first.size() << " edges, then " << rest.size());
        result = built;
        return true;
    }
    catch (const Base::CADKernelError& e) {
        FC_LOG("fillet " << how << ": " << e.what());
        if (KernelBudget::pastDeadline()) {
            throw;
        }
    }
    catch (const Standard_Failure& e) {
        FC_LOG("fillet " << how << " (OCCT): " << e.GetMessageString());
    }
    FilletFallback::takeInvalidResult();
    return false;
}

/** ops#918 (NS44 Test Tube Nest #48, FGF-FF1010 Case #25): a round whose line runs into the mitre
 * of two earlier rounds of a smaller radius, the mitre picked with it (tangent propagation). No
 * round of the radius exists along the mitre, and OCCT fails; Onshape runs the line's round on to
 * the earlier rounds' plane with a torus at its foot (notes/fillet-mitre-runon-918.md). Asked only
 * once everything else has failed. The corners are built on a fresh copy of the shape, named, and
 * the rest of the picks is rounded on that stage, as the rim split does. Any failure leaves the
 * feature's error as it was: false
 *
 * ops#1020: also asked early, before OCCT (\a early), where a corner may be at a wall angle other
 * than 90 degrees and OCCT would build B-spline faces there that are not Onshape's (oracle RB8).
 * Then the construction runs under its own time limit within the feature's (a fillet that builds
 * today never fails on time for it), a failure of the rest on the stage is not raised, and what
 * the attempt recorded stands only where its result does: false leaves everything as it was
 */
bool roundMitreRunOns(
    TopoShape& result,
    const TopoShape& shape,
    const std::vector<TopoShape>& edges,
    double radius,
    const char* op,
    bool early = false,
    bool* refused = nullptr,
    std::string* why = nullptr
)
{
    if (inRimSplitRest || KernelBudget::pastDeadline()) {
        return false;
    }
    // What the attempt builds is recorded here, and passed on to the feature's recorder only with
    // a result (skeptic 2 of the ops#1020 design: a fallback after finish() recorded the stage
    // would skip the feature's lost-material check)
    FilletFallback::Recorder attempt;
    // A fresh copy: OCCT's failed walk raised the tolerances of the maker's (skeptic 6)
    std::vector<TopoShape> copyEdges = edges;
    TopoShape copy = FilletFallback::makerInput(shape, copyEdges);
    ContractScope::noteCopy(copy.getShape());
    std::vector<TopoDS_Shape> plain;
    for (const auto& edge : copyEdges) {
        plain.push_back(edge.getShape());
    }
    FilletFallback::Request request;
    request.faceTolerances = FilletFallback::faceTolerances(copy.getShape());
    request.kind = FilletFallback::Kind::Fillet;
    request.size1 = radius;
    request.size2 = radius;
    struct Split
    {
        FilletFallback::Construction construction;
        std::vector<TopoDS_Shape> rest;
        std::string reason;
        bool recognised = false;
        bool built = false;
    };
    auto split = std::make_shared<Split>();
    auto work = [base = copy.getShape(), plain, request, split](const Message_ProgressRange& range) {
        // ops#1496: the constructions read the run's cancel
        FilletFallback::CancelScope cancel(range);
        split->built = FilletFallback::constructMitreRunOns(
            base,
            plain,
            request,
            split->construction,
            split->rest,
            &split->reason,
            &split->recognised
        );
    };
    if (early) {
        if (!KernelBudget::runOptional("The fillet's mitre run-ons", work, KernelBudget::optionalLimit())) {
            FC_LOG("fillet by mitre run-ons, before OCCT: not within its time");
            return false;
        }
    }
    else {
        KernelBudget::run("The fillet", work);
    }
    if (!split->built) {
        FC_LOG("fillet by mitre run-ons: " << split->reason);
        if (refused) {
            *refused = true;
        }
        // Only a refusal of recognised corners (not of the selection's form) is the user's
        if (why && split->recognised) {
            *why = split->reason;
        }
        return false;
    }
    // Before OCCT only a selection the run-ons round whole: the rest's fillet on the stage is the
    // whole fillet chain on the feature's own time, which a fillet that builds today must not
    // spend before OCCT is asked (review fx1020-r1 T1). Such a selection goes on as without the
    // attempt; where OCCT then fails, the late call rounds the rest on the stage
    if (early && !split->rest.empty()) {
        FC_LOG("fillet by mitre run-ons, before OCCT: the selection has other edges, left to OCCT");
        return false;
    }
    // A stage's merged-face note goes with it where the stage is thrown away (as the rim split's)
    const bool notedBefore = [] {
        std::string note = FilletFallback::takeNamingOrder();
        FilletFallback::noteNamingOrder(note);
        return !note.empty();
    }();
    auto dropStageNote = [notedBefore] {
        if (!notedBefore) {
            FilletFallback::takeNamingOrder();
        }
    };
    TopoShape stage(result.Tag, result.Hasher, result.getHistoryAlgorithm());
    try {
        FilletFallback::finish(stage, split->construction, copy, op);
    }
    catch (const Standard_Failure& e) {
        FC_LOG("fillet by mitre run-ons: naming failed (OCCT): " << e.GetMessageString());
        dropStageNote();
        return false;
    }
    catch (const Base::Exception& e) {
        FC_LOG("fillet by mitre run-ons: naming failed: " << e.what());
        dropStageNote();
        return false;
    }
    if (split->rest.empty()) {
        result = stage;
        attempt.passOn();
        return true;
    }
    std::vector<TopoShape> rest;
    for (const auto& edge : split->rest) {
        const int index = stage.findShape(edge);
        if (index <= 0) {
            FC_LOG("fillet by mitre run-ons: a picked edge is not on the stage");
            dropStageNote();
            return false;
        }
        rest.push_back(stage.getSubTopoShape(TopAbs_EDGE, index));
    }
    try {
        TopoShape built(result.Tag, result.Hasher, result.getHistoryAlgorithm());
        built.makeElementFillet(stage, rest, radius, radius, op);
        if (FilletFallback::takeInvalidResult().empty()) {
            result = built;
            attempt.passOn();
            return true;
        }
        FC_LOG("fillet by mitre run-ons: the rest's result on the stage is invalid");
    }
    catch (const Base::CADKernelError& e) {
        FC_LOG("fillet by mitre run-ons: the rest failed on the stage: " << e.what());
        // Before OCCT the feature goes on as without the attempt, which meets its own limit
        if (!early && KernelBudget::pastDeadline()) {
            dropStageNote();
            throw;
        }
    }
    catch (const Standard_Failure& e) {
        FC_LOG("fillet by mitre run-ons: the rest failed on the stage (OCCT): "
               << e.GetMessageString());
    }
    catch (const Base::Exception& e) {
        if (!early) {
            throw;
        }
        FC_LOG("fillet by mitre run-ons: the rest failed on the stage: " << e.what());
    }
    dropStageNote();
    return false;
}

/** ops#1020: whether the selection may hold a mitre run-on corner (constructMitreRunOns'
 * candidates): a picked line with, at an end, a curved edge of OCCT's contours that is neither a
 * line nor a circle (picked, or carried on along the line's tangent chain). On the picks and the
 * contours only: no map of the whole shape, so a fillet without such a line pays nothing
 */
bool mitreRunOnCandidate(
    const std::vector<TopoDS_Shape>& picked,
    const std::vector<TopoDS_Shape>& contours
)
{
    TopTools_IndexedMapOfShape curvedEnds;
    for (const auto& shape : contours) {
        if (shape.ShapeType() != TopAbs_EDGE || BRep_Tool::Degenerated(TopoDS::Edge(shape))) {
            continue;
        }
        const GeomAbs_CurveType type = BRepAdaptor_Curve(TopoDS::Edge(shape)).GetType();
        if (type != GeomAbs_Line && type != GeomAbs_Circle) {
            TopExp::MapShapes(shape, TopAbs_VERTEX, curvedEnds);
        }
    }
    if (curvedEnds.IsEmpty()) {
        return false;
    }
    for (const auto& shape : picked) {
        if (shape.ShapeType() != TopAbs_EDGE
            || BRepAdaptor_Curve(TopoDS::Edge(shape)).GetType() != GeomAbs_Line) {
            continue;
        }
        TopoDS_Vertex ends[2];
        TopExp::Vertices(TopoDS::Edge(shape), ends[0], ends[1]);
        if (curvedEnds.Contains(ends[0]) || curvedEnds.Contains(ends[1])) {
            return true;
        }
    }
    return false;
}
}  // namespace

namespace
{

// The plain mapped names of \a shape's element \a type \a index (the solver's form, plainName())
std::vector<std::string> plainNamesOf(const TopoShape& shape, const char* type, int index)
{
    std::vector<std::string> names;
    for (const auto& mapped :
         shape.getElementMappedNames(Data::IndexedName::fromConst(type, index))) {
        std::string name = mapped.first.toString();
        if (name.find(Data::NameTable::Marker) != std::string::npos) {
            name = Data::NameTable::instance().toPlain(name);
        }
        if (!name.empty() && std::find(names.begin(), names.end(), name) == names.end()) {
            names.push_back(std::move(name));
        }
    }
    return names;
}

// What the fillet's vertex mitres replaced (ops#1374, `notes\sides-guard-3e-1374.md` 10.5): each
// base vertex of \a input the construction mitred (\a vertices, every one in a class's scope when
// it ran), with its plain names and those of the picked edges (\a contour) that meet at it. A
// vertex whose names can't be read is left out, so the solver's rule refuses it.
std::shared_ptr<const Data::MakerReplacements>
mitreMap(const TopoShape& input,
         const std::vector<FilletFallback::MitreVertex>& vertices,
         const std::vector<TopoDS_Shape>& contour)
{
    auto map = std::make_shared<Data::MakerReplacements>();
    const int count = input.countSubShapes(TopAbs_VERTEX);
    auto touches = [](const TopoDS_Vertex& vertex, const gp_Pnt& at) {
        const double tolerance = std::max(BRep_Tool::Tolerance(vertex), Precision::Confusion());
        return BRep_Tool::Pnt(vertex).Distance(at) <= tolerance;
    };
    for (const auto& vertex : vertices) {
        if (!vertex.reason.empty()) {
            continue;
        }
        Data::MakerReplacements::Vertex entry;
        for (int i = 1; i <= count; ++i) {
            if (touches(TopoDS::Vertex(input.getSubShape(TopAbs_VERTEX, i)), vertex.at)) {
                entry.names = plainNamesOf(input, "Vertex", i);
                break;
            }
        }
        for (const auto& edge : contour) {
            if (edge.ShapeType() != TopAbs_EDGE) {
                continue;
            }
            TopoDS_Vertex first;
            TopoDS_Vertex last;
            TopExp::Vertices(TopoDS::Edge(edge), first, last);
            if ((first.IsNull() || !touches(first, vertex.at))
                && (last.IsNull() || !touches(last, vertex.at))) {
                continue;
            }
            const int index = input.findShape(edge);
            if (index <= 0) {
                continue;
            }
            for (auto& name : plainNamesOf(input, "Edge", index)) {
                if (std::find(entry.edges.begin(), entry.edges.end(), name) == entry.edges.end()) {
                    entry.edges.push_back(std::move(name));
                }
            }
        }
        if (!entry.names.empty() && !entry.edges.empty()) {
            map->vertices.push_back(std::move(entry));
        }
    }
    return map->vertices.empty() ? nullptr : map;
}

}  // namespace

namespace
{
/** A dress-up maker's history followed by the cut of its result's touches (FreeCAD-CH, ops#1471,
 * notes/fillet-touch-canonical-names-1471.md): the touches are cut before the result is named, so
 * a cut edge's pieces are named as the maker names the pieces of an edge it splits itself, from
 * what the edge is modified or generated from (an edge the maker kept: from itself), and an edge
 * or vertex the maker made without a source stays without one (named from its faces, UPP). As
 * MapperBooleanJoin does for the joins of a Boolean's pieces (ops#1223 E2) */
struct MapperTouchCut: TopoShape::Mapper
{
    BRepBuilderAPI_MakeShape& maker;
    const Part::TouchCut& touchCut;
    MapperTouchCut(BRepBuilderAPI_MakeShape& maker, const Part::TouchCut& touchCut)
        : maker(maker)
        , touchCut(touchCut)
    {}
    void add(const TopoDS_Shape& shape) const
    {
        for (const TopoDS_Shape& s : _res) {
            if (s.IsSame(shape)) {
                return;
            }
        }
        _res.push_back(shape);
    }
    void follow(const TopTools_ListOfShape& made) const
    {
        for (const TopoDS_Shape& shape : made) {
            for (const TopoDS_Shape& now : touchCut.image(shape)) {
                add(now);
            }
        }
    }
    const std::vector<TopoDS_Shape>& modified(const TopoDS_Shape& s) const override
    {
        _res.clear();
        try {
            follow(maker.Modified(s));
            // a shape the maker kept as it was and the cut rebuilt
            const std::vector<TopoDS_Shape> now = touchCut.image(s);
            if (now.size() != 1 || !now.front().IsSame(s)) {
                for (const TopoDS_Shape& made : now) {
                    add(made);
                }
            }
        }
        catch (const Standard_Failure& e) {
            if (FC_LOG_INSTANCE.isEnabled(FC_LOGLEVEL_LOG)) {
                FC_WARN("Exception on shape mapper: " << e.GetMessageString());
            }
        }
        return _res;
    }
    const std::vector<TopoDS_Shape>& generated(const TopoDS_Shape& s) const override
    {
        _res.clear();
        try {
            follow(maker.Generated(s));
        }
        catch (const Standard_Failure& e) {
            if (FC_LOG_INSTANCE.isEnabled(FC_LOGLEVEL_LOG)) {
                FC_WARN("Exception on shape mapper: " << e.GetMessageString());
            }
        }
        return _res;
    }
};

/** Names a dress-up maker's result, its touches cut first where buildDressUp() cut any
 * (ops#1471): one form and one set of names whichever side of a touch the input's last bits fall
 * on. Returns whether the result is the cut one: where naming it fails, OCCT's result uncut, as
 * before the cut */
bool nameDressUpResult(
    TopoShape& result,
    BRepBuilderAPI_MakeShape& maker,
    const TopoShape& input,
    const char* op,
    const Part::TouchCut& cut
)
{
    if (cut.count) {
        try {
            result.makeShapeWithElementMap(cut.shape, MapperTouchCut(maker, cut), {input}, op);
            return true;
        }
        catch (const Standard_Failure& e) {
            FC_WARN("Dress-up result with its touches cut not named, kept uncut: "
                    << e.GetMessageString());
        }
        catch (const Base::Exception& e) {
            FC_WARN("Dress-up result with its touches cut not named, kept uncut: " << e.what());
        }
        catch (const std::exception& e) {
            FC_WARN("Dress-up result with its touches cut not named, kept uncut: " << e.what());
        }
    }
    result.makeElementShape(maker, input, op);
    return false;
}
}  // namespace

TopoShape& TopoShape::makeElementFillet(
    const TopoShape& shape,
    const std::vector<TopoShape>& edges,
    double radius1,
    double radius2,
    const char* op
)
{
    if (!op) {
        op = Part::OpCodes::Fillet;
    }
    const OpenDressUp open;
    ContractScope contract(*this, shape, edges, true, radius1, radius2, -1);
    // ops#1374: this build's map replaces the last one, and only its own mitred return leaves
    // one: a nested call's note is cleared on every other exit
    FilletFallback::noteMitred(nullptr);
    struct MitreNoteScope
    {
        bool keep = false;
        ~MitreNoteScope()
        {
            if (!keep) {
                FilletFallback::noteMitred(nullptr);
            }
        }
    } mitreNote;
    if (shape.isNull()) {
        FC_THROWM(NullShapeException, "Null shape");
    }

    if (edges.empty()) {
        FC_THROWM(NullShapeException, "Null input shape");
    }
    for (auto& e : edges) {
        if (e.isNull()) {
            FC_THROWM(NullShapeException, "Null input shape");
        }
        if (!shape.findShape(e.getShape())) {
            FC_THROWM(Base::CADKernelError, "edge does not belong to the shape");
        }
    }
    // The maker raises its input's tolerances in place: it runs on a copy (ops#345)
    std::vector<TopoShape> inputEdges = edges;
    TopoShape input = FilletFallback::makerInput(shape, inputEdges);
    contract.started(input);
    auto mkFillet = std::make_shared<BRepFilletAPI_MakeFillet>(input.getShape());
    for (auto& e : inputEdges) {
        mkFillet->Add(radius1, radius2, TopoDS::Edge(e.getShape()));
    }
    FilletFallback::Request request;
    // Before the maker raises the copy's tolerances in place
    request.faceTolerances = FilletFallback::faceTolerances(input.getShape());
    request.kind = FilletFallback::Kind::Fillet;
    request.size1 = radius1;
    request.size2 = radius2;
    Part::SignalException sig;
    FilletFallback::takeInvalidResult();
    std::vector<TopoDS_Shape> edgeShapes;
    for (const auto& e : inputEdges) {
        edgeShapes.push_back(e.getShape());
    }
    FilletFallback::takeInvalidResult();
    bool prefer = FilletFallback::preferConstruction(input.getShape(), edgeShapes, request);
    // ops#1082 L1: a selected edge through a merged joint asks the construction first
    const bool mergedJointFirst = !prefer && FilletFallback::hasMergedJoint(input.getShape(), edgeShapes);
    gp_Pnt reflexAt;
    const bool reflex = FilletFallback::reflexCircleCorner(input.getShape(), edgeShapes, &reflexAt);
    // FreeCAD-CH (ops#806): a contact line running along part of a face's boundary crashes OCCT's
    // fillet (SIGSEGV, no error to catch): the exact construction alone, or an error
    // OCCT's contours (the selection carried on along its tangent chains, as Onshape's) are what
    // its fillet would walk: they are read, and the construction must round no less
    FilletFallback::Request alongContours = request;
    std::vector<TopoDS_Shape> contourEdges;
    for (int i = 1; i <= mkFillet->NbContours(); ++i) {
        for (int j = 1; j <= mkFillet->NbEdges(i); ++j) {
            alongContours.contour.push_back(mkFillet->Edge(i, j));
            contourEdges.push_back(mkFillet->Edge(i, j));
        }
    }
    // FreeCAD-CH (ops#762): where a contour of OCCT's runs through a kink (it carries on wherever
    // the side faces meet within 0.1 rad), its round ends in cross-sections at the vertex and a
    // tooth is left between them, valid and wrong: the exact construction alone, or an error
    std::string kinkAt;
    std::vector<std::vector<TopoDS_Shape>> runs;
    if (FilletFallback::kinkedContour(makerContours(*mkFillet), &kinkAt, &runs)) {
        std::string reason;
        if (constructOverKink(
                *this, input, inputEdges, request, runs, "The fillet", op, reason, true
            )) {
            return *this;
        }
        FC_THROWM(
            Base::CADKernelError,
            "The fillet runs over a slight corner between its edges ("
                << kinkAt
                << "), where OCCT's round leaves a tooth; its exact construction refused: " << reason
        );
    }
    // FreeCAD-CH (ops#953, ops#1239): a contour ending where a face touches itself (at a vertex of
    // 5 faces or more, or one of the end edge's own faces) crashes OCCT's fillet (an access
    // violation): the exact construction alone, or an error
    std::string pinchedAt;
    bool pinchedOwn = false;
    if (pinchedContourEnd(input.getShape(), makerContours(*mkFillet), &pinchedAt, &pinchedOwn)) {
        std::string reason;
        if (constructOverKink(
                *this, input, inputEdges, request, makerContours(*mkFillet), "The fillet", op, reason
            )) {
            return *this;
        }
        // ops#1239: where the edge's own face touches itself (a fuse's corner spot merged, E1),
        // the round's contact on that face runs past it by the merge's gap: the wider scope, which
        // builds only what OCCT fails (Onshape RB218, RB219 build it)
        FilletFallback::Request wider = request;
        wider.widerScope = true;
        if (pinchedOwn
            && constructOverKink(
                *this, input, inputEdges, wider, makerContours(*mkFillet), "The fillet", op, reason
            )) {
            return *this;
        }
        FC_THROWM(
            Base::CADKernelError,
            "The fillet ends at a vertex where a face touches itself ("
                << pinchedAt << "), where OCCT's fillet crashes; its exact construction refused: "
                << reason
        );
    }
    // FreeCAD-CH (ops#1040 cause B, RB36 2a, Single FG Heat Wire Clip #10): a concave arc whose
    // foot circle touches its plane face's rim, where an edge of the face leaves tangentially
    // against a face behind it. OCCT's round there is valid or not, and never Onshape's (a B-spline
    // face hung past the side): the exact construction alone, on the selection and what OCCT's
    // contours add to it along its tangent chains (as Onshape's propagation), with the wider scope
    // (the fill run off past the rim cut at the face), or an error
    if (radius1 == radius2 && FilletFallback::touchesRim(input.getShape(), contourEdges, request)) {
        std::string reason;
        FilletFallback::Request rimRequest = request;
        rimRequest.widerScope = true;
        if (constructOverKink(
                *this, input, inputEdges, rimRequest, makerContours(*mkFillet), "The fillet", op, reason
            )) {
            return *this;
        }
        FC_THROWM(
            Base::CADKernelError,
            "The fillet's arc ends where the rim of its plane face touches it, where OCCT's round is "
            "not Onshape's; its exact construction refused: "
                << reason
        );
    }
    std::string notchAt;
    if (FilletFallback::contactOnPartOfAnEdge(input.getShape(), contourEdges, request, &notchAt)) {
        struct Alone
        {
            FilletFallback::Construction construction;
            std::string reason;
            bool built = false;
        };
        auto alone = std::make_shared<Alone>();
        KernelBudget::run(
            "The fillet",
            [base = input.getShape(), edgeShapes, request = alongContours, alone](
                const Message_ProgressRange& range
            ) {
                // ops#1496: the constructions read the run's cancel
                FilletFallback::CancelScope cancel(range);
                alone->built = FilletFallback::construct(
                    base,
                    edgeShapes,
                    request,
                    alone->construction,
                    &alone->reason
                );
            }
        );
        takeFullRoundNote(alone->reason);
        if (alone->built) {
            try {
                FilletFallback::finish(*this, alone->construction, input, op);
                return *this;
            }
            catch (const Standard_Failure& e) {
                alone->reason = std::string("OCCT: ") + e.GetMessageString();
            }
            catch (const Base::Exception& e) {
                alone->reason = e.what();
            }
        }
        FC_THROWM(
            Base::CADKernelError,
            "The fillet's tangent line runs along part of an edge of the face next to it ("
                << notchAt
                << "), where OCCT's fillet crashes; its exact construction refused: " << alone->reason
        );
    }
    // FreeCAD-CH (ops#1020): a line running into the mitre of two earlier rounds, at a wall angle
    // of 90 to 135 degrees: Onshape builds a cylinder with a torus at its foot (oracle RB8), where
    // OCCT builds B-spline faces or fails. Asked before OCCT; refused, everything goes on as without
    // it, and where its construction refused, the call after OCCT's failure below is not asked
    // again (it would refuse the same way)
    bool mitreRunOnsRefused = false;
    std::string mitreRunOnsWhy;
    if (radius1 == radius2 && mitreRunOnCandidate(edgeShapes, contourEdges)) {
        if (roundMitreRunOns(*this, shape, edges, radius1, op, true, &mitreRunOnsRefused, &mitreRunOnsWhy)) {
            return *this;
        }
    }
    if (reflex && !prefer && radius1 == radius2) {
        // The whole rim loops in the direct builder's scope are built by it, and the rest of the
        // selection is rounded on the result: one loop out of its scope does not send the others
        // to the construction by Booleans (FSLC #50: 458 corners). As the construction below,
        // which a reflex corner asks for below the limit too
        FilletFallback::Request direct = request;
        direct.limitOnly = false;
        struct Split
        {
            FilletFallback::Construction construction;
            std::vector<TopoDS_Shape> rest;
            bool built = false;
        };
        auto split = std::make_shared<Split>();
        KernelBudget::run(
            "The fillet",
            [base = input.getShape(),
             edgeShapes,
             request = direct,
             split](const Message_ProgressRange& range) {
                // ops#1496: the constructions read the run's cancel
                FilletFallback::CancelScope cancel(range);
                split->built = FilletFallback::constructRims(
                    base,
                    edgeShapes,
                    request,
                    split->construction,
                    split->rest
                );
            }
        );
        if (split->built) {
            TopoShape stage(Tag, Hasher, getHistoryAlgorithm());
            bool named = false;
            // ops#951 (review pr503-r1 T3): a merged face's naming note of a stage that is thrown
            // away goes with it (the whole selection's build below notes its own)
            const bool notedBefore = [] {
                std::string note = FilletFallback::takeNamingOrder();
                FilletFallback::noteNamingOrder(note);
                return !note.empty();
            }();
            auto dropStageNote = [notedBefore] {
                if (!notedBefore) {
                    FilletFallback::takeNamingOrder();
                }
            };
            try {
                FilletFallback::finish(stage, split->construction, input, op);
                named = true;
            }
            catch (const Standard_Failure&) {
            }
            catch (const Base::Exception&) {
            }
            FC_LOG("fillet split: the rims built, named " << named << ", rest "
                                                        << split->rest.size() << " edges");
            if (named && split->rest.empty()) {
                *this = stage;
                return *this;
            }
            std::vector<TopoShape> rest;
            for (const auto& edge : split->rest) {
                const int index = named ? stage.findShape(edge) : 0;
                if (index <= 0) {
                    break;
                }
                rest.push_back(stage.getSubTopoShape(TopAbs_EDGE, index));
            }
            if (named && rest.size() == split->rest.size()) {
                try {
                    struct InRest
                    {
                        bool outer = inRimSplitRest;
                        InRest()
                        {
                            inRimSplitRest = true;
                        }
                        ~InRest()
                        {
                            inRimSplitRest = outer;
                        }
                    } inRest;
                    makeElementFillet(stage, rest, radius1, radius2, op);
                    // (OCCT's invalid result for the rest, which its construction refused, is
                    // not an error there: it is noted)
                    if (FilletFallback::takeInvalidResult().empty()) {
                        return *this;
                    }
                    FC_LOG("fillet split: the rest's result on the stage is invalid");
                }
                catch (const Base::CADKernelError& e) {
                    FC_LOG("fillet split: the rest failed on the stage: " << e.what());
                    // The rest is not rounded on that body: the whole selection, as without
                    // the split (its error stands). Never after the feature's time is up
                    if (KernelBudget::pastDeadline()) {
                        throw;
                    }
                }
                catch (const Standard_Failure& e) {
                    FC_LOG("fillet split: the rest failed on the stage (OCCT): " << e.GetMessageString());
                }
            }
            else {
                FC_LOG("fillet split: " << rest.size() << " of the rest's edges found on the stage");
            }
            dropStageNote();
        }
    }
    {
        // ops#1027: overflowing a strip while the chain turns round a convex arc smaller than the
        // radius fails in Onshape (RB25); OCCT can build a valid, wrong shape there (RB6 r 1.0)
        // Judged per chain (review pr1027-r1, T1): a tight arc in one chain and a narrow strip
        // beside another, disjoint chain are not RB25's case
        auto chains = makerContours(*mkFillet);
        if (chains.empty()) {
            chains.emplace_back();
            for (const auto& edge : inputEdges) {
                chains.back().push_back(edge.getShape());
            }
        }
        for (const auto& chainEdges : chains) {
            FilletFallback::Request chainRequest = request;
            chainRequest.contour = chainEdges;
            const std::string tight
                = FilletFallback::overflowPastTightArc(input.getShape(), {}, chainRequest);
            if (!tight.empty()) {
                FC_THROWM(Base::CADKernelError, tight);
            }
        }
    }
    // FreeCAD-CH (ops#1136, notes/ring-fillet-loose-tolerance-gypsum.md 4.3): at a vertex where
    // two picked edges meet, Onshape's rounds meet in a crease, OCCT's in a corner blend. Where
    // every such vertex is in the construction's scope, the vertex mitres are asked before OCCT
    // (buildDressUp()); where OCCT's result stands at one, the feature says so (noteCornerBlend())
    std::vector<FilletFallback::MitreVertex> creaseVertices;
    bool askMitres = false;
    if (radius1 == radius2) {
        try {
            askMitres = FilletFallback::mitreVertices(
                input.getShape(),
                contourEdges.empty() ? edgeShapes : contourEdges,
                request,
                &creaseVertices
            );
        }
        catch (const Standard_Failure& e) {
            FC_LOG("fillet: the vertex mitres not read: " << e.GetMessageString());
            creaseVertices.clear();
        }
    }
    auto outcome = buildDressUp(
        mkFillet,
        input,
        inputEdges,
        request,
        "The fillet",
        prefer,
        reflex,
        mergedJointFirst,
        askMitres
    );
    if (outcome->vertexMitred) {
        if (finishConstruction(*this, *outcome, input, op)) {
            // What the mitres replaced, for PR 646's migration of saved references (ops#1374)
            FilletFallback::noteMitred(
                mitreMap(input, creaseVertices, contourEdges.empty() ? edgeShapes : contourEdges)
            );
            mitreNote.keep = true;
            return *this;
        }
        // Naming it failed: today's path whole, as without the vertex mitres (the preference as
        // computed, the merged joints' construction first where it applies, the reverse-order
        // retry below)
        outcome = buildDressUp(
            mkFillet, input, inputEdges, request, "The fillet", prefer, reflex, mergedJointFirst
        );
        // The corner-blend warning still says why the mitres are not in the result (P2)
        outcome->vertexMitreReason = "their result could not be named";
    }
    if (outcome->blocked) {
        // Neither construction builds it, and OCCT's own round is valid and wrong there: never
        // returned silently (decision 150)
        FC_THROWM(
            Base::CADKernelError,
            "The fillet's round would meet a part of the body under its rim (a cavity or a hole "
            "nearer to the rounded edges than the radius), where OCCT's round runs through that "
            "part; its exact construction refused: "
                << outcome->reason
        );
    }
    // ... and where the construction builds it only by a rule new with ops#898, this retry built
    // it before that rule: OCCT's result in the reverse order stands (review of PR 484, S5).
    // Also where OCCT's result is invalid and the construction refused it, so that the feature
    // would fail: a line's and an arc's rounds meeting in a mitre at a corner, in OCCT's narrow
    // bands of radius (ops#925), build in the reverse order
    const bool failsAsIs = outcome->failed
        || (outcome->invalid && (!outcome->constructed || outcome->widerAfterInvalid));
    // The reverse order's result was taken where the mitre corners' scope has just refused on the
    // first order's invalid result: it is not asked again (ops#941). Where OCCT's first order
    // failed outright, it was not asked, and is asked on the second's valid result
    bool retried = false;
    if (failsAsIs
        && (!outcome->constructed || outcome->construction.newRule || outcome->widerAfterInvalid)
        && inputEdges.size() > 1) {
        // FreeCAD-CH (Case Base #165): OCCT's walker can fail on a tangent chain by the edge its
        // contour is seeded from (a chain's first listed edge): an ellipse seed then a line whose
        // curve runs against the chain fails, the same chain seeded from the line builds. The
        // selection is a set: once more with the edges in reverse order, on a fresh copy (the
        // maker raised the first copy's tolerances), kept only if OCCT builds a usable result
        std::vector<TopoShape> againEdges(edges.rbegin(), edges.rend());
        TopoShape againInput = FilletFallback::makerInput(shape, againEdges);
        auto again = std::make_shared<BRepFilletAPI_MakeFillet>(againInput.getShape());
        for (auto& e : againEdges) {
            again->Add(radius1, radius2, TopoDS::Edge(e.getShape()));
        }
        FilletFallback::Request againRequest = request;
        againRequest.faceTolerances = FilletFallback::faceTolerances(againInput.getShape());
        // (ops#1053: a construction in this order is never taken, below: no fuzzy tries)
        againRequest.overhangFuzzy = false;
        auto second
            = buildDressUp(again, againInput, againEdges, againRequest, "The fillet", false, reflex);
        // Where OCCT's first result was invalid (ops#925), the second stands only as a valid closed
        // solid as a whole (BRepCheck, every shell closed), else the feature fails as before. Its
        // mitre may be OCCT's in-band one, about 3e-4 mm off its rounds (named debt, ops#925 2/3;
        // coordinator's ruling, review pri931-r3 T1)
        auto closedValid = [](const TopoDS_Shape& result) {
            if (result.IsNull() || !BRepCheck_Analyzer(result).IsValid()) {
                return false;
            }
            int solids = 0;
            for (TopExp_Explorer xs(result, TopAbs_SOLID); xs.More(); xs.Next()) {
                ++solids;
                for (TopExp_Explorer xh(xs.Current(), TopAbs_SHELL); xh.More(); xh.Next()) {
                    if (!BRep_Tool::IsClosed(xh.Current())) {
                        return false;
                    }
                }
            }
            return solids > 0;
        };
        if (!second->failed && !second->thin && !second->invalid && !second->turns
            && !second->ring && !second->reflexFirst && second->wrongWay.empty() && !second->constructed
            && (outcome->failed
                || closedValid(second->touchCut.count ? second->touchCut.shape : again->Shape()))) {
            mkFillet = again;
            input = againInput;
            inputEdges = againEdges;
            retried = outcome->mitreAsked;
            outcome = second;
        }
    }
    if (outcome->preferred) {
        if (finishConstruction(*this, *outcome, input, op)) {
            return *this;
        }
        // Naming it failed: OCCT, as without the preference
        outcome = buildDressUp(mkFillet, input, inputEdges, request, "The fillet", false, reflex);
    }
    // ops#1485 way 2: OCCT's cut result kept with a warning (below); as before the cut, no later step
    // corrects it (the mitre ask, the seam join, the rolling ball), so it stays the solid it was
    bool keptCut = false;
    if (outcome->failed || outcome->thin || outcome->invalid || outcome->turns
        || outcome->reflexFirst || outcome->ring || !outcome->wrongWay.empty() || outcome->refused) {
        // (Where the construction refuses OCCT's refused result, OCCT's is returned: the feature's
        // check refuses it as before, ops#990.) ops#1053: where OCCT failed outright and the
        // construction built it only by a further, fuzzy try under an overhang, the two routes
        // below, which built it before, are asked first
        // (Also a result built only by more points of the run-off check, ops#1139: the routes
        // below came after the construction's refusal before it, and stand where they build;
        // review pri1139-r2 T3)
        const bool fuzzyLast = outcome->failed && outcome->constructed
            && (outcome->construction.fuzzy || outcome->construction.morePoints
                || outcome->construction.contactFuzzy);
        if (!fuzzyLast && finishConstruction(*this, *outcome, input, op)) {
            return *this;
        }
        if (outcome->failed && radius1 == radius2 && !mitreRunOnsRefused
            && roundMitreRunOns(*this, shape, edges, radius1, op, false, nullptr, &mitreRunOnsWhy)) {
            return *this;
        }
        if (outcome->failed && edges.size() > 1 && radius1 == radius2) {
            // Where a fuzzy result follows (review pr1053-r2 T5), what a refused attempt by
            // coverage recorded or noted is dropped, as for the mitre run-ons: it would skip the
            // feature's lost-material check on the result that stands
            std::optional<FilletFallback::Recorder> attempt;
            bool notedBefore = true;
            if (fuzzyLast) {
                attempt.emplace();
                std::string note = FilletFallback::takeNamingOrder();
                FilletFallback::noteNamingOrder(note);
                notedBefore = !note.empty();
            }
            if (roundCoveredFirst(*this, shape, edges, input, inputEdges, radius1, op, request)) {
                if (attempt) {
                    attempt->passOn();
                }
                return *this;
            }
            if (!notedBefore) {
                FilletFallback::takeNamingOrder();
            }
        }
        if (fuzzyLast && finishConstruction(*this, *outcome, input, op)) {
            return *this;
        }
        // ops#1114 B: the reflex rule kept to the groups of picked edges that hold the corner
        // (Not where the whole pick turned wrong way or formed a ring: those raise their own
        // errors, below; review pr1114-r1 T2)
        if (outcome->reflexFirst && !outcome->constructed && !outcome->ring
            && outcome->wrongWay.empty() && edges.size() > 1 && radius1 == radius2
            && roundReflexGroupsFirst(*this, shape, edges, radius1, op)) {
            return *this;
        }
        // ops#1471 R1: a band that touches a hole within tolerance, before the error or the note
        if ((outcome->failed || outcome->invalid)
            && touchLimitBuilds(
                *this,
                input,
                inputEdges,
                request,
                *outcome,
                outcome->failed ? nullptr : mkFillet.get(),
                radius1 == radius2 ? radius1 : 0.0,
                op,
                "The fillet"
            )) {
            return *this;
        }
        if ((outcome->failed || outcome->invalid)
            && lastTriesBuild(
                *this,
                input,
                inputEdges,
                request,
                *outcome,
                outcome->failed ? nullptr : mkFillet.get(),
                radius1 == radius2 ? radius1 : 0.0,
                op
            )) {
            return *this;
        }
        // The very last try (ops#1595)
        if (fullRoundBuilds(*this, input, inputEdges, contourEdges, request, *outcome, op)) {
            return *this;
        }
        if (outcome->failed) {
            // ops#1038: where the mitre run-ons refused a corner, their reason is the user's too
            // (it went only to the log, and the message named the construction's ellipse edge)
            raiseDressUpError(
                *mkFillet,
                outcome->occtError,
                mitreRunOnsWhy.empty() ? outcome->reason
                    : outcome->reason.empty()
                    ? "the mitre run-ons refused: " + mitreRunOnsWhy
                    : outcome->reason + "; the mitre run-ons refused: " + mitreRunOnsWhy
            );
        }
        if (outcome->thin) {
            raiseThinFaceError("The fillet", outcome->reason);
        }
        // ops#1485 part 2 (way 2): where OCCT's result was invalid and only the touches' cut made it
        // valid, and every construction refused, OCCT's cut result stands with a warning instead
        // of the flag's error: before the cut, these checks were not judged on an invalid result
        // and such a file built a solid (MANDATE R3: a solid never becomes a failure)
        const bool keepCut = outcome->rawInvalid && !outcome->invalid && !outcome->constructed;
        if (keepCut && (!outcome->wrongWay.empty() || outcome->turns || outcome->reflexFirst)
            && !outcome->ring && openDressUps > 1) {
            // A stage's own dress-up (review fx044f3 F1): as before the cut, its result is noted
            // invalid and the stage refuses it, never kept
            FilletFallback::noteInvalidResult(outcome->reason);
            keptCut = true;
        }
        else if (keepCut && (!outcome->wrongWay.empty() || outcome->turns || outcome->reflexFirst)
                 && !outcome->ring) {
            const std::string warning = touchCutKeptWarning(
                "The fillet",
                !outcome->wrongWay.empty() ? "as OCCT builds it " + outcome->wrongWay
                    : outcome->turns
                    ? std::string("its tangent chain turns from concave to convex at a vertex of 4 edges")
                    : std::string("it has a reflex corner with a circle"),
                outcome->reason
            );
            FC_WARN(warning);
            FilletFallback::noteCornerBlend(warning);
            keptCut = true;
        }
        if (!outcome->wrongWay.empty() && !keepCut) {
            raiseWrongWayError("The fillet", outcome->wrongWay, outcome->reason);
        }
        if (outcome->turns && !keepCut) {
            // OCCT's ends there aren't Onshape's: never returned silently (decision 150)
            FC_THROWM(
                Base::CADKernelError,
                "The fillet's tangent chain turns from concave to convex at a vertex of 4 edges, "
                "where OCCT's ends differ from Onshape's; its exact construction refused: "
                    << outcome->reason
            );
        }
        if (outcome->ring) {
            raiseRingError("The fillet", outcome->reason);
        }
        if (outcome->reflexFirst && !keepCut) {
            // OCCT's rounds there are valid and not Onshape's: never returned silently (the
            // user's ruling, 2026-11-13: build like Onshape, or refuse loudly)
            FC_THROWM(
                Base::CADKernelError,
                "The fillet has a reflex corner with a circle, at ("
                    << reflexAt.X() << ", " << reflexAt.Y() << ", " << reflexAt.Z()
                    << "), where Onshape's rounds meet in a mitre and OCCT's do not; its exact "
                       "construction refused: "
                    << outcome->reason
            );
        }
        if (outcome->invalid) {
            // ops#898 D: logged too, so that a probe of the one-edge path reads why the
            // construction refused (the feature's own check names OCCT's shape only)
            FC_LOG("fillet: OCCT's result is invalid, the exact construction refused: "
                   << outcome->reason);
            FilletFallback::noteInvalidResult(outcome->reason);
        }
    }
    // FreeCAD-CH (ops#941): where a line's and an arc's concave rounds meet in a mitre, OCCT's
    // valid mitre can be off its rounds in narrow bands of radius. Measured on OCCT's result; past
    // the visible floor (mitreAsks()), the mitre corners' scope is asked on exact copies, under its
    // own time limit within the feature's (a fillet that builds today never fails on time for it),
    // and its result stands only where its own mitre is nearer. Anything else (it refused, its time,
    // naming it failed) leaves OCCT's result: with a warning where its time ran out
    if (!outcome->failed && !outcome->thin && !outcome->invalid && !outcome->constructed
        && !retried && !keptCut && radius1 == radius2) {
        // The input's own edges: after the reverse-order retry, input is that build's copy (review
        // pr941-r1, T2)
        std::vector<TopoDS_Shape> askEdges;
        for (const auto& edge : inputEdges) {
            askEdges.push_back(edge.getShape());
        }
        std::vector<FilletFallback::MitreCorner> mitres;
        FilletFallback::MitreOff occtOff;
        bool asks = false;
        try {
            asks = FilletFallback::mitreCircleCorner(input.getShape(), askEdges, request, &mitres)
                && mitres.size() <= FilletFallback::mitreCap;
            if (asks) {
                // Closed forms on at most one edge per corner: on this thread
                occtOff = FilletFallback::mitreOff(mkFillet->Shape(), input.getShape(), mitres, radius1);
                asks = FilletFallback::mitreAsks(occtOff, radius1);
            }
        }
        catch (const Standard_Failure& e) {
            FC_LOG("fillet mitre: not measured: " << e.GetMessageString());
            asks = false;
        }
        if (asks) {
            // An exact copy of the base: a worker stopped at its time runs on abandoned, and OCCT's
            // result, which shares the base's faces, is then the feature's and is meshed for the
            // redraw (skeptic 941b, 2)
            const TopoDS_Shape baseCopy = KernelBudget::exactCopy(input.getShape());
            ContractScope::noteCopy(baseCopy);
            TopTools_IndexedMapOfShape inputEdgeMap;
            TopTools_IndexedMapOfShape copyEdgeMap;
            TopExp::MapShapes(input.getShape(), TopAbs_EDGE, inputEdgeMap);
            TopExp::MapShapes(baseCopy, TopAbs_EDGE, copyEdgeMap);
            std::vector<TopoDS_Shape> edgeCopies;
            for (const auto& edge : askEdges) {
                const int index = inputEdgeMap.FindIndex(edge);
                if (index > 0 && index <= copyEdgeMap.Extent()) {
                    edgeCopies.push_back(copyEdgeMap(index));
                }
            }
            struct Ask
            {
                DressUpOutcome outcome;
                FilletFallback::MitreOff own;
            };
            auto ask = std::make_shared<Ask>();
            FilletFallback::Request mitreRequest = request;
            mitreRequest.mitreOnly = true;
            const double seconds = KernelBudget::optionalLimit();
            const bool ran = edgeCopies.size() == askEdges.size()
                && KernelBudget::runOptional(
                    "The fillet's exact mitre",
                    [ask, baseCopy, edgeCopies, mitreRequest, mitres, radius1](
                        const Message_ProgressRange& range
                    ) {
                        // ops#1496: the constructions read the run's cancel
                        FilletFallback::CancelScope cancel(range);
                        ask->outcome.constructed = FilletFallback::construct(
                            baseCopy,
                            edgeCopies,
                            mitreRequest,
                            ask->outcome.construction,
                            &ask->outcome.reason
                        );
                        if (ask->outcome.constructed) {
                            ask->own = FilletFallback::mitreOff(
                                ask->outcome.construction.shape,
                                baseCopy,
                                mitres,
                                radius1
                            );
                        }
                    },
                    seconds
                );
            FC_LOG("fillet mitre: " << mitres.size() << " corners, OCCT's off " << occtOff.rounds
                                    << " / ends " << occtOff.ends << ", ran " << ran << ", built "
                                    << ask->outcome.constructed << ", its off " << ask->own.worst()
                                    << " " << ask->outcome.reason);
            if (!ran) {
                // Never silent: OCCT's mitre stands where the construction would have replaced it
                FC_WARN("The fillet's exact mitre was not built within its time ("
                        << seconds << " s of CPU, Part preference GeometryOptionalLimit, or what is left "
                        << "of the feature's): OCCT's mitre stands, off its rounds by up to "
                        << occtOff.worst() << " mm");
            }
            else if (ask->outcome.constructed && ask->own.found()
                     && ask->own.worst() <= FilletFallback::mitreThreshold(radius1)
                     && (!occtOff.found() || ask->own.worst() < occtOff.worst())) {
                // Named against the copy of the base, which carries the input's element map: the
                // copy's subshapes are the input's in the same order
                TopoShape inputCopy(input);
                inputCopy.setShape(baseCopy, false);
                if (finishConstruction(*this, ask->outcome, inputCopy, op)) {
                    return *this;
                }
            }
        }
    }
    for (const auto& vertex : creaseVertices) {
        if (FilletFallback::cornerBlendAt(vertex)) {
            FilletFallback::noteCornerBlend(
                FilletFallback::cornerBlendWarning(vertex.at, outcome->vertexMitreReason)
            );
        }
    }
    // ops#1471: the touches buildDressUp() cut, before the naming. Where naming the cut result
    // failed, OCCT's uncut result: invalid as it was, it gets no corrections
    const Part::TouchCut& touchCut = outcome->touchCut;
    const bool touchesCut = nameDressUpResult(*this, *mkFillet, input, op, touchCut);
    const bool invalid = touchesCut ? outcome->invalid : outcome->rawInvalid;
    if (invalid && !outcome->invalid) {
        // The route was chosen on the cut result; its naming failed and OCCT's invalid result is
        // what goes out: flagged, as where the construction refused (review r1 4)
        FilletFallback::noteInvalidResult("the touches' cut could not be named");
    }
    {
        // The selection's blend faces, and the rest of each contour's after them
        std::vector<TopoDS_Shape> selected;
        for (const auto& edge : inputEdges) {
            selected.push_back(edge.getShape());
        }
        std::vector<TopoDS_Face> blends = filletBlendFaces(*mkFillet, selected);
        std::size_t ofSelection = blends.size();
        std::vector<TopoDS_Shape> contours;
        for (int i = 1; i <= mkFillet->NbContours(); ++i) {
            for (int j = 1; j <= mkFillet->NbEdges(i); ++j) {
                contours.push_back(mkFillet->Edge(i, j));
            }
        }
        for (const auto& face : filletBlendFaces(*mkFillet, contours)) {
            if (std::none_of(blends.begin(), blends.end(), [&](const TopoDS_Face& f) {
                    return f.IsSame(face);
                })) {
                blends.push_back(face);
            }
        }
        // Before the rolling ball, whose corrected faces the maker no longer knows
        if (touchesCut) {
            // the blend faces as the cut left them; one the result doesn't hold is dropped
            // (review r1 5: a face the reshape rebuilt without recording it)
            TopTools_IndexedMapOfShape held;
            TopExp::MapShapes(getShape(), TopAbs_FACE, held);
            std::vector<TopoDS_Face> now;
            std::size_t keptOfSelection = 0;
            for (std::size_t i = 0; i < blends.size(); ++i) {
                const std::vector<TopoDS_Shape> image = touchCut.image(blends[i]);
                const TopoDS_Shape face = image.size() == 1 ? image.front() : TopoDS_Shape();
                if (!face.IsNull() && face.ShapeType() == TopAbs_FACE && held.Contains(face)) {
                    now.push_back(TopoDS::Face(face));
                    keptOfSelection += i < ofSelection ? 1 : 0;
                }
            }
            blends = std::move(now);
            ofSelection = keptOfSelection;
        }
        if (!invalid && !keptCut) {
            joinFilletBlendSeams(*this, blends);
        }
        if (radius1 == radius2 && !invalid && !keptCut) {
            // The rolling ball first: it reads the maker's generated faces, which are those of the
            // result as OCCT built it (as the join left them)
            blends.resize(ofSelection);
            makeFilletRollingBall(*this, blends, radius1, touchesCut);
        }
    }
    if (radius2 == radius1) {
        // FreeCAD-CH (Case Base #163): a stretch over a gap in the round's wall, exact
        try {
            makeRoundCanonical(*this, input, radius1);
        }
        catch (const Base::CADKernelError&) {
            // ops#993: where that stretch can't be made exact with OCCT's topology (a countersink
            // the band crosses within a line's round), Onshape's round is still the plain round cut
            // by the opening: the exact construction below the limit, or the error
            TopoShape exact(*this);
            std::string why;
            if (!FilletFallback::buildAcrossRecess(exact, shape, edges, radius1, op, &why)) {
                FC_LOG("the round over a gap in its wall not built exactly: " << why);
                throw;
            }
            *this = exact;
        }
    }
    return *this;
}

namespace
{
// FreeCAD-CH ops#1216, decision A (c875, 12-01; notes/chamfer-rim-freeform-1216.md): with WidthAt
// Narrowest angle, an edge whose faces' angle varies and which the construction doesn't take keeps
// OCCT's chamfer, the width on both faces all round (Onshape rolls one ball there: legs from w at
// the narrowest station down), logged. False makes it fail like the other WidthAt values
constexpr bool narrowestKeepsOcctChamfer = true;

/// The FC_LOG of Narrowest angle's exception: the edge, OCCT's legs and the legs of Onshape's ball
/// (w at the narrowest station, w tan(a_lo / 2) / tan(a_hi / 2) at the widest)
void logNarrowestException(
    const TopoShape& shape,
    const std::vector<TopoShape>& edges,
    const FilletFallback::AngleSpan& span,
    double width,
    const std::string& why
)
{
    std::ostringstream edge;
    if (span.edge >= 0 && span.edge < static_cast<int>(edges.size())) {
        const TopoDS_Shape& picked = edges[span.edge].getShape();
        edge << "picked edge " << span.edge + 1;
        if (const int index = shape.findShape(picked); index > 0) {
            edge << " (Edge" << index << ")";
        }
        try {
            BRepAdaptor_Curve curve(TopoDS::Edge(picked));
            const gp_Pnt middle = curve.Value((curve.FirstParameter() + curve.LastParameter()) / 2);
            edge << " through (" << middle.X() << ", " << middle.Y() << ", " << middle.Z() << ")";
        }
        catch (const Standard_Failure&) {
        }
    }
    if (span.measured) {
        FC_LOG("chamfer, Narrowest angle, "
               << why << ": " << edge.str() << ", the faces' angle "
               << Base::toDegrees(span.lowest) << " to " << Base::toDegrees(span.highest)
               << " deg; OCCT's legs " << width << " all round kept (Onshape's ball: legs " << width
               << " at the narrowest station down to "
               << width * std::tan(span.lowest / 2) / std::tan(span.highest / 2)
               << " at the widest; ops#1216 decision A)");
    }
    else {
        FC_LOG("chamfer, Narrowest angle, " << why << ": " << edge.str()
                                            << ", the faces' angle not measured; OCCT's legs "
                                            << width << " all round kept (ops#1216 decision A)");
    }
}
}  // namespace

TopoShape& TopoShape::makeElementChamfer(
    const TopoShape& shape,
    const std::vector<TopoShape>& edges,
    ChamferType chamferType,
    double radius1,
    double radius2,
    const char* op,
    Flip flipDirection
)
{
    if (!op) {
        op = Part::OpCodes::Chamfer;
    }
    const OpenDressUp open;
    ContractScope contract(
        *this,
        shape,
        edges,
        false,
        radius1,
        radius2,
        chamferType == ChamferType::equalDistance ? 0
            : chamferType == ChamferType::twoDistances ? 1
                                                       : 2
    );
    if (shape.isNull()) {
        FC_THROWM(NullShapeException, "Null shape");
    }
    if (edges.empty()) {
        FC_THROWM(NullShapeException, "Null input shape");
    }
    for (auto& e : edges) {
        if (e.isNull()) {
            FC_THROWM(NullShapeException, "Null input shape");
        }
        if (!shape.findShape(e.getShape())) {
            FC_THROWM(Base::CADKernelError, "edge does not belong to the shape");
        }
    }
    // The maker raises its input's tolerances in place: it runs on a copy (ops#345)
    // By equal distances, a chain of edges at different angles gets Onshape's setbacks
    // (FilletFallback::chainSetbacks(), notes/chamfer-chain-setbacks.md). Where neither OCCT nor
    // the construction builds them, the chamfer is built again with w on every edge, today's
    // result: a chamfer that built with w never starts failing (ruling A, section 7), except at a
    // cusp, where OCCT's result with w is no longer kept either (kernel layer step 1)
    // A first pass the construction builds only by a rule new with ops#898 waits for the second:
    // where that builds the chamfer as it did before the rule, today's result stands; where it
    // doesn't, the first pass's (review of PR 484, S5)
    std::shared_ptr<DressUpOutcome> deferred;
    TopoShape deferredInput;
    for (bool uniform : {false, true}) {
        std::vector<TopoShape> inputEdges = edges;
        const TopoShape input = FilletFallback::makerInput(shape, inputEdges);
        auto mkChamferPtr = std::make_shared<BRepFilletAPI_MakeChamfer>(input.getShape());
        BRepFilletAPI_MakeChamfer& mkChamfer = *mkChamferPtr;
        std::vector<double> setbacks;
        if (chamferType == ChamferType::equalDistance) {
            setbacks = uniform ? std::vector<double>(inputEdges.size(), radius1)
                               : FilletFallback::chainSetbacks(input, inputEdges, radius1);
        }
        const bool setbacksDiffer
            = std::any_of(setbacks.begin(), setbacks.end(), [&](double setback) {
                  return setback != radius1;
              });
        for (std::size_t i = 0; i < inputEdges.size(); ++i) {
            const auto& edge = inputEdges[i].getShape();
            if (BRep_Tool::Degenerated(TopoDS::Edge(edge))) {
                FC_THROWM(Base::CADKernelError, "chamfer edge is degenerated");
            }
            // Add edge to fillet algorithm
            TopoDS_Shape face;
            if (flipDirection == Flip::flip) {
                const auto faces = input.findAncestorsShapes(edge, TopAbs_FACE);
                if (faces.empty()) {
                    FC_THROWM(Base::CADKernelError, "chamfer edge has no adjacent face");
                }
                face = faces.back();
            }
            else {
                face = input.findAncestorShape(edge, TopAbs_FACE);
            }
            if (face.IsNull()) {
                FC_THROWM(Base::CADKernelError, "chamfer edge has no adjacent face");
            }
            switch (chamferType) {
                case ChamferType::equalDistance:  // The edge's setback on both faces
                    mkChamfer
                        .Add(setbacks[i], setbacks[i], TopoDS::Edge(edge), TopoDS::Face(face));
                    break;
                case ChamferType::twoDistances:  // Two distances
                    mkChamfer.Add(radius1, radius2, TopoDS::Edge(edge), TopoDS::Face(face));
                    break;
                case ChamferType::distanceAngle:  // Distance and angle
                    mkChamfer.AddDA(
                        radius1,
                        Base::toRadians(radius2),
                        TopoDS::Edge(edge),
                        TopoDS::Face(face)
                    );
                    break;
            }
        }
        Part::SignalException sig;
        FilletFallback::Request request;
        // Before the maker raises the copy's tolerances in place
        request.faceTolerances = FilletFallback::faceTolerances(input.getShape());
        request.kind = FilletFallback::Kind::Chamfer;
        request.size1 = radius1;
        request.size2 = radius2;
        request.chamferType = chamferType;
        request.flipDirection = flipDirection;
        if (setbacksDiffer) {
            request.setbacks = setbacks;
        }
        // FreeCAD-CH ops#942 (notes/chamfer-varying-angle-942.md 3 c, 4): every picked edge a
        // closed contour of its own, one of them along which the faces' angle varies: Onshape's
        // chamfer is a ball rolled round it (two offsets on a cone or free-form face, ops#1216),
        // which the construction builds before OCCT, with
        // the width where PartDesign::Chamfer's WidthAt puts it (ChamferWidthScope)
        const FilletFallback::ChamferWidth& width = FilletFallback::chamferWidth();
        bool varying = false;
        bool freeFormRim = false;  // a picked edge is a rim on a free-form face, its angle varying
        bool rimInPieces = false;  // one of the varying edges is a rim in pieces
        // ops#1216 decision A: Narrowest angle along an edge whose faces' angle varies, where the
        // width on both faces all round is about to be returned (OCCT's chamfer, or the dress-up's
        // construction of it): kept and logged, or refused when narrowestKeepsOcctChamfer is false
        bool narrowestPending = false;
        FilletFallback::AngleSpan narrowestSpan;
        const auto keepOcctNarrowest = [&]() {
            if (!narrowestPending) {
                return;
            }
            if (!narrowestKeepsOcctChamfer) {
                FC_THROWM(
                    Base::CADKernelError,
                    "The chamfer's width at the narrowest angle is built only where every picked "
                    "edge is a closed edge of its own (or one of edges that close a rim between "
                    "the same two faces), between a plane and a cylinder or a cylinder and a cone "
                    "or a free-form face"
                );
            }
            logNarrowestException(
                shape,
                edges,
                narrowestSpan,
                radius1,
                "not taken by the construction"
            );
        };
        if (chamferType == ChamferType::equalDistance) {
            std::vector<TopoDS_Shape> plain;
            plain.reserve(inputEdges.size());
            for (const auto& edge : inputEdges) {
                plain.push_back(edge.getShape());
            }
            if (!setbacksDiffer) {
                request.widthAt = width.at;
                request.widthPoints = width.points;
                varying = FilletFallback::variesAlongLoneEdge(
                    input.getShape(),
                    plain,
                    request,
                    &rimInPieces
                );
            }
            // A rim on a free-form face whose angle varies is the construction's or fails, at
            // every WidthAt: never OCCT's width all round (P2, no silent fallback; c879's ruling,
            // ops#1216, relayed by the Mac coordinator). Not taken here (picked with an open edge
            // or a chain, or refused by its analysis: review r4 R1): it fails now
            freeFormRim = FilletFallback::freeFormRimVaries(input.getShape(), plain);
            if (freeFormRim && !varying) {
                FC_THROWM(
                    Base::CADKernelError,
                    "The chamfer along a hole's rim in a free-form face, whose faces' angle "
                    "varies, is built only where every picked edge is a closed edge of its own "
                    "that the construction takes: chamfer the rim on its own"
                );
            }
            // A rim in pieces the same way (variesAlongLoneEdge reports it whether taken or not)
            if (rimInPieces && !varying) {
                FC_THROWM(
                    Base::CADKernelError,
                    "The chamfer along a rim in pieces, whose faces' angle varies, is built only "
                    "where every picked edge or rim is closed on its own and the construction "
                    "takes it: chamfer the rim on its own"
                );
            }
            // ops#1216: also where a chain's setbacks differ, whose pass builds OCCT's chamfer
            // with no WidthAt (the skeptic's silent path 4). Never a silent width on both faces
            // all round for the other values (section 4 point 10). Narrowest angle is decided
            // where OCCT's width on both faces is returned (keepOcctNarrowest below), so the
            // constructions taken before it (a rim over a round, a kink, a pinch) stand
            const bool narrowest = width.at == FilletFallback::WidthAt::narrowest;
            if (!varying
                && (!narrowest || !narrowestKeepsOcctChamfer
                    || FC_LOG_INSTANCE.isEnabled(FC_LOGLEVEL_LOG))
                && FilletFallback::anglesVary(input.getShape(), plain, &narrowestSpan)) {
                if (narrowest) {
                    narrowestPending = true;
                }
                else {
                    FC_THROWM(
                        Base::CADKernelError,
                        "The chamfer's width "
                            << (width.at == FilletFallback::WidthAt::widest
                                    ? "at the widest angle"
                                    : "at a reference point")
                            << " is built only where every picked edge is a closed edge of its "
                               "own (or one of edges that close a rim between the same two "
                               "faces), between a plane and a cylinder or a cylinder and a cone "
                               "or a free-form face: choose Narrowest angle"
                    );
                }
            }
            if (varying) {
                request.varyingAngle = true;
                request.limitOnly = false;
            }
        }
        // FreeCAD-CH (ops#762): a contour through a kink, as the fillet's
        std::string kinkAt;
        std::vector<std::vector<TopoDS_Shape>> runs;
        if (FilletFallback::kinkedContour(makerContours(mkChamfer), &kinkAt, &runs)) {
            if (setbacksDiffer && !uniform) {
                // The construction builds one width: the pass with the width on every edge
                continue;
            }
            std::string reason;
            if (constructOverKink(*this, input, inputEdges, request, runs, "The chamfer", op, reason)) {
                return *this;
            }
            FC_THROWM(
                Base::CADKernelError,
                "The chamfer runs over a slight corner between its edges ("
                    << kinkAt
                    << "), where OCCT's chamfer leaves a tooth; its exact construction refused: "
                    << reason
            );
        }
        // FreeCAD-CH (ops#953, ops#1239): a contour ending at a pinched vertex, as the fillet's
        std::string pinchedAt;
        bool pinchedOwn = false;
        if (pinchedContourEnd(input.getShape(), makerContours(mkChamfer), &pinchedAt, &pinchedOwn)) {
            if (setbacksDiffer && !uniform) {
                continue;
            }
            std::string reason;
            if (constructOverKink(
                    *this, input, inputEdges, request, makerContours(mkChamfer), "The chamfer", op, reason
                )) {
                return *this;
            }
            FilletFallback::Request wider = request;
            wider.widerScope = true;
            if (pinchedOwn
                && constructOverKink(
                    *this, input, inputEdges, wider, makerContours(mkChamfer), "The chamfer", op, reason
                )) {
                return *this;
            }
            FC_THROWM(
                Base::CADKernelError,
                "The chamfer ends at a vertex where a face touches itself ("
                    << pinchedAt << "), where OCCT's chamfer crashes; its exact construction refused: "
                    << reason
            );
        }
        // FreeCAD-CH ops#1051 class C (notes/class-c-chamfer-round-1051.md 8.2): a hole's rim
        // over a round, the round's stretch picked: Onshape's two constant ranges, not OCCT's legs
        if (!varying && !setbacksDiffer && chamferType != ChamferType::distanceAngle
            && width.at == FilletFallback::WidthAt::narrowest && mkChamfer.NbContours() == 1) {
            std::vector<std::pair<TopoDS_Shape, TopoDS_Shape>> listed;
            for (const auto& edge : inputEdges) {
                TopoDS_Shape face;
                if (flipDirection == Flip::flip) {
                    const auto faces = input.findAncestorsShapes(edge.getShape(), TopAbs_FACE);
                    if (!faces.empty()) {
                        face = faces.back();
                    }
                }
                else {
                    face = input.findAncestorShape(edge.getShape(), TopAbs_FACE);
                }
                listed.emplace_back(edge.getShape(), face);
            }
            FilletFallback::Construction construction;
            std::string reason;
            const auto rim = FilletFallback::rimOverRound(
                input.getShape(),
                makerContours(mkChamfer).front(),
                listed,
                radius1,
                chamferType == ChamferType::twoDistances ? radius2 : radius1,
                construction,
                reason
            );
            if (rim == FilletFallback::RimOverRound::built) {
                FilletFallback::finish(*this, construction, input, op);
                return *this;
            }
            if (rim == FilletFallback::RimOverRound::refused) {
                FC_THROWM(Base::CADKernelError, "The chamfer along the hole's rim: " << reason);
            }
            FC_LOG("chamfer: not a rim over a round ("
                   << (rim == FilletFallback::RimOverRound::failed ? "failed: " : "") << reason
                   << ")");
        }
        FilletFallback::takeInvalidResult();
        // FreeCAD-CH (ops#1136): the vertex mitres before OCCT, as the fillet's, by equal
        // distances only (preferConstruction() is false for a chamfer: asked here)
        std::vector<FilletFallback::MitreVertex> creaseVertices;
        bool askMitres = false;
        if (!varying && !setbacksDiffer) {
            std::vector<TopoDS_Shape> contour;
            for (const auto& chain : makerContours(mkChamfer)) {
                contour.insert(contour.end(), chain.begin(), chain.end());
            }
            if (contour.empty()) {
                for (const auto& edge : inputEdges) {
                    contour.push_back(edge.getShape());
                }
            }
            try {
                askMitres = FilletFallback::mitreVertices(
                    input.getShape(),
                    contour,
                    request,
                    &creaseVertices
                );
            }
            catch (const Standard_Failure& e) {
                FC_LOG("chamfer: the vertex mitres not read: " << e.GetMessageString());
                creaseVertices.clear();
            }
        }
        auto outcome = buildDressUp(
            mkChamferPtr,
            input,
            inputEdges,
            request,
            "The chamfer",
            varying,
            false,
            false,
            askMitres
        );
        if (outcome->vertexMitred) {
            if (finishConstruction(*this, *outcome, input, op)) {
                return *this;
            }
            // Naming it failed: OCCT, as without the vertex mitres (asked only where varying is
            // false)
            outcome = buildDressUp(
                mkChamferPtr,
                input,
                inputEdges,
                request,
                "The chamfer",
                varying
            );
            // The corner-blend warning still says why the mitres are not in the result (P2)
            outcome->vertexMitreReason = "their result could not be named";
        }
        if (varying) {
            if (outcome->preferred && finishConstruction(*this, *outcome, input, op)) {
                return *this;
            }
            // A rim on a free-form face (freeFormRim above) or a rim in pieces fails at every WidthAt
            // where the construction refuses: OCCT's width all round there was never a varying
            // edge's chamfer before ops#1216 PR 3, and P2 wants no silent fallback (the Mac
            // coordinator's ruling, ops#673 7330738649; c879's). So does a rim whose two offsets
            // could not be solved (ops#1216's cone-legs fix, skeptic change 1): it built one ball
            // before, and OCCT's width all round would be a larger silent error
            const bool legsUnsolved = !outcome->preferred
                && outcome->reason.find(FilletFallback::legsUnsolvedRefusal) != std::string::npos;
            if (width.at != FilletFallback::WidthAt::narrowest || !narrowestKeepsOcctChamfer
                || freeFormRim || rimInPieces || legsUnsolved) {
                FC_THROWM(
                    Base::CADKernelError,
                    "The chamfer along an edge whose faces' angle varies could not be built with "
                    "its width "
                        << (width.at == FilletFallback::WidthAt::widest ? "at the widest angle"
                            : width.at == FilletFallback::WidthAt::narrowest
                            ? "at the narrowest angle"
                            : "at a reference point")
                        << ": " << (outcome->preferred ? "naming its result failed" : outcome->reason)
                );
            }
            // The narrowest angle: OCCT's chamfer, the width on both faces all round, stands where
            // it builds, as before (a chamfer that builds today never starts failing; except, since
            // ops#1216's cone-legs fix, a cone rim whose two offsets can't be solved: above)
            if (FC_LOG_INSTANCE.isEnabled(FC_LOGLEVEL_LOG)) {
                std::vector<TopoDS_Shape> plain;
                for (const auto& edge : inputEdges) {
                    plain.push_back(edge.getShape());
                }
                FilletFallback::AngleSpan span;
                if (FilletFallback::anglesVary(input.getShape(), plain, &span)) {
                    logNarrowestException(
                        shape,
                        edges,
                        span,
                        radius1,
                        std::string("the construction refused: ")
                            + (outcome->preferred ? "naming its result failed" : outcome->reason)
                    );
                }
            }
            if (outcome->preferred) {
                request.varyingAngle = false;
                request.limitOnly = true;
                outcome = buildDressUp(mkChamferPtr, input, inputEdges, request, "The chamfer");
            }
        }
        if (outcome->failed || outcome->thin || outcome->invalid || outcome->cusp || outcome->ring
            || !outcome->wrongWay.empty()) {
            if (setbacksDiffer && outcome->constructed && outcome->construction.newRule) {
                deferred = outcome;
                deferredInput = input;
                continue;
            }
            const bool invalidOnly = outcome->invalid && !outcome->failed && !outcome->thin
                && !outcome->cusp && !outcome->ring && outcome->wrongWay.empty();
            if (deferred && (outcome->constructed ? outcome->construction.newRule : !invalidOnly)
                && finishConstruction(*this, *deferred, deferredInput, op)) {
                keepOcctNarrowest();
                return *this;
            }
            if (finishConstruction(*this, *outcome, input, op)) {
                keepOcctNarrowest();
                return *this;
            }
            if (setbacksDiffer) {
                continue;  // w on every edge
            }
            // ops#1471 R1, as the fillet's
            if ((outcome->failed || outcome->invalid)
                && touchLimitBuilds(
                    *this,
                    input,
                    inputEdges,
                    request,
                    *outcome,
                    outcome->failed ? nullptr : &mkChamfer,
                    0.0,
                    op,
                    "The chamfer"
                )) {
                keepOcctNarrowest();
                return *this;
            }
            if (outcome->failed) {
                raiseDressUpError(mkChamfer, outcome->occtError, outcome->reason);
            }
            if (outcome->thin) {
                raiseThinFaceError("The chamfer", outcome->reason);
            }
            // ops#1485 part 2 (way 2), as the fillet's
            const bool keepCut = outcome->rawInvalid && !outcome->invalid
                && !outcome->constructed && !outcome->cusp && !outcome->ring;
            if (!outcome->wrongWay.empty() && keepCut && openDressUps > 1) {
                FilletFallback::noteInvalidResult(outcome->reason);  // a stage's: as the fillet's
            }
            else if (!outcome->wrongWay.empty() && keepCut) {
                const std::string warning = touchCutKeptWarning(
                    "The chamfer",
                    "as OCCT builds it " + outcome->wrongWay,
                    outcome->reason
                );
                FC_WARN(warning);
                FilletFallback::noteCornerBlend(warning);
            }
            else if (!outcome->wrongWay.empty()) {
                raiseWrongWayError("The chamfer", outcome->wrongWay, outcome->reason);
            }
            if (outcome->cusp) {
                // OCCT's chamfer there can be valid and wrong (Case Base #76, oracle 17 Q-CUSP): never
                // returned where the construction refuses, valid or not (Sean's ruling of 11-13:
                // build like Onshape, else refuse loudly; notes/kernel-layer.md P5)
                raiseCuspError(shape, edges, input, inputEdges, outcome->reason);
            }
            if (outcome->ring) {
                raiseRingError("The chamfer", outcome->reason);
            }
            if (outcome->invalid) {
                FilletFallback::noteInvalidResult(outcome->reason);
            }
        }
        logVaryingContours(
            input,
            mkChamfer,
            inputEdges,
            chamferType,
            radius1,
            radius2,
            varying           ? "ops942-fallback"
                : setbacksDiffer ? "chain"
                : uniform        ? "uniform-retry"
                                 : "plain"
        );
        keepOcctNarrowest();
        for (const auto& vertex : creaseVertices) {
            if (FilletFallback::cornerBlendAt(vertex)) {
                FilletFallback::noteCornerBlend(
                    FilletFallback::cornerBlendWarning(vertex.at, outcome->vertexMitreReason)
                );
            }
        }
        // ops#1471: the touches buildDressUp() cut, before the naming, as the fillet's
        if (!nameDressUpResult(*this, mkChamfer, input, op, outcome->touchCut) && outcome->rawInvalid
            && !outcome->invalid) {
            FilletFallback::noteInvalidResult("the touches' cut could not be named");
        }
        return *this;
    }
    return *this;  // not reached: the second pass has no setbacks that differ
}

TopoShape& TopoShape::makeElementDefeaturing(
    const TopoShape& shape,
    const std::vector<TopoShape>& faces,
    const char* op,
    ElementMapPolicy elementMapPolicy
)
{
    if (!op) {
        op = Part::OpCodes::Defeaturing;
    }
    if (shape.isNull()) {
        FC_THROWM(NullShapeException, "Null shape");
    }
    if (faces.empty()) {
        FC_THROWM(NullShapeException, "Null input shape");
    }

    BRepAlgoAPI_Defeaturing mkDefeaturing;
    mkDefeaturing.SetRunParallel(true);
    mkDefeaturing.SetToFillHistory(true);
    mkDefeaturing.SetShape(shape.getShape());
    for (const auto& face : faces) {
        if (face.isNull()) {
            FC_THROWM(NullShapeException, "Null input shape");
        }
        const auto& faceShape = face.getShape();
        if (faceShape.ShapeType() != TopAbs_FACE) {
            FC_THROWM(Base::CADKernelError, "defeaturing input shape is not a face");
        }
        if (!shape.findShape(faceShape)) {
            FC_THROWM(Base::CADKernelError, "defeaturing face does not belong to the shape");
        }
        mkDefeaturing.AddFaceToRemove(faceShape);
    }

#if OCC_VERSION_HEX >= 0x070600
    mkDefeaturing.Build(std::make_unique<Part::ProgressIndicator>()->Start());
#else
    mkDefeaturing.Build();
#endif
    if (!mkDefeaturing.IsDone()) {
        Standard_SStream ss;
        mkDefeaturing.DumpErrors(ss);
        throw Base::RuntimeError(ss.str().c_str());
    }
    if (mkDefeaturing.Shape().IsNull()) {
        FC_THROWM(NullShapeException, "Null shape");
    }

    return makeElementShape(mkDefeaturing, shape, op, elementMapPolicy);
}

TopoShape& TopoShape::makeElementGeneralFuse(
    const std::vector<TopoShape>& _shapes,
    std::vector<std::vector<TopoShape>>& modifies,
    double tol,
    const char* op
)
{
    if (!op) {
        op = Part::OpCodes::GeneralFuse;
    }

    if (_shapes.empty()) {
        FC_THROWM(NullShapeException, "Null input shape");
    }

    std::vector<TopoShape> shapes(_shapes);

    BRepAlgoAPI_BuilderAlgo mkGFA;
    mkGFA.SetRunParallel(true);
    TopTools_ListOfShape GFAArguments;
    for (auto& shape : shapes) {
        if (shape.isNull()) {
            FC_THROWM(NullShapeException, "Null input shape");
        }
        GFAArguments.Append(shape.getShape());
    }
    mkGFA.SetArguments(GFAArguments);
    if (tol > 0.0) {
        mkGFA.SetFuzzyValue(tol);
    }
    else if (tol < 0.0) {
        FCBRepAlgoAPIHelper::setAutoFuzzy(&mkGFA);
    }
    mkGFA.SetNonDestructive(Standard_True);
    // OCCT's intersection would not end on it (ops#773)
    FCBRepAlgoAPIHelper::refuseFacesWithoutWidth(GFAArguments);
#if OCC_VERSION_HEX >= 0x070600
    mkGFA.Build(std::make_unique<Part::ProgressIndicator>()->Start());
#else
    mkGFA.Build();
#endif
    if (!mkGFA.IsDone()) {
        FC_THROWM(Base::CADKernelError, "GeneralFuse failed");
    }
    makeElementShape(mkGFA, shapes, op);
    modifies.resize(shapes.size());
    int index = 0;
    for (auto& shape : shapes) {
        auto& mod = modifies[index++];
        for (TopTools_ListIteratorOfListOfShape it(mkGFA.Modified(shape.getShape())); it.More();
             it.Next()) {
            TopoShape res(Tag);
            res.setHistoryAlgorithm(getHistoryAlgorithm());
            res.setShape(it.Value());
            mod.push_back(res);
        }
        mapSubElementsTo(mod);
    }
    return *this;
}

TopoShape& TopoShape::makeElementFuse(const std::vector<TopoShape>& shapes, const char* op, double tol)
{
    return makeElementBoolean(Part::OpCodes::Fuse, shapes, op, tol);
}

TopoShape& TopoShape::makeElementCut(const std::vector<TopoShape>& shapes, const char* op, double tol)
{
    return makeElementBoolean(Part::OpCodes::Cut, shapes, op, tol);
}

TopoShape& TopoShape::makeElementXor(
    const std::vector<TopoShape>& shapes,
    const char* op,
    double tol,
    ElementMapPolicy elementMapPolicy
)
{
    if (shapes.empty()) {
        FC_THROWM(NullShapeException, "Null shape");
    }

    if (Base::Sequencer().wasCanceled()) {
        FC_THROWM(Base::CADKernelError, "User aborted");
    }

    if (!op) {
        op = Part::OpCodes::Xor;
    }

    std::vector<TopoShape> expandedShapes;
    // Same compound expansion as Fuse
    for (auto it = shapes.begin(); it != shapes.end(); ++it) {
        auto& shape = *it;
        if (shape.isNull()) {
            FC_THROWM(NullShapeException, "Null input shape for XOR operation");
        }
        if (shape.shapeType() == TopAbs_COMPOUND) {
            if (expandedShapes.empty()) {
                expandedShapes.insert(expandedShapes.end(), shapes.begin(), it);
            }
            expandCompound(shape, expandedShapes);
        }
        else if (!expandedShapes.empty()) {
            expandedShapes.push_back(shape);
        }
    }

    const auto& inputs = expandedShapes.empty() ? shapes : expandedShapes;
    // Note: The inputs.empty() check is now redundant because of the check at the top,
    // but it's harmless to leave it.
    if (inputs.empty()) {
        FC_THROWM(NullShapeException, "Null shape");
    }
    if (inputs.size() == 1) {
        *this = inputs[0];
        if (elementMapPolicy == ElementMapPolicy::Drop) {
            dropElementNaming();
        }
        if (shapes.size() == 1) {
            FC_WARN("Boolean operation with only one shape input");
        }
        return *this;
    }

    TopoShape result = inputs[0];
    for (size_t i = 1; i < inputs.size(); ++i) {
        // The final op is only applied on the very last iteration.
        const char* currentOp = (i == inputs.size() - 1) ? op : nullptr;

        // Step 1: Union(A, B) - intermediate result, no op code.
        TopoShape tempUnion(0, Hasher, getHistoryAlgorithm());
        tempUnion.makeElementBoolean(
            Part::OpCodes::Fuse,
            {result, inputs[i]},
            nullptr,
            tol,
            elementMapPolicy
        );

        // Step 2: Common(A, B) - intermediate result, no op code.
        TopoShape tempCommon(0, Hasher, getHistoryAlgorithm());
        tempCommon.makeElementBoolean(
            Part::OpCodes::Common,
            {result, inputs[i]},
            nullptr,
            tol,
            elementMapPolicy
        );

        // Step 3: Compute the final result for this iteration
        if (tempCommon.isNull() || tempCommon.getShape().IsNull()) {
            // No intersection, XOR is the same as Union.
            // We still call the boolean op to get the correct history.
            result.makeElementBoolean(
                Part::OpCodes::Fuse,
                {result, inputs[i]},
                currentOp,
                tol,
                elementMapPolicy
            );
        }
        else {
            // Final result is Cut(Union, Common).
            result.makeElementBoolean(
                Part::OpCodes::Cut,
                {tempUnion, tempCommon},
                currentOp,
                tol,
                elementMapPolicy
            );
        }
    }

    *this = result;
    if (elementMapPolicy == ElementMapPolicy::Drop) {
        dropElementNaming();
    }
    return *this;
}

TopoShape& TopoShape::makeElementShape(
    BRepBuilderAPI_MakeShape& mkShape,
    const TopoShape& source,
    const char* op,
    ElementMapPolicy elementMapPolicy
)
{
    std::vector<TopoShape> sources(1, source);
    return makeElementShape(mkShape, sources, op, elementMapPolicy);
}

TopoShape& TopoShape::makeElementShape(
    BRepBuilderAPI_MakeShape& mkShape,
    const std::vector<TopoShape>& shapes,
    const char* op,
    ElementMapPolicy elementMapPolicy
)
{
    TopoDS_Shape shape;
    // OCCT 7.3.x requires calling Solid() and not Shape() to function correctly
    if (typeid(mkShape) == typeid(BRepPrimAPI_MakeHalfSpace)) {
        shape = static_cast<BRepPrimAPI_MakeHalfSpace&>(mkShape).Solid();
    }
    else {
        shape = mkShape.Shape();
    }
    return makeShapeWithElementMap(shape, MapperMaker(mkShape), shapes, op, elementMapPolicy);
}

TopoShape& TopoShape::makeElementShape(
    BRepFeat_Form& mkShape,
    const std::vector<TopoShape>& sources,
    const TopoShape& upTo,
    const char* op
)
{
    const App::HistoryAlgorithm& historyAlgorithm = getHistoryAlgorithm();

    if (!op) {
        if (historyAlgorithm == App::HistoryAlgorithm::V1) {
            op = Part::OpCodes::Prism;
        }
        else if (historyAlgorithm == App::HistoryAlgorithm::V2) {
            op = Part::OpCodes::Extrude;
        }
    }

    MapperPrism mapper(mkShape, upTo, sources, historyAlgorithm);
    makeShapeWithElementMap(mkShape.Shape(), mapper, sources, op);
    return *this;
}


namespace
{
// FreeCAD-CH (replica PS164C rb39): Onshape's loft has a plane wherever a side is flat and a line
// wherever an edge is straight; OCCT's ThruSections leaves both as B-splines, so a chamfer or fillet
// that picks such an edge as a line (or a sketch on such a face) finds nothing. After the loft, the
// B-spline faces that are planar become planes, and the straight B-spline edges whose every face is a
// plane become lines. The topology and its order stay as they were, so the element map (the names)
// is kept as it is.
class LoftCanonicalModification: public BRepTools_Modification
{
public:
    explicit LoftCanonicalModification(const TopoDS_Shape& shape)
    {
        for (TopExp_Explorer it(shape, TopAbs_FACE); it.More(); it.Next()) {
            const TopoDS_Face& face = TopoDS::Face(it.Current());
            TopLoc_Location location;
            const Handle(Geom_Surface) surface = BRep_Tool::Surface(face, location);
            if (surface.IsNull()
                || !(surface->IsKind(STANDARD_TYPE(Geom_BSplineSurface))
                     || surface->IsKind(STANDARD_TYPE(Geom_BezierSurface)))) {
                continue;
            }
            // A degenerate edge (a loft to a point) has no 3D curve to project a new pcurve from
            bool degenerate = false;
            for (TopExp_Explorer e(face, TopAbs_EDGE); e.More() && !degenerate; e.Next()) {
                degenerate = BRep_Tool::Degenerated(TopoDS::Edge(e.Current()));
            }
            if (degenerate) {
                continue;
            }
            GeomLib_IsPlanarSurface check(surface, Precision::Confusion());
            if (!check.IsPlanar()) {
                continue;
            }
            // The plane's normal points as the surface's did, so the face keeps its side
            gp_Ax3 axes = check.Plan().Position();
            double u1 {}, u2 {}, v1 {}, v2 {};
            surface->Bounds(u1, u2, v1, v2);
            gp_Pnt point;
            gp_Vec du;
            gp_Vec dv;
            surface->D1((u1 + u2) / 2, (v1 + v2) / 2, point, du, dv);
            const gp_Vec normal = du.Crossed(dv);
            if (normal.Magnitude() < Precision::Confusion()) {
                continue;
            }
            if (gp_Vec(axes.Direction()).Dot(normal) < 0) {
                axes.ZReverse();
            }
            planes[face.TShape().get()] = new Geom_Plane(axes);
        }
        TopTools_IndexedDataMapOfShapeListOfShape edgeFaces;
        TopExp::MapShapesAndAncestors(shape, TopAbs_EDGE, TopAbs_FACE, edgeFaces);
        for (int i = 1; i <= edgeFaces.Extent(); ++i) {
            const TopoDS_Edge& edge = TopoDS::Edge(edgeFaces.FindKey(i));
            TopLoc_Location location;
            double first {}, last {};
            const Handle(Geom_Curve) curve = BRep_Tool::Curve(edge, location, first, last);
            if (curve.IsNull()
                || !(curve->IsKind(STANDARD_TYPE(Geom_BSplineCurve))
                     || curve->IsKind(STANDARD_TYPE(Geom_BezierCurve)))) {
                continue;
            }
            bool allPlanes = !edgeFaces(i).IsEmpty();
            for (const TopoDS_Shape& face : edgeFaces(i)) {
                TopLoc_Location faceLocation;
                const Handle(Geom_Surface) surface =
                    BRep_Tool::Surface(TopoDS::Face(face), faceLocation);
                if (!planes.count(face.TShape().get())
                    && (surface.IsNull() || !surface->IsKind(STANDARD_TYPE(Geom_Plane)))) {
                    allPlanes = false;
                }
            }
            const gp_Pnt start = curve->Value(first);
            const gp_Pnt end = curve->Value(last);
            if (!allPlanes || start.Distance(end) < Precision::Confusion()) {
                continue;
            }
            const gp_Dir direction(gp_Vec(start, end));
            const gp_Lin line(start, direction);
            bool straight = true;
            double previous = 0;
            for (int k = 1; k < 16 && straight; ++k) {
                const gp_Pnt point = curve->Value(first + (last - first) * k / 16);
                const double along = gp_Vec(start, point).Dot(gp_Vec(direction));
                straight = line.Distance(point) < Precision::Confusion() && along > previous;
                previous = along;
            }
            if (straight) {
                lines[edge.TShape().get()] = new Geom_Line(line);
            }
        }
    }

    bool isEmpty() const
    {
        return planes.empty() && lines.empty();
    }

    Standard_Boolean NewSurface(const TopoDS_Face& face,
                                Handle(Geom_Surface)& surface,
                                TopLoc_Location& location,
                                Standard_Real& tolerance,
                                Standard_Boolean& reverseWires,
                                Standard_Boolean& reverseFace) override
    {
        const auto plane = planes.find(face.TShape().get());
        if (plane == planes.end()) {
            return Standard_False;
        }
        BRep_Tool::Surface(face, location);
        surface = plane->second;
        tolerance = BRep_Tool::Tolerance(face);
        reverseWires = Standard_False;
        reverseFace = Standard_False;
        return Standard_True;
    }

    Standard_Boolean NewCurve(const TopoDS_Edge& edge,
                              Handle(Geom_Curve)& curve,
                              TopLoc_Location& location,
                              Standard_Real& tolerance) override
    {
        const auto line = lines.find(edge.TShape().get());
        if (line == lines.end()) {
            return Standard_False;
        }
        double first {}, last {};
        BRep_Tool::Curve(edge, location, first, last);
        curve = line->second;
        tolerance = BRep_Tool::Tolerance(edge);
        return Standard_True;
    }

    Standard_Boolean NewPoint(const TopoDS_Vertex&, gp_Pnt&, Standard_Real&) override
    {
        return Standard_False;
    }

    Standard_Boolean NewCurve2d(const TopoDS_Edge& edge,
                                const TopoDS_Face& face,
                                const TopoDS_Edge&,
                                const TopoDS_Face&,
                                Handle(Geom2d_Curve)& curve2d,
                                Standard_Real& tolerance) override
    {
        const auto plane = planes.find(face.TShape().get());
        const auto line = lines.find(edge.TShape().get());
        if (plane == planes.end() && line == lines.end()) {
            return Standard_False;
        }
        // The plane and the curve each in its own frame: the curve is brought into the plane's
        TopLoc_Location surfaceLocation;
        const Handle(Geom_Surface) oldSurface = BRep_Tool::Surface(face, surfaceLocation);
        Handle(Geom_Plane) surface;
        if (plane != planes.end()) {
            surface = plane->second;
        }
        else {
            surface = Handle(Geom_Plane)::DownCast(oldSurface);
            if (surface.IsNull()) {
                return Standard_False;
            }
        }
        TopLoc_Location curveLocation;
        double first {}, last {};
        Handle(Geom_Curve) curve = BRep_Tool::Curve(edge, curveLocation, first, last);
        if (curve.IsNull()) {
            return Standard_False;
        }
        if (line != lines.end()) {
            first = parameterOn(line->second, curve->Value(first));
            last = parameterOn(line->second, curve->Value(last));
            curve = line->second;
        }
        if (!curveLocation.IsEqual(surfaceLocation)) {
            curve = Handle(Geom_Curve)::DownCast(
                curve->Transformed((surfaceLocation.Inverted() * curveLocation).Transformation()));
        }
        curve2d = GeomProjLib::Curve2d(curve, first, last, surface);
        tolerance = BRep_Tool::Tolerance(edge);
        return !curve2d.IsNull();
    }

    Standard_Boolean NewParameter(const TopoDS_Vertex& vertex,
                                  const TopoDS_Edge& edge,
                                  Standard_Real& parameter,
                                  Standard_Real& tolerance) override
    {
        const auto line = lines.find(edge.TShape().get());
        if (line == lines.end()) {
            return Standard_False;
        }
        // Through the old curve, so the point is in the line's frame
        TopLoc_Location location;
        double first {}, last {};
        const Handle(Geom_Curve) curve = BRep_Tool::Curve(edge, location, first, last);
        if (curve.IsNull()) {
            return Standard_False;
        }
        parameter = parameterOn(line->second, curve->Value(BRep_Tool::Parameter(vertex, edge)));
        tolerance = BRep_Tool::Tolerance(vertex);
        return Standard_True;
    }

    GeomAbs_Shape Continuity(const TopoDS_Edge& edge,
                             const TopoDS_Face& face1,
                             const TopoDS_Face& face2,
                             const TopoDS_Edge&,
                             const TopoDS_Face&,
                             const TopoDS_Face&) override
    {
        return BRep_Tool::Continuity(edge, face1, face2);
    }

private:
    static double parameterOn(const Handle(Geom_Line)& line, const gp_Pnt& point)
    {
        return gp_Vec(line->Lin().Location(), point).Dot(gp_Vec(line->Lin().Direction()));
    }

    std::map<const TopoDS_TShape*, Handle(Geom_Plane)> planes;
    std::map<const TopoDS_TShape*, Handle(Geom_Line)> lines;
};

class LoftCanonicalMaker: public BRepBuilderAPI_ModifyShape
{
public:
    LoftCanonicalMaker(const TopoDS_Shape& shape, const Handle(BRepTools_Modification)& modification)
    {
        myModification = modification;
        DoModif(shape);
    }
};

}  // namespace

// The same shape with its flat faces as planes and its straight edges as lines, when the result is
// valid, has the same topology in the same order (so the names stay), and the same vertices.
// FreeCAD-CH ops#963 B: also run by PartDesign's loft after its profile conditions rebuild the sides
// (FeatureLoft.cpp, where it is declared)
PartExport void makeLoftCanonical(TopoShape& loft)
{
    const TopoDS_Shape& shape = loft.getShape();
    if (shape.IsNull()) {
        return;
    }
    Handle(LoftCanonicalModification) modification = new LoftCanonicalModification(shape);
    if (modification->isEmpty()) {
        return;
    }
    try {
        LoftCanonicalMaker maker(shape, modification);
        if (!maker.IsDone()) {
            return;
        }
        const TopoDS_Shape result = maker.Shape();
        if (result.IsNull() || !BRepCheck_Analyzer(result).IsValid()) {
            return;
        }
        for (const TopAbs_ShapeEnum kind : {TopAbs_FACE, TopAbs_EDGE, TopAbs_VERTEX}) {
            TopTools_IndexedMapOfShape before;
            TopTools_IndexedMapOfShape after;
            TopExp::MapShapes(shape, kind, before);
            TopExp::MapShapes(result, kind, after);
            if (before.Extent() != after.Extent()) {
                return;
            }
            for (int i = 1; i <= before.Extent(); ++i) {
                if (!maker.ModifiedShape(before(i)).IsSame(after(i))) {
                    return;  // another order: the names would point elsewhere
                }
            }
        }
        loft.setShape(result, false);
    }
    catch (const Standard_Failure&) {
        // The loft as OCCT made it
    }
}

TopoShape& TopoShape::makeElementLoft(
    const std::vector<TopoShape>& shapes,
    IsSolid isSolid,
    IsRuled isRuled,
    IsClosed isClosed,
    Standard_Integer maxDegree,
    const char* op,
    bool checkCompatibility
)
{
    auto checkProfiles = [](const TopoShape& sh1, const TopoShape& sh2) {
        // The same TShape is used but the locations might be different
        // even if they result into the same transformation matrix.
        // Therefore compare the matrices.
        if (sh1.getShape().IsPartner(sh2.getShape())) {
            TopLoc_Location loc1 = sh1.getShape().Location();
            TopLoc_Location loc2 = sh2.getShape().Location();
            Base::Matrix4D mat1 = TopoShape::convert(loc1.Transformation());
            Base::Matrix4D mat2 = TopoShape::convert(loc2.Transformation());
            return (mat1 != mat2);
        }

        // For different shapes compare their bounding boxes
        try {
            Bnd_Box bounds1;
            Bnd_Box bounds2;
            BRepBndLib::Add(sh1.getShape(), bounds1);
            BRepBndLib::Add(sh2.getShape(), bounds2);

            // If bounding boxes are different the shapes must be different, too
            if (!bounds1.CornerMin().IsEqual(bounds2.CornerMin(), Precision::Confusion())) {
                return true;
            }
            if (!bounds1.CornerMax().IsEqual(bounds2.CornerMax(), Precision::Confusion())) {
                return true;
            }
        }
        catch (const Standard_Failure&) {
            return false;
        }

        Base::Vector3d center1;
        Base::Vector3d center2;
        if (!sh1.getCenterOfGravity(center1)) {
            return true;
        }
        if (!sh2.getCenterOfGravity(center2)) {
            return true;
        }

        return !center1.IsEqual(center2, Precision::Confusion());
    };

    if (!op) {
        op = Part::OpCodes::Loft;
    }

    // http://opencascade.blogspot.com/2010/01/surface-modeling-part5.html
    BRepOffsetAPI_ThruSections aGenerator(isSolid == IsSolid::solid, isRuled == IsRuled::ruled);
    aGenerator.SetMaxDegree(maxDegree);

    auto profiles = prepareProfiles(shapes);
    if (shapes.size() < 2) {
        FC_THROWM(Base::CADKernelError, "Need at least two vertices, edges or wires to create loft face");
    }

    int i = 0;
    for (auto& sh : profiles) {
        if (i > 0) {
            if (!checkProfiles(sh, profiles[i - 1])) {
                FC_THROWM(Base::CADKernelError, "Segments of a loft do not have sufficient separation");
            }
        }
        const auto& shape = sh.getShape();
        if (shape.ShapeType() == TopAbs_VERTEX) {
            aGenerator.AddVertex(TopoDS::Vertex(shape));
        }
        else {
            aGenerator.AddWire(TopoDS::Wire(shape));
        }
        i++;
    }
    // close loft by duplicating initial profile as last profile.  not perfect.
    if (isClosed == IsClosed::closed) {
        /* can only close loft in certain combinations of Vertex/Wire(Edge):
            - V1-W1-W2-W3-V2  ==> V1-W1-W2-W3-V2-V1  invalid closed
            - V1-W1-W2-W3     ==> V1-W1-W2-W3-V1     valid closed
            - W1-W2-W3-V1     ==> W1-W2-W3-V1-W1     invalid closed
            - W1-W2-W3        ==> W1-W2-W3-W1        valid closed*/
        if (profiles.back().getShape().ShapeType() == TopAbs_VERTEX) {
            Base::Console().message(
                "TopoShape::makeLoft: can't close Loft with Vertex as last "
                "profile. 'Closed' ignored.\n"
            );
        }
        else {
            // repeat Add logic above for first profile
            const TopoDS_Shape& firstProfile = profiles.front().getShape();
            if (firstProfile.ShapeType() == TopAbs_VERTEX) {
                aGenerator.AddVertex(TopoDS::Vertex(firstProfile));
            }
            else if (firstProfile.ShapeType() == TopAbs_EDGE) {
                aGenerator.AddWire(BRepBuilderAPI_MakeWire(TopoDS::Edge(firstProfile)).Wire());
            }
            else if (firstProfile.ShapeType() == TopAbs_WIRE) {
                aGenerator.AddWire(TopoDS::Wire(firstProfile));
            }
        }
    }

    // FreeCAD-CH (loft connections, ops#640): off when the caller matched the wires itself
    Standard_Boolean anIsCheck = checkCompatibility ? Standard_True : Standard_False;
    aGenerator.CheckCompatibility(anIsCheck);  // use BRepFill_CompatibleWires on profiles. force
                                               // #edges, orientation, "origin" to match.

#if OCC_VERSION_HEX >= 0x070600
    aGenerator.Build(std::make_unique<Part::ProgressIndicator>()->Start());
#else
    aGenerator.Build();
#endif
    makeShapeWithElementMap(
        aGenerator.Shape(),
        MapperThruSections(aGenerator, profiles),
        shapes,
        op
    );
    makeLoftCanonical(*this);  // FreeCAD-CH (replica PS164C rb39): planes and lines, as Onshape's
    return *this;
}

TopoShape& TopoShape::makeElementPrism(const TopoShape& base, const gp_Vec& vec, const char* op)
{
    if (!op) {
        op = Part::OpCodes::Extrude;
    }
    if (base.isNull()) {
        FC_THROWM(NullShapeException, "Null shape");
    }
    BRepPrimAPI_MakePrism mkPrism(base.getShape(), vec);
    return makeElementShape(mkPrism, base, op);
}

namespace
{
// How far prismUpToBySplit() extrudes the profile: past the whole of `upTo` from any point of it
double splitLength(const TopoDS_Shape& profile, const TopoDS_Shape& upTo)
{
    Bnd_Box box;
    BRepBndLib::Add(profile, box);
    BRepBndLib::Add(upTo, box);
    if (box.IsVoid() || box.IsOpen()) {
        return -1.0;
    }
    return std::sqrt(box.SquareExtent()) + 1.0;
}

// Whether BRepFeat_MakePrism extrudes `profile` along `direction` up to `upTo`: only when each
// face of it that the extrusion can meet lies on an elementary surface. Up to a face on a
// freeform surface (a loft's B-spline side, a surface of extrusion or revolution) it gave an
// empty compound, or a solid ten times too large, and said it was done (ops#353). For an up-to
// shape of several faces, faces whose bounding boxes miss the extrusion's both ways (an up-to
// shape's unrelated faces, e.g. a whole base's) don't count: BRepFeat keeps building what it
// built before. A single face always counts: BRepFeat chooses its own sense and gets the face
// without its limits, larger than the face (PR 324 round 1 verification).
// Whether every solid of `prism` touches `face` (ops#1039, review rv540 1)
bool touchesEverySolid(const TopoDS_Shape& prism, const TopoDS_Shape& face)
{
    TopExp_Explorer solid(prism, TopAbs_SOLID);
    if (!solid.More()) {
        return false;
    }
    for (; solid.More(); solid.Next()) {
        BRepExtrema_DistShapeShape distance(solid.Current(), face);
        if (!distance.IsDone() || distance.Value() > 1e-4) {
            return false;
        }
    }
    return true;
}

bool brepFeatReaches(const TopoDS_Shape& profile, const TopoDS_Shape& upTo, const gp_Dir& direction)
{
    int faceCount = 0;
    for (TopExp_Explorer faces(upTo, TopAbs_FACE); faces.More() && faceCount < 2; faces.Next()) {
        ++faceCount;
    }
    const double length = faceCount > 1 ? splitLength(profile, upTo) : -1.0;
    Bnd_Box path;
    if (length > 0.0) {
        Bnd_Box start;
        BRepBndLib::Add(profile, start);
        path.Add(start);
        for (double sense : {1.0, -1.0}) {
            gp_Trsf shift;
            shift.SetTranslation(gp_Vec(direction) * (sense * length));
            path.Add(start.Transformed(shift));
        }
        path.Enlarge(Precision::Confusion());
    }
    for (TopExp_Explorer faces(upTo, TopAbs_FACE); faces.More(); faces.Next()) {
        if (!path.IsVoid()) {
            Bnd_Box box;
            BRepBndLib::Add(faces.Current(), box);
            if (!box.IsVoid() && path.IsOut(box)) {
                continue;
            }
        }
        switch (BRepAdaptor_Surface(TopoDS::Face(faces.Current()), Standard_False).GetType()) {
            case GeomAbs_Plane:
            case GeomAbs_Cylinder:
            case GeomAbs_Cone:
            case GeomAbs_Sphere:
            case GeomAbs_Torus:
                break;
            default:
                return false;
        }
    }
    return true;
}

// Whether `face` lies on a closed or periodic surface (a full revolution, a closed B-spline
// patch): without its limits, a prism up to it can stop at a part of the surface far from the
// face (ops#353 review M1)
bool onClosedSurface(const TopoShape& face)
{
    if (face.shapeType(true) != TopAbs_FACE) {
        return false;
    }
    const BRepAdaptor_Surface surface(TopoDS::Face(face.getShape()), Standard_False);
    return surface.IsUClosed() || surface.IsVClosed() || surface.IsUPeriodic()
        || surface.IsVPeriodic();
}

// A cylinder, a cone or a sphere, from a face on it (ops#1039): the region its surface bounds is
// convex. A line from a point outside the region meets the surface first where the outward normal
// points against the line, and from a point inside where it points along it
struct RoundSurface
{
    GeomAbs_SurfaceType type = GeomAbs_OtherSurface;
    gp_Ax1 axis;
    gp_Pnt centre;
    gp_Ax3 frame;
    double radius = 0.0;
    double slope = 0.0;  // a cone's tan(semi-angle): its radius grows by it along the axis

    // The outward normal at `point`, away from the axis or the centre (a cone: the gradient of
    // the distance to the axis less the nappe's radius at the point's height), and whether
    // `point` lies inside the region. Null at the axis, the centre or the apex
    gp_Vec outward(const gp_Pnt& point, bool& inside) const
    {
        if (type == GeomAbs_Sphere) {
            const gp_Vec away(centre, point);
            inside = away.Magnitude() < radius;
            return away.Magnitude() > Precision::Confusion() ? away.Normalized() : gp_Vec();
        }
        const gp_Vec along(axis.Direction());
        const gp_Vec from(axis.Location(), point);
        const double height = from.Dot(along);
        const gp_Vec away = from - along * height;
        const double nappe = radius + height * slope;  // the region's radius at that height
        inside = nappe > 0.0 && away.Magnitude() < nappe;
        if (away.Magnitude() <= Precision::Confusion() || nappe <= Precision::Confusion()) {
            return {};
        }
        return away.Normalized() - along * slope;
    }
};

std::optional<RoundSurface> roundSurface(const BRepAdaptor_Surface& surface)
{
    RoundSurface round;
    round.type = surface.GetType();
    switch (round.type) {
        case GeomAbs_Cylinder:
            round.axis = surface.Cylinder().Axis();
            round.frame = surface.Cylinder().Position();
            round.radius = surface.Cylinder().Radius();
            break;
        case GeomAbs_Cone:
            round.axis = surface.Cone().Axis();
            round.frame = surface.Cone().Position();
            round.radius = surface.Cone().RefRadius();
            round.slope = std::tan(surface.Cone().SemiAngle());
            break;
        case GeomAbs_Sphere:
            round.centre = surface.Sphere().Location();
            round.frame = surface.Sphere().Position();
            round.radius = surface.Sphere().Radius();
            break;
        default:
            return std::nullopt;
    }
    return round;
}

// Whether every line of `profile` along `direction` that meets `face` (one face of a cylinder, a
// cone or a sphere) meets its surface there first, so that the face as it is gives each point its
// first crossing of the surface (ops#1039). It does when the face's outward normal points against
// `direction` everywhere on it and the profile lies wholly outside the region, or along it
// everywhere and the profile lies wholly inside. False when that can't be said: then the full
// turn, fullTurnSurface(), decides, as Onshape does (orc1125c, RB34: a face on the far side of its
// cylinder stops the prism at the near side)
bool faceIsFirstCrossing(const TopoDS_Face& face, const TopoDS_Shape& profile, const gp_Dir& direction)
{
    const BRepAdaptor_Surface surface(face);
    const std::optional<RoundSurface> round = roundSurface(surface);
    if (!round) {
        return false;
    }
    // The face's side: the sign of the outward normal along `direction`, the same over the face's
    // parameter range (larger than the face: stricter). Zero is allowed where the other tested
    // points give the sign: the normal at right angles to the direction only on the face's
    // silhouette, a half turn's or a quarter-round's edge (review rv540 3). In the surface's
    // frame (X, Y, Z) the normal along `direction` is A cos(u - phi) + c on a cylinder or a cone
    // (c from the cone's slope; nothing in v) and cos(v) A cos(u - phi) + dZ sin(v) on a sphere,
    // A = |(dX, dY)|, phi its angle: its extremes over the range are at u = uMin, uMax or
    // phi + k pi, and for each such u at v = vMin, vMax or atan(dZ / (A cos(u - phi))). Those
    // points alone are tested: a sign that holds there holds over the whole range
    double uMin, uMax, vMin, vMax;
    BRepTools::UVBounds(face, uMin, uMax, vMin, vMax);
    const gp_Vec d(direction);
    const double dX = d.Dot(gp_Vec(round->frame.XDirection()));
    const double dY = d.Dot(gp_Vec(round->frame.YDirection()));
    const double dZ = d.Dot(gp_Vec(round->frame.Direction()));
    // A full turn across its axis (a sphere: whole in v too, any direction) holds every crossing
    // of its surface that a line keeping its height meets: the face as it is gives the first
    // crossing to a profile wholly outside or wholly inside, and BRepFeat keeps the names it gives
    // on integration (review rv540 3: the split named a Pad's end edges up to a full cylinder by
    // duplicate counters). Not along an oblique direction: a line can cross the surface first
    // above or below the face, then meet the face on the far side (review rv540-2 F1)
    const double wholeTurn = 2 * std::numbers::pi;
    if (uMax - uMin >= wholeTurn - Precision::Angular()
        && (round->type == GeomAbs_Sphere ? vMax - vMin >= std::numbers::pi - Precision::Angular()
                                          : std::abs(dZ) <= Precision::Angular())) {
        int region = 0;
        for (TopExp_Explorer vertex(profile, TopAbs_VERTEX); vertex.More(); vertex.Next()) {
            bool inside = false;
            round->outward(BRep_Tool::Pnt(TopoDS::Vertex(vertex.Current())), inside);
            const int here = inside ? 1 : -1;
            if (region != 0 && here != region) {
                return false;
            }
            region = here;
        }
        return region != 0;
    }
    const double across = std::hypot(dX, dY);
    std::vector<double> us {uMin, uMax};
    if (across > Precision::Angular()) {
        const double phi = std::atan2(dY, dX);
        const double turn = std::numbers::pi;
        for (double u = phi + turn * std::floor((uMin - phi) / turn); u <= uMax; u += turn) {
            if (u > uMin && u < uMax) {
                us.push_back(u);
            }
        }
    }
    int side = 0;
    for (double u : us) {
        std::vector<double> vs {vMin, vMax};
        if (round->type == GeomAbs_Sphere) {
            const double a = across * std::cos(u - std::atan2(dY, dX));
            if (std::abs(a) > Precision::Angular()) {
                const double v = std::atan(dZ / a);
                if (v > vMin && v < vMax) {
                    vs.push_back(v);
                }
            }
        }
        for (double v : vs) {
            bool inside = false;
            const gp_Vec normal = round->outward(surface.Value(u, v), inside);
            if (normal.Magnitude() <= Precision::Confusion()) {
                return false;
            }
            const double along = normal.Normalized().Dot(d);
            const int sign = along > Precision::Angular() ? 1
                : along < -Precision::Angular()           ? -1
                                                          : 0;
            if (sign == 0) {
                continue;
            }
            if (side != 0 && sign != side) {
                return false;
            }
            side = sign;
        }
    }
    if (side == 0) {
        return false;
    }
    // Every region of the profile on that side (review pr1039-r1 T1), tested at its vertices only.
    // A region can cross the surface with every vertex on one side (a square whose middle enters a
    // sphere, a circle's one vertex: review rv540 4); then BRepFeat decides, as on integration
    TopExp_Explorer vertex(profile, TopAbs_VERTEX);
    if (!vertex.More()) {
        return false;
    }
    for (; vertex.More(); vertex.Next()) {
        bool inside = false;
        round->outward(BRep_Tool::Pnt(TopoDS::Vertex(vertex.Current())), inside);
        if (inside != (side > 0)) {
            return false;
        }
    }
    return true;
}

// For a prism up to one face of a cylinder, a cone or a sphere (ops#1039): the face's surface
// without its limits as a finite face, the whole turn, long enough along the axis for every line
// of the profile's sweep that meets the surface (a cone: its nappe on the face's side of the
// apex), so that the split gives each point its first crossing of the surface, as Onshape does
// (orc1125c, RB34: the full turn, unbounded along the axis, the first crossing, whichever side of
// the surface the face is on). A null face for another surface, or when the profile touches the
// surface (no first crossing to speak of)
TopoDS_Face fullTurnSurface(const TopoDS_Face& face, const TopoDS_Shape& profile, const gp_Dir& direction)
{
    const BRepAdaptor_Surface surface(face);
    const std::optional<RoundSurface> round = roundSurface(surface);
    if (!round) {
        return {};
    }
    const GeomAbs_SurfaceType type = round->type;
    const gp_Ax1& axis = round->axis;
    const double radius = round->radius;
    const double slope = round->slope;
    // The surface without its limits, finite: the axis's span of the profile's box swept along
    // `direction` far enough that a line reaching the surface at all reaches it within it. A line
    // that meets the surface only past that span finds no surface: it goes on to the split's far
    // end, and the split refuses it
    Bnd_Box around;
    BRepBndLib::Add(profile, around);
    BRepBndLib::Add(face, around);
    if (around.IsVoid() || around.IsOpen()) {
        return {};
    }
    const double reach = 4.0 * std::sqrt(around.SquareExtent()) + 1.0;
    BRepBuilderAPI_MakeFace whole;
    if (type == GeomAbs_Sphere) {
        whole.Init(
            new Geom_SphericalSurface(surface.Sphere()),
            Standard_True,
            Precision::Confusion()
        );
    }
    else {
        Bnd_Box swept(around);
        gp_Trsf shift;
        shift.SetTranslation(gp_Vec(direction) * reach);
        Bnd_Box start;
        BRepBndLib::Add(profile, start);
        swept.Add(start.Transformed(shift));
        double xMin, yMin, zMin, xMax, yMax, zMax;
        swept.Get(xMin, yMin, zMin, xMax, yMax, zMax);
        const gp_Vec along(axis.Direction());
        double lower = std::numeric_limits<double>::max();
        double upper = -std::numeric_limits<double>::max();
        for (double x : {xMin, xMax}) {
            for (double y : {yMin, yMax}) {
                for (double z : {zMin, zMax}) {
                    const double height = gp_Vec(axis.Location(), gp_Pnt(x, y, z)).Dot(along);
                    lower = std::min(lower, height);
                    upper = std::max(upper, height);
                }
            }
        }
        lower -= 1.0;
        upper += 1.0;
        if (type == GeomAbs_Cylinder) {
            whole.Init(
                new Geom_CylindricalSurface(surface.Cylinder()),
                0.0,
                2.0 * std::numbers::pi,
                lower,
                upper,
                Precision::Confusion()
            );
        }
        else {
            // Heights to the cone's parameter along its generatrix, kept on the face's nappe:
            // the region's radius at the face's height is positive (its outward normals exist)
            const gp_Cone& cone = surface.Cone();
            const double cosine = std::cos(cone.SemiAngle());
            if (std::abs(slope) > Precision::Angular()) {
                const double apex = -radius / slope;
                if (slope > 0.0) {
                    lower = std::max(lower, apex);
                }
                else {
                    upper = std::min(upper, apex);
                }
            }
            if (upper - lower <= Precision::Confusion()) {
                return {};
            }
            whole.Init(
                new Geom_ConicalSurface(cone),
                0.0,
                2.0 * std::numbers::pi,
                lower / cosine,
                upper / cosine,
                Precision::Confusion()
            );
        }
    }
    if (!whole.IsDone()) {
        return {};
    }
    const TopoDS_Face result = whole.Face();
    // The profile touching the surface nowhere
    BRepExtrema_DistShapeShape distance(profile, result);
    if (!distance.IsDone() || distance.Value() <= Precision::Confusion()) {
        return {};
    }
    return result;
}

// How far `shape` reaches both ways along `direction` (its lowest and highest coordinates along
// it), or nothing for an infinite shape
std::optional<std::pair<double, double>> extentAlong(
    const TopoDS_Shape& shape,
    const gp_Dir& direction,
    bool tolerances
)
{
    gp_Trsf toFrame;
    toFrame.SetTransformation(gp_Ax3(gp::Origin(), direction));
    Bnd_Box box;
    BRepBndLib::AddOptimal(shape.Moved(TopLoc_Location(toFrame)), box, Standard_False, tolerances);
    if (box.IsVoid() || box.IsOpen()) {
        return std::nullopt;
    }
    double xMin, yMin, zMin, xMax, yMax, zMax;
    box.Get(xMin, yMin, zMin, xMax, yMax, zMax);
    return std::make_pair(zMin, zMax);
}

// Whether a prism of `profile` along `direction` up to the finite `upTo` reaches past both: its
// far end lies on `upTo`, so it can't. BRepFeat_MakePrism up to a shell that stops only part of
// the profile (UpToShape of a whole base with the profile overhanging it) extruded all of the
// profile far past the shell, and said it was done (ops#356). BRepFeat chooses its own sense, so
// past both backwards counts too (PR 326 review)
bool reachesPast(
    const TopoDS_Shape& prism,
    const TopoDS_Shape& profile,
    const TopoDS_Shape& upTo,
    const gp_Dir& direction
)
{
    const auto limit = extentAlong(upTo, direction, true);
    const auto start = extentAlong(profile, direction, true);
    const auto reach = extentAlong(prism, direction, false);
    if (!limit || !start || !reach) {
        return false;
    }
    return reach->second > std::max(limit->second, start->second) + Precision::Confusion()
        || reach->first < std::min(limit->first, start->first) - Precision::Confusion();
}

// Whether, somewhere on `piece` (a face of a solid, oriented as in it), the solid's outward normal
// points against `direction`, by more than a lean at modelling precision (below). Sampled: a grid
// over the piece's parameter range with a few points in each knot span of its surface each way
// (16 at least, 256 at most), those inside it; points just inside its edges, at fractions of the
// grid's step from each edge's curve on the surface, a few in each knot span of that curve (32 at
// least, more for an edge across many of the surface's spans, 1024 at most); and one point inside
// it. A fold narrower than a span's step away from the edges can be missed, and so can a band
// along a rim shorter than the gap between two of its edge's samples. Evenly spread, a band near
// a rim under 3 % of the range was (PR 324 round 2 verification); on the grid alone, a band along
// a rim narrower than half a step was (ops#357: a ball's band above its equator, under the plate
// it hangs from); with 32 samples per edge, a band along 2 % of its edge was (PR 331 round 1: a
// bump in the plate over the equator). Throws when no point inside the piece is found.
bool facesAgainst(const TopoDS_Face& piece, const gp_Dir& direction)
{
    const BRepAdaptor_Surface surface(piece);
    const gp_Vec along(direction);
    // A lean that moves the piece sideways by less than Precision::Confusion() over its extent
    // along the direction isn't a fold at modelling precision: a wall lofted from a circle to a
    // B-spline interpolation of it leans 1e-8 rad, and was refused (ops#357). A piece without
    // that extent (across the direction) keeps the strict bound. Measured at the first sample
    // that faces against the direction: most pieces have none
    std::optional<double> extent;
    auto against = [&](double u, double v) {
        gp_Pnt point;
        gp_Vec alongU;
        gp_Vec alongV;
        surface.D1(u, v, point, alongU, alongV);
        gp_Vec outward = alongU.Crossed(alongV);
        if (piece.Orientation() == TopAbs_REVERSED) {
            outward.Reverse();
        }
        const double size = outward.Magnitude();
        if (size <= gp::Resolution()) {
            return false;
        }
        const double cosine = -outward.Dot(along) / size;
        if (cosine <= 1e-9) {
            return false;
        }
        if (!extent) {
            const auto reach = extentAlong(piece, direction, false);
            extent = reach ? reach->second - reach->first : 0.0;
        }
        const double sine = std::sqrt(std::max(0.0, 1.0 - cosine * cosine));
        return *extent <= Precision::Confusion()
            || *extent * cosine > Precision::Confusion() * sine;
    };
    // One classifier for the piece, built at the first point to classify: built per point, a
    // piece facing against the direction mostly outside its trimming cost up to 65,536 of them on
    // a dense B-spline (ops#357). Near the boundary it classifies exactly
    std::unique_ptr<BRepTopAdaptor_FClass2d> classifier;
    auto inside = [&](double u, double v) {
        if (!classifier) {
            classifier = std::make_unique<BRepTopAdaptor_FClass2d>(piece, Precision::PConfusion());
        }
        return classifier->Perform(gp_Pnt2d(u, v)) == TopAbs_IN;
    };
    // The parameters to sample over the range of `bounds`, the bounds of knot spans (one span
    // for a curve or surface without knots): a few in each span, `least` at least and `most` at
    // most (evenly over the range when the spans are more than `most`)
    auto spread = [](const TColStd_Array1OfReal& bounds, int least, int most) {
        constexpr int perSpan = 4;
        int spans = bounds.Length() - 1;
        int each = std::max(perSpan, (least + spans - 1) / spans);
        double low = bounds.First();
        double high = bounds.Last();
        if (spans * each > most) {
            each = most / spans;
            if (each == 0) {
                spans = 1;
                each = most;
            }
        }
        std::vector<double> values;
        for (int s = 0; s < spans; ++s) {
            const double from = spans == 1 ? low : bounds(bounds.Lower() + s);
            const double to = spans == 1 ? high : bounds(bounds.Lower() + s + 1);
            for (int i = 0; i < each; ++i) {
                values.push_back(from + (i + 0.5) / each * (to - from));
            }
        }
        return values;
    };
    TColStd_Array1OfReal uBounds(1, surface.NbUIntervals(GeomAbs_CN) + 1);
    surface.UIntervals(uBounds, GeomAbs_CN);
    TColStd_Array1OfReal vBounds(1, surface.NbVIntervals(GeomAbs_CN) + 1);
    surface.VIntervals(vBounds, GeomAbs_CN);
    const std::vector<double> us = spread(uBounds, 16, 256);
    const std::vector<double> vs = spread(vBounds, 16, 256);
    // The normal first: classifying each point costs more
    for (double u : us) {
        for (double v : vs) {
            if (against(u, v) && inside(u, v)) {
                return true;
            }
        }
    }
    // Along the edges, on both sides of each (the classifier keeps the inside), across the edge's
    // curve measured in the grid's steps: a band along a rim lies between the rim and the grid's
    // first row there
    const double uStep = (uBounds.Last() - uBounds.First()) / static_cast<double>(us.size());
    const double vStep = (vBounds.Last() - vBounds.First()) / static_cast<double>(vs.size());
    // How many of the surface's knot spans one way lie across low..high
    auto spansAcross = [](const TColStd_Array1OfReal& bounds, double low, double high) {
        int spans = 1;
        for (int i = bounds.Lower() + 1; i < bounds.Upper(); ++i) {
            if (bounds(i) > low && bounds(i) < high) {
                ++spans;
            }
        }
        return spans;
    };
    for (TopExp_Explorer edges(piece, TopAbs_EDGE); edges.More(); edges.Next()) {
        const TopoDS_Edge& edge = TopoDS::Edge(edges.Current());
        double first = 0.0;
        double last = 0.0;
        const Handle(Geom2d_Curve) curve = BRep_Tool::CurveOnSurface(edge, piece, first, last);
        if (BRep_Tool::Degenerated(edge) || curve.IsNull()) {
            continue;
        }
        // In each knot span of the edge's curve: an intersection's curve has its knots where it
        // bends, 62 to 72 of them where a bump in the plate meets the ball (PR 331 round 1). And
        // a few in each of the surface's spans that the curve's box lies across
        const Geom2dAdaptor_Curve adaptor(curve, first, last);
        TColStd_Array1OfReal tBounds(1, adaptor.NbIntervals(GeomAbs_CN) + 1);
        adaptor.Intervals(tBounds, GeomAbs_CN);
        int least = 32;
        Bnd_Box2d box;
        BndLib_Add2dCurve::Add(adaptor, 0.0, box);
        if (!box.IsVoid()) {
            double uLow = 0.0;
            double vLow = 0.0;
            double uHigh = 0.0;
            double vHigh = 0.0;
            box.Get(uLow, vLow, uHigh, vHigh);
            least = std::max(
                least,
                4 * (spansAcross(uBounds, uLow, uHigh) + spansAcross(vBounds, vLow, vHigh))
            );
        }
        for (double t : spread(tBounds, least, 1024)) {
            gp_Pnt2d at;
            gp_Vec2d tangent;
            curve->D1(t, at, tangent);
            gp_Vec2d across(-tangent.Y() / vStep, tangent.X() / uStep);
            const double size = across.Magnitude();
            if (size <= gp::Resolution()) {
                continue;
            }
            across /= size;
            for (double fraction : {1.0 / 8, 1.0 / 64, 1.0 / 512}) {
                for (double side : {1.0, -1.0}) {
                    const double u = at.X() + side * fraction * across.X() * uStep;
                    const double v = at.Y() + side * fraction * across.Y() * vStep;
                    if (against(u, v) && inside(u, v)) {
                        return true;
                    }
                }
            }
        }
    }
    gp_Pnt point;
    gp_Pnt2d uv;
    Handle(IntTools_Context) context = new IntTools_Context;
    if (BOPTools_AlgoTools3D::PointInFace(piece, point, uv, context) == 0) {
        return against(uv.X(), uv.Y());
    }
    for (double u : us) {
        for (double v : vs) {
            if (inside(u, v)) {
                return false;
            }
        }
    }
    throw Base::CADKernelError(QT_TRANSLATE_NOOP("Exception", "Could not extrude up to the face"));
}

// Whether BRepFeat_MakePrism's `prism` of `profile` along `direction` holds what lies behind the
// first contact: a face of one of its solids, other than one on the profile, whose outward normal
// points against the way the prism goes (facesAgainst()). Lines along it leave the prism and come
// back into it there. Up to a whole base of planes and a ball through the plate, BRepFeat filled
// the shadow of the ball's band above its equator, under the plate, and said it was done
// (ops#361); the split refuses the same geometry. BRepFeat chooses its own sense, so the way the
// prism goes is the way it reaches past the profile
bool fillsBehind(const TopoDS_Shape& prism, const TopoDS_Shape& profile, const gp_Dir& direction)
{
    const auto start = extentAlong(profile, direction, true);
    const auto reach = extentAlong(prism, direction, false);
    if (!start || !reach) {
        return false;
    }
    gp_Dir way(direction);
    if (reach->second <= start->second + Precision::Confusion()) {
        if (reach->first >= start->first - Precision::Confusion()) {
            return false;
        }
        way.Reverse();
    }
    // Whether a point inside `face` lies on the profile: the prism's start, which faces against
    // the way it goes
    auto onProfile = [&profile](const TopoDS_Face& face) {
        gp_Pnt point;
        gp_Pnt2d uv;
        Handle(IntTools_Context) context = new IntTools_Context;
        if (BOPTools_AlgoTools3D::PointInFace(face, point, uv, context) != 0) {
            return false;
        }
        BRepExtrema_DistShapeShape distance(BRepBuilderAPI_MakeVertex(point).Vertex(), profile);
        return distance.IsDone()
            && distance.Value() <= std::max(BRep_Tool::MaxTolerance(face, TopAbs_EDGE),
                                            Precision::Confusion());
    };
    for (TopExp_Explorer solids(prism, TopAbs_SOLID); solids.More(); solids.Next()) {
        for (TopExp_Explorer faces(solids.Current(), TopAbs_FACE); faces.More(); faces.Next()) {
            const TopoDS_Face& face = TopoDS::Face(faces.Current());
            try {
                if (facesAgainst(face, way) && !onProfile(face)) {
                    return true;
                }
            }
            catch (const Base::Exception&) {
                // No point inside the face to sample: nothing to say about it
            }
            catch (const Standard_Failure&) {
                // OCCT failed sampling the face or measuring its distance to the profile, so it
                // may be the face that fills behind. Can't tell: let the split decide, which
                // builds the first contact or refuses it, saying why (ops#450)
                return true;
            }
        }
    }
    return false;
}

// The prism of `profile` along `direction` up to `upTo` (a face or a shell), built without
// BRepFeat (ops#353), as a Revolution's sweep up to a face is (FeatureRevolved.cpp's
// sweepUpToFace(), ops#293): the profile extruded past `upTo`, split by it, and the pieces that
// start at the profile. Each point of the profile goes as far as the first crossing. Named into
// `named` from the extrusion, which is named from the profile, and from `upTo`. Throws when a
// piece that starts at the profile reaches the extrusion's far end (`upTo` doesn't stop all of
// the profile), or holds a piece of `upTo` inside it or one facing against the direction on its
// boundary (where the profile first meets `upTo` jumps within the profile).
TopoShape prismUpToBySplit(
    TopoShape named,
    const TopoShape& profile,
    const TopoShape& upTo,
    const gp_Dir& direction,
    const char* op
)
{
    auto fail = []() {
        return Base::CADKernelError(
            QT_TRANSLATE_NOOP("Exception", "Could not extrude up to the face")
        );
    };
    const TopoShape blank(named);
    const double length = splitLength(profile.getShape(), upTo.getShape());
    if (length <= 0.0) {
        throw fail();
    }
    BRepPrimAPI_MakePrism extrusion(profile.getShape(), gp_Vec(direction) * length);
    if (!extrusion.IsDone()) {
        throw fail();
    }
    TopoShape sweep(blank);
    sweep.makeElementShape(extrusion, profile, op);
    BRepAlgoAPI_Splitter splitter;
    TopTools_ListOfShape arguments;
    arguments.Append(sweep.getShape());
    TopTools_ListOfShape tools;
    tools.Append(upTo.getShape());
    splitter.SetArguments(arguments);
    splitter.SetTools(tools);
    splitter.SetNonDestructive(Standard_True);
    splitter.Build();
    if (!splitter.IsDone()) {
        throw fail();
    }
    // The pieces of the start and end caps
    auto piecesOf = [&splitter](const TopoDS_Shape& shape) {
        return UpToSplitMapper::piecesOf(splitter, shape);
    };
    const TopTools_IndexedMapOfShape start = piecesOf(extrusion.FirstShape());
    const TopTools_IndexedMapOfShape end = piecesOf(extrusion.LastShape());
    const TopTools_IndexedMapOfShape upToPieces = piecesOf(upTo.getShape());
    // The refusals are RuntimeErrors: they name what is wrong, and FeatureExtrude passes them on
    std::vector<TopoDS_Shape> kept;
    for (TopExp_Explorer solids(splitter.Shape(), TopAbs_SOLID); solids.More(); solids.Next()) {
        bool atStart = false;
        bool atEnd = false;
        bool inside = false;
        for (TopExp_Explorer faces(solids.Current(), TopAbs_FACE); faces.More(); faces.Next()) {
            atStart = atStart || start.Contains(faces.Current());
            atEnd = atEnd || end.Contains(faces.Current());
            inside = inside || faces.Current().Orientation() == TopAbs_INTERNAL
                || faces.Current().Orientation() == TopAbs_EXTERNAL;
        }
        if (atStart && atEnd) {
            throw Base::RuntimeError(QT_TRANSLATE_NOOP(
                "Exception",
                "Could not extrude up to the face: part of the profile doesn't meet it"
            ));
        }
        // A piece of `upTo` that doesn't divide the extrusion, because an edge of it lies inside
        // (a free edge, a hole's), stays in the solid as an internal face: the profile beside
        // it goes on to whatever stops the solid further on, through its first contact (ops#353
        // review H1; the Revolution refuses the same, certifyFirstContact() check (i)). Points
        // on such an edge classify ON the solid, not IN, so the face is what is checked.
        if (atStart && inside) {
            throw Base::RuntimeError(QT_TRANSLATE_NOOP(
                "Exception",
                "Could not extrude up to the face: the face's edge lies in the profile's way, so "
                "where the profile first meets the face jumps within the profile"
            ));
        }
        if (!atStart) {
            continue;
        }
        // A piece of `upTo` on the solid's boundary whose outward normal points against the
        // direction: lines along it leave the solid at the first contact and come back into it
        // there, through a closed obstacle's far side or an undercut, and the solid fills what
        // lies behind (PR 324 round 1 verification; the Revolution's certifyFirstContact()
        // checks (ii) and (iii)). With no such piece, a line enters the solid only through the
        // profile, so the solid is what first contact gives. A piece of the start cap is left
        // out: where the profile lies on a face of `upTo` (a sketch on the base, up to the base)
        // the splitter makes the two one face, whose outward normal is against the direction
        // (PR 324 round 2 verification)
        for (TopExp_Explorer faces(solids.Current(), TopAbs_FACE); faces.More(); faces.Next()) {
            if (upToPieces.Contains(faces.Current()) && !start.Contains(faces.Current())
                && facesAgainst(TopoDS::Face(faces.Current()), direction)) {
                throw Base::RuntimeError(QT_TRANSLATE_NOOP(
                    "Exception",
                    "Could not extrude up to the face: the profile meets the face from behind, so "
                    "where the profile first meets the face jumps within the profile"
                ));
            }
        }
        kept.push_back(solids.Current());
    }
    if (kept.empty()) {
        throw fail();
    }
    const TopoDS_Shape result = UpToSplitMapper::keptShape(kept);
    auto firstShape = [&extrusion](const TopoDS_Shape& element) {
        return extrusion.FirstShape(element);
    };
    // Each far cap is the projection of its profile face, as BRepFeat names the top (ops#360)
    const UpToSplitMapper
        mapper(splitter, extrusion, firstShape, profile.getShape(), result, upTo.getShape(), direction);
    named.makeShapeWithElementMap(result, mapper, {sweep, upTo}, op);
    return named;
}

// FreeCAD-CH (ops#640, FSLC #49): how far `profile` goes along `direction` to reach `upTo` when
// that is a face on a plane parallel to the profile's own plane, ahead of it: the prism up to
// such a face is the blind prism of this length, whatever the face's limits (a profile larger
// than the face goes up to its plane, as BRepFeat makes it once the limits are removed). Nothing
// when `upTo` is no single planar face, the profile has no faces or one that is not flat, not
// parallel to the plane or at another height, the direction runs along the plane, or the plane
// lies at or behind the profile: those stay with BRepFeat, as before.
std::optional<double> flatUpToLength(
    const TopoShape& profile,
    const TopoShape& upTo,
    const gp_Dir& direction
)
{
    if (upTo.isNull() || upTo.shapeType(true) != TopAbs_FACE || !profile.hasSubShape(TopAbs_FACE)) {
        return std::nullopt;
    }
    const BRepAdaptor_Surface target(TopoDS::Face(upTo.getShape()));
    if (target.GetType() != GeomAbs_Plane) {
        return std::nullopt;
    }
    const gp_Pln plane = target.Plane();
    const gp_Dir normal = plane.Axis().Direction();
    const double cosine = gp_Vec(direction).Dot(gp_Vec(normal));
    if (std::fabs(cosine) < 1e-3) {
        return std::nullopt;
    }
    constexpr double parallel = 1e-10;
    std::optional<double> length;
    for (TopExp_Explorer faces(profile.getShape(), TopAbs_FACE); faces.More(); faces.Next()) {
        const BRepAdaptor_Surface surface(TopoDS::Face(faces.Current()));
        if (surface.GetType() != GeomAbs_Plane) {
            return std::nullopt;
        }
        const gp_Pln own = surface.Plane();
        if (!own.Axis().Direction().IsParallel(normal, parallel)) {
            return std::nullopt;
        }
        const double reach = gp_Vec(own.Location(), plane.Location()).Dot(gp_Vec(normal)) / cosine;
        if (reach <= Precision::Confusion()
            || (length && std::fabs(reach - *length) > Precision::Confusion())) {
            return std::nullopt;
        }
        if (!length) {
            length = reach;
        }
    }
    return length;
}

// The prisms of a profile's faces as one shape, for makeElementPrismUntil()'s closed form: the
// fuse of `pieces`, made without a boolean for every piece whose bounding box is apart from all
// the others' (FSLC #49: 229 slots apart from each other spent 20 s in one fuse that changed
// nothing). Pieces whose boxes touch are fused group by group, as the one fuse joined them.
TopoShape joinPrisms(const TopoShape& blank, const std::vector<TopoShape>& pieces, const char* op)
{
    const std::size_t count = pieces.size();
    std::vector<Bnd_Box> boxes(count);
    for (std::size_t i = 0; i < count; ++i) {
        BRepBndLib::Add(pieces[i].getShape(), boxes[i], Standard_False);
        boxes[i].Enlarge(Precision::Confusion());
    }
    // groups of pieces whose boxes meet, directly or through others
    std::vector<std::size_t> group(count);
    std::iota(group.begin(), group.end(), std::size_t(0));
    auto root = [&group](std::size_t i) {
        while (group[i] != i) {
            group[i] = group[group[i]];
            i = group[i];
        }
        return i;
    };
    bool anyMeet = false;
    for (std::size_t i = 0; i < count; ++i) {
        for (std::size_t j = i + 1; j < count; ++j) {
            if (boxes[i].IsVoid() || boxes[j].IsVoid() || !boxes[i].IsOut(boxes[j])) {
                // the later piece joins the earlier one's group: a group's root is its first piece
                const std::size_t a = root(i);
                const std::size_t b = root(j);
                if (a != b) {
                    group[std::max(a, b)] = std::min(a, b);
                }
                anyMeet = true;
            }
        }
    }
    std::vector<TopoShape> parts;
    if (!anyMeet) {
        parts = pieces;
    }
    else {
        // in the order of each group's first piece
        std::vector<std::vector<TopoShape>> groups(count);
        for (std::size_t i = 0; i < count; ++i) {
            groups[root(i)].push_back(pieces[i]);
        }
        for (const auto& members : groups) {
            if (members.size() == 1) {
                parts.push_back(members.front());
            }
            else if (members.size() > 1) {
                TopoShape fused(blank);
                fused.makeElementFuse(members, op);
                // flat, as the one fuse's result was: its solids, not a compound in the compound
                if (fused.shapeType(true) == TopAbs_COMPOUND) {
                    for (const auto& solid : fused.getSubTopoShapes(TopAbs_SOLID)) {
                        parts.push_back(solid);
                    }
                }
                else {
                    parts.push_back(fused);
                }
            }
        }
    }
    if (parts.size() == 1) {
        return parts.front();
    }
    TopoShape joined(blank);
    joined.makeElementCompound(parts);
    return joined;
}

// What of `prism`'s solids bounds none of them (ops#1266): faces oriented INTERNAL or EXTERNAL, a
// shell made only of them whole. BRepFeat_MakePrism on the retry's base of its own (the up-to face
// swept one unit along the direction) left two open shells of internal faces in the solid of a
// pocket up to first; the cut kept their pieces inside the part, faces Onshape doesn't have. The
// faces that bound the solid are untouched, so their names stay
std::vector<TopoShape> facesBoundingNothing(const TopoShape& prism)
{
    auto boundsNothing = [](const TopoDS_Shape& face) {
        return face.Orientation() == TopAbs_INTERNAL || face.Orientation() == TopAbs_EXTERNAL;
    };
    std::vector<TopoShape> found;
    for (TopExp_Explorer solid(prism.getShape(), TopAbs_SOLID); solid.More(); solid.Next()) {
        for (TopoDS_Iterator it(solid.Current()); it.More(); it.Next()) {
            const TopoDS_Shape& shell = it.Value();
            if (shell.ShapeType() != TopAbs_SHELL) {
                continue;
            }
            std::vector<TopoDS_Shape> inner;
            int faces = 0;
            for (TopExp_Explorer face(shell, TopAbs_FACE); face.More(); face.Next()) {
                ++faces;
                if (boundsNothing(face.Current())) {
                    inner.push_back(face.Current());
                }
            }
            if (inner.empty()) {
                continue;
            }
            if (static_cast<int>(inner.size()) == faces) {
                found.emplace_back(shell);
                continue;
            }
            for (const TopoDS_Shape& face : inner) {
                found.emplace_back(face);
            }
        }
    }
    return found;
}
}  // namespace

namespace
{
thread_local bool prismUntilPicked = false;
}

PrismUntilPick::PrismUntilPick(bool picked)
    : previous(prismUntilPicked)
{
    prismUntilPicked = picked;
}

PrismUntilPick::~PrismUntilPick()
{
    prismUntilPicked = previous;
}

bool PrismUntilPick::current()
{
    return prismUntilPicked;
}

TopoShape& TopoShape::makeElementPrismUntil(
    const TopoShape& baseShape,
    const TopoShape& profileShape,
    const TopoShape& supportShape,
    const TopoShape& upToShape,
    const gp_Dir& direction,
    PrismMode Mode,
    Standard_Boolean checkLimits,
    const char* op
)
{
    const App::HistoryAlgorithm& historyAlgorithm = getHistoryAlgorithm();

    // BRepFeat raises in place the tolerances of what the prism meets: the up-to face's edges and
    // vertices, and the base's, often the base feature's stored shape (1e-7 -> 5e-6 with the
    // profile's top 1e-6 under the face's edge). It runs on copies of its inputs (ops#347)
    const std::vector<TopoShape> inputs =
        FilletFallback::makerInputs({baseShape, profileShape, supportShape, upToShape});
    const TopoShape& _base = inputs[0];
    const TopoShape& profile = inputs[1];
    const TopoShape& supportFace = inputs[2];
    const TopoShape& __uptoface = inputs[3];

    if (!op) {
        if (historyAlgorithm == App::HistoryAlgorithm::V1) {
            op = Part::OpCodes::Prism;
        }
        else if (historyAlgorithm == App::HistoryAlgorithm::V2) {
            op = Part::OpCodes::Extrude;
        }
    }

    // The caller's word, before the concave test below overrides it: false keeps the face as it is
    // (the full turn below never runs)
    const bool mayExtend = checkLimits;
    // Up to a picked face only (PrismUntilPick): up to first or last the face is the part's, and
    // the first-crossing rule below would move the end to a part of the surface that isn't there
    // (review rv540 1: a pocket up to last along a tab with a full-round end stopped about 2 r
    // short of it)
    const bool picked = PrismUntilPick::current();

    // FreeCAD-CH (ops#640, FSLC #49): up to a plane parallel to the profile, each face's prism is
    // the blind one of the plane's distance, made directly: no BRepFeat pass against the base per
    // face, none of the checks of what BRepFeat built (a blind prism neither passes the plane nor
    // fills behind the profile), and no boolean between prisms that are apart. The names are the
    // same mapper's (MapperPrism reads the result's shape alone). V2 only, and only where the
    // face's limits may be removed (`checkLimits`): with its limits kept, BRepFeat decides
    const std::optional<double> flatLength =
        checkLimits && historyAlgorithm == App::HistoryAlgorithm::V2
            ? flatUpToLength(profile, __uptoface, direction)
            : std::nullopt;

    // don't remove limits of concave face. The default centre of a long curved B-spline profile is
    // millimetres off, enough to take the wrong side of a curved face (ops#428)
    // Up to one curved face that the line from the profile's centre along the direction misses
    // (ops#1039): BRepFeat isn't asked (on fork-1.0.8 the concave test raised there, an empty
    // message). Its retries could end the prism off the face, its base's side a unit short of it
    // (review pr1039-r3: the centre line through a window of the face, the face behind), with no
    // check catching it. The full turn makes the prism, or it fails, saying so. So too up to a
    // face of a cylinder, a cone or a sphere that isn't where each line of the profile first
    // meets its surface (faceIsFirstCrossing(): a face on the far side, a profile on both sides
    // of the surface): Onshape stops each point at its first crossing of the surface extended
    // around (orc1125c, RB34), and BRepFeat would stop it at the face
    bool centreMisses = false;
    bool notFirst = false;
    if (__uptoface.shapeType(true) == TopAbs_FACE) {
        gp_Pnt pCog;
        MassProperties::centreOfMass(profile.getShape(), pCog);
        const TopoDS_Face& face = TopoDS::Face(__uptoface.getShape());
        if (BRepAdaptor_Surface(face).GetType() != GeomAbs_Plane) {
            BRepIntCurveSurface_Inter section;
            section.Init(face, gp_Lin(pCog, direction), Precision::Confusion());
            centreMisses = !section.More();
            if (mayExtend && picked && profile.hasSubShape(TopAbs_FACE)
                && roundSurface(BRepAdaptor_Surface(face))) {
                notFirst = !faceIsFirstCrossing(face, profile.getShape(), direction);
            }
        }
        if (checkLimits) {
            checkLimits = !Part::Tools::isConcave(face, pCog, direction);
        }
    }

    TopoShape _uptoface(__uptoface);
    if (checkLimits && _uptoface.shapeType(true) == TopAbs_FACE
        && !BRep_Tool::NaturalRestriction(TopoDS::Face(_uptoface.getShape()))) {
        // When using the face with BRepFeat_MakePrism::Perform(const TopoDS_Shape& Until)
        // then the algorithm expects that the 'NaturalRestriction' flag is set in order
        // to work as expected.
        BRep_Builder builder;
        _uptoface = _uptoface.makeElementCopy();
        builder.NaturalRestriction(TopoDS::Face(_uptoface.getShape()), Standard_True);
    }

    TopoShape uptoface(_uptoface);
    TopoShape base(_base);

    if (base.isNull()) {
        Mode = PrismMode::None;
        base = profile;
    }

    // Check whether the face has limits or not. Unlimited faces have no wire
    // Note: Datum planes are always unlimited
    if (checkLimits && uptoface.shapeType(true) == TopAbs_FACE && uptoface.hasSubShape(TopAbs_WIRE)) {
        TopoDS_Face face = TopoDS::Face(uptoface.getShape());
        bool remove_limits = false;
        // Remove the limits of the upToFace so that the extrusion works even if profile is larger
        // than the upToFace
        for (auto& sketchface : profile.getSubTopoShapes(TopAbs_FACE)) {
            // Get outermost wire of sketch face
            TopoShape outerWire = sketchface.splitWires();
            BRepProj_Projection proj(TopoDS::Wire(outerWire.getShape()), face, direction);
            if (!proj.More() || !proj.Current().Closed()) {
                remove_limits = true;
                break;
            }
        }

        // It must also be checked that all projected inner wires of the upToFace
        // lie outside the sketch shape. If this is not the case then the sketch
        // shape is not completely covered by the upToFace. See #0003141
        if (!remove_limits) {
            std::vector<TopoShape> wires;
            uptoface.splitWires(&wires);
            for (auto& w : wires) {
                BRepProj_Projection proj(TopoDS::Wire(w.getShape()), profile.getShape(), -direction);
                if (proj.More()) {
                    remove_limits = true;
                    break;
                }
            }
        }

        if (remove_limits) {
            // Note: Using an unlimited face every time gives unnecessary failures for concave
            // faces
            TopLoc_Location loc = face.Location();
            BRepAdaptor_Surface adapt(face, Standard_False);
            // use the placement of the adapter, not of the upToFace
            loc = TopLoc_Location(adapt.Trsf());
            BRepBuilderAPI_MakeFace mkFace(adapt.Surface().Surface(), Precision::Confusion());
            if (mkFace.IsDone()) {
                uptoface.setShape(located(mkFace.Shape(), loc), false);
            }
        }
    }

    TopoShape uptofaceCopy = uptoface;
    bool checkBase = false;
    auto retry = [&]() {
        if (!uptoface.isSame(_uptoface)) {
            // retry using the original up to face in case unnecessary failure
            // due to removing the limits
            uptoface = _uptoface;
            return true;
        }
        if ((!_base.isNull() && base.isSame(_base)) || (_base.isNull() && base.isSame(profile))) {
            // It is unclear under exactly what condition extrude up to face
            // can fail. Either the support face or the up to face must be part
            // of the base, or maybe some thing else.
            //
            // To deal with it, we retry again by disregard the supplied base,
            // and use up to face to extrude our own base. Later on, use the
            // supplied base (i.e. _base) to calculate the final shape if the
            // mode is FuseWithBase or CutWithBase.
            checkBase = true;
            uptoface = uptofaceCopy;
            base.makeElementPrism(_uptoface, direction);
            return true;
        }
        return false;
    };

    std::vector<TopoShape> srcShapes;
    TopoShape result;
    // Up to a freeform face, by a split instead of BRepFeat (ops#353): up to the face as it is,
    // then up to the face without its limits, when they were removed and it is still finite
    auto prismBySplit = [&]() -> TopoShape {
        const TopoShape named(Tag, Hasher, historyAlgorithm);
        // OCCT's own failures as the Revolution's sweep up to a face takes them: a failed try
        auto split = [&](const TopoShape& upTo) {
            try {
                return prismUpToBySplit(named, profile, upTo, direction, op);
            }
            catch (const Standard_Failure&) {
                throw Base::CADKernelError(
                    QT_TRANSLATE_NOOP("Exception", "Could not extrude up to the face")
                );
            }
        };
        try {
            return split(_uptoface);
        }
        catch (const Base::Exception&) {
            // Not without the limits of a closed or periodic surface, which can stop the profile
            // at a part of it far from the face: the first try's error stands (ops#353 review M1)
            Bnd_Box box;
            BRepBndLib::Add(uptofaceCopy.getShape(), box);
            if (uptofaceCopy.isSame(_uptoface) || box.IsVoid() || box.IsOpen()
                || onClosedSurface(_uptoface)) {
                throw;
            }
            // When the face without its limits fails too, the face as it is says why
            const std::exception_ptr first = std::current_exception();
            try {
                return split(uptofaceCopy);
            }
            catch (const Base::Exception&) {
                std::rethrow_exception(first);
            }
        }
    };
    // Up to one face of a cylinder, a cone or a sphere that doesn't cover the profile's
    // projection, or isn't where its lines first meet the surface (`notFirst`): by the split, up
    // to the face's surface without its limits, the whole turn (fullTurnSurface(); ops#1039). The
    // split gives each point its first crossing and refuses a profile that partly misses the
    // surface. Nothing when the face covers the profile and is its first crossing (BRepFeat's
    // case), or the profile touches the surface: the first error stands
    // Up to a picked face only: up to first or last the face is the part's, and the full turn
    // would end the prism on a part of the surface that isn't there (review rv540-3 F1: a pad up
    // to first into a cradle with a profile taller than it, every point stopped short of the
    // cradle by the fallbacks below; integration refuses it, and so does this now)
    auto byFullTurn = [&]() -> std::optional<TopoShape> {
        if (!mayExtend || !picked || __uptoface.shapeType(true) != TopAbs_FACE
            || !profile.hasSubShape(TopAbs_FACE) || KernelBudget::pastDeadline()) {
            return std::nullopt;
        }
        const TopoDS_Face face = TopoDS::Face(__uptoface.getShape());
        // The test above that decides whether the face's limits are removed: a profile face's
        // outer wire that projects onto the face as no closed wire, or a hole of the face in
        // the profile's way. `notFirst` decides alone: the projections are per region (review
        // rv540 7)
        bool covers = !notFirst;
        if (covers) {
            for (auto& sketchface : profile.getSubTopoShapes(TopAbs_FACE)) {
                TopoShape outerWire = sketchface.splitWires();
                BRepProj_Projection proj(TopoDS::Wire(outerWire.getShape()), face, direction);
                if (!proj.More() || !proj.Current().Closed()) {
                    covers = false;
                    break;
                }
            }
        }
        if (covers) {
            std::vector<TopoShape> wires;
            __uptoface.splitWires(&wires);
            for (auto& w : wires) {
                BRepProj_Projection proj(TopoDS::Wire(w.getShape()), profile.getShape(), -direction);
                if (proj.More()) {
                    covers = false;
                    break;
                }
            }
        }
        // A covered face whose first crossing it is stays BRepFeat's, except when the centre line
        // misses it: BRepFeat isn't asked then, and the face's surface is what Onshape reaches
        // (review rv540 2: the centre line through a window of a face that covers every region)
        if (covers && !notFirst && !centreMisses) {
            return std::nullopt;
        }
        const TopoDS_Face whole = fullTurnSurface(face, profile.getShape(), direction);
        if (whole.IsNull()) {
            return std::nullopt;
        }
        const TopoShape named(Tag, Hasher, historyAlgorithm);
        try {
            return prismUpToBySplit(named, profile, TopoShape(whole), direction, op);
        }
        catch (const Standard_Failure&) {
            throw Base::CADKernelError(
                QT_TRANSLATE_NOOP("Exception", "Could not extrude up to the face")
            );
        }
    };
    bool fullTurn = false;
    if (centreMisses || notFirst) {
        std::optional<TopoShape> made = byFullTurn();
        if (!made) {
            throw Base::RuntimeError(QT_TRANSLATE_NOOP(
                "Exception",
                "The face's surface can't be extended around to meet the whole profile"
            ));
        }
        result = *made;
        fullTurn = true;
    }
    const bool bySplit = !fullTurn && !flatLength
        && !brepFeatReaches(profile.getShape(), _uptoface.getShape(), direction);
    if (bySplit) {
        result = prismBySplit();
    }
    while (!bySplit && !fullTurn) {
        try {
            // We do not rely on BRepFeat_MakePrism to perform fuse or cut for
            // us because of its poor support of shape history.
            //
            // Each face's prism is made on its own against the same base, and one fuse joins
            // them (sweep G5, ops#640). Chained, face k's prism was fused by BRepFeat into the
            // prisms of faces 1..k-1 and the growing result renamed each time: the work grew with
            // the square of the faces (229 regions of an up-to pad took minutes and passed the
            // feature's limit). With no base of its own (the profile, or an infinite shape),
            // each face is its own base: the whole profile as every face's base would be
            // quadratic again. Not `_base.isNull()`: the retry gives a Pocket a base of its own
            std::vector<TopoShape> pieces;
            const bool ownBase = base.isSame(profile) || base.isInfinite();

            for (auto& face : profile.getSubTopoShapes(
                     profile.hasSubShape(TopAbs_FACE) ? TopAbs_FACE : TopAbs_WIRE
                 )) {
                // A step the result needs, on this thread: past the feature's limit it stops
                // here, not minutes later in the boolean's input check
                KernelBudget::stopIfPastDeadline("The extrusion up to the face");
                const TopoShape& on = ownBase ? face : base;
                srcShapes.clear();
                if (!profile.isNull()
                    && (!on.findShape(profile.getShape())
                        || historyAlgorithm == App::HistoryAlgorithm::V2)) {
                    srcShapes.push_back(profile);
                }
                if (!supportFace.isNull() && !on.findShape(supportFace.getShape())) {
                    srcShapes.push_back(supportFace);
                }

                // DO NOT include uptoface for element mapping. Because OCCT
                // BRepFeat_MakePrism will report all top extruded face being
                // modified by the uptoface. If there are more than one face in
                // the profile, this will cause unnecessary duplicated element
                // mapped name. And will also disrupte element history tracing
                // back to the profile sketch.
                //
                // if (!uptoface.isNull() && !this->findShape(uptoface.getShape()))
                //     srcShapes.push_back(uptoface);

                // the MapperPrism used in coordination with the V2 topological naming algorithm
                // does not want the base as an input, so omit it.
                if (historyAlgorithm == App::HistoryAlgorithm::V1) {
                    srcShapes.push_back(on);
                }

                if (flatLength) {
                    BRepPrimAPI_MakePrism flatMaker(
                        face.getShape(),
                        gp_Vec(direction) * *flatLength
                    );
                    if (!flatMaker.IsDone() || flatMaker.Shape().IsNull()) {
                        FC_THROWM(Base::CADKernelError, "The extrusion up to the plane failed");
                    }
                    const MapperPrism mapper(flatMaker, uptoface, srcShapes, historyAlgorithm);
                    TopoShape piece(Tag, Hasher, historyAlgorithm);
                    piece.makeShapeWithElementMap(flatMaker.Shape(), mapper, srcShapes, op);
                    pieces.push_back(piece);
                    continue;
                }

                // One maker per face: its history names that face's prism
                BRepFeat_MakePrism PrismMaker;
                PrismMaker.Init(
                    on.getShape(),
                    face.getShape(),
                    TopoDS::Face(supportFace.getShape()),
                    direction,
                    PrismMode::None,
                    Standard_False
                );

                PrismMaker.Perform(uptoface.getShape());

                // A face's prism with no solid is a failure too: BRepFeat gave an empty
                // compound, done, up to faces it doesn't reach (ops#353)
                const TopAbs_ShapeEnum made = face.shapeType() == TopAbs_FACE ? TopAbs_SOLID
                                                                              : TopAbs_FACE;
                if (!PrismMaker.IsDone() || PrismMaker.Shape().IsNull()
                    || !TopExp_Explorer(PrismMaker.Shape(), made).More()) {
                    FC_THROWM(Base::CADKernelError, "BRepFeat_MakePrism: extrusion failed");
                }

                TopoShape piece(Tag, Hasher, historyAlgorithm);
                piece.makeElementShape(PrismMaker, srcShapes, uptoface, op);
                pieces.push_back(piece);
            }
            // One fuse joins them: regions that touch become one solid, as the chained fuses
            // made them. It runs under the feature's limit, with Esc (makeElementBoolean). A
            // profile with nothing to extrude fails (chained, it gave the base back as the prism)
            if (pieces.empty()) {
                FC_THROWM(Base::CADKernelError, "BRepFeat_MakePrism: nothing to extrude");
            }
            if (pieces.size() == 1) {
                result = pieces.front();
            }
            else if (flatLength) {
                result = joinPrisms(TopoShape(Tag, Hasher, historyAlgorithm), pieces, op);
            }
            else {
                result = TopoShape(Tag, Hasher, historyAlgorithm);
                result.makeElementFuse(pieces, op);
            }
            break;
        }
        // Past the feature's limit, a retry would only spend more: the stop stands
        catch (Base::Exception&) {
            if (flatLength || KernelBudget::pastDeadline()) {
                throw;
            }
            if (!retry()) {
                std::optional<TopoShape> made = byFullTurn();
                if (!made) {
                    throw;
                }
                result = *made;
                fullTurn = true;
                break;
            }
        }
        catch (Standard_Failure&) {
            if (flatLength || KernelBudget::pastDeadline()) {
                throw;
            }
            if (!retry()) {
                std::optional<TopoShape> made = byFullTurn();
                if (!made) {
                    throw;
                }
                result = *made;
                fullTurn = true;
                break;
            }
        }
    }
    // The retry on a base of its own (`checkBase`: the up-to face swept along the direction) can
    // end a prism short of the face, valid: a pocket up to last along a tab with a full-round end
    // stopped 44 mm short of it (review rv540 1's case, integration too), and a prism through a
    // window of the face 1 mm short (review pr1039-r3). Every solid must touch the face (or the
    // face without its limits, which the retry went up to: review rv540-2 F2); one that doesn't
    // goes to the split, which reaches the face or refuses
    if (checkBase && !bySplit && !flatLength && !fullTurn
        && !touchesEverySolid(result.getShape(), _uptoface.getShape())
        && (uptofaceCopy.isSame(_uptoface)
            || !touchesEverySolid(result.getShape(), uptofaceCopy.getShape()))) {
        result = prismBySplit();
    }
    // As the split refuses it (ops#356). `result` is the profile's prisms alone here: each
    // face's prism is made with mode None
    if (!bySplit && !flatLength && !fullTurn
        && reachesPast(result.getShape(), profile.getShape(), uptoface.getShape(), direction)) {
        std::optional<TopoShape> made = byFullTurn();
        if (!made) {
            throw Base::RuntimeError(QT_TRANSLATE_NOOP(
                "Exception",
                "Could not extrude up to the face: part of the profile doesn't meet it"
            ));
        }
        result = *made;
        fullTurn = true;
    }
    // By the split, which builds the first contact or refuses it, saying why (ops#361)
    if (!bySplit && !flatLength && !fullTurn
        && fillsBehind(result.getShape(), profile.getShape(), direction)) {
        try {
            result = prismBySplit();
        }
        catch (const Base::Exception&) {
            std::optional<TopoShape> made = byFullTurn();
            if (!made) {
                throw;
            }
            result = *made;
        }
    }
    // A prism's solids bound material: what lies inside them bounds nothing, and a Boolean with
    // the base keeps its pieces (ops#1266). Removed here, before the base, whose own stay. On a
    // shape of this one's Tag: the one-argument removeElementShape() gives V1 a Tag of 0
    if (const std::vector<TopoShape> inner = facesBoundingNothing(result); !inner.empty()) {
        TopoShape kept(Tag, Hasher, historyAlgorithm);
        kept.removeElementShape(result, inner);
        result = kept;
    }

    if (!_base.isNull() && Mode != PrismMode::None) {
        if (Mode == PrismMode::FuseWithBase) {
            result.makeElementFuse({_base, result});
        }
        else {
            result.makeElementCut({_base, result});
        }
    }

    *this = result;
    return *this;
}

TopoShape& TopoShape::makeElementRevolve(
    const TopoShape& _base,
    const gp_Ax1& axis,
    double d,
    const char* face_maker,
    const char* op
)
{
    if (!op) {
        op = Part::OpCodes::Revolve;
    }

    TopoShape base(_base);
    if (base.isNull()) {
        FC_THROWM(NullShapeException, "Null shape");
    }
    if (face_maker && !base.hasSubShape(TopAbs_FACE)) {
        if (!base.hasSubShape(TopAbs_WIRE)) {
            base = base.makeElementWires();
        }
        base = base.makeElementFace(nullptr, face_maker, nullptr);
    }
    BRepPrimAPI_MakeRevol mkRevol(base.getShape(), axis, d);
    return makeElementShape(mkRevol, base, op);
}

TopoShape& TopoShape::makeElementRevolution(
    const TopoShape& _base,
    const TopoShape& profile,
    const gp_Ax1& axis,
    const TopoShape& supportface,
    const TopoDS_Face& uptoface,
    const char* face_maker,
    RevolMode Mode,
    Standard_Boolean Modify,
    const char* op
)
{
    if (!op) {
        op = Part::OpCodes::Revolve;
    }
    if (Mode == RevolMode::None) {
        Modify = Standard_False;
    }
    TopoShape base(_base);
    if (base.isNull()) {
        FC_THROWM(NullShapeException, "Null shape");
    }
    if (face_maker && !base.hasSubShape(TopAbs_FACE)) {
        if (!base.hasSubShape(TopAbs_WIRE)) {
            base = base.makeElementWires();
        }
        base = base.makeElementFace(nullptr, face_maker, nullptr);
    }

    const TopoDS_Face& support = TopoDS::Face(supportface.getShape());
    auto mode = Mode;
    BRepFeat_MakeRevol mkRevol;
    if (getHistoryAlgorithm() == App::HistoryAlgorithm::V1) {
        for (TopExp_Explorer xp(profile.getShape(), TopAbs_FACE); xp.More(); xp.Next()) {
            mkRevol.Init(
                base.getShape(),
                xp.Current(),
                support,
                axis,
                static_cast<int>(mode),
                Modify
            );
            mkRevol.Perform(uptoface);
            if (!mkRevol.IsDone()) {
                throw Base::RuntimeError("Revolution: Up to face: Could not revolve the sketch!");
            }
            base = mkRevol.Shape();
            if (Mode == RevolMode::None) {
                mode = RevolMode::FuseWithBase;
            }
        }
        return makeElementShape(mkRevol, base, op);
    }

    // V2 names the result as makeElementPrismUntil() names a Pad's up to a face (ops#240): the
    // profile and the support face are the sources, so each revolved face is named from the profile
    // edge that sweeps it. Not the up-to face, whose history BRepFeat reports for every end face,
    // nor the base or the running result: the base's faces get their names back in the boolean that
    // follows, where the base is a source.
    const TopoShape upTo(uptoface);
    TopoDS_Shape result = base.getShape();
    bool revolved = false;
    for (const auto& face : profile.getSubTopoShapes(TopAbs_FACE)) {
        std::vector<TopoShape> sources {profile};
        if (!supportface.isNull() && !TopoShape(result).findShape(supportface.getShape())) {
            sources.push_back(supportface);
        }
        mkRevol.Init(result, face.getShape(), support, axis, static_cast<int>(mode), Modify);
        mkRevol.Perform(uptoface);
        if (!mkRevol.IsDone()) {
            throw Base::RuntimeError("Revolution: Up to face: Could not revolve the sketch!");
        }
        result = mkRevol.Shape();
        makeElementShape(mkRevol, sources, upTo, op);
        revolved = true;
        if (Mode == RevolMode::None) {
            mode = RevolMode::FuseWithBase;
        }
    }
    if (!revolved) {
        throw Base::RuntimeError("Revolution: Up to face: Could not revolve the sketch!");
    }
    return *this;
}

// A draft's history for naming (FreeCAD-CH ops#845). BRepOffsetAPI_DraftAngle::Modified() answers
// for faces only, so the edges and vertices the draft moves had no source, and were named after
// the faces around them: a rim edge between a drafted side and the untouched top took the top
// face's name, which changes whenever the profile sketch gains or loses an edge (a Sketcher
// split), and every reference to the rim broke. The modifier knows each edge's and vertex's
// image (a draft keeps the topology), so they are named after the base's own edge or vertex.
struct MapperDraft: MapperMaker
{
    BRepOffsetAPI_DraftAngle& draft;
    explicit MapperDraft(BRepOffsetAPI_DraftAngle& maker)
        : MapperMaker(maker)
        , draft(maker)
    {}
    const std::vector<TopoDS_Shape>& modified(const TopoDS_Shape& s) const override
    {
        MapperMaker::modified(s);
        if (!_res.empty() || (s.ShapeType() != TopAbs_EDGE && s.ShapeType() != TopAbs_VERTEX)) {
            return _res;
        }
        try {
            const TopoDS_Shape image = draft.ModifiedShape(s);
            if (!image.IsNull() && !image.IsSame(s)) {
                _res.push_back(image);
            }
        }
        catch (const Standard_Failure&) {
            // not a sub-shape of the drafted shape: no image
        }
        return _res;
    }
};

TopoShape& TopoShape::makeElementDraft(
    const TopoShape& shape,
    const std::vector<TopoShape>& _faces,
    const gp_Dir& pullDirection,
    double angle,
    const gp_Pln& neutralPlane,
    bool retry,
    const char* op
)
{
    if (!op) {
        op = Part::OpCodes::Draft;
    }

    if (shape.isNull()) {
        FC_THROWM(NullShapeException, "Null shape");
    }

    std::vector<TopoShape> faces(_faces);
    bool done = true;
    auto mkDraft = std::make_shared<BRepOffsetAPI_DraftAngle>();
    do {
        if (faces.empty()) {
            FC_THROWM(Base::CADKernelError, "no faces can be used");
        }

        mkDraft->Init(shape.getShape());
        done = true;
        for (auto it = faces.begin(); it != faces.end(); ++it) {
            // TODO: What is the flag for?
            mkDraft->Add(TopoDS::Face(it->getShape()), pullDirection, angle, neutralPlane);
            if (!mkDraft->AddDone()) {
                // Note: the function ProblematicShape returns the face on which the error occurred
                // Note: mkDraft.Remove() stumbles on a bug in Draft_Modification::Remove() and is
                //       therefore unusable. See
                //       http://forum.freecad.org/viewtopic.php?f=10&t=3209&start=10#p25341 The
                //       only solution is to discard mkDraft and start over without the current face
                // mkDraft.Remove(face);
                FC_ERR("Failed to add some face for drafting, skip");
                done = false;
                faces.erase(it);
                break;
            }
        }
    } while (retry && !done);

    // On a worker under the feature's time limit (kernel safety S1)
    KernelBudget::run(
        "The draft",
        [mkDraft](const Message_ProgressRange& range) { mkDraft->Build(range); },
        KernelBudget::Inputs::Shared
    );
    return makeShapeWithElementMap(mkDraft->Shape(), MapperDraft(*mkDraft), {shape}, op);
}

TopoShape& TopoShape::makeElementFace(
    const TopoShape& shape,
    const char* op,
    const char* maker,
    const gp_Pln* plane,
    ElementMapPolicy elementMapPolicy
)
{
    std::vector<TopoShape> shapes;
    if (shape.isNull()) {
        FC_THROWM(NullShapeException, "Null shape");
    }
    if (shape.getShape().ShapeType() == TopAbs_COMPOUND) {
        shapes = shape.getSubTopoShapes();
    }
    else {
        shapes.push_back(shape);
    }
    return makeElementFace(shapes, op, maker, plane, elementMapPolicy);
}

TopoShape& TopoShape::makeElementFace(
    const std::vector<TopoShape>& shapes,
    const char* op,
    const char* maker,
    const gp_Pln* plane,
    ElementMapPolicy elementMapPolicy
)
{
    const App::HistoryAlgorithm& historyAlgorithm = getHistoryAlgorithm();

    if (!maker || !maker[0]) {
        maker = "Part::FaceMakerBullseye";
    }
    std::unique_ptr<FaceMaker> mkFace = FaceMaker::ConstructFromType(maker);
    mkFace->MyHasher = Hasher;
    mkFace->MyOp = op;
    mkFace->MyElementMapPolicy = elementMapPolicy;
    mkFace->setHistoryAlgorithm(historyAlgorithm);
    if (plane) {
        mkFace->setPlane(*plane);
    }

    if (historyAlgorithm == App::HistoryAlgorithm::V2) {
        mkFace->MyTag = Tag;
    }

    for (auto& shape : shapes) {
        if (shape.getShape().ShapeType() == TopAbs_COMPOUND) {
            mkFace->useTopoCompound(shape);
        }
        else {
            mkFace->addTopoShape(shape);
        }
    }
#if OCC_VERSION_HEX >= 0x070600
    mkFace->Build(std::make_unique<Part::ProgressIndicator>()->Start());
#else
    mkFace->Build();
#endif

    const auto& ret = mkFace->getTopoShape();
    setShape(ret._Shape);
    if (elementMapPolicy == ElementMapPolicy::Drop) {
        dropElementNaming();
    }
    else {
        Hasher = ret.Hasher;
        resetElementMap(ret.elementMap());
    }
    if (!isValid()) {
        ShapeFix_ShapeTolerance aSFT;
        aSFT.LimitTolerance(getShape(), Precision::Confusion(), Precision::Confusion(), TopAbs_SHAPE);

        // In some cases, the OCC reports the returned shape having invalid
        // tolerance. Not sure about the real cause.
        //
        // Update: one of the cause is related to OCC bug in
        // BRepBuilder_FindPlane, A possible call sequence is,
        //
        //      makeElementOffset2D() -> TopoShape::findPlane() -> BRepLib_FindSurface
        //
        // See code comments in findPlane() for the description of the bug and
        // work around.

        ShapeFix_Shape fixer(getShape());
        fixer.Perform();
        setShape(fixer.Shape(), false);

        if (!isValid()) {
            FC_WARN("makeElementFace: resulting face is invalid");
        }
    }
    return *this;
}

namespace
{

/// The fields of a name's section: they end at each `;` that no `^` escapes
std::vector<std::string_view> sectionFields(std::string_view section)
{
    std::vector<std::string_view> fields;
    std::size_t start = 0;
    for (std::size_t i = 0; i <= section.size(); ++i) {
        if (i == section.size() || (section[i] == ';' && (i == 0 || section[i - 1] != '^'))) {
            fields.push_back(section.substr(start, i - start));
            start = i + 1;
        }
    }
    return fields;
}

/// The tag and op code of a name's section if it is a split's (the MOD flag), as "<tag>;<op>";
/// empty otherwise. A link copy's section (`CPY`, ops#523) carries MOD too, but tells the copy
/// from its source: it is no split.
std::string splitEventOf(std::string_view section)
{
    const auto fields = sectionFields(section);
    if (fields.size() != static_cast<std::size_t>(Data::SECTION_SIZE)
        || fields[Data::SECTION_OPCODE_INDEX] == Part::OpCodes::Copy) {
        return {};
    }
    const std::string_view flags = fields[Data::SECTION_MAPPER_FLAGS_INDEX];
    bool split = false;
    for (std::size_t from = 0; from <= flags.size();) {
        std::size_t to = flags.find(',', from);
        if (to == std::string_view::npos) {
            to = flags.size();
        }
        if (flags.substr(from, to - from) == Data::MAPPER_FLAG_MODIFIED) {
            split = true;
            break;
        }
        from = to + 1;
    }
    if (!split) {
        return {};
    }
    std::string event(fields[Data::SECTION_ITERATION_TAG_INDEX]);
    event += ';';
    event += fields[Data::SECTION_OPCODE_INDEX];
    return event;
}

/// The tag of a name's first section (the feature the element comes from: a split or a later
/// feature's section doesn't change it), 0 if unreadable. An interned piece's first section is
/// behind a reference, so the name is read in full form.
long firstTagOf(const std::string& name)
{
    const std::string plain = Data::NameTable::instance().toPlain(name);
    const auto sections = Data::NameAncestry::splitSections(plain);
    if (sections.empty()) {
        return 0;
    }
    const auto fields = sectionFields(sections.front());
    if (fields.size() != static_cast<std::size_t>(Data::SECTION_SIZE)) {
        return 0;
    }
    long tag = 0;
    const std::string_view text = fields[Data::SECTION_ITERATION_TAG_INDEX];
    std::from_chars(text.data(), text.data() + text.size(), tag);
    return std::labs(tag);
}

/** A face split by a feature and made whole again by the refine after it gets its name back
 * (ops#806). A flush rib that reaches into a plate is fused in two steps: the fusion cuts the
 * plate's top face along the rib's outline, so the top's piece is named
 * `<top>|...;FUS;...;MOD;...` (a face only trimmed keeps its name; a cut into pieces adds the
 * section); the refine merges the pieces and the rib's top into one face, which kept only the
 * pieces' names. Every element a later feature generated on that face was then named from the
 * piece, not from `<top>`, and a reference to it broke though it is far from the rib and
 * unchanged (a boss's junction edge under a fillet).
 *
 * The rule: a face of \a result merged from several faces of \a input (\a mapper's modified
 * lists) that holds a piece `X|<split>` takes the name X again when no face outside the merge
 * holds a piece of the same split of X: the merged face then contains all of X the split left.
 * A piece of a piece comes back level by level. The whole names come first, each piece's
 * deepest whole name before the levels above it, then the one that comes from the older feature
 * (the smaller tag of its first section; a feature inserted earlier in the history is the newer
 * one, so the names of what was there stay first, also where a newer feature cut them), then in
 * the input's order. The pieces' own names stay on the face
 * after them, for references made to them.
 */
void restoreWholeFaceNames(
    TopoShape& result,
    const TopoShape& input,
    const TopoShape::Mapper& mapper,
    TopAbs_ShapeEnum type = TopAbs_FACE
)
{
    // Edges come back the same way (ops#895: a helix's crest, merged across its turns' cuts)
    const char* typeName = type == TopAbs_EDGE ? "Edge" : "Face";
    if (result.getHistoryAlgorithm() != App::HistoryAlgorithm::V2) {
        return;
    }
    const int inputCount = static_cast<int>(input.countSubShapes(type));
    // The faces of the input merged into each face of the result
    std::map<int, std::vector<int>> merged;
    for (int i = 1; i <= inputCount; ++i) {
        const std::vector<TopoDS_Shape> images = mapper.modified(input.findShape(type, i));
        if (images.size() != 1 || images.front().IsNull()
            || images.front().ShapeType() != type) {
            continue;
        }
        if (const int index = result.findShape(images.front()); index > 0) {
            merged[index].push_back(i);
        }
    }
    std::erase_if(merged, [](const auto& entry) { return entry.second.size() < 2; });
    if (merged.empty()) {
        return;
    }

    using NameList = std::vector<std::pair<Data::MappedName, Data::ElementIDRefs>>;
    using Level = std::pair<std::string, std::string>;
    auto& table = Data::NameTable::instance();
    const bool interned = input.getInternNames();
    // The splits a name went through, outermost first: the name each split cut (in the map's
    // form) and the split ("<tag>;<op>"). An interned piece of a piece is `~<ID>|<split>`,
    // whose prefix is a bare reference: its entry's content is the name one level down.
    auto splitsOf = [&](std::string name) {
        std::vector<Level> levels;
        while (true) {
            const auto sections = Data::NameAncestry::splitSections(name);
            if (sections.size() < 2) {
                break;
            }
            std::string event = splitEventOf(sections.back());
            if (event.empty()) {
                break;
            }
            const auto length = static_cast<std::size_t>(sections.back().data() - name.data()) - 1;
            std::string prefix = name.substr(0, length);
            if (interned) {
                prefix = table.toInterned(prefix);
            }
            levels.emplace_back(prefix, std::move(event));
            name = std::move(prefix);
        }
        return levels;
    };
    auto key = [](const Level& level) {
        return level.first + '\n' + level.second;
    };

    // The merged faces' own pieces first: most refines merge none, and end here
    struct Piece
    {
        int face;                   // of the input
        Data::ElementIDRefs sids;
        std::vector<Level> levels;  // outermost first
    };
    std::map<int, std::vector<Piece>> pieces;  // by face of the result
    std::map<std::string, std::set<int>> holders;  // per split of a name, the input faces with a piece
    std::set<int> members;
    for (const auto& [index, faces] : merged) {
        for (int face : faces) {
            members.insert(face);
            for (const auto& entry :
                 input.getElementMappedNames(Data::IndexedName::fromConst(typeName, face))) {
                auto levels = splitsOf(entry.first.toString());
                if (levels.empty()) {
                    continue;
                }
                for (const Level& level : levels) {
                    holders[key(level)].insert(face);
                }
                pieces[index].push_back({face, entry.second, std::move(levels)});
            }
        }
    }
    if (pieces.empty()) {
        return;
    }
    // The pieces of the same splits on the other faces. A plain name's prefix is written out,
    // so only a name that starts with a split name can be its piece; an interned one hides its
    // deeper levels behind a reference, and is short.
    std::set<std::string_view> prefixes;
    for (const auto& [text, faces] : holders) {
        prefixes.insert(std::string_view(text).substr(0, text.find('\n')));
    }
    for (int face = 1; face <= inputCount; ++face) {
        if (members.contains(face)) {
            continue;
        }
        for (const auto& entry :
             input.getElementMappedNames(Data::IndexedName::fromConst(typeName, face))) {
            const std::string name = entry.first.toString();
            if (!interned
                && std::ranges::none_of(prefixes, [&](std::string_view prefix) {
                       return name.size() > prefix.size() && name[prefix.size()] == '|'
                           && name.starts_with(prefix);
                   })) {
                continue;
            }
            for (const Level& level : splitsOf(name)) {
                if (auto found = holders.find(key(level)); found != holders.end()) {
                    found->second.insert(face);
                }
            }
        }
    }

    for (const auto& [index, list] : pieces) {
        const auto& faces = merged.at(index);
        const std::set<int> inside(faces.begin(), faces.end());
        struct Whole
        {
            std::size_t rank;
            long tag;
            Data::MappedName name;
            Data::ElementIDRefs sids;
        };
        std::vector<Whole> whole;
        std::set<std::string> seen;
        for (const Piece& piece : list) {
            // Level by level: a split with a piece left outside ends it
            std::size_t undone = 0;
            while (undone < piece.levels.size()
                   && std::ranges::includes(inside, holders.at(key(piece.levels[undone])))) {
                ++undone;
            }
            for (std::size_t k = 0; k < undone; ++k) {
                const std::string& name = piece.levels[k].first;
                if (seen.insert(name).second) {
                    // The splits undone below it in its own chain: each chain's deepest whole
                    // name ranks first, whatever splits it still carries that can't be undone
                    // (a plate's top cut by an earlier groove, `<top>|...CUT`, is the face
                    // later features knew: it comes before the rib's top; review r2)
                    whole.push_back(
                        {undone - 1 - k, firstTagOf(name), Data::MappedName(name), piece.sids}
                    );
                }
            }
        }
        const Data::IndexedName element = Data::IndexedName::fromConst(typeName, index);
        // A name another element holds stays there (setElementName would count a duplicate)
        std::erase_if(whole, [&](const Whole& entry) {
            const Data::IndexedName holder = result.getIndexedName(entry.name);
            return holder && holder != element;
        });
        if (whole.empty()) {
            continue;
        }
        std::ranges::stable_sort(whole, [](const Whole& a, const Whole& b) {
            return std::tie(a.rank, a.tag) < std::tie(b.rank, b.tag);
        });
        NameList names;
        for (Whole& entry : whole) {
            names.emplace_back(std::move(entry.name), std::move(entry.sids));
        }
        for (auto& entry : result.getElementMappedNames(element)) {
            if (std::ranges::none_of(names, [&](const auto& held) {
                    return held.first == entry.first;
                })) {
                names.push_back(std::move(entry));
            }
        }
        for (std::size_t i = 0; i < names.size(); ++i) {
            // The first one replaces the face's names; the rest follow in order
            result.setElementName(element, names[i].first, result.Tag, &names[i].second, i == 0);
        }
    }
}

/// restoreWholeFaceNames(), which never fails the refine: a failure is a warning, and the face
/// it stopped at keeps the names set so far
void restoreWholeFaceNamesSafely(
    TopoShape& result,
    const TopoShape& input,
    const TopoShape::Mapper& mapper,
    TopAbs_ShapeEnum type = TopAbs_FACE
)
{
    try {
        restoreWholeFaceNames(result, input, mapper, type);
    }
    catch (const Base::Exception& e) {
        FC_WARN("refine: whole face names not restored: " << e.what());
    }
    catch (const Standard_Failure& e) {
        FC_WARN("refine: whole face names not restored: " << e.GetMessageString());
    }
    catch (const std::exception& e) {
        FC_WARN("refine: whole face names not restored: " << e.what());
    }
}

}  // namespace

class MyRefineMaker: public BRepBuilderAPI_RefineModel
{
public:
    explicit MyRefineMaker(const TopoDS_Shape& s)
        : BRepBuilderAPI_RefineModel(s)
    {}

    void populate(ShapeMapper& mapper)
    {
        for (TopTools_DataMapIteratorOfDataMapOfShapeListOfShape it(this->myModified); it.More();
             it.Next()) {
            if (it.Key().IsNull()) {
                continue;
            }
            mapper.populate(MappingStatus::Modified, it.Key(), it.Value());
        }
    }
};

TopoShape& TopoShape::makeElementRefine(const TopoShape& shape, const char* op, RefineFail no_fail)
{
    KernelBudget::PhaseTimer phase(KernelBudget::Phase::Refine);
    if (shape.isNull()) {
        if (no_fail == RefineFail::throwException) {
            FC_THROWM(NullShapeException, "Null shape");
        }
        _Shape.Nullify();
        return *this;
    }
    if (!op) {
        op = Part::OpCodes::Refine;
    }
    bool closed = shape.isClosed();
    // Refine runs on a topology-only copy, with the shape's element map and Tag (ops#354).
    // Merging faces of a B-spline surface, ShapeFix_Face adds a curve on surface to their
    // boundary edges for the merged face's surface, a new copy at every run (ops#316), and
    // keeps it when the merge is then dropped. The input shares its TShapes with the shapes it
    // was made from (a cut's untouched edges are its base's), which kept one more curve per
    // edge at every recompute. The copy's sub-shapes come in the same order, so the result
    // is named as from the shape.
    TopoShape input(shape);
    bool failed = false;
    TopoShape partial;  // the uniter's result when it kept a shell or a cylinder group unrefined
    // only cylinder groups were kept split (ops#1323): the fallback must merge more than the uniter
    bool refusedOnly = false;
    try {
        KernelBudget::StepTimer copyStep("refine.copy");
        input.setShape(BRepBuilderAPI_Copy(shape.getShape(), false).Shape(), false);
        copyStep.stop();
        KernelBudget::StepTimer uniterStep("refine.uniter");
        MyRefineMaker mkRefine(input.getShape());
        uniterStep.stop();
        KernelBudget::StepTimer mapStep("refine.map");
        GenericShapeMapper mapper;
        mkRefine.populate(mapper);
        mapper.init(input, mkRefine.Shape());
        makeShapeWithElementMap(mkRefine.Shape(), mapper, {input}, op);
        mapStep.stop();
        KernelBudget::StepTimer namesStep("refine.wholeNames");
        restoreWholeFaceNamesSafely(*this, input, mapper);
        namesStep.stop();
        KernelBudget::StepTimer orientStep("refine.orientation");
        // For some reason, refine operation may reverse the solid
        fixSolidOrientation();
        orientStep.stop();
        if (isClosed() == closed) {
            if (!mkRefine.skippedShells() && !mkRefine.refusedCylinders()) {
                return *this;
            }
            partial = *this;  // the fallback below, else this
            refusedOnly = !mkRefine.skippedShells();
        }
    }
    catch (Standard_Failure&) {
        failed = true;  // the fallback below, then the policy
    }
    // The face uniter re-sews the whole shell after it merges a group; a shell holding a
    // helix's loose edges (FeatureHelix widens them to about 2e-4 mm so its fusion succeeds)
    // came back open, or the uniter failed, and every later feature of the body kept split
    // coplanar faces, silently: Onshape merges them (rehearsal 5, rb43). In a compound (most
    // features' shapes) the uniter's failure kept that shell unrefined without an error, so the
    // fallback runs then too (review replc r2), and the partial result stands when it is refused.
    // OCCT's UnifySameDomain merges in place, without sewing. It merges only the face uniter's
    // kinds (planes, cylinders, B-splines, and since ops#931 the cones, tori and spheres in groups
    // the uniter's own build merges): the edges of every other face are kept, since
    // KeepShapes honours only edges and vertices (review replc r2, T-A: two torus halves merged),
    // so a helix earlier in the body never decides whether cones or tori merge (review replc r1,
    // T3); it runs on a fresh copy, as the uniter may have changed its own (T2); and its result
    // counts only when it is valid, as
    // closed as the shape, with as many solids, and the same area and volume (T1: a frustum's
    // fillet once came out 7 % larger). Elsewhere the face uniter alone decides, as before.
    // It unifies edges too, as the uniter's BRepLib_FuseEdges does (faces only broke a fillet's
    // reference in V2 as well as V2s: review replc r1, ThreadFrustumFillet).
    // FREECAD_CH_REFINE_FALLBACK=off turns it off, to compare a build with itself.
    static const bool fallbackOff = [] {
#ifdef _MSC_VER
        // MSVC's CRT deprecates getenv (as App/ElementSolverBatch.cpp's environmentValue())
        char* value = nullptr;
        std::size_t size = 0;
        if (_dupenv_s(&value, &size, "FREECAD_CH_REFINE_FALLBACK") != 0 || !value) {
            return false;
        }
        const bool off = std::string(value) == "off";
        std::free(value);
        return off;
#else
        const char* value = std::getenv("FREECAD_CH_REFINE_FALLBACK");
        return value && std::string(value) == "off";
#endif
    }();
    KernelBudget::StepTimer fallbackStep("refine.fallback");
    try {
        if (fallbackOff) {
            throw Standard_Failure("refine fallback off");
        }
        TopoShape fresh(shape);
        fresh.setShape(BRepBuilderAPI_Copy(shape.getShape(), false).Shape(), false);
        ShapeUpgrade_UnifySameDomain unify(fresh.getShape(), true, true, false);
        TopTools_MapOfShape keep;
        for (TopExp_Explorer xp(fresh.getShape(), TopAbs_FACE); xp.More(); xp.Next()) {
            const GeomAbs_SurfaceType kind = BRepAdaptor_Surface(TopoDS::Face(xp.Current())).GetType();
            if (kind != GeomAbs_Plane && kind != GeomAbs_Cylinder && kind != GeomAbs_Cone
                && kind != GeomAbs_Torus && kind != GeomAbs_Sphere
                && kind != GeomAbs_BSplineSurface) {
                for (TopExp_Explorer xe(xp.Current(), TopAbs_EDGE); xe.More(); xe.Next()) {
                    keep.Add(xe.Current());
                }
            }
        }
        // cones, tori and spheres merge only in the groups the face uniter merges (ops#931,
        // review pri931-r1 F1: else a helix decided whether a pointed cone's pieces merge)
        ModelRefine::revolvedEdgesToKeep(fresh.getShape(), keep);
        unify.KeepShapes(keep);
        unify.Build();
        const TopoDS_Shape& unified = unify.Shape();
        auto props = [](const TopoDS_Shape& s, bool volume) {
            GProp_GProps gprops;
            if (volume) {
                BRepGProp::VolumeProperties(s, gprops);
            }
            else {
                BRepGProp::SurfaceProperties(s, gprops);
            }
            return gprops.Mass();
        };
        auto same = [](double a, double b) {
            return std::fabs(a - b) <= 1e-7 * std::fabs(b) + Precision::Confusion();
        };
        auto count = [](const TopoDS_Shape& s, TopAbs_ShapeEnum type) {
            int n = 0;
            for (TopExp_Explorer xp(s, type); xp.More(); xp.Next()) {
                ++n;
            }
            return n;
        };
        // A cylinder group the uniter's check refused (ops#1323) is left in all its pieces; the
        // fallback, which merged it before that check, is taken when it ends with fewer cylinder
        // faces than the uniter and no more of any other kind, so it never trades a merge only the
        // uniter makes (B-splines on equal surfaces) for the cylinders (FF1010 Case #35: 212 faces
        // from the uniter, 209 from the fallback, Onshape 208)
        auto kinds = [](const TopoDS_Shape& s) {
            std::map<int, int> n;
            for (TopExp_Explorer xp(s, TopAbs_FACE); xp.More(); xp.Next()) {
                ++n[static_cast<int>(BRepAdaptor_Surface(TopoDS::Face(xp.Current())).GetType())];
            }
            return n;
        };
        auto fewerByKind = [&kinds](const TopoDS_Shape& s, const TopoDS_Shape& than) {
            std::map<int, int> a = kinds(s);
            std::map<int, int> b = kinds(than);
            const int cylinder = static_cast<int>(GeomAbs_Cylinder);
            for (const auto& [kind, n] : a) {
                if (kind != cylinder && n > b[kind]) {
                    return false;
                }
            }
            return a[cylinder] < b[cylinder];
        };
        const bool fewer = !unified.IsNull()
            && (refusedOnly ? fewerByKind(unified, partial.getShape())
                            : count(unified, TopAbs_FACE) < count(shape.getShape(), TopAbs_FACE));
        if (!unified.IsNull() && fewer
            && count(unified, TopAbs_SOLID) == count(shape.getShape(), TopAbs_SOLID)
            && same(props(unified, false), props(shape.getShape(), false))
            && (!closed
                || same(std::fabs(props(unified, true)), std::fabs(props(shape.getShape(), true))))
            && BRepCheck_Analyzer(unified).IsValid()) {
            const MapperHistory history(unify.History());
            makeShapeWithElementMap(unified, history, {fresh}, op);
            restoreWholeFaceNamesSafely(*this, fresh, history);
            fixSolidOrientation();
            if (isClosed() == closed) {
                return *this;
            }
        }
    }
    catch (Standard_Failure&) {
        // keep the shape as it was, below
    }
    catch (...) {
        if (partial.isNull()) {
            throw;
        }
        // the uniter's result stands (ops#1323: the fallback now runs after a good result too)
    }
    if (!partial.isNull()) {
        *this = partial;
        return *this;
    }
    if (failed && no_fail == RefineFail::throwException) {
        throw Standard_Failure("Removing splitter failed");
    }
    *this = shape;
    return *this;
}

std::vector<Data::IndexedName> TopoShape::getHigherElements(const char* element, bool silent) const
{
    TopoShape shape = getSubTopoShape(element, silent);
    if (shape.isNull()) {
        return {};
    }

    std::vector<Data::IndexedName> res;

    for (int type = shape.shapeType() - 1; type >= 0; type--) {
        const char* shapetype = shapeName((TopAbs_ShapeEnum)type).c_str();
        for (int idx : findAncestors(shape.getShape(), (TopAbs_ShapeEnum)type)) {
            res.emplace_back(shapetype, idx);
        }
    }
    return res;
}

namespace
{
// Whether an element of a B-spline face (a vertex or an edge) lies on an input element: a vertex
// by distance, an edge by its vertices and its middle point. Degenerated edges lie on nothing.
bool bsplineFaceElementLiesOn(const TopoDS_Shape& element, const TopoDS_Shape& on)
{
    double tolerance = Precision::Confusion();
    if (on.ShapeType() == TopAbs_EDGE) {
        tolerance = std::max(tolerance, BRep_Tool::Tolerance(TopoDS::Edge(on)));
    }
    else if (on.ShapeType() == TopAbs_VERTEX) {
        tolerance = std::max(tolerance, BRep_Tool::Tolerance(TopoDS::Vertex(on)));
    }
    auto isOn = [&](const TopoDS_Shape& shape) {
        BRepExtrema_DistShapeShape distance(shape, on);
        return distance.IsDone() && distance.Value() <= tolerance;
    };
    if (element.ShapeType() == TopAbs_VERTEX) {
        return isOn(element);
    }
    if (element.ShapeType() != TopAbs_EDGE || BRep_Tool::Degenerated(TopoDS::Edge(element))) {
        return false;
    }
    for (TopExp_Explorer xp(element, TopAbs_VERTEX); xp.More(); xp.Next()) {
        if (!isOn(xp.Current())) {
            return false;
        }
    }
    BRepAdaptor_Curve curve(TopoDS::Edge(element));
    gp_Pnt middle = curve.Value((curve.FirstParameter() + curve.LastParameter()) / 2);
    return isOn(BRepBuilderAPI_MakeVertex(middle).Vertex());
}
}  // namespace

TopoShape& TopoShape::makeElementBSplineFace(
    const TopoShape& shape,
    FillingStyle style,
    bool keepBezier,
    const char* op
)
{
    std::vector<TopoShape> input(1, shape);
    return makeElementBSplineFace(input, style, keepBezier, op);
}

TopoShape& TopoShape::makeElementBSplineFace(
    const std::vector<TopoShape>& input,
    FillingStyle style,
    bool keepBezier,
    const char* op
)
{
    std::vector<TopoShape> edges;
    for (auto& s : input) {
        auto e = s.getSubTopoShapes(TopAbs_EDGE);
        edges.insert(edges.end(), e.begin(), e.end());
    }

    if (edges.size() == 1 && edges[0].isClosed()) {
        auto edge = edges[0].getSubShape(TopAbs_EDGE, 1);
        auto e = TopoDS::Edge(edge);
        auto v = TopExp::FirstVertex(e);
        Standard_Real first, last;
        Handle(Geom_Curve) curve = BRep_Tool::Curve(e, first, last);

        BRepBuilderAPI_MakeEdge mk1, mk2, mk3, mk4;
        Handle(Geom_BSplineCurve) bspline = Handle(Geom_BSplineCurve)::DownCast(curve);
        if (bspline.IsNull()) {
            ShapeConstruct_Curve scc;
            bspline = scc.ConvertToBSpline(curve, first, last, Precision::Confusion());
            if (bspline.IsNull()) {
                FC_THROWM(Base::CADKernelError, "Failed to convert edge to bspline");
            }
            first = bspline->FirstParameter();
            last = bspline->LastParameter();
        }
        auto step = (last - first) * 0.25;
        auto m1 = first + step;
        auto m2 = m1 + step;
        auto m3 = m2 + step;
        auto c1 = GeomConvert::SplitBSplineCurve(bspline, first, m1, Precision::Confusion());
        auto c2 = GeomConvert::SplitBSplineCurve(bspline, m1, m2, Precision::Confusion());
        auto c3 = GeomConvert::SplitBSplineCurve(bspline, m2, m3, Precision::Confusion());
        auto c4 = GeomConvert::SplitBSplineCurve(bspline, m3, last, Precision::Confusion());
        mk1.Init(c1);
        mk2.Init(c2);
        mk3.Init(c3);
        mk4.Init(c4);

        if (!mk1.IsDone() || !mk2.IsDone() || !mk3.IsDone() || !mk4.IsDone()) {
            FC_THROWM(Base::CADKernelError, "Failed to split edge");
        }

        auto e1 = mk1.Edge();
        auto e2 = mk2.Edge();
        auto e3 = mk3.Edge();
        auto e4 = mk4.Edge();

        ShapeMapper mapper;
        mapper.populate(MappingStatus::Modified, e, std::vector<Part::TopoShape> {e1, e2, e3, e4});
        mapper.populate(
            MappingStatus::Generated,
            v,
            std::vector<Part::TopoShape> {TopExp::FirstVertex(e1)}
        );
        mapper.populate(
            MappingStatus::Generated,
            v,
            std::vector<Part::TopoShape> {TopExp::LastVertex(e4)}
        );

        BRep_Builder builder;
        TopoDS_Compound comp;
        builder.MakeCompound(comp);
        builder.Add(comp, e1);
        builder.Add(comp, e2);
        builder.Add(comp, e3);
        builder.Add(comp, e4);

        TopoShape s {getHistoryAlgorithm()};
        s.makeShapeWithElementMap(comp, mapper, edges, Part::OpCodes::Split);
        return makeElementBSplineFace(s, style, keepBezier, op);
    }

    if (edges.size() < 2 || edges.size() > 4) {
        FC_THROWM(Base::CADKernelError, "Require minimum two, maximum four edges");
    }

    GeomFill_FillingStyle fstyle;
    switch (style) {
        case coons:
            fstyle = GeomFill_CoonsStyle;
            break;
        case curved:
            fstyle = GeomFill_CurvedStyle;
            break;
        default:
            fstyle = GeomFill_StretchStyle;
    }

    Handle(Geom_Surface) aSurface;

    Standard_Real u1, u2;
    if (keepBezier) {
        std::vector<Handle(Geom_BezierCurve)> curves;
        curves.reserve(4);
        for (const auto& e : edges) {
            const TopoDS_Edge& edge = TopoDS::Edge(e.getShape());
            TopLoc_Location heloc;  // this will be output
            Handle(Geom_Curve) c_geom = BRep_Tool::Curve(edge, heloc, u1, u2);
            Handle(Geom_BezierCurve) curve = Handle(Geom_BezierCurve)::DownCast(c_geom);
            if (!curve) {
                break;
            }
            curve->Transform(heloc.Transformation());  // apply original transformation to control points
            curves.push_back(curve);
        }
        if (curves.size() == edges.size()) {
            GeomFill_BezierCurves aSurfBuilder;  // Create Surface Builder

            if (edges.size() == 2) {
                aSurfBuilder.Init(curves[0], curves[1], fstyle);
            }
            else if (edges.size() == 3) {
                aSurfBuilder.Init(curves[0], curves[1], curves[2], fstyle);
            }
            else if (edges.size() == 4) {
                aSurfBuilder.Init(curves[0], curves[1], curves[2], curves[3], fstyle);
            }
            aSurface = aSurfBuilder.Surface();
        }
    }

    if (aSurface.IsNull()) {
        std::vector<Handle(Geom_BSplineCurve)> curves;
        curves.reserve(4);
        for (const auto& e : edges) {
            const TopoDS_Edge& edge = TopoDS::Edge(e.getShape());
            TopLoc_Location heloc;  // this will be output
            Handle(Geom_Curve)
                c_geom = BRep_Tool::Curve(edge, heloc, u1, u2);  // The geometric curve
            Handle(Geom_BSplineCurve)
                bspline = Handle(Geom_BSplineCurve)::DownCast(c_geom);  // Try to get BSpline curve
            if (!bspline.IsNull()) {
                gp_Trsf transf = heloc.Transformation();
                bspline->Transform(transf);  // apply original transformation to control points
                // Store Underlying Geometry
                curves.push_back(bspline);
            }
            else {
                // try to convert it into a B-spline
                BRepBuilderAPI_NurbsConvert mkNurbs(edge);
                TopoDS_Edge nurbs = TopoDS::Edge(mkNurbs.Shape());
                // avoid copying
                TopLoc_Location heloc2;  // this will be output
                Handle(Geom_Curve) c_geom2 = BRep_Tool::Curve(nurbs, heloc2, u1, u2);  // The
                                                                                       // geometric
                                                                                       // curve
                Handle(Geom_BSplineCurve) bspline2 = Handle(Geom_BSplineCurve)::DownCast(
                    c_geom2
                );  // Try to get BSpline curve

                if (!bspline2.IsNull()) {
                    gp_Trsf transf = heloc2.Transformation();
                    bspline2->Transform(transf);  // apply original transformation to control points
                    // Store Underlying Geometry
                    curves.push_back(bspline2);
                }
                else {
                    // BRepBuilderAPI_NurbsConvert failed, try ShapeConstruct_Curve now
                    ShapeConstruct_Curve scc;
                    Handle(Geom_BSplineCurve)
                        spline = scc.ConvertToBSpline(c_geom, u1, u2, Precision::Confusion());
                    if (spline.IsNull()) {
                        throw Standard_Failure(
                            "A curve was not a B-spline and could not be converted into one."
                        );
                    }
                    gp_Trsf transf = heloc2.Transformation();
                    spline->Transform(transf);  // apply original transformation to control points
                    curves.push_back(spline);
                }
            }
        }

        GeomFill_BSplineCurves aSurfBuilder;  // Create Surface Builder

        if (edges.size() == 2) {
            aSurfBuilder.Init(curves[0], curves[1], fstyle);
        }
        else if (edges.size() == 3) {
            aSurfBuilder.Init(curves[0], curves[1], curves[2], fstyle);
        }
        else if (edges.size() == 4) {
            aSurfBuilder.Init(curves[0], curves[1], curves[2], curves[3], fstyle);
        }

        aSurface = aSurfBuilder.Surface();
    }

    BRepBuilderAPI_MakeFace aFaceBuilder;
    Standard_Real v1, v2;
    // transfer surface bounds to face
    aSurface->Bounds(u1, u2, v1, v2);

    aFaceBuilder.Init(aSurface, u1, u2, v1, v2, Precision::Confusion());

    TopoShape aFace(0, Hasher, aFaceBuilder.Face(), getHistoryAlgorithm());

    if (!aFaceBuilder.IsDone()) {
        FC_THROWM(Base::CADKernelError, "Face unable to be constructed");
    }
    if (aFace.isNull()) {
        FC_THROWM(Base::CADKernelError, "Resulting Face is null");
    }

    if (getHistoryAlgorithm() == App::HistoryAlgorithm::V2) {
        // V2 (ops#47): the face is generated from the input edges, and each of its edges and
        // vertices that lies on an input edge or vertex is that element, modified. The face's
        // edges are new shapes, so they are matched by geometry, in the face's index order.
        ShapeMapper mapper;
        for (const auto& faceEdge : aFace.getSubTopoShapes(TopAbs_EDGE)) {
            for (const auto& edge : edges) {
                if (bsplineFaceElementLiesOn(faceEdge.getShape(), edge.getShape())) {
                    mapper.populate(MappingStatus::Modified, edge, {faceEdge});
                }
            }
        }
        for (const auto& faceVertex : aFace.getSubTopoShapes(TopAbs_VERTEX)) {
            for (const auto& edge : edges) {
                for (const auto& vertex : edge.getSubTopoShapes(TopAbs_VERTEX)) {
                    if (bsplineFaceElementLiesOn(faceVertex.getShape(), vertex.getShape())) {
                        mapper.populate(MappingStatus::Modified, vertex, {faceVertex});
                    }
                }
            }
        }
        for (const auto& edge : edges) {
            mapper.populate(MappingStatus::Generated, edge, {aFace});
        }
        return makeShapeWithElementMap(
            aFace.getShape(),
            mapper,
            input,
            op ? op : Part::OpCodes::BSplineFace
        );
    }

    // TODO:  Is this correct?  makeElementBSplineFace is new (there is no corresponding non element
    // version of this operation).  It appears to be reasonable for the BRepBuilderAPI_MakeFace to
    // return more edges than we sent in.  The correspondence between old and  edges is assumed here
    // in resetting the element maps.
    auto newEdges = aFace.getSubTopoShapes(TopAbs_EDGE);
    if (newEdges.size() != edges.size()) {
        FC_WARN("Face edge count mismatch");
    }
    unsigned ind = 0;
    for (auto& edge : newEdges) {
        if (ind < edges.size()) {
            edge.resetElementMap(edges[ind++].elementMap());
        }
    }
    aFace.mapSubElement(newEdges);

    Data::ElementIDRefs sids;
    Data::MappedName edgeName
        = aFace.getMappedName(Data::IndexedName::fromConst("Edge", 1), true, &sids);
    aFace.setElementComboName(
        Data::IndexedName::fromConst("Face", 1),
        {edgeName},
        Part::OpCodes::BSplineFace,
        op,
        &sids
    );
    *this = aFace;
    return *this;
}

/**
 *  Encode and set an element name in the elementMap.  If a hasher is defined, apply it to the name.
 *
 * @param element   The element name(type) that provides 1 one character suffix to the name IF
 * <conditions>.
 * @param names     The subnames to build the name from.  If empty, return the TopoShape MappedName.
 * @param marker    The elementMap name or suffix to start the name with.  If null, use the
 *                  elementMapPrefix.
 * @param op        The op text passed to the element name encoder along with the TopoShape Tag
 * @param _sids     If defined, records the sub ids processed.
 *
 * @return          The encoded, possibly hashed name.
 */
Data::MappedName TopoShape::setElementComboName(
    const Data::IndexedName& element,
    const std::vector<Data::MappedName>& names,
    const char* marker,
    const char* op,
    const Data::ElementIDRefs* _sids
)
{
    if (names.empty()) {
        return Data::MappedName {};
    }
    std::string _marker;
    if (!marker) {
        marker = elementMapPrefix().c_str();
    }
    else if (!boost::starts_with(marker, elementMapPrefix())) {
        _marker = elementMapPrefix() + marker;
        marker = _marker.c_str();
    }
    auto it = names.begin();
    Data::MappedName newName = *it;
    std::ostringstream ss;
    Data::ElementIDRefs sids;
    if (_sids) {
        sids = *_sids;
    }
    if (names.size() == 1) {
        ss << marker;
    }
    else {
        bool first = true;
        ss.str("");
        if (!Hasher) {
            ss << marker;
        }
        ss << '(';
        for (++it; it != names.end(); ++it) {
            if (first) {
                first = false;
            }
            else {
                ss << '|';
            }
            ss << *it;
        }
        ss << ')';
        if (Hasher) {
            sids.push_back(Hasher->getID(ss.str().c_str()));
            ss.str("");
            ss << marker << sids.back().toString();
        }
    }

    ensureElementMap()->encodeElementName(element[0], newName, ss, &sids, Tag, op);
    return elementMap()->setElementName(element, newName, Tag, &sids);
}

std::vector<Data::MappedName> TopoShape::decodeElementComboName(
    const Data::IndexedName& element,
    const Data::MappedName& name,
    const char* marker,
    std::string* postfix
) const
{
    std::vector<Data::MappedName> names;
    if (!element || getHistoryAlgorithm() == App::HistoryAlgorithm::V2) {
        return names;
    }
    if (!marker) {
        marker = "";
    }
    int plen = (int)elementMapPrefix().size();
    int markerLen = strlen(marker);
    int len;
    int pos = name.findTagInElementName(nullptr, &len);
    if (pos < 0) {
        // It is possible to encode combo name without using a tag, e.g.
        // Sketcher object creates wire using edges that are created by itself,
        // so there will be no tag to encode.
        //
        // In this case, just search for the brackets
        len = name.find("(");
        if (len < 0) {
            // No bracket is also possible, if there is only one name in the combo
            pos = len = name.size();
        }
        else {
            pos = name.find(")");
            if (pos < 0) {
                // non closing bracket?
                return {};
            }
            ++pos;
        }
        if (len <= (int)markerLen) {
            return {};
        }
        len -= markerLen + plen;
    }

    if (name.find(elementMapPrefix(), len) != len || name.find(marker, len + plen) != len + plen) {
        return {};
    }

    names.emplace_back(name, 0, len);

    std::string text;
    len += plen + markerLen;
    name.appendToBuffer(text, len, pos - len);

    if (this->Hasher) {
        if (auto id = App::StringID::fromString(names.back().toRawBytes())) {
            if (App::StringIDRef sid = this->Hasher->getID(id)) {
                names.pop_back();
                names.emplace_back(sid);
            }
            else {
                return names;
            }
        }
        if (auto id = App::StringID::fromString(text.c_str())) {
            if (App::StringIDRef sid = this->Hasher->getID(id)) {
                text = sid.dataToText();
            }
            else {
                return names;
            }
        }
    }
    if (text.empty() || text[0] != '(') {
        return names;
    }
    auto endPos = text.rfind(')');
    if (endPos == std::string::npos) {
        return names;
    }

    if (postfix) {
        *postfix = text.substr(endPos + 1);
    }

    text.resize(endPos);
    std::istringstream iss(text.c_str() + 1);
    std::string token;
    while (std::getline(iss, token, '|')) {
        names.emplace_back(token);
    }
    return names;
}

/**
 * Reorient the outer and inner wires of the TopoShape
 *
 * @param innerWiresOutput If this is not a nullptr, then any inner wires processed will be returned
 * in this vector.
 * @param reorient One of NoReorient, Reorient (Outer forward, inner reversed),
 *                 ReorientForward (all forward), or ReorientReversed (all reversed)
 *
 * @return The outer wire, or an empty TopoShape if this isn't a Face, has no Face subShapes, or the
 *         outer wire isn't found.
 */
TopoShape TopoShape::splitWires(std::vector<TopoShape>* innerWiresOutput, SplitWireReorient reorient) const
{
    // ShapeAnalysis::OuterWire() is un-reliable for some reason. OCC source
    // code shows it works by creating face using each wire, and then test using
    // BRepTopAdaptor_FClass2d::PerformInfinitePoint() to check if it is an
    // outbound wire. And practice shows it sometimes returns the incorrect
    // result. Need more investigation. Note that this may be related to
    // unreliable solid face orientation
    // (https://forum.freecad.org/viewtopic.php?p=446006#p445674)
    //
    // Use BrepTools::OuterWire() instead. OCC source code shows it is
    // implemented using simple bound box checking. This should be a
    // reliable method, especially so for a planar face.

    TopoDS_Shape outerWire;

    if (shapeType(true) == TopAbs_FACE) {
        outerWire = BRepTools::OuterWire(TopoDS::Face(_Shape));
    }
    else if (countSubShapes(TopAbs_FACE) == 1) {
        outerWire = BRepTools::OuterWire(TopoDS::Face(getSubShape(TopAbs_FACE, 1)));
    }

    if (outerWire.IsNull()) {
        return TopoShape {getHistoryAlgorithm()};
    }

    TopAbs_Orientation orientOuter, orientInner;
    switch (reorient) {
        case ReorientReversed:
            orientOuter = orientInner = TopAbs_REVERSED;
            break;
        case ReorientForward:
            orientOuter = orientInner = TopAbs_FORWARD;
            break;
        default:
            orientOuter = TopAbs_FORWARD;
            orientInner = TopAbs_REVERSED;
            break;
    }

    auto reorientIfNecessary = [reorient](TopoShape& shape, TopAbs_Orientation orient) {
        if (reorient == NoReorient) {
            return;
        }

        // Special case of single edge wire. Make sure the edge is in the
        // required orientation. This is necessary because BRepFill_OffsetWire
        // has special handling of circular edge offset, which seem to only
        // respect the edge orientation and disregard the wire orientation. The
        // orientation is used to determine whether to shrink or expand.
        if (shape.countSubShapes(TopAbs_EDGE) == 1) {
            TopoDS_Shape edge = shape.getSubShape(TopAbs_EDGE, 1);
            if (edge.Orientation() == orient) {
                if (shape._Shape.Orientation() == orient) {
                    return;
                }
            }
            else {
                edge = edge.Oriented(orient);
            }

            BRepBuilderAPI_MakeWire mkWire(TopoDS::Edge(edge));
            shape.setShape(mkWire.Shape(), false);
        }
        else if (shape._Shape.Orientation() != orient) {
            shape.setShape(shape._Shape.Oriented(orient), false);
        }
    };

    TopoShape outerWireResult {getHistoryAlgorithm()};

    for (auto& wire : getSubTopoShapes(TopAbs_WIRE)) {
        if (wire.getShape().IsSame(outerWire)) {
            outerWireResult = wire;
            reorientIfNecessary(outerWireResult, orientOuter);
            continue;
        }

        if (innerWiresOutput) {
            innerWiresOutput->push_back(wire);
            reorientIfNecessary(innerWiresOutput->back(), orientInner);
        }
    }

    return outerWireResult;
}

bool TopoShape::isLinearEdge() const
{
    if (isNull() || getShape().ShapeType() != TopAbs_EDGE) {
        return false;
    }

    auto tdsEdge = TopoDS::Edge(getShape());
    if (tdsEdge.IsNull()) {
        return false;
    }

    // BRep_Tool::Curve() will transform the returned geometry, so no need to
    // check the shape's placement.
    auto curve = BRepAdaptor_Curve(tdsEdge).Curve().Curve();
    return curve && GeomCurve::isLinear(curve);
}

bool TopoShape::isPlanarFace(double tol) const
{
    if (isNull() || getShape().ShapeType() != TopAbs_FACE) {
        return false;
    }

    return GeomSurface::isPlanar(
        BRepAdaptor_Surface(TopoDS::Face(getShape())).Surface().Surface(),
        nullptr,
        tol
    );
}

// TODO:  Refactor this into two methods.  Totally separate concerns here.
bool TopoShape::linearize(LinearizeFace do_face, LinearizeEdge do_edge)
{
    bool touched = false;
    BRep_Builder builder;
    // Note: changing edge geometry seems to mess up with face (or shell, or solid)
    // Probably need to do some fix afterwards.
    if (do_edge == LinearizeEdge::linearizeEdges) {
        for (auto& edge : getSubTopoShapes(TopAbs_EDGE)) {
            TopoDS_Edge e = TopoDS::Edge(edge.getShape());
            BRepAdaptor_Curve curve(e);
            if (curve.GetType() == GeomAbs_Line || !edge.isLinearEdge()) {
                continue;
            }
            std::unique_ptr<Geometry> geo(
                Geometry::fromShape(e.Located(TopLoc_Location()).Oriented(TopAbs_FORWARD))
            );
            std::unique_ptr<Geometry> gline(static_cast<GeomCurve*>(geo.get())->toLine());
            if (gline) {
                touched = true;
                builder.UpdateEdge(
                    e,
                    Handle(Geom_Curve)::DownCast(gline->handle()),
                    e.Location(),
                    BRep_Tool::Tolerance(e)
                );
            }
        }
    }
    if (do_face == LinearizeFace::linearizeFaces) {
        for (auto& face : getSubTopoShapes(TopAbs_FACE)) {
            TopoDS_Face f = TopoDS::Face(face.getShape());
            BRepAdaptor_Surface surf(f);
            if (surf.GetType() == GeomAbs_Plane || !face.isPlanarFace()) {
                continue;
            }
            std::unique_ptr<Geometry> geo(
                Geometry::fromShape(f.Located(TopLoc_Location()).Oriented(TopAbs_FORWARD))
            );
            std::unique_ptr<Geometry> gplane(static_cast<GeomSurface*>(geo.get())->toPlane());
            if (gplane) {
                touched = true;
                builder.UpdateFace(
                    f,
                    Handle(Geom_Surface)::DownCast(gplane->handle()),
                    f.Location(),
                    BRep_Tool::Tolerance(f)
                );
            }
        }
    }
    return touched;
}

struct MapperFill: Part::TopoShape::Mapper
{
    BRepFill_Generator& maker;
    explicit MapperFill(BRepFill_Generator& maker)
        : maker(maker)
    {}
    const std::vector<TopoDS_Shape>& generated(const TopoDS_Shape& s) const override
    {
        _res.clear();
        try {
            TopTools_ListIteratorOfListOfShape it;
            for (it.Initialize(maker.GeneratedShapes(s)); it.More(); it.Next()) {
                _res.push_back(it.Value());
            }
        }
        catch (const Standard_Failure& e) {
            if (FC_LOG_INSTANCE.isEnabled(FC_LOGLEVEL_LOG)) {
                FC_WARN("Exception on shape mapper: " << e.GetMessageString());
            }
        }
        return _res;
    }
};

const std::vector<TopoDS_Shape>& MapperMaker::modified(const TopoDS_Shape& s) const
{
    _res.clear();
    try {
        TopTools_ListIteratorOfListOfShape it;
        for (it.Initialize(maker.Modified(s)); it.More(); it.Next()) {
            _res.push_back(it.Value());
        }
    }
    catch (const Standard_Failure& e) {
        if (FC_LOG_INSTANCE.isEnabled(FC_LOGLEVEL_LOG)) {
            FC_WARN("Exception on shape mapper: " << e.GetMessageString());
        }
    }
    return _res;
}

const std::vector<TopoDS_Shape>& MapperMaker::generated(const TopoDS_Shape& s) const
{
    _res.clear();
    try {
        TopTools_ListIteratorOfListOfShape it;
        for (it.Initialize(maker.Generated(s)); it.More(); it.Next()) {
            _res.push_back(it.Value());
        }
    }
    catch (const Standard_Failure& e) {
        if (FC_LOG_INSTANCE.isEnabled(FC_LOGLEVEL_LOG)) {
            FC_WARN("Exception on shape mapper: " << e.GetMessageString());
        }
    }
    return _res;
}

MapperHistory::MapperHistory(const Handle(BRepTools_History) & history)
    : history(history)
{}

MapperHistory::MapperHistory(const Handle(BRepTools_ReShape) & reshape)
{
    if (reshape) {
        history = reshape->History();
    }
}

MapperHistory::MapperHistory(ShapeFix_Root& fix)
{
    if (fix.Context()) {
        history = fix.Context()->History();
    }
}

const std::vector<TopoDS_Shape>& MapperHistory::modified(const TopoDS_Shape& s) const
{
    _res.clear();
    try {
        if (history) {
            TopTools_ListIteratorOfListOfShape it;
            for (it.Initialize(history->Modified(s)); it.More(); it.Next()) {
                _res.push_back(it.Value());
            }
        }
    }
    catch (const Standard_Failure& e) {
        if (FC_LOG_INSTANCE.isEnabled(FC_LOGLEVEL_LOG)) {
            FC_WARN("Exception on shape mapper: " << e.GetMessageString());
        }
    }
    return _res;
}

const std::vector<TopoDS_Shape>& MapperHistory::generated(const TopoDS_Shape& s) const
{
    _res.clear();
    try {
        if (history) {
            TopTools_ListIteratorOfListOfShape it;
            for (it.Initialize(history->Generated(s)); it.More(); it.Next()) {
                _res.push_back(it.Value());
            }
        }
    }
    catch (const Standard_Failure& e) {
        if (FC_LOG_INSTANCE.isEnabled(FC_LOGLEVEL_LOG)) {
            FC_WARN("Exception on shape mapper: " << e.GetMessageString());
        }
    }
    return _res;
}

// topo naming counterpart of TopoShape::makeShell()
TopoShape& TopoShape::makeElementShell(bool silent, const char* op, ElementMapPolicy elementMapPolicy)
{
    if (silent) {
        if (isNull()) {
            return *this;
        }

        if (shapeType(true) != TopAbs_COMPOUND) {
            return *this;
        }

        // we need a compound that consists of only faces
        TopExp_Explorer it;
        // no shells
        if (hasSubShape(TopAbs_SHELL)) {
            return *this;
        }

        // no wires outside a face
        it.Init(_Shape, TopAbs_WIRE, TopAbs_FACE);
        if (it.More()) {
            return *this;
        }

        // no edges outside a wire
        it.Init(_Shape, TopAbs_EDGE, TopAbs_WIRE);
        if (it.More()) {
            return *this;
        }

        // no vertexes outside an edge
        it.Init(_Shape, TopAbs_VERTEX, TopAbs_EDGE);
        if (it.More()) {
            return *this;
        }
    }
    else if (!hasSubShape(TopAbs_FACE)) {
        FC_THROWM(Base::CADKernelError, "Cannot make shell without face");
    }

    BRep_Builder builder;
    TopoDS_Shape shape;
    TopoDS_Shell shell;
    builder.MakeShell(shell);

    try {
        for (const auto& face : getSubShapes(TopAbs_FACE)) {
            builder.Add(shell, face);
        }

        Data::ElementMapPtr elementMap;
        if (elementMapPolicy == ElementMapPolicy::Propagate) {
            TopoShape tmp(Tag, Hasher, shell, getHistoryAlgorithm());
            tmp.resetElementMap();
            tmp.mapSubElement(*this, op);
            elementMap = tmp.elementMap();
        }

        shape = shell;
        BRepCheck_Analyzer check(shell);
        if (!check.IsValid()) {
            ShapeUpgrade_ShellSewing sewShell;
            shape = sewShell.ApplySewing(shell);
            // TODO confirm the above won't change OCCT topological naming
        }

        if (shape.IsNull()) {
            if (silent) {
                return *this;
            }
            FC_THROWM(NullShapeException, "Failed to make shell");
        }

        if (shape.ShapeType() != TopAbs_SHELL) {
            if (silent) {
                return *this;
            }
            FC_THROWM(
                Base::CADKernelError,
                "Failed to make shell: unexpected output shape type "
                    << shapeType(shape.ShapeType(), true)
            );
        }

        setShape(shape);
        if (elementMapPolicy == ElementMapPolicy::Drop) {
            dropElementNaming();
        }
        else {
            resetElementMap(elementMap);
        }
    }
    catch (Standard_Failure& e) {
        if (!silent) {
            FC_THROWM(Base::CADKernelError, "Failed to make shell: " << e.GetMessageString());
        }
    }

    return *this;
}

TopoShape& TopoShape::makeElementShellFromWires(
    const std::vector<TopoShape>& wires,
    bool silent,
    const char* op,
    ElementMapPolicy elementMapPolicy
)
{
    BRepFill_Generator maker;
    for (auto& w : wires) {
        if (w.shapeType(silent) == TopAbs_WIRE) {
            maker.AddWire(TopoDS::Wire(w.getShape()));
        }
    }
    if (wires.empty()) {
        if (silent) {
            _Shape.Nullify();
            return *this;
        }
        FC_THROWM(NullShapeException, "No input shapes");
    }
    maker.Perform();
    this->makeShapeWithElementMap(maker.Shell(), MapperFill(maker), wires, op, elementMapPolicy);
    return *this;
}

bool TopoShape::fixSolidOrientation()
{
    if (isNull()) {
        return false;
    }

    if (shapeType() == TopAbs_SOLID) {
        TopoDS_Solid solid = TopoDS::Solid(_Shape);
        MassProperties::orientClosedSolid(solid);
        if (solid.IsEqual(_Shape)) {
            return false;
        }
        setShape(solid, false);
        return true;
    }

    if (shapeType() == TopAbs_COMPOUND || shapeType() == TopAbs_COMPSOLID) {
        auto shapes = getSubTopoShapes();
        bool touched = false;
        for (auto& s : shapes) {
            if (s.fixSolidOrientation()) {
                touched = true;
            }
        }
        if (!touched) {
            return false;
        }

        BRep_Builder builder;
        if (shapeType() == TopAbs_COMPOUND) {
            TopoDS_Compound comp;
            builder.MakeCompound(comp);
            for (auto& s : shapes) {
                if (!s.isNull()) {
                    builder.Add(comp, s.getShape());
                }
            }
            setShape(comp, false);
        }
        else {
            TopoDS_CompSolid comp;
            builder.MakeCompSolid(comp);
            for (auto& s : shapes) {
                if (!s.isNull()) {
                    builder.Add(comp, s.getShape());
                }
            }
            setShape(comp, false);
        }
        return true;
    }

    return false;
}

namespace
{
/** The sliver merge's history (ops#1082), from the Boolean's result as it is with the merge off
 * to the merged shape: a sub-shape the merge replaced is modified into what replaced it, one it
 * removed is gone, and the rest pass unchanged (mapSubElement copies their names). A one-to-one
 * replacement takes its source's names as they are, so the merged shape's elements keep the names
 * they have with the merge off, ordinals included: removing the old side never renames the other
 * pieces of its input edge (review fx1082 r1, F1) */
struct MapperSliverMerge: TopoShape::Mapper
{
    const TopTools_DataMapOfShapeListOfShape& images;
    explicit MapperSliverMerge(const TopTools_DataMapOfShapeListOfShape& images)
        : images(images)
    {}

    const std::vector<TopoDS_Shape>& modified(const TopoDS_Shape& s) const override
    {
        _res.clear();
        if (const TopTools_ListOfShape* now = images.Seek(s)) {
            for (const TopoDS_Shape& image : *now) {
                if (!image.IsSame(s)) {
                    _res.push_back(image);
                }
            }
        }
        return _res;
    }
};

/** A boolean's result with the pieces of one iso curve joined (FreeCAD-CH, ops#1223 E2) */
struct IsoCurveJoin
{
    TopoDS_Shape shape;
    Handle(BRepTools_History) history;  // the joins': the faces rebuilt, each piece modified into its edge
};
IsoCurveJoin joinPiecesOfOneIsoCurve(
    const TopoDS_Shape& shape,
    BRepBuilderAPI_MakeShape& maker,
    const std::vector<Part::TopoShape>& inputs
);

/** The maker's history followed by the joins' (ops#1223 E2): a shape the maker made and the join
 * replaced maps to its replacement, so the joined edge is named from both pieces' sources, as the
 * unsplit edge is named from its own */
struct MapperBooleanJoin: Part::TopoShape::Mapper
{
    BRepBuilderAPI_MakeShape& maker;
    Handle(BRepTools_History) joins;
    MapperBooleanJoin(BRepBuilderAPI_MakeShape& maker, const Handle(BRepTools_History)& joins)
        : maker(maker)
        , joins(joins)
    {}
    void add(const TopoDS_Shape& shape) const
    {
        for (const TopoDS_Shape& s : _res) {
            if (s.IsSame(shape)) {
                return;
            }
        }
        _res.push_back(shape);
    }
    void follow(const TopTools_ListOfShape& made) const
    {
        for (const TopoDS_Shape& shape : made) {
            const TopTools_ListOfShape& next = joins->Modified(shape);
            if (!next.IsEmpty()) {
                for (const TopoDS_Shape& s : next) {
                    add(s);
                }
            }
            else if (!joins->IsRemoved(shape)) {
                add(shape);
            }
        }
    }
    const std::vector<TopoDS_Shape>& modified(const TopoDS_Shape& s) const override
    {
        _res.clear();
        try {
            follow(maker.Modified(s));
            // a shape the boolean kept as it was and the join rebuilt
            for (const TopoDS_Shape& made : joins->Modified(s)) {
                add(made);
            }
        }
        catch (const Standard_Failure& e) {
            if (FC_LOG_INSTANCE.isEnabled(FC_LOGLEVEL_LOG)) {
                FC_WARN("Exception on shape mapper: " << e.GetMessageString());
            }
        }
        return _res;
    }
    const std::vector<TopoDS_Shape>& generated(const TopoDS_Shape& s) const override
    {
        _res.clear();
        try {
            follow(maker.Generated(s));
        }
        catch (const Standard_Failure& e) {
            if (FC_LOG_INSTANCE.isEnabled(FC_LOGLEVEL_LOG)) {
                FC_WARN("Exception on shape mapper: " << e.GetMessageString());
            }
        }
        return _res;
    }
};
}  // namespace

namespace
{
/** Whether element \a index of \a type of \a input holds a bare match name: one `MLN` section
 * without the index flag, the form the solver's retired-id rule (I-C5, ElementSolver.cpp) acts on.
 * A boolean's face or edge with one source takes the source's name as it is, so the image of such
 * a source would break as "retired" once its producer gives it a fresh id, where the edge-built
 * name still reaches a warned guess (ListSwapTwinsThickenA cA, ops#1460) */
bool isMatchNamed(const TopoShape& input, TopAbs_ShapeEnum type, int index)
{
    const Data::MappedName name = input.getMappedName(
        Data::IndexedName::fromConst(TopoShape::shapeName(type).c_str(), index)
    );
    if (!name) {
        return false;
    }
    const auto& sections = name.getDecodedMappedName();
    return sections.size() == 1 && sections.front().opCode == matchOpCode
        && !sections.front().hasMapperFlag(Data::MAPPER_FLAG_INDEX);
}
}  // namespace

MapperOrphanFaces::MapperOrphanFaces(
    const TopoShape::Mapper& inner,
    const std::vector<TopoShape>& inputs,
    const TopoDS_Shape& result,
    const std::function<bool(const TopoDS_Shape&)>& isDeleted,
    bool toolsReversed,
    const TopoDS_Shape& unjoined
)
    : inner(inner)
{
    matchOrphanFaces(inputs, result, isDeleted, toolsReversed);
    matchOrphanEdges(inputs, result, isDeleted, unjoined);
}

void MapperOrphanFaces::matchOrphanFaces(
    const std::vector<TopoShape>& inputs,
    const TopoDS_Shape& result,
    const std::function<bool(const TopoDS_Shape&)>& isDeleted,
    bool toolsReversed
)
{
    TopTools_IndexedMapOfShape resultFaces;
    TopExp::MapShapes(result, TopAbs_FACE, resultFaces);
    if (resultFaces.IsEmpty()) {
        return;
    }
    // Claimed before naming starts: the naming goes input by input, so a later input's history
    // isn't known when an earlier input's faces are named
    std::vector<bool> claimed(resultFaces.Extent() + 1, false);
    struct Orphan
    {
        TopoDS_Face face;
        size_t input;
        bool matchNamed;
    };
    std::vector<Orphan> orphans;
    TopTools_MapOfShape seen;
    try {
        for (size_t i = 0; i < inputs.size(); ++i) {
            TopTools_IndexedMapOfShape faces;
            TopExp::MapShapes(inputs[i].getShape(), TopAbs_FACE, faces);
            for (int j = 1; j <= faces.Extent(); ++j) {
                const TopoDS_Shape& face = faces(j);
                if (const int at = resultFaces.FindIndex(face)) {
                    claimed[at] = true;
                    continue;
                }
                const std::vector<TopoDS_Shape> made = inner.modified(face);
                for (const TopoDS_Shape& image : made) {
                    if (const int at = resultFaces.FindIndex(image)) {
                        claimed[at] = true;
                    }
                }
                if (made.empty() && seen.Add(face) && !isDeleted(face)) {
                    orphans.push_back({TopoDS::Face(face), i, isMatchNamed(inputs[i], TopAbs_FACE, j)});
                }
            }
        }
        if (orphans.empty()) {
            return;
        }
        Handle(IntTools_Context) context = new IntTools_Context;
        // Per unclaimed result face, the orphans it can be the image of
        std::map<int, std::vector<size_t>> owners;
        for (size_t o = 0; o < orphans.size(); ++o) {
            const TopoDS_Face& source = orphans[o].face;
            TopLoc_Location sourceAt;
            const Handle(Geom_Surface) surface = BRep_Tool::Surface(source, sourceAt);
            if (surface.IsNull()) {
                continue;
            }
            Bnd_Box box;
            BRepBndLib::Add(source, box);
            const bool reversed = toolsReversed && orphans[o].input > 0;
            for (int at = 1; at <= resultFaces.Extent(); ++at) {
                if (claimed[at]) {
                    continue;
                }
                const TopoDS_Face& face = TopoDS::Face(resultFaces(at));
                TopLoc_Location faceAt;
                if (BRep_Tool::Surface(face, faceAt) != surface || !faceAt.IsEqual(sourceAt)) {
                    continue;
                }
                // The same surface and location: one side of it, the same parameters
                if ((face.Orientation() == source.Orientation()) == reversed) {
                    continue;
                }
                gp_Pnt point;
                gp_Pnt2d uv;
                if (BOPTools_AlgoTools3D::PointInFace(face, point, uv, context) != 0 || box.IsOut(point)) {
                    continue;
                }
                if (context->FClass2d(source).Perform(uv) != TopAbs_IN) {
                    continue;
                }
                owners[at].push_back(o);
            }
        }
        for (const auto& [at, candidates] : owners) {
            size_t first = candidates.front();
            int ties = 0;
            for (size_t o : candidates) {
                if (orphans[o].input < orphans[first].input) {
                    first = o;
                    ties = 0;
                }
                else if (o != first && orphans[o].input == orphans[first].input) {
                    ++ties;
                }
            }
            if (ties) {
                continue;
            }
            // It owns the face, so no other orphan takes it, but its name isn't handed on
            if (orphans[first].matchNamed) {
                continue;
            }
            // In the result's order: the images' numbers follow it
            const TopoDS_Shape& source = orphans[first].face;
            if (!images.IsBound(source)) {
                images.Bind(source, TopTools_ListOfShape());
            }
            images.ChangeFind(source).Append(resultFaces(at));
            ++count;
            FC_LOG("boolean face " << at << " gets a second name from input " << orphans[first].input
                                   << "'s face without history");
        }
    }
    catch (const Standard_Failure& e) {
        FC_LOG("Faces without history not matched: " << e.GetMessageString());
        images.Clear();
        count = 0;
    }
}

namespace
{
/// Whether the range [f, l] of a curve lies inside [F, L] of the same curve, with \a period (0:
/// not periodic) and the parameter tolerance \a eps (ops#1460)
bool rangeInside(double F, double L, double f, double l, double period, double eps)
{
    if (period > 0.0) {
        if (L - F >= period - eps) {
            // A closed source: every piece of the curve not longer than it
            return l - f <= period + eps;
        }
        const double k = std::floor((f - (F - eps)) / period);
        f -= k * period;
        l -= k * period;
    }
    return f >= F - eps && l <= L + eps;
}

/// Whether \a edge lies on \a source's curve inside its range: its ends and its midpoint
/// project onto it within the two edges' tolerances (ops#1460 K3)
bool liesOnEdge(const TopoDS_Edge& edge, const TopoDS_Edge& source, const Bnd_Box& sourceBox)
{
    double F = 0.0;
    double L = 0.0;
    const Handle(Geom_Curve) curve = BRep_Tool::Curve(source, F, L);  // located
    if (curve.IsNull()) {
        return false;
    }
    const double tolerance = std::max(BRep_Tool::Tolerance(source), BRep_Tool::Tolerance(edge))
        + Precision::Confusion();
    BRepAdaptor_Curve along(edge);
    const double f = along.FirstParameter();
    const double l = along.LastParameter();
    for (double t : {f, 0.5 * (f + l), l}) {
        const gp_Pnt point = along.Value(t);
        if (sourceBox.IsOut(point)) {
            return false;
        }
        GeomAPI_ProjectPointOnCurve project(point, curve, F, L);
        if (project.NbPoints() == 0 || project.LowerDistance() > tolerance) {
            return false;
        }
    }
    return true;
}
}  // namespace

void MapperOrphanFaces::matchOrphanEdges(
    const std::vector<TopoShape>& inputs,
    const TopoDS_Shape& result,
    const std::function<bool(const TopoDS_Shape&)>& isDeleted,
    const TopoDS_Shape& unjoined
)
{
    TopTools_IndexedMapOfShape resultEdges;
    TopExp::MapShapes(result, TopAbs_EDGE, resultEdges);
    if (resultEdges.IsEmpty()) {
        return;
    }
    // Edges a join rebuilt (ops#1223 E2) come from no input's history: never an orphan's image
    // (skeptic K5)
    TopTools_IndexedMapOfShape boolEdges;
    if (!unjoined.IsNull()) {
        TopExp::MapShapes(unjoined, TopAbs_EDGE, boolEdges);
    }
    // Only edges bounding a face the face pass matched (Tier F, ops#1460: FourToThreeArcs, Turn90)
    TopTools_IndexedMapOfShape facePassEdges;
    for (TopTools_DataMapIteratorOfDataMapOfShapeListOfShape it(images); it.More(); it.Next()) {
        for (const TopoDS_Shape& face : it.Value()) {
            TopExp::MapShapes(face, TopAbs_EDGE, facePassEdges);
        }
    }
    if (facePassEdges.IsEmpty()) {
        return;
    }
    TopTools_DataMapOfShapeListOfShape found;
    int made = 0;
    try {
        // Claimed before naming starts, as for faces: an input edge in the result as it is, and
        // every edge in any input element's Modified or Generated list (a face's Generated list
        // holds its section edges)
        std::vector<bool> claimed(resultEdges.Extent() + 1, false);
        struct Orphan
        {
            TopoDS_Edge edge;
            size_t input;
            bool matchNamed;
        };
        std::vector<Orphan> orphans;
        TopTools_MapOfShape seen;
        const auto claim = [&](const std::vector<TopoDS_Shape>& shapes) {
            for (const TopoDS_Shape& shape : shapes) {
                if (const int at = resultEdges.FindIndex(shape)) {
                    claimed[at] = true;
                }
            }
        };
        for (size_t i = 0; i < inputs.size(); ++i) {
            for (TopAbs_ShapeEnum kind : {TopAbs_VERTEX, TopAbs_EDGE, TopAbs_FACE}) {
                TopTools_IndexedMapOfShape elements;
                TopExp::MapShapes(inputs[i].getShape(), kind, elements);
                for (int j = 1; j <= elements.Extent(); ++j) {
                    const TopoDS_Shape& element = elements(j);
                    bool kept = false;
                    if (kind == TopAbs_EDGE) {
                        if (const int at = resultEdges.FindIndex(element)) {
                            claimed[at] = true;
                            kept = true;
                        }
                    }
                    const std::vector<TopoDS_Shape> modifiedImages = inner.modified(element);
                    claim(modifiedImages);
                    claim(inner.generated(element));
                    if (kind != TopAbs_EDGE || kept || !modifiedImages.empty() || !seen.Add(element)) {
                        continue;
                    }
                    const TopoDS_Edge& edge = TopoDS::Edge(element);
                    if (BRep_Tool::Degenerated(edge) || isDeleted(edge)) {
                        continue;
                    }
                    orphans.push_back({edge, i, isMatchNamed(inputs[i], TopAbs_EDGE, j)});
                }
            }
        }
        if (orphans.empty()) {
            return;
        }
        // The result edges' boxes, each computed once, at its first use
        std::vector<std::optional<Bnd_Box>> edgeBoxes(resultEdges.Extent() + 1);
        // Per unclaimed result edge, the orphans it can be the image of
        std::map<int, std::vector<size_t>> owners;
        for (size_t o = 0; o < orphans.size(); ++o) {
            const TopoDS_Edge& source = orphans[o].edge;
            TopLoc_Location sourceAt;
            double F = 0.0;
            double L = 0.0;
            const Handle(Geom_Curve) curve = BRep_Tool::Curve(source, sourceAt, F, L);
            if (curve.IsNull()) {
                continue;
            }
            const double period = curve->IsPeriodic() ? curve->Period() : 0.0;
            // Every result edge on the source's curve inside its range, claimed or not: a source
            // with more than one is split, and a piece named as the whole edge would be wrong
            // (skeptic K3; the single-image narrowing)
            int pieces = 0;
            int image = 0;
            for (int at = 1; at <= resultEdges.Extent() && pieces < 2; ++at) {
                const TopoDS_Edge& edge = TopoDS::Edge(resultEdges(at));
                TopLoc_Location edgeAt;
                double f = 0.0;
                double l = 0.0;
                const Handle(Geom_Curve) on = BRep_Tool::Curve(edge, edgeAt, f, l);
                if (on != curve || !edgeAt.IsEqual(sourceAt)
                    || !rangeInside(F, L, f, l, period, Precision::PConfusion())) {
                    continue;
                }
                ++pieces;
                image = at;
            }
            if (pieces != 1 || claimed[image] || !facePassEdges.Contains(resultEdges(image))
                || (!boolEdges.IsEmpty() && !boolEdges.Contains(resultEdges(image)))) {
                continue;
            }
            // A piece on another curve (a common block carrying another input's curve, a
            // section edge) also lies on the source: split, left to the edge-built names
            Bnd_Box box;
            BRepBndLib::Add(source, box);
            box.Enlarge(BRep_Tool::Tolerance(source) + Precision::Confusion());
            bool split = false;
            for (int at = 1; at <= resultEdges.Extent() && !split; ++at) {
                if (at == image) {
                    continue;
                }
                const TopoDS_Edge& edge = TopoDS::Edge(resultEdges(at));
                double f = 0.0;
                double l = 0.0;
                if (BRep_Tool::Degenerated(edge) || BRep_Tool::Curve(edge, f, l).IsNull()) {
                    continue;
                }
                std::optional<Bnd_Box>& edgeBox = edgeBoxes[at];
                if (!edgeBox) {
                    BRepBndLib::Add(edge, edgeBox.emplace());
                }
                if (box.IsOut(*edgeBox)) {
                    continue;
                }
                split = liesOnEdge(edge, source, box);
            }
            if (!split) {
                owners[image].push_back(o);
            }
        }
        for (const auto& [at, candidates] : owners) {
            size_t first = candidates.front();
            int ties = 0;
            for (size_t o : candidates) {
                if (orphans[o].input < orphans[first].input) {
                    first = o;
                    ties = 0;
                }
                else if (o != first && orphans[o].input == orphans[first].input) {
                    ++ties;
                }
            }
            if (ties) {
                continue;
            }
            // It owns the edge, so no other orphan takes it, but its name isn't handed on
            if (orphans[first].matchNamed) {
                continue;
            }
            TopTools_ListOfShape one;
            one.Append(resultEdges(at));
            found.Bind(orphans[first].edge, one);
            ++made;
            FC_LOG("boolean edge " << at << " gets a second name from input " << orphans[first].input
                                   << "'s edge without history");
        }
    }
    catch (const Standard_Failure& e) {
        // Only the edges: the faces matched above stay (skeptic K7)
        FC_LOG("Edges without history not matched: " << e.GetMessageString());
        return;
    }
    for (TopTools_DataMapIteratorOfDataMapOfShapeListOfShape it(found); it.More(); it.Next()) {
        images.Bind(it.Key(), it.Value());
    }
    edgeCount = made;
}

const std::vector<TopoDS_Shape>& MapperOrphanFaces::modified(const TopoDS_Shape& s) const
{
    return inner.modified(s);
}

std::vector<TopoDS_Shape> MapperOrphanFaces::imagesOf(const TopoDS_Shape& s) const
{
    std::vector<TopoDS_Shape> res;
    if (const TopTools_ListOfShape* found = images.Seek(s)) {
        res.assign(found->begin(), found->end());
    }
    return res;
}

const std::vector<TopoDS_Shape>& MapperOrphanFaces::generated(const TopoDS_Shape& s) const
{
    return inner.generated(s);
}

const std::vector<TopoDS_Shape>& MapperOrphanFaces::projected(const TopoDS_Shape& s) const
{
    return inner.projected(s);
}

namespace
{
/// \a maker's result, named by \a inner, with second names for the faces and edges OCCT left
/// without history (ops#1303, ops#1506)
TopoShape& makeBooleanNamed(
    TopoShape& result,
    const TopoDS_Shape& shape,
    const TopoShape::Mapper& inner,
    BRepAlgoAPI_BooleanOperation& maker,
    const std::vector<TopoShape>& inputs,
    const char* op,
    ElementMapPolicy elementMapPolicy
)
{
    const MapperOrphanFaces mapper(
        inner,
        inputs,
        shape,
        [&maker](const TopoDS_Shape& s) { return maker.IsDeleted(s) != Standard_False; },
        maker.Operation() == BOPAlgo_CUT,
        shape.IsSame(maker.Shape()) ? TopoDS_Shape() : maker.Shape()
    );
    return result.makeShapeWithElementMap(shape, mapper, inputs, op, elementMapPolicy);
}
}  // namespace

TopoShape& makeElementBooleanResult(
    TopoShape& result,
    BRepAlgoAPI_BooleanOperation& maker,
    const std::vector<TopoShape>& inputs,
    const char* op,
    ElementMapPolicy elementMapPolicy
)
{
    // Joined before the naming, so the edge is named as the unsplit edge of a neighbouring size
    IsoCurveJoin join;
    try {
        join = joinPiecesOfOneIsoCurve(maker.Shape(), maker, inputs);
    }
    catch (const Standard_Failure& e) {
        FC_LOG("The join of split iso curves failed: " << e.GetMessageString());
        join = IsoCurveJoin();
    }
    if (join.history.IsNull()) {
        return makeBooleanNamed(result, maker.Shape(), MapperMaker(maker), maker, inputs, op, elementMapPolicy);
    }
    return makeBooleanNamed(
        result,
        join.shape,
        MapperBooleanJoin(maker, join.history),
        maker,
        inputs,
        op,
        elementMapPolicy
    );
}

TopoShape& TopoShape::makeElementBoolean(
    const char* maker,
    const TopoShape& shape,
    const char* op,
    double tolerance,
    ElementMapPolicy elementMapPolicy
)
{
    return makeElementBoolean(maker, std::vector<TopoShape>(1, shape), op, tolerance, elementMapPolicy);
}


// TODO: Refactor this so that each OpCode type is a separate method to reduce size
TopoShape& TopoShape::makeElementBoolean(
    const char* maker,
    const std::vector<TopoShape>& shapes,
    const char* op,
    double tolerance,
    ElementMapPolicy elementMapPolicy,
    BooleanInputCheck inputCheck,
    bool* inputsValid,
    BooleanSliverMerge sliverMerge
)
{
    if (inputsValid) {
        *inputsValid = false;
    }
    if (!maker) {
        FC_THROWM(Base::CADKernelError, "no maker");
    }

    if (shapes.empty()) {
        FC_THROWM(NullShapeException, "Null shape");
    }

    if (Base::Sequencer().wasCanceled()) {
        FC_THROWM(Base::CADKernelError, "User aborted");
    }

    if (!op) {
        op = maker;
    }

    if (strcmp(maker, Part::OpCodes::Compound) == 0) {
        return makeElementCompound(
            shapes,
            op,
            SingleShapeCompoundCreationPolicy::returnShape,
            elementMapPolicy
        );
    }
    else if (boost::starts_with(maker, Part::OpCodes::Face)) {
        std::string prefix(Part::OpCodes::Face);
        prefix += '.';
        const char* face_maker = 0;
        if (boost::starts_with(maker, prefix)) {
            face_maker = maker + prefix.size();
        }
        return makeElementFace(shapes, op, face_maker, nullptr, elementMapPolicy);
    }
    else if (strcmp(maker, Part::OpCodes::Wire) == 0) {
        return makeElementWires(
            shapes,
            op,
            0.0,
            ConnectionPolicy::mergeWithTolerance,
            nullptr,
            elementMapPolicy
        );
    }
    else if (strcmp(maker, Part::OpCodes::Compsolid) == 0) {
        BRep_Builder builder;
        TopoDS_CompSolid Comp;
        builder.MakeCompSolid(Comp);
        for (auto& s : shapes) {
            if (!s.isNull()) {
                builder.Add(Comp, s.getShape());
            }
        }
        setShape(Comp);
        if (elementMapPolicy == ElementMapPolicy::Drop) {
            dropElementNaming();
        }
        else {
            mapSubElement(shapes, op);
        }
        return *this;
    }

    if (strcmp(maker, Part::OpCodes::Pipe) == 0) {
        if (shapes.size() != 2) {
            FC_THROWM(Base::CADKernelError, "Sweep needs a spine and a shape");
        }
        if (shapes[0].isNull() || shapes[1].isNull()) {
            FC_THROWM(Base::CADKernelError, "Cannot sweep with empty spine or empty shape");
        }
        if (shapes[0].getShape().ShapeType() != TopAbs_WIRE) {
            FC_THROWM(Base::CADKernelError, "Spine shape is not a wire");
        }
        BRepOffsetAPI_MakePipe mkPipe(TopoDS::Wire(shapes[0].getShape()), shapes[1].getShape());
        return makeElementShape(mkPipe, shapes, op, elementMapPolicy);
    }

    if (strcmp(maker, Part::OpCodes::Shell) == 0) {
        BRep_Builder builder;
        TopoDS_Shell shell;
        builder.MakeShell(shell);
        for (auto& s : shapes) {
            builder.Add(shell, s.getShape());
        }
        setShape(shell);
        if (elementMapPolicy == ElementMapPolicy::Drop) {
            dropElementNaming();
        }
        else {
            mapSubElement(shapes, op);
        }
        BRepCheck_Analyzer check(shell);
        if (!check.IsValid()) {
            ShapeUpgrade_ShellSewing sewShell;
            setShape(sewShell.ApplySewing(shell), false);
            // TODO: confirm the above won't change OCCT topological naming
            if (elementMapPolicy == ElementMapPolicy::Drop) {
                dropElementNaming();
            }
        }
        return *this;
    }

    if (strcmp(maker, Part::OpCodes::Xor) == 0) {
        return makeElementXor(shapes, op, tolerance, elementMapPolicy);
    }

    bool buildShell = true;

    std::vector<TopoShape> _shapes;
    // How many of the inputs come from the first argument: all of its parts when Fuse expands it
    int firstArgumentInputs = 1;
    if (strcmp(maker, Part::OpCodes::Fuse) == 0) {
        for (auto it = shapes.begin(); it != shapes.end(); ++it) {
            auto& s = *it;
            if (s.isNull()) {
                if (it == shapes.begin()) {
                    return *this;  // Compatible with pre-TNP allowing <null shape>.fuse() behavior
                }
                FC_THROWM(NullShapeException, "Null input shape");
            }
            if (s.shapeType() == TopAbs_COMPOUND) {
                if (_shapes.empty()) {
                    _shapes.insert(_shapes.end(), shapes.begin(), it);
                }
                expandCompound(s, _shapes);
                if (it == shapes.begin()) {
                    firstArgumentInputs = static_cast<int>(_shapes.size());
                }
            }
            else if (_shapes.size()) {
                _shapes.push_back(s);
            }
        }
    }
    else if (strcmp(maker, Part::OpCodes::Cut) == 0 || strcmp(maker, Part::OpCodes::Common) == 0) {
        for (unsigned i = 1; i < shapes.size(); ++i) {
            auto& s = shapes[i];
            if (s.isNull()) {
                FC_THROWM(NullShapeException, "Null input shape");
            }
            if (s.shapeType() == TopAbs_COMPOUND) {
                if (_shapes.empty()) {
                    _shapes.insert(_shapes.end(), shapes.begin(), shapes.begin() + i);
                }
                const auto sizeBeforeExpansion = _shapes.size();
                expandCompound(s, _shapes);
                if (strcmp(maker, Part::OpCodes::Common) == 0
                    && _shapes.size() == sizeBeforeExpansion) {
                    _shapes.push_back(s);
                }
            }
            else if (_shapes.size()) {
                _shapes.push_back(s);
            }
        }
    }

    if (tolerance != 0.0 && _shapes.empty()) {
        _shapes = shapes;
    }

    const auto& inputs = _shapes.size() ? _shapes : shapes;
    if (inputs.empty()) {
        FC_THROWM(NullShapeException, "Null input shape");
    }
    if (inputs.size() == 1) {
        *this = inputs[0];
        if (elementMapPolicy == ElementMapPolicy::Drop) {
            dropElementNaming();
        }
        if (shapes.size() == 1) {
            // _shapes has fewer items than shapes due to compound expansion.
            // Only warn if the caller passes one shape.
            FC_WARN("Boolean operation with only one shape input");
        }
        return *this;
    }

    // Shared with the worker that builds it, which may outlive this call (kernel safety S1)
    std::shared_ptr<BRepAlgoAPI_BooleanOperation> mk;
    if (strcmp(maker, Part::OpCodes::Fuse) == 0) {
        mk.reset(new FCBRepAlgoAPI_Fuse);
    }
    else if (strcmp(maker, Part::OpCodes::Cut) == 0) {
        mk.reset(new FCBRepAlgoAPI_Cut);
    }
    else if (strcmp(maker, Part::OpCodes::Common) == 0) {
        mk.reset(new FCBRepAlgoAPI_Common);
    }
    else if (strcmp(maker, Part::OpCodes::Section) == 0) {
        mk.reset(new FCBRepAlgoAPI_Section);
        buildShell = false;
    }
    else {
        FC_THROWM(Base::CADKernelError, "Unknown maker");
    }

    TopTools_ListOfShape shapeArguments, shapeTools;

    std::vector<TopoShape> fixedInputs = inputs;

    KernelBudget::StepTimer inputCheckStep("boolean.make.inputCheck");
    // The inputs' check runs on a worker under the feature's time limit (kernel safety S1)
    // Read before the check: a repair on any thread after it voids the notes taken below (ops#1463 B)
    const unsigned long repairsBeforeCheck = KernelBudget::validFacesGeneration();
    std::vector<TopoDS_Shape> toCheck;
    std::vector<std::size_t> checked;
    for (std::size_t k = 0; k < fixedInputs.size(); ++k) {
        if (fixedInputs[k].isNull()) {
            FC_THROWM(NullShapeException, "Null input shape");
        }
        // A first argument the caller vouches for isn't checked (ops#310): the check is a full
        // BRepCheck_Analyzer, and a PartDesign feature's base can be the output of its own boolean
        const bool vouchedFor = inputCheck == BooleanInputCheck::Tools
            && static_cast<int>(k) < firstArgumentInputs;
        if (!vouchedFor) {
            // An exact copy: an abandoned check reads nothing the document changes, and a valid
            // input checks valid (BRepBuilderAPI_Copy's copy of a valid face can fail, kernel-4)
            toCheck.push_back(KernelBudget::exactCopy(fixedInputs[k].getShape()));
            checked.push_back(k);
        }
    }
    auto validity = std::make_shared<std::vector<char>>(toCheck.size(), 1);
    if (!toCheck.empty()) {
        KernelBudget::run(
            "The check of the boolean's inputs",
            [toCheck, validity](const Message_ProgressRange& /*range*/) {
                for (std::size_t k = 0; k < toCheck.size(); ++k) {
                    (*validity)[k] = KernelBudget::checkValid(toCheck[k]) ? 1 : 0;
                }
            }
        );
    }
    bool allValid = true;
    for (std::size_t k = 0; k < checked.size(); ++k) {
        if (!(*validity)[k]) {
            allValid = false;
            // Whether an input needs the repair can hang on its last digits (a sketch solved again
            // from its last solution): the faces the repair leaves as they were keep their names,
            // else the edges they make here change theirs (ops#1552)
            TopoShape& input = fixedInputs[checked[k]];
            if (elementMapPolicy != ElementMapPolicy::Drop && input.hasElementMap()
                && input.getHistoryAlgorithm() == App::HistoryAlgorithm::V2) {
                TopoShape before(input.Tag, input.Hasher, input.getHistoryAlgorithm());
                before.makeElementCopy(input);
                fixKeepingNames(input, before);
            }
            else {
                input.fix();
            }
        }
    }

    inputCheckStep.stop();
    int i = -1;
    for (auto& shape : fixedInputs) {
        if (++i == 0) {
            shapeArguments.Append(shape.getShape());
        }
        else {
            shapeTools.Append(shape.getShape());
        }
    }

    mk->SetRunParallel(Standard_True);
    OSD_Parallel::SetUseOcctThreads(Standard_True);

    mk->SetArguments(shapeArguments);
    mk->SetTools(shapeTools);
    if (tolerance > 0.0) {
        mk->SetFuzzyValue(tolerance);
    }
    else if (tolerance < 0.0) {
        FCBRepAlgoAPIHelper::setAutoFuzzy(mk.get());
    }
    // On a worker under the feature's time limit, with Esc (kernel safety S1): the range carries
    // the cancel, which OCCT reads at its few checks
    const char* what = strcmp(maker, Part::OpCodes::Cut) == 0 ? "The cut"
        : strcmp(maker, Part::OpCodes::Common) == 0           ? "The intersection"
        : strcmp(maker, Part::OpCodes::Section) == 0          ? "The section"
                                                              : "The fuse";
    // It reads its inputs in place: after a timeout it is waited for until OCCT reads the cancel
    KernelBudget::StepTimer buildStep("boolean.make.build");
    KernelBudget::run(
        what,
        [mk](const Message_ProgressRange& range) { mk->Build(range); },
        KernelBudget::Inputs::Shared
    );
    buildStep.stop();
    KernelBudget::StepTimer afterStep("boolean.make.heal");
    if (Base::Sequencer().wasCanceled()) {
        FC_THROWM(Base::CADKernelError, "User aborted");
    }
    FCBRepAlgoAPIHelper::checkLostTools(mk.get());
    if (mk->Shape().IsNull()) {
        // Say why: OCCT's own report, not the "Null shape" of the element map below
        std::ostringstream report;
        if (mk->HasErrors()) {
            mk->DumpErrors(report);
        }
        std::string reason = report.str();
        while (!reason.empty() && std::isspace(static_cast<unsigned char>(reason.back()))) {
            reason.pop_back();
        }
        FC_THROWM(
            Base::CADKernelError,
            what << " failed" << (reason.empty() ? std::string() : ": " + reason)
        );
    }
    if (buildShell && healSliverCornersEnabled()) {
        // The corners the Boolean left open beside a sliver (ops#640, on by default). In place,
        // on its new sub-shapes: the maker's history still names the same shapes
        healSliverCorners(mk->Shape(), fixedInputs);
    }
    SpotFaces spots;
    if (buildShell && strcmp(maker, Part::OpCodes::Fuse) == 0) {
        // The corner triangles a fuse leaves where its inputs miss by a hair (ops#1223 E1): one
        // vertex, as in Onshape. In place, on new sub-shapes, as above
        const SpotFaceMode spotMode = spotFacesMode();
        if (spotMode != SpotFaceMode::Off) {
            spots = removeSpotFaces(mk->Shape(), fixedInputs, spotMode == SpotFaceMode::LogOnly);
        }
    }
    // The faces Onshape's Boolean never makes, between two sides crossing within a few micrometres
    // (ops#1082, off by default): named once, from the Boolean's history and the merge's
    afterStep.stop();
    KernelBudget::StepTimer namingStep("boolean.make.naming");
    SliverMerge sliverMerged;
    bool sliverMergeRan = false;
    if (buildShell && sliverMerge == BooleanSliverMerge::Feature
        && (strcmp(maker, Part::OpCodes::Fuse) == 0 || strcmp(maker, Part::OpCodes::Cut) == 0
            || strcmp(maker, Part::OpCodes::Common) == 0)
        && mergeTolerantSliversEnabled()) {
        // It grows the inputs' vertices' tolerances in place: their faces aren't noted below
        sliverMergeRan = true;
        sliverMerged = mergeTolerantSlivers(mk->Shape(), fixedInputs, *mk);
    }
    if (!sliverMerged.shape.IsNull()) {
        // Named as with the merge off, then carried through the merge: every element the merge
        // leaves or replaces one to one keeps that name (review fx1082 r1, F1)
        TopoShape unmerged(Tag, Hasher);
        makeBooleanNamed(unmerged, mk->Shape(), MapperMaker(*mk), *mk, fixedInputs, op, elementMapPolicy);
        makeShapeWithElementMap(
            sliverMerged.shape,
            MapperSliverMerge(sliverMerged.images),
            {unmerged},
            op,
            elementMapPolicy
        );
    }
    else if (buildShell) {
        // The split iso curves joined (ops#1223 E2); not after a sliver merge, whose images are
        // the unjoined result's
        makeElementBooleanResult(*this, *mk, fixedInputs, op, elementMapPolicy);
    }
    else {
        makeElementShape(*mk, fixedInputs, op, elementMapPolicy);
    }
    if (!spots.corners.empty()) {
        // An input's vertex a spot went into: a new one, the same point with the reach the
        // merged edges need, takes its place; the input keeps its own. Same order, same names
        setShape(withSpotCorners(getShape(), spots), false);
    }

    namingStep.stop();
    KernelBudget::StepTimer shellStep("boolean.make.shell");
    if (buildShell) {
        makeElementShell(true, nullptr, elementMapPolicy);
    }
    shellStep.stop();
    if (!sliverMerged.shape.IsNull()) {
        // For PartDesign's volume check, which integrates the Boolean's own faces in place of
        // the merged ones (OCCT integrates those short: notes/sliver-merge-1082.md section 27)
        recordSliverMerge(sliverMerged, mk->Shape(), getShape());
    }
    // The checked inputs' faces, for the result check (ops#1463 B): only where none was repaired
    // (a repair changes what it reads, which can share edges with another input) and no sliver
    // merge ran; on this thread, after every run() above has returned
    if (allValid && !sliverMergeRan) {
        for (std::size_t k : checked) {
            KernelBudget::noteValidFaces(fixedInputs[k].getShape(), repairsBeforeCheck);
        }
    }
    if (inputsValid) {
        *inputsValid = allValid;
    }
    return *this;
}

bool TopoShape::isSame(const Data::ComplexGeoData& _other) const
{
    if (!_other.isDerivedFrom<TopoShape>()) {
        return false;
    }

    const auto& other = static_cast<const TopoShape&>(_other);
    return Tag == other.Tag && Hasher == other.Hasher && _Shape.IsEqual(other._Shape);
}

long TopoShape::isElementGenerated(Data::MappedName& _name, int depth) const
{
    const App::HistoryAlgorithm& historyAlgo = getHistoryAlgorithm();

    if (historyAlgo == App::HistoryAlgorithm::V1) {
        long res = 0;
        long tag = 0;
        traceElement(_name, [&](const Data::MappedName& name, int offset, long tag2, long) {
            (void)offset;
            if (tag2 < 0) {
                tag2 = -tag2;
            }
            if (tag && tag2 != tag) {
                if (--depth < 1) {
                    return true;
                }
            }
            tag = tag2;
            if (depth == 1 && name.startsWith(genPostfix(), offset)) {
                res = tag;
                return true;
            }
            return false;
        });

        return res;
    }
    else if (historyAlgo == App::HistoryAlgorithm::V2) {
        const Data::DecodedMappedName& _decodedName = _name.getDecodedMappedName();

        if (_decodedName.size()) {
            const Data::DecodedMappedSection& lastSection = _decodedName.back();

            if (lastSection.iterationTag == std::to_string(Tag)
                && lastSection.hasMapperFlag(Data::MAPPER_FLAG_GENERATED)) {
                return true;
            }
        }
    }

    return false;
}

void TopoShape::reTagElementMap(long tag, App::StringHasherRef hasher, const char* postfix)
{
    ZoneScoped;
    if (!tag) {
        FC_WARN("invalid shape tag for re-tagging");
        return;
    }

    if (_Shape.IsNull()) {
        return;
    }

    const App::HistoryAlgorithm& selectedHistoryAlgorithm = getHistoryAlgorithm();
    const bool linkCopy = postfix && std::string_view(postfix).starts_with(Data::POSTFIX_LINK_COPY);

    if (selectedHistoryAlgorithm == App::HistoryAlgorithm::V1) {
        if (linkCopy) {
            return;  // V1 names don't key a copy by its link (ops#523)
        }
        // Copy before retagging, as upstream does: copyElementMap() names the elements as
        // children of the copy's tag, so a shape without an element map got empty tags (ops#35)
        TopoShape tmp(*this);
        initCache(1);
        Hasher = hasher;
        Tag = tag;

        resetElementMap();
        copyElementMap(tmp, postfix);
        return;
    }

    // A shape that crosses into another document (an App::Link, a path hop or a SubShapeBinder
    // there passes the external postfix): every name gets a boundary section tagged with the
    // local object that brought it in, `<name>|_;_;<tag>;EXT;<index>;<type>;0;_;_`. A name keeps no
    // other trace of the other document, and its tags are that document's object IDs, so
    // without it the history walk takes them for local objects, and a local name with the same
    // tags is the same name (ops#56). A SubShapeBinder passes the key of the support's file in the
    // postfix (boundaryPostfix()), which becomes the section's index: its supports from copies of
    // one file had the same names otherwise (ops#112)
    const bool external = selectedHistoryAlgorithm == App::HistoryAlgorithm::V2 && postfix
        && std::string_view(postfix).starts_with(Data::POSTFIX_EXTERNAL_TAG);
    const std::string boundary = external ? Part::boundaryIndexOf(postfix) : std::string("0");
    // A shape a link hands over within one document (POSTFIX_LINK_COPY), or a link array's
    // element across documents, gets a link copy section after any boundary section:
    // `<name>|_;_;<tag>;CPY;L<n>;<type>;0;MOD;_`, n the element's number, none for a plain link.
    // Copies of one object through two links had the same names otherwise, told apart only by
    // their order in the maker they meet in (ops#523)
    const std::string copy = linkCopy || external ? Part::linkCopyIndexOf(postfix) : std::string();

    if (selectedHistoryAlgorithm == App::HistoryAlgorithm::V2 && Tag
        && (Tag != tag || external || linkCopy) && !getElementMapSize()) {
        // Another object's shape without an element map (e.g. a primitive reached through a
        // Link in another document, or a Body's tip): a V2 retag only fills untagged sections,
        // so it would name nothing. Name the elements as mapSubElement() names a single
        // shape's, as the V1 retag above does (ops#35, ops#41). Across documents also when the
        // two objects' IDs are equal, so the names don't depend on that coincidence (ops#56)
        TopoShape res(tag, hasher, _Shape, selectedHistoryAlgorithm);
        res.mapSubElement(*this);
        *this = res;
        if (external) {
            appendSection(*this, tag, Part::OpCodes::External, boundary, {});
        }
        if (!copy.empty()) {
            appendSection(*this, tag, Part::OpCodes::Copy, copy, {Data::MAPPER_FLAG_MODIFIED});
        }
        return;
    }

    initCache(1);
    Hasher = hasher;
    Tag = tag;

    if (selectedHistoryAlgorithm == App::HistoryAlgorithm::V2) {
        auto map = ensureElementMap();
        // Copies of a shape share its map, and the retag renames in place: retag a copy of the
        // map unless this shape is its only holder (`map` itself is the second reference)
        if (map.use_count() > 2) {
            map = map->copy();
            resetElementMap(map);
        }
        map->retagElementMap(tag);
        if (external) {
            appendSection(*this, tag, Part::OpCodes::External, boundary, {});
        }
        if (!copy.empty()) {
            appendSection(*this, tag, Part::OpCodes::Copy, copy, {Data::MAPPER_FLAG_MODIFIED});
        }
    }
}

void TopoShape::cacheRelatedElements(
    const Data::MappedName& name,
    HistoryTraceType sameType,
    const QVector<Data::MappedElement>& names
) const
{
    initCache();
    _cache->insertRelation(ShapeRelationKey(name, sameType), names);
}

bool TopoShape::getRelatedElementsCached(
    const Data::MappedName& name,
    HistoryTraceType sameType,
    QVector<Data::MappedElement>& names
) const
{
    if (!_cache) {
        return false;
    }
    auto it = _cache->relations.find(ShapeRelationKey(name, sameType));
    if (it == _cache->relations.end()) {
        return false;
    }
    names = it->second;
    return true;
}

Data::MappedElement TopoShape::chooseMatchingSubShapeByPlaneOrLine(
    const TopoShape& shapeToFind,
    const TopoShape& shapeToLookIn
)
{
    Data::MappedElement result;
    // See if we have a Face.  If so, try to match using a plane.
    auto targetShape = shapeToFind.getSubTopoShape("Face", true);
    if (!targetShape.isNull()) {
        int index = 0;
        for (const auto& searchFace : shapeToLookIn.getSubTopoShapes(TopAbs_FACE)) {
            index++;  // We have to generate the element index.
            if (targetShape.isCoplanar(searchFace)) {
                if (!result.name.empty()) {
                    return {};  // Found more than one, invalidate our guess.  Future: return all
                                // matches to the UI?
                }
                result = shapeToLookIn.getElementName(("Face" + std::to_string(index)).c_str());
            }
        }
    }
    // Alternatively, try to locate an Edge, and try to match.  Currently by exact equivalence;
    // later can improve.
    targetShape = shapeToFind.getSubTopoShape("Edge", true);
    if (!targetShape.isNull()) {  // Try to match edges
        int index = 0;
        for (const auto& searchEdge : shapeToLookIn.getSubTopoShapes(TopAbs_EDGE)) {
            index++;
            if (targetShape.isSame(searchEdge)) {  // TODO: Test for edges that are collinear as
                                                   // really what we want
                if (!result.name.empty()) {
                    return {};  // Found more than one
                }
                result = shapeToLookIn.getElementName(("Edge" + std::to_string(index)).c_str());
            }
        }
    }
    return result;
}

}  // namespace Part

namespace
{
/** The pieces of one curve that a tool's cuts split (a helix's crest), joined into one edge on
 * that curve (FreeCAD-CH, ops#895): UnifySameDomain joins B-spline edges only with
 * ConcatBSplines, which rebuilt the curve and did so at some turn counts and scales only (8, 12,
 * 16 and 20 turns, 600 mm, 4 m kept pieces; 14, 17 and 18 failed the merge: review pr895-r2,
 * T-B). Joined here are the edges that meet at one of `cuts` only, lie on one curve handle at
 * one location, bound the same two faces with one pcurve each (no seam) and, end to end, cover
 * a range without gaps. The joined edge is that curve over the pieces' range, with their
 * pcurves. Returns the joins' history (each piece modified into its joined edge, the faces
 * rebuilt around it) and the result in `joined`; a null history, `joined` untouched, when
 * nothing is joined or a face of the result has no source in the history. */
Handle(BRepTools_History) joinPiecesOfOneCurve(
    const TopoDS_Shape& shape,
    const TopTools_MapOfShape& cuts,
    TopoDS_Shape& joined,
    std::vector<TopoDS_Shape>& wholes
)
{
    TopTools_IndexedDataMapOfShapeListOfShape vertexEdges;
    TopTools_IndexedDataMapOfShapeListOfShape edgeFaces;
    TopExp::MapShapesAndUniqueAncestors(shape, TopAbs_VERTEX, TopAbs_EDGE, vertexEdges);
    TopExp::MapShapesAndUniqueAncestors(shape, TopAbs_EDGE, TopAbs_FACE, edgeFaces);
    const int count = edgeFaces.Extent();
    std::vector<int> parent(count + 1);
    std::iota(parent.begin(), parent.end(), 0);
    std::function<int(int)> root = [&](int i) {
        return parent[i] == i ? i : parent[i] = root(parent[i]);
    };
    auto facesOf = [&](const TopoDS_Shape& edge) -> const TopTools_ListOfShape& {
        return edgeFaces.FindFromKey(edge);
    };
    auto sameFaces = [&](const TopoDS_Shape& a, const TopoDS_Shape& b) {
        const TopTools_ListOfShape& fa = facesOf(a);
        const TopTools_ListOfShape& fb = facesOf(b);
        if (fa.Extent() != 2 || fb.Extent() != 2 || fa.First().IsSame(fa.Last())) {
            return false;
        }
        return (fa.First().IsSame(fb.First()) && fa.Last().IsSame(fb.Last()))
            || (fa.First().IsSame(fb.Last()) && fa.Last().IsSame(fb.First()));
    };
    bool any = false;
    for (int i = 1; i <= vertexEdges.Extent(); ++i) {
        if (!cuts.Contains(vertexEdges.FindKey(i)) || vertexEdges(i).Extent() != 2) {
            continue;
        }
        const TopoDS_Edge& a = TopoDS::Edge(vertexEdges(i).First());
        const TopoDS_Edge& b = TopoDS::Edge(vertexEdges(i).Last());
        if (a.IsSame(b)) {
            continue;
        }
        TopLoc_Location la;
        TopLoc_Location lb;
        double f = 0;
        double l = 0;
        const Handle(Geom_Curve) ca = BRep_Tool::Curve(a, la, f, l);
        const Handle(Geom_Curve) cb = BRep_Tool::Curve(b, lb, f, l);
        if (ca.IsNull() || ca != cb || !la.IsEqual(lb) || !sameFaces(a, b)
            || !BRep_Tool::SameParameter(a) || !BRep_Tool::SameParameter(b)) {
            continue;
        }
        parent[root(edgeFaces.FindIndex(a))] = root(edgeFaces.FindIndex(b));
        any = true;
    }
    if (!any) {
        return {};
    }
    std::map<int, std::vector<int>> groups;
    for (int i = 1; i <= count; ++i) {
        groups[root(i)].push_back(i);
    }
    BRep_Builder builder;
    BRepTools_ReShape reshape;
    std::vector<std::pair<TopoDS_Shape, TopoDS_Shape>> joins;  // piece, joined edge
    for (const auto& [key, members] : groups) {
        if (members.size() < 2) {
            continue;
        }
        TopLoc_Location location;
        Handle(Geom_Curve) curve;
        double first = std::numeric_limits<double>::max();
        double last = -std::numeric_limits<double>::max();
        double covered = 0;
        double tolerance = 0;
        TopoDS_Vertex start;
        TopoDS_Vertex end;
        for (int index : members) {
            const TopoDS_Edge piece = TopoDS::Edge(edgeFaces.FindKey(index).Oriented(TopAbs_FORWARD));
            double f = 0;
            double l = 0;
            curve = BRep_Tool::Curve(piece, location, f, l);
            TopoDS_Vertex a;
            TopoDS_Vertex b;
            TopExp::Vertices(piece, a, b);
            if (f < first) {
                first = f;
                start = a;
            }
            if (l > last) {
                last = l;
                end = b;
            }
            covered += l - f;
            tolerance = std::max(tolerance, BRep_Tool::Tolerance(piece));
        }
        if (start.IsNull() || end.IsNull() || start.IsSame(end)
            || std::fabs(covered - (last - first)) > 1e-9 * std::max(1.0, std::fabs(last - first))) {
            continue;  // closed, or with a gap or an overlap
        }
        // Each face's pcurve of the pieces: one and the same, on no seam
        const TopTools_ListOfShape& faces = facesOf(edgeFaces.FindKey(members.front()));
        std::vector<std::pair<TopoDS_Face, Handle(Geom2d_Curve)>> pcurves;
        bool usable = true;
        for (const TopoDS_Shape& faceShape : faces) {
            const TopoDS_Face& face = TopoDS::Face(faceShape);
            Handle(Geom2d_Curve) common;
            for (int index : members) {
                const TopoDS_Edge& piece = TopoDS::Edge(edgeFaces.FindKey(index));
                double f = 0;
                double l = 0;
                Handle(Geom2d_Curve) pcurve = BRep_Tool::CurveOnSurface(piece, face, f, l);
                if (pcurve.IsNull() || BRep_Tool::IsClosed(piece, face)) {
                    usable = false;
                    break;
                }
                // The split gives each piece its own copy of the pcurve: one line (an iso-line
                // of the face) counts as one pcurve
                while (auto trimmed = Handle(Geom2d_TrimmedCurve)::DownCast(pcurve)) {
                    pcurve = trimmed->BasisCurve();
                }
                if (!common.IsNull() && pcurve != common) {
                    const auto line = Handle(Geom2d_Line)::DownCast(pcurve);
                    const auto other = Handle(Geom2d_Line)::DownCast(common);
                    if (line.IsNull() || other.IsNull()
                        || line->Value(0.0).Distance(other->Value(0.0)) > Precision::PConfusion()
                        || line->Value(1.0).Distance(other->Value(1.0)) > Precision::PConfusion()) {
                        usable = false;
                        break;
                    }
                    continue;
                }
                common = pcurve;
            }
            if (!usable) {
                break;
            }
            pcurves.emplace_back(face, common);
        }
        if (!usable) {
            continue;
        }
        TopoDS_Edge whole;
        builder.MakeEdge(whole, curve, location, tolerance);
        for (const auto& [face, pcurve] : pcurves) {
            builder.UpdateEdge(whole, pcurve, face, tolerance);
        }
        builder.Add(whole, start.Oriented(TopAbs_FORWARD));
        builder.Add(whole, end.Oriented(TopAbs_REVERSED));
        builder.Range(whole, first, last);
        builder.SameRange(whole, true);
        builder.SameParameter(whole, true);
        wholes.push_back(whole);
        for (std::size_t k = 0; k < members.size(); ++k) {
            const TopoDS_Shape piece = edgeFaces.FindKey(members[k]).Oriented(TopAbs_FORWARD);
            if (k == 0) {
                reshape.Replace(piece, whole);
            }
            else {
                reshape.Remove(piece);
            }
            joins.emplace_back(piece, whole);
        }
    }
    if (joins.empty()) {
        return {};
    }
    const TopoDS_Shape result = reshape.Apply(shape);
    Handle(BRepTools_History) history = reshape.History();
    auto holds = [](const TopTools_ListOfShape& list, const TopoDS_Shape& shape) {
        return std::any_of(list.begin(), list.end(), [&](const TopoDS_Shape& s) {
            return s.IsSame(shape);
        });
    };
    for (const auto& [piece, whole] : joins) {
        if (!holds(history->Modified(piece), whole)) {
            history->AddModified(piece, whole);
        }
    }
    // Every face of the result has a source: the face itself, or one the history modified
    TopTools_IndexedMapOfShape before;
    TopExp::MapShapes(shape, TopAbs_FACE, before);
    TopTools_MapOfShape traced;
    for (int i = 1; i <= before.Extent(); ++i) {
        traced.Add(before(i));
        for (const TopoDS_Shape& made : history->Modified(before(i))) {
            traced.Add(made);
        }
    }
    for (TopExp_Explorer xp(result, TopAbs_FACE); xp.More(); xp.Next()) {
        if (!traced.Contains(xp.Current())) {
            return {};
        }
    }
    if (!BRepCheck_Analyzer(result).IsValid()) {
        return {};
    }
    joined = result;
    return history;
}
}  // namespace

namespace Part
{
namespace
{
/** The surface of linear extrusion under a face (through a trimmed surface), or null */
Handle(Geom_SurfaceOfLinearExtrusion) extrusionOf(const TopoDS_Face& face, TopLoc_Location& location)
{
    Handle(Geom_Surface) surface = BRep_Tool::Surface(face, location);
    while (auto trimmed = Handle(Geom_RectangularTrimmedSurface)::DownCast(surface)) {
        surface = trimmed->BasisSurface();
    }
    return Handle(Geom_SurfaceOfLinearExtrusion)::DownCast(surface);
}

/** One piece of a joint read on the wall: its span measured from the joint along the basis */
struct IsoPiece
{
    TopoDS_Edge edge;     // FORWARD
    TopoDS_Vertex outer;  // its end away from the joint
    double reach = 0;     // u at the outer end less u at the joint, unwrapped across the period
    bool up = true;       // the piece, FORWARD, runs toward larger u
};

/** A joint's two pieces joined into one edge on the wall's iso curve, or a null edge */
struct IsoJoint
{
    TopoDS_Edge whole;  // FORWARD runs toward larger u
    IsoPiece low;       // the piece below the joint in u
    IsoPiece high;
    TopoDS_Face wall;
    TopoDS_Face other;
};

/** Reads a candidate joint (conditions 3 and 4 of `notes\ellipse-seam-e2-1223.md`) and builds its
 * edge: both pieces on one iso curve of `wall`'s surface of linear extrusion, their u-spans found
 * by projecting onto the basis and unwrapped across the period, meeting at the joint */
IsoJoint joinOnWall(
    const TopoDS_Vertex& joint,
    const TopoDS_Edge& a,
    const TopoDS_Edge& b,
    const TopoDS_Face& wall,
    const TopoDS_Face& other
)
{
    IsoJoint result;
    TopLoc_Location location;
    const Handle(Geom_SurfaceOfLinearExtrusion) surface = extrusionOf(wall, location);
    if (surface.IsNull() || BRep_Tool::IsClosed(a, wall) || BRep_Tool::IsClosed(b, wall)) {
        return result;
    }
    Handle(Geom_Curve) basis = surface->BasisCurve();
    while (auto trimmed = Handle(Geom_TrimmedCurve)::DownCast(basis)) {
        basis = trimmed->BasisCurve();
    }
    const double period = basis->IsPeriodic() ? basis->Period() : 0.0;
    const double tolerance = std::max(BRep_Tool::Tolerance(a), BRep_Tool::Tolerance(b));
    const gp_Trsf toWall = location.Transformation().Inverted();
    ShapeAnalysis_Surface analysis(surface);
    auto uvOf = [&](const gp_Pnt& p) {
        return analysis.ValueOfUV(p.Transformed(toWall), tolerance);
    };
    const gp_Pnt2d jointUV = uvOf(BRep_Tool::Pnt(joint));
    const double u0 = jointUV.X();
    const double v0 = jointUV.Y();
    // into [low, low + period)
    auto wrap = [period](double u, double low) {
        return low + std::fmod(std::fmod(u - low, period) + period, period);
    };
    auto read = [&](const TopoDS_Edge& edge, IsoPiece& piece) {
        piece.edge = TopoDS::Edge(edge.Oriented(TopAbs_FORWARD));
        TopoDS_Vertex first;
        TopoDS_Vertex last;
        TopExp::Vertices(piece.edge, first, last);
        const bool fromJoint = first.IsSame(joint);
        if (!fromJoint && !last.IsSame(joint)) {
            return false;
        }
        piece.outer = fromJoint ? last : first;
        BRepAdaptor_Curve curve(piece.edge);
        const double f = curve.FirstParameter();
        const double l = curve.LastParameter();
        // The ends and five inner points on the iso curve v = v0, within the pieces' tolerance
        std::vector<double> inner;
        for (int k = 0; k <= 6; ++k) {
            const gp_Pnt p = curve.Value(f + (l - f) * k / 6.0);
            const gp_Pnt2d uv = uvOf(p);
            if (surface->Value(uv.X(), v0).Distance(p.Transformed(toWall)) > tolerance) {
                return false;
            }
            if (k > 0 && k < 6) {
                inner.push_back(uv.X());
            }
        }
        const double mid = inner[2] - u0;
        const double side = period > 0 ? wrap(mid, -period / 2) : mid;
        if (std::fabs(side) <= Precision::PConfusion()) {
            return false;
        }
        const bool above = side > 0;
        auto offset = [&](double u) {
            if (period <= 0) {
                return u - u0;
            }
            return above ? wrap(u - u0, 0.0) : -wrap(u0 - u, 0.0);
        };
        piece.reach = offset(uvOf(BRep_Tool::Pnt(piece.outer)).X());
        if ((piece.reach > 0) != above || std::fabs(piece.reach) <= Precision::PConfusion()) {
            return false;
        }
        for (double u : inner) {
            const double o = offset(u);
            if ((o > 0) != above || std::fabs(o) >= std::fabs(piece.reach)) {
                return false;
            }
        }
        // FORWARD from the joint toward the outer end goes up when the outer end is above
        piece.up = fromJoint == above;
        return true;
    };
    IsoPiece pa;
    IsoPiece pb;
    if (!read(a, pa) || !read(b, pb) || (pa.reach > 0) == (pb.reach > 0) || pa.outer.IsSame(pb.outer)) {
        return result;
    }
    IsoPiece& low = pa.reach < 0 ? pa : pb;
    IsoPiece& high = pa.reach < 0 ? pb : pa;
    double first = u0 + low.reach;
    double last = u0 + high.reach;
    if (period > 0) {
        if (last - first >= period - Precision::PConfusion()) {
            return result;  // a closed loop: filed, not joined
        }
        // inside the face's own u band
        double umin = 0;
        double umax = 0;
        double vmin = 0;
        double vmax = 0;
        BRepTools::UVBounds(wall, umin, umax, vmin, vmax);
        const double shift = std::round(((umin + umax) - (first + last)) / 2 / period) * period;
        first += shift;
        last += shift;
    }
    else if (first < basis->FirstParameter() - Precision::PConfusion()
             || last > basis->LastParameter() + Precision::PConfusion()) {
        return result;
    }
    // The basis curve moved by v0 along the direction, in the wall's place
    Handle(Geom_Curve) curve = Handle(Geom_Curve)::DownCast(basis->Copy());
    curve->Translate(gp_Vec(surface->Direction()) * v0);
    if (!location.IsIdentity()) {
        curve->Transform(location.Transformation());
    }
    // The edge's own parameters on the curve: a periodic B-spline starts again at the low end, so
    // the edge lies inside the curve's bounds (a range across the curve's end integrates wrongly
    // over its knot spans); the wall's line is shifted to match
    double c0 = first;
    double c1 = last;
    if (auto spline = Handle(Geom_BSplineCurve)::DownCast(curve); !spline.IsNull() && spline->IsPeriodic()) {
        spline->SetOrigin(
            ElCLib::InPeriod(first, spline->FirstParameter(), spline->LastParameter()),
            Precision::PConfusion()
        );
        c0 = spline->FirstParameter();
        c1 = c0 + (last - first);
    }
    // The pieces' inner points on the joined curve
    for (const IsoPiece* piece : {&low, &high}) {
        BRepAdaptor_Curve along(piece->edge);
        for (int k = 1; k <= 5; ++k) {
            const gp_Pnt p = along.Value(
                along.FirstParameter() + (along.LastParameter() - along.FirstParameter()) * k / 6.0
            );
            GeomAPI_ProjectPointOnCurve onto(p, curve, c0, c1);
            if (onto.NbPoints() == 0 || onto.LowerDistance() > tolerance) {
                return result;
            }
        }
    }
    // The outer vertices reused, never widened
    if (curve->Value(c0).Distance(BRep_Tool::Pnt(low.outer)) > BRep_Tool::Tolerance(low.outer)
        || curve->Value(c1).Distance(BRep_Tool::Pnt(high.outer)) > BRep_Tool::Tolerance(high.outer)) {
        return result;
    }
    BRep_Builder builder;
    TopoDS_Edge whole;
    builder.MakeEdge(whole, curve, tolerance);
    builder.Add(whole, low.outer.Oriented(TopAbs_FORWARD));
    builder.Add(whole, high.outer.Oriented(TopAbs_REVERSED));
    builder.Range(whole, c0, c1);
    builder.UpdateEdge(whole, new Geom2d_Line(gp_Pnt2d(first - c0, v0), gp_Dir2d(1.0, 0.0)), wall, tolerance);
    TopLoc_Location otherLocation;
    Handle(Geom_Surface) otherSurface = BRep_Tool::Surface(other, otherLocation);
    while (auto trimmed = Handle(Geom_RectangularTrimmedSurface)::DownCast(otherSurface)) {
        otherSurface = trimmed->BasisSurface();
    }
    if (auto plane = Handle(Geom_Plane)::DownCast(otherSurface)) {
        Handle(Geom_Curve) local = Handle(Geom_Curve)::DownCast(curve->Copy());
        if (!otherLocation.IsIdentity()) {
            local->Transform(otherLocation.Transformation().Inverted());
        }
        // exact: the curve lies in the plane (a projection approximates a B-spline)
        const Handle(Geom2d_Curve) pcurve = GeomAPI::To2d(local, plane->Pln());
        if (pcurve.IsNull()) {
            return result;
        }
        builder.UpdateEdge(whole, pcurve, other, tolerance);
    }
    else {
        ShapeFix_Edge fix;
        if (!fix.FixAddPCurve(whole, other, false, tolerance)) {
            return result;
        }
    }
    builder.SameRange(whole, true);
    builder.SameParameter(whole, false);
    BRepLib::SameParameter(whole, tolerance);
    if (!BRep_Tool::SameParameter(whole) || BRep_Tool::Tolerance(whole) > tolerance * (1 + 1e-9)
        || [&] { double f = 0, l = 0; return BRep_Tool::CurveOnSurface(whole, other, f, l).IsNull(); }()) {
        return result;
    }
    result.whole = whole;
    result.low = low;
    result.high = high;
    result.wall = wall;
    result.other = other;
    return result;
}

/** The pieces of one cut curve that OCCT split at a vertex no argument has (a plane square to an
 * extruded ellipse whose range is centred on the ellipse's parameter origin: ops#1223 E2), joined
 * into one edge on the wall's iso curve before the boolean's result is named. A joint is a vertex
 * of two different open edges bounding the same two different faces, made by the boolean (not an
 * argument's vertex nor one it modified), both edges on one iso curve of a face on a surface of
 * linear extrusion, their spans meeting at it. The join is kept only if the changed faces are
 * valid, edges and vertices are one fewer per joint, faces and solids the same, area and volume
 * within 1e-6; otherwise the boolean's result stands. Returns a null history when nothing is
 * joined. */
IsoCurveJoin joinPiecesOfOneIsoCurve(
    const TopoDS_Shape& shape,
    BRepBuilderAPI_MakeShape& maker,
    const std::vector<Part::TopoShape>& inputs
)
{
    IsoCurveJoin none;
    bool anyWall = false;
    for (TopExp_Explorer xp(shape, TopAbs_FACE); xp.More() && !anyWall; xp.Next()) {
        TopLoc_Location location;
        anyWall = !extrusionOf(TopoDS::Face(xp.Current()), location).IsNull();
    }
    if (!anyWall) {
        return none;
    }
    TopTools_IndexedDataMapOfShapeListOfShape vertexEdges;
    TopTools_IndexedDataMapOfShapeListOfShape edgeFaces;
    TopExp::MapShapesAndUniqueAncestors(shape, TopAbs_VERTEX, TopAbs_EDGE, vertexEdges);
    TopExp::MapShapesAndUniqueAncestors(shape, TopAbs_EDGE, TopAbs_FACE, edgeFaces);
    // The arguments' vertices and what the boolean made of them, read when a candidate appears
    TopTools_MapOfShape sourced;
    bool sourcedRead = false;
    auto hasSource = [&](const TopoDS_Shape& vertex) {
        if (!sourcedRead) {
            sourcedRead = true;
            for (const Part::TopoShape& input : inputs) {
                TopTools_IndexedMapOfShape vertices;
                TopExp::MapShapes(input.getShape(), TopAbs_VERTEX, vertices);
                for (int i = 1; i <= vertices.Extent(); ++i) {
                    sourced.Add(vertices(i));
                    for (const TopoDS_Shape& made : maker.Modified(vertices(i))) {
                        sourced.Add(made);
                    }
                }
            }
        }
        return sourced.Contains(vertex);
    };
    auto directChildOf = [](const TopoDS_Shape& vertex, const TopoDS_Shape& face) {
        for (TopoDS_Iterator it(face); it.More(); it.Next()) {
            if (it.Value().IsSame(vertex)) {
                return true;
            }
        }
        return false;
    };
    std::vector<IsoJoint> joints;
    TopTools_MapOfShape used;
    for (int i = 1; i <= vertexEdges.Extent(); ++i) {
        const TopTools_ListOfShape& edges = vertexEdges(i);
        if (edges.Extent() != 2) {
            continue;
        }
        const TopoDS_Vertex& joint = TopoDS::Vertex(vertexEdges.FindKey(i));
        const TopoDS_Edge& a = TopoDS::Edge(edges.First());
        const TopoDS_Edge& b = TopoDS::Edge(edges.Last());
        if (a.IsSame(b) || used.Contains(a) || used.Contains(b) || BRep_Tool::Degenerated(a)
            || BRep_Tool::Degenerated(b) || TopExp::FirstVertex(a).IsSame(TopExp::LastVertex(a))
            || TopExp::FirstVertex(b).IsSame(TopExp::LastVertex(b))) {
            continue;
        }
        const TopTools_ListOfShape& fa = edgeFaces.FindFromKey(a);
        const TopTools_ListOfShape& fb = edgeFaces.FindFromKey(b);
        if (fa.Extent() != 2 || fb.Extent() != 2 || fa.First().IsSame(fa.Last())
            || !((fa.First().IsSame(fb.First()) && fa.Last().IsSame(fb.Last()))
                 || (fa.First().IsSame(fb.Last()) && fa.Last().IsSame(fb.First())))) {
            continue;
        }
        const TopoDS_Face& f1 = TopoDS::Face(fa.First());
        const TopoDS_Face& f2 = TopoDS::Face(fa.Last());
        TopLoc_Location location;
        if ((extrusionOf(f1, location).IsNull() && extrusionOf(f2, location).IsNull())
            || directChildOf(joint, f1) || directChildOf(joint, f2) || hasSource(joint)) {
            continue;
        }
        IsoJoint made = joinOnWall(joint, a, b, f1, f2);
        if (made.whole.IsNull()) {
            made = joinOnWall(joint, a, b, f2, f1);
        }
        if (made.whole.IsNull()) {
            continue;
        }
        used.Add(a);
        used.Add(b);
        joints.push_back(made);
    }
    if (joints.empty()) {
        return none;
    }
    BRepTools_ReShape reshape;
    for (const IsoJoint& joint : joints) {
        // The pieces keep their orientation in each wire: the low piece's FORWARD runs as the
        // joined edge's FORWARD when it runs up
        reshape.Replace(joint.low.edge, joint.low.up ? joint.whole : TopoDS::Edge(joint.whole.Reversed()));
        reshape.Remove(joint.high.edge);
    }
    const TopoDS_Shape result = reshape.Apply(shape);
    Handle(BRepTools_History) history = reshape.History();
    auto holds = [](const TopTools_ListOfShape& list, const TopoDS_Shape& shape) {
        return std::any_of(list.begin(), list.end(), [&](const TopoDS_Shape& s) {
            return s.IsSame(shape);
        });
    };
    for (const IsoJoint& joint : joints) {
        for (const TopoDS_Shape& piece : {joint.low.edge, joint.high.edge}) {
            if (!holds(history->Modified(piece), joint.whole)) {
                history->AddModified(piece, joint.whole);
            }
        }
    }
    // The gate: the changed faces valid, one edge and one vertex fewer per joint, the same faces
    // and solids, the same area and volume
    auto count = [](const TopoDS_Shape& s, TopAbs_ShapeEnum type) {
        TopTools_IndexedMapOfShape map;
        TopExp::MapShapes(s, type, map);
        return map.Extent();
    };
    // The area adaptively: the plain Gauss rule misses a B-spline face's area by up to 4e-3 (a
    // periodic B-spline wall), and differently over a long edge than over its two pieces. The
    // volume can't be had to 1e-6 on the boolean's raw shape by either rule (4e-4 apart on that
    // wall, split and joined, though the faces keep their surfaces and the joined edge lies on the
    // pieces' curve, checked above), so it only catches a face lost or doubled (1e-3)
    auto area = [](const TopoDS_Shape& s) {
        GProp_GProps gprops;
        BRepGProp::SurfaceProperties(s, gprops, 1e-9);
        return gprops.Mass();
    };
    auto volume = [](const TopoDS_Shape& s) {
        GProp_GProps gprops;
        BRepGProp::VolumeProperties(s, gprops);
        return std::fabs(gprops.Mass());
    };
    auto within = [](double x, double y, double relative) {
        return std::fabs(x - y) <= relative * std::fabs(y) + Precision::Confusion();
    };
    const int n = static_cast<int>(joints.size());
    bool valid = !result.IsNull();
    for (const IsoJoint& joint : joints) {
        for (const TopoDS_Shape& face : {joint.wall, joint.other}) {
            for (const TopoDS_Shape& made : history->Modified(face)) {
                valid = valid && BRepCheck_Analyzer(made).IsValid();
            }
        }
    }
    const bool solid = count(shape, TopAbs_SOLID) > 0;
    if (!valid || count(result, TopAbs_FACE) != count(shape, TopAbs_FACE)
        || count(result, TopAbs_SOLID) != count(shape, TopAbs_SOLID)
        || count(result, TopAbs_EDGE) != count(shape, TopAbs_EDGE) - n
        || count(result, TopAbs_VERTEX) != count(shape, TopAbs_VERTEX) - n
        || !within(area(result), area(shape), 1e-6)
        || (solid && !within(volume(result), volume(shape), 1e-3))) {
        FC_LOG("The boolean's " << n << " split iso curve(s) were left as they were: the join failed its check");
        return none;
    }
    IsoCurveJoin join;
    join.shape = result;
    join.history = history;
    return join;
}
}  // namespace
}  // namespace Part

namespace
{
/** A joined edge whose whole name didn't come back (a slot cut the crest elsewhere, so its
 * pieces aren't all in the join) keeps its pieces' names; the first is put to the piece at the
 * edge's start, the lowest parameter on the curve (FreeCAD-CH, ops#895, review pr895-r3 T-D):
 * they came in the pieces' order in the input, and an inner turn's piece carries its place among
 * twins (`0of2`), which an edit of the turns changes. The start piece's name is the one that
 * stays where the edge begins. */
void firstNameFromTheStart(
    Part::TopoShape& result,
    const Part::TopoShape& input,
    const Handle(BRepTools_History)& history,
    const std::vector<TopoDS_Shape>& wholes
)
{
    if (wholes.empty() || result.getHistoryAlgorithm() != App::HistoryAlgorithm::V2) {
        return;
    }
    const int inputEdges = static_cast<int>(input.countSubShapes(TopAbs_EDGE));
    for (const TopoDS_Shape& whole : wholes) {
        const int index = result.findShape(whole);
        if (index <= 0) {
            continue;
        }
        // The input's pieces of this edge, and the one at its start
        std::set<std::string> pieceNames;
        int start = 0;
        double lowest = std::numeric_limits<double>::max();
        for (int i = 1; i <= inputEdges; ++i) {
            const TopoDS_Shape& edge = input.findShape(TopAbs_EDGE, i);
            const TopTools_ListOfShape& made = history->Modified(edge);
            if (std::none_of(made.begin(), made.end(), [&](const TopoDS_Shape& s) {
                    return s.IsSame(whole);
                })) {
                continue;
            }
            for (const auto& entry :
                 input.getElementMappedNames(Data::IndexedName::fromConst("Edge", i))) {
                pieceNames.insert(entry.first.toString());
            }
            double first = 0;
            double last = 0;
            BRep_Tool::Range(TopoDS::Edge(edge), first, last);
            if (first < lowest) {
                lowest = first;
                start = i;
            }
        }
        if (start == 0) {
            continue;
        }
        const Data::IndexedName element = Data::IndexedName::fromConst("Edge", index);
        auto names = result.getElementMappedNames(element);
        if (names.size() < 2 || !pieceNames.contains(names.front().first.toString())) {
            continue;  // a whole name first, or no choice
        }
        std::set<std::string> startNames;
        for (const auto& entry :
             input.getElementMappedNames(Data::IndexedName::fromConst("Edge", start))) {
            startNames.insert(entry.first.toString());
        }
        const auto found = std::find_if(names.begin(), names.end(), [&](const auto& entry) {
            return startNames.contains(entry.first.toString());
        });
        if (found == names.begin() || found == names.end()) {
            continue;
        }
        std::rotate(names.begin(), found, found + 1);
        for (std::size_t i = 0; i < names.size(); ++i) {
            result.setElementName(element, names[i].first, result.Tag, &names[i].second, i == 0);
        }
    }
}
}  // namespace

bool ModelRefine::unifyAcrossSameSurface(Part::TopoShape& shape, const TopoDS_Shape& tool, const char* op)
{
    using Part::TopoShape;
    if (shape.isNull() || tool.IsNull()) {
        return false;
    }
    try {
        // A topology-only copy, as the refine's (ops#354): the merge adds curves on surface to
        // the boundary edges, which must not reach the shapes this one shares its edges with
        TopoShape fresh(shape);
        fresh.setShape(BRepBuilderAPI_Copy(shape.getShape(), false).Shape(), false);
        // The surfaces of the tool's faces, with their locations
        std::vector<std::pair<Handle(Geom_Surface), TopLoc_Location>> surfaces;
        for (TopExp_Explorer xp(tool, TopAbs_FACE); xp.More(); xp.Next()) {
            TopLoc_Location location;
            const Handle(Geom_Surface)& surface
                = BRep_Tool::Surface(TopoDS::Face(xp.Current()), location);
            if (!surface.IsNull()) {
                surfaces.emplace_back(surface, location);
            }
        }
        // The tool surface a face lies on, -1 for none
        auto surfaceOf = [&surfaces](const TopoDS_Shape& face) {
            TopLoc_Location location;
            const Handle(Geom_Surface)& surface = BRep_Tool::Surface(TopoDS::Face(face), location);
            for (std::size_t i = 0; i < surfaces.size(); ++i) {
                if (surfaces[i].first == surface && surfaces[i].second.IsEqual(location)) {
                    return static_cast<int>(i);
                }
            }
            return -1;
        };
        TopTools_IndexedDataMapOfShapeListOfShape edgeFaces;
        TopExp::MapShapesAndUniqueAncestors(fresh.getShape(), TopAbs_EDGE, TopAbs_FACE, edgeFaces);
        TopTools_MapOfShape keep;
        TopTools_MapOfShape freeVertices;
        int freeEdges = 0;
        for (int i = 1; i <= edgeFaces.Extent(); ++i) {
            const TopTools_ListOfShape& faces = edgeFaces(i);
            const int first = faces.Extent() == 2 ? surfaceOf(faces.First()) : -1;
            if (first >= 0 && !faces.First().IsSame(faces.Last()) && surfaceOf(faces.Last()) == first) {
                ++freeEdges;
                for (TopExp_Explorer xv(edgeFaces.FindKey(i), TopAbs_VERTEX); xv.More(); xv.Next()) {
                    freeVertices.Add(xv.Current());
                }
            }
            else {
                keep.Add(edgeFaces.FindKey(i));
            }
        }
        if (freeEdges == 0) {
            return true;  // nothing to merge: no two faces of one tool surface meet
        }
        for (TopExp_Explorer xv(fresh.getShape(), TopAbs_VERTEX); xv.More(); xv.Next()) {
            if (!freeVertices.Contains(xv.Current())) {
                keep.Add(xv.Current());
            }
        }
        ShapeUpgrade_UnifySameDomain unify(fresh.getShape(), true, true, false);
        unify.KeepShapes(keep);
        unify.Build();
        TopoDS_Shape unified = unify.Shape();
        Handle(BRepTools_History) merges = unify.History();
        std::vector<TopoDS_Shape> wholes;  // the joined edges
        // The cuts' pieces of one curve (a crest) joined into one edge, in the same history
        if (!unified.IsNull() && !merges.IsNull()) {
            TopoDS_Shape joined;
            if (const Handle(BRepTools_History) joins
                = joinPiecesOfOneCurve(unified, freeVertices, joined, wholes);
                !joins.IsNull()) {
                // Merge() carries only what the face merge recorded: a shape it left as it was
                // (a crest's piece, a face it didn't touch) takes its join history directly
                TopTools_IndexedMapOfShape untouched;
                TopTools_IndexedMapOfShape all;
                TopExp::MapShapes(fresh.getShape(), all);
                for (int i = 1; i <= all.Extent(); ++i) {
                    if (!merges->IsRemoved(all(i)) && merges->Modified(all(i)).IsEmpty()
                        && merges->Generated(all(i)).IsEmpty()) {
                        untouched.Add(all(i));
                    }
                }
                merges->Merge(joins);
                for (int i = 1; i <= untouched.Extent(); ++i) {
                    const TopoDS_Shape& kept = untouched(i);
                    for (const TopoDS_Shape& made : joins->Modified(kept)) {
                        const TopTools_ListOfShape& now = merges->Modified(kept);
                        if (std::none_of(now.begin(), now.end(), [&](const TopoDS_Shape& s) {
                                return s.IsSame(made);
                            })) {
                            merges->AddModified(kept, made);
                        }
                    }
                    // a piece is modified into its joined edge, not removed (the reshape
                    // removes all but the first: Remove() would drop that modification)
                    if (joins->IsRemoved(kept) && joins->Modified(kept).IsEmpty()) {
                        merges->Remove(kept);
                    }
                }
                unified = joined;
            }
        }
        auto props = [](const TopoDS_Shape& s, bool volume) {
            GProp_GProps gprops;
            if (volume) {
                BRepGProp::VolumeProperties(s, gprops);
            }
            else {
                BRepGProp::SurfaceProperties(s, gprops);
            }
            return gprops.Mass();
        };
        // The faces keep their surfaces, so the geometry can't change: the gate catches a face
        // lost or doubled (1e-2 of the area and more). Gauss integration over a long B-spline
        // face and over its pieces differs by up to 3e-7 (a helix of 3 turns), hence 1e-6.
        auto same = [](double a, double b) {
            return std::fabs(a - b) <= 1e-6 * std::fabs(b) + Precision::Confusion();
        };
        auto count = [](const TopoDS_Shape& s, TopAbs_ShapeEnum type) {
            int n = 0;
            for (TopExp_Explorer xp(s, type); xp.More(); xp.Next()) {
                ++n;
            }
            return n;
        };
        const bool closed = shape.isClosed();
        if (unified.IsNull() || count(unified, TopAbs_FACE) >= count(shape.getShape(), TopAbs_FACE)
            || count(unified, TopAbs_SOLID) != count(shape.getShape(), TopAbs_SOLID)
            || !same(props(unified, false), props(shape.getShape(), false))
            || (closed
                && !same(std::fabs(props(unified, true)), std::fabs(props(shape.getShape(), true))))
            || !BRepCheck_Analyzer(unified).IsValid()) {
            return false;
        }
        const Part::MapperHistory history(merges);
        TopoShape result(shape.Tag, shape.Hasher, shape.getHistoryAlgorithm());
        result.makeShapeWithElementMap(unified, history, {fresh}, op);
        Part::restoreWholeFaceNamesSafely(result, fresh, history);
        Part::restoreWholeFaceNamesSafely(result, fresh, history, TopAbs_EDGE);
        firstNameFromTheStart(result, fresh, merges, wholes);
        result.fixSolidOrientation();
        if (result.isClosed() != closed) {
            return false;
        }
        shape = result;
        return true;
    }
    catch (const Standard_Failure&) {
        return false;
    }
}
