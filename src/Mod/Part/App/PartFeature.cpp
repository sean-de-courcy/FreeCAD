// SPDX-License-Identifier: LGPL-2.1-or-later

/***************************************************************************
 *   Copyright (c) 2002 Jürgen Riegel <juergen.riegel@web.de>              *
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
#include <charconv>
#include <optional>
#include <set>
#include <cstdint>
#include <cstdlib>
#include <functional>
#include <limits>
#include <map>
#include <tuple>
#include <mutex>
#include <sstream>
#include <type_traits>
#include <unordered_map>
#include <QDir>
#include <QFileInfo>
#include <Bnd_Box.hxx>
#include <BRep_Builder.hxx>
#include <BRepAdaptor_Curve.hxx>
#include <BRepAdaptor_Surface.hxx>
#include <BRep_GCurve.hxx>
#include <BRep_CurveRepresentation.hxx>
#include <BRep_TEdge.hxx>
#include <BRep_TFace.hxx>
#include <BRep_TVertex.hxx>
#include <BRep_Tool.hxx>
#include <TopoDS_Compound.hxx>
#include <Mod/Part/App/FCBRepAlgoAPI_Fuse.h>
#include <Mod/Part/App/FCBRepAlgoAPI_Common.h>
#include <BRepBndLib.hxx>
#include <BRepBuilderAPI_MakeEdge.hxx>
#include <BRepBuilderAPI_MakeFace.hxx>
#include <BRepBuilderAPI_MakeVertex.hxx>
#include <BRepBuilderAPI_MakeShape.hxx>
#include <BRepBuilderAPI_MakeVertex.hxx>
#include <BRepClass_FaceClassifier.hxx>
#include <BRepExtrema_DistShapeShape.hxx>
#include <BRepGProp.hxx>
#include <BRepGProp_Face.hxx>
#include <BRepLProp_CLProps.hxx>
#include <GeomAPI_ProjectPointOnSurf.hxx>
#include <Geom_Surface.hxx>
#include <gp.hxx>
#include <gp_Torus.hxx>
#include <BRepIntCurveSurface_Inter.hxx>
#include <BRepTools.hxx>
#include <BRepTools_WireExplorer.hxx>
#include <GCPnts_QuasiUniformAbscissa.hxx>
#include <gce_MakeCirc.hxx>
#include <gce_MakeDir.hxx>
#include <gce_MakeLin.hxx>
#include <gp_Ax1.hxx>
#include <gp_Ax2.hxx>
#include <gp_Ax3.hxx>
#include <gp_Dir.hxx>
#include <gp_Lin.hxx>
#include <gp_Pln.hxx>
#include <gp_Pnt2d.hxx>
#include <gp_Trsf.hxx>
#include <GProp_GProps.hxx>
#include <IntCurveSurface_IntersectionPoint.hxx>
#include <Precision.hxx>
#include <Standard_Failure.hxx>
#include <Standard_Version.hxx>
#include <TopExp.hxx>
#include <TopExp_Explorer.hxx>
#include <TopoDS.hxx>
#include <TopTools_IndexedMapOfShape.hxx>
#include <TopTools_ListOfShape.hxx>
#include <TopTools_MapOfShape.hxx>
#include <Base/Profiler.h>


#include <App/Application.h>
#include <App/Document.h>
#include <App/MappedName.h>
#include <App/MergeDocuments.h>
#include <App/NameTable.h>
#include <App/PropertyLinks.h>
#include <Base/Reader.h>
#include <App/FeaturePythonPyImp.h>
#include <App/GeoFeature.h>
#include <App/Link.h>
#include <App/GeoFeatureGroupExtension.h>
#include <App/ElementFingerprint.h>
#include <App/ElementSolverBatch.h>
#include <App/ElementNamingUtils.h>
#include <App/ElementSolver.h>
#include "FilletFallback.h"
#include "StepTimes.h"
#include <App/NameTable.h>
#include <App/Placement.h>
#include <App/Datums.h>
#include <Base/Exception.h>
#include <Base/Placement.h>
#include <Base/Rotation.h>
#include <Base/Stream.h>
#include <Base/Tools.h>
#include <Mod/Material/App/MaterialManager.h>

#include "AttachExtension.h"
#include "Geometry.h"
#include "KernelBudget.h"
#include "KernelBudgetUncounted.h"
#include "MassProperties.h"
#include "PartFeature.h"
#include "PartFeaturePy.h"
#include "PartPyCXX.h"
#include "TopoShapePy.h"
#include "Tools.h"
#include "TopoShapeOpCode.h"

using namespace Part;
namespace sp = std::placeholders;

FC_LOG_LEVEL_INIT("Part", true, true)

PROPERTY_SOURCE(Part::Feature, App::GeoFeature)


Feature::Feature()
{
    ADD_PROPERTY(Shape, (TopoDS_Shape()));
    auto mat = Materials::MaterialManager::defaultMaterial();
    ADD_PROPERTY(ShapeMaterial, (*mat));
}

Feature::~Feature() = default;

short Feature::mustExecute() const
{
    return GeoFeature::mustExecute();
}

bool Feature::isResultFromFile() const
{
    return Shape.isFromFile();
}

void Feature::resultRecomputed()
{
    Shape.clearFromFile();
}

bool Feature::retriesOnFileInputs() const
{
    return !lastRunBudgetStopped() && App::GeoFeature::retriesOnFileInputs();
}

App::DocumentObjectExecReturn* Feature::recompute()
{
    try {
        // The feature's long geometry calls on a worker, with Esc (FreeCAD-CH, kernel safety S1).
        // No time limit here: it is PartDesign features' (PartDesign::Feature::recompute opens
        // the outer, limited Scope), not other workbenches' objects' (the ruling of 11-11)
        KernelBudget::Scope budget(false);
        budgetStopped = false;
        auto ret = App::GeoFeature::recompute();
        // A call the limit or Esc stopped fails the feature, whatever its code made of it: a
        // script's feature that catches the error would pass a partial result (kernel-4)
        if (const std::string fired = budget.fired(); !fired.empty()) {
            budgetStopped = true;
            delete ret;
            ret = new App::DocumentObjectExecReturn(fired, this);
        }
        if (!ret) {
            // A shape restored from another version that the recompute didn't rebuild (a plain
            // Part::Feature: execute() only touches it) keeps its names, so it is current: its
            // stamp would otherwise ask for a recompute at every open (ops#103). A rebuilt one
            // was stamped by setValue() already. The same for the other shape properties.
            std::vector<App::Property*> props;
            getPropertyList(props);
            for (auto prop : props) {
                if (auto shape = freecad_cast<PropertyPartShape*>(prop)) {
                    shape->resetElementMapVersion();
                }
            }
            auto version = getCorrectElementMapVersion();
            if (_ElementMapVersion.getStrValue() != version) {
                _ElementMapVersion.setValue(version);
            }
        }
        return ret;
    }
    catch (Standard_Failure& e) {

        App::DocumentObjectExecReturn* ret = new App::DocumentObjectExecReturn(e.GetMessageString());
        if (ret->Why.empty()) {
            ret->Why = "Unknown OCC exception";
        }
        return ret;
    }
}

App::DocumentObjectExecReturn* Feature::execute()
{
    this->Shape.touch();
    return GeoFeature::execute();
}

PyObject* Feature::getPyObject()
{
    if (PythonObject.is(Py::_None())) {
        // ref counter is set to 1
        PythonObject = Py::Object(new PartFeaturePy(this), true);
    }
    return Py::new_reference_to(PythonObject);
}

void Feature::copyMaterial(Feature* feature)
{
    auto mat = Materials::MaterialManager::defaultMaterial();
    if (feature) {
        if (ShapeMaterial.getValue().getUUID() != feature->ShapeMaterial.getValue().getUUID()) {
            if (ShapeMaterial.getValue().getUUID() == mat->getUUID()) {
                ShapeMaterial.setValue(feature->ShapeMaterial.getValue());
            }
        }
    }
}

void Feature::copyMaterial(App::DocumentObject* link)
{
    auto feature = dynamic_cast<Part::Feature*>(link);
    if (feature) {
        copyMaterial(feature);
    }
}

/**
 * Override getElementName to support the Export type.  Other calls are passed to the original
 * method
 * @param name The name to search for, or if non existent, name of current Feature is returned
 * @param type An element type name.
 * @return a struct with the newName and oldName. New element name may be empty.
 */
App::ElementNamePair Feature::getElementName(const char* name, ElementNameType type) const
{
    if (type != ElementNameType::Export) {
        return App::GeoFeature::getElementName(name, type);
    }

    // This function is overridden to provide higher level shape topo names that
    // are generated on demand, e.g. Wire, Shell, Solid, etc.

    auto prop = freecad_cast<PropertyPartShape*>(getPropertyOfGeometry());
    if (!prop) {
        return App::GeoFeature::getElementName(name, type);
    }
    return getExportElementName(prop->getShape(), name);
}

namespace
{
// True if a and b are the same name, in whatever form each is (full or interned, ops#6):
// the same bytes, or the same full V2 form (ops#97).
bool sameName(const Data::MappedName& a, const Data::MappedName& b)
{
    if (a == b) {
        return true;
    }
    static const std::string marker(1, Data::NameTable::Marker);
    if (a.find(marker) < 0 && b.find(marker) < 0) {
        return false;
    }
    return Data::NameTable::instance().compareExpanded(a.toString(), b.toString()) == 0;
}

// The kept answers of Feature::doNamesMatch() for pairs of references, while a
// matchSimilarNames() scan runs on this thread (MatchMemoScope)
thread_local int matchMemoDepth = 0;
thread_local bool matchMemoBypass = false;
thread_local std::unordered_map<std::string, bool> matchMemo;

struct MatchMemoScope
{
    MatchMemoScope()
    {
        ++matchMemoDepth;
    }
    ~MatchMemoScope()
    {
        if (--matchMemoDepth == 0) {
            matchMemo.clear();
        }
    }
    MatchMemoScope(const MatchMemoScope&) = delete;
    MatchMemoScope& operator=(const MatchMemoScope&) = delete;
};

// A name that is one reference `~<ID>` into the name table, nothing else
bool isBareReference(const Data::MappedName& name)
{
    return name.size() == static_cast<int>(Data::NameTable::RefLength)
        && name[0] == Data::NameTable::Marker;
}

// The pattern instances a V2 name is in (ops#55): the tag and the instance number of each of its
// TRF sections, in order.
std::vector<std::pair<std::string, std::string>> patternInstances(
    const Data::DecodedMappedName& name
)
{
    std::vector<std::pair<std::string, std::string>> instances;
    for (const auto& section : name) {
        if (section.opCode == OpCodes::Transformed) {
            instances.emplace_back(section.iterationTag, section.index);
        }
    }
    return instances;
}

// The document boundaries a V2 name crossed (ops#56): the tag and the index of each of its EXT
// sections, in order: the local objects (Links, binders) that brought it in, and for a binder the
// key of the support's file (ops#112).
std::vector<std::pair<std::string, std::string>> boundaries(const Data::DecodedMappedName& name)
{
    std::vector<std::pair<std::string, std::string>> crossings;
    for (const auto& section : name) {
        if (section.opCode == OpCodes::External) {
            crossings.emplace_back(section.iterationTag, section.index);
        }
    }
    return crossings;
}

// The second sides a V2 name is on (ops#255): the tag and the side of each of its CPY sections, in
// order. A two-sided Pad's or Pocket's second side carries one on its own names, a Revolution's
// on the profile's names inside its own.
std::vector<std::pair<std::string, std::string>> secondSides(const Data::DecodedMappedName& name)
{
    std::vector<std::pair<std::string, std::string>> sides;
    for (const auto& section : name) {
        if (section.opCode == OpCodes::Copy) {
            sides.emplace_back(section.iterationTag, section.index);
        }
    }
    return sides;
}
}  // namespace

// This is the name matching algorithms used for the V2 algorithm.
bool Feature::doNamesMatch(
    Data::MappedName& name1,
    Data::MappedName& name2,
    bool logMatchedElements,
    bool strict
)
{
    ZoneScoped;

    if (!name1 || !name2) {
        return false;
    }

    // Inside one matchSimilarNames() scan, the answers for pairs of references are kept: the
    // pairing below compares linked and connected names pairwise, and names that share their
    // history (a chamfer's face made from an edge made from two faces...) bring the same pair
    // up again under every pair above it, exponentially in the history's depth (ops#640: 31 % of
    // an edit's re-solve on the replica's Case Lid). The table's entries never change during a scan.
    if (matchMemoBypass) {
        matchMemoBypass = false;  // this is the kept pair's own computation; deeper pairs are kept
    }
    else if (matchMemoDepth > 0 && !logMatchedElements && isBareReference(name1)
             && isBareReference(name2)) {
        std::string key = name1.toString();
        key += name2.toString();
        key += strict ? '1' : '0';
        if (const auto it = matchMemo.find(key); it != matchMemo.end()) {
            return it->second;
        }
        matchMemoBypass = true;
        const bool match = doNamesMatch(name1, name2, false, strict);
        matchMemo.emplace(std::move(key), match);
        return match;
    }

    Data::DecodedMappedName decodedName1 = name1.getDecodedMappedName();
    Data::DecodedMappedName decodedName2 = name2.getDecodedMappedName();

    // Copies of an element in other pattern instances, or the original, share its history up to
    // their TRF sections, which the pairing below would skip. They are other elements.
    if (patternInstances(decodedName1) != patternInstances(decodedName2)) {
        return false;
    }
    // So do the copies of an element brought in through another Link or binder, and the element
    // in its own document, up to their EXT sections (ops#56), and the copies a binder brings in
    // from copies of one file (ops#112)
    if (boundaries(decodedName1) != boundaries(decodedName2)) {
        return false;
    }
    // And a feature's second side, built from the first side's profile again, and its first side
    // (PR 243 round 3). The linked names are compared through this function, so a Revolution's
    // second-side face, whose profile name carries the CPY, is told apart there.
    if (secondSides(decodedName1) != secondSides(decodedName2)) {
        return false;
    }

    if (decodedName1.size() && decodedName2.size()) {
        std::vector<std::pair<Data::DecodedMappedSection, std::vector<Data::DecodedMappedSection>>>
            pairedCheckSections = {};

        pairedCheckSections.push_back({decodedName1.front(), {decodedName2.front()}});

        decodedName1.erase(decodedName1.begin());
        decodedName2.erase(decodedName2.begin());

        std::vector<Data::DecodedMappedSection> entry;

        // This loop pairs sections together for checking later.
        for (const Data::DecodedMappedSection& name1Section : decodedName1) {
            entry.clear();

            for (const Data::DecodedMappedSection& name2Section : decodedName2) {
                if ((name1Section.iterationTag != Data::EMPTY_VALUE
                     && name2Section.iterationTag == name1Section.iterationTag)
                    && (name1Section.opCode != Data::EMPTY_VALUE
                        && name2Section.opCode == name1Section.opCode)) {
                    entry.push_back(name2Section);
                }
            }

            if (entry.size()) {
                pairedCheckSections.push_back({name1Section, entry});
            }
        }

        if (pairedCheckSections.size()) {
            for (const auto& checkSections : pairedCheckSections) {
                const Data::DecodedMappedSection& mainCheckSection = checkSections.first;
                bool pass = false;

                for (const Data::DecodedMappedSection& loopCheckSection : checkSections.second) {
                    // first we need to check reference IDs
                    int refIDInterference = 0;
                    size_t linkedNameInterference = 0;
                    size_t connectedNameInterference = 0;

                    for (const std::string& name1ListID : mainCheckSection.referenceIDs) {
                        for (const std::string& name2ListID : loopCheckSection.referenceIDs) {
                            if (name1ListID == name2ListID) {
                                refIDInterference++;
                            }
                        }
                    }

                    for (const std::string& name1LinkedName : mainCheckSection.linkedNames) {
                        Data::MappedName name1LinkedMappedName {name1LinkedName};
                        Data::MappedName name2LinkedMappedName;

                        for (const std::string& name2LinkedName : loopCheckSection.linkedNames) {
                            name2LinkedMappedName = name2LinkedName;

                            if ((name1LinkedName == name2LinkedName)
                                || (name1LinkedName != Data::EMPTY_VALUE
                                    && name2LinkedName != Data::EMPTY_VALUE
                                    && doNamesMatch(
                                        name1LinkedMappedName,
                                        name2LinkedMappedName,
                                        false,
                                        strict
                                    ))) {
                                linkedNameInterference++;
                            }
                        }
                    }

                    for (const std::string& name1ConnectedName : mainCheckSection.connectedElements) {
                        Data::MappedName name1ConnectedMappedName {name1ConnectedName};
                        Data::MappedName name2ConnectedMappedName;

                        for (const std::string& name2ConnectedName :
                             loopCheckSection.connectedElements) {
                            name2ConnectedMappedName = name2ConnectedName;

                            if (
                                (name1ConnectedName == name2ConnectedName)
                                || (name1ConnectedName != Data::EMPTY_VALUE
                                    && name2ConnectedName != Data::EMPTY_VALUE
                                    && doNamesMatch(
                                        name1ConnectedMappedName,
                                        name2ConnectedMappedName,
                                        false,
                                        strict
                                    ))
                            ) {
                                connectedNameInterference++;
                            }
                        }
                    }

                    bool linkedNamePass = false;
                    bool connectedElementPass = false;

                    if (mainCheckSection.hasMapperFlag(Data::MAPPER_FLAG_LOWER)) {
                        if (mainCheckSection.hasMapperFlag(Data::MAPPER_FLAG_NON_DUPLICATE)
                            && linkedNameInterference >= 1) {
                            linkedNamePass = true;
                        }
                        else if (linkedNameInterference >= 2) {
                            linkedNamePass = true;
                        }
                    }

                    if (linkedNameInterference == mainCheckSection.linkedNames.size()
                        && linkedNameInterference == loopCheckSection.linkedNames.size()) {
                        linkedNamePass = true;
                    }

                    if (connectedNameInterference >= 1
                        || (connectedNameInterference == mainCheckSection.connectedElements.size()
                            && connectedNameInterference
                                == loopCheckSection.connectedElements.size())) {
                        connectedElementPass = true;
                    }

                    if (linkedNamePass && connectedElementPass
                        && (refIDInterference >= 2
                            || mainCheckSection.referenceIDs == loopCheckSection.referenceIDs
                            || (!strict && refIDInterference == 1
                                && mainCheckSection.elementType == 'V'))) {
                        Data::DecodedMappedSection modifiedFirstSection {mainCheckSection};
                        Data::DecodedMappedSection modifiedSecondSection {loopCheckSection};

                        // remove the reference ID and linked names lists to make a direct equality
                        // check much easier.
                        modifiedFirstSection.referenceIDs.clear();
                        modifiedFirstSection.linkedNames.clear();
                        modifiedFirstSection.connectedElements.clear();

                        modifiedSecondSection.referenceIDs.clear();
                        modifiedSecondSection.linkedNames.clear();
                        modifiedSecondSection.connectedElements.clear();

                        if (modifiedFirstSection == modifiedSecondSection) {
                            pass = true;
                            break;
                        }
                    }
                }

                if (!pass) {
                    return false;
                }
            }
        }
        else {
            return false;
        }
    }
    else {
        return false;
    }

    if (logMatchedElements) {
        Base::Console().log(
            "Name match resolved name %s as equivelent to %s\n",
            name1.toString(),
            name2.toString()
        );
    }

    return true;
}

// This is the name matching algorithms used for the V2 algorithm.
std::vector<Data::MappedElement> Feature::findSimilarNames(
    Data::MappedName& searchName,
    const TopoShape& searchShape
)
{
    ZoneScoped;

    if (searchShape.getHistoryAlgorithm() != App::HistoryAlgorithm::V2) {
        return {};
    }

    bool ambiguous = false;
    return matchSimilarNames(searchName, searchShape.getElementMap(), ambiguous);
}

std::vector<Data::MappedElement> Feature::matchSimilarNames(
    Data::MappedName& searchName,
    const std::vector<Data::MappedElement>& elements,
    bool& ambiguous
)
{
    ZoneScoped;
    std::vector<Data::MappedElement> ret {};
    ambiguous = false;
    MatchMemoScope memoScope;  // pairs of references are compared once per scan (ops#640)

    // Strict pass: every match counts.
    for (const Data::MappedElement& element : elements) {
        Data::MappedName candidate {element.name};
        if (sameName(candidate, searchName) || doNamesMatch(searchName, candidate, false, true)) {
            ret.push_back(element);
        }
    }

    // Loose pass, only when the strict one found nothing. A match on one shared vertex ID counts
    // only when it is the only one: several mean the old vertex's lines now meet at different
    // corners, and picking one would be a guess (ops#79).
    if (ret.empty()) {
        for (const Data::MappedElement& element : elements) {
            Data::MappedName candidate {element.name};
            if (doNamesMatch(searchName, candidate)) {
                ret.push_back(element);
            }
        }
        if (ret.size() > 1) {
            // Only logged: the reference resolver reports the reference as missing, and the
            // reference solver (ops#7) reads this as a candidate source and warns on its own.
            if (FC_LOG_INSTANCE.isEnabled(FC_LOGLEVEL_LOG)) {
                std::ostringstream ss;
                for (const auto& element : ret) {
                    ss << "\n    " << element.index.toString() << " " << element.name.toString();
                }
                FC_LOG("Name match ambiguous: " << searchName.toString() << " loosely matches "
                                                << ret.size() << " names, none taken:" << ss.str());
            }
            ret.clear();
            ambiguous = true;
            return ret;
        }
    }

    for (const auto& element : ret) {
        if (sameName(element.name, searchName)) {
            continue;
        }
        Base::Console().log(
            "Name match resolved name %s as equivelent to %s\n",
            searchName.toString(),
            element.name.toString()
        );
    }

    return ret;
}

std::vector<Data::MappedElement> Feature::findSimilarNames(Data::MappedName& searchName)
{
    return findSimilarNames(searchName, Shape.getShape());
}

namespace
{

Base::Vector3d toVector(const gp_XYZ& xyz)
{
    return Base::Vector3d(xyz.X(), xyz.Y(), xyz.Z());
}

// An axis or a line direction, up to its sign: the first component that isn't zero is made
// positive, so the two orientations of one axis give one fingerprint.
Base::Vector3d unsignedDirection(const gp_Dir& dir)
{
    constexpr double zero = 1e-12;
    Base::Vector3d v = toVector(dir.XYZ());
    for (double c : {v.x, v.y, v.z}) {
        if (std::abs(c) > zero) {
            return c < 0 ? -v : v;
        }
    }
    return v;
}

// A face's kind, direction and radii, the cheap part of its fingerprint; \a anchor, if given,
// gets a point of a plane's plane (ops#105).
void faceIntrinsic(const TopoDS_Face& face,
                   Data::ElementFingerprint& fp,
                   std::optional<Base::Vector3d>* anchor = nullptr)
{
    // Unrestricted: the surface's kind and axes don't depend on the face's bounds, and computing
    // them (BRepTools::UVBounds) is most of the adaptor's cost.
    BRepAdaptor_Surface surface(face, Standard_False);
    switch (surface.GetType()) {
        case GeomAbs_Plane: {
            fp.kind = "Plane";
            const gp_Ax3 position = surface.Plane().Position();
            // The surface normal is X ^ Y, opposite to the main direction for an indirect frame;
            // the face's orientation flips it again.
            gp_Dir normal = position.XDirection().Crossed(position.YDirection());
            if (face.Orientation() == TopAbs_REVERSED) {
                normal.Reverse();
            }
            fp.direction = toVector(normal.XYZ());
            if (anchor) {
                *anchor = toVector(position.Location().XYZ());
            }
            break;
        }
        case GeomAbs_Cylinder:
            fp.kind = "Cylinder";
            fp.direction = unsignedDirection(surface.Cylinder().Axis().Direction());
            fp.radii = {surface.Cylinder().Radius()};
            break;
        case GeomAbs_Cone:
            fp.kind = "Cone";
            fp.direction = unsignedDirection(surface.Cone().Axis().Direction());
            fp.radii = {std::abs(surface.Cone().SemiAngle())};
            break;
        case GeomAbs_Sphere:
            fp.kind = "Sphere";
            fp.radii = {surface.Sphere().Radius()};
            break;
        case GeomAbs_Torus:
            fp.kind = "Torus";
            fp.direction = unsignedDirection(surface.Torus().Axis().Direction());
            fp.radii = {surface.Torus().MajorRadius(), surface.Torus().MinorRadius()};
            break;
        case GeomAbs_SurfaceOfRevolution:
            fp.kind = "Revolution";
            fp.direction = unsignedDirection(surface.AxeOfRevolution().Direction());
            break;
        case GeomAbs_SurfaceOfExtrusion:
            fp.kind = "Extrusion";
            break;
        case GeomAbs_BezierSurface:
            fp.kind = "Bezier";
            break;
        case GeomAbs_BSplineSurface:
            fp.kind = "BSpline";
            break;
        case GeomAbs_OffsetSurface:
            fp.kind = "Offset";
            break;
        default:
            fp.kind = "Other";
            break;
    }
}

// An element's extent: its tight bounding box, without tolerances or gaps. A planar face's since
// fingerprint version 3 (Task 2 PR 8), every face's and edge's since version 5 (ops#386, PR 366
// round 4: a thin or curved piece's place, bounded).
void extentFingerprint(const TopoDS_Shape& shape, Data::ElementFingerprint& fp)
{
    Bnd_Box box;
    BRepBndLib::AddOptimal(shape, box, false, false);
    if (!box.IsVoid()) {
        box.SetGap(0.0);
        double x0 {}, y0 {}, z0 {}, x1 {}, y1 {}, z1 {};
        box.Get(x0, y0, z0, x1, y1, z1);
        fp.extentMin = Base::Vector3d(x0, y0, z0);
        fp.extentMax = Base::Vector3d(x1, y1, z1);
    }
}

// An edge's points along it, from its start to its end as the edge runs: a line's two ends, any
// other curve's 17, evenly along its length (ops#386, PR 366 round 5).
std::vector<Base::Vector3d> pointsAlong(const TopoDS_Edge& edge)
{
    std::vector<Base::Vector3d> points;
    if (BRep_Tool::Degenerated(edge)) {
        return points;
    }
    BRepAdaptor_Curve curve(edge);
    const double first = curve.FirstParameter();
    const double last = curve.LastParameter();
    std::vector<double> parameters;
    if (curve.GetType() == GeomAbs_Line) {
        parameters = {first, last};
    }
    else {
        constexpr int count = 17;
        GCPnts_QuasiUniformAbscissa abscissa(curve, count);
        if (abscissa.IsDone() && abscissa.NbPoints() >= 2) {
            for (int i = 1; i <= abscissa.NbPoints(); ++i) {
                parameters.push_back(abscissa.Parameter(i));
            }
        }
        else {
            for (int i = 0; i < count; ++i) {
                parameters.push_back(first + (last - first) * i / (count - 1));
            }
        }
    }
    for (double parameter : parameters) {
        points.push_back(toVector(curve.Value(parameter).XYZ()));
    }
    if (edge.Orientation() == TopAbs_REVERSED) {
        std::reverse(points.begin(), points.end());
    }
    return points;
}

// A face's outline (fingerprint version 5, ops#386, PR 366 round 5): its outer boundary's points,
// convex about its plane, in order round it. A plane's normal; any other face's, its boundary's
// own (Newell's sum). None when the boundary has no direction across it.
void outlineFingerprint(const TopoDS_Face& face, Data::ElementFingerprint& fp)
{
    const TopoDS_Wire wire = BRepTools::OuterWire(face);
    if (wire.IsNull()) {
        return;
    }
    std::vector<Base::Vector3d> boundary;
    for (BRepTools_WireExplorer explorer(wire, face); explorer.More(); explorer.Next()) {
        const auto points = pointsAlong(explorer.Current());
        boundary.insert(boundary.end(), points.begin(), points.end());
    }
    if (boundary.size() < 2) {
        return;
    }
    Base::Vector3d normal;
    if (fp.kind == "Plane" && fp.direction) {
        normal = *fp.direction;
    }
    else {
        const Base::Vector3d origin = boundary.front();
        for (std::size_t i = 1; i + 1 < boundary.size(); ++i) {
            normal += (boundary[i] - origin) % (boundary[i + 1] - origin);
        }
    }
    if (normal.Length() <= Precision::Confusion() * Precision::Confusion()) {
        return;
    }
    // Round 6: at most the points the text holds, every k-th of more
    fp.outline = Data::ElementFingerprint::thinOutline(
        Data::ElementFingerprint::convexOutline(boundary, normal)
    );
}

// FREECAD_CH_FINGERPRINT_SHORTCUTS (perf profile 2, ops#640): "off" takes insideFingerprint()'s
// scan of every centre, "verify" both ways, with an error where they differ (a classification that
// throws, among those the ranked pick skips, is the one way they can: none is known)
std::string fingerprintShortcutsMode()
{
#ifdef _MSC_VER
    char* value = nullptr;
    std::size_t size = 0;
    if (_dupenv_s(&value, &size, "FREECAD_CH_FINGERPRINT_SHORTCUTS") != 0 || !value) {
        return {};
    }
    std::string text(value);
    std::free(value);
    return text;
#else
    const char* value = std::getenv("FREECAD_CH_FINGERPRINT_SHORTCUTS");
    return value ? std::string(value) : std::string();
#endif
}

// A point inside a face whose area falls short of its outline's (fingerprint version 5's twelfth
// field, PR 366 round 6): an L's or a ring's centre may lie outside it. Of the centres of a 9 x 9
// grid over the face's parameters, the one inside the face farthest from its boundary's points
// (17 along each edge). None for a face its outline bounds closely, whose centre is inside it.
// Round 7: when no centre of the 9 x 9 grid is inside (an arm narrower than a 18th of the span),
// those of a 27 x 27 grid, then of an 81 x 81 one (each holds the coarser one's centres). A face
// with none inside even then gets no point: the reader refuses it (holdsSavedCentre()), never
// standing its centre in for one (I-S9).
void insideFingerprint(const TopoDS_Face& face, Data::ElementFingerprint& fp)
{
    if (fp.outline.size() < 3 || !fp.size) {
        return;
    }
    Base::Vector3d sum;
    for (std::size_t i = 1; i + 1 < fp.outline.size(); ++i) {
        sum += (fp.outline[i] - fp.outline.front()) % (fp.outline[i + 1] - fp.outline.front());
    }
    if (*fp.size >= 0.98 * sum.Length() / 2.0) {
        return;
    }
    std::vector<gp_Pnt> boundary;
    for (TopExp_Explorer explorer(face, TopAbs_EDGE); explorer.More(); explorer.Next()) {
        const TopoDS_Edge& edge = TopoDS::Edge(explorer.Current());
        if (BRep_Tool::Degenerated(edge)) {
            continue;
        }
        BRepAdaptor_Curve curve(edge);
        constexpr int count = 17;
        const double first = curve.FirstParameter();
        const double last = curve.LastParameter();
        for (int i = 0; i < count; ++i) {
            boundary.push_back(curve.Value(first + (last - first) * i / (count - 1)));
        }
    }
    double u0 {}, u1 {}, v0 {}, v1 {};
    BRepTools::UVBounds(face, u0, u1, v0, v1);
    BRepAdaptor_Surface surface(face);
    BRepClass_FaceClassifier classifier;
    // The grid's scan: of the centres inside the face, the first farthest from the boundary's points
    auto scan = [&](int cells) {
        double farthest = -1.0;
        for (int i = 0; i < cells; ++i) {
            for (int j = 0; j < cells; ++j) {
                const double u = u0 + (u1 - u0) * (i + 0.5) / cells;
                const double v = v0 + (v1 - v0) * (j + 0.5) / cells;
                classifier.Perform(face, gp_Pnt2d(u, v), Precision::Confusion());
                if (classifier.State() != TopAbs_IN) {
                    continue;
                }
                const gp_Pnt point = surface.Value(u, v);
                double nearest = std::numeric_limits<double>::infinity();
                for (const auto& other : boundary) {
                    nearest = std::min(nearest, point.Distance(other));
                }
                if (nearest > farthest) {
                    farthest = nearest;
                    fp.inside = toVector(point.XYZ());
                }
            }
        }
    };
    // The same pick with fewer classifications (perf profile 2, ops#640: on a face with tens of
    // holes each costs about 0.2 ms): the centres by their distance from the boundary's points,
    // farthest first and equals in the grid's order, are classified until one is inside. Where a
    // centre's point can't be had (a surface failing off the face), the scan above.
    struct Centre
    {
        double nearest;
        double u;
        double v;
        gp_Pnt point;
    };
    std::vector<Centre> centres;
    const std::string mode = fingerprintShortcutsMode();
    for (const int cells : {9, 27, 81}) {
        if (mode == "off") {
            scan(cells);
            if (fp.inside) {
                return;
            }
            continue;
        }
        centres.clear();
        bool measured = true;
        for (int i = 0; i < cells && measured; ++i) {
            for (int j = 0; j < cells; ++j) {
                const double u = u0 + (u1 - u0) * (i + 0.5) / cells;
                const double v = v0 + (v1 - v0) * (j + 0.5) / cells;
                gp_Pnt point;
                try {
                    point = surface.Value(u, v);
                }
                catch (const Standard_Failure&) {
                    measured = false;
                    break;
                }
                double nearest = std::numeric_limits<double>::infinity();
                for (const auto& other : boundary) {
                    nearest = std::min(nearest, point.Distance(other));
                }
                centres.push_back({nearest, u, v, point});
            }
        }
        if (!measured) {
            scan(cells);
        }
        else {
            std::stable_sort(centres.begin(), centres.end(), [](const Centre& a, const Centre& b) {
                return a.nearest > b.nearest;
            });
            for (const auto& centre : centres) {
                classifier.Perform(face, gp_Pnt2d(centre.u, centre.v), Precision::Confusion());
                if (classifier.State() == TopAbs_IN) {
                    fp.inside = toVector(centre.point.XYZ());
                    break;
                }
            }
            if (mode == "verify") {
                const auto ranked = fp.inside;
                fp.inside.reset();
                scan(cells);
                if (ranked.has_value() != fp.inside.has_value()
                    || (ranked && (ranked->x != fp.inside->x || ranked->y != fp.inside->y
                                   || ranked->z != fp.inside->z))) {
                    FC_ERR("fingerprint shortcuts: the inside point differs from the scan's");
                }
            }
        }
        if (fp.inside) {
            return;
        }
    }
}

void faceFingerprint(const TopoDS_Face& face, Data::ElementFingerprint& fp)
{
    faceIntrinsic(face, fp);
    extentFingerprint(face, fp);
    outlineFingerprint(face, fp);
    GProp_GProps props;
    BRepGProp::SurfaceProperties(face, props);
    fp.size = props.Mass();
    fp.center = toVector(props.CentreOfMass().XYZ());
    insideFingerprint(face, fp);
}

// A face's measurements kept while a recompute runs (ops#1564): a sketch sets InternalShape and
// then Shape, and the end of the recompute takes every held reference again, so one face was
// measured several times over, each time for milliseconds.
//
// The key is the face itself: its TShape (kept alive by the record, so its address can't be used
// again), location and orientation. What it was measured from can still be changed in place: a
// Boolean raises tolerances and adds pcurves, a shape's repair swaps a curve, and a few places
// change a curve's own geometry (an external edge's Segment()). So each record holds the face's
// state too, compared at every use, which costs microseconds.
struct FaceState
{
    std::vector<TopoDS_Shape> parts;             // its wires, edges and vertices, in order
    std::vector<Handle(Standard_Transient)> geometry;  // its surface, its edges' curves and pcurves
    std::vector<TopLoc_Location> locations;      // its surface's, and its curves'
    std::vector<double> numbers;  // tolerances, flags, ranges, and points of the geometry

    bool operator==(const FaceState& other) const
    {
        return numbers == other.numbers && geometry == other.geometry
            && locations == other.locations
            && std::equal(
                   parts.begin(),
                   parts.end(),
                   other.parts.begin(),
                   other.parts.end(),
                   [](const TopoDS_Shape& a, const TopoDS_Shape& b) { return a.IsEqual(b); }
            );
    }
};

// A curve's handle, and its ends and middle in the range first to last, which show its geometry
// changed in place (moved, or cut to a segment)
template<typename CurveHandle>
void addCurveState(const CurveHandle& curve, double first, double last, FaceState& state)
{
    state.geometry.push_back(curve);
    if (curve.IsNull()) {
        return;
    }
    state.numbers.insert(state.numbers.end(), {curve->FirstParameter(), curve->LastParameter()});
    for (const double parameter : {first, (first + last) / 2.0, last}) {
        const auto point = curve->Value(parameter);
        for (int i = 1; i <= (std::is_same_v<decltype(point), const gp_Pnt2d> ? 2 : 3); ++i) {
            state.numbers.push_back(point.Coord(i));
        }
    }
}

void addSurfaceState(const Handle(Geom_Surface)& surface, FaceState& state)
{
    state.geometry.push_back(surface);
    if (surface.IsNull()) {
        return;
    }
    double u0 {}, u1 {}, v0 {}, v1 {};
    surface->Bounds(u0, u1, v0, v1);
    state.numbers.insert(state.numbers.end(), {u0, u1, v0, v1});
    auto finite = [](double value, double otherwise) {
        return Precision::IsInfinite(value) ? otherwise : value;
    };
    u0 = finite(u0, -1.0);
    u1 = finite(u1, 1.0);
    v0 = finite(v0, -1.0);
    v1 = finite(v1, 1.0);
    // Off the middle of a closed direction, where two of them would be opposite
    for (const double part : {0.0, 0.3, 1.0}) {
        const gp_Pnt point = surface->Value(u0 + (u1 - u0) * part, v0 + (v1 - v0) * part * part);
        state.numbers.insert(state.numbers.end(), {point.X(), point.Y(), point.Z()});
    }
}

void addEdgeState(const TopoDS_Edge& edge, const Handle(Geom_Surface)& surface, FaceState& state)
{
    const auto shape = Handle(BRep_TEdge)::DownCast(edge.TShape());
    state.numbers.insert(
        state.numbers.end(),
        {shape->Tolerance(),
         shape->Degenerated() ? 1.0 : 0.0,
         shape->SameParameter() ? 1.0 : 0.0,
         shape->SameRange() ? 1.0 : 0.0}
    );
    const bool has3d = std::any_of(
        shape->Curves().begin(),
        shape->Curves().end(),
        [](const auto& curve) { return curve->IsCurve3D() && !curve->Curve3D().IsNull(); }
    );
    for (const auto& representation : shape->Curves()) {
        // The 3D curve and the pcurves on this face's surface: no other counts for this face, but
        // for an edge without a 3D curve, which is measured by the first pcurve it has
        const auto curve = Handle(BRep_GCurve)::DownCast(representation);
        if (curve.IsNull()
            || !(curve->IsCurve3D() || (curve->IsCurveOnSurface() && (!has3d || curve->Surface() == surface)))) {
            continue;
        }
        const double first = curve->First();
        const double last = curve->Last();
        state.numbers.insert(state.numbers.end(), {first, last});
        state.locations.push_back(curve->Location());
        if (curve->IsCurve3D()) {
            addCurveState(curve->Curve3D(), first, last, state);
            continue;
        }
        if (curve->Surface() != surface) {
            addSurfaceState(curve->Surface(), state);
        }
        addCurveState(curve->PCurve(), first, last, state);
        if (curve->IsCurveOnClosedSurface()) {
            addCurveState(curve->PCurve2(), first, last, state);
        }
    }
}

// False when the state can't be read: the face is then measured each time
bool faceState(const TopoDS_Face& face, FaceState& state)
{
    const auto shape = Handle(BRep_TFace)::DownCast(face.TShape());
    if (shape.IsNull()) {
        return false;
    }
    try {
        state.numbers = {shape->Tolerance(), shape->NaturalRestriction() ? 1.0 : 0.0};
        state.locations.push_back(shape->Location());
        addSurfaceState(shape->Surface(), state);
        const std::function<void(const TopoDS_Shape&)> add = [&](const TopoDS_Shape& parent) {
            for (TopoDS_Iterator it(parent, Standard_False, Standard_False); it.More(); it.Next()) {
                const TopoDS_Shape& part = it.Value();
                state.parts.push_back(part);
                if (part.ShapeType() == TopAbs_EDGE) {
                    addEdgeState(TopoDS::Edge(part), shape->Surface(), state);
                }
                else if (part.ShapeType() == TopAbs_VERTEX) {
                    const auto vertex = Handle(BRep_TVertex)::DownCast(part.TShape());
                    const gp_Pnt& point = vertex->Pnt();
                    state.numbers.insert(
                        state.numbers.end(),
                        {point.X(), point.Y(), point.Z(), vertex->Tolerance()}
                    );
                }
                add(part);
            }
        };
        add(face);
    }
    catch (const Standard_Failure&) {
        return false;
    }
    return true;
}

struct KeptFaces
{
    struct Hash
    {
        std::size_t operator()(const TopoDS_Shape& face) const
        {
            return std::hash<const void*> {}(face.TShape().get());
        }
    };
    struct Equal
    {
        bool operator()(const TopoDS_Shape& a, const TopoDS_Shape& b) const
        {
            return a.IsEqual(b);
        }
    };
    struct Record
    {
        FaceState state;
        Data::ElementFingerprint measured;
    };
    // At most this many wires, edges and vertices in all the records (an edge's share is about half
    // a KB, so some 10 MB), then the store starts again: a face no shape holds any more stays alive
    // meanwhile
    static constexpr std::size_t MostParts = 65536;
    std::size_t parts = 0;
    std::unordered_map<TopoDS_Shape, Record, Hash, Equal> records;

    void clear()
    {
        records.clear();
        parts = 0;
    }
};

KeptFaces& keptFaces()
{
    thread_local KeptFaces kept;
    return kept;
}

const bool keptFacesEndRegistered
    = (App::setReferenceScopeEndFunction([] { keptFaces().clear(); }), true);

// faceFingerprint(), kept per face while a recompute or an update of references runs on this
// thread. FREECAD_CH_FINGERPRINT_SHORTCUTS: "off" measures each time, "verify" measures a kept face
// again and reports one that differs. \a fp is as faceFingerprint() gets it: its type alone set.
void keptFaceFingerprint(const TopoDS_Face& face, Data::ElementFingerprint& fp)
{
    const std::string mode = fingerprintShortcutsMode();
    FaceState state;
    if (mode == "off" || !App::referenceScopeOpen() || !faceState(face, state)) {
        KernelBudget::stepCount("fingerprint.face.measured", 1);
        faceFingerprint(face, fp);
        return;
    }
    auto& kept = keptFaces();
    std::string before;  // verify: the kept measurement's text
    bool changed = false;
    if (const auto found = kept.records.find(face); found != kept.records.end()) {
        if (found->second.state == state) {
            if (mode != "verify") {
                KernelBudget::stepCount("fingerprint.face.kept", 1);
                fp = found->second.measured;
                return;
            }
            before = found->second.measured.toString();
        }
        else {
            changed = true;
        }
    }
    KernelBudget::stepCount("fingerprint.face.measured", 1);
    // No iterator is held across it: what it logs may reach an observer that measures too
    faceFingerprint(face, fp);
    if (changed) {
        KernelBudget::stepCount("fingerprint.face.changed", 1);
    }
    if (!before.empty() && before != fp.toString()) {
        KernelBudget::stepCount("fingerprint.face.differs", 1);
        FC_ERR("fingerprint shortcuts: a face's kept measurement differs from a fresh one");
    }
    const std::size_t parts = state.parts.size() + 1;
    if (kept.parts + parts > KeptFaces::MostParts) {
        kept.clear();
    }
    if (const auto old = kept.records.find(face); old != kept.records.end()) {
        kept.parts -= old->second.state.parts.size() + 1;
        kept.records.erase(old);
    }
    kept.parts += parts;
    kept.records.emplace(face, KeptFaces::Record {std::move(state), fp});
}

// An edge's kind, direction, radii and a circle's centre, the cheap part of its fingerprint;
// \a anchor, if given, gets a point of a line's line (ops#105).
void edgeIntrinsic(const TopoDS_Edge& edge,
                   Data::ElementFingerprint& fp,
                   std::optional<Base::Vector3d>* anchor = nullptr)
{
    fp.kind = "Other";
    if (!BRep_Tool::Degenerated(edge)) {
        BRepAdaptor_Curve curve(edge);
        switch (curve.GetType()) {
            case GeomAbs_Line:
                fp.kind = "Line";
                fp.direction = unsignedDirection(curve.Line().Direction());
                if (anchor) {
                    *anchor = toVector(curve.Line().Location().XYZ());
                }
                break;
            case GeomAbs_Circle:
                fp.kind = "Circle";
                fp.direction = unsignedDirection(curve.Circle().Axis().Direction());
                fp.radii = {curve.Circle().Radius()};
                fp.location = toVector(curve.Circle().Location().XYZ());
                break;
            case GeomAbs_Ellipse:
                fp.kind = "Ellipse";
                fp.direction = unsignedDirection(curve.Ellipse().Axis().Direction());
                fp.radii = {curve.Ellipse().MajorRadius(), curve.Ellipse().MinorRadius()};
                break;
            case GeomAbs_Hyperbola:
                fp.kind = "Hyperbola";
                break;
            case GeomAbs_Parabola:
                fp.kind = "Parabola";
                break;
            case GeomAbs_BezierCurve:
                fp.kind = "Bezier";
                break;
            case GeomAbs_BSplineCurve:
                fp.kind = "BSpline";
                break;
            case GeomAbs_OffsetCurve:
                fp.kind = "Offset";
                break;
            default:
                break;
        }
    }
}

void edgeFingerprint(const TopoDS_Edge& edge, Data::ElementFingerprint& fp)
{
    edgeIntrinsic(edge, fp);
    GProp_GProps props;
    BRepGProp::LinearProperties(edge, props);
    // A length within OCCT's confusion is none (ops#544): a cone's or a hole's apex circle
    // measures 0 on one platform and about 1e-15 on another, from the same file.
    if (props.Mass() > Precision::Confusion()) {
        fp.size = props.Mass();
        fp.center = toVector(props.CentreOfMass().XYZ());
        extentFingerprint(edge, fp);
        fp.outline = pointsAlong(edge);
    }
    else {
        // A degenerated edge has no length: its vertex stands for it.
        fp.size = 0.0;
        TopoDS_Vertex first = TopExp::FirstVertex(edge);
        if (!first.IsNull()) {
            fp.center = toVector(BRep_Tool::Pnt(first).XYZ());
        }
    }
}

// The sides' tolerance (ops#526 D2): a curved face whose normal is within this of square to an
// edge's principal normal (a fillet's boundary arc, where the normals meet at 6e-17) is tangent,
// `c0`; the solver's angle tolerance, 1e-6 rad.
constexpr double sideTolerance = 1e-6;

// A face's unit normal at \a point, with the face's orientation (outward on a solid), from the
// face's surface at the point's projection; false where it has none.
bool faceNormalAt(const TopoDS_Face& face, const gp_Pnt& point, gp_Dir& normal)
{
    // With the face's location, as the edge's point
    Handle(Geom_Surface) geometry = BRep_Tool::Surface(face);
    if (geometry.IsNull()) {
        return false;
    }
    GeomAPI_ProjectPointOnSurf projection(point, geometry);
    if (projection.NbPoints() == 0) {
        return false;
    }
    double u = 0.0;
    double v = 0.0;
    projection.LowerDistanceParameters(u, v);
    gp_Pnt at;
    gp_Vec du;
    gp_Vec dv;
    geometry->D1(u, v, at, du, dv);
    const gp_Vec n = du.Crossed(dv);
    if (n.Magnitude() <= gp::Resolution()) {
        return false;
    }
    normal = gp_Dir(n);
    if (face.Orientation() == TopAbs_REVERSED) {
        normal.Reverse();
    }
    return true;
}

bool isAnalyticCurved(GeomAbs_SurfaceType type)
{
    return type == GeomAbs_Cylinder || type == GeomAbs_Cone || type == GeomAbs_Sphere
        || type == GeomAbs_Torus;
}

Data::ElementFingerprint::Side directionSide(const gp_Dir& direction)
{
    Data::ElementFingerprint::Side side;
    side.direction = toVector(direction.XYZ());
    return side;
}

// The unit directions of \a edge away from its end \a vertex, a closed edge's both; none for a
// degenerated edge or one that doesn't end there
std::vector<gp_Dir> directionsAway(const TopoDS_Edge& edge, const TopoDS_Vertex& vertex)
{
    std::vector<gp_Dir> directions;
    if (BRep_Tool::Degenerated(edge)) {
        return directions;
    }
    BRepAdaptor_Curve curve(edge);
    const double first = curve.FirstParameter();
    const double last = curve.LastParameter();
    // Which ends of the edge the vertex is. Without the edge's orientation, TopExp::Vertices()
    // gives them in the curve's parameter order.
    TopoDS_Vertex v1;
    TopoDS_Vertex v2;
    TopExp::Vertices(edge, v1, v2);
    auto away = [&](double parameter, bool forward) {
        gp_Pnt at;
        gp_Vec tangent;
        curve.D1(parameter, at, tangent);
        if (tangent.Magnitude() > gp::Resolution()) {
            directions.emplace_back(forward ? tangent : -tangent);
        }
    };
    if (!v1.IsNull() && v1.IsSame(vertex)) {
        away(first, true);
    }
    if (!v2.IsNull() && v2.IsSame(vertex)) {
        away(last, false);
    }
    return directions;
}

// The sides of an element (ops#526 D2, Data::ElementFingerprint's version 7) of \a shape:
// - an edge: its planar faces' outward normals at its middle; a straight edge's cylinders and
//   cones the same way (their normal is constant along a ruling); a curved edge's analytic
//   curved faces by the side of its principal normal their normal points to (`c+`, `c-`, or `c0`
//   when square to it); freeform faces left out;
// - a vertex: its edges' unit directions away from it, a closed edge's both;
// - a cylinder, cone, sphere or torus face: `c+` when its normal at its middle points away from
//   its axis or centre, `c-` toward it; nothing for another face.
// Nothing for an element whose sides the shape doesn't give (a free wire's edge).
void sidesFingerprint(const TopoShape& shape, const TopoDS_Shape& sub, Data::ElementFingerprint& fp)
{
    using Side = Data::ElementFingerprint::Side;
    std::vector<Side> sides;
    // Each ancestor once: the shape's map lists an ancestor once per occurrence of the element
    // in it (a solid's edge in both of its faces, a seam twice in its face), and the sides are
    // compared as multisets
    auto ancestorsOnce = [&](TopAbs_ShapeEnum type) {
        std::vector<TopoDS_Shape> once;
        TopTools_MapOfShape seen;
        for (const auto& ancestor : shape.findAncestorsShapes(sub, type)) {
            if (seen.Add(ancestor)) {
                once.push_back(ancestor);
            }
        }
        return once;
    };
    if (sub.ShapeType() == TopAbs_EDGE) {
        const TopoDS_Edge& edge = TopoDS::Edge(sub);
        if (BRep_Tool::Degenerated(edge)) {
            return;
        }
        BRepAdaptor_Curve curve(edge);
        const double middle = (curve.FirstParameter() + curve.LastParameter()) / 2.0;
        const gp_Pnt point = curve.Value(middle);
        const bool straight = curve.GetType() == GeomAbs_Line;
        std::optional<gp_Dir> principal;
        if (!straight) {
            BRepLProp_CLProps props(curve, middle, 2, Precision::Confusion());
            if (props.IsTangentDefined() && props.Curvature() > Precision::Confusion()) {
                gp_Dir n;
                props.Normal(n);
                principal = n;
            }
        }
        for (const auto& ancestor : ancestorsOnce(TopAbs_FACE)) {
            const TopoDS_Face& face = TopoDS::Face(ancestor);
            const auto type = BRepAdaptor_Surface(face, Standard_False).GetType();
            const bool planar = type == GeomAbs_Plane;
            if (!planar && !isAnalyticCurved(type)) {
                continue;
            }
            gp_Dir normal;
            if (!faceNormalAt(face, point, normal)) {
                continue;
            }
            if (planar || (straight && (type == GeomAbs_Cylinder || type == GeomAbs_Cone))) {
                sides.push_back(directionSide(normal));
            }
            else if (!straight && principal) {
                const double along = normal.Dot(*principal);
                Side side;
                side.curve = std::abs(along) <= sideTolerance ? '0' : along > 0.0 ? '+' : '-';
                sides.push_back(side);
            }
        }
    }
    else if (sub.ShapeType() == TopAbs_VERTEX) {
        const TopoDS_Vertex& vertex = TopoDS::Vertex(sub);
        for (const auto& ancestor : ancestorsOnce(TopAbs_EDGE)) {
            for (const gp_Dir& direction : directionsAway(TopoDS::Edge(ancestor), vertex)) {
                sides.push_back(directionSide(direction));
            }
        }
    }
    else if (sub.ShapeType() == TopAbs_FACE) {
        const TopoDS_Face& face = TopoDS::Face(sub);
        BRepAdaptor_Surface surface(face);
        if (!isAnalyticCurved(surface.GetType())) {
            return;
        }
        const double u = (surface.FirstUParameter() + surface.LastUParameter()) / 2.0;
        const double v = (surface.FirstVParameter() + surface.LastVParameter()) / 2.0;
        gp_Pnt point;
        gp_Vec du;
        gp_Vec dv;
        surface.D1(u, v, point, du, dv);
        gp_Vec normal = du.Crossed(dv);
        if (normal.Magnitude() <= gp::Resolution()) {
            return;
        }
        if (face.Orientation() == TopAbs_REVERSED) {
            normal.Reverse();
        }
        // From the axis or the centre to the point
        gp_Vec outward;
        auto fromAxis = [&](const gp_Ax1& axis) {
            const gp_Vec q(axis.Location(), point);
            const gp_Vec a(axis.Direction());
            return q - a * q.Dot(a);
        };
        switch (surface.GetType()) {
            case GeomAbs_Cylinder:
                outward = fromAxis(surface.Cylinder().Axis());
                break;
            case GeomAbs_Cone:
                outward = fromAxis(surface.Cone().Axis());
                break;
            case GeomAbs_Sphere:
                outward = gp_Vec(surface.Sphere().Location(), point);
                break;
            default: {
                // A torus: from the nearest point of its major circle
                const gp_Torus torus = surface.Torus();
                gp_Vec radial = fromAxis(torus.Axis());
                if (radial.Magnitude() <= gp::Resolution()) {
                    return;
                }
                radial.Normalize();
                const gp_Pnt onCircle
                    = torus.Location().Translated(radial * torus.MajorRadius());
                outward = gp_Vec(onCircle, point);
                break;
            }
        }
        const double along = normal.Dot(outward);
        if (std::abs(along) <= sideTolerance * normal.Magnitude() * outward.Magnitude()) {
            return;
        }
        Side side;
        side.curve = along > 0.0 ? '+' : '-';
        sides.push_back(side);
    }
    if (sides.size() <= Data::ElementFingerprint::MaxSides) {
        fp.sides = std::move(sides);
    }
}

// The reference solver's cheap element descriptions (App::ElementHintsFunction, ops#105): for
// every element of a type of Shape, the intrinsic part of its fingerprint, measured as
// getElementFingerprint() measures it, and a point of its plane, line or vertex. The shape is
// explored once. None for a sketch's internal elements (InternalShape).
bool elementHints(const App::GeoFeature* geo, const char* type, std::vector<App::ElementHint>& hints)
{
    auto feature = dynamic_cast<const Feature*>(geo);
    if (!feature || !type) {
        return false;
    }
    const std::string_view name(type);
    const TopAbs_ShapeEnum shapeType = name == "Face" ? TopAbs_FACE
        : name == "Edge"                             ? TopAbs_EDGE
        : name == "Vertex"                           ? TopAbs_VERTEX
                                                     : TopAbs_SHAPE;
    const TopoShape& shape = feature->Shape.getShape();
    if (shapeType == TopAbs_SHAPE || shape.isNull()) {
        return false;
    }
    // In index order (the shape's cache), all at once: getSubShape() per index copies the shape.
    const std::vector<TopoDS_Shape> subs =
        shape.located(TopLoc_Location()).getSubShapes(shapeType);
    hints.assign(subs.size(), App::ElementHint());
    for (std::size_t k = 0; k < subs.size(); ++k) {
        App::ElementHint& hint = hints[k];
        const TopoDS_Shape& sub = subs[k];
        if (sub.IsNull()) {
            continue;
        }
        std::optional<Base::Vector3d> point;
        try {
            switch (shapeType) {
                case TopAbs_FACE:
                    hint.intrinsic.type = 'F';
                    faceIntrinsic(TopoDS::Face(sub), hint.intrinsic, &point);
                    break;
                case TopAbs_EDGE:
                    hint.intrinsic.type = 'E';
                    edgeIntrinsic(TopoDS::Edge(sub), hint.intrinsic, &point);
                    break;
                default:
                    hint.intrinsic.type = 'V';
                    hint.intrinsic.kind = "Point";
                    point = toVector(BRep_Tool::Pnt(TopoDS::Vertex(sub)).XYZ());
                    break;
            }
        }
        catch (const Standard_Failure&) {
            hint = App::ElementHint();
            continue;
        }
        hint.valid = true;
        if (point) {
            hint.anchor = *point;
            hint.hasAnchor = true;
        }
    }
    return true;
}

const bool elementHintsRegistered = (App::setElementHintsFunction(&elementHints), true);

// Whether a point lies over a face of Shape (App::ElementHoldsPointFunction, ops#360, PR 340
// round 4): within the distance, and every nearest point inside the face, none on its boundary;
// or the face's own centre of mass within the distance of the point (round 5: a piece shaped
// like an n or a ring has its centre over the hole it wraps, its nearest point on its edge).
// Or whether it lies within the distance of an edge, its ends included (ops#386: a piece of a far
// edge whose centre sits at the end of the piece left in its place).
// In the frame getElementFingerprint() measures in (without the shape's placement).
bool elementHoldsPoint(
    const App::GeoFeature* geo,
    const char* element,
    const Base::Vector3d& point,
    double distance
)
{
    auto feature = dynamic_cast<const Feature*>(geo);
    if (!feature || !element) {
        return false;
    }
    const TopoShape& shape = feature->Shape.getShape();
    if (shape.isNull()) {
        return false;
    }
    try {
        const TopoDS_Shape sub = shape.located(TopLoc_Location()).getSubShape(element, true);
        if (sub.IsNull()) {
            return false;
        }
        if (sub.ShapeType() == TopAbs_EDGE) {
            const TopoDS_Vertex vertex
                = BRepBuilderAPI_MakeVertex(gp_Pnt(point.x, point.y, point.z)).Vertex();
            BRepExtrema_DistShapeShape extrema(vertex, sub);
            return extrema.IsDone() && extrema.NbSolution() > 0 && extrema.Value() <= distance;
        }
        if (sub.ShapeType() != TopAbs_FACE) {
            return false;
        }
        GProp_GProps props;
        BRepGProp::SurfaceProperties(sub, props);
        if (props.CentreOfMass().Distance(gp_Pnt(point.x, point.y, point.z)) <= distance) {
            return true;
        }
        const TopoDS_Vertex vertex
            = BRepBuilderAPI_MakeVertex(gp_Pnt(point.x, point.y, point.z)).Vertex();
        BRepExtrema_DistShapeShape extrema(vertex, sub);
        if (!extrema.IsDone() || extrema.NbSolution() < 1 || extrema.Value() > distance) {
            return false;
        }
        for (int i = 1; i <= extrema.NbSolution(); ++i) {
            if (extrema.SupportTypeShape2(i) != BRepExtrema_IsInFace) {
                return false;
            }
        }
        return true;
    }
    catch (const Standard_Failure&) {
        return false;
    }
}

const bool elementHoldsPointRegistered = (App::setElementHoldsPointFunction(&elementHoldsPoint), true);

// The faces at each end of an edge of Shape (App::ElementEndFacesFunction, ops#1472): per end
// vertex, from the start of the edge's outline (pointsAlong()) to its end, the faces holding it and not the edge. A closed edge or
// one with a missing end has none.
bool elementEndFaces(
    const App::GeoFeature* geo,
    const char* element,
    std::vector<std::vector<std::string>>& ends
)
{
    ends.clear();
    auto feature = dynamic_cast<const Feature*>(geo);
    if (!feature || !element) {
        return false;
    }
    const TopoShape& shape = feature->Shape.getShape();
    if (shape.isNull()) {
        return false;
    }
    try {
        const TopoDS_Shape sub = shape.getSubShape(element, true);
        if (sub.IsNull() || sub.ShapeType() != TopAbs_EDGE) {
            return false;
        }
        TopoDS_Vertex first;
        TopoDS_Vertex last;
        TopExp::Vertices(TopoDS::Edge(sub), first, last);
        if (first.IsNull() || last.IsNull() || first.IsSame(last)) {
            return false;
        }
        // In the order of the edge's outline (pointsAlong(), the fingerprint's): the solver pairs
        // the ends by it (review c2f34 skeptic, F1)
        const auto points = pointsAlong(TopoDS::Edge(sub));
        if (points.size() < 2) {
            return false;
        }
        if (Base::Distance(toVector(BRep_Tool::Pnt(last).XYZ()), points.front())
            < Base::Distance(toVector(BRep_Tool::Pnt(first).XYZ()), points.front())) {
            std::swap(first, last);
        }
        const auto own = shape.findAncestors(sub, TopAbs_FACE);
        for (const TopoDS_Vertex& vertex : {first, last}) {
            std::vector<std::string> faces;
            for (int face : shape.findAncestors(vertex, TopAbs_FACE)) {
                if (face > 0 && std::find(own.begin(), own.end(), face) == own.end()) {
                    faces.push_back("Face" + std::to_string(face));
                }
            }
            ends.push_back(std::move(faces));
        }
        return true;
    }
    catch (const Standard_Failure&) {
        ends.clear();
        return false;
    }
}

const bool elementEndFacesRegistered = (App::setElementEndFacesFunction(&elementEndFaces), true);

// Whether an edge of Shape is the one edge of its two faces or of the whole shape
// (App::ElementSoleEdgeFunction, ops#1560)
bool elementSoleEdge(const App::GeoFeature* geo, const char* element, std::vector<std::string>& faces)
{
    faces.clear();
    auto feature = dynamic_cast<const Feature*>(geo);
    if (!feature || !element) {
        return false;
    }
    const TopoShape& shape = feature->Shape.getShape();
    if (shape.isNull()) {
        return false;
    }
    try {
        const TopoDS_Shape sub = shape.getSubShape(element, true);
        if (sub.IsNull() || sub.ShapeType() != TopAbs_EDGE) {
            return false;
        }
        if (shape.countSubShapes(TopAbs_EDGE) == 1) {
            return true;
        }
        std::set<int> own;
        for (int face : shape.findAncestors(sub, TopAbs_FACE)) {
            if (face > 0) {
                own.insert(face);
            }
        }
        if (own.size() != 2) {
            return false;
        }
        TopTools_IndexedMapOfShape edges;
        TopExp::MapShapes(shape.getSubShape(TopAbs_FACE, *own.begin()), TopAbs_EDGE, edges);
        for (TopExp_Explorer it(shape.getSubShape(TopAbs_FACE, *own.rbegin()), TopAbs_EDGE); it.More();
             it.Next()) {
            if (!it.Current().IsSame(sub) && edges.Contains(it.Current())) {
                return false;
            }
        }
        for (int face : own) {
            faces.push_back("Face" + std::to_string(face));
        }
        return true;
    }
    catch (const Standard_Failure&) {
        faces.clear();
        return false;
    }
}

const bool elementSoleEdgeRegistered = (App::setElementSoleEdgeFunction(&elementSoleEdge), true);

// The edges at a vertex of Shape with their directions away from it (App::ElementEdgesAtFunction,
// ops#1455), as sidesFingerprint() measures them
bool elementEdgesAt(
    const App::GeoFeature* geo,
    const char* element,
    std::vector<std::pair<std::string, Base::Vector3d>>& edges
)
{
    edges.clear();
    auto feature = dynamic_cast<const Feature*>(geo);
    if (!feature || !element) {
        return false;
    }
    const TopoShape& whole = feature->Shape.getShape();
    if (whole.isNull()) {
        return false;
    }
    try {
        const TopoShape shape = whole.located(TopLoc_Location());
        const TopoDS_Shape sub = shape.getSubShape(element, true);
        if (sub.IsNull() || sub.ShapeType() != TopAbs_VERTEX) {
            return false;
        }
        // The ancestor map lists an edge once per occurrence: each once
        std::set<int> once;
        for (int index : shape.findAncestors(sub, TopAbs_EDGE)) {
            if (index <= 0 || !once.insert(index).second) {
                continue;
            }
            const TopoDS_Shape edge = shape.getSubShape(TopAbs_EDGE, index);
            const auto directions = directionsAway(TopoDS::Edge(edge), TopoDS::Vertex(sub));
            if (directions.empty()) {
                // An edge without a direction there: the others alone would pass for a corner
                edges.clear();
                return false;
            }
            for (const gp_Dir& direction : directions) {
                edges.emplace_back("Edge" + std::to_string(index), toVector(direction.XYZ()));
            }
        }
        return true;
    }
    catch (const Standard_Failure&) {
        edges.clear();
        return false;
    }
}

const bool elementEdgesAtRegistered = (App::setElementEdgesAtFunction(&elementEdgesAt), true);

// What a fillet replaced in its last build, if it holds the shape that build gave (ops#1374,
// App::MakerReplacementsFunction): R1's object test. Only Part::Fillet and PartDesign::Fillet
// keep one (FilletFallback::MitreMapOwner); any other object answers none.
const Data::MakerReplacements* makerReplacements(const App::DocumentObject* maker)
{
    const auto* owner = dynamic_cast<const FilletFallback::MitreMapOwner*>(maker);
    const auto* feature = dynamic_cast<const Part::Feature*>(maker);
    if (!owner || !feature) {
        return nullptr;
    }
    return owner->mitreRecord.validFor(feature->Shape.getShape().getShape());
}

const bool makerReplacementsRegistered
    = (App::setMakerReplacementsFunction(&makerReplacements), true);

// The fillet witness's equality (ops#1385 P2b, rule G-c; skeptic S1 in
// `notes/mitre-witness-1385.md`): the same numbers of faces, edges and vertices, the same volume
// within the place size, and every element of each kind at the place of exactly one element of
// the other, one to one, by the place picks' own test (atSamePlace() at their tolerances and
// distance). Sorted lists of sizes would miss a face split again between the same vertices
bool witnessEqual(
    const TopoShape& kept,
    const TopoShape& again,
    double diagonal,
    const Data::GeometryTolerances& tolerances,
    double distance,
    std::string& why
)
{
    GProp_GProps keptProps;
    GProp_GProps againProps;
    BRepGProp::VolumeProperties(kept.getShape(), keptProps);
    BRepGProp::VolumeProperties(again.getShape(), againProps);
    const double volume = keptProps.Mass();
    if (std::abs(volume - againProps.Mass())
        > tolerances.placeSize * std::max(1.0, std::abs(volume))) {
        why = "the volume differs (" + std::to_string(volume) + " saved, "
            + std::to_string(againProps.Mass()) + " without the mitres)";
        return false;
    }
    std::string counts;
    for (const auto& [type, name] : {std::pair {TopAbs_FACE, "Face"},
                                     std::pair {TopAbs_EDGE, "Edge"},
                                     std::pair {TopAbs_VERTEX, "Vertex"}}) {
        const int count = static_cast<int>(kept.countSubShapes(type));
        const int againCount = static_cast<int>(again.countSubShapes(type));
        if (againCount != count) {
            why = std::string(name) + " counts differ (" + std::to_string(count) + " saved, "
                + std::to_string(againCount) + " without the mitres)";
            return false;
        }
        auto fingerprints = [&](const TopoShape& shape, std::vector<Data::ElementFingerprint>& out) {
            out.resize(count);
            for (int i = 1; i <= count; ++i) {
                const std::string element = name + std::to_string(i);
                if (!Feature::getElementFingerprint(shape, element.c_str(), out[i - 1])
                    || !out[i - 1].isValid()) {
                    return false;
                }
            }
            return true;
        };
        std::vector<Data::ElementFingerprint> saved;
        std::vector<Data::ElementFingerprint> now;
        if (!fingerprints(kept, saved) || !fingerprints(again, now)) {
            why = std::string("a ") + name + " can't be measured";
            return false;
        }
        std::vector<bool> taken(count, false);
        for (int i = 0; i < count; ++i) {
            int match = -1;
            for (int j = 0; j < count; ++j) {
                if (Data::atSamePlace(saved[i], now[j], diagonal, tolerances, distance)) {
                    if (match >= 0) {
                        why = std::string(name) + std::to_string(i + 1)
                            + " is at the place of two elements without the mitres";
                        return false;
                    }
                    match = j;
                }
            }
            if (match < 0 || taken[match]) {
                why = std::string(name) + std::to_string(i + 1) + " saved is at no place "
                    + (match < 0 ? "of the build without the mitres" : "of its own (one to one)");
                return false;
            }
            taken[match] = true;
        }
        counts += (counts.empty() ? "" : "/") + std::to_string(count);
    }
    why = "the build without the mitres equals the saved result (" + counts
        + " faces/edges/vertices, one to one)";
    return true;
}

// App::MakerWitnessFunction (ops#1385 P2b, rule G-c): a fillet that holds a compute's witness
// (FilletFallback::MitreMapOwner) builds it under its own time budget; anything it throws, a
// stop by the budget included, is no witness, and the fillet's own outcome is untouched (S4, G10)
bool makerWitness(
    const App::DocumentObject* maker,
    double diagonal,
    const Data::GeometryTolerances& tolerances,
    double distance,
    std::string* why
)
{
    std::string text;
    bool equal = false;
    const auto* owner = dynamic_cast<const FilletFallback::MitreMapOwner*>(maker);
    if (!owner || !dynamic_cast<const Part::Feature*>(maker)) {
        text = "not a fillet";
    }
    else if (!owner->witnessBuild || owner->witnessKept.isNull()) {
        text = "no result kept from the file";
    }
    else {
        try {
            TopoShape again;
            {
                KernelBudget::OwnBudget budget;
                again = owner->witnessBuild();
            }
            if (again.isNull()) {
                text = "the build without the mitres failed";
            }
            else {
                equal = witnessEqual(owner->witnessKept, again, diagonal, tolerances, distance, text);
            }
        }
        catch (const Base::Exception& e) {
            text = std::string("the build without the mitres threw: ") + e.what();
        }
        catch (const Standard_Failure& e) {
            const char* message = e.GetMessageString();
            text = std::string("the build without the mitres threw: ") + (message ? message : "");
        }
        catch (const std::exception& e) {
            text = std::string("the build without the mitres threw: ") + e.what();
        }
        catch (...) {
            text = "the build without the mitres threw";
        }
    }
    if (why) {
        *why = std::move(text);
    }
    return equal;
}

const bool makerWitnessRegistered = (App::setMakerWitnessFunction(&makerWitness), true);

// Whether the line through a point along a direction meets a face of Shape inside it, not on its
// boundary, within the distance of the point (App::ElementHoldsPointAlongFunction, PR 366 round
// 8). Seen along a Pad's sweep: the nearest point of a tilted cap to a point beside it, seen so,
// may lie inside the cap. Round 9: the line alone decides. The face's centre of mass within the
// distance (elementHoldsPoint()'s clause for a piece whose centre lies over its hole) held a long
// thin strip's centre by the whole cap beside it, across a seam; the saved point of such a piece
// is a point inside it since round 6. An edge as elementHoldsPoint() takes it.
bool elementHoldsPointAlong(
    const App::GeoFeature* geo,
    const char* element,
    const Base::Vector3d& point,
    const Base::Vector3d& along,
    double distance
)
{
    auto feature = dynamic_cast<const Feature*>(geo);
    if (!feature || !element) {
        return false;
    }
    const TopoShape& shape = feature->Shape.getShape();
    if (shape.isNull()) {
        return false;
    }
    try {
        const TopoDS_Shape sub = shape.located(TopLoc_Location()).getSubShape(element, true);
        if (sub.IsNull()) {
            return false;
        }
        if (sub.ShapeType() == TopAbs_EDGE) {
            return elementHoldsPoint(geo, element, point, distance);
        }
        if (sub.ShapeType() != TopAbs_FACE) {
            return false;
        }
        const gp_Pnt origin(point.x, point.y, point.z);
        BRepIntCurveSurface_Inter hits;
        hits.Init(sub, gp_Lin(origin, gp_Dir(along.x, along.y, along.z)), Precision::Confusion());
        for (; hits.More(); hits.Next()) {
            if (hits.State() == TopAbs_IN && std::abs(hits.W()) <= distance) {
                return true;
            }
        }
        return false;
    }
    catch (const Standard_Failure&) {
        return false;
    }
}

const bool elementHoldsPointAlongRegistered
    = (App::setElementHoldsPointAlongFunction(&elementHoldsPointAlong), true);

}  // namespace

bool Feature::getElementFingerprint(const char* element, Data::ElementFingerprint& fingerprint) const
{
    return getElementFingerprint(Shape.getShape(), element, fingerprint);
}

bool Feature::getElementFingerprint(
    const TopoShape& shape,
    const char* element,
    Data::ElementFingerprint& fingerprint
)
{
    fingerprint = Data::ElementFingerprint();
    if (!element || shape.isNull()) {
        return false;
    }
    // Without the shape's own placement. The copy keeps the shape's cache, which doesn't depend
    // on the location: a copy of the bare TopoDS_Shape would rebuild the whole sub-shape map on
    // every call (ops#90).
    TopoShape located = shape.located(TopLoc_Location());
    TopoDS_Shape sub = located.getSubShape(element, true);
    if (sub.IsNull()) {
        return false;
    }
    Data::ElementFingerprint fp;
    try {
        switch (sub.ShapeType()) {
            case TopAbs_FACE:
                fp.type = 'F';
                keptFaceFingerprint(TopoDS::Face(sub), fp);
                break;
            case TopAbs_EDGE:
                fp.type = 'E';
                edgeFingerprint(TopoDS::Edge(sub), fp);
                break;
            case TopAbs_VERTEX:
                fp.type = 'V';
                fp.kind = "Point";
                fp.center = toVector(BRep_Tool::Pnt(TopoDS::Vertex(sub)).XYZ());
                break;
            default:
                return false;
        }
    }
    catch (const Standard_Failure&) {
        return false;
    }
    // The sides (ops#526 D2), from the shape's cached ancestor maps: a failure leaves them out,
    // which loses discrimination only
    try {
        sidesFingerprint(located, sub, fp);
    }
    catch (const Standard_Failure&) {
        fp.sides.clear();
    }
    fingerprint = std::move(fp);
    return true;
}

App::ElementNamePair Feature::getExportElementName(TopoShape shape, const char* name) const
{
    Data::MappedElement mapped = shape.getElementName(name);
    auto res = shape.shapeTypeAndIndex(mapped.index);
    static const int MinLowerTopoNames = 3;
    static const int MaxLowerTopoNames = 10;
    if (res.second && !mapped.name) {
        // Here means valid index name, but no mapped name, check to see if
        // we shall generate the high level topo name.
        //
        // The general idea of the algorithm is to find the minimum number of
        // lower elements that can identify the given higher element, and
        // combine their names to generate the name for the higher element.
        //
        // In theory, all it takes to find one lower element that only appear
        // in the given higher element. To make the algorithm more robust
        // against model changes, we shall take minimum MinLowerTopoNames lower
        // elements.
        //
        // On the other hand, it may be possible to take too many elements for
        // disambiguation. We shall limit to maximum MaxLowerTopoNames. If the
        // chosen elements are not enough to disambiguate the higher element,
        // we'll include an index for disambiguation.

        auto subshape = shape.getSubTopoShape(res.first, res.second, true);
        TopAbs_ShapeEnum lower;
        Data::IndexedName idxName;
        if (!subshape.isNull()) {
            switch (res.first) {
                case TopAbs_WIRE:
                    lower = TopAbs_EDGE;
                    idxName = Data::IndexedName::fromConst("Edge", 1);
                    break;
                case TopAbs_SHELL:
                case TopAbs_SOLID:
                case TopAbs_COMPOUND:
                case TopAbs_COMPSOLID:
                    lower = TopAbs_FACE;
                    idxName = Data::IndexedName::fromConst("Face", 1);
                    break;
                default:
                    lower = TopAbs_SHAPE;
            }
            if (lower != TopAbs_SHAPE) {
                typedef std::pair<size_t, std::vector<int>> NameEntry;
                std::vector<NameEntry> indices;
                std::vector<Data::MappedName> names;
                std::vector<int> ancestors;
                int count = 0;
                for (auto& ss : subshape.getSubTopoShapes(lower)) {
                    auto name = ss.getMappedName(idxName);
                    if (!name) {
                        continue;
                    }
                    indices.emplace_back(names.size(), shape.findAncestors(ss.getShape(), res.first));
                    names.push_back(name);
                    if (indices.back().second.size() == 1 && ++count >= MinLowerTopoNames) {
                        break;
                    }
                }

                if (names.size() >= MaxLowerTopoNames) {
                    std::stable_sort(
                        indices.begin(),
                        indices.end(),
                        [](const NameEntry& a, const NameEntry& b) {
                            return a.second.size() < b.second.size();
                        }
                    );
                    std::vector<Data::MappedName> sorted;
                    auto pos = 0;
                    sorted.reserve(names.size());
                    for (auto& v : indices) {
                        size_t size = ancestors.size();
                        if (size == 0) {
                            ancestors = v.second;
                        }
                        else if (size > 1) {
                            for (auto it = ancestors.begin(); it != ancestors.end();) {
                                if (std::ranges::find(v.second, *it) == v.second.end()) {
                                    it = ancestors.erase(it);
                                    if (ancestors.size() == 1) {
                                        break;
                                    }
                                }
                                else {
                                    ++it;
                                }
                            }
                        }
                        auto itPos = sorted.end();
                        if (size == 1 || size != ancestors.size()) {
                            itPos = sorted.begin() + pos;
                            ++pos;
                        }
                        sorted.insert(itPos, names[v.first]);
                        if (size == 1 && sorted.size() >= MinLowerTopoNames) {
                            break;
                        }
                    }
                }

                names.resize(std::min((int)names.size(), MaxLowerTopoNames));
                if (names.size()) {
                    std::string op;
                    if (ancestors.size() > 1) {
                        // The current chosen elements are not enough to
                        // identify the higher element, generate an index for
                        // disambiguation.
                        auto it = std::ranges::find(ancestors, res.second);
                        if (it == ancestors.end()) {
                            assert(0 && "ancestor not found");  // this shouldn't happen
                        }

                        op = Data::POSTFIX_INDEX + std::to_string(it - ancestors.begin());
                    }

                    // Note: setting names to shape will change its underlying
                    // shared element name table. This actually violates the
                    // const'ness of this function.
                    //
                    // To be const correct, we should have made the element
                    // name table to be implicit sharing (i.e. copy on change).
                    //
                    // Not sure if there is any side effect of indirectly
                    // change the element map inside the Shape property without
                    // recording the change in undo stack.
                    //
                    mapped.name = shape.setElementComboName(
                        mapped.index,
                        names,
                        mapped.index.getType(),
                        op.c_str()
                    );
                }
            }
        }
    }
    else if (!res.second && mapped.name) {
        const char* dot = strchr(name, '.');
        if (dot) {
            ++dot;
            // Here means valid mapped name, but cannot find the corresponding
            // indexed name. This usually means the model has been changed. The
            // original indexed name is usually appended to the mapped name
            // separated by a dot. We use it as a clue to decode the combo name
            // set above, and try to single out one sub shape that has all the
            // lower elements encoded in the combo name. But since we don't
            // always use all the lower elements for encoding, this can only be
            // consider a heuristics.
            if (Data::hasMissingElement(dot)) {
                dot += strlen(Data::MISSING_PREFIX);
            }
            std::pair<TopAbs_ShapeEnum, int> occindex = shape.shapeTypeAndIndex(dot);
            if (occindex.second > 0) {
                auto idxName = Data::IndexedName::fromConst(
                    shape.shapeName(occindex.first).c_str(),
                    occindex.second
                );
                std::string postfix;
                auto names
                    = shape.decodeElementComboName(idxName, mapped.name, idxName.getType(), &postfix);
                std::vector<int> ancestors;
                if (names.empty()) {
                    // Naming based heuristic has failed to find the element.  Let's see if we can
                    // find it by matching either planes for faces or lines for edges.
                    auto searchShape = this->Shape.getShape();
                    // If we're still out at a Shell, Solid, CompSolid, or Compound drill in
                    while (!searchShape.getShape().IsNull()
                           && searchShape.getShape().ShapeType() < TopAbs_FACE) {
                        auto shapes = searchShape.getSubTopoShapes();
                        if (shapes.empty()) {  // No more subshapes, so don't continue
                            break;
                        }
                        searchShape = shapes.front();  // After the break, so we stopped at
                                                       // innermost container
                    }
                    if (ancestors.size() > 1 && boost::starts_with(postfix, Data::POSTFIX_INDEX)) {
                        std::istringstream iss(postfix.c_str() + strlen(Data::POSTFIX_INDEX));
                        int idx;
                        if (iss >> idx && idx >= 0 && idx < (int)ancestors.size()) {
                            ancestors.resize(1, ancestors[idx]);
                        }
                    }
                    if (ancestors.size() == 1) {
                        idxName.setIndex(ancestors.front());
                        mapped.index = idxName;
                    }
                }
                for (auto& name : names) {
                    auto index = shape.getIndexedName(name);
                    if (!index) {
                        ancestors.clear();
                        break;
                    }
                    auto oidx = shape.shapeTypeAndIndex(index);
                    auto subshape = shape.getSubShape(oidx.first, oidx.second);
                    if (subshape.IsNull()) {
                        ancestors.clear();
                        break;
                    }
                    auto current = shape.findAncestors(subshape, occindex.first);
                    if (ancestors.empty()) {
                        ancestors = std::move(current);
                    }
                    else {
                        for (auto it = ancestors.begin(); it != ancestors.end();) {
                            if (std::ranges::find(current, *it) == current.end()) {
                                it = ancestors.erase(it);
                            }
                            else {
                                ++it;
                            }
                        }
                        if (ancestors.empty()) {  // model changed beyond recognition, bail!
                            break;
                        }
                    }
                }
                if (ancestors.size() > 1 && boost::starts_with(postfix, Data::POSTFIX_INDEX)) {
                    std::istringstream iss(postfix.c_str() + strlen(Data::POSTFIX_INDEX));
                    int idx;
                    if (iss >> idx && idx >= 0 && idx < (int)ancestors.size()) {
                        ancestors.resize(1, ancestors[idx]);
                    }
                }
                if (ancestors.size() == 1) {
                    idxName.setIndex(ancestors.front());
                    mapped.index = idxName;
                }
            }
        }
    }
    return App::GeoFeature::_getElementName(name, mapped);
}

App::DocumentObject* Feature::getSubObject(
    const char* subname,
    PyObject** pyObj,
    Base::Matrix4D* pmat,
    bool transform,
    int depth
) const
{
    while (subname && *subname == '.') {
        ++subname;  // skip leading .
    }

    // having '.' inside subname means it is referencing some children object,
    // instead of any sub-element from ourself
    if (subname && !Data::isMappedElement(subname) && strchr(subname, '.')) {
        return App::DocumentObject::getSubObject(subname, pyObj, pmat, transform, depth);
    }

    Base::Matrix4D _mat;
    auto& mat = pmat ? *pmat : _mat;
    if (transform) {
        mat *= Placement.getValue().toMatrix();
    }

    if (!pyObj) {
        // TopoShape::hasSubShape is kind of slow, let's cut outself some slack here.
        return const_cast<Feature*>(this);
    }

    try {
        TopoShape ts(Shape.getShape());
        bool doTransform = mat != ts.getTransform();
        if (doTransform) {
            ts.setShape(ts.getShape().Located(TopLoc_Location()), false);
        }
        if (subname && *subname && !ts.isNull()) {
            ts = ts.getSubTopoShape(subname, true);
        }
        if (doTransform && !ts.isNull()) {
            static int sCopy = -1;
            if (sCopy < 0) {
                ParameterGrp::handle hGrp = App::GetApplication().GetParameterGroupByPath(
                    "User parameter:BaseApp/Preferences/Mod/Part/General"
                );
                sCopy = hGrp->GetBool("CopySubShape", false) ? 1 : 0;
            }
            bool copy = sCopy ? true : false;
            if (!copy) {
                // Work around OCC bug on transforming circular edge with an
                // offset surface. The bug probably affect other shape type,
                // too.
                TopExp_Explorer exp(ts.getShape(), TopAbs_EDGE);
                if (exp.More()) {
                    auto edge = TopoDS::Edge(exp.Current());
                    exp.Next();
                    if (!exp.More()) {
                        BRepAdaptor_Curve curve(edge);
                        copy = curve.GetType() == GeomAbs_Circle;
                    }
                }
            }
            ts.transformShape(mat, copy, true);
        }
        *pyObj = Py::new_reference_to(shape2pyshape(ts));
        return const_cast<Feature*>(this);
    }
    catch (Standard_Failure& e) {
        // FIXME: Do not handle the exception here because it leads to a flood of irrelevant and
        // annoying error messages.
        // For example: https://forum.freecad.org/viewtopic.php?f=19&t=42216
        // Instead either raise a sub-class of Base::Exception and let it handle by the calling
        // instance or do simply nothing. For now the error message is degraded to a log message.
        std::ostringstream str;
        Standard_CString msg = e.GetMessageString();

        // Avoid name mangling
#if OCC_VERSION_HEX >= 0x080000
        str << e.ExceptionType() << " ";
#else
        str << e.DynamicType()->get_type_name() << " ";
#endif

        if (msg) {
            str << msg;
        }
        else {
            str << "No OCCT Exception Message";
        }
        str << ": " << getFullName();
        if (subname) {
            str << '.' << subname;
        }
        FC_LOG(str.str());
        return nullptr;
    }
}

namespace
{
// A file's path as one string however it was reached: canonical (links resolved, e.g. macOS's
// /var in /private/var) as far as it exists, `/` separators, case-folded on every platform. The
// same tree then gives the same keys on Windows and on macOS (case-insensitive by default), so a
// file exchanged between them keeps its binders' names. Two files differing only in case in one
// folder of a case-sensitive file system share a key: PR 104's duplicate counts for that pair.
QString normalFilePath(const std::string& file)
{
    QFileInfo info(QString::fromUtf8(file.c_str()));
    QString path = info.canonicalFilePath();
    if (path.isEmpty()) {
        // Not there (yet): its folder made canonical, if that is
        const QString folder = QFileInfo(info.absolutePath()).canonicalFilePath();
        path = folder.isEmpty() ? QDir::cleanPath(info.absoluteFilePath())
                                : folder + QLatin1Char('/') + info.fileName();
    }
    return path.toCaseFolded();
}

// 32-bit FNV-1a, in decimal: the same on every platform and in every run
std::string fnv1a(const QByteArray& bytes)
{
    std::uint32_t hash = 2166136261U;
    for (char c : bytes) {
        hash ^= static_cast<unsigned char>(c);
        hash *= 16777619U;
    }
    return std::to_string(hash);
}
}  // namespace

std::string Part::boundaryIndex(const std::string& ownerFile, const std::string& sourceFile)
{
    const QString owner = normalFilePath(ownerFile);
    // QDir gives the absolute path when there is no relative one (another drive)
    const QString key = QDir(QFileInfo(owner).path()).relativeFilePath(normalFilePath(sourceFile));
    return fnv1a(key.toUtf8());
}

std::string Part::boundaryIndex(const App::Document& owner, const App::Document& source)
{
    if (&owner == &source) {
        return "0";  // one file, as a Link has one source
    }
    const std::string ownerFile = owner.getFileName() ? owner.getFileName() : "";
    const std::string sourceFile = source.getFileName() ? source.getFileName() : "";
    if (sourceFile.empty()) {
        return fnv1a(QByteArray(source.getName()));
    }
    // The paths are made canonical through the file system: once per pair of files
    static std::mutex mutex;
    static std::map<std::pair<std::string, std::string>, std::string> keys;
    std::lock_guard<std::mutex> lock(mutex);
    auto [it, added] = keys.try_emplace({ownerFile, sourceFile});
    if (added) {
        // An unsaved owner: the source's absolute path, until the owner has a file
        it->second = ownerFile.empty() ? fnv1a(normalFilePath(sourceFile).toUtf8())
                                       : boundaryIndex(ownerFile, sourceFile);
    }
    return it->second;
}

std::string Part::boundaryPostfix(const std::string& index)
{
    return std::string(Data::POSTFIX_EXTERNAL_TAG) + ':' + index;
}

std::string Part::boundaryIndexOf(const char* postfix)
{
    std::string_view rest(postfix ? postfix : "");
    if (!rest.starts_with(Data::POSTFIX_EXTERNAL_TAG)) {
        return "0";
    }
    rest.remove_prefix(std::string_view(Data::POSTFIX_EXTERNAL_TAG).size());
    if (rest.size() < 2 || rest.front() != ':') {
        return "0";  // the external postfix alone, or with a link array's `;:I<n>`
    }
    rest.remove_prefix(1);
    if (!std::all_of(rest.begin(), rest.end(), [](char c) { return c >= '0' && c <= '9'; })) {
        return "0";
    }
    return std::string(rest);
}

std::string Part::linkCopyIndexOf(const char* postfix)
{
    std::string_view rest(postfix ? postfix : "");
    const bool linkCopy = rest.starts_with(Data::POSTFIX_LINK_COPY);
    if (linkCopy) {
        rest.remove_prefix(std::string_view(Data::POSTFIX_LINK_COPY).size());
    }
    else if (rest.starts_with(Data::POSTFIX_EXTERNAL_TAG)) {
        rest.remove_prefix(std::string_view(Data::POSTFIX_EXTERNAL_TAG).size());
    }
    else {
        return {};
    }
    std::string_view number;
    if (rest.starts_with(Data::POSTFIX_INDEX)) {
        number = rest.substr(std::string_view(Data::POSTFIX_INDEX).size());
        if (number.empty()
            || !std::all_of(number.begin(), number.end(), [](char c) { return c >= '0' && c <= '9'; })) {
            number = {};
        }
    }
    if (!linkCopy && number.empty()) {
        return {};  // a plain Link or a binder across documents: its boundary section is its key
    }
    return "L" + std::string(number);
}

// The name before the boundary section if \a name, in a shape tagged \a shapeTag, ends in one of
// the shape's own object (`<prefix>|_;_;<shapeTag>;EXT;<index>;...`, ops#56), in its plain form:
// the history step from \a name reaches that name, which came from another document, and its tag
// is an object ID there. Otherwise empty. \a index, if given, gets the section's index (a binder's
// key of the source's file, boundaryIndex(); 0 for a Link, ops#112).
static std::string importedName(
    const Data::MappedName& name,
    long shapeTag,
    std::string* index = nullptr
)
{
    std::string text = name.toString();
    if (boost::starts_with(text, Data::ELEMENT_MAP_PREFIX)) {
        text.erase(0, Data::ELEMENT_MAP_PREFIX_SIZE);
    }
    if (text.find(Data::NameTable::Marker) != std::string::npos) {
        text = Data::NameTable::instance().toPlain(text);
    }
    auto sections = Data::NameAncestry::splitSections(text);
    if (sections.size() < 2) {
        return {};
    }
    const auto& last = Data::MappedName::getDecodedMappedName(std::string(sections.back()));
    if (last.size() != 1 || last.front().opCode != Part::OpCodes::External
        || last.front().iterationTag != std::to_string(std::abs(shapeTag))) {
        return {};
    }
    if (index) {
        *index = last.front().index;
    }
    return text.substr(0, static_cast<std::size_t>(sections.back().data() - text.data()) - 1);
}

// The object with ID \a tag in the other document an imported name came from, for an \a owner
// that isn't a link to it (a SubShapeBinder of another document's object, a group holding a
// link, ops#56). \a imported is the name before the boundary section, \a original the name the
// history step reached. The document is one of those of the objects \a owner links to, and it
// counts only if the name is one of its: an object there that \a owner links to has \a imported in its shape (the
// tag may be another object's there, e.g. a Pad's bottom face is named by its sketch), or, for
// a source without an element map (\a original an index, the name made at the boundary), the
// object with ID \a tag has that element. One such document, or null (none, or several: the
// walk stops rather than guess). Several documents have the name when they are copies of one
// file (a binder of both twins, ops#112): then the one whose file the boundary section's index,
// \a boundary, names (boundaryIndex()), if there is one.
static App::DocumentObject* importedSource(
    App::DocumentObject* owner,
    long tag,
    const std::string& imported,
    const Data::MappedName& original,
    const std::string& boundary
)
{
    std::map<App::Document*, std::vector<App::DocumentObject*>> linkedByDocument;
    for (auto obj : owner->getOutList()) {
        auto linked = obj ? obj->getLinkedObject(true) : nullptr;
        for (auto o : {obj, linked}) {
            if (o && o->getDocument() != owner->getDocument()) {
                linkedByDocument[o->getDocument()].push_back(o);
            }
        }
    }
    auto shapeOf = [](App::DocumentObject* obj) {
        return Part::Feature::getTopoShape(
            obj,
            Part::ShapeOption::ResolveLink | Part::ShapeOption::Transform
        );
    };
    const Data::MappedName importedMapped(imported);
    const Data::IndexedName index(original.toString().c_str());
    std::vector<App::DocumentObject*> found;
    for (const auto& [doc, objects] : linkedByDocument) {
        auto obj = doc->getObjectByID(std::abs(tag));
        if (!obj) {
            continue;
        }
        bool has = std::any_of(objects.begin(), objects.end(), [&](App::DocumentObject* o) {
            return static_cast<bool>(shapeOf(o).getIndexedName(importedMapped));
        });
        if (!has && index) {
            // An element of a shape without a map, named by its index (an IDX section's source)
            has = index.getIndex() > 0
                && static_cast<int>(shapeOf(obj).countSubShapes(index.getType()))
                    >= index.getIndex();
        }
        if (has) {
            found.push_back(obj);
        }
    }
    if (found.size() > 1 && boundary != "0") {
        std::erase_if(found, [&](App::DocumentObject* obj) {
            return Part::boundaryIndex(*owner->getDocument(), *obj->getDocument()) != boundary;
        });
    }
    return found.size() == 1 ? found.front() : nullptr;
}

static std::vector<std::pair<long, Data::MappedName>> getElementSource(
    App::DocumentObject* owner,
    TopoShape shape,
    const Data::MappedName& name,
    char type
)
{
    std::set<std::pair<App::Document*, long>> tagSet;
    std::vector<std::pair<long, Data::MappedName>> ret;
    ret.emplace_back(0, name);
    int depth = 0;
    while (1) {
        Data::MappedName original;
        std::vector<Data::MappedName> history;
        // It is possible the name does not belong to the shape, e.g. when user
        // changes modeling order in PartDesign. So we try to assign the
        // document hasher here in case getElementHistory() needs to de-hash
        if (!shape.Hasher && owner) {
            shape.Hasher = owner->getDocument()->getStringHasher();
        }
        long tag = shape.getElementHistory(ret.back().second, &original, &history);
        // No progress: the same name under the same tag again, e.g. through a shape whose tag
        // isn't its object's ID. A V2 name keeps its name across objects (ops#27).
        if (!tag
            || (std::abs(tag) == std::abs(ret.back().first) && original == ret.back().second)) {
            break;
        }
        auto obj = owner;
        App::Document* doc = nullptr;
        if (owner) {
            auto from = owner;
            doc = owner->getDocument();
            for (;; ++depth) {
                auto linked = owner->getLinkedObject(false, nullptr, false, depth);
                if (linked == owner) {
                    break;
                }
                owner = linked;
                if (owner->getDocument() != doc) {
                    doc = owner->getDocument();
                    break;
                }
            }
            if (owner->isDerivedFrom<App::GeoFeature>()) {
                auto ownerGeoFeature = static_cast<App::GeoFeature*>(owner)->getElementOwner(
                    ret.back().second
                );
                if (ownerGeoFeature) {
                    doc = ownerGeoFeature->getDocument();
                }
            }
            std::string index;
            auto imported = doc == from->getDocument()
                ? importedName(ret.back().second, shape.Tag, &index)
                : std::string();
            if (!imported.empty()) {
                obj = importedSource(from, tag, imported, original, index);
                doc = obj ? obj->getDocument() : nullptr;
            }
            else {
                obj = doc->getObjectByID(tag < 0 ? -tag : tag);
            }
            if (type) {
                for (auto& hist : history) {
                    if (shape.elementType(hist) != type) {
                        return ret;
                    }
                }
            }
        }
        owner = 0;
        if (!obj) {
            // Object maybe deleted, but it is still possible to extract the
            // source element name from hasher table.
            shape.setShape(TopoDS_Shape());
            doc = nullptr;
        }
        else {
            shape = Part::Feature::getTopoShape(
                obj,
                Part::ShapeOption::ResolveLink | Part::ShapeOption::Transform,
                nullptr,
                nullptr,
                &owner
            );
        }
        if (type && shape.elementType(original) != type) {
            break;
        }

        if (std::abs(tag) != ret.back().first && !tagSet.insert(std::make_pair(doc, tag)).second) {
            // Because an object might be deleted, which may be a link/binder
            // that points to an external object that contain element name
            // using external hash table. We shall prepare for circular element
            // map due to looking up in the wrong table.
            if (FC_LOG_INSTANCE.isEnabled(FC_LOGLEVEL_LOG)) {
                FC_WARN("circular element mapping");
            }
            break;
        }
        // "Compact" makes an owned copy to ensure we don't have a dangling point later on
        original.compact();
        ret.emplace_back(tag, original);
    }
    return ret;
}

std::list<Data::HistoryItem> Feature::getElementHistory(
    App::DocumentObject* feature,
    const char* name,
    bool recursive,
    bool sameType
)
{
    std::list<Data::HistoryItem> ret;
    TopoShape shape = getTopoShape(feature, ShapeOption::ResolveLink | ShapeOption::Transform);
    Data::IndexedName idx(name);
    Data::MappedName element;
    Data::MappedName prevElement;
    if (idx) {
        element = shape.getMappedName(idx, true);
    }
    else if (Data::isMappedElement(name)) {
        element = Data::MappedName(Data::newElementName(name));
    }
    else {
        element = Data::MappedName(name);
    }
    char element_type = 0;
    if (sameType) {
        element_type = shape.elementType(element);
    }
    int depth = 0;
    do {
        Data::MappedName original;
        ret.emplace_back(feature, element);
        long tag = shape.getElementHistory(element, &original, &ret.back().intermediates);

        ret.back().index = shape.getIndexedName(element);
        if (!ret.back().index && prevElement) {
            ret.back().index = shape.getIndexedName(prevElement);
            if (ret.back().index) {
                ret.back().intermediates.insert(ret.back().intermediates.begin(), element);
                ret.back().element = prevElement;
            }
        }
        if (ret.back().intermediates.size()) {
            prevElement = ret.back().intermediates.back();
        }
        else {
            prevElement = Data::MappedName();
        }

        App::DocumentObject* obj = nullptr;
        if (tag) {
            auto from = feature;
            App::Document* doc = feature->getDocument();
            for (;; ++depth) {
                auto linked = feature->getLinkedObject(false, nullptr, false, depth);
                if (linked == feature) {
                    break;
                }
                feature = linked;
                if (feature->getDocument() != doc) {
                    doc = feature->getDocument();
                    break;
                }
            }
            if (feature->isDerivedFrom<App::GeoFeature>()) {
                auto ownerGeoFeature = static_cast<App::GeoFeature*>(feature)->getElementOwner(element);
                if (ownerGeoFeature) {
                    doc = ownerGeoFeature->getDocument();
                }
            }
            // A step out of an imported name, where the owner isn't a link that leads to its
            // document (ops#56)
            std::string index;
            auto imported = doc == from->getDocument() ? importedName(element, shape.Tag, &index)
                                                       : std::string();
            if (!imported.empty()) {
                obj = importedSource(from, tag, imported, original, index);
            }
            else {
                obj = doc->getObjectByID(std::abs(tag));
            }
        }
        if (!recursive) {
            ret.emplace_back(obj, original);
            ret.back().tag = tag;
            return ret;
        }
        // No progress: the same element of the same object again, e.g. through a shape whose tag
        // isn't its object's ID. A V2 name keeps its name across objects (ops#27).
        if (!obj || (obj == feature && original == element)) {
            break;
        }
        if (element_type) {
            for (auto& hist : ret.back().intermediates) {
                if (shape.elementType(hist) != element_type) {
                    return ret;
                }
            }
        }
        feature = obj;
        shape = Feature::getTopoShape(feature, ShapeOption::ResolveLink | ShapeOption::Transform);
        element = original;
        if (element_type && shape.elementType(original) != element_type) {
            break;
        }
    } while (feature);
    return ret;
}

QVector<Data::MappedElement> Feature::getElementFromSource(
    App::DocumentObject* obj,
    const char* subname,
    App::DocumentObject* src,
    const char* srcSub,
    bool single
)
{
    QVector<Data::MappedElement> res;
    if (!obj || !src) {
        return res;
    }
    auto shape = getTopoShape(obj, ShapeOption::ResolveLink, subname, nullptr, nullptr);
    App::DocumentObject* owner = nullptr;
    auto srcShape
        = getTopoShape(src, ShapeOption::ResolveLink | ShapeOption::Transform, srcSub, nullptr, &owner);
    int tagChanges;
    Data::MappedElement element;
    Data::IndexedName checkingSubname;
    std::string sub = Data::noElementName(subname);
    auto checkHistory = [&](const Data::MappedName& name, size_t, long, long tag) {
        if (std::abs(tag) == owner->getID()) {
            if (!tagChanges) {
                tagChanges = 1;
            }
        }
        else if (tagChanges && ++tagChanges > 3) {
            // Once we found the tag, trace no more than 2 addition tag changes
            // to limited the search depth.
            return true;
        }
        if (name == element.name) {
            App::ElementNamePair objElement;
            std::size_t len = sub.size();
            checkingSubname.appendToStringBuffer(sub);
            GeoFeature::resolveElement(obj, sub.c_str(), objElement);
            sub.resize(len);
            if (objElement.oldName.size()) {
                res.push_back(
                    Data::MappedElement(
                        Data::MappedName(objElement.newName),
                        Data::IndexedName(objElement.oldName.c_str())
                    )
                );
                return true;
            }
        }
        return false;
    };

    // obtain both the old and new style element name
    App::ElementNamePair objElement;
    GeoFeature::resolveElement(src, srcSub, objElement, false);

    element.index = Data::IndexedName(objElement.oldName.c_str());
    if (!objElement.newName.empty()) {
        // Strip prefix and indexed based name at the tail of the new style element name
        auto mappedName = Data::newElementName(objElement.newName.c_str());
        auto mapped = Data::isMappedElement(mappedName.c_str());
        if (mapped) {
            element.name = Data::MappedName(mapped);
        }
    }

    // Translate the element name for datum
    if (objElement.oldName == "Plane") {
        objElement.oldName = "Face1";
    }
    else if (objElement.oldName == "Line") {
        objElement.oldName = "Edge1";
    }
    else if (objElement.oldName == "Point") {
        objElement.oldName = "Vertex1";
    }

    // Use the old style name to obtain the shape type
    auto type = TopoShape::shapeType(Data::findElementName(objElement.oldName.c_str()));
    // If the given shape has the same number of sub shapes as the source (e.g.
    // a compound operation), then take a shortcut and assume the element index
    // remains the same. But we still need to trace the shape history to
    // confirm.
    if (type != TopAbs_SHAPE && element.name
        && shape.countSubShapes(type) == srcShape.countSubShapes(type)) {
        tagChanges = 0;
        checkingSubname = element.index;
        auto mapped = shape.getMappedName(element.index);
        shape.traceElement(mapped, checkHistory);
        if (res.size()) {
            return res;
        }
    }

    // Try geometry search first
    auto subShape = srcShape.getSubShape(objElement.oldName.c_str());
    std::vector<std::string> names;
    shape.findSubShapesWithSharedVertex(subShape, &names);
    if (names.size()) {
        for (auto& name : names) {
            Data::MappedElement e;
            e.index = Data::IndexedName(name.c_str());
            e.name = shape.getMappedName(e.index, true);
            res.append(e);
            if (single) {
                break;
            }
        }
        return res;
    }

    if (!element.name || type == TopAbs_SHAPE) {
        return res;
    }

    // No shortcut, need to search every element of the same type. This may
    // result in multiple matches, e.g. a compound of array of the same
    // instance.
    const char* shapetype = TopoShape::shapeName(type).c_str();
    for (int i = 0, count = shape.countSubShapes(type); i < count; ++i) {
        checkingSubname = Data::IndexedName::fromConst(shapetype, i + 1);
        auto mapped = shape.getMappedName(checkingSubname);
        tagChanges = 0;
        shape.traceElement(mapped, checkHistory);
        if (single && res.size()) {
            break;
        }
    }
    return res;
}

QVector<Data::MappedElement> Feature::getRelatedElements(
    App::DocumentObject* obj,
    const char* name,
    HistoryTraceType sameType,
    bool withCache
)
{
    auto owner = obj;
    auto shape
        = getTopoShape(obj, ShapeOption::ResolveLink | ShapeOption::Transform, nullptr, nullptr, &owner);
    QVector<Data::MappedElement> ret;
    Data::MappedElement mapped = shape.getElementName(name);
    if (!mapped.name) {
        return ret;
    }
    if (withCache && shape.getRelatedElementsCached(mapped.name, sameType, ret)) {
        return ret;
    }

    char element_type = shape.elementType(mapped.name);
    TopAbs_ShapeEnum type = TopoShape::shapeType(element_type, true);
    if (type == TopAbs_SHAPE) {
        return ret;
    }

    auto source = getElementSource(
        owner,
        shape,
        mapped.name,
        sameType == HistoryTraceType::followTypeChange ? element_type : 0
    );
    for (auto& src : source) {
        auto srcIndex = shape.getIndexedName(src.second);
        if (srcIndex) {
            ret.push_back(Data::MappedElement(src.second, srcIndex));
            shape.cacheRelatedElements(mapped.name, sameType, ret);
            return ret;
        }
    }

    std::map<int, QVector<Data::MappedElement>> retMap;

    const char* shapetype = TopoShape::shapeName(type).c_str();
    std::ostringstream ss;
    for (size_t i = 1; i <= shape.countSubShapes(type); ++i) {
        Data::MappedElement related;
        related.index = Data::IndexedName::fromConst(shapetype, i);
        related.name = shape.getMappedName(related.index);
        if (!related.name) {
            continue;
        }
        auto src = getElementSource(
            owner,
            shape,
            related.name,
            sameType == HistoryTraceType::followTypeChange ? element_type : 0
        );
        int idx = (int)source.size() - 1;
        for (auto rit = src.rbegin(); idx >= 0 && rit != src.rend(); ++rit, --idx) {
            // TODO: shall we ignore source tag when comparing? It could cause
            // matching unrelated element, but it does help dealing with feature
            // recording in PartDesign::Body.
            if (rit->second != source[idx].second) {
                ++idx;
                break;
            }
        }
        if (idx < (int)source.size()) {
            retMap[idx].push_back(related);
        }
    }
    if (retMap.size()) {
        ret = retMap.begin()->second;
    }
    shape.cacheRelatedElements(mapped.name, sameType, ret);
    return ret;
}

TopoDS_Shape Feature::getShape(
    const App::DocumentObject* obj,
    ShapeOptions options,
    const char* subname,
    Base::Matrix4D* pmat,
    App::DocumentObject** powner
)
{
    return getTopoShape(obj, options | ShapeOption::NoElementMap, subname, pmat, powner).getShape();
}

App::Material Feature::getMaterialAppearance() const
{
    return ShapeMaterial.getValue().getMaterialAppearance();
}

void Feature::setMaterialAppearance(const App::Material& material)
{
    try {
        ShapeMaterial.setValue(material);
    }
    catch (const Base::Exception& e) {
        e.reportException();
    }
}

// Toponaming project March 2024:  This method should be going away when we get to the python layer.
void Feature::clearShapeCache()
{
    //    _ShapeCache.cache.clear();
}

/*
(const App::DocumentObject* obj,
                               const char* subname,
                               bool needSubElement,
                               Base::Matrix4D* pmat,
                               App::DocumentObject** powner,
                               bool resolveLink,
                               bool noElementMap,
                               const std::set<std::string> hiddens,
                               const App::DocumentObject* lastLink)
*/
namespace
{
// FreeCAD-CH (ops#1479): the unplaced edge of an App::Line, or face of an App::Plane, kept per base
// direction. One shape for every line made the first line read in a session decide all the others:
// a Part::DatumLine (Z) read first gave every origin X and Y axis a Z edge, and an origin axis read
// first gave every datum line an X edge. Same direction, same shape, as before.
const TopoDS_Shape& datumElementShape(const Base::Vector3d& dir, bool plane)
{
    static std::map<std::tuple<bool, double, double, double>, TopoDS_Shape> shapes;
    TopoDS_Shape& shape = shapes[std::make_tuple(plane, dir.x, dir.y, dir.z)];
    if (shape.IsNull()) {
        if (plane) {
            BRepBuilderAPI_MakeFace builder(gp_Pln(gp_Pnt(0, 0, 0), Base::convertTo<gp_Dir>(dir)));
            shape = builder.Shape();
        }
        else {
            BRepBuilderAPI_MakeEdge builder(gp_Lin(gp_Pnt(0, 0, 0), Base::convertTo<gp_Dir>(dir)));
            shape = builder.Shape();
        }
        shape.Infinite(Standard_True);
    }
    return shape;
}
}  // namespace

static TopoShape _getTopoShape(
    const App::DocumentObject* obj,
    ShapeOptions options,
    const char* subname,
    Base::Matrix4D* pmat,
    App::DocumentObject** powner,
    const std::set<std::string> hiddens,
    const App::DocumentObject* lastLink
)

{
    if (!obj) {
        return {};
    }

    TopoShape shape = Feature::makeTopoShape(obj);

    PyObject* pyobj = nullptr;
    Base::Matrix4D mat;
    if (powner) {
        *powner = nullptr;
    }

    std::string _subname;
    auto subelement = Data::findElementName(subname);
    if (!options.testFlag(ShapeOption::NeedSubElement) && subname) {
        // strip out element name if not needed
        if (subelement && *subelement) {
            _subname = std::string(subname, subelement);
            subname = _subname.c_str();
        }
    }

    auto canCache = [&](const App::DocumentObject* o) {
        return !lastLink || (hiddens.empty() && !App::GeoFeatureGroupExtension::isNonGeoGroup(o));
    };

    // The postfix of a retag of a shape made in \a from's document for \a to: across documents,
    // the external one, which gives every name a boundary section (ops#56)
    auto boundary = [](const App::DocumentObject* from, const App::DocumentObject* to) {
        return from && to && from->getDocument() != to->getDocument() ? Data::POSTFIX_EXTERNAL_TAG
                                                                       : nullptr;
    };

    if (canCache(obj) && PropertyShapeCache::getShape(obj, shape, subname)) {
        if (options.testFlag(ShapeOption::NoElementMap)) {
            shape.resetElementMap();
            shape.Tag = 0;
            if (shape.Hasher) {
                shape.Hasher = nullptr;
            }
        }
    }

    App::DocumentObject* linked = nullptr;
    App::DocumentObject* owner = nullptr;
    Base::Matrix4D linkMat;
    App::StringHasherRef hasher;
    long tag;
    {
        Base::PyGILStateLocker lock;
        owner = obj->getSubObject(subname, shape.isNull() ? &pyobj : nullptr, &mat, false);
        if (!owner) {
            return shape;
        }
        tag = owner->getID();
        hasher = owner->getDocument()->getStringHasher();
        linked = owner->getLinkedObject(true, &linkMat, false);
        if (pmat) {
            if (options.testFlag(ShapeOption::ResolveLink) && obj != owner) {
                *pmat = mat * linkMat;
            }
            else {
                *pmat = mat;
            }
        }
        if (!linked) {
            linked = owner;
        }
        if (powner) {
            *powner = options.testFlag(ShapeOption::ResolveLink) ? linked : owner;
        }

        if (!shape.isNull()) {
            return shape;
        }

        if (pyobj && PyObject_TypeCheck(pyobj, &TopoShapePy::Type)) {
            shape = *static_cast<TopoShapePy*>(pyobj)->getTopoShapePtr();
            if (!shape.isNull()) {
                if (canCache(obj)) {
                    if (obj->getDocument() != linked->getDocument()
                        || mat.hasScale() != Base::ScaleType::NoScaling
                        || (linked != owner && linkMat.hasScale() != Base::ScaleType::NoScaling)) {
                        PropertyShapeCache::setShape(obj, shape, subname);
                    }
                }
                if (options.testFlag(ShapeOption::NoElementMap)) {
                    shape.resetElementMap();
                    shape.Tag = 0;
                    if (shape.Hasher) {
                        shape.Hasher = nullptr;
                    }
                }
                Py_DECREF(pyobj);
                return shape;
            }
        }
        else {
            if (linked->isDerivedFrom<App::Line>()) {
                const auto line = static_cast<App::Line*>(linked);
                shape = TopoShape(tag,
                                  hasher,
                                  datumElementShape(line->getBaseDirection(), false),
                                  obj->getSelectedHistoryAlgorithm());
            }
            else if (linked->isDerivedFrom<App::Plane>()) {
                const auto plane = static_cast<App::Plane*>(linked);
                shape = TopoShape(tag,
                                  hasher,
                                  datumElementShape(plane->getBaseDirection(), true),
                                  obj->getSelectedHistoryAlgorithm());
            }
            else if (linked->isDerivedFrom<App::Point>()) {
                static TopoDS_Shape _shape;
                if (_shape.IsNull()) {
                    BRepBuilderAPI_MakeVertex builder(gp_Pnt(0, 0, 0));
                    _shape = builder.Shape();
                }
                shape = TopoShape(tag, hasher, _shape, obj->getSelectedHistoryAlgorithm());
            }
            else if (linked->isDerivedFrom<App::Placement>()) {
                auto element = Data::findElementName(subname);
                if (element) {
                    if (boost::iequals("x", element) || boost::iequals("x-axis", element)
                        || boost::iequals("y", element) || boost::iequals("y-axis", element)
                        || boost::iequals("z", element) || boost::iequals("z-axis", element)) {
                        static TopoDS_Shape _shape;
                        if (_shape.IsNull()) {
                            BRepBuilderAPI_MakeEdge builder(gp_Lin(gp_Pnt(0, 0, 0), gp_Dir(0, 0, 1)));
                            _shape = builder.Shape();
                            _shape.Infinite(Standard_True);
                        }
                        shape = TopoShape(tag, hasher, _shape, obj->getSelectedHistoryAlgorithm());
                    }
                    else if (boost::iequals("o", element) || boost::iequals("origin", element)) {
                        static TopoDS_Shape _shape;
                        if (_shape.IsNull()) {
                            BRepBuilderAPI_MakeVertex builder(gp_Pnt(0, 0, 0));
                            _shape = builder.Shape();
                            _shape.Infinite(Standard_True);
                        }
                        shape = TopoShape(tag, hasher, _shape, obj->getSelectedHistoryAlgorithm());
                    }
                }
                if (shape.isNull()) {
                    static TopoDS_Shape _shape;
                    if (_shape.IsNull()) {
                        BRepBuilderAPI_MakeFace builder(gp_Pln(gp_Pnt(0, 0, 0), gp_Dir(0, 0, 1)));
                        _shape = builder.Shape();
                        _shape.Infinite(Standard_True);
                    }
                    shape = TopoShape(tag, hasher, _shape, obj->getSelectedHistoryAlgorithm());
                }
            }

            if (!shape.isNull()) {
                shape.transformShape(mat * linkMat, false, true);
                return shape;
            }
        }

        Py_XDECREF(pyobj);
    }

    // nothing can be done if there is sub-element references
    if (options.testFlag(ShapeOption::NeedSubElement) && subelement && *subelement) {
        return shape;
    }

    if (obj != owner) {
        if (canCache(owner) && PropertyShapeCache::getShape(owner, shape)) {
            bool scaled = shape.transformShape(mat, false, true);
            if (owner->getDocument() != obj->getDocument()) {
                shape.reTagElementMap(
                    obj->getID(),
                    obj->getDocument()->getStringHasher(),
                    Data::POSTFIX_EXTERNAL_TAG
                );
                PropertyShapeCache::setShape(obj, shape, subname);
            }
            else if (scaled || (linked != owner && linkMat.hasScale() != Base::ScaleType::NoScaling)) {
                PropertyShapeCache::setShape(obj, shape, subname);
            }
        }
        if (!shape.isNull()) {
            if (options.testFlag(ShapeOption::NoElementMap)) {
                shape.resetElementMap();
                shape.Tag = 0;
                if (shape.Hasher) {
                    shape.Hasher = nullptr;
                }
            }
            return shape;
        }
    }

    bool cacheable = true;

    auto link = owner->getExtensionByType<App::LinkBaseExtension>(true);
    if (owner != linked
        && (!link || (!link->_ChildCache.getSize() && link->getSubElements().size() <= 1))) {
        // if there is a linked object, and there is no child cache (which is used
        // for special handling of plain group), obtain shape from the linked object
        shape = Feature::getTopoShape(linked, ShapeOption::NoFlag);
        if (shape.isNull()) {
            return shape;
        }
        if (owner == obj) {
            shape.transformShape(mat * linkMat, false, true);
        }
        else {
            shape.transformShape(linkMat, false, true);
        }
        if (shape.getHistoryAlgorithm() == App::HistoryAlgorithm::V2) {
            // Keyed by the link within one document too, as a link's shape is (ops#523)
            const App::DocumentObject* copier = owner;
            const std::string postfix = App::LinkBaseExtension::copyPostfix(copier, linked, nullptr);
            shape.reTagElementMap(
                copier->getID(),
                copier->getDocument()->getStringHasher(),
                postfix.c_str()
            );
        }
        else {
            shape.reTagElementMap(tag, hasher, boundary(linked, owner));
        }
    }
    else {
        // Construct a compound of sub objects
        std::vector<TopoShape> shapes;

        // Acceleration for link array. Unlike non-array link, a link array does
        // not return the linked object when calling getLinkedObject().
        // Therefore, it should be handled here.
        TopoShape baseShape = Feature::makeTopoShape(obj);
        Base::Matrix4D baseMat;
        std::string op;
        // V2 keys an array's elements by the array and their numbers whether it shows them as
        // objects or not, so toggling ShowElement renames nothing (ops#523)
        bool keyedByArray = false;
        if (link && link->getElementCountValue()) {
            linked = link->getTrueLinkedObject(false, &baseMat);
            if (linked && linked != owner) {
                baseShape = Feature::getTopoShape(linked, ShapeOption::NoFlag);
                keyedByArray = !link->getShowElementValue()
                    || baseShape.getHistoryAlgorithm() == App::HistoryAlgorithm::V2;
                if (keyedByArray) {
                    baseShape.reTagElementMap(
                        owner->getID(),
                        owner->getDocument()->getStringHasher(),
                        boundary(linked, owner)
                    );
                }
            }
        }
        for (auto& sub : owner->getSubObjects()) {
            if (sub.empty()) {
                continue;
            }
            int visible;
            std::string childName;
            App::DocumentObject* parent = nullptr;
            Base::Matrix4D mat = baseMat;
            App::DocumentObject* subObj = nullptr;
            if (sub.find('.') == std::string::npos) {
                visible = 1;
            }
            else {
                subObj = owner->resolve(sub.c_str(), &parent, &childName, nullptr, nullptr, &mat, false);
                if (!parent || !subObj) {
                    continue;
                }
                if (lastLink && App::GeoFeatureGroupExtension::isNonGeoGroup(parent)) {
                    visible = lastLink->isElementVisible(childName.c_str());
                }
                else {
                    visible = parent->isElementVisible(childName.c_str());
                }
            }
            if (visible == 0) {
                continue;
            }

            std::set<std::string> nextHiddens = hiddens;
            const App::DocumentObject* nextLink = lastLink;
            // Todo: This might belong.
            // Toponaming project March 2024:  This appears to be a non toponaming feature:
            //            if (!checkLinkVisibility(nextHiddens, true, nextLink, owner, sub.c_str())) {
            //                cacheable = false;
            //                continue;
            //            }

            TopoShape shape;

            bool doGetShape = (!subObj || baseShape.isNull());
            if (!doGetShape) {
                auto type = mat.hasScale();
                if (type != Base::ScaleType::NoScaling && type != Base::ScaleType::Uniform) {
                    doGetShape = true;
                }
            }
            if (doGetShape) {
                shape = _getTopoShape(
                    owner,
                    ShapeOption::NeedSubElement,
                    sub.c_str(),
                    nullptr,
                    &subObj,
                    nextHiddens,
                    nextLink
                );

                if (shape.isNull()) {
                    continue;
                }
                if (visible < 0 && subObj && !subObj->Visibility.getValue()) {
                    continue;
                }
            }
            else {
                if (keyedByArray) {
                    shape = baseShape.makeElementTransform(
                        mat,
                        (Data::POSTFIX_INDEX + childName).c_str()
                    );
                    // V2 drops the op's postfix: the element's number goes in a link copy
                    // section, `CPY;L<n>` with the array's ID (none in V1)
                    shape.appendElementSection(owner->getID(), OpCodes::Copy, "L" + childName);
                }
                else {
                    shape = baseShape.makeElementTransform(mat);
                    shape.reTagElementMap(
                        subObj->getID(),
                        subObj->getDocument()->getStringHasher(),
                        boundary(linked, subObj)
                    );
                }
            }
            shapes.push_back(shape);
        }

        if (shapes.empty()) {
            return shape;
        }
        shape.Tag = tag;
        shape.Hasher = hasher;
        shape.setHistoryAlgorithm(obj->getSelectedHistoryAlgorithm());
        shape.makeElementCompound(shapes);
    }

    if (cacheable && canCache(owner)) {
        PropertyShapeCache::setShape(owner, shape);
    }

    if (owner != obj) {
        bool scaled = shape.transformShape(mat, false, true);
        if (owner->getDocument() != obj->getDocument()) {
            shape.reTagElementMap(
                obj->getID(),
                obj->getDocument()->getStringHasher(),
                Data::POSTFIX_EXTERNAL_TAG
            );
            scaled = true;  // force cache
        }
        if (canCache(obj) && scaled) {
            PropertyShapeCache::setShape(obj, shape, subname);
        }
    }
    if (options.testFlag(ShapeOption::NoElementMap)) {
        shape.resetElementMap();
        shape.Tag = 0;
        if (shape.Hasher) {
            shape.Hasher = nullptr;
        }
    }
    return shape;
}


TopoShape Feature::getTopoShape(
    const App::DocumentObject* obj,
    ShapeOptions options,
    const char* subname,
    Base::Matrix4D* pmat,
    App::DocumentObject** powner
)
{
    if (!obj || !obj->getNameInDocument()) {
        return {};
    }

    const App::DocumentObject* lastLink = 0;
    std::set<std::string> hiddens;
    // Toponaming project March 2024:  This appears to be a non toponaming feature:
    // Todo is this a cause behind #13886 ?
    //    if (!checkLinkVisibility(hiddens, false, lastLink, obj, subname)) {
    //        return TopoShape();
    //    }

    // NOTE! _getTopoShape() always return shape without top level
    // transformation for easy shape caching, i.e.  with `transform` set
    // to false. So we manually apply the top level transform if asked.

    if (options.testFlag(ShapeOption::NeedSubElement) && (!pmat || *pmat == Base::Matrix4D())
        && obj->isDerivedFrom<Part::Feature>()
        && !obj->hasExtension(App::LinkBaseExtension::getExtensionClassTypeId())) {
        // Some OCC shape making is very sensitive to shape transformation. So
        // check here if a direct sub shape is required, and bypass all extra
        // processing here.
        if (subname && *subname && Data::findElementName(subname) == subname) {
            TopoShape ts = static_cast<const Part::Feature*>(obj)->Shape.getShape();
            if (!options.testFlag(ShapeOption::Transform)) {
                ts.setShape(ts.getShape().Located(TopLoc_Location()), false);
            }
            if (options.testFlag(ShapeOption::NoElementMap)) {
                ts = ts.getSubShape(subname, true);
            }
            else {
                ts = ts.getSubTopoShape(subname, true);
            }
            if (!ts.isNull()) {
                if (powner) {
                    *powner = const_cast<App::DocumentObject*>(obj);
                }
                if (pmat && options.testFlag(ShapeOption::Transform)) {
                    *pmat = static_cast<const Part::Feature*>(obj)->Placement.getValue().toMatrix();
                }
                return ts;
            }
        }
    }

    Base::Matrix4D mat;
    auto shape = _getTopoShape(obj, options, subname, &mat, powner, hiddens, lastLink);
    if (options.testFlag(ShapeOption::NeedSubElement)
        && !options.testFlag(ShapeOption::DontSimplifyCompound)
        && shape.shapeType(true) == TopAbs_COMPOUND) {
        shape = simplifyCompound(shape);
    }

    Base::Matrix4D topMat;
    if (pmat) {
        topMat = *pmat;
    }
    if (options.testFlag(ShapeOption::Transform)) {
        obj->getSubObject(nullptr, nullptr, &topMat);
    }
    if ((pmat || options.testFlag(ShapeOption::Transform)) && !shape.isNull()) {

        shape.transformShape(topMat, false, true);
    }
    if (pmat) {
        *pmat = topMat * mat;
    }

    return shape;
}
TopoShape Feature::simplifyCompound(TopoShape compoundShape)
{
    std::initializer_list<TopAbs_ShapeEnum> simplificationOrder = {
        TopAbs_SOLID,
        TopAbs_COMPSOLID,
        TopAbs_FACE,
        TopAbs_SHELL,
        TopAbs_EDGE,
        TopAbs_WIRE,
        TopAbs_VERTEX
    };

    auto foundSimplification = std::ranges::find_if(simplificationOrder, [&](TopAbs_ShapeEnum topType) {
        return compoundShape.countSubShapes(topType) == 1;
    });
    if (foundSimplification != simplificationOrder.end()) {
        return compoundShape.getSubTopoShape(*foundSimplification, 1);
    }
    return compoundShape;
}

App::DocumentObject* Feature::getShapeOwner(const App::DocumentObject* obj, const char* subname)
{
    if (!obj) {
        return nullptr;
    }
    auto owner = obj->getSubObject(subname);
    if (owner) {
        auto linked = owner->getLinkedObject(true);
        if (linked) {
            owner = linked;
        }
    }
    return owner;
}

struct Feature::ElementCache
{
    TopoShape shape;
    mutable std::vector<std::string> names;
    mutable bool searched;
};

void Feature::registerElementCache(const std::string& prefix, PropertyPartShape* prop)
{
    if (prop) {
        _elementCachePrefixMap.emplace_back(prefix, prop);
        return;
    }
    for (auto it = _elementCachePrefixMap.begin(); it != _elementCachePrefixMap.end();) {
        if (it->first == prefix) {
            _elementCachePrefixMap.erase(it);
            break;
        }
    }
}

void Feature::onBeforeChange(const App::Property* prop)
{
    PropertyPartShape* propShape = nullptr;
    const std::string* prefix = nullptr;
    if (prop == &Shape) {
        propShape = &Shape;
    }
    else {
        for (const auto& v : _elementCachePrefixMap) {
            if (prop == v.second) {
                prefix = &v.first;
                propShape = v.second;
            }
        }
    }
    if (propShape) {
        if (_elementCachePrefixMap.empty()) {
            _elementCache.clear();
        }
        else {
            for (auto it = _elementCache.begin(); it != _elementCache.end();) {
                bool remove;
                if (prefix) {
                    remove = boost::starts_with(it->first, *prefix);
                }
                else {
                    remove = true;
                    for (const auto& v : _elementCache) {
                        if (boost::starts_with(it->first, v.first)) {
                            remove = false;
                            break;
                        }
                    }
                }
                if (remove) {
                    it = _elementCache.erase(it);
                }
                else {
                    ++it;
                }
            }
        }
        // The cache feeds only the geometric search, which a reference solver document doesn't
        // run (ops#7).
        if (getDocument() && !getDocument()->testStatus(App::Document::Restoring)
            && !getDocument()->isPerformingTransaction() && !getDocument()->isReferenceSolverOn()) {
            std::vector<App::DocumentObject*> objs;
            std::vector<std::string> subs;
            for (auto prop : App::PropertyLinkBase::getElementReferences(this)) {
                if (!prop->getContainer()) {
                    continue;
                }
                objs.clear();
                subs.clear();
                prop->getLinks(objs, true, &subs, false);
                for (auto& sub : subs) {
                    auto element = Data::findElementName(sub.c_str());
                    if (!element || !element[0] || Data::hasMissingElement(element)) {
                        continue;
                    }
                    if (prefix) {
                        if (!boost::starts_with(element, *prefix)) {
                            continue;
                        }
                    }
                    else {
                        bool found = false;
                        for (const auto& v : _elementCachePrefixMap) {
                            if (boost::starts_with(element, v.first)) {
                                found = true;
                                break;
                            }
                        }
                        if (found) {
                            continue;
                        }
                    }
                    auto res = _elementCache.insert(
                        std::make_pair(std::string(element), ElementCache())
                    );
                    if (res.second) {
                        res.first->second.searched = false;
                        res.first->second.shape = propShape->getShape().getSubTopoShape(
                            element + (prefix ? prefix->size() : 0),
                            true
                        );
                    }
                }
            }
        }
    }
    GeoFeature::onBeforeChange(prop);
}

void Feature::onChanged(const App::Property* prop)
{
    // if the placement has changed apply the change to the point data as well
    if (prop == &this->Placement) {
        TopoShape shape = this->Shape.getShape();
        auto oldTransform = shape.getTransform();
        auto newTransform = this->Placement.getValue().toMatrix();
        shape.setTransform(newTransform);
        Base::ObjectStatusLocker<App::Property::Status, App::Property> guard(
            App::Property::NoRecompute,
            &this->Shape
        );
        auto attachment = getExtensionByType<AttachExtension>(true);
        const bool attached = attachment
            && attachment->MapMode.getValue() != Attacher::mmDeactivated;
        if (oldTransform != newTransform && !shape.isNull() && shape.getElementMapSize() == 0
            && (this->isRecomputing() || attached)) {
            // FreeCAD-CH ops#910, ops#930: moved at its own recompute, or by its attachment, a
            // shape without names stays without them. It is an import's, whose map the export
            // left out, or an attached datum's (set in its constructor, before the document can
            // name it: one element, so its index names it). Named by a match here
            // (PropertyPartShape::namesByMatch(), provisional MLN names under the copy's ID), the
            // references into it take those names, and the result its own recompute sets has
            // none of them. At its own recompute, before its new shape is set (a PartDesign
            // feature takes its sketch's Placement, a Placement a file doesn't give back bit for
            // bit): "Face10 moved and Face10 sits where it was" (ops#910). By its attachment at
            // another object's recompute (a sketch on a face re-attached while its support
            // recomputes): a sweep's spine took the MLN name and the sketch read it as a
            // geometry index, "Invalid shape name edge1" (ops#930). Unnamed, the elements keep
            // their index and fingerprint until the object's own recompute names them, as a
            // copy whose Placement stays does. Another move (a Placement expression or a script,
            // outside the object's recompute) still names by a match: a copy-on-change copy's
            // primitive placed by an expression takes the names of the value it replaces, which
            // its link's retarget reads (variant_retarget.py, VariantBoltHolesFillet).
            this->Shape.aboutToSetValue();
            this->Shape._Shape.setTransform(newTransform);
            this->Shape.hasSetValue();
        }
        else if (oldTransform != newTransform) {
            this->Shape.setValue(shape);
        }
    }
    // if the point data has changed check and adjust the transformation as well
    else if (prop == &this->Shape) {
        if (this->isRecomputing()) {
            this->Shape._Shape.setTransform(this->Placement.getValue().toMatrix());
        }
        else {
            Base::Placement p;
            // shape must not be null to override the placement
            if (!this->Shape.getValue().IsNull()) {
                try {
                    p.fromMatrix(this->Shape.getShape().getTransform());
                    this->Placement.setValueIfChanged(p);
                }
                catch (const Base::ValueError&) {
                }
            }
        }
    }

    GeoFeature::onChanged(prop);
}

const std::vector<std::string>& Feature::searchElementCache(
    const std::string& element,
    Data::SearchOptions options,
    double tol,
    double atol
) const
{
    static std::vector<std::string> none;
    if (element.empty()) {
        return none;
    }
    auto it = _elementCache.find(element);
    if (it == _elementCache.end() || it->second.shape.isNull()) {
        return none;
    }
    if (!it->second.searched) {
        auto propShape = &Shape;
        const std::string* prefix = nullptr;
        for (const auto& v : _elementCachePrefixMap) {
            if (boost::starts_with(element, v.first)) {
                propShape = v.second;
                prefix = &v.first;
                break;
            }
        }
        propShape->getShape()
            .findSubShapesWithSharedVertex(it->second.shape, &it->second.names, options, tol, atol);
        if (!it->second.names.empty()) {
            it->second.searched = true;
        }
        if (prefix) {
            for (auto& name : it->second.names) {
                if (auto dot = strrchr(name.c_str(), '.')) {
                    name.insert(dot + 1 - name.c_str(), *prefix);
                }
                else {
                    name.insert(0, *prefix);
                }
            }
        }
    }
    return it->second.names;
}

bool Feature::elementCacheShapes(
    const std::string& oldElement,
    const std::string& newElement,
    TopoDS_Shape& old,
    TopoDS_Shape& now
) const
{
    auto it = _elementCache.find(oldElement);
    if (it == _elementCache.end() || it->second.shape.isNull() || newElement.empty()) {
        return false;
    }
    auto propShape = &Shape;
    std::size_t skip = 0;
    for (const auto& v : _elementCachePrefixMap) {
        if (boost::starts_with(newElement, v.first)) {
            propShape = v.second;
            skip = v.first.size();
            break;
        }
    }
    old = it->second.shape.getShape();
    try {
        now = propShape->getShape().getSubShape(newElement.c_str() + skip, true);
    }
    catch (const Base::Exception&) {
        return false;
    }
    return !old.IsNull() && !now.IsNull() && old.ShapeType() == now.ShapeType();
}

bool Feature::elementCacheSizes(
    const std::string& oldElement,
    const std::string& newElement,
    double& before,
    double& after
) const
{
    TopoDS_Shape old;
    TopoDS_Shape now;
    if (!elementCacheShapes(oldElement, newElement, old, now)) {
        return false;
    }
    auto sizeOf = [](const TopoDS_Shape& shape) {
        GProp_GProps props;
        if (shape.ShapeType() == TopAbs_EDGE) {
            BRepGProp::LinearProperties(shape, props);
        }
        else {
            BRepGProp::SurfaceProperties(shape, props);
        }
        return props.Mass();
    };
    if (old.ShapeType() != TopAbs_EDGE && old.ShapeType() != TopAbs_FACE) {
        return false;
    }
    before = sizeOf(old);
    after = sizeOf(now);
    return true;
}

bool Feature::elementCacheContains(const std::string& oldElement, const std::string& newElement) const
{
    double before = 0.0;
    double after = 0.0;
    if (!elementCacheSizes(oldElement, newElement, before, after) || before <= 0.0
        || after < before * (1.0 - 1e-6)) {
        return false;
    }
    auto it = _elementCache.find(oldElement);
    auto propShape = &Shape;
    std::size_t skip = 0;
    for (const auto& v : _elementCachePrefixMap) {
        if (boost::starts_with(newElement, v.first)) {
            propShape = v.second;
            skip = v.first.size();
            break;
        }
    }
    const TopoDS_Shape& old = it->second.shape.getShape();
    TopoDS_Shape now;
    try {
        now = propShape->getShape().getSubShape(newElement.c_str() + skip, true);
    }
    catch (const Base::Exception&) {
        return false;
    }
    if (now.IsNull()) {
        return false;
    }
    // The old element's sample points with its direction there (an edge's tangent, a face's
    // normal): an edge's at 9 parameters; a face's at the points of a 7 x 7 grid over its
    // parameter range that lie inside it, at least 3 (a thin or trimmed face that gives fewer
    // can't be told). Each must lie on the new element within tol, with the same direction
    // there (a face: the same normal; an edge: a parallel tangent), so a neighbour that only
    // touches the old element, or lies back to back with it, isn't taken for it.
    std::vector<std::pair<gp_Pnt, gp_Dir>> samples;
    try {
        const bool isEdge = old.ShapeType() == TopAbs_EDGE;
        if (isEdge) {
            BRepAdaptor_Curve curve(TopoDS::Edge(old));
            const double first = curve.FirstParameter();
            const double last = curve.LastParameter();
            for (int i = 0; i <= 8; ++i) {
                gp_Pnt point;
                gp_Vec tangent;
                curve.D1(first + (last - first) * i / 8.0, point, tangent);
                if (tangent.Magnitude() > gp::Resolution()) {
                    samples.emplace_back(point, gp_Dir(tangent));
                }
            }
        }
        else {
            const TopoDS_Face& face = TopoDS::Face(old);
            double u0 = 0.0;
            double u1 = 0.0;
            double v0 = 0.0;
            double v1 = 0.0;
            BRepTools::UVBounds(face, u0, u1, v0, v1);
            BRepGProp_Face props(face);
            const double faceTolerance = BRep_Tool::Tolerance(face);
            for (int i = 1; i <= 7; ++i) {
                for (int j = 1; j <= 7; ++j) {
                    const gp_Pnt2d uv(u0 + (u1 - u0) * i / 8.0, v0 + (v1 - v0) * j / 8.0);
                    BRepClass_FaceClassifier inside(face, uv, faceTolerance);
                    if (inside.State() != TopAbs_IN) {
                        continue;
                    }
                    gp_Pnt point;
                    gp_Vec normal;
                    props.Normal(uv.X(), uv.Y(), point, normal);
                    if (normal.Magnitude() > gp::Resolution()) {
                        samples.emplace_back(point, gp_Dir(normal));
                    }
                }
            }
            if (samples.size() < 3) {
                return false;
            }
        }
        if (samples.empty()) {
            return false;
        }
        Bnd_Box box;
        BRepBndLib::Add(propShape->getShape().getShape(), box);
        const double diagonal = box.IsVoid() ? 0.0 : std::sqrt(box.SquareExtent());
        const double tolerance = std::max(Precision::Confusion(), 1e-6 * diagonal);
        const double parallel = 1.0 - 1e-6;
        for (const auto& [point, direction] : samples) {
            BRepExtrema_DistShapeShape distance(BRepBuilderAPI_MakeVertex(point).Vertex(), now);
            if (!distance.IsDone() || distance.NbSolution() < 1 || distance.Value() > tolerance) {
                return false;
            }
            // The direction on the new element, where the point's nearest point is inside it
            // (on its boundary the direction isn't defined: the point test stands alone)
            if (isEdge && distance.SupportTypeShape2(1) == BRepExtrema_IsOnEdge) {
                double t = 0.0;
                distance.ParOnEdgeS2(1, t);
                BRepAdaptor_Curve curve(TopoDS::Edge(now));
                gp_Pnt at;
                gp_Vec tangent;
                curve.D1(t, at, tangent);
                if (tangent.Magnitude() > gp::Resolution()
                    && std::abs(gp_Dir(tangent).Dot(direction)) < parallel) {
                    return false;
                }
            }
            else if (!isEdge && distance.SupportTypeShape2(1) == BRepExtrema_IsInFace) {
                double u = 0.0;
                double v = 0.0;
                distance.ParOnFaceS2(1, u, v);
                BRepGProp_Face props(TopoDS::Face(now));
                gp_Pnt at;
                gp_Vec normal;
                props.Normal(u, v, at, normal);
                if (normal.Magnitude() > gp::Resolution()
                    && gp_Dir(normal).Dot(direction) < parallel) {
                    return false;
                }
            }
        }
        // A face, exactly (review of ops#1378 round 1, F1): the grid misses a strip lost near
        // the old face's border, so the part of the old face that lies on the new one must be
        // all of it, short by at most tol along its border. A failed boolean can't tell: false
        if (!isEdge) {
            FCBRepAlgoAPI_Common common(old, now);
            if (!common.IsDone() || common.Shape().IsNull()) {
                return false;
            }
            GProp_GProps overlap;
            GProp_GProps border;
            BRepGProp::SurfaceProperties(common.Shape(), overlap);
            BRepGProp::LinearProperties(old, border);
            if (overlap.Mass() < before - tolerance * border.Mass()) {
                return false;
            }
        }
    }
    catch (const Standard_Failure&) {
        return false;
    }
    return true;
}

bool Feature::elementCacheWithin(const std::string& oldElement, const std::string& newElement) const
{
    TopoDS_Shape old;
    TopoDS_Shape now;
    if (!elementCacheShapes(oldElement, newElement, old, now)) {
        return false;
    }
    Bnd_Box before;
    Bnd_Box after;
    try {
        BRepBndLib::AddOptimal(old, before, /*useTriangulation=*/false, /*useShapeTolerance=*/false);
        BRepBndLib::AddOptimal(now, after, /*useTriangulation=*/false, /*useShapeTolerance=*/false);
    }
    catch (const Standard_Failure&) {
        return false;
    }
    if (before.IsVoid() || after.IsVoid()) {
        return false;
    }
    // A split's piece lies inside the old element's box; a face that absorbed it reaches beyond.
    // The slack takes the optimal boxes' own spread
    const double slack = Precision::Confusion() + 1e-7 * std::sqrt(before.SquareExtent());
    before.Enlarge(slack);
    double x0, y0, z0, x1, y1, z1;
    double u0, v0, w0, u1, v1, w1;
    before.Get(x0, y0, z0, x1, y1, z1);
    after.Get(u0, v0, w0, u1, v1, w1);
    return u0 >= x0 && v0 >= y0 && w0 >= z0 && u1 <= x1 && v1 <= y1 && w1 <= z1;
}

namespace
{
// App::ElementCacheSizesFunction (ops#1334 B2)
bool elementCacheSizesOf(
    const App::GeoFeature* geo,
    const std::string& oldElement,
    const std::string& newElement,
    double& before,
    double& after
)
{
    const auto feature = dynamic_cast<const Part::Feature*>(geo);
    return feature && feature->elementCacheSizes(oldElement, newElement, before, after);
}

const bool elementCacheSizesRegistered
    = (App::setElementCacheSizesFunction(&elementCacheSizesOf), true);

// App::ElementCacheContainsFunction (ops#1378)
bool elementCacheContainsOf(
    const App::GeoFeature* geo,
    const std::string& oldElement,
    const std::string& newElement
)
{
    const auto feature = dynamic_cast<const Part::Feature*>(geo);
    return feature && feature->elementCacheContains(oldElement, newElement);
}

const bool elementCacheContainsRegistered
    = (App::setElementCacheContainsFunction(&elementCacheContainsOf), true);

// App::ElementCacheWithinFunction (ops#1334 B2's split exemption)
bool elementCacheWithinOf(
    const App::GeoFeature* geo,
    const std::string& oldElement,
    const std::string& newElement
)
{
    const auto feature = dynamic_cast<const Part::Feature*>(geo);
    return feature && feature->elementCacheWithin(oldElement, newElement);
}

const bool elementCacheWithinRegistered
    = (App::setElementCacheWithinFunction(&elementCacheWithinOf), true);
}  // namespace

TopLoc_Location Feature::getLocation() const
{
    Base::Placement pl = this->Placement.getValue();
    Base::Rotation rot(pl.getRotation());
    Base::Vector3d axis;
    double angle;
    rot.getValue(axis, angle);
    gp_Trsf trf;
    trf.SetRotation(gp_Ax1(gp_Pnt(), gp_Dir(axis.x, axis.y, axis.z)), angle);
    trf.SetTranslationPart(gp_Vec(pl.getPosition().x, pl.getPosition().y, pl.getPosition().z));
    return TopLoc_Location(trf);
}

Feature* Feature::create(const TopoShape& shape, const char* name, App::Document* document)
{
    if (!name || !name[0]) {
        name = "Shape";
    }
    if (!document) {
        document = App::GetApplication().getActiveDocument();
        if (!document) {
            document = App::GetApplication().newDocument();
        }
    }
    auto res = document->addObject<Part::Feature>(name);
    res->Shape.setValue(shape);
    res->purgeTouched();
    return res;
}

void Feature::onDocumentRestored()
{
    // expandShapeContents();
    App::GeoFeature::onDocumentRestored();
}

ShapeHistory Feature::buildHistory(
    BRepBuilderAPI_MakeShape& mkShape,
    TopAbs_ShapeEnum type,
    const TopoDS_Shape& newS,
    const TopoDS_Shape& oldS
)
{
    ShapeHistory history;
    history.type = type;

    TopTools_IndexedMapOfShape newM, oldM;
    TopExp::MapShapes(newS, type, newM);  // map containing all old objects of type "type"
    TopExp::MapShapes(oldS, type, oldM);  // map containing all new objects of type "type"

    // Look at all objects in the old shape and try to find the modified object in the new shape
    for (int i = 1; i <= oldM.Extent(); i++) {
        bool found = false;
        TopTools_ListIteratorOfListOfShape it;
        // Find all new objects that are a modification of the old object (e.g. a face was resized)
        for (it.Initialize(mkShape.Modified(oldM(i))); it.More(); it.Next()) {
            found = true;
            for (int j = 1; j <= newM.Extent();
                 j++) {  // one old object might create several new ones!
                if (newM(j).IsPartner(it.Value())) {
                    history.shapeMap[i - 1].push_back(j - 1);  // adjust indices to start at zero
                    break;
                }
            }
        }

        // Find all new objects that were generated from an old object (e.g. a face generated from
        // an edge)
        for (it.Initialize(mkShape.Generated(oldM(i))); it.More(); it.Next()) {
            found = true;
            for (int j = 1; j <= newM.Extent(); j++) {
                if (newM(j).IsPartner(it.Value())) {
                    history.shapeMap[i - 1].push_back(j - 1);
                    break;
                }
            }
        }

        if (!found) {
            // Find all old objects that don't exist any more (e.g. a face was completely cut away)
            if (mkShape.IsDeleted(oldM(i))) {
                history.shapeMap[i - 1] = std::vector<int>();
            }
            else {
                // Mop up the rest (will this ever be reached?)
                for (int j = 1; j <= newM.Extent(); j++) {
                    if (newM(j).IsPartner(oldM(i))) {
                        history.shapeMap[i - 1].push_back(j - 1);
                        break;
                    }
                }
            }
        }
    }

    return history;
}

ShapeHistory Feature::joinHistory(const ShapeHistory& oldH, const ShapeHistory& newH)
{
    ShapeHistory join;
    join.type = oldH.type;

    for (const auto& it : oldH.shapeMap) {
        int old_shape_index = it.first;
        if (it.second.empty()) {
            join.shapeMap[old_shape_index] = ShapeHistory::List();
        }
        for (const auto& jt : it.second) {
            const auto& kt = newH.shapeMap.find(jt);
            if (kt != newH.shapeMap.end()) {
                ShapeHistory::List& ary = join.shapeMap[old_shape_index];
                ary.insert(ary.end(), kt->second.begin(), kt->second.end());
            }
        }
    }

    return join;
}

/// returns the type name of the ViewProvider
const char* Feature::getViewProviderName() const
{
    return "PartGui::ViewProviderPart";
}

const App::PropertyComplexGeoData* Feature::getPropertyOfGeometry() const
{
    return &Shape;
}

bool Feature::isElementMappingDisabled(App::PropertyContainer* container)
{
    (void)container;
    return false;

    // TODO:  March 2024 consider if any of this RT branch logic makes sense:
    //    if (!container) {
    //        return false;
    //    }
    //    auto prop = propDisableMapping(container, /*forced*/ false);
    //    if (prop && prop->getValue()) {
    //        return true;
    //    }
    //    if (auto obj = freecad_cast<App::DocumentObject*>(container)) {
    //        if (auto doc = obj->getDocument()) {
    //            if (auto prop = propDisableMapping(doc, /*forced*/ false)) {
    //                return prop->getValue();
    //            }
    //        }
    //    }
    //    return false;
}

bool Feature::getCameraAlignmentDirection(
    Base::Vector3d& directionZ,
    Base::Vector3d& directionX,
    const char* subname
) const
{
    const auto topoShape = getTopoShape(
        this,
        ShapeOptions(ShapeOption::NeedSubElement | ShapeOption::ResolveLink | ShapeOption::Transform),
        subname
    );

    if (topoShape.isNull()) {
        return false;
    }

    // Face normal
    if (topoShape.isPlanar()) {
        try {
            const auto face = TopoDS::Face(topoShape.getShape());
            gp_Pnt point;
            gp_Vec vector;
            BRepGProp_Face(face).Normal(0, 0, point, vector);
            directionZ = Base::Vector3d(vector.X(), vector.Y(), vector.Z()).Normalize();

            // Try to find a second alignment direction
            // Use the longest straight edge for horizontal or vertical alignment
            std::optional<std::tuple<TopoDS_Shape, Standard_Real>> longestEdge;  // Tuple of (shape,
                                                                                 // length of edge)
            for (TopExp_Explorer Ex(face, TopAbs_EDGE); Ex.More(); Ex.Next()) {
                const auto edge = TopoDS::Edge(Ex.Current());
                const auto edgeTopoShape = TopoShape(edge);
                if (!edgeTopoShape.isLinearEdge()) {
                    continue;
                }

                GProp_GProps props;
                BRepGProp::LinearProperties(edge, props);
                const auto length = props.Mass();

                // Check if this edge is the longest
                if (!longestEdge.has_value() || length > get<1>(longestEdge.value())) {
                    longestEdge = std::tuple(edge, length);
                }
            }

            if (longestEdge.has_value()) {
                if (const std::unique_ptr<Geometry> geometry
                    = Geometry::fromShape(get<0>(longestEdge.value()), true)) {
                    if (const std::unique_ptr<GeomLine> geomLine(
                            static_cast<GeomCurve*>(geometry.get())->toLine()
                        );
                        geomLine) {
                        directionX = geomLine->getDir().Normalize();
                    }
                }
            }

            return true;
        }
        catch (Standard_TypeMismatch&) {
            // Shape is not a face, do nothing
        }
    }

    // Single non-planar face (average normal of a curved surface)
    const TopoDS_Shape shape = topoShape.getShape();
    if (shape.ShapeType() == TopAbs_FACE && !topoShape.isPlanar()) {
        const auto face = TopoDS::Face(shape);
        BRepGProp_Face faceProp(face);
        Standard_Real u1, u2, v1, v2;
        faceProp.Bounds(u1, u2, v1, v2);
        Standard_Real uMid = (u1 + u2) / 2.0, vMid = (v1 + v2) / 2.0;
        gp_Pnt p;
        gp_Vec n;
        faceProp.Normal(uMid, vMid, p, n);
        if (n.Magnitude() <= Precision::Confusion()) {
            // If center point is problematic (e.g. on seam), try corners of param bounds
            Standard_Real uTest[4] = {u1, u2, u1, u2};
            Standard_Real vTest[4] = {v1, v2, v2, v1};
            for (int i = 0; i < 4; ++i) {
                faceProp.Normal(uTest[i], vTest[i], p, n);
                if (n.Magnitude() > Precision::Confusion()) {
                    break;
                }
            }
            if (n.Magnitude() <= Precision::Confusion()) {
                return false;
            }
        }
        n.Normalize();
        directionZ = Base::Vector3d(n.X(), n.Y(), n.Z());
        // Use longest straight edge on this face (if any) for orientation reference
        std::optional<std::tuple<TopoDS_Shape, Standard_Real>> longestEdge;
        for (TopExp_Explorer Ex(face, TopAbs_EDGE); Ex.More(); Ex.Next()) {
            const auto edge = TopoDS::Edge(Ex.Current());
            const auto edgeTopoShape = TopoShape(edge);
            if (!edgeTopoShape.isLinearEdge()) {
                continue;
            }
            GProp_GProps props;
            BRepGProp::LinearProperties(edge, props);
            const auto length = props.Mass();
            if (!longestEdge.has_value() || length > std::get<1>(longestEdge.value())) {
                longestEdge = std::tuple<TopoDS_Shape, Standard_Real>(edge, length);
            }
        }
        if (!longestEdge.has_value()) {
            return true;
        }
        if (const std::unique_ptr<Geometry> geometry
            = Geometry::fromShape(std::get<0>(longestEdge.value()), true)) {
            if (const auto geomLine = static_cast<GeomCurve*>(geometry.get())->toLine()) {
                directionX = geomLine->getDir().Normalize();
            }
        }

        return true;
    }

    // Edge direction
    const size_t edgeCount = topoShape.countSubShapes(TopAbs_EDGE);
    if (edgeCount == 1 && topoShape.isLinearEdge()) {
        if (const std::unique_ptr<Geometry> geometry
            = Geometry::fromShape(topoShape.getSubShape(TopAbs_EDGE, 1), true)) {
            if (const auto geomLine = static_cast<GeomCurve*>(geometry.get())->toLine()) {
                directionZ = geomLine->getDir().Normalize();
                return true;
            }
        }
    }
    if (edgeCount >= 1) {
        if (gp_Pln plane; topoShape.findPlane(plane)) {
            directionZ = Base::convertTo<Base::Vector3d>(plane.Axis().Direction());
            return true;
        }
    }

    return GeoFeature::getCameraAlignmentDirection(directionZ, directionX, subname);
}

bool Feature::getCameraAlignmentDirection(
    Base::Vector3d& directionZ,
    const std::vector<std::string>& subnames
) const
{
    if (subnames.empty()) {
        Base::Vector3d unused;
        return getCameraAlignmentDirection(directionZ, unused, static_cast<const char*>(nullptr));
    }

    std::vector<std::string> faceSubnames;
    std::vector<TopoDS_Shape> edgeShapes;
    bool hasOther = false;

    for (const auto& sub : subnames) {
        const auto shape = getTopoShape(
            this,
            ShapeOptions(
                ShapeOption::NeedSubElement | ShapeOption::ResolveLink | ShapeOption::Transform
            ),
            sub.c_str()
        );
        if (shape.isNull()) {
            continue;
        }
        switch (shape.getShape().ShapeType()) {
            case TopAbs_FACE:
                faceSubnames.push_back(sub);
                break;
            case TopAbs_EDGE:
                edgeShapes.push_back(shape.getShape());
                break;
            default:
                hasOther = true;
                break;
        }
    }

    if (!faceSubnames.empty()) {
        return GeoFeature::getCameraAlignmentDirection(directionZ, faceSubnames);
    }

    if (!edgeShapes.empty() && !hasOther) {
        BRep_Builder builder;
        TopoDS_Compound compound;
        builder.MakeCompound(compound);
        for (const auto& edge : edgeShapes) {
            builder.Add(compound, edge);
        }
        gp_Pln plane;
        if (TopoShape(compound).findPlane(plane)) {
            directionZ = Base::convertTo<Base::Vector3d>(plane.Axis().Direction());
            return true;
        }
    }

    return GeoFeature::getCameraAlignmentDirection(directionZ, subnames);
}

void Feature::guessNewLink(std::string& replacementName, DocumentObject* base, const char* oldLink)
{
    for (auto& element : Part::Feature::getRelatedElements(base, oldLink)) {
        replacementName.clear();
        element.index.appendToStringBuffer(replacementName);
        FC_WARN("Feature guess element reference " << oldLink << " -> " << replacementName);
        return;
    }
    replacementName = oldLink;
}

TopoShape Feature::makeTopoShape(
    const App::DocumentObject* documentObject,
    const TopoDS_Shape& newShape,
    long tag,
    bool useHasher
)
{
    ZoneScoped;

    if (!documentObject || !documentObject->isAttachedToDocument()) {
        return App::getDefaultHistoryAlgorithm();
    }

    const App::HistoryAlgorithm& selectedVersion = documentObject->getSelectedHistoryAlgorithm();
    TopoShape newTopoShape {newShape};

    if (selectedVersion == App::HistoryAlgorithm::V1) {
        if (useHasher) {
            newTopoShape.Hasher = documentObject->getDocument()->getStringHasher();
        }

        newTopoShape.Tag = tag;
    }
    else if (selectedVersion == App::HistoryAlgorithm::V2) {
        newTopoShape.Tag = tag == 0 ? documentObject->getID() : tag;
    }

    newTopoShape.setHistoryAlgorithm(selectedVersion);

    return newTopoShape;
}

TopoShape Feature::makeTopoShape(bool useHasher) const
{
    return makeTopoShape(this, TopoDS_Shape(), 0, useHasher);
}

TopoShape Feature::makeTopoShape(long tag, bool useHasher) const
{
    return makeTopoShape(this, TopoDS_Shape(), tag, useHasher);
}

TopoShape Feature::makeTopoShape(const TopoDS_Shape& newShape, long tag, bool useHasher) const
{
    return makeTopoShape(this, newShape, tag, useHasher);
}

// ---------------------------------------------------------

PROPERTY_SOURCE(Part::FilletBase, Part::Feature)

FilletBase::FilletBase()
{
    ADD_PROPERTY(Base, (nullptr));
    ADD_PROPERTY(Edges, (0, 0, 0));
    ADD_PROPERTY_TYPE(EdgeLinks, (0), 0, (App::PropertyType)(App::Prop_ReadOnly | App::Prop_Hidden), 0);
    Edges.setSize(0);
}

short FilletBase::mustExecute() const
{
    if (Base.isTouched() || Edges.isTouched() || EdgeLinks.isTouched()) {
        return 1;
    }
    return 0;
}

App::DocumentObjectExecReturn* FilletBase::execute()
{
    App::DocumentObject* link = this->Base.getValue();
    if (!link) {
        return new App::DocumentObjectExecReturn("No object linked");
    }
    copyMaterial(link);
    return Part::Feature::execute();
}

namespace
{
// The edge that an EdgeLinks entry names: its index, 0 if none, and whether the reference is
// missing ('?Edge5').
int linkedEdgeId(const std::string& sub, const App::PropertyLinkBase::ShadowSub& shadow, bool& missing)
{
    std::string name = Data::oldElementName(shadow.oldName.empty() ? sub.c_str() : shadow.oldName.c_str());
    missing = Data::hasMissingElement(sub.c_str()) || Data::hasMissingElement(name.c_str());
    if (missing) {
        name.erase(0, name.find_first_not_of(Data::MISSING_PREFIX));
    }
    return Data::indexOfElement(name, "Edge");
}

// For each entry of Edges, the EdgeLinks entry that already links its edge on Base, or -1: one
// with the same edge id that isn't missing, each used once, in any position. Those keep their
// links and records, a solver guess's among them (ops#258); a missing link written again is a
// new pick (PR 236 review, H1).
std::vector<int> linkedSources(const FilletBase& fillet)
{
    const auto& values = fillet.Edges.getValues();
    std::vector<int> sources(values.size(), -1);
    if (fillet.EdgeLinks.getValue() != fillet.Base.getValue()) {
        return sources;
    }
    const auto& subs = fillet.EdgeLinks.getSubValues();
    const auto& shadows = fillet.EdgeLinks.getShadowSubs();
    std::vector<int> ids(subs.size(), 0);
    for (std::size_t j = 0; j < subs.size() && j < shadows.size(); ++j) {
        bool missing = false;
        int id = linkedEdgeId(subs[j], shadows[j], missing);
        ids[j] = missing ? 0 : id;
    }
    for (std::size_t i = 0; i < values.size(); ++i) {
        auto it = std::ranges::find(ids, values[i].edgeid);
        if (values[i].edgeid > 0 && it != ids.end()) {
            sources[i] = static_cast<int>(it - ids.begin());
            *it = 0;  // used
        }
    }
    return sources;
}

// The fingerprint of edge `id` of `shape` where it lies, with the shape's placement: the copy
// in a compound keeps the edge's location, which getElementFingerprint() leaves out only at the
// top.
bool placedEdgeFingerprint(const TopoShape& shape, int id, Data::ElementFingerprint& fingerprint)
{
    TopoDS_Shape edge;
    try {
        edge = shape.getSubShape(TopAbs_EDGE, id, true);
    }
    catch (...) {
    }
    if (edge.IsNull()) {
        return false;
    }
    TopoDS_Compound holder;
    BRep_Builder builder;
    builder.MakeCompound(holder);
    builder.Add(holder, edge);
    return Feature::getElementFingerprint(TopoShape(holder), "Edge1", fingerprint);
}

// Base set to another object, by hand (ops#257): each edge goes to the new base's edge at its
// place, or its link goes missing ('?Edge5'), so that the recompute fails naming it. Its old
// index would name any edge of the new base. False when there is nothing to follow: the links
// are made from Edges.
// A tree drag-replace (Gui replaceObject) pastes Base, which runs this, and then skips the copy
// of EdgeLinks it made before, which this changed (ops#265). That needs Base before EdgeLinks in
// the property order (the constructor's): pasted first, EdgeLinks would already be on the new
// base, and nothing would be followed.
bool followBase(FilletBase& fillet)
{
    App::DocumentObject* oldBase = fillet.EdgeLinks.getValue();
    App::DocumentObject* newBase = fillet.Base.getValue();
    if (oldBase == newBase || !oldBase || !newBase || !oldBase->isAttachedToDocument()
        || fillet.EdgeLinks.getSubValues().empty()) {
        return false;
    }
    TopoShape oldShape;
    TopoShape newShape;
    try {
        oldShape = Feature::getTopoShape(oldBase, ShapeOption::ResolveLink | ShapeOption::Transform);
        newShape = Feature::getTopoShape(newBase, ShapeOption::ResolveLink | ShapeOption::Transform);
    }
    catch (...) {
    }
    const int edgeCount = newShape.isNull() ? 0 : static_cast<int>(newShape.countSubShapes(TopAbs_EDGE));
    std::vector<Data::ElementFingerprint> newFingerprints(edgeCount);
    std::vector<bool> measured(edgeCount, false);
    const double diagonal = newShape.isNull() ? 0.0 : newShape.getBoundBox().CalcDiagonalLength();
    const Data::GeometryTolerances tolerances;
    const double distance = Data::SolveInput().continuationDistance;

    // The new base's edges at the place of `before`, a fingerprint with the old base's placement.
    auto placesAt = [&](const Data::ElementFingerprint& before) {
        std::vector<int> places;
        for (int id = 1; id <= edgeCount; ++id) {
            if (!measured[id - 1]) {
                placedEdgeFingerprint(newShape, id, newFingerprints[id - 1]);
                measured[id - 1] = true;
            }
            if (Data::atSamePlace(before, newFingerprints[id - 1], diagonal, tolerances, distance)) {
                places.push_back(id);
            }
        }
        return places;
    };
    // The new base's edges where the old base's edge `oldId` lies.
    auto placesOf = [&](int oldId) {
        Data::ElementFingerprint before;
        return placedEdgeFingerprint(oldShape, oldId, before) ? placesAt(before)
                                                              : std::vector<int>();
    };
    // Where a guess record's original lies on the new base: from its saved fingerprint, taken
    // without the old base's placement. The old base's edge at the original's index is another
    // edge (the original was gone when the guess was made), so without a fingerprint the
    // original has no place (PR 248 review, L2).
    const Base::Placement oldPlacement = oldShape.isNull() ? Base::Placement() : oldShape.getPlacement();
    auto placesOfOriginal = [&](const std::string& text) {
        Data::ElementFingerprint before = Data::ElementFingerprint::fromString(text);
        if (!before.isValid() || before.type != 'E') {
            return std::vector<int>();
        }
        const Base::Rotation& rotation = oldPlacement.getRotation();
        auto place = [&](std::optional<Base::Vector3d>& point) {
            if (point) {
                oldPlacement.multVec(*point, *point);
            }
        };
        place(before.center);
        place(before.location);
        if (before.direction) {
            rotation.multVec(*before.direction, *before.direction);
        }
        return placesAt(before);
    };

    auto values = fillet.Edges.getValues();
    const auto& subs = fillet.EdgeLinks.getSubValues();
    const auto& shadows = fillet.EdgeLinks.getShadowSubs();
    const auto oldRecords = fillet.EdgeLinks.getElementRecords();
    std::vector<std::string> newSubs;
    std::vector<App::ElementRecords> records(values.size());
    bool guessKept = false;
    for (std::size_t i = 0; i < values.size(); ++i) {
        bool missing = false;
        int oldId = 0;
        if (i < subs.size() && i < shadows.size()) {
            oldId = linkedEdgeId(subs[i], shadows[i], missing);
        }
        if (oldId <= 0) {
            oldId = values[i].edgeid;
        }
        const auto places = missing ? std::vector<int>() : placesOf(oldId);
        const std::string oldName = "Edge" + std::to_string(oldId);
        if (places.size() == 1) {
            values[i].edgeid = places.front();
            newSubs.push_back("Edge" + std::to_string(places.front()));
            // A guessed edge stays a guess where it goes (policy D). Its record's edges go to
            // the new base's edges at their places: the original, if it has one there (else the
            // record keeps only its kind), and the alternatives (each dropped without one).
            // The original is placed from its fingerprint (above). Its name and fingerprint are
            // the old base's (ops#275): the new base can carry the same mapped names elsewhere
            // (a Box for a Box), and a record without a fingerprint would snap back to that edge
            // by name alone. Both go, so the original never snaps back across a base change;
            // Mark broken copied the fingerprint into the rejection too (ops#268).
            if (i < oldRecords.size() && !oldRecords[i].guess.empty()
                && oldRecords[i].guess.kind != App::sourceGuessKind) {
                auto guess = oldRecords[i].guess;
                const auto origAt = guess.origIndex.empty() ? std::vector<int>()
                                                            : placesOfOriginal(guess.origFingerprint);
                guess.origIndex =
                    origAt.size() == 1 ? "Edge" + std::to_string(origAt.front()) : std::string();
                guess.origName.clear();
                guess.origFingerprint.clear();
                std::vector<App::GuessRecord::Alternative> alternatives;
                for (auto alternative : guess.alternatives) {
                    const int id = Data::indexOfElement(alternative.index, "Edge");
                    const auto at = id > 0 ? placesOf(id) : std::vector<int>();
                    if (at.size() == 1) {
                        alternative.index = "Edge" + std::to_string(at.front());
                        alternatives.push_back(std::move(alternative));
                    }
                }
                guess.alternatives = std::move(alternatives);
                records[i].guess = std::move(guess);
                guessKept = true;
            }
            if (places.front() != oldId) {
                FC_LOG(fillet.getFullName() << " " << oldName << " of " << oldBase->getFullName()
                                            << " is " << newSubs.back() << " of "
                                            << newBase->getFullName());
            }
        }
        else {
            values[i].edgeid = oldId;
            newSubs.push_back(Data::MISSING_PREFIX + oldName);
            std::ostringstream why;
            Data::ElementFingerprint unused;
            if (missing) {
                why << oldName << " of " << oldBase->getFullName() << " was missing already";
            }
            else if (!placedEdgeFingerprint(oldShape, oldId, unused)) {
                why << oldBase->getFullName()
                    << (oldShape.isNull() ? " has no shape (not computed yet?)" : " has no " + oldName)
                    << ", so where " << oldName << " was is unknown";
            }
            else {
                why << newBase->getFullName()
                    << (newShape.isNull() ? " has no shape (not computed yet?), so no edge"
                            : places.empty() ? " has no edge"
                                             : " has several edges")
                    << " where " << oldName << " of " << oldBase->getFullName() << " was";
            }
            FC_WARN(fillet.getFullName() << ": " << why.str() << "; the edge link is missing");
        }
    }
    fillet.Edges.setStatus(App::Property::User3, true);
    fillet.Edges.setValues(values);
    fillet.Edges.setStatus(App::Property::User3, false);
    fillet.EdgeLinks.setValue(newBase, newSubs);
    if (guessKept) {
        fillet.EdgeLinks.setElementRecords(std::move(records));
    }
    return true;
}
}  // namespace

void FilletBase::onChanged(const App::Property* prop)
{
    // Not in an undo or redo either: it restores EdgeLinks itself.
    if (getDocument() && !getDocument()->testStatus(App::Document::Restoring)
        && !getDocument()->isPerformingTransaction()) {
        if ((prop == &Edges || prop == &Base) && !prop->testStatus(App::Property::User3)) {
            if (prop != &Base || !followBase(*this)) {
                syncEdgeLink();
            }
        }
    }
    Feature::onChanged(prop);
}

void FilletBase::onDocumentRestored()
{
    if (EdgeLinks.getSubValues().empty()) {
        syncEdgeLink();
    }
    Feature::onDocumentRestored();
}

void FilletBase::syncEdgeLink()
{
    if (!Base.getValue() || !Edges.getSize()) {
        EdgeLinks.setValue(0);
        return;
    }
    // Entry by entry: an edge EdgeLinks already links keeps its link with its records; the
    // others are linked anew by their index. A missing link ('?Edge5') is not kept, so from
    // Python `f.Edges = f.Edges + [...]` turns such an entry into the base's Edge5: written
    // again, it is a pick.
    const auto sources = linkedSources(*this);
    const auto& oldSubs = EdgeLinks.getSubValues();
    bool unchanged = sources.size() == oldSubs.size();
    for (std::size_t i = 0; unchanged && i < sources.size(); ++i) {
        unchanged = sources[i] == static_cast<int>(i);
    }
    if (unchanged) {
        return;
    }
    const auto oldShadows = EdgeLinks.getShadowSubs();
    const auto oldRecords = EdgeLinks.getElementRecords();
    const auto oldFroms = EdgeLinks.getExpandedFroms();
    std::vector<std::string> subs;
    std::vector<App::PropertyLinkBase::ShadowSub> shadows;
    std::vector<App::ElementRecords> records;
    std::vector<std::string> froms;
    bool kept = false;
    const auto& values = Edges.getValues();
    for (std::size_t i = 0; i < values.size(); ++i) {
        const int j = sources[i];
        if (j >= 0 && static_cast<std::size_t>(j) < oldShadows.size()) {
            subs.push_back(oldSubs[j]);
            shadows.push_back(oldShadows[j]);
            records.push_back(j < static_cast<int>(oldRecords.size()) ? oldRecords[j]
                                                                       : App::ElementRecords());
            froms.push_back(j < static_cast<int>(oldFroms.size()) ? oldFroms[j] : std::string());
            kept = true;
        }
        else {
            subs.push_back("Edge" + std::to_string(values[i].edgeid));
            shadows.emplace_back();
            records.emplace_back();
            froms.emplace_back();
        }
    }
    if (!kept) {
        EdgeLinks.setValue(Base.getValue(), subs);
        return;
    }
    // The setter keeps records and `from` only position by position: put them where their
    // links went.
    EdgeLinks.setValue(Base.getValue(), subs, std::move(shadows));
    EdgeLinks.setElementRecords(std::move(records));
    EdgeLinks.setExpandedFroms(std::move(froms));
}

void FilletBase::onUpdateElementReference(const App::Property* prop)
{
    if (prop != &EdgeLinks || !getNameInDocument()) {
        return;
    }
    auto values = Edges.getValues();
    const auto& subs = EdgeLinks.getSubValues();
    for (size_t i = 0; i < values.size(); ++i) {
        if (i >= subs.size()) {
            FC_WARN("fillet edge count mismatch in object " << getFullName());
            break;
        }
        int idx = Data::indexOfElement(subs[i], "Edge");
        if (idx != 0) {
            values[i].edgeid = idx;
        }
        else {
            FC_WARN("invalid fillet edge link '" << subs[i] << "' in object " << getFullName());
        }
    }
    Edges.setStatus(App::Property::User3, true);
    Edges.setValues(values);
    Edges.setStatus(App::Property::User3, false);
}

// ---------------------------------------------------------

PROPERTY_SOURCE(Part::FeatureExt, Part::Feature)


namespace App
{
/// @cond DOXERR
PROPERTY_SOURCE_TEMPLATE(Part::FeaturePython, Part::Feature)
template<>
const char* Part::FeaturePython::getViewProviderName() const
{
    return "PartGui::ViewProviderPython";
}
template<>
PyObject* Part::FeaturePython::getPyObject()
{
    if (PythonObject.is(Py::_None())) {
        // ref counter is set to 1
        PythonObject = Py::Object(new FeaturePythonPyT<Part::PartFeaturePy>(this), true);
    }
    return Py::new_reference_to(PythonObject);
}
/// @endcond

// explicit template instantiation
template class PartExport FeaturePythonT<Part::Feature>;
}  // namespace App

std::vector<Part::cutTopoShapeFaces> Part::findAllFacesCutBy(
    const TopoShape& shape,
    const TopoShape& face,
    const gp_Dir& dir
)
{
    // Find the centre of gravity of the face. OCCT's default integration can put it far off on a
    // face bounded by a long curved B-spline (ops#428)
    GProp_GProps props;
    MassProperties::surfaceProperties(face.getShape(), props);
    gp_Pnt cog = props.CentreOfMass();

    // create a line through the centre of gravity
    gp_Lin line = gce_MakeLin(cog, dir);

    // Find intersection of line with all faces of the shape
    std::vector<cutTopoShapeFaces> result;
    BRepIntCurveSurface_Inter mkSection;
    // TODO: Less precision than Confusion() should be OK?

    for (mkSection.Init(shape.getShape(), line, Precision::Confusion()); mkSection.More();
         mkSection.Next()) {
        gp_Pnt iPnt = mkSection.Pnt();
        double dsq = cog.SquareDistance(iPnt);

        if (dsq < Precision::Confusion()) {
            continue;  // intersection with original face
        }

        // Find out which side of the original face the intersection is on
        gce_MakeDir mkDir(cog, iPnt);
        if (!mkDir.IsDone()) {
            continue;  // some error (appears highly unlikely to happen, though...)
        }

        if (mkDir.Value().IsOpposite(dir, Precision::Confusion())) {
            continue;  // wrong side of face (opposite to extrusion direction)
        }

        cutTopoShapeFaces newF;
        newF.face = mkSection.Face();
        newF.face.mapSubElement(shape);
        newF.distsq = dsq;
        result.push_back(newF);
    }

    return result;
}

std::vector<Part::cutTopoShapeFaces> Part::findAllFacesCutBy(
    const TopoShape& shape,
    const TopoShape& face,
    const gp_Ax1& axis
)
{
    // Find the centre of gravity of the face. OCCT's default integration can put it far off on a
    // face bounded by a long curved B-spline (ops#428)
    GProp_GProps props;
    MassProperties::surfaceProperties(face.getShape(), props);
    gp_Pnt cog = props.CentreOfMass();

    // Get the projection of cog on the line defined by axis.
    // This is equal to the intersection point of the plane that goes
    // through cog and the axis direction as normal.
    gp_XYZ aCoord = cog.XYZ();
    aCoord.Subtract(axis.Location().XYZ());
    double parameter = aCoord.Dot(axis.Direction().XYZ());
    gp_XYZ aPoP = axis.Location().XYZ();
    aPoP.Add(axis.Direction().XYZ() * parameter);
    gp_Pnt center(aPoP);

    // Find intersection of circle with all faces of the shape
    std::vector<cutTopoShapeFaces> result;

    // TODO: Less precision than Confusion() should be OK?
    gp_Lin line = gce_MakeLin(axis);
    Standard_Real radius = line.Distance(cog);
    if (radius < Precision::Confusion()) {
        return result;
    }

    // Create a circle through the centre of gravity
    Handle(Geom_Circle) circle = new Geom_Circle(gce_MakeCirc(center, axis.Direction(), radius));
    GeomAdaptor_Curve adaptor(circle);

    // Construct transformation matrix to convert to local coordinates
    gp_Dir vx(gp_Vec(center, cog));
    gp_Ax2 rhs(center, axis.Direction(), vx);
    gp_Ax3 lcs(rhs);
    gp_Trsf mat;
    mat.SetTransformation(lcs);

    BRepIntCurveSurface_Inter mkSection;
    for (mkSection.Init(shape.getShape(), adaptor, Precision::Confusion()); mkSection.More();
         mkSection.Next()) {
        gp_Pnt iPnt = mkSection.Pnt();

        double dsq = cog.SquareDistance(iPnt);
        if (dsq < Precision::Confusion()) {
            continue;  // intersection with original face
        }

        // Find out which side of the original face the intersection is on
        gce_MakeDir mkDir(cog, iPnt);
        if (!mkDir.IsDone()) {
            continue;  // some error (appears highly unlikely to happen, though...)
        }

        if (mkDir.Value().IsParallel(axis.Direction(), Precision::Confusion())) {
            continue;
        }

        // Intersection point in local coords
        gp_Pnt iLoc = iPnt.Transformed(mat);
        // Get angle with local X axis
        double x = Base::clamp(iLoc.X(), -radius, radius);
        double angle = std::acos(x / radius);
        if (iLoc.Y() < 0.0) {
            angle = 2.0 * std::numbers::pi - angle;
        }

        cutTopoShapeFaces newF;
        newF.face = mkSection.Face();
        newF.face.mapSubElement(shape);
        newF.distsq = angle * radius;
        result.push_back(newF);
    }

    return result;
}

bool Part::checkIntersection(
    const TopoDS_Shape& first,
    const TopoDS_Shape& second,
    const bool quick,
    const bool touch_is_intersection
)
{

    Bnd_Box first_bb, second_bb;
    BRepBndLib::Add(first, first_bb);
    first_bb.SetGap(0);
    BRepBndLib::Add(second, second_bb);
    second_bb.SetGap(0);

    // Note: This test fails if the objects are touching one another at zero distance

    // Improving reliability: If it fails sometimes when touching and touching is intersection,
    // then please check further unless the user asked for a quick potentially unreliable result
    if (first_bb.IsOut(second_bb) && !touch_is_intersection) {
        return false;  // no intersection
    }
    if (quick && !first_bb.IsOut(second_bb)) {
        return true;  // assumed intersection
    }

    if (touch_is_intersection) {
        // If both shapes fuse to a single solid, then they intersect
        FCBRepAlgoAPI_Fuse mkFuse(first, second);
        if (!mkFuse.IsDone()) {
            return false;
        }
        if (mkFuse.Shape().IsNull()) {
            return false;
        }

        // Did we get one or two solids?
        TopExp_Explorer xp;
        xp.Init(mkFuse.Shape(), TopAbs_SOLID);
        if (xp.More()) {
            // At least one solid
            xp.Next();
            return (xp.More() == Standard_False);
        }
        else {
            return false;
        }
    }
    else {
        // If both shapes have common material, then they intersect
        FCBRepAlgoAPI_Common mkCommon(first, second);
        if (!mkCommon.IsDone()) {
            return false;
        }
        if (mkCommon.Shape().IsNull()) {
            return false;
        }

        // Did we get a solid?
        TopExp_Explorer xp;
        xp.Init(mkCommon.Shape(), TopAbs_SOLID);
        return (xp.More() == Standard_True);
    }
}

namespace Part
{

std::optional<std::string> remapNameTags(const std::string& name, const std::map<long, long>& ids, int depth)
{
    if (depth > 64 || name.empty()) {
        return std::nullopt;
    }
    // A copy: the decoding is shared, and the recursion below decodes other strings
    Data::DecodedMappedName decoded = Data::MappedName::getDecodedMappedName(name);
    if (decoded.empty() || Data::MappedName::makeEncodedName(decoded) != name) {
        return std::nullopt;
    }
    std::size_t first = 0;
    for (std::size_t i = 0; i < decoded.size(); ++i) {
        if (decoded[i].opCode == Part::OpCodes::External) {
            first = i;
        }
    }
    bool changed = false;
    auto remapList = [&](std::vector<std::string>& names) {
        const bool sorted = std::ranges::is_sorted(names);
        bool listChanged = false;
        for (auto& embedded : names) {
            if (auto remapped = remapNameTags(embedded, ids, depth + 1)) {
                embedded = std::move(*remapped);
                listChanged = true;
            }
        }
        if (listChanged) {
            if (sorted) {
                std::ranges::sort(names);
            }
            changed = true;
        }
    };
    for (std::size_t i = first; i < decoded.size(); ++i) {
        auto& section = decoded[i];
        long tag = 0;
        const auto& text = section.iterationTag;
        const auto [end, error] = std::from_chars(text.data(), text.data() + text.size(), tag);
        if (error == std::errc() && end == text.data() + text.size() && tag != 0) {
            auto it = ids.find(std::abs(tag));
            if (it != ids.end() && it->second != std::abs(tag)) {
                section.iterationTag = std::to_string(tag < 0 ? -it->second : it->second);
                changed = true;
            }
        }
        remapList(section.linkedNames);
        remapList(section.connectedElements);
    }
    if (!changed) {
        return std::nullopt;
    }
    return Data::MappedName::makeEncodedName(decoded);
}

namespace
{
/// Import, merge and paste (ops#1489, notes/copy-missing-ref-1489.md): a reference that was missing
/// when it was copied arrives with the mapped name it kept, which holds the IDs of the objects
/// that made its element. The import gave every object a new ID, so the name would never be found
/// again. Each such name takes the IDs of the copies that came in with it (saved ID -> copy's ID,
/// per document copied from), as a split piece's witness does (ops#920). Kept as it is: the name
/// of a reference whose linked object did not come in from the owner's document (it keeps its
/// IDs), and every name from a document that brought a frozen object (it keeps the file's names,
/// and what follows it is named from them), and every name read from a saved project (Merge
/// project: its source names no document), which keeps the file's element maps in the file's IDs:
/// left as before ops#1489 until a merge case is measured. The fingerprint of a rewritten
/// reference takes the same IDs. The references registered in Restore under their index; nothing has looked the
/// name up yet (the first update is afterRestore's).
void importMissingNames(const std::vector<App::DocumentObject*>& objs, Base::XMLReader& /*reader*/)
{
    std::map<std::string, std::map<long, long>> ids;  // per document copied from
    std::set<std::string> frozen;  // the documents copied from that brought a frozen object
    for (auto obj : objs) {
        auto source = App::importedSource(obj);
        if (source && source->id > 0 && !source->document.empty() && obj->isAttachedToDocument()) {
            ids[source->document][source->id] = obj->getID();
        }
        if (source && obj->isFreezed()) {
            frozen.insert(source->document);
        }
    }
    for (auto obj : objs) {
        auto source = App::importedSource(obj);
        if (!source || source->document.empty() || !obj->isAttachedToDocument()
            || frozen.contains(source->document)) {
            continue;
        }
        const auto found = ids.find(source->document);
        if (found == ids.end()) {
            continue;
        }
        const App::PropertyLinkBase::MissingNameRemap remap =
            [&](const App::DocumentObject* linked, const std::string& bare) -> std::optional<std::string> {
            auto target = App::importedSource(linked);
            if (!target || target->document != source->document) {
                return std::nullopt;
            }
            // The shadow holds the name as the document does, in full or interned (~<ID>
            // references to the name table): the rewrite reads the full form, and the name goes
            // back in the form it came in (as a piece's witness, remapWitness())
            auto& table = Data::NameTable::instance();
            const std::string plain = table.toPlain(bare);
            auto remapped = remapNameTags(plain, found->second);
            if (!remapped) {
                return std::nullopt;
            }
            return plain == bare ? *remapped : table.toInterned(*remapped);
        };
        const App::PropertyLinkBase::MissingIdRemap idOf = [&](const App::DocumentObject* linked, long id) {
            auto target = App::importedSource(linked);
            if (!target || target->document != source->document) {
                return id;
            }
            const auto it = found->second.find(id);
            return it == found->second.end() ? id : it->second;
        };
        std::vector<App::Property*> props;
        obj->getPropertyList(props);
        for (auto prop : props) {
            if (auto link = dynamic_cast<App::PropertyLinkBase*>(prop)) {
                link->remapMissingElementNames(remap, idOf);
            }
        }
    }
}
}  // namespace

void registerMissingNameImport()
{
    auto watch = [](App::Document& doc) {
        doc.signalImportObjects.connect(&importMissingNames);
    };
    for (auto doc : App::GetApplication().getDocuments()) {
        watch(*doc);
    }
    App::GetApplication().signalNewDocument.connect([watch](const App::Document& doc, bool) {
        watch(const_cast<App::Document&>(doc));
    });
}

}  // namespace Part
