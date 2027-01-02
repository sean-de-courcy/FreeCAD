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
#include <map>
#include <numbers>
#include <optional>
#include <ranges>
#include <set>
#include <tuple>
#include <Bnd_Box.hxx>
#include <BRep_Builder.hxx>
#include <BRep_Tool.hxx>
#include <BRepAlgoAPI_BuilderAlgo.hxx>
#include <BRepAdaptor_Curve.hxx>
#include <BRepAdaptor_Surface.hxx>
#include <BRepBndLib.hxx>
#include <BRepBuilderAPI_Copy.hxx>
#include <BRepBuilderAPI_MakeEdge.hxx>
#include <BRepBuilderAPI_MakeFace.hxx>
#include <BRepClass_FaceClassifier.hxx>
#include <BRepExtrema_DistShapeShape.hxx>
#include <BRepGProp.hxx>
#include <BRepGProp_Face.hxx>
#include <BRepLProp_SLProps.hxx>
#include <BRepProj_Projection.hxx>
#include <Extrema_ExtCC.hxx>
#include <Extrema_POnCurv.hxx>
#include <Geom_Surface.hxx>
#include <gp_Circ.hxx>
#include <gp_Lin.hxx>
#include <gp_Pln.hxx>
#include <gp_Trsf.hxx>
#include <GProp_GProps.hxx>
#include <Precision.hxx>
#include <ShapeAnalysis.hxx>
#include <Standard_Version.hxx>
#include <TopExp.hxx>
#include <TopExp_Explorer.hxx>
#include <TopoDS_Face.hxx>
#include <TopoDS.hxx>
#include <TopoDS_Compound.hxx>
#include <TopoDS_Vertex.hxx>
#include <TopoDS_Wire.hxx>
#include <TopTools_IndexedDataMapOfShapeListOfShape.hxx>
#include <TopTools_IndexedMapOfShape.hxx>
#include <TopTools_ListOfShape.hxx>


#include <App/Document.h>
#include <App/Datums.h>
#include <App/ElementNamingUtils.h>
#include <App/ElementSolver.h>
#include <Base/Converter.h>
#include <Base/Reader.h>
#include <Base/Tools.h>
#include <Base/Translation.h>
#include <Mod/Part/App/AttachExtension.h>
#include <Mod/Part/App/FaceMakerCheese.h>
#include <Mod/Part/App/MassProperties.h>
#include <Mod/Part/App/Tools.h>
#include <Mod/Part/App/TopoShapeOpCode.h>

#include "Body.h"
#include "FeatureExtrude.h"
#include "FeatureSketchBased.h"
#include "ProfileRegions.h"
#include "DatumLine.h"
#include "DatumPlane.h"
#include "PartDesignParameter.h"
#include "StraightEdge.h"
#include "StudioOwner.h"
#include "Mod/Part/App/Geometry.h"


FC_LOG_LEVEL_INIT("PartDesign", true, true);

using namespace PartDesign;

double PartDesign::normalizeAngleRadians(double angle)
{
    constexpr double fullRotation = 2.0 * std::numbers::pi;
    angle = Base::fmod(angle, fullRotation);
    return fullRotation - angle < Precision::Angular() ? 0.0 : angle;
}

PROPERTY_SOURCE(PartDesign::ProfileBased, PartDesign::FeatureAddSub)

const char* ProfileBased::StartTypesEnums[] = {"Profile plane", "Offset", "Reference", nullptr};

ProfileBased::ProfileBased()
{
    ADD_PROPERTY_TYPE(Profile, (nullptr), "SketchBased", App::Prop_None, "Reference to sketch");
    if (PartDesignParameter::instance()->getNamingMultiMatch()) {
        Profile.useMultipleMatchedNames(true);
        Profile.allowDuplicateLinks(false);
    }
    ADD_PROPERTY_TYPE(Midplane, (0), "SketchBased", App::Prop_None, "Extrude symmetric to sketch face");
    ADD_PROPERTY_TYPE(Reversed, (0), "SketchBased", App::Prop_None, "Reverse extrusion direction");
    ADD_PROPERTY_TYPE(
        UpToFace,
        (nullptr),
        "Side1",
        (App::PropertyType)(App::Prop_None),
        "Face where feature will end"
    );
    ADD_PROPERTY_TYPE(
        UpToShape,
        (nullptr),
        "Side1",
        (App::PropertyType)(App::Prop_None),
        "Shape where feature will end"
    );
    ADD_PROPERTY_TYPE(
        UpToFace2,
        (nullptr),
        "Side2",
        (App::PropertyType)(App::Prop_None),
        "Face where feature will end"
    );
    ADD_PROPERTY_TYPE(
        UpToShape2,
        (nullptr),
        "Side2",
        (App::PropertyType)(App::Prop_None),
        "Shape where feature will end"
    );
    ADD_PROPERTY_TYPE(
        AllowMultiFace,
        (false),
        "SketchBased",
        App::Prop_None,
        "Allow multiple faces in profile"
    );
}

// What places a feature's result: its profile, a Loft's sections, a Pipe's spines, the up-to
// faces and shapes, a revolution's axis (F2: a Pad up to another Body's top stopped where that
// top would be in this Body). Not what they are attached to: the attacher reads each support in
// its own Body and maps it, and re-places the attachment when a Body moves (ops#318). The check
// is PartDesign::Feature's (ops#325)
std::vector<const char*> ProfileBased::placerProperties() const
{
    return {"Profile", "Sections", "Spine", "AuxiliarySpine", "UpToFace",
            "UpToFace2", "UpToShape", "UpToShape2", "ReferenceAxis"};
}

short ProfileBased::mustExecute() const
{
    if (Profile.isTouched() || Midplane.isTouched() || Reversed.isTouched() || UpToFace.isTouched()
        || UpToFace2.isTouched() || UpToShape.isTouched() || UpToShape2.isTouched()) {
        return 1;
    }
    return PartDesign::FeatureAddSub::mustExecute();
}

void ProfileBased::setupObject()
{
    AllowMultiFace.setValue(true);
}

void ProfileBased::positionByPrevious()
{
    Part::Feature* feat = getBaseObject(/* silent = */ true);
    if (feat) {
        this->Placement.setValue(feat->Placement.getValue());
    }
    else if (!getVerifiedSketch(/* silent = */ true)) {
        // No base and a profile that isn't a sketch (a face of a feature in another Body,
        // ops#308 T1): placed as that feature, as when it was taken as the base
        this->Placement.setValue(getVerifiedObject()->Placement.getValue());
    }
    else {
        // no base. Use either Sketch support's placement, or sketch's placement itself.
        Part::Part2DObject* sketch = getVerifiedSketch();
        App::DocumentObject* support = sketch->AttachmentSupport.getValue();
        if (support && support->isDerivedFrom<App::GeoFeature>()) {
            // A support in another Body is placed in that Body: mapped into this one (ops#318)
            bool across = false;
            const auto frame = Attacher::AttachEngine::linkFrame(this, support, &across);
            const auto placement = static_cast<App::GeoFeature*>(support)->Placement.getValue();
            this->Placement.setValue(across ? frame * placement : placement);
        }
        else {
            this->Placement.setValue(sketch->Placement.getValue());
        }
    }
}

void ProfileBased::transformPlacement(const Base::Placement& transform)
{
    Part::Feature* feat = getBaseObject(/* silent = */ true);
    if (feat) {
        feat->transformPlacement(transform);
    }
    else {
        Part::Part2DObject* sketch = getVerifiedSketch();
        sketch->transformPlacement(transform);
    }
    positionByPrevious();
}

namespace
{
// What a profile feature with no profile says. An Extrude says it in Onshape's words (hands-on
// check R3, ops#640: "Select face or sketch region to extrude"); the other profile features keep
// their own until Onshape's words for them are seen
const char* noProfileMessage(const ProfileBased* feature, const char* otherwise)
{
    return feature->isDerivedFrom<FeatureExtrude>() ? "Select face or sketch region to extrude"
                                                    : otherwise;
}
}  // namespace

Part::Part2DObject* ProfileBased::getVerifiedSketch(bool silent) const
{
    App::DocumentObject* result = Profile.getValue();
    const char* err = nullptr;

    if (!result) {
        err = noProfileMessage(this, "No profile linked at all");
    }
    else {
        if (!result->isDerivedFrom<Part::Part2DObject>()) {
            err = "Linked object is not a Sketch or Part2DObject";
            result = nullptr;
        }
    }

    if (!silent && err) {
        throw Base::RuntimeError(err);
    }

    return static_cast<Part::Part2DObject*>(result);
}

Part::Feature* ProfileBased::getVerifiedObject(bool silent) const
{

    App::DocumentObject* result = Profile.getValue();
    const char* err = nullptr;

    if (!result) {
        err = noProfileMessage(this, "No object linked");
    }
    else {
        if (!result->isDerivedFrom<Part::Feature>()) {
            err = "Linked object is not a Sketch, Part2DObject or Feature";
        }
    }

    if (!silent && err) {
        throw Base::RuntimeError(err);
    }

    return static_cast<Part::Feature*>(result);
}
TopoShape ProfileBased::getTopoShapeVerifiedFace(
    bool silent,
    bool allowOpen,
    const App::DocumentObject* profile,
    const std::vector<std::string>& _subs
) const
{
    auto obj = profile ? profile : Profile.getValue();
    if (!obj || !obj->getNameInDocument()) {
        if (silent) {
            return makeTopoShape();
        }
        throw Base::ValueError(
            profile ? "No profile linked" : noProfileMessage(this, "No profile linked")
        );
    }
    const auto& subs = profile ? _subs : Profile.getSubValues();
    try {
        TopoShape shape = makeTopoShape();
        if (AllowMultiFace.getValue()) {
            if (subs.empty()) {
                shape = Part::Feature::getTopoShape(
                    obj,
                    Part::ShapeOption::ResolveLink | Part::ShapeOption::Transform
                );
            }
            else {
                std::vector<TopoShape> shapes;
                // In a reference solver document the elements that are gone are skipped: the
                // feature computes on the rest, with a warning from the recompute check (ops#127).
                // Only for the feature's own Profile: another link's lost picks (a pipe's
                // sections) must not be skipped by this property's rule (review r1, T4)
                const bool partial
                    = !profile && Profile.isPartialAllowed() && Profile.inSolverDocument();
                for (auto& sub : subs) {
                    if (partial && Data::hasMissingElement(sub.c_str())) {
                        continue;
                    }
                    auto subshape = Part::Feature::getTopoShape(
                        obj,
                        Part::ShapeOption::NeedSubElement | Part::ShapeOption::ResolveLink
                            | Part::ShapeOption::Transform,
                        sub.c_str()
                    );


                    if (subshape.isNull()) {
                        if (silent) {
                            return {};
                        }
                        FC_THROWM(
                            Base::CADKernelError,
                            "Sub shape not found: " << obj->getFullName() << "." << sub
                        );
                    }
                    shapes.push_back(subshape);
                }
                shape.makeElementCompound(shapes);
                // Picked regions that share a side make one face, as in Onshape
                shape = mergeAdjacentRegions(obj, subs, shape);
            }
        }
        else {
            std::string sub;
            if (!obj->isDerivedFrom<Part::Part2DObject>()) {
                if (!subs.empty()) {
                    sub = subs[0];
                }
            }
            shape = Part::Feature::getTopoShape(
                obj,
                (sub.empty() ? Part::ShapeOption::NoFlag : Part::ShapeOption::NeedSubElement)
                    | Part::ShapeOption::ResolveLink | Part::ShapeOption::Transform,
                sub.c_str()
            );
        }
        if (shape.isNull()) {
            if (silent) {
                return shape;
            }
            throw Base::CADKernelError("Linked shape object is empty");
        }
        TopoShape openshape = makeTopoShape();
        if (!shape.hasSubShape(TopAbs_FACE)) {
            try {
                if (!shape.hasSubShape(TopAbs_WIRE)) {
                    shape = shape.makeElementWires();
                }
                if (shape.hasSubShape(TopAbs_WIRE)) {
                    shape.Hasher = getDocument()->getStringHasher();
                    // A whole sketch is Onshape's regions: every region of its curves but those
                    // whose outer boundary is another's inner boundary, adjacent ones merged
                    // (feat/profile-regions). Where its loops give the same faces, they are made
                    // as before, with the names files saved before have.
                    bool regions = false;
                    if (!allowOpen && subs.empty() && AllowMultiFace.getValue()
                        && obj->getLinkedObject(true)->isDerivedFrom<Part::Part2DObject>()) {
                        WholeSketchRegions rule(obj, shape);
                        TopoShape faces = makeTopoShape();
                        if (rule.sameAsLoops()) {
                            try {
                                faces = withoutOpenCurves(shape);
                                if (!faces.isNull()) {
                                    faces = faces.makeElementFace();  // FaceMakerBullseye
                                }
                            }
                            catch (const Base::Exception&) {
                                faces = makeTopoShape();
                            }
                            catch (const Standard_Failure&) {
                                faces = makeTopoShape();
                            }
                            if (!rule.matches(faces)) {
                                faces = makeTopoShape();
                            }
                        }
                        if (faces.isNull()) {
                            faces = rule.faces();
                        }
                        if (faces.isNull()) {
                            throw Base::CADKernelError("The sketch has no closed region");
                        }
                        shape = faces;
                        regions = true;
                    }
                    if (!regions && !allowOpen) {
                        // The faces come from the closed loops; open curves are ignored, as
                        // in Onshape (ops#631)
                        shape = withoutOpenCurves(shape);
                        if (shape.isNull()) {
                            throw Base::CADKernelError(
                                obj->isDerivedFrom<Part::Part2DObject>()
                                    ? "The sketch has no closed region"
                                    : "The profile has no closed region"
                            );
                        }
                    }
                    else if (!regions) {
                        std::vector<TopoShape> openwires;
                        std::vector<TopoShape> wires;
                        for (auto& wire : shape.getSubTopoShapes(TopAbs_WIRE)) {
                            if (!wire.isClosed()) {
                                openwires.push_back(wire);
                            }
                            else {
                                wires.push_back(wire);
                            }
                        }
                        if (openwires.size()) {
                            openshape.makeElementCompound(
                                openwires,
                                nullptr,
                                TopoShape::SingleShapeCompoundCreationPolicy::returnShape
                            );
                            if (wires.empty()) {
                                shape = makeTopoShape();
                            }
                            else {
                                shape.makeElementCompound(
                                    wires,
                                    nullptr,
                                    TopoShape::SingleShapeCompoundCreationPolicy::returnShape
                                );
                            }
                        }
                    }
                    if (!regions && !shape.isNull()) {
                        if (AllowMultiFace.getValue()) {
                            shape = shape.makeElementFace();  // default to use FaceMakerBullseye
                        }
                        else {
                            shape = shape.makeElementFace(nullptr, "Part::FaceMakerCheese");
                        }
                    }
                }
            }
            catch (const Base::Exception&) {
                if (silent) {
                    return makeTopoShape();
                }
                throw;
            }
            catch (const Standard_Failure&) {
                if (silent) {
                    return makeTopoShape();
                }
                throw;
            }
        }
        int count = shape.countSubShapes(TopAbs_FACE);
        if (!count && !allowOpen) {
            if (silent) {
                return makeTopoShape();
            }
            throw Base::CADKernelError("Cannot make face from profile");
        }

        if (!openshape.isNull()) {
            if (shape.isNull()) {
                shape = openshape;
            }
            else {
                shape.makeElementCompound({shape, openshape});
            }
        }
        if (count > 1) {
            if (AllowMultiFace.getValue() || obj->isDerivedFrom<Part::Part2DObject>()) {
                return shape;
            }
            FC_WARN("Found more than one face from profile");
        }
        if (!openshape.isNull()) {
            return shape;
        }
        if (count) {
            return shape.getSubTopoShape(TopAbs_FACE, 1);
        }
        return shape;
    }
    catch (Standard_Failure&) {
        if (silent) {
            return makeTopoShape();
        }
        throw;
    }
}

App::DocumentObjectExecReturn* ProfileBased::recompute()
{
    App::DocumentObjectExecReturn* result = nullptr;
    try {
        result = FeatureAddSub::recompute();
    }
    catch (const Base::AbortException&) {
        throw;
    }
    catch (const Base::MemoryException&) {
        throw;
    }
    catch (Base::Exception& e) {
        App::DocumentObjectExecReturn said(e.what(), this);
        withOpenOutline(this, &said);
        e.setMessage(said.Why);
        throw;
    }
    return withOpenOutline(this, result);
}

// TODO: Toponaming April 2024 Deprecated in favor of TopoShape method.  Remove when possible.
TopoDS_Shape ProfileBased::getVerifiedFace(bool silent) const
{

    App::DocumentObject* result = Profile.getValue();
    const char* err = nullptr;
    std::string _err;

    if (!result) {
        err = noProfileMessage(this, "No profile linked");
    }
    else if (AllowMultiFace.getValue()) {
        try {
            auto shape = getProfileShape();
            if (shape.isNull()) {
                err = "Linked shape object is empty";
            }
            else {
                auto faces = shape.getSubTopoShapes(TopAbs_FACE);
                if (faces.empty()) {
                    if (!shape.hasSubShape(TopAbs_WIRE)) {
                        shape = shape.makeWires();
                    }
                    if (shape.hasSubShape(TopAbs_WIRE)) {
                        // Open curves are ignored, as in getTopoShapeVerifiedFace (ops#631:
                        // the Helix's centre and pitch come from here)
                        auto regions = Profile.getSubValues().empty()
                                && result->getLinkedObject(true)->isDerivedFrom<Part::Part2DObject>()
                            ? getTopoShapeVerifiedFace(true)
                            : TopoShape();
                        if (!regions.isNull() && regions.hasSubShape(TopAbs_FACE)) {
                            // A whole sketch: Onshape's regions, as the feature's own profile
                            // (feat/profile-regions)
                            shape = regions;
                        }
                        else if (shape = withoutOpenCurves(shape); shape.isNull()) {
                            err = "The sketch has no closed region";
                        }
                        else {
                            shape = shape.makeFace(nullptr, "Part::FaceMakerBullseye");
                        }
                    }
                    else {
                        err = "Cannot make face from profile";
                    }
                }
                else if (faces.size() == 1) {
                    shape = faces.front();
                }
                else {
                    shape = makeTopoShape(false).makeCompound(faces);
                }
            }
            if (!err) {
                return shape.getShape();
            }
        }
        catch (Standard_Failure& e) {
            _err = e.GetMessageString();
            err = _err.c_str();
        }
    }
    else {
        if (result->isDerivedFrom<Part::Part2DObject>()) {

            auto wires = getProfileWires();
            return Part::FaceMakerCheese::makeFace(wires);
        }
        else if (result->isDerivedFrom<Part::Feature>()) {
            if (Profile.getSubValues().empty()) {
                err = "Linked object has no subshape specified";
            }
            else {

                const Part::TopoShape& shape = Profile.getValue<Part::Feature*>()->Shape.getShape();
                TopoDS_Shape sub = shape.getSubShape(Profile.getSubValues()[0].c_str());
                if (sub.ShapeType() == TopAbs_FACE) {
                    return TopoDS::Face(sub);
                }
                else if (sub.ShapeType() == TopAbs_WIRE) {

                    auto wire = TopoDS::Wire(sub);
                    if (!wire.Closed()) {
                        err = "Linked wire is not closed";
                    }
                    else {
                        BRepBuilderAPI_MakeFace mk(wire);
                        mk.Build();
                        return TopoDS::Face(mk.Shape());
                    }
                }
                else {
                    err = "Linked Subshape cannot be used";
                }
            }
        }
        else {
            err = "Linked object is neither Sketch, Part2DObject or Part::Feature";
        }
    }

    if (!silent && err) {
        throw Base::RuntimeError(err);
    }

    return TopoDS_Face();
}

std::string ProfileBased::missingElements(
    const App::DocumentObject* obj,
    const std::vector<std::string>& subs,
    bool sketchVertices
)
{
    std::string missing;
    bool vertexOnly = sketchVertices && obj && obj->isDerivedFrom<Part::Part2DObject>();
    for (const auto& sub : subs) {
        if (!obj || !Data::hasMissingElement(sub.c_str())) {
            continue;
        }
        const char* element = Data::findElementName(sub.c_str());
        std::string name(element + std::strlen(Data::MISSING_PREFIX));
        if (vertexOnly && !name.starts_with("Vertex")) {
            continue;
        }
        missing += (missing.empty() ? "" : ", ") + std::string(obj->Label.getValue()) + '.'
            + std::string(sub.c_str(), element - sub.c_str()) + name;
    }
    return missing;
}

namespace
{

const char* const openCurvesMessage =
    "Open curves of the sketch touch or close its regions: select the regions to use, or make "
    "the curves construction geometry";

/// Which edges lie on a loop of the graph they make (Tarjan's bridges). The graph's nodes are
/// the edges' end points, merged within their tolerances; an edge closed on itself (a circle)
/// is a loop of its own.
std::vector<bool> edgesOnLoops(const std::vector<TopoDS_Edge>& edges)
{
    struct Link
    {
        int edge;
        int next;
    };
    // The nodes, found through a grid of cells twice the largest vertex tolerance wide: two
    // end points within their tolerances lie in the same or neighbouring cells
    std::vector<std::array<TopoDS_Vertex, 2>> ends(edges.size());
    double tolerance = Precision::Confusion();
    for (size_t i = 0; i < edges.size(); ++i) {
        TopExp::Vertices(edges[i], ends[i][0], ends[i][1]);
        for (const auto& vertex : ends[i]) {
            if (!vertex.IsNull()) {
                tolerance = std::max(tolerance, BRep_Tool::Tolerance(vertex));
            }
        }
    }
    const double cellSize = 2 * tolerance;
    using Cell = std::array<long long, 3>;
    auto cellOf = [cellSize](const gp_Pnt& point) {
        return Cell {
            static_cast<long long>(std::floor(point.X() / cellSize)),
            static_cast<long long>(std::floor(point.Y() / cellSize)),
            static_cast<long long>(std::floor(point.Z() / cellSize)),
        };
    };
    std::map<Cell, std::vector<int>> grid;
    std::vector<TopoDS_Vertex> nodes;
    auto nodeOf = [&](const TopoDS_Vertex& vertex) {
        gp_Pnt point = BRep_Tool::Pnt(vertex);
        Cell cell = cellOf(point);
        for (long long dx = -1; dx <= 1; ++dx) {
            for (long long dy = -1; dy <= 1; ++dy) {
                for (long long dz = -1; dz <= 1; ++dz) {
                    auto found = grid.find({cell[0] + dx, cell[1] + dy, cell[2] + dz});
                    if (found == grid.end()) {
                        continue;
                    }
                    for (int i : found->second) {
                        if (nodes[i].IsSame(vertex)
                            || point.Distance(BRep_Tool::Pnt(nodes[i]))
                                <= BRep_Tool::Tolerance(nodes[i]) + BRep_Tool::Tolerance(vertex)) {
                            return i;
                        }
                    }
                }
            }
        }
        nodes.push_back(vertex);
        grid[cell].push_back(static_cast<int>(nodes.size() - 1));
        return static_cast<int>(nodes.size() - 1);
    };
    std::vector<std::vector<Link>> links;
    for (size_t i = 0; i < edges.size(); ++i) {
        if (ends[i][0].IsNull() || ends[i][1].IsNull()) {
            continue;
        }
        int from = nodeOf(ends[i][0]);
        int to = nodeOf(ends[i][1]);
        links.resize(nodes.size());
        if (from != to) {
            links[from].push_back({static_cast<int>(i), to});
            links[to].push_back({static_cast<int>(i), from});
        }
    }
    // Tarjan's bridges, iterative: a sketch's open wire can have tens of thousands of edges
    std::vector<bool> onLoop(edges.size(), true);
    std::vector<int> order(nodes.size(), 0);
    std::vector<int> low(nodes.size(), 0);
    struct Frame
    {
        int node;
        int via;
        size_t link;
    };
    std::vector<Frame> stack;
    int count = 0;
    for (size_t root = 0; root < nodes.size(); ++root) {
        if (order[root]) {
            continue;
        }
        order[root] = low[root] = ++count;
        stack.push_back({static_cast<int>(root), -1, 0});
        while (!stack.empty()) {
            Frame& frame = stack.back();
            if (frame.link < links[frame.node].size()) {
                const Link link = links[frame.node][frame.link++];
                if (link.edge == frame.via) {
                    continue;
                }
                if (order[link.next]) {
                    low[frame.node] = std::min(low[frame.node], order[link.next]);
                }
                else {
                    order[link.next] = low[link.next] = ++count;
                    stack.push_back({link.next, link.edge, 0});
                }
                continue;
            }
            const Frame done = frame;
            stack.pop_back();
            if (!stack.empty()) {
                int parent = stack.back().node;
                low[parent] = std::min(low[parent], low[done.node]);
                if (low[done.node] > order[parent]) {
                    onLoop[done.via] = false;
                }
            }
        }
    }
    return onLoop;
}

/// Whether the open curves left out (`dropped`) close a region outside the loops kept
/// (`loops`, closed wires): an open curve that ends on another edge's side or crosses it meets
/// it at no shared vertex. All edges are split where they meet (a general fuse); a piece of a
/// dropped curve that then lies on a loop bounds a region. Each piece touches the others only
/// at its ends, so it lies wholly inside or outside each kept loop: its middle tells which. A
/// piece inside the material (an odd number of kept loops around it, as the face makers nest
/// them) only divides it, as a chord does; any other piece closes a region of its own, which
/// Onshape would add.
bool droppedCurvesCloseARegion(
    const std::vector<TopoDS_Edge>& edges,
    const std::vector<bool>& dropped,
    const std::vector<Part::TopoShape>& loops
)
{
    BRepAlgoAPI_BuilderAlgo fuse;
    TopTools_ListOfShape arguments;
    for (const auto& edge : edges) {
        arguments.Append(edge);
    }
    fuse.SetArguments(arguments);
    fuse.SetNonDestructive(Standard_True);
    fuse.Build();
    if (!fuse.IsDone()) {
        return true;
    }
    std::vector<TopoDS_Edge> pieces;
    std::vector<bool> fromDropped;
    for (size_t i = 0; i < edges.size(); ++i) {
        const TopTools_ListOfShape& images = fuse.Modified(edges[i]);
        if (images.IsEmpty()) {
            pieces.push_back(edges[i]);
            fromDropped.push_back(dropped[i]);
            continue;
        }
        for (TopTools_ListIteratorOfListOfShape it(images); it.More(); it.Next()) {
            for (TopExp_Explorer explorer(it.Value(), TopAbs_EDGE); explorer.More(); explorer.Next()) {
                pieces.push_back(TopoDS::Edge(explorer.Current()));
                fromDropped.push_back(dropped[i]);
            }
        }
    }
    auto onLoop = edgesOnLoops(pieces);
    std::vector<TopoDS_Face> faces;
    for (const auto& loop : loops) {
        BRepBuilderAPI_MakeFace face(TopoDS::Wire(loop.getShape()), Standard_True);
        if (!face.IsDone()) {
            return true;
        }
        faces.push_back(face.Face());
    }
    for (size_t i = 0; i < pieces.size(); ++i) {
        if (!fromDropped[i] || !onLoop[i]) {
            continue;
        }
        BRepAdaptor_Curve curve(pieces[i]);
        gp_Pnt middle = curve.Value((curve.FirstParameter() + curve.LastParameter()) / 2);
        int around = 0;
        for (const auto& face : faces) {
            BRepClass_FaceClassifier classifier(face, middle, Precision::Confusion());
            if (classifier.State() == TopAbs_ON) {
                return true;
            }
            around += classifier.State() == TopAbs_IN ? 1 : 0;
        }
        if (around % 2 == 0) {
            return true;
        }
    }
    return false;
}

}  // namespace

TopoShape ProfileBased::withoutOpenCurves(const TopoShape& shape)
{
    auto wires = shape.getSubTopoShapes(TopAbs_WIRE);
    if (std::ranges::all_of(wires, [](const TopoShape& wire) { return wire.isClosed(); })) {
        return shape;
    }
    // All the wires' edges as one graph, so that a loop split across wires, or closed by an
    // open wire against a closed one, is still seen. A closed wire's edges are on its loop.
    std::vector<TopoShape> edges;
    std::vector<TopoDS_Edge> occEdges;
    std::vector<size_t> wireOf;
    for (size_t i = 0; i < wires.size(); ++i) {
        for (auto& edge : wires[i].getSubTopoShapes(TopAbs_EDGE)) {
            edges.push_back(edge);
            occEdges.push_back(TopoDS::Edge(edge.getShape()));
            wireOf.push_back(i);
        }
    }
    auto onLoop = edgesOnLoops(occEdges);
    if (std::ranges::all_of(onLoop, [](bool loop) { return loop; })) {
        // Open wires whose edges all lie on loops (two loops through one point): the face
        // maker refuses them, as before
        return shape;
    }
    // An open wire with an edge on a loop is a loop and a curve in one wire (a line drawn from a
    // corner or a circle's seam point). Rebuilding the loop from its edges reorders the section
    // wires a loft pairs and renames the faces (reviews pro631-r1 and pro631s-r1fix): it stops,
    // as before ops#631, with the reason
    for (size_t i = 0; i < edges.size(); ++i) {
        if (onLoop[i] && !wires[wireOf[i]].isClosed()) {
            throw Base::CADKernelError(openCurvesMessage);
        }
    }
    // The closed wires as they are, in their order; the open wires are left out
    std::vector<TopoShape> keptWires;
    for (const auto& wire : wires) {
        if (wire.isClosed()) {
            keptWires.push_back(wire);
        }
    }
    std::vector<bool> dropped(onLoop.size());
    std::ranges::transform(onLoop, dropped.begin(), [](bool loop) { return !loop; });
    if (droppedCurvesCloseARegion(occEdges, dropped, keptWires)) {
        throw Base::CADKernelError(openCurvesMessage);
    }
    if (keptWires.empty()) {
        return {};
    }
    TopoShape result(shape);
    result.makeElementCompound(
        keptWires,
        nullptr,
        TopoShape::SingleShapeCompoundCreationPolicy::returnShape
    );
    return result;
}

TopoShape ProfileBased::getProfileShape(Part::ShapeOptions subShapeOptions) const
{
    TopoShape shape;
    const auto& subs = Profile.getSubValues();
    auto profile = Profile.getValue();
    if (subs.empty()) {
        shape = Part::Feature::getTopoShape(
            profile,
            Part::ShapeOption::ResolveLink | Part::ShapeOption::Transform
        );
    }
    else {
        std::vector<TopoShape> shapes;
        // In a reference solver document a sub-element that no longer exists is skipped: the
        // feature computes on the rest, with a warning from the recompute check (ops#127).
        const bool partial = Profile.isPartialAllowed() && Profile.inSolverDocument();
        for (auto& sub : subs) {
            if (partial && Data::hasMissingElement(sub.c_str())) {
                continue;
            }
            shapes.push_back(Part::Feature::getTopoShape(profile, subShapeOptions, sub.c_str()));
            // A sub-element that no longer exists ("?Edge2") gives a null shape, which the
            // compound below would drop: fail instead, naming it (ops#70)
            if (shapes.back().isNull() && !sub.empty() && profile) {
                if (auto missing = missingElements(profile, {sub}); !missing.empty()) {
                    FC_THROWM(Part::NullShapeException, "Missing element in Profile: " << missing);
                }
                FC_THROWM(
                    Part::NullShapeException,
                    "Sub shape not found: " << profile->getFullName() << "." << sub
                );
            }
        }
        shape = makeTopoShape(shape.Tag).makeElementCompound(shapes);
    }
    if (shape.isNull()) {
        throw Part::NullShapeException("Linked shape object is empty");
    }
    return shape;
}


// TODO: Toponaming April 2024 Deprecated in favor of TopoShape method.  Remove when possible.
std::vector<TopoDS_Wire> ProfileBased::getProfileWires() const
{
    std::vector<TopoDS_Wire> result;

    if (!Profile.getValue() || !Profile.getValue()->isDerivedFrom<Part::Feature>()) {
        throw Base::TypeError("No valid profile linked");
    }

    TopoDS_Shape shape;
    if (Profile.getValue()->isDerivedFrom<Part::Part2DObject>()) {
        shape = Profile.getValue<Part::Part2DObject*>()->Shape.getValue();
    }
    else {
        if (Profile.getSubValues().empty()) {
            throw Base::ValueError("No valid subelement linked in Part::Feature");
        }

        shape = Profile.getValue<Part::Feature*>()->Shape.getShape().getSubShape(
            Profile.getSubValues().front().c_str()
        );
    }

    if (shape.IsNull()) {
        throw Base::ValueError("Linked shape object is empty");
    }

    // this is a workaround for an obscure OCC bug which leads to empty tessellations
    // for some faces. Making an explicit copy of the linked shape seems to fix it.
    // The error almost happens when re-computing the shape but sometimes also for the
    // first time
    BRepBuilderAPI_Copy copy(shape);
    shape = copy.Shape();
    if (shape.IsNull()) {
        throw Base::ValueError("Linked shape object is empty");
    }

    TopExp_Explorer ex;
    for (ex.Init(shape, TopAbs_WIRE); ex.More(); ex.Next()) {
        result.push_back(TopoDS::Wire(ex.Current()));
    }
    if (result.empty()) {  // there can be several wires
        throw Base::ValueError("Linked shape object is not a wire");
    }

    return result;
}

std::vector<TopoShape> ProfileBased::getTopoShapeProfileWires() const
{
    // shape copy is a workaround for an obscure OCC bug which leads to empty
    // tessellations for some faces. Making an explicit copy of the linked
    // shape seems to fix it.  The error mostly happens when re-computing the
    // shape but sometimes also for the first time
    auto shape = getProfileShape().makeElementCopy();

    if (shape.hasSubShape(TopAbs_WIRE)) {
        return shape.getSubTopoShapes(TopAbs_WIRE);
    }

    auto wires = shape.makeElementWires().getSubTopoShapes(TopAbs_WIRE);
    if (wires.empty()) {
        throw Part::NullShapeException("Linked shape object is not a wire");
    }
    return wires;
}

// Note: We cannot return a reference, because it will become Null.
// Not clear where, because we check for IsNull() here, but as soon as it is passed out of
// this method, it becomes null!
// TODO: Toponaming April 2024 Deprecated in favor of TopoShape method.  Remove when possible.
const TopoDS_Face ProfileBased::getSupportFace() const
{
    const Part::Part2DObject* sketch = getVerifiedSketch(true);
    if (sketch) {
        return getSupportFace(sketch);
    }

    return getSupportFace(Profile);
}

TopoDS_Face ProfileBased::getSupportFace(const Part::Part2DObject* sketch) const
{
    if (sketch && sketch->MapMode.getValue() == Attacher::mmFlatFace
        && sketch->AttachmentSupport.getValue()) {
        const auto& AttachmentSupport = sketch->AttachmentSupport;
        App::DocumentObject* ref = AttachmentSupport.getValue();

        Part::Feature* part = dynamic_cast<Part::Feature*>(ref);
        if (part) {
            const std::vector<std::string>& sub = AttachmentSupport.getSubValues();
            assert(sub.size() == 1);

            if (sub.at(0).empty()) {
                // This seems to happen when sketch is on a datum plane
                return TopoDS::Face(Feature::makeShapeFromPlane(sketch));
            }

            // get the selected sub shape (a Face)
            const Part::TopoShape& shape = part->Shape.getShape();
            if (shape.getShape().IsNull()) {
                throw Base::ValueError("Sketch support shape is empty!");
            }

            TopoDS_Shape sh = shape.getSubShape(sub[0].c_str());
            if (sh.IsNull()) {
                throw Base::ValueError("Null shape in SketchBased::getSupportFace()!");
            }

            const TopoDS_Face face = TopoDS::Face(sh);
            if (face.IsNull()) {
                throw Base::ValueError("Null face in SketchBased::getSupportFace()!");
            }

            BRepAdaptor_Surface adapt(face);
            if (adapt.GetType() != GeomAbs_Plane) {
                throw Base::TypeError("No planar face in SketchBased::getSupportFace()!");
            }

            return face;
        }
    }
    return TopoDS::Face(Feature::makeShapeFromPlane(sketch));
}

TopoDS_Face ProfileBased::getSupportFace(const App::PropertyLinkSub& link) const
{
    App::DocumentObject* result = link.getValue();
    if (!result) {
        throw Base::RuntimeError("No support linked");
    }

    TopoDS_Face face;
    getFaceFromLinkSub(face, link);
    return face;
}

TopoShape ProfileBased::getTopoShapeSupportFace() const
{
    TopoShape shape;
    const Part::Part2DObject* sketch = getVerifiedSketch(true);
    if (!sketch) {
        shape = getTopoShapeVerifiedFace(true);
    }
    else if (
        sketch->MapMode.getValue() == Attacher::mmFlatFace && sketch->AttachmentSupport.getValue()
    ) {
        const auto& Support = sketch->AttachmentSupport;
        App::DocumentObject* ref = Support.getValue();
        shape = Part::Feature::getTopoShape(
            ref,
            Part::ShapeOption::NeedSubElement | Part::ShapeOption::ResolveLink
                | Part::ShapeOption::Transform,
            Support.getSubValues().empty() ? "" : Support.getSubValues()[0].c_str()
        );
    }
    if (!shape.isNull()) {
        if (shape.shapeType(true) != TopAbs_FACE) {
            if (!shape.hasSubShape(TopAbs_FACE)) {
                throw Base::ValueError("Null face in SketchBased::getSupportFace()!");
            }
            shape = shape.getSubTopoShape(TopAbs_FACE, 1);
        }
        gp_Pln pln;
        if (!shape.findPlane(pln)) {
            throw Base::TypeError("No planar face in SketchBased::getSupportFace()!");
        }

        return shape;
    }
    if (!sketch) {
        throw Base::RuntimeError("No planar support");
    }
    return Feature::makeShapeFromPlane(sketch);
}

int ProfileBased::getSketchAxisCount() const
{
    Part::Part2DObject* sketch = static_cast<Part::Part2DObject*>(Profile.getValue());
    if (!sketch) {
        return -1;  // the link to the sketch is lost
    }
    return sketch->getAxisCount();
}

Part::Feature* ProfileBased::getBaseObject(bool silent) const
{
    // Test the base's class feature.
    Part::Feature* rv = Feature::getBaseObject(/* silent = */ true);
    if (rv) {
        return rv;
    }
    // FreeCAD-CH ops#654 S2: a studio owner has no base feature, never its profile's support:
    // its base is its scope's parts at its place (Feature::getBaseTopoShape())
    if (runsAsStudioOwner(this)) {
        return Feature::getBaseObject(silent);
    }

    // A feature of another Body is never an implicit base: it would import that Body's whole
    // solid as this feature's start (FreeCAD-CH ops#308 T1: a first Pad on a sketch attached
    // to another Body's face came out as that Body plus the Pad). Only the same Body's features
    // remain implicit bases, for legacy files.
    auto inAnotherBody = [this](const App::DocumentObject* obj) {
        auto other = Body::findBodyOf(obj);
        return other && other != Body::findBodyOf(this);
    };

    // getVerifiedObject() may throw it's own exception if fail
    Part::Feature* obj = getVerifiedObject(silent);

    if (!obj) {
        return nullptr;
    }

    if (!obj->isDerivedFrom<Part::Part2DObject>()) {
        return inAnotherBody(obj) ? Feature::getBaseObject(silent) : obj;
    }

    // due to former test we know we have a 2d object
    Part::Part2DObject* sketch = getVerifiedSketch(silent);
    const char* err = nullptr;
    App::DocumentObject* spt = sketch->AttachmentSupport.getValue();
    if (spt) {
        // Attaching to a Body positions the profile but must not import its complete tip shape.
        // The same holds for a feature of another Body (above).
        if (spt->isDerivedFrom<PartDesign::Body>() || inAnotherBody(spt)) {
            return Feature::getBaseObject(silent);
        }
        if (spt->isDerivedFrom<Part::Feature>()) {
            rv = static_cast<Part::Feature*>(spt);
        }
        else {
            err = "No base set, sketch support is not Part::Feature";
        }
    }
    else {
        err = "No base set, no sketch support either";
    }

    if (!silent && err) {
        throw Base::RuntimeError(err);
    }

    return rv;
}

bool ProfileBased::isStudioProfile(
    const App::DocumentObject* owner,
    const App::DocumentObject* topParent,
    const char* subname
)
{
    if (!Part::BodyBase::isStudioPick(owner, topParent, subname)) {
        return false;
    }
    const App::DocumentObject* target = topParent->getSubObjectList(subname).back();
    if (target->isDerivedFrom<Part::Part2DObject>()) {
        return true;
    }
    // A face or edge of another Body's solid: getBaseObject() takes no base from it (ops#308 T1,
    // extended to non-2D Profiles), so a first feature may use it too (ops#325 2a)
    auto ownerBody = owner->isDerivedFrom<Body>() ? static_cast<const Body*>(owner)
                                                  : Body::findBodyOf(owner);
    if (Body::findBodyOf(target) != ownerBody) {
        return true;
    }
    // A face of the owner's own Body: not for a first solid feature, which has none before it
    if (auto feature = freecad_cast<const PartDesign::Feature*>(owner)) {
        return feature->BaseFeature.getValue() != nullptr;
    }
    auto body = freecad_cast<const PartDesign::Body*>(owner);
    if (!body) {
        return false;
    }
    if (body->BaseFeature.getValue()) {
        return true;
    }
    App::DocumentObject* tip = body->Tip.getValue();
    return tip
        && (Body::isSolidFeature(tip) || const_cast<Body*>(body)->getPrevSolidFeature(tip));
}

void ProfileBased::onChanged(const App::Property* prop)
{
    if (prop == &Profile) {
        // if attached to a sketch then mark it as read-only
        this->Placement.setStatus(App::Property::ReadOnly, Profile.getValue() != nullptr);
    }
    else if (prop == &AllowMultiFace) {
        // The reference solver (ops#7): a profile given as faces takes every piece of a split
        // face (Task 2 PR 7; read as One until then). Without AllowMultiFace only the first sub
        // is used, so pieces can't be expanded there.
        Profile.setElementPolicy(
            AllowMultiFace.getValue() ? App::PropertyLinkBase::ElementPolicy::Expand
                                      : App::PropertyLinkBase::ElementPolicy::One
        );
        // Several faces or edges compute on those that resolve when some are gone, with a
        // warning (ops#127, Onshape's rule).
        Profile.setPartialAllowed(AllowMultiFace.getValue());
    }

    FeatureAddSub::onChanged(prop);
}

void ProfileBased::onBaseFeatureRerouted(
    App::DocumentObject* oldBase,
    App::DocumentObject* newBase,
    bool reorder
)
{
    // Sketches are independent objects with their own attachment; leave them
    // alone. Only redirect when Profile references the deleted base directly.
    if (Profile.getValue() && !Profile.getValue()->isDerivedFrom<Part::Part2DObject>()) {
        relinkToMatchingSubelements(Profile, oldBase, newBase, reorder);
    }
}

void ProfileBased::getUpToFaceFromLinkSub(TopoShape& upToFace, const App::PropertyLinkSub& refFace)
{
    App::DocumentObject* ref = refFace.getValue();

    if (!ref) {
        throw Base::ValueError("SketchBased: No face selected");
    }

    if (ref->isDerivedFrom<App::Plane>()) {
        upToFace = makeShapeFromPlane(ref);
        return;
    }

    const auto& subs = refFace.getSubValues();
    // Only one face is used: a link naming several went up to the first alone, past a nearer
    // one, with no error (ops#304). The task panel's face field names one.
    if (subs.size() > 1) {
        throw Base::ValueError(QT_TRANSLATE_NOOP(
            "Exception",
            "The face link names several faces; select a single face"
        ));
    }
    // A studio owner's face: as the part has it just before the owner (ops#848, Onshape UT5)
    if (subs.size() == 1) {
        auto owner = freecad_cast<App::DocumentObject*>(refFace.getContainer());
        std::string why;
        if (TopoShape at = studioElementAt(owner, ref, subs[0], &why);
            at.hasSubShape(TopAbs_FACE)) {
            upToFace = at;
            return;
        }
        if (!why.empty()) {
            throw Base::ValueError(why);
        }
    }
    upToFace = Part::Feature::getTopoShape(
        ref,
        Part::ShapeOption::NeedSubElement | Part::ShapeOption::ResolveLink
            | Part::ShapeOption::Transform,
        subs.empty() ? nullptr : subs[0].c_str()
    );

    if (!upToFace.hasSubShape(TopAbs_FACE)) {
        throw Base::ValueError("SketchBased: Up to face: Failed to extract face");
    }
}

namespace
{
std::optional<double> getPlanarStartReferenceDistance(
    const TopoShape& profileShape,
    const TopoShape& referenceShape,
    const gp_Dir& direction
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

    // OCCT's default integration can put the centre far off on a profile bounded by a long
    // curved B-spline (ops#428)
    gp_Pnt profilePoint;
    if (!Part::MassProperties::centreOfMass(profileShape.getShape(), profilePoint)) {
        return std::nullopt;
    }

    const gp_Dir normal = surface.Plane().Axis().Direction();
    const double denominator = gp_Vec(direction).Dot(gp_Vec(normal));
    if (std::fabs(denominator) <= Precision::Confusion()) {
        return std::nullopt;
    }

    const gp_Vec profileToReference(profilePoint, surface.Plane().Location());
    return profileToReference.Dot(gp_Vec(normal)) / denominator;
}
}  // namespace

double ProfileBased::getStartReferenceOffset(
    const TopoShape& profileShape,
    const App::PropertyLinkSub& reference,
    const gp_Dir& direction,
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

    if (const auto distance = getPlanarStartReferenceDistance(profileShape, referenceShape, direction)) {
        return *distance + offset;
    }

    auto faces = Part::findAllFacesCutBy(referenceShape, profileShape, direction);
    double directionFactor = 1.0;
    if (faces.empty()) {
        gp_Dir oppositeDirection = direction;
        oppositeDirection.Reverse();
        faces = Part::findAllFacesCutBy(referenceShape, profileShape, oppositeDirection);
        directionFactor = -1.0;
    }

    if (faces.empty()) {
        throw Base::ValueError("SketchBased: Start reference does not intersect the profile direction");
    }

    const auto nearest = std::ranges::min_element(faces, {}, &Part::cutTopoShapeFaces::distsq);
    return directionFactor * std::sqrt(nearest->distsq) + offset;
}

TopoShape ProfileBased::moveProfileToStart(
    const TopoShape& profileShape,
    const gp_Dir& direction,
    double offset
)
{
    if (std::fabs(offset) < Precision::Confusion()) {
        return profileShape;
    }

    TopoShape result = profileShape.makeElementCopy();
    gp_Trsf transform;
    transform.SetTranslation(gp_Vec(direction) * offset);
    result.move(transform);
    return result;
}

void ProfileBased::markStartCap(
    TopoShape& solid,
    const TopoShape& profile,
    const char* side,
    bool farCapIsSide2,
    bool startCapNamed
) const
{
    if (getSelectedHistoryAlgorithm() != App::HistoryAlgorithm::V2 || solid.isNull()
        || !solid.hasElementMap() || !profile.hasElementMap()) {
        return;
    }
    constexpr std::array types {"Vertex", "Edge", "Face"};
    std::set<std::string> profileNames;
    for (const char* type : types) {
        const auto count = static_cast<int>(profile.countSubShapes(type));
        for (int i = 1; i <= count; ++i) {
            for (const auto& [name, sids] :
                 profile.getElementMappedNames(Data::IndexedName::fromConst(type, i))) {
                profileNames.insert(name.toString());
            }
        }
    }
    // The copy section appendElementSection() appends, per element type
    const std::vector<Data::MappedName> noNames;
    auto copySection = [&](const char* index, char elementType) {
        return Data::NAME_SECTION_DELIMINATOR
            + Data::MappedName::makeEncodedSection(
                   {},
                   noNames,
                   std::to_string(getID()),
                   Part::OpCodes::Copy,
                   std::string(index),
                   elementType,
                   std::string("0"),
                   {Data::MAPPER_FLAG_MODIFIED},
                   noNames
            );
    };
    auto marked = [&](const Data::MappedName& name, const std::string& section) {
        Data::MappedName result(name);
        result.append(section.c_str());
        return result;
    };
    // A partner's name is topped by this feature's projection section, not an up-to face's name
    // copied onto the far cap. The sections are views into the string, which must outlive them:
    // round 6 split a temporary, and on macOS (CI run 38131094158) the views read freed memory,
    // so no far cap name was marked.
    const std::string tag = std::to_string(getID());
    auto isPartner = [&tag](const Data::MappedName& name) {
        const std::string text = name.toString();
        const auto sections = Data::NameAncestry::splitSections(text);
        if (sections.empty()) {
            return false;
        }
        const auto& last = Data::MappedName::getDecodedMappedName(std::string(sections.back()));
        return !last.empty() && last.back().hasMapperFlag(Data::MAPPER_FLAG_PROJECTION)
            && last.back().iterationTag == tag;
    };

    // Name by name, each marked name made from the name itself: an element may have other names
    // besides, e.g. from an up-to face, and which ones, and their order, depend on OCC's history
    // maps, which differ between platforms. Round 4 marked only elements whose every name was a
    // partner's, and round 5 paired each name with a copy of the shape marked whole by position;
    // but the map keeps an element's later names after its head in another order
    // (MappedNameRef::append), so the pairs could miss: on macOS (CI run 38126049631) the far
    // cap's PRJ name stayed unmarked, and a reference followed it to side 1's far cap.
    std::vector<std::tuple<Data::IndexedName, Data::MappedName, Data::ElementIDRefs>> names;
    // The distinct names marked on each cap: each profile name on the start cap has one partner
    // on the far cap
    std::set<std::string> capNames;
    std::set<std::string> partnerNames;
    for (const char* type : types) {
        const std::string capSection = copySection(side, type[0]);
        const std::string farCapSection = copySection("2", type[0]);
        const auto count = static_cast<int>(solid.countSubShapes(type));
        for (int i = 1; i <= count; ++i) {
            const auto element = Data::IndexedName::fromConst(type, i);
            for (const auto& [name, sids] : solid.getElementMappedNames(element)) {
                if (profileNames.contains(name.toString())) {
                    names.emplace_back(element, marked(name, capSection), sids);
                    capNames.insert(name.toString());
                }
                else if (farCapIsSide2 && isPartner(name)) {
                    names.emplace_back(element, marked(name, farCapSection), sids);
                    partnerNames.insert(name.toString());
                }
                else {
                    names.emplace_back(element, name, sids);
                }
            }
        }
    }
    // Unmarked, the far cap's names are side 1's far cap's when the sides are built apart, and
    // references follow them there: never quietly. One check (PR 243 follow-up F2): the start cap
    // has the profile's names and no far cap name was marked, as on macOS before round 7, when
    // every partner was missed. Counting partners per profile name warned for far caps up to a
    // shape of several faces (more partners) or trimmed ones (fewer). The warning shows in the
    // tree, after any warning the reference report set before execute().
    if (farCapIsSide2 && !capNames.empty() && partnerNames.empty()) {
        const std::string text = "No far cap element was marked as side 2's: a reference to the "
                                 "far cap may move to side 1's far cap when the sides are built "
                                 "apart";
        // The recompute prints the warning (once, ops#391): this line is the developers'
        FC_LOG(getFullName() << ": " << text);
        if (auto doc = getDocument()) {
            const char* previous = doc->getWarningDescription(this);
            doc->setWarning(
                const_cast<ProfileBased*>(this),
                previous && *previous ? std::string(previous) + "\n" + text : text
            );
        }
    }
    // Unmarked, side 1's start cap can't be told from the seam of two sides built apart, and a
    // reference may move between them (PR 264 review L1). A tapered side's start cap is named by
    // the draft, so only an untapered side's is expected to have the profile's names.
    if (startCapNamed && capNames.empty()) {
        FC_WARN(getFullName() << ": no start cap element has the profile's names");
    }
    if (capNames.empty() && partnerNames.empty()) {
        return;
    }
    // A new map, as appendElementSection() makes: the old one may be shared
    solid.resetElementMap(std::make_shared<Data::ElementMap>());
    for (const auto& [element, name, sids] : names) {
        solid.setElementName(element, name, solid.Tag, &sids);
    }
}

int ProfileBased::getUpToShapeFromLinkSubList(
    TopoShape& upToShape,
    const App::PropertyLinkSubList& refShape
)
{
    auto subSets = refShape.getSubListValues();

    // early returns if only one full shape is selected. Not a datum plane: its own shape lies in
    // its coordinate system, which makeTopoShapeFromPlane below places in the body (ops#198)
    if (subSets.size() == 1 && !freecad_cast<App::Plane*>(subSets[0].first)
        && (subSets[0].second.empty() || subSets[0].second[0].empty())) {
        // A part of the studio, whole: as it is at this owner's place, never with the features
        // after it (FreeCAD-CH ops#846, Onshape reads the part at the feature)
        bool isPart = false;
        auto owner = freecad_cast<App::DocumentObject*>(refShape.getContainer());
        if (TopoShape at = studioPartShapeAt(owner, subSets[0].first, isPart); isPart) {
            if (at.isNull()) {
                throw Base::ValueError(QT_TRANSLATE_NOOP(
                    "Exception",
                    "Up to shape: the part has no solid before this feature"
                ));
            }
            upToShape = at;
            return 2;
        }
        // With its placement, as the faces below are taken (ops#200: a datum plane at z = 7)
        upToShape = Part::Feature::getTopoShape(
            subSets[0].first,
            Part::ShapeOption::ResolveLink | Part::ShapeOption::Transform
        );
        return 2;  // 0 and 1 have special treatment but true face count isn't relevant
    }

    int ret = 0;
    std::vector<TopoShape> faceList;
    for (auto& subSet : subSets) {
        auto ref = subSet.first;
        if (ref->isDerivedFrom<App::Plane>()) {
            faceList.push_back(makeTopoShapeFromPlane(ref));
            ret++;
        }
        else {
            if (!ref->isDerivedFrom<Part::Feature>()) {
                throw Base::TypeError("SketchBased: Must be face of a feature");
            }

            auto subStrings = subSet.second;
            if (subStrings.empty() || subStrings[0].empty()) {
                TopoShape baseShape = Part::Feature::getTopoShape(
                    ref,
                    Part::ShapeOption::NeedSubElement | Part::ShapeOption::ResolveLink
                        | Part::ShapeOption::Transform
                );

                for (const auto& face : baseShape.getSubTopoShapes(TopAbs_FACE)) {
                    faceList.push_back(face);
                    ret++;
                }
            }
            else {
                for (auto& subString : subStrings) {
                    TopoShape face = Part::Feature::getTopoShape(
                        ref,
                        Part::ShapeOption::NeedSubElement | Part::ShapeOption::ResolveLink
                            | Part::ShapeOption::Transform,
                        subString.c_str()
                    );
                    face = face.makeElementFace();
                    if (face.isNull()) {
                        throw Base::ValueError("SketchBased: Failed to extract face");
                    }
                    faceList.push_back(face);
                    ret++;
                }
            }
        }
    }
    if (ret == 0) {
        return 0;
    }
    if (ret == 1) {
        upToShape = faceList[0];
        return 1;
    }

    // create a unique shell with all selected faces
    upToShape = upToShape.makeElementCompound(faceList);
    return ret;
}

void ProfileBased::getFaceFromLinkSub(TopoDS_Face& upToFace, const App::PropertyLinkSub& refFace)
{
    App::DocumentObject* ref = refFace.getValue();
    std::vector<std::string> subStrings = refFace.getSubValues();

    if (!ref) {
        throw Base::ValueError("SketchBased: No face selected");
    }

    if (ref->isDerivedFrom<App::Plane>()) {
        upToFace = TopoDS::Face(makeShapeFromPlane(ref));
        return;
    }
    else if (ref->isDerivedFrom<PartDesign::Plane>()) {
        Part::Datum* datum = static_cast<Part::Datum*>(ref);
        upToFace = TopoDS::Face(datum->getShape());
        return;
    }

    if (!ref->isDerivedFrom<Part::Feature>()) {
        throw Base::TypeError("SketchBased: Must be face of a feature");
    }
    Part::TopoShape baseShape = static_cast<Part::Feature*>(ref)->Shape.getShape();

    // Allow an empty sub here - example is a sketch reference (no sub) that creates a face.
    if (subStrings.empty()) {
        throw Base::ValueError("SketchBased: No face selected");
    }
    // TODO: Check for multiple UpToFaces?

    upToFace = TopoDS::Face(baseShape.getSubShape(subStrings[0].c_str()));
    if (upToFace.IsNull()) {
        throw Base::ValueError("SketchBased: Failed to extract face");
    }
}


namespace PartDesign
{
// Whether an extrusion from `profile` along `dir` up to `upToFace` goes the other way: the line
// through the profile's centre meets the face only behind, or, missing the face both ways, its
// surface without limits only behind (FreeCAD-CH P3). Declared where it is used, in
// FeatureExtrude.cpp too, to keep FeatureSketchBased.h as it is.
bool upToFaceBehind(const TopoShape& upToFace, const TopoShape& profile, const gp_Dir& dir)
{
    // The line through the profile's centre meets the face ahead, or behind
    if (!Part::findAllFacesCutBy(upToFace, profile, dir).empty()) {
        return false;
    }
    if (!Part::findAllFacesCutBy(upToFace, profile, dir.Reversed()).empty()) {
        return true;
    }
    // It misses the face both ways: a face beside the profile, or smaller than it. The prism goes
    // up to the face without its limits (makeElementPrismUntil()), and so does Onshape's, so the
    // side of the face's surface decides (FreeCAD-CH P3, rehearsal round 2). Before, such a side
    // was reversed: its prism still reached the face, but the offset moved the face back.
    BRep_Builder builder;
    TopoDS_Compound unlimited;
    builder.MakeCompound(unlimited);
    bool any = false;
    for (TopExp_Explorer it(upToFace.getShape(), TopAbs_FACE); it.More(); it.Next()) {
        Handle(Geom_Surface) surface = BRep_Tool::Surface(TopoDS::Face(it.Current()));
        if (surface.IsNull()) {
            continue;
        }
        BRepBuilderAPI_MakeFace mkFace(surface, Precision::Confusion());
        if (mkFace.IsDone()) {
            builder.Add(unlimited, mkFace.Face());
            any = true;
        }
    }
    // A surface the line misses both ways (one parallel to the direction) is reversed, as before
    return !any || Part::findAllFacesCutBy(TopoShape(unlimited), profile, dir).empty();
}
}  // namespace PartDesign

void ProfileBased::getUpToFace(
    TopoShape& upToFace,
    const TopoShape& support,
    const TopoShape& sketchshape,
    const std::string& method,
    gp_Dir& dir
)
{
    if ((method == "UpToLast") || (method == "UpToFirst")) {
        std::vector<Part::cutTopoShapeFaces> cfaces
            = Part::findAllFacesCutBy(support, sketchshape, dir);
        if (cfaces.empty()) {
            throw Base::ValueError("SketchBased: No faces found in this direction");
        }

        // Find nearest/furthest face
        std::vector<Part::cutTopoShapeFaces>::const_iterator it, it_near, it_far;
        it_near = it_far = cfaces.begin();
        for (it = cfaces.begin(); it != cfaces.end(); it++) {
            if (it->distsq > it_far->distsq) {
                it_far = it;
            }
            else if (it->distsq < it_near->distsq) {
                it_near = it;
            }
        }
        upToFace = (method == "UpToLast" ? it_far->face : it_near->face);
    }
    else if (upToFaceBehind(upToFace, sketchshape, dir)) {
        dir = -dir;
    }

    if (upToFace.shapeType(true) != TopAbs_FACE) {
        if (!upToFace.hasSubShape(TopAbs_FACE)) {
            throw Base::ValueError("SketchBased: Up to face: No face found");
        }
        upToFace = upToFace.getSubTopoShape(TopAbs_FACE, 1);
    }

    TopoDS_Face face = TopoDS::Face(upToFace.getShape());

    // Check that the upToFace does not intersect the sketch face and
    // is not parallel to the extrusion direction
    BRepAdaptor_Surface adapt(face);

    if (adapt.GetType() == GeomAbs_Plane) {
        if (dir.IsNormal(adapt.Plane().Axis().Direction(), Precision::Confusion())) {
            throw Base::ValueError(
                "SketchBased: Up to face: Must not be parallel to extrusion direction!"
            );
        }
    }

    // We must measure from sketchshape, not supportface, here
    if (touchesFace(sketchshape.getShape(), face)) {
        throw Base::ValueError("SketchBased: Up to face: Must not intersect sketch!");
    }
}

namespace
{
// Whether BndLib's box of every face and edge of `shape` holds it: the elementary surfaces and
// curves exactly, B-splines and Beziers by their poles. Others (a surface of revolution or
// extrusion, an offset) are boxed from sample points, and their box can miss the shape between
// them (pre-push review of ops#1146)
bool boxHoldsShape(const TopoDS_Shape& shape)
{
    for (TopExp_Explorer it(shape, TopAbs_FACE); it.More(); it.Next()) {
        switch (BRepAdaptor_Surface(TopoDS::Face(it.Current()), Standard_False).GetType()) {
            case GeomAbs_Plane:
            case GeomAbs_Cylinder:
            case GeomAbs_Cone:
            case GeomAbs_Sphere:
            case GeomAbs_Torus:
            case GeomAbs_BSplineSurface:
            case GeomAbs_BezierSurface:
                break;
            default:
                return false;
        }
    }
    for (TopExp_Explorer it(shape, TopAbs_EDGE); it.More(); it.Next()) {
        const TopoDS_Edge& edge = TopoDS::Edge(it.Current());
        if (BRep_Tool::Degenerated(edge)) {
            continue;
        }
        switch (BRepAdaptor_Curve(edge).GetType()) {
            case GeomAbs_Line:
            case GeomAbs_Circle:
            case GeomAbs_Ellipse:
            case GeomAbs_BSplineCurve:
            case GeomAbs_BezierCurve:
                break;
            default:
                return false;
        }
    }
    return true;
}
}  // namespace

bool ProfileBased::touchesFace(const TopoDS_Shape& profile, const TopoDS_Shape& face)
{
    // Each box holds its shape with the shape's tolerances, from the geometry, not a triangulation
    // (a curved face's triangles can lie inside it), when its faces and edges are of the kinds
    // boxHoldsShape() accepts: boxes further apart than the tolerance are shapes further apart.
    // A void or open box (an unlimited face) says nothing, nor another kind: measured
    Bnd_Box profileBox;
    Bnd_Box faceBox;
    BRepBndLib::Add(profile, profileBox, false);
    BRepBndLib::Add(face, faceBox, false);
    if (!profileBox.IsVoid() && !faceBox.IsVoid() && !profileBox.IsOpen() && !faceBox.IsOpen()
        && boxHoldsShape(profile) && boxHoldsShape(face)) {
        profileBox.Enlarge(Precision::Confusion());
        if (profileBox.IsOut(faceBox)) {
            return false;
        }
    }
    BRepExtrema_DistShapeShape distance(profile, face);
    return distance.Value() < Precision::Confusion();
}

void ProfileBased::getUpToFace(
    TopoShape& upToFace,
    const TopoShape& support,
    const TopoShape& sketchshape,
    const std::string& method,
    const gp_Ax1& axis
)
{
    if ((method == "UpToLast") || (method == "UpToFirst")) {
        std::vector<Part::cutTopoShapeFaces> cfaces
            = Part::findAllFacesCutBy(support, sketchshape, axis);
        if (cfaces.empty()) {
            throw Base::ValueError("SketchBased: No faces found in this direction");
        }

        // Find nearest/furthest face
        std::sort(cfaces.begin(), cfaces.end(), [](const auto& it1, const auto& it2) {
            return it1.distsq < it2.distsq;
        });
        upToFace = (method == "UpToLast" ? cfaces.back().face : cfaces.front().face);
    }

    if (upToFace.shapeType(true) != TopAbs_FACE) {
        if (!upToFace.hasSubShape(TopAbs_FACE)) {
            throw Base::ValueError("SketchBased: Up to face: No face found");
        }
        upToFace = upToFace.getSubTopoShape(TopAbs_FACE, 1);
    }

    TopoDS_Face face = TopoDS::Face(upToFace.getShape());

    // Check that the upToFace does not intersect the sketch face and
    // is not normal to the rotation axis
    BRepAdaptor_Surface adapt(face);
    if (adapt.GetType() == GeomAbs_Plane) {
        if (axis.Direction().IsParallel(adapt.Plane().Axis().Direction(), Precision::Confusion())) {
            throw Base::ValueError("SketchBased: Up to face: Must not be normal to rotation axis!");
        }
    }
}

void ProfileBased::addOffsetToFace(TopoShape& upToFace, const gp_Dir& dir, double offset)
{
    // Move the face in the extrusion direction. Onshape's offset does the same, a slanted face's
    // too (FreeCAD-CH P3: `notes\onshape-facts.md` U2)
    // TODO: For non-planar faces, we could consider offsetting the surface
    if (fabs(offset) > Precision::Confusion()) {
        gp_Trsf mov;
        mov.SetTranslation(offset * gp_Vec(dir));
        TopLoc_Location loc(mov);
        upToFace.move(loc);
    }
}

double ProfileBased::getThroughAllLength() const
{
    TopoShape profileshape;
    TopoShape base;
    profileshape = getTopoShapeVerifiedFace(true);
    base = getBaseTopoShape();
    Bnd_Box box;
    BRepBndLib::Add(base.getShape(), box);

    if (!profileshape.isNull()) {
        BRepBndLib::Add(profileshape.getShape(), box);
    }
    box.SetGap(0.0);
    // The diagonal of the bounding box, plus 1%  extra to eliminate risk of
    // co-planar issues, gives a length that is guaranteed to go through all.
    // The result is multiplied by 2 for the guarantee to work also for the midplane option.
    return 2.02 * sqrt(box.SquareExtent());
}

bool ProfileBased::checkWireInsideFace(const TopoDS_Wire& wire, const TopoDS_Face& face, const gp_Dir& dir)
{
    // Project wire onto the face (face, not surface! So limits of face apply)
    // FIXME: The results of BRepProj_Projection do not seem to be very stable. Sometimes they
    // return no result even in the simplest projection case.
    // FIXME: Checking for Closed() is wrong because this has nothing to do with the wire itself
    // being closed But ShapeAnalysis_Wire::CheckClosed() doesn't give correct results either.
    BRepProj_Projection proj(wire, face, dir);
    return (proj.More() && proj.Current().Closed());
}

bool ProfileBased::checkLineCrossesFace(const gp_Lin& line, const TopoDS_Face& face)
{
    BRepBuilderAPI_MakeEdge mkEdge(line);
    TopoDS_Wire wire = ShapeAnalysis::OuterWire(face);
    BRepExtrema_DistShapeShape distss(wire, mkEdge.Shape(), Precision::Confusion());
    if (distss.IsDone()) {
        if (distss.Value() > Precision::Confusion()) {
            return false;
        }
        // build up map vertex->edge
        TopTools_IndexedDataMapOfShapeListOfShape vertex2Edge;
        TopExp::MapShapesAndAncestors(wire, TopAbs_VERTEX, TopAbs_EDGE, vertex2Edge);

        for (Standard_Integer i = 1; i <= distss.NbSolution(); i++) {
            if (distss.PointOnShape1(i).Distance(distss.PointOnShape2(i)) > Precision::Confusion()) {
                continue;
            }
            BRepExtrema_SupportType type = distss.SupportTypeShape1(i);
            if (type == BRepExtrema_IsOnEdge) {
                TopoDS_Edge edge = TopoDS::Edge(distss.SupportOnShape1(i));
                BRepAdaptor_Curve adapt(edge);
                // create a plane (pnt,dir) that goes through the intersection point and is built of
                // the vectors of the sketch normal and the rotation axis
                gp_Dir normal = BRepAdaptor_Surface(face).Plane().Axis().Direction();
                gp_Dir dir = line.Direction().Crossed(normal);
                gp_Pnt pnt = distss.PointOnShape1(i);

                Standard_Real t;
                distss.ParOnEdgeS1(i, t);
                gp_Pnt p_eps1 = adapt.Value(
                    std::max<double>(adapt.FirstParameter(), t - 10 * Precision::Confusion())
                );
                gp_Pnt p_eps2 = adapt.Value(
                    std::min<double>(adapt.LastParameter(), t + 10 * Precision::Confusion())
                );

                // now check if we get a change in the sign of the distances
                Standard_Real dist_p_eps1_pnt = gp_Vec(p_eps1, pnt).Dot(gp_Vec(dir));
                Standard_Real dist_p_eps2_pnt = gp_Vec(p_eps2, pnt).Dot(gp_Vec(dir));
                // distance to the plane must be noticeable
                if (fabs(dist_p_eps1_pnt) > 5 * Precision::Confusion()
                    && fabs(dist_p_eps2_pnt) > 5 * Precision::Confusion()) {
                    if (dist_p_eps1_pnt * dist_p_eps2_pnt < 0) {
                        return true;
                    }
                }
            }
            else if (type == BRepExtrema_IsVertex) {
                // for a vertex check the two adjacent edges if there is a change of sign
                TopoDS_Vertex vertex = TopoDS::Vertex(distss.SupportOnShape1(i));
                const TopTools_ListOfShape& edges = vertex2Edge.FindFromKey(vertex);
                if (edges.Extent() == 2) {
                    // create a plane (pnt,dir) that goes through the intersection point and is
                    // built of the vectors of the sketch normal and the rotation axis
                    BRepAdaptor_Surface adapt(face);
                    gp_Dir normal = adapt.Plane().Axis().Direction();
                    gp_Dir dir = line.Direction().Crossed(normal);
                    gp_Pnt pnt = distss.PointOnShape1(i);

                    // from the first edge get a point next to the intersection point
                    const TopoDS_Edge& edge1 = TopoDS::Edge(edges.First());
                    BRepAdaptor_Curve adapt1(edge1);
                    Standard_Real dist1 = adapt1.Value(adapt1.FirstParameter()).SquareDistance(pnt);
                    Standard_Real dist2 = adapt1.Value(adapt1.LastParameter()).SquareDistance(pnt);
                    gp_Pnt p_eps1;
                    if (dist1 < dist2) {
                        p_eps1 = adapt1.Value(adapt1.FirstParameter() + 2 * Precision::Confusion());
                    }
                    else {
                        p_eps1 = adapt1.Value(adapt1.LastParameter() - 2 * Precision::Confusion());
                    }

                    // from the second edge get a point next to the intersection point
                    const TopoDS_Edge& edge2 = TopoDS::Edge(edges.Last());
                    BRepAdaptor_Curve adapt2(edge2);
                    Standard_Real dist3 = adapt2.Value(adapt2.FirstParameter()).SquareDistance(pnt);
                    Standard_Real dist4 = adapt2.Value(adapt2.LastParameter()).SquareDistance(pnt);
                    gp_Pnt p_eps2;
                    if (dist3 < dist4) {
                        p_eps2 = adapt2.Value(adapt2.FirstParameter() + 2 * Precision::Confusion());
                    }
                    else {
                        p_eps2 = adapt2.Value(adapt2.LastParameter() - 2 * Precision::Confusion());
                    }

                    // now check if we get a change in the sign of the distances
                    Standard_Real dist_p_eps1_pnt = gp_Vec(p_eps1, pnt).Dot(gp_Vec(dir));
                    Standard_Real dist_p_eps2_pnt = gp_Vec(p_eps2, pnt).Dot(gp_Vec(dir));
                    // distance to the plane must be noticeable
                    if (fabs(dist_p_eps1_pnt) > Precision::Confusion()
                        && fabs(dist_p_eps2_pnt) > Precision::Confusion()) {
                        if (dist_p_eps1_pnt * dist_p_eps2_pnt < 0) {
                            return true;
                        }
                    }
                }
            }
        }
    }

    return false;
}

namespace PartDesign
{
struct gp_Pnt_Less
{
    bool operator()(const gp_Pnt& p1, const gp_Pnt& p2) const
    {
        if (fabs(p1.X() - p2.X()) > Precision::Confusion()) {
            return p1.X() < p2.X();
        }
        if (fabs(p1.Y() - p2.Y()) > Precision::Confusion()) {
            return p1.Y() < p2.Y();
        }
        if (fabs(p1.Z() - p2.Z()) > Precision::Confusion()) {
            return p1.Z() < p2.Z();
        }
        return false;  // points are considered to be equal
    }
};
}  // namespace PartDesign

bool ProfileBased::isQuasiEqual(const TopoDS_Shape& s1, const TopoDS_Shape& s2) const
{
    if (s1.ShapeType() != s2.ShapeType()) {
        return false;
    }
    TopTools_IndexedMapOfShape map1, map2;
    TopExp::MapShapes(s1, TopAbs_VERTEX, map1);
    TopExp::MapShapes(s2, TopAbs_VERTEX, map2);
    if (map1.Extent() != map2.Extent()) {
        return false;
    }

    std::vector<gp_Pnt> p1;
    for (int i = 1; i <= map1.Extent(); i++) {
        const TopoDS_Vertex& v = TopoDS::Vertex(map1.FindKey(i));
        p1.push_back(BRep_Tool::Pnt(v));
    }
    std::vector<gp_Pnt> p2;
    for (int i = 1; i <= map2.Extent(); i++) {
        const TopoDS_Vertex& v = TopoDS::Vertex(map2.FindKey(i));
        p2.push_back(BRep_Tool::Pnt(v));
    }

    std::sort(p1.begin(), p1.end(), gp_Pnt_Less());
    std::sort(p2.begin(), p2.end(), gp_Pnt_Less());

    if (p1.size() != p2.size()) {
        return false;
    }

    std::vector<gp_Pnt>::iterator it = p1.begin(), jt = p2.begin();
    for (; it != p1.end(); ++it, ++jt) {
        if (!(*it).IsEqual(*jt, Precision::Confusion())) {
            return false;
        }
    }

    return true;
}

bool ProfileBased::isEqualGeometry(const TopoDS_Shape& s1, const TopoDS_Shape& s2) const
{
    if (s1.ShapeType() == TopAbs_FACE && s2.ShapeType() == TopAbs_FACE) {
        BRepAdaptor_Surface a1(TopoDS::Face(s1));
        BRepAdaptor_Surface a2(TopoDS::Face(s2));
        if (a1.GetType() == GeomAbs_Plane && a2.GetType() == GeomAbs_Plane) {
            gp_Pln p1 = a1.Plane();
            gp_Pln p2 = a2.Plane();
            if (p1.Distance(p2.Location()) < Precision::Confusion()) {
                const gp_Dir& d1 = p1.Axis().Direction();
                const gp_Dir& d2 = p2.Axis().Direction();
                if (d1.IsParallel(d2, Precision::Confusion())) {
                    return true;
                }
            }
        }
    }
    else if (s1.ShapeType() == TopAbs_EDGE && s2.ShapeType() == TopAbs_EDGE) {
        // Do nothing here
    }
    else if (s1.ShapeType() == TopAbs_VERTEX && s2.ShapeType() == TopAbs_VERTEX) {
        gp_Pnt p1 = BRep_Tool::Pnt(TopoDS::Vertex(s1));
        gp_Pnt p2 = BRep_Tool::Pnt(TopoDS::Vertex(s2));
        return p1.Distance(p2) < Precision::Confusion();
    }

    return false;
}

bool ProfileBased::isParallelPlane(const TopoDS_Shape& s1, const TopoDS_Shape& s2) const
{
    if (s1.ShapeType() == TopAbs_FACE && s2.ShapeType() == TopAbs_FACE) {
        BRepAdaptor_Surface a1(TopoDS::Face(s1));
        BRepAdaptor_Surface a2(TopoDS::Face(s2));
        if (a1.GetType() == GeomAbs_Plane && a2.GetType() == GeomAbs_Plane) {
            gp_Pln p1 = a1.Plane();
            gp_Pln p2 = a2.Plane();
            const gp_Dir& d1 = p1.Axis().Direction();
            const gp_Dir& d2 = p2.Axis().Direction();
            if (d1.IsParallel(d2, Precision::Confusion())) {
                return true;
            }
        }
    }

    return false;
}

double ProfileBased::getReversedAngle(
    const Base::Vector3d& b,
    const Base::Vector3d& v,
    bool* computed
) const
{
    if (computed) {
        *computed = false;
    }
    try {
        Part::Feature* obj = getVerifiedObject();
        TopoShape sketchshape = getTopoShapeVerifiedFace();

        // get centre of gravity of the sketch face (ops#428: the default integration can put it
        // far off on a face bounded by a long curved B-spline)
        GProp_GProps props;
        Part::MassProperties::surfaceProperties(sketchshape.getShape(), props);
        gp_Pnt cog = props.CentreOfMass();
        Base::Vector3d p_cog(cog.X(), cog.Y(), cog.Z());
        // get direction to cog from its projection on the revolve axis
        Base::Vector3d perp_dir = p_cog - p_cog.Perpendicular(b, v);
        // get cross product of projection direction with revolve axis direction
        Base::Vector3d cross = v % perp_dir;
        // get sketch vector pointing away from support material
        Base::Placement SketchPos = obj->Placement.getValue();
        Base::Rotation SketchOrientation = SketchPos.getRotation();
        Base::Vector3d SketchNormal(0, 0, 1);
        SketchOrientation.multVec(SketchNormal, SketchNormal);

        const double angle = SketchNormal * cross;
        if (computed) {
            *computed = true;
        }
        return angle;
    }
    catch (...) {
        return Reversed.getValue() ? 1 : 0;
    }
}

void ProfileBased::getAxis(
    const App::DocumentObject* pcReferenceAxis,
    const std::vector<std::string>& subReferenceAxis,
    Base::Vector3d& base,
    Base::Vector3d& dir,
    ProfileBased::ForbiddenAxis checkAxis
) const
{
    auto verifyAxisFunc =
        [](ProfileBased::ForbiddenAxis checkAxis, const gp_Pln& sketchplane, const gp_Dir& dir) {
            switch (checkAxis) {
                case ForbiddenAxis::NotPerpendicularWithNormal:
                    // If perpendicular to the normal then it's parallel to the plane
                    if (sketchplane.Axis().Direction().IsNormal(dir, Precision::Angular())) {
                        throw Base::ValueError("Axis must not be parallel to the sketch plane");
                    }
                    break;
                case ForbiddenAxis::NotParallelWithNormal:
                    // If parallel with the normal then it's perpendicular to the plane
                    if (sketchplane.Axis().Direction().IsParallel(dir, Precision::Angular())) {
                        throw Base::ValueError("Axis must not be perpendicular to the sketch plane");
                    }
                    break;
                default:
                    break;
            }
        };

    auto getAxisFromEdge = [](const TopoDS_Edge& refEdge, Base::Vector3d& base, Base::Vector3d& dir) {
        if (refEdge.IsNull()) {
            throw Base::ValueError("Failed to extract rotation edge");
        }
        BRepAdaptor_Curve adapt(refEdge);
        gp_Pnt b;
        gp_Dir d;
        if (adapt.GetType() == GeomAbs_Line) {
            b = adapt.Line().Location();
            d = adapt.Line().Direction();
        }
        else if (adapt.GetType() == GeomAbs_Circle) {
            b = adapt.Circle().Location();
            d = adapt.Circle().Axis().Direction();
        }
        else if (!straightEdge(refEdge, b, d)) {  // a B-spline straight by its shape (SW7)
            throw Base::TypeError("Edge must be a straight line, circle or arc of circle");
        }

        base = Base::Vector3d(b.X(), b.Y(), b.Z());
        dir = Base::Vector3d(d.X(), d.Y(), d.Z());
    };

    dir = Base::Vector3d(0, 0, 0);  // If unchanged signals that no valid axis was found
    if (!pcReferenceAxis || subReferenceAxis.empty()) {
        return;
    }

    App::DocumentObject* profile = Profile.getValue();
    gp_Pln sketchplane;

    // FreeCAD-CH (ops#1409): a Revolve or Groove opened with an axis and no profile yet (the
    // Profile field armed) reaches here from its dialog's suggestion; that dereferenced null
    if (!profile) {
        throw Base::ValueError("No profile to revolve");
    }
    if (profile->isDerivedFrom<Part::Part2DObject>()) {
        Part::Part2DObject* sketch = getVerifiedSketch();
        Base::Placement SketchPlm = sketch->Placement.getValue();
        Base::Vector3d SketchVector = Base::Vector3d(0, 0, 1);
        Base::Rotation SketchOrientation = SketchPlm.getRotation();
        SketchOrientation.multVec(SketchVector, SketchVector);
        Base::Vector3d SketchPos = SketchPlm.getPosition();
        sketchplane = gp_Pln(
            gp_Pnt(SketchPos.x, SketchPos.y, SketchPos.z),
            gp_Dir(SketchVector.x, SketchVector.y, SketchVector.z)
        );

        if (pcReferenceAxis == profile) {
            bool hasValidAxis = false;
            Base::Axis axis;
            if (subReferenceAxis[0] == "V_Axis") {
                hasValidAxis = true;
                axis = sketch->getAxis(Part::Part2DObject::V_Axis);
            }
            else if (subReferenceAxis[0] == "H_Axis") {
                hasValidAxis = true;
                axis = sketch->getAxis(Part::Part2DObject::H_Axis);
            }
            else if (subReferenceAxis[0] == "N_Axis") {
                hasValidAxis = true;
                axis = sketch->getAxis(Part::Part2DObject::N_Axis);
            }
            else if (subReferenceAxis[0].compare(0, 4, "Axis") == 0) {
                int AxId = std::atoi(subReferenceAxis[0].substr(4, 4000).c_str());
                if (AxId >= 0 && AxId < sketch->getAxisCount()) {
                    hasValidAxis = true;
                    axis = sketch->getAxis(AxId);
                }
            }
            if (hasValidAxis) {
                axis *= SketchPlm;
                base = axis.getBase();
                dir = axis.getDirection();
                return;
            }  // else - an edge of the sketch was selected as an axis
        }
    }
    else if (profile->isDerivedFrom<Part::Feature>()) {
        Base::Placement SketchPlm = getVerifiedObject()->Placement.getValue();
        Base::Vector3d SketchVector = getProfileNormal();
        Base::Vector3d SketchPos = SketchPlm.getPosition();
        sketchplane = gp_Pln(
            gp_Pnt(SketchPos.x, SketchPos.y, SketchPos.z),
            gp_Dir(SketchVector.x, SketchVector.y, SketchVector.z)
        );
    }

    // get reference axis
    if (pcReferenceAxis->isDerivedFrom<PartDesign::Line>()) {
        const PartDesign::Line* line = static_cast<const PartDesign::Line*>(pcReferenceAxis);
        base = line->getBasePoint();
        dir = line->getDirection();

        verifyAxisFunc(checkAxis, sketchplane, gp_Dir(dir.x, dir.y, dir.z));
        return;
    }

    if (pcReferenceAxis->isDerivedFrom<App::Line>()) {
        auto* line = static_cast<const App::Line*>(pcReferenceAxis);
        base = line->getBasePoint();
        dir = line->getDirection();

        verifyAxisFunc(checkAxis, sketchplane, gp_Dir(dir.x, dir.y, dir.z));
        return;
    }

    if (pcReferenceAxis->isDerivedFrom<Part::Feature>()) {
        if (subReferenceAxis.empty()) {
            throw Base::ValueError("No rotation axis reference specified");
        }
        const Part::Feature* refFeature = static_cast<const Part::Feature*>(pcReferenceAxis);
        Part::TopoShape refShape = refFeature->Shape.getShape();
        TopoDS_Shape ref;
        try {
            // if an exception is raised then convert it into a FreeCAD-specific exception
            ref = refShape.getSubShape(subReferenceAxis[0].c_str());
        }
        catch (const Standard_Failure& e) {
            throw Base::RuntimeError(e.GetMessageString());
        }

        if (ref.ShapeType() == TopAbs_EDGE) {
            getAxisFromEdge(TopoDS::Edge(ref), base, dir);
            verifyAxisFunc(checkAxis, sketchplane, gp_Dir(dir.x, dir.y, dir.z));
            return;
        }
    }

    throw Base::TypeError("Unsupported geometry type to get reference axis");
}

Base::Vector3d ProfileBased::getProfileNormal() const
{

    Base::Vector3d SketchVector(0, 0, 1);
    auto obj = getVerifiedObject(true);
    if (!obj) {
        return SketchVector;
    }

    // get the Sketch plane
    if (obj->isDerivedFrom<Part::Part2DObject>()) {
        Base::Placement SketchPos = obj->Placement.getValue();
        Base::Rotation SketchOrientation = SketchPos.getRotation();
        SketchOrientation.multVec(SketchVector, SketchVector);
        return SketchVector;
    }

    TopoShape shape = getTopoShapeVerifiedFace(true, true);
    if (shape.isNull()) {
        return SketchVector;
    }

    gp_Pln pln;
    if (shape.findPlane(pln)) {
        gp_Dir dir = pln.Axis().Direction();
        return Base::Vector3d(dir.X(), dir.Y(), dir.Z());
    }

    if (shape.hasSubShape(TopAbs_EDGE)) {
        // Find the first planar face that contains the edge, and return the plane normal
        TopoShape objShape = Part::Feature::getTopoShape(
            obj,
            Part::ShapeOption::ResolveLink | Part::ShapeOption::Transform
        );
        for (int idx : objShape.findAncestors(shape.getSubShape(TopAbs_EDGE, 1), TopAbs_FACE)) {
            if (objShape.getSubTopoShape(TopAbs_FACE, idx).findPlane(pln)) {
                gp_Dir dir = pln.Axis().Direction();
                return Base::Vector3d(dir.X(), dir.Y(), dir.Z());
            }
        }
    }

    // If no planar face, try to use the normal of the center of the first face.
    if (shape.hasSubShape(TopAbs_FACE)) {
        TopoDS_Face face = TopoDS::Face(shape.getSubShape(TopAbs_FACE, 1));
        BRepAdaptor_Surface adapt(face);
        double u = adapt.FirstUParameter() + (adapt.LastUParameter() - adapt.FirstUParameter()) / 2.;
        double v = adapt.FirstVParameter() + (adapt.LastVParameter() - adapt.FirstVParameter()) / 2.;
        BRepLProp_SLProps prop(adapt, u, v, 2, Precision::Confusion());
        if (prop.IsNormalDefined()) {
            gp_Pnt pnt;
            gp_Vec vec;
            // handles the orientation state of the shape
            BRepGProp_Face(face).Normal(u, v, pnt, vec);
            return Base::Vector3d(vec.X(), vec.Y(), vec.Z());
        }
    }

    if (!shape.hasSubShape(TopAbs_EDGE)) {
        return SketchVector;
    }

    // If the shape is a line, then return an arbitrary direction that is perpendicular to the line
    auto geom = Part::Geometry::fromShape(shape.getSubShape(TopAbs_EDGE, 1), true);
    auto geomLine = freecad_cast<Part::GeomLine*>(geom.get());
    if (geomLine) {
        Base::Vector3d dir = geomLine->getDir();
        double x = std::fabs(dir.x);
        double y = std::fabs(dir.y);
        double z = std::fabs(dir.z);
        if (x > y && x > z && x > 1e-7) {
            if (y + z < 1e-7) {
                return Base::Vector3d(0, 0, 1);
            }
            dir.x = -(dir.z + dir.y) / dir.x;
        }
        else if (y > x && y > z && y > 1e-7) {
            if (x + z < 1e-7) {
                return Base::Vector3d(0, 0, 1);
            }
            dir.y = -(dir.z + dir.x) / dir.y;
        }
        else if (z > 1e-7) {
            if (x + y < 1e-7) {
                return Base::Vector3d(1, 0, 0);
            }
            dir.z = -(dir.x + dir.y) / dir.z;
        }
        else {
            return SketchVector;
        }
        return dir.Normalize();
    }
    return SketchVector;
}

void ProfileBased::Restore(Base::XMLReader& reader)
{
    PartDesign::FeatureAddSub::Restore(reader);
}

void ProfileBased::handleChangedPropertyName(
    Base::XMLReader& reader,
    const char* TypeName,
    const char* PropName
)
{
    // check if we load the old sketch property
    if ((strcmp("Sketch", PropName) == 0) && (strcmp("App::PropertyLink", TypeName) == 0)) {

        std::vector<std::string> vec;
        // read my element
        reader.readElement("Link");
        // get the value of my attribute
        std::string name = reader.getAttribute<const char*>("value");

        if (!name.empty()) {
            App::Document* document = getDocument();
            DocumentObject* object = document ? document->getObject(name.c_str()) : nullptr;
            Profile.setValue(object, vec);
        }
        else {
            Profile.setValue(nullptr, vec);
        }
    }
    else {
        PartDesign::FeatureAddSub::handleChangedPropertyName(reader, TypeName, PropName);
    }
}
