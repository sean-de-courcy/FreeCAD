// SPDX-License-Identifier: LGPL-2.1-or-later

/***************************************************************************
 *   Copyright (c) 2011 Juergen Riegel <FreeCAD@juergen-riegel.net>        *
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


#include <BRep_Tool.hxx>
#include <BRepAdaptor_Curve.hxx>
#include <BRepAdaptor_Surface.hxx>
#include <BRepBuilderAPI_MakeFace.hxx>
#include <BRepClass3d_SolidClassifier.hxx>
#include <BRepLProp_SLProps.hxx>
#include <BRepTools.hxx>
#include <BRepTopAdaptor_FClass2d.hxx>
#include <gp_Dir.hxx>
#include <gp_Pnt2d.hxx>
#include <gp_Vec.hxx>
#include <IntCurvesFace_ShapeIntersector.hxx>
#include <gp_Lin.hxx>
#include <BRepCheck_Analyzer.hxx>
#include <BRepCheck_Shell.hxx>
#include <BRepCheck_Solid.hxx>
#include <BRepCheck_Status.hxx>
#include <BRepGProp.hxx>
#include <GProp_GProps.hxx>
#include <BRepBndLib.hxx>
#include <BRepBuilderAPI_Copy.hxx>
#include <Bnd_Box.hxx>
#include <TopExp.hxx>
#include <TopTools_IndexedMapOfShape.hxx>
#include <TopTools_MapOfShape.hxx>
#include <TopoDS_Compound.hxx>
#include <TopoDS_Iterator.hxx>
#include <gp_Pln.hxx>
#include <gp_Pnt.hxx>
#include <gp_Trsf.hxx>
#include <Precision.hxx>
#include <ShapeFix_Solid.hxx>
#include <Standard_Failure.hxx>
#include <TopExp_Explorer.hxx>
#include <TopLoc_Location.hxx>
#include <TopoDS.hxx>
#include <TopoDS_Builder.hxx>

#include <algorithm>
#include <cmath>
#include <cstring>
#include <deque>
#include <memory>
#include <mutex>
#include <optional>
#include <sstream>
#include <unordered_map>
#include <set>
#include <unordered_set>
#include <vector>

#include "App/Datums.h"
#include <App/Document.h>
#include <App/DocumentObject.h>
#include <App/ElementNamingUtils.h>
#include <App/ElementSolverBatch.h>
#include <App/FeaturePythonPyImp.h>
#include <App/GeoFeatureGroupExtension.h>
#include <App/RecomputeThread.h>
#include <Base/Console.h>

#include <Mod/Part/App/KernelBudget.h>
#include <Mod/Part/App/StepTimes.h>
#include <Mod/Part/App/ValidFaces.h>
#include <Mod/Part/App/MassProperties.h>
#include <Mod/Part/App/TopoShapeRepair.h>

#include "Feature.h"
#include "FailureContinuation.h"
#include "FeaturePy.h"
#include "Body.h"
#include "FeatureBase.h"
#include "FeatureBoolean.h"
#include "FeatureChamfer.h"
#include "FeatureDeletePart.h"
#include "FeatureDressUp.h"
#include "FeatureExtrude.h"
#include "FeatureFillet.h"
#include "FeatureTransformed.h"
#include "PostCondition.h"
#include "ResultCheck.h"
#include "ShapeBinder.h"
#include "StudioOwner.h"

#include <BRep_Builder.hxx>

FC_LOG_LEVEL_INIT("PartDesign", true, true)


namespace PartDesign
{

namespace
{

Base::Placement getObjectPlacement(const App::DocumentObject* object)
{
    if (!object) {
        return {};
    }

    auto placement = object->getPropertyByName<App::PropertyPlacement>("Placement");
    return placement ? placement->getValue() : Base::Placement();
}

Base::Placement getContainingGeoFeatureGroupPlacement(const App::DocumentObject* object)
{
    Base::Placement placement;
    std::set<const App::DocumentObject*> visited;
    std::vector<const App::DocumentObject*> groups;

    for (auto group = App::GeoFeatureGroupExtension::getGroupOfObject(object);
         group && visited.insert(group).second;
         group = App::GeoFeatureGroupExtension::getGroupOfObject(group)) {
        groups.push_back(group);
    }

    for (auto it = groups.rbegin(); it != groups.rend(); ++it) {
        placement = placement * getObjectPlacement(*it);
    }

    return placement;
}

Base::Placement getDisplayedObjectPlacement(const App::DocumentObject* object)
{
    return getContainingGeoFeatureGroupPlacement(object) * getObjectPlacement(object);
}

// ops#524 (PLAN decision 182, N2): the features whose Placement was set during their own
// recompute (positionByPrevious(), positionByBaseFeature(), an attachment) before the shape made
// under it. Part::Feature::onChanged() gives the old shape the new placement, and the references to
// the feature are solved in between (ops#522's window). By address: an entry left by a deleted
// feature only makes a later one at its address refuse until its first shape.
std::mutex placedAheadMutex;
std::unordered_set<const Feature*> placedAhead;
// The feature whose Placement change is being passed to its shape (its nested Shape change)
thread_local const Feature* placingShape = nullptr;

}  // namespace

bool placedAheadOfShape(const Feature* feature)
{
    std::lock_guard<std::mutex> lock(placedAheadMutex);
    return placedAhead.count(feature) > 0;
}

bool getPDRefineModelParameter()
{
    Base::Reference<ParameterGrp> hGrp = App::GetApplication()
                                             .GetUserParameter()
                                             .GetGroup("BaseApp")
                                             ->GetGroup("Preferences")
                                             ->GetGroup("Mod/PartDesign");
    return hGrp->GetBool("RefineModel", true);
}

// ------------------------------------------------------------------------------------------------

PROPERTY_SOURCE(PartDesign::Feature, Part::Feature)

Feature::Feature()
{
    ADD_PROPERTY(BaseFeature, (nullptr));
    ADD_PROPERTY_TYPE(
        _Body,
        (nullptr),
        "Base",
        (App::PropertyType)(App::Prop_ReadOnly | App::Prop_Hidden | App::Prop_Output
                            | App::Prop_Transient),
        0
    );
    ADD_PROPERTY(SuppressedShape, (TopoShape()));
    ADD_PROPERTY_TYPE(_PassedThrough,
                      (false),
                      "Base",
                      (App::PropertyType)(App::Prop_Hidden | App::Prop_ReadOnly | App::Prop_Output
                                          | App::Prop_NoRecompute),
                      "The output is the base, passed through while suppressed");
    ADD_PROPERTY_TYPE(_FailurePassedThrough,
                      (false),
                      "Base",
                      (App::PropertyType)(App::Prop_Hidden | App::Prop_ReadOnly | App::Prop_Output
                                          | App::Prop_NoRecompute),
                      "The output is the base, passed through after the last recompute failed");
    ADD_PROPERTY_TYPE(PartEnded,
                      (false),
                      "Base",
                      (App::PropertyType)(App::Prop_Hidden | App::Prop_ReadOnly | App::Prop_Output
                                          | App::Prop_NoRecompute),
                      "The part ends here: this feature's tool took all of it (ops#1065)");
    // FreeCAD-CH ops#654: studio features (StudioList.h)
    ADD_PROPERTY_TYPE(StudioScope,
                      (),
                      "Studio",
                      App::Prop_Hidden,
                      "The part ids this studio feature acts on, in order");
    ADD_PROPERTY_TYPE(StudioOwner,
                      (nullptr),
                      "Studio",
                      App::Prop_Hidden,
                      "The studio feature whose tool this step applies");
    ADD_PROPERTY_TYPE(StudioBases,
                      (nullptr),
                      "Studio",
                      App::Prop_Hidden,
                      "Each in-scope part's solid just before this studio feature (reconcile)");
    Placement.setStatus(App::Property::Hidden, true);
    BaseFeature.setStatus(App::Property::Hidden, true);

    App::SuppressibleExtension::initExtension(this);
    Part::PreviewExtension::initExtension(this);
}

namespace
{
// The words that mark the failure of Feature::recompute() below
constexpr const char* placedElsewhere = "placed elsewhere than this feature's Body";
}  // namespace

// A placer in another Body is read in its own Body's coordinates, as if it were in the feature's,
// by every path that uses it (its shape, its sketch's placement, its support face): in a Body
// placed elsewhere the feature comes out where the placer isn't (FreeCAD-CH ops#308 T4: a hole
// through two stacked Bodies cut in the wrong place; ops#325: a pattern along another Body's
// edge, a mirror plane, a draft's neutral plane). Outside every Body the same holds for its
// container, an App::Part or the document (ops#325: a pattern along an edge of a sketch at the
// document's root, in a placed Body). A binder carries them over.
bool Feature::placerElsewhere(const char** property, std::string* where) const
{
    return placerElsewhereThan(getFeatureBody(), property, where);
}

bool Feature::placerElsewhereThan(const Body* body, const char** property, std::string* where) const
{
    if (!body) {
        return false;
    }
    const auto here = body->globalPlacement();
    std::vector<App::DocumentObject*> placers;
    for (const char* name : placerProperties()) {
        auto prop = freecad_cast<App::PropertyLinkBase*>(getPropertyByName(name));
        if (!prop) {
            continue;
        }
        placers.clear();
        prop->getLinks(placers);
        for (auto obj : placers) {
            if (!obj || std::ranges::find(pendingMembers, obj) != pendingMembers.end()) {
                continue;
            }
            // Its Body; else the container that places it (an origin element's is its origin's
            // container), or the document's root (none)
            const App::DocumentObject* container = Body::findBodyOf(obj);
            if (!container) {
                container = App::GeoFeatureGroupExtension::getGroupOfObject(obj);
            }
            if (container == body) {
                continue;
            }
            auto geo = freecad_cast<const App::GeoFeature*>(container);
            const auto there = geo ? geo->globalPlacement() : Base::Placement();
            if (there.isSame(here, Precision::Confusion())) {
                continue;
            }
            if (property) {
                *property = name;
            }
            if (where) {
                if (!container) {
                    *where = "the document's root";
                }
                else if (container->isDerivedFrom<Body>()) {
                    *where = std::string("Body ") + container->Label.getValue();
                }
                else {
                    *where = container->Label.getValue();
                }
            }
            return true;
        }
    }
    return false;
}

// ---------------------------------------------------------------------------------------------
// FreeCAD-CH kernel safety S2: the check of a solid feature's result (ResultCheck.h)

namespace
{
/// What a feature's last refine in its execute started from and gave
struct RefineNote
{
    TopoDS_Shape before;
    TopoDS_Shape after;
};
thread_local std::unordered_map<const Feature*, RefineNote> refineNotes;

/// The scale of a location's transform: 1 for a placement
double scaleOf(const TopLoc_Location& location)
{
    return std::abs(location.Transformation().ScaleFactor());
}

/// The volumes of the last results that passed, newest last: the next feature's base is one. A
/// volume belongs to the shape's TShape and orientation: the base comes back under another
/// placement (the feature's own), which moves it without changing its volume
struct KnownVolume
{
    TopoDS_Shape shape;
    double volume;
};
std::mutex knownVolumesMutex;
std::deque<KnownVolume> knownVolumes;
constexpr std::size_t knownVolumesKept = 64;  // a body's chain after an edit: one per feature

bool knownVolume(const TopoDS_Shape& shape, double& volume)
{
    std::lock_guard<std::mutex> lock(knownVolumesMutex);
    for (auto it = knownVolumes.rbegin(); it != knownVolumes.rend(); ++it) {
        if (it->shape.IsPartner(shape) && it->shape.Orientation() == shape.Orientation()
            && std::abs(scaleOf(it->shape.Location()) - scaleOf(shape.Location())) <= 1e-12) {
            volume = it->volume;
            return true;
        }
    }
    return false;
}

void rememberVolume(const TopoDS_Shape& shape, double volume)
{
    std::lock_guard<std::mutex> lock(knownVolumesMutex);
    knownVolumes.push_back({shape, volume});
    while (knownVolumes.size() > knownVolumesKept) {
        knownVolumes.pop_front();
    }
}

/// The volume the faces bound: adaptive where a face carries a B-spline of many spans, whose
/// default integration is badly wrong (negative for a correct pipe along 1000 of them, ops#414)
double volumeOf(const TopoDS_Shape& shape)
{
    return Part::MassProperties::volume(shape);
}

enum class Direction
{
    None,
    Grows,
    Shrinks
};

/// What the operation does to the volume, where it says
Direction directionOf(Feature& feature)
{
    if (feature.isDerivedFrom<DressUp>()) {
        // a fillet adds or removes, as its edges are concave or convex; so does a draft
        return Direction::None;
    }
    if (auto addSub = freecad_cast<FeatureAddSub*>(&feature)) {
        switch (addSub->getBooleanOperation()) {
            case FeatureAddSub::BooleanOperation::Union:
                return Direction::Grows;
            default:
                return Direction::Shrinks;
        }
    }
    if (auto boolean = freecad_cast<Boolean*>(&feature)) {
        return strcmp(boolean->Type.getValueAsString(), "Fuse") == 0 ? Direction::Grows
                                                                      : Direction::Shrinks;
    }
    if (auto transformed = freecad_cast<Transformed*>(&feature)) {
        const auto originals = transformed->getOriginals();
        if (originals.empty()) {
            return Direction::Grows;  // the whole shape's copies are fused
        }
        bool adds = false;
        bool removes = false;
        for (auto original : originals) {
            auto addSub = freecad_cast<FeatureAddSub*>(original);
            if (!addSub || addSub->isDerivedFrom<DressUp>()) {
                return Direction::None;
            }
            (addSub->getAddSubType() == FeatureAddSub::Type::Additive ? adds : removes) = true;
        }
        if (adds != removes) {
            return adds ? Direction::Grows : Direction::Shrinks;
        }
    }
    return Direction::None;
}

/// Whether two locations are the same transform (a datum may differ where the transform doesn't)
bool sameTransform(const TopLoc_Location& a, const TopLoc_Location& b)
{
    if (a.IsEqual(b)) {
        return true;
    }
    const gp_Trsf& ta = a.Transformation();
    const gp_Trsf& tb = b.Transformation();
    for (int row = 1; row <= 3; ++row) {
        for (int col = 1; col <= 4; ++col) {
            const double tolerance = col == 4 ? 1e-9 : 1e-12;
            if (std::abs(ta.Value(row, col) - tb.Value(row, col)) > tolerance) {
                return false;
            }
        }
    }
    return true;
}

/// The volume of a shape's bounding box: the scale for "no volume"
double boxVolume(const TopoDS_Shape& shape)
{
    Bnd_Box box;
    BRepBndLib::Add(shape, box, Standard_False);
    if (box.IsVoid()) {
        return 0.0;
    }
    double x0 = 0;
    double y0 = 0;
    double z0 = 0;
    double x1 = 0;
    double y1 = 0;
    double z1 = 0;
    box.Get(x0, y0, z0, x1, y1, z1);
    return (x1 - x0) * (y1 - y0) * (z1 - z0);
}

/// The faces of a shape's solids (loose faces and shells don't count), with their placement
using FaceMap = std::unordered_multimap<const TopoDS_TShape*, TopoDS_Shape>;

void collectFaces(const TopoDS_Shape& shape, FaceMap& faces)
{
    for (TopExp_Explorer solid(shape, TopAbs_SOLID); solid.More(); solid.Next()) {
        for (TopExp_Explorer face(solid.Current(), TopAbs_FACE); face.More(); face.Next()) {
            faces.emplace(face.Current().TShape().get(), face.Current());
        }
    }
}

/// A face is unchanged where the other shape has it: the same TShape, orientation and transform
/// (PartDesign's results share their base's TShapes under other location datums)
bool containsFace(const FaceMap& faces, const TopoDS_Shape& face)
{
    auto range = faces.equal_range(face.TShape().get());
    for (auto it = range.first; it != range.second; ++it) {
        if (it->second.Orientation() == face.Orientation()
            && sameTransform(it->second.Location(), face.Location())) {
            return true;
        }
    }
    return false;
}

/// The faces whose volume the check integrates: those made and those removed, with each sliver
/// merge's faces replaced by the Boolean's own (Part::recentSliverMerges(); ops#1082 T2,
/// notes/sliver-merge-1082.md section 27): OCCT integrates a merged face short by about the joint's
/// width times its distance from the face's UV bound, a lever of the part's size. A merge counts only
/// where every face it made is among those made here, under one transform; an original the base has
/// cancels its removed twin. The cycle is then the unmerged Boolean's own, closed, exact about any
/// reference point. False where no merge counts: the made and removed faces stand
bool unmergedCycle(
    const TopoDS_Compound& made,
    const TopoDS_Compound& removed,
    TopoDS_Compound& cycleMade,
    TopoDS_Compound& cycleRemoved
)
{
    if (!TopoDS_Iterator(made).More()) {
        return false;
    }
    const std::vector<Part::SliverMergeEvent> events = Part::recentSliverMerges();
    if (events.empty()) {
        return false;
    }
    FaceMap madeFaces;
    for (TopoDS_Iterator it(made); it.More(); it.Next()) {
        madeFaces.emplace(it.Value().TShape().get(), it.Value());
    }
    TopTools_MapOfShape replaced;
    std::vector<TopoDS_Shape> originals;
    // Newest first: a later Boolean's merge that re-trimmed an earlier one's faces counts, the
    // earlier one then misses (its faces aren't made here)
    for (auto event = events.rbegin(); event != events.rend(); ++event) {
        std::optional<TopLoc_Location> moved;
        std::vector<TopoDS_Shape> found;
        for (const TopoDS_Shape& face : event->merged) {
            TopoDS_Shape match;
            auto range = madeFaces.equal_range(face.TShape().get());
            for (auto it = range.first; it != range.second && match.IsNull(); ++it) {
                if (it->second.Orientation() != face.Orientation() || replaced.Contains(it->second)) {
                    continue;
                }
                const TopLoc_Location location = it->second.Location() * face.Location().Inverted();
                if (!moved || sameTransform(*moved, location)) {
                    moved = location;
                    match = it->second;
                }
            }
            if (match.IsNull()) {
                break;
            }
            found.push_back(match);
        }
        if (found.size() != event->merged.size() || !moved) {
            continue;
        }
        for (const TopoDS_Shape& face : found) {
            replaced.Add(face);
        }
        for (const TopoDS_Shape& face : event->originals) {
            originals.push_back(face.Moved(*moved));
        }
    }
    if (originals.empty()) {
        return false;
    }
    FaceMap removedFaces;
    for (TopoDS_Iterator it(removed); it.More(); it.Next()) {
        removedFaces.emplace(it.Value().TShape().get(), it.Value());
    }
    BRep_Builder builder;
    builder.MakeCompound(cycleMade);
    builder.MakeCompound(cycleRemoved);
    for (TopoDS_Iterator it(made); it.More(); it.Next()) {
        if (!replaced.Contains(it.Value())) {
            builder.Add(cycleMade, it.Value());
        }
    }
    for (const TopoDS_Shape& face : originals) {
        bool twin = false;
        auto range = removedFaces.equal_range(face.TShape().get());
        for (auto it = range.first; it != range.second; ++it) {
            if (it->second.Orientation() == face.Orientation()
                && sameTransform(it->second.Location(), face.Location())) {
                removedFaces.erase(it);
                twin = true;
                break;
            }
        }
        if (!twin) {
            builder.Add(cycleMade, face);
        }
    }
    for (const auto& [tshape, face] : removedFaces) {
        builder.Add(cycleRemoved, face);
    }
    return true;
}

/// The check's work under KernelBudget::run(): exact copies only (Part::KernelBudget::exactCopy),
/// of what the feature changed, so that its cost follows the change and not the part's size
struct Check
{
    // Inputs, copies: compounds of the result's faces the base doesn't have (made), of the base's
    // the result doesn't have (removed), of the faces to check, of the result's solids it changed
    // where it has several, and the base where its volume isn't known (else a null shape)
    TopoDS_Shape made;
    TopoDS_Shape removed;
    TopoDS_Shape faces;
    // FREECAD_CH_VALID_INPUT_FACES=verify: the faces skipped as already checked (ops#1463 B)
    TopoDS_Shape skipped;
    TopoDS_Shape solids;
    TopoDS_Shape base;
    // The cycle's faces where a sliver merge's were replaced by the Boolean's own (unmergedCycle())
    TopoDS_Shape cycleMade;
    TopoDS_Shape cycleRemoved;
    bool unmerged {false};
    bool oneSolid {true};
    // Inputs and outputs
    double baseVolume {0.0};
    // Outputs
    double baseWorstSolid {0.0};  // the smallest of volume / its box's volume
    bool baseHasSolid {false};
    double change {0.0};
    double worstSolid {0.0};  // the same, over the solids it changed
    double worstSolidVolume {0.0};
    bool hasChangedSolid {false};
    int facesChecked {0};
    int facesInvalid {0};
    int skippedInvalid {0};

    // The faces it made and those it removed, reversed: they close up into one surface (the
    // unchanged faces cancel), whose divergence integral is the volume's change
    TopoDS_Compound cycle() const
    {
        BRep_Builder builder;
        TopoDS_Compound cycle;
        builder.MakeCompound(cycle);
        for (TopoDS_Iterator it(unmerged ? cycleMade : made); it.More(); it.Next()) {
            builder.Add(cycle, it.Value());
        }
        for (TopoDS_Iterator it(unmerged ? cycleRemoved : removed); it.More(); it.Next()) {
            builder.Add(cycle, it.Value().Reversed());
        }
        return cycle;
    }

    // The change by the adaptive integration, whatever needsAdaptive() says. The change is a small
    // difference of the changed faces' terms, which are as large as those faces are far from
    // OCCT's reference point: where a fuse re-trims whole thread flanks and the wall (terms of
    // 7e4 mm^3), the default fixed-point rule put a correct +0.168 at -0.224 (ops#640 replica,
    // rb30). Slower: run only where the default's change would refuse the result
    double preciseChange() const
    {
        return Part::MassProperties::volume(cycle(), true);
    }

    void run()
    {
        Part::KernelBudget::StepTimer volumeStep("check.volumes");
        const bool anyMade = TopoDS_Iterator(made).More();
        change = volumeOf(cycle());

        if (!base.IsNull()) {
            baseVolume = 0.0;
            for (TopExp_Explorer it(base, TopAbs_SOLID); it.More(); it.Next()) {
                const double volume = volumeOf(it.Current());
                const double ratio = volume / std::max(boxVolume(it.Current()), 1e-300);
                baseWorstSolid = baseHasSolid ? std::min(baseWorstSolid, ratio) : ratio;
                baseHasSolid = true;
                baseVolume += volume;
            }
        }

        // The solids it changed. One solid: the base's volume and the change give it, against the
        // box of the faces it made (a part's change no larger than it, the box no larger than the
        // part's: a small change to a sound part is far from "no volume", a collapse isn't)
        auto judge = [this](double volume, double box) {
            const double ratio = volume / std::max(box, 1e-300);
            if (!hasChangedSolid || ratio < worstSolid) {
                worstSolid = ratio;
                worstSolidVolume = volume;
            }
            hasChangedSolid = true;
        };
        if (oneSolid) {
            if (anyMade) {
                judge(baseVolume + change, boxVolume(made));
            }
        }
        else {
            for (TopoDS_Iterator it(solids); it.More(); it.Next()) {
                judge(volumeOf(it.Value()), boxVolume(it.Value()));
            }
        }

        volumeStep.stop();
        Part::KernelBudget::StepTimer facesStep("check.faces");
        for (TopoDS_Iterator it(faces); it.More(); it.Next()) {
            ++facesChecked;
            if (!Part::KernelBudget::checkValid(it.Value())) {
                ++facesInvalid;
            }
        }
        facesStep.stop();
        Part::KernelBudget::StepTimer verifyStep("check.facesSkippedVerify");
        for (TopoDS_Iterator it(skipped); it.More(); it.Next()) {
            if (!Part::KernelBudget::checkValid(it.Value())) {
                ++skippedInvalid;
            }
        }
    }
};

bool checkingResults()
{
    return App::GetApplication()
        .GetParameterGroupByPath("User parameter:BaseApp/Preferences/Mod/PartDesign")
        ->GetBool("CheckResults", true);
}

std::string number(double value)
{
    std::ostringstream text;
    text.precision(8);
    text << value;
    return text.str();
}

const char* notBuilt = ": the feature is not built";

// ------------------------------------------------------------------------------------------------
// A part ended by its feature's tool (ops#1065, notes/part-ends-1065-design.md 2): the geometry
// says the tools hold the part, by point classification, never a second boolean (the same kernel
// on the same inputs that just returned nothing)

/// What an empty result of feature can mean (design 2's table)
enum class EndKind
{
    None,    // never an end: an empty result is the kernel's error
    Remove,  // ends where the tools hold the base
    Common   // ends where the tools miss the base
};

EndKind endKindOf(Feature& feature)
{
    if (feature.isDerivedFrom<DressUp>()) {
        return EndKind::None;
    }
    if (auto addSub = freecad_cast<FeatureAddSub*>(&feature)) {
        // A feature-level Intersect keeps the base (FeatureExtrude) or its own refusal (a step's
        // "leaves nothing of"): no end (sk1065 2)
        return addSub->getBooleanOperation() == FeatureAddSub::BooleanOperation::Subtraction
            ? EndKind::Remove
            : EndKind::None;
    }
    if (auto boolean = freecad_cast<Boolean*>(&feature)) {
        const char* type = boolean->Type.getValueAsString();
        if (strcmp(type, "Cut") == 0) {
            return EndKind::Remove;
        }
        return strcmp(type, "Common") == 0 ? EndKind::Common : EndKind::None;
    }
    if (freecad_cast<Transformed*>(&feature)) {
        return directionOf(feature) == Direction::Shrinks ? EndKind::Remove : EndKind::None;
    }
    return EndKind::None;
}

/// The solids of shape, each once
std::vector<TopoDS_Shape> solidsOf(const TopoDS_Shape& shape)
{
    std::vector<TopoDS_Shape> out;
    if (shape.IsNull()) {
        return out;
    }
    TopTools_IndexedMapOfShape map;
    TopExp::MapShapes(shape, TopAbs_SOLID, map);
    for (int i = 1; i <= map.Extent(); ++i) {
        out.push_back(map(i));
    }
    return out;
}

/// A 3 x 3 grid of a face's parameter box, each point kept where the face's own classifier puts
/// it on the face (a hole or a trimmed corner drops it)
std::vector<gp_Pnt2d> faceGrid(const TopoDS_Face& face)
{
    std::vector<gp_Pnt2d> out;
    double u0 = 0;
    double u1 = 0;
    double v0 = 0;
    double v1 = 0;
    BRepTools::UVBounds(face, u0, u1, v0, v1);
    BRepTopAdaptor_FClass2d onFace(face, Precision::PConfusion());
    for (int i = 1; i <= 3; ++i) {
        for (int j = 1; j <= 3; ++j) {
            const gp_Pnt2d uv(u0 + (u1 - u0) * i / 4.0, v0 + (v1 - v0) * j / 4.0);
            if (onFace.Perform(uv) != TopAbs_OUT) {
                out.push_back(uv);
            }
        }
    }
    return out;
}

/// Points on the boundary of shape's solids: every vertex, every edge's midpoint and each face's
/// grid (sk1065 4: one point per face is too few on a curved face)
std::vector<gp_Pnt> surfacePoints(const TopoDS_Shape& shape)
{
    std::vector<gp_Pnt> out;
    TopTools_IndexedMapOfShape vertices;
    TopTools_IndexedMapOfShape edges;
    TopTools_IndexedMapOfShape faces;
    for (const TopoDS_Shape& solid : solidsOf(shape)) {
        TopExp::MapShapes(solid, TopAbs_VERTEX, vertices);
        TopExp::MapShapes(solid, TopAbs_EDGE, edges);
        TopExp::MapShapes(solid, TopAbs_FACE, faces);
    }
    for (int i = 1; i <= vertices.Extent(); ++i) {
        out.push_back(BRep_Tool::Pnt(TopoDS::Vertex(vertices(i))));
    }
    for (int i = 1; i <= edges.Extent(); ++i) {
        const TopoDS_Edge& edge = TopoDS::Edge(edges(i));
        if (BRep_Tool::Degenerated(edge)) {
            continue;
        }
        BRepAdaptor_Curve curve(edge);
        out.push_back(curve.Value((curve.FirstParameter() + curve.LastParameter()) / 2.0));
    }
    for (int i = 1; i <= faces.Extent(); ++i) {
        const TopoDS_Face& face = TopoDS::Face(faces(i));
        BRepAdaptor_Surface surface(face);
        for (const gp_Pnt2d& uv : faceGrid(face)) {
            out.push_back(surface.Value(uv.X(), uv.Y()));
        }
    }
    return out;
}

/// Points along shape's edges where they may pass through box: a straight edge clipped to the box
/// exactly (an extruded tool's wall edges run far past the part: a through-all hole's seam), a
/// curved one sampled along its whole length (review pr1065-r1 T1/F4)
std::vector<gp_Pnt> edgePointsIn(const TopoDS_Shape& shape, const Bnd_Box& box)
{
    std::vector<gp_Pnt> out;
    if (box.IsVoid()) {
        return out;
    }
    double lo[3];
    double hi[3];
    box.Get(lo[0], lo[1], lo[2], hi[0], hi[1], hi[2]);
    TopTools_IndexedMapOfShape edges;
    TopExp::MapShapes(shape, TopAbs_EDGE, edges);
    for (int i = 1; i <= edges.Extent(); ++i) {
        const TopoDS_Edge& edge = TopoDS::Edge(edges(i));
        if (BRep_Tool::Degenerated(edge)) {
            continue;
        }
        BRepAdaptor_Curve curve(edge);
        double t0 = curve.FirstParameter();
        double t1 = curve.LastParameter();
        if (curve.GetType() == GeomAbs_Line) {
            // The slab clip of the line to the box
            const gp_Lin line = curve.Line();
            const double origin[3] = {line.Location().X(), line.Location().Y(), line.Location().Z()};
            const double dir[3] = {line.Direction().X(), line.Direction().Y(), line.Direction().Z()};
            bool misses = false;
            for (int axis = 0; axis < 3 && !misses; ++axis) {
                if (std::abs(dir[axis]) < 1e-12) {
                    misses = origin[axis] < lo[axis] || origin[axis] > hi[axis];
                    continue;
                }
                double a = (lo[axis] - origin[axis]) / dir[axis];
                double b = (hi[axis] - origin[axis]) / dir[axis];
                if (a > b) {
                    std::swap(a, b);
                }
                t0 = std::max(t0, a);
                t1 = std::min(t1, b);
                misses = t0 > t1;
            }
            if (misses) {
                continue;
            }
            for (int k = 1; k <= 7; ++k) {
                out.push_back(curve.Value(t0 + (t1 - t0) * k / 8.0));
            }
            continue;
        }
        for (int k = 1; k <= 31; ++k) {
            const gp_Pnt point = curve.Value(t0 + (t1 - t0) * k / 32.0);
            if (!box.IsOut(point)) {
                out.push_back(point);
            }
        }
    }
    return out;
}

/// A point strictly inside solid: the midpoint between a face's point and the first hit along
/// its inward normal (sk1065 4: any thickness; on the boundary is not inside). False where no
/// face gives one
bool innerPoint(const TopoDS_Shape& solid, double tolerance, gp_Pnt& out)
{
    IntCurvesFace_ShapeIntersector rays;
    rays.Load(solid, tolerance);
    BRepClass3d_SolidClassifier inside(solid);
    for (TopExp_Explorer it(solid, TopAbs_FACE); it.More(); it.Next()) {
        const TopoDS_Face& face = TopoDS::Face(it.Current());
        BRepAdaptor_Surface surface(face);
        for (const gp_Pnt2d& uv : faceGrid(face)) {
            BRepLProp_SLProps props(surface, uv.X(), uv.Y(), 1, Precision::Confusion());
            if (!props.IsNormalDefined()) {
                continue;
            }
            gp_Dir inward = props.Normal();
            if (face.Orientation() != TopAbs_REVERSED) {
                inward.Reverse();
            }
            const gp_Pnt start = props.Value();
            // Past the face it starts on
            rays.Perform(gp_Lin(start, inward), 10.0 * Precision::Confusion(), Precision::Infinite());
            if (!rays.IsDone() || rays.NbPnt() == 0) {
                continue;
            }
            double nearest = Precision::Infinite();
            for (int i = 1; i <= rays.NbPnt(); ++i) {
                nearest = std::min(nearest, rays.WParameter(i));
            }
            const gp_Pnt mid = start.Translated(gp_Vec(inward) * (nearest / 2.0));
            inside.Perform(mid, tolerance);
            if (inside.State() == TopAbs_IN) {
                out = mid;
                return true;
            }
        }
    }
    return false;
}

/// One classifier per solid of shapes
struct Classifiers
{
    std::vector<std::unique_ptr<BRepClass3d_SolidClassifier>> solids;
    double tolerance {Precision::Confusion()};

    Classifiers(const std::vector<TopoDS_Shape>& shapes, double tol)
        : tolerance(tol)
    {
        for (const TopoDS_Shape& shape : shapes) {
            for (const TopoDS_Shape& solid : solidsOf(shape)) {
                solids.push_back(std::make_unique<BRepClass3d_SolidClassifier>(solid));
            }
        }
    }
    /// IN or ON one of them; with strictly, IN one of them
    bool holds(const gp_Pnt& point, bool strictly = false) const
    {
        for (const auto& solid : solids) {
            solid->Perform(point, tolerance);
            const TopAbs_State state = solid->State();
            if (state == TopAbs_IN || (!strictly && state == TopAbs_ON)) {
                return true;
            }
        }
        return false;
    }
};

Bnd_Box tightBox(const std::vector<TopoDS_Shape>& shapes)
{
    Bnd_Box box;
    for (const TopoDS_Shape& shape : shapes) {
        BRepBndLib::AddOptimal(shape, box, Standard_False, Standard_False);
    }
    return box;
}

/// Whether tools hold every bit of base (design 2, sk1065 4): base's box in the tools' joint box,
/// every boundary sample IN or ON a tool, and one inner point of each base solid IN or ON one
bool toolsHoldBase(const TopoDS_Shape& base, const std::vector<TopoDS_Shape>& tools, double tolerance)
{
    const std::vector<TopoDS_Shape> baseSolids = solidsOf(base);
    const Bnd_Box baseBox = tightBox({base});
    const Bnd_Box toolBox = tightBox(tools);
    if (baseSolids.empty() || baseBox.IsVoid() || toolBox.IsVoid()) {
        return false;
    }
    double b[6];
    double t[6];
    baseBox.Get(b[0], b[1], b[2], b[3], b[4], b[5]);
    toolBox.Get(t[0], t[1], t[2], t[3], t[4], t[5]);
    const double slack = tolerance + 1e-9 * std::sqrt(baseBox.SquareExtent());
    for (int axis = 0; axis < 3; ++axis) {
        if (b[axis] < t[axis] - slack || b[axis + 3] > t[axis + 3] + slack) {
            return false;
        }
    }
    const Classifiers holders(tools, tolerance);
    if (holders.solids.empty()) {
        return false;
    }
    for (const gp_Pnt& point : surfacePoints(base)) {
        if (!holders.holds(point)) {
            return false;
        }
    }
    for (const TopoDS_Shape& solid : baseSolids) {
        gp_Pnt inner;
        if (!innerPoint(solid, tolerance, inner) || !holders.holds(inner)) {
            return false;
        }
    }
    // The other way (review pr1065-r1 T1): no point of a tool's boundary strictly inside the base,
    // unless it is inside another tool too (overlapping copies' inner walls). A hole or channel in
    // the tool between the base's samples has its walls there: a pin it would leave is no end
    // Per tool solid, the same tool's other solids included (review pr1065-r2 R2-1); only strictly
    // inside another solid excuses a point: on one excused coincident holed tools, which leave a
    // pin (R3-1, the second silent find here, so the literal rule: refuse). Tools that only abut
    // inside the part are refused too, loud (the kernel's error), as debt
    // TODO(ops#1065 debt): abutting tools that hold the part jointly end it in Onshape
    const Classifiers base1({base}, tolerance);
    std::vector<TopoDS_Shape> toolSolids;
    for (const TopoDS_Shape& tool : tools) {
        for (const TopoDS_Shape& solid : solidsOf(tool)) {
            toolSolids.push_back(solid);
        }
    }
    std::vector<std::unique_ptr<BRepClass3d_SolidClassifier>> each;
    for (const TopoDS_Shape& solid : toolSolids) {
        each.push_back(std::make_unique<BRepClass3d_SolidClassifier>(solid));
    }
    for (std::size_t t = 0; t < toolSolids.size(); ++t) {
        // Many copies cost the square of their count: the feature's deadline holds (R2-2)
        ResultCheck::stopIfPastTheLimit("The check of the part a feature ends");
        std::vector<gp_Pnt> points = surfacePoints(toolSolids[t]);
        const std::vector<gp_Pnt> along = edgePointsIn(toolSolids[t], baseBox);
        points.insert(points.end(), along.begin(), along.end());
        for (const gp_Pnt& point : points) {
            if (!base1.holds(point, /*strictly=*/true)) {
                continue;
            }
            bool inAnother = false;
            for (std::size_t o = 0; o < each.size() && !inAnother; ++o) {
                if (o == t) {
                    continue;
                }
                each[o]->Perform(point, tolerance);
                inAnother = each[o]->State() == TopAbs_IN;
            }
            if (!inAnother) {
                return false;
            }
        }
    }
    return true;
}

/// Whether tools miss base (an Intersect that leaves nothing; sk1065 3, both ways): apart boxes,
/// or no sample of either strictly inside the other and no inner point of either in the other
bool toolsMissBase(const TopoDS_Shape& base, const std::vector<TopoDS_Shape>& tools, double tolerance)
{
    Bnd_Box baseBox = tightBox({base});
    Bnd_Box toolBox = tightBox(tools);
    if (baseBox.IsVoid() || toolBox.IsVoid()) {
        return false;
    }
    baseBox.Enlarge(tolerance);
    if (baseBox.IsOut(toolBox)) {
        return true;
    }
    const Classifiers toolSolids(tools, tolerance);
    const Classifiers baseSolids({base}, tolerance);
    if (toolSolids.solids.empty() || baseSolids.solids.empty()) {
        return false;
    }
    for (const gp_Pnt& point : surfacePoints(base)) {
        if (toolSolids.holds(point, /*strictly=*/true)) {
            return false;
        }
    }
    for (const TopoDS_Shape& tool : tools) {
        for (const gp_Pnt& point : surfacePoints(tool)) {
            if (baseSolids.holds(point, /*strictly=*/true)) {
                return false;
            }
        }
    }
    auto innerIn = [tolerance](const TopoDS_Shape& shape, const Classifiers& other) {
        for (const TopoDS_Shape& solid : solidsOf(shape)) {
            gp_Pnt inner;
            if (!innerPoint(solid, tolerance, inner) || other.holds(inner)) {
                return true;
            }
        }
        return false;
    };
    if (innerIn(base, toolSolids)) {
        return false;
    }
    return std::ranges::none_of(tools, [&](const TopoDS_Shape& tool) {
        return innerIn(tool, baseSolids);
    });
}

/// The confirmation's tolerance: the feature's fuzzy value where set, else the base's largest
/// vertex tolerance, never below Precision::Confusion() (sk1065 4)
double endTolerance(const Feature& feature, const TopoDS_Shape& base)
{
    double tolerance = Precision::Confusion();
    if (auto fuzzy = dynamic_cast<App::PropertyFloat*>(feature.getPropertyByName("FuzzyTolerance"));
        fuzzy && fuzzy->getValue() > 0.0) {
        return std::max(tolerance, fuzzy->getValue());
    }
    for (TopExp_Explorer it(base, TopAbs_VERTEX); it.More(); it.Next()) {
        tolerance = std::max(tolerance, BRep_Tool::Tolerance(TopoDS::Vertex(it.Current())));
    }
    return tolerance;
}

// The features whose results the test hook empties (ops#1065 tests); by address only
std::mutex emptiedMutex;
std::unordered_set<const App::DocumentObject*> emptied;

bool emptiedByTest(const App::DocumentObject* feature)
{
    std::scoped_lock guard(emptiedMutex);
    return !emptied.empty() && emptied.count(feature) != 0;
}

/// Empty when the result passes, else what is wrong. \a lastVouched: the result this feature's
/// last recompute vouched for; the same result again needs no check.  whole: set when it passes
/// with every face of the result checked (a feature with no base, kernel-9)
std::string checkResult(
    Feature& feature,
    bool inputsValid,
    const TopoDS_Shape& lastVouched,
    bool& whole,
    PostCondition::Observed& observed
)
{
    whole = false;
    TopoDS_Shape result = feature.Shape.getShape().getShape();
    if (result.IsNull() || TopExp_Explorer(result, TopAbs_SOLID).More() == Standard_False) {
        // Judged before this, whatever CheckResults says: an ended part, or a base with no solid
        // (Feature::settleNoSolid(), ops#1065)
        return {};
    }
    if (inputsValid && !lastVouched.IsNull() && result.IsEqual(lastVouched)) {
        return {};
    }
    TopoDS_Shape base = feature.getBaseTopoShape(true).getShape();

    TopoDS_Shape checked = result;
    if (auto note = refineNotes.find(&feature); note != refineNotes.end()) {
        // The refine rebuilds faces it doesn't merge: the shape it started from has the base's
        const RefineNote& refine = note->second;
        if (!refine.before.IsNull() && refine.after.TShape() == result.TShape()) {
            checked = refine.before.Moved(result.Location() * refine.after.Location().Inverted());
        }
        else if (!refine.before.IsNull()) {
            // The solid taken out of the refine's result (getSolid): the one solid before it
            auto onlySolid = [](const TopoDS_Shape& shape) {
                TopoDS_Shape found;
                int count = 0;
                for (TopExp_Explorer it(shape, TopAbs_SOLID); it.More(); it.Next(), ++count) {
                    found = it.Current();
                }
                return count == 1 ? found : TopoDS_Shape();
            };
            const TopoDS_Shape after = onlySolid(refine.after);
            const TopoDS_Shape before = onlySolid(refine.before);
            if (!after.IsNull() && !before.IsNull() && after.TShape() == result.TShape()) {
                checked = before.Moved(result.Location() * after.Location().Inverted());
            }
        }
        refineNotes.erase(note);
    }

    // What changed, from the topology alone (the TShapes, orientations and locations, which the
    // redraw's meshing doesn't touch), on this thread: about a microsecond per face
    FaceMap baseFaces;
    FaceMap resultFaces;
    if (!base.IsNull()) {
        collectFaces(base, baseFaces);
    }
    collectFaces(checked, resultFaces);
    // Where the base may have been repaired, every face is checked and the base's volume says
    // nothing about the result's (the repair changed it). A base the feature vouches for
    // (booleanInputCheck() Tools) was valid and is not repaired: only a tool was, the base's
    // faces and volume are the result's starting point, and the diff and its direction check
    // apply (kernel-6, debt (a)). An invalid base nobody vouches for (an imported one) still
    // gets no direction check. (A dress-up has no boolean: its flag says nothing)
    const bool allFaces = !inputsValid && !base.IsNull() && !feature.isDerivedFrom<DressUp>()
        && feature.booleanInputCheck() == Part::BooleanInputCheck::All;
    BRep_Builder builder;
    TopoDS_Compound made;
    TopoDS_Compound removed;
    TopoDS_Compound faces;
    TopoDS_Compound solids;
    builder.MakeCompound(made);
    builder.MakeCompound(removed);
    builder.MakeCompound(faces);
    builder.MakeCompound(solids);
    TopTools_IndexedMapOfShape changed;
    for (const auto& [tshape, face] : resultFaces) {
        if (!containsFace(baseFaces, face)) {
            builder.Add(made, face);
            changed.Add(face);
        }
    }
    for (const auto& [tshape, face] : baseFaces) {
        if (!containsFace(resultFaces, face)) {
            builder.Add(removed, face);
        }
    }
    TopoDS_Compound cycleMade;
    TopoDS_Compound cycleRemoved;
    const bool unmerged = unmergedCycle(made, removed, cycleMade, cycleRemoved);
    // The post-conditions read the same diff (PostCondition.h, report-only)
    observed.fresh = true;
    observed.base = base;
    observed.checked = checked;
    observed.made = made;
    const bool roundsOrChamfers = feature.isDerivedFrom<Fillet>() || feature.isDerivedFrom<Chamfer>();
    // A fillet's and a chamfer's whole result is checked where they are built
    // A face a Boolean's input check found valid in this recompute is skipped, and counted as
    // checked (ops#1463 B, notes/boolean-speed-1463-design.md): here, before the copy, whose
    // TShapes never match
    const auto validFacesMode = Part::KernelBudget::validFacesMode();
    const bool skipNoted = validFacesMode != Part::KernelBudget::ValidFacesMode::Off;
    TopoDS_Compound skipped;
    builder.MakeCompound(skipped);
    int skippedCount = 0;
    if (!roundsOrChamfers) {
        for (const auto& [tshape, face] : resultFaces) {
            if (allFaces || changed.Contains(face)) {
                if (skipNoted && Part::KernelBudget::notedValid(face)) {
                    ++skippedCount;
                    if (validFacesMode == Part::KernelBudget::ValidFacesMode::Verify) {
                        builder.Add(skipped, face);
                    }
                    continue;
                }
                builder.Add(faces, face);
            }
        }
    }
    Part::KernelBudget::stepCount("check.facesSkipped", skippedCount);
    int solidCount = 0;
    for (TopExp_Explorer it(checked, TopAbs_SOLID); it.More(); it.Next()) {
        ++solidCount;
    }
    std::string shellProblem;
    for (TopExp_Explorer solid(checked, TopAbs_SOLID); solid.More(); solid.Next()) {
        bool touchedSolid = false;
        for (TopExp_Explorer it(solid.Current(), TopAbs_SHELL); it.More(); it.Next()) {
            bool touched = allFaces;
            for (TopExp_Explorer face(it.Current(), TopAbs_FACE); face.More() && !touched;
                 face.Next()) {
                touched = changed.Contains(face.Current());
            }
            if (!touched) {
                continue;
            }
            touchedSolid = true;
            // The shell's checks read its topology (and seams' pcurves): here, not on a copy
            if (!roundsOrChamfers && shellProblem.empty()) {
                BRepCheck_Shell shell(TopoDS::Shell(it.Current()));
                if (shell.Closed() != BRepCheck_NoError) {
                    shellProblem = "a shell is open";
                }
                else if (!Part::KernelBudget::orientedConsistently(
                             shell, TopoDS::Shell(it.Current()))) {
                    shellProblem = "a shell's faces are not oriented consistently";
                }
            }
        }
        if (touchedSolid && solidCount > 1 && !allFaces) {
            builder.Add(solids, solid.Current());
        }
    }

    auto check = std::make_shared<Check>();
    check->oneSolid = solidCount == 1 && !allFaces;
    if (allFaces) {
        // Each solid's volume on its own: the base's says nothing here
        for (TopExp_Explorer it(checked, TopAbs_SOLID); it.More(); it.Next()) {
            builder.Add(solids, it.Current());
        }
    }
    double baseVolume = 0.0;
    const bool baseVolumeKnown = base.IsNull() || knownVolume(base, baseVolume);
    check->baseVolume = baseVolume;
    // Exact copies of all in one, so that the TShapes they share stay shared, and an abandoned
    // check reads nothing the document changes (the pass-through's redraw meshes the base's shapes)
    {
        TopoDS_Compound all;
        builder.MakeCompound(all);
        builder.Add(all, made);
        builder.Add(all, removed);
        builder.Add(all, faces);
        builder.Add(all, skipped);
        builder.Add(all, solids);
        if (unmerged) {
            builder.Add(all, cycleMade);
            builder.Add(all, cycleRemoved);
        }
        if (!baseVolumeKnown) {
            builder.Add(all, base);
        }
        const TopoDS_Shape copied = Part::KernelBudget::exactCopy(all);
        TopoDS_Iterator copies(copied);
        check->made = copies.Value();
        copies.Next();
        check->removed = copies.Value();
        copies.Next();
        check->faces = copies.Value();
        copies.Next();
        check->skipped = copies.Value();
        copies.Next();
        check->solids = copies.Value();
        copies.Next();
        if (unmerged) {
            check->unmerged = true;
            check->cycleMade = copies.Value();
            copies.Next();
            check->cycleRemoved = copies.Value();
            copies.Next();
        }
        if (copies.More()) {
            check->base = copies.Value();
        }
    }
    // Stopped by the limit, the feature fails: an unchecked result never passes (kernel layer
    // step 2; it was skipped with a warning, kernel-4)
    if (!Part::KernelBudget::runOptional("The check of the result", [check](const Message_ProgressRange&) {
            check->run();
        })) {
        return "The check of the result did not finish: the feature took longer than "
            + number(Part::KernelBudget::limit())
            + " s, the time limit for one feature's geometry (Part preference GeometryTimeLimit)"
            + notBuilt;
    }
    // The skipped faces count as checked: an error's "N of the M faces" reads the same (ops#1463 B)
    check->facesChecked += skippedCount;
    if (check->skippedInvalid > 0) {
        // verify: the check's own answer stands
        Base::Console().error(
            "valid input faces: %d of the %d faces %s skipped are invalid\n",
            check->skippedInvalid,
            skippedCount,
            feature.getFullName().c_str()
        );
        check->facesInvalid += check->skippedInvalid;
    }

    const double before = check->baseVolume;
    double after = check->baseVolume + check->change;
    // A solid of no volume: of less than a billionth of its own bounding box
    constexpr double noVolume = 1e-9;
    if (check->baseHasSolid && check->baseWorstSolid <= noVolume) {
        std::string baseName = "its base";
        if (auto object = feature.getBaseObject(true)) {
            baseName = std::string("its base (") + object->Label.getValue() + ")";
        }
        return "The part this feature starts from, " + baseName
            + ", is a solid with no volume or turned inside out" + notBuilt;
    }
    const double scale = std::max({1.0, std::abs(before), std::abs(after)});
    if (check->hasChangedSolid && check->worstSolid <= noVolume) {
        return "The geometry kernel built a solid with no volume or turned inside out (volume "
            + number(check->worstSolidVolume) + ")" + notBuilt;
    }
    const double tolerance = 1e-5 * scale;
    if (!base.IsNull() && !allFaces) {
        const Direction direction = directionOf(feature);
        auto wrongWay = [&](double change) {
            return (direction == Direction::Grows && change < -tolerance)
                || (direction == Direction::Shrinks && change > tolerance);
        };
        // Refused only by the adaptive integration's change: the default's can be off by more than
        // the tolerance (preciseChange()). Stopped by the limit, the default's change stands
        if (wrongWay(check->change)) {
            auto precise = std::make_shared<double>(check->change);
            if (Part::KernelBudget::runOptional(
                    "The check of the result's volume",
                    [check, precise](const Message_ProgressRange&) {
                        *precise = check->preciseChange();
                    }
                )) {
                check->change = *precise;
                after = check->baseVolume + check->change;
            }
        }
        switch (direction) {
            case Direction::Grows:
                if (check->change < -tolerance) {
                    return "The geometry kernel's result is wrong: adding material made the part "
                           "smaller (volume "
                        + number(before) + " to " + number(after) + ")" + notBuilt;
                }
                break;
            case Direction::Shrinks:
                if (check->change > tolerance) {
                    return "The geometry kernel's result is wrong: removing material made the part "
                           "larger (volume "
                        + number(before) + " to " + number(after) + ")" + notBuilt;
                }
                break;
            case Direction::None:
                break;
        }
    }
    if (check->facesInvalid > 0) {
        return "The geometry kernel built an invalid shape: " + std::to_string(check->facesInvalid)
            + " of the " + std::to_string(check->facesChecked)
            + (allFaces ? " faces" : " faces it made or changed") + " fail the shape check"
            + notBuilt;
    }
    if (!shellProblem.empty()) {
        return "The geometry kernel built an invalid shape: " + shellProblem + notBuilt;
    }
    if (!allFaces) {
        rememberVolume(result, after);
    }
    if (!base.IsNull() && !allFaces) {
        observed.volumeKnown = true;
        observed.change = check->change;
        observed.after = after;
    }
    whole = base.IsNull() && !roundsOrChamfers && checked.IsEqual(result);
    return {};
}
}  // namespace

void ResultCheck::noteRefine(const Feature* feature, const TopoDS_Shape& before, const TopoDS_Shape& after)
{
    // Only a recompute's own refines are read; a preview's would stay (one per feature) until then
    if (feature && feature->isRecomputing()) {
        refineNotes[feature] = {before, after};
    }
}

ResultCheck::KeepRefineNote::KeepRefineNote(const Feature* feature)
    : feature(feature)
{
    if (auto note = refineNotes.find(feature); note != refineNotes.end()) {
        had = true;
        before = note->second.before;
        after = note->second.after;
    }
}

ResultCheck::KeepRefineNote::~KeepRefineNote()
{
    if (had) {
        refineNotes[feature] = {before, after};
    }
    else {
        refineNotes.erase(feature);
    }
}

void ResultCheck::stopIfPastTheLimit(const char* step)
{
    Part::KernelBudget::stopIfPastDeadline(step);
}

App::DocumentObjectExecReturn* Feature::recompute()
{
    failedElsewhere = false;
    budgetStopped = false;  // set again by this run's budget (ops#1491)
    DeletePart::setLocked(this, false);
    booleanInputsValid = false;
    // The result this recompute may find again: then its check has nothing new to read
    const TopoDS_Shape lastVouched = vouchedShape;
    vouchedShape.Nullify();
    // Held by the Body's roll-back bar (ops#127): not run on any path (also obj.recompute()); it
    // stays touched and runs when the bar passes it. Its end stays: enderOf() stops at the Tip,
    // and the end is back when the bar passes it (review pr1065-r1 F3)
    if (auto body = getFeatureBody(); body && body->holds(this)) {
        return App::DocumentObject::StdReturn;
    }
    // Set only where this recompute ends the part, below: every other path, its stops and
    // failures included, leaves the part to the features after it (ops#1065, sk1065 1)
    if (PartEnded.getValue()) {
        PartEnded.setValue(false);
    }
    forgetRemovalOperands();

    setMaterialToBodyMaterial();

    if (Suppressed.getValue()) {
        if (auto doc = getDocument()) {
            doc->clearWarning(this);  // it computes nothing of its own (ops#127)
        }
        // Before the shape: setting it solves the references to it, which judge by this state
        // (ops#549 PS)
        if (!_PassedThrough.getValue()) {
            _PassedThrough.setValue(true);
        }
        setFailurePassedThrough(false);
        // FreeCAD-CH ops#654 S2: an owner's shape stays empty, never its in-scope parts
        Shape.setValue(runsAsStudioOwner(this) ? TopoShape() : getBaseTopoShape(true));
        updateSuppressedShape();
        return App::DocumentObject::StdReturn;
    }

    SuppressedShape.setValue(TopoShape());
    // The output is the feature's own from here: a failure's pass-through, written after this
    // recompute if it fails, sets its own state then (ops#549 PT)
    if (_PassedThrough.getValue()) {
        _PassedThrough.setValue(false);
    }
    setFailurePassedThrough(false);

    // Its Body is merged into another part, at an earlier feature (FreeCAD-CH ops#325, design
    // 2.6): it doesn't reach the Merge. Checked here, as every path that adds or moves a solid
    // (a command, Python, a reorder, undo) ends here
    if (std::string why = Boolean::mergeLock(this); !why.empty()) {
        return new App::DocumentObjectExecReturn(why, this);
    }
    // A Merge-with-all step in a part that ended before it (ops#1065, sk1065 5): Onshape's Merge
    // with all takes the parts that exist. Valid, with nothing of its own; the Body stays empty
    const bool skipped = DeletePart::mergeAllSkip(this);
    DeletePart::setSkipped(this, skipped);
    if (skipped) {
        if (!Shape.getShape().isNull()) {
            Base::ObjectStatusLocker<App::ObjectStatus, App::DocumentObject> exe(App::Recompute, this);
            Shape.setValue(TopoShape());
        }
        return App::DocumentObject::StdReturn;
    }
    // After a Delete part in its Body, or reading a part deleted before it (ops#635)
    std::string lock = DeletePart::deleteLock(this);
    DeletePart::setLocked(this, !lock.empty());
    if (!lock.empty()) {
        return new App::DocumentObjectExecReturn(lock, this);
    }

    // An owner linking the part it changes, its own step or a later solid (ops#846): a cycle
    if (std::string ahead = studioLinkAhead(this); !ahead.empty()) {
        purgeTouched();
        return new App::DocumentObjectExecReturn(ahead, this);
    }

    const char* placer = nullptr;
    std::string where;
    if (placerElsewhere(&placer, &where)) {
        failedElsewhere = true;
        return new App::DocumentObjectExecReturn(
            std::string(placer) + " of this feature is in " + where + ", " + placedElsewhere
                + ": bind it with a Sub-Shape Binder",
            this
        );
    }

    // In a Body, an input in error fails the feature before it runs; the recompute's continuation
    // rule then passes its base shape through (ops#126). getFeatureBody() is the rule's own
    // membership test for a feature (FailureContinuation.cpp, bodyOf())
    if (getFeatureBody()) {
        std::string why;
        if (inputInError(this, why)) {
            // FreeCAD-CH (ops#640 round 8, J13): failed without running, as a document's stop
            // (Document::recompute()): nothing is pending, and it runs again when its input does
            purgeTouched();
            return new App::DocumentObjectExecReturn(why, this);
        }
    }
    refineNotes.erase(this);
    // The feature's execute and the check of its result share one deadline (kernel safety S1)
    Part::KernelBudget::Scope budget;
    // A Boolean's inputs' faces checked valid in execute, for the result check (ops#1463 B)
    Part::KernelBudget::ValidFacesScope validFaces;
    Part::KernelBudget::StepTimer executeStep("feature.execute");
    auto ret = Part::Feature::recompute();
    executeStep.stop();
    Part::KernelBudget::StepTimer settleStep("feature.settle");
    bool checkedWhole = false;
    // An empty result of a feature whose base has a solid (ops#1065): the part ends, or the kernel
    // lost it. Whatever CheckResults says: nothing with no solid stays Valid with a shape
    bool ends = false;
    if (ret == App::DocumentObject::StdReturn && getFeatureBody() && Body::isSolidFeature(this)
        && !isDerivedFrom<FeatureBase>() && !isDerivedFrom<DeletePart>()) {
        std::string why;
        try {
            if (emptiedByTest(this)) {
                TopoDS_Compound empty;
                BRep_Builder builder;
                builder.MakeCompound(empty);
                Base::ObjectStatusLocker<App::ObjectStatus, App::DocumentObject> exe(App::Recompute, this);
                Shape.setValue(makeTopoShape(empty));
            }
            why = settleNoSolid(ends);
        }
        catch (const Base::Exception& e) {
            why = e.what();
        }
        catch (const Standard_Failure& e) {
            why = std::string("The check of the result failed: ") + e.GetMessageString();
        }
        if (!why.empty()) {
            ends = false;
            ret = new App::DocumentObjectExecReturn(why, this);
        }
    }
    settleStep.stop();
    // The operands serve the settle only: a pattern's copies aren't kept with the document (F5)
    forgetRemovalOperands();
    // FreeCAD-CH kernel safety S2: a result the kernel got wrong fails here, at its feature. A
    // BaseFeature builds nothing: the first feature on it checks the base it passes on
    if (ret == App::DocumentObject::StdReturn && !ends && getFeatureBody()
        && Body::isSolidFeature(this) && !isDerivedFrom<FeatureBase>() && checkingResults()) {
        std::string why;
        PostCondition::Observed observed;
        try {
            ResultCheck::stopIfPastTheLimit("The check of the result");
            Part::KernelBudget::StepTimer checkStep("feature.checkResult");
            why = checkResult(*this, booleanInputsValid, lastVouched, checkedWhole, observed);
        }
        catch (const Base::Exception& e) {
            why = e.what();
        }
        catch (const Standard_Failure& e) {
            why = std::string("The check of the result failed: ") + e.GetMessageString();
        }
        if (!why.empty()) {
            ret = new App::DocumentObjectExecReturn(why, this);
        }
        else if (PostCondition::enabled()) {
            // Report-only: logged, never thrown, the result unchanged
            PostCondition::report(*this, observed);
        }
    }
    // A call the limit or Esc stopped fails the feature, whatever its code made of it (kernel-4)
    if (const std::string fired = budget.fired(); !fired.empty()) {
        budgetStopped = true;
        delete ret;
        ret = new App::DocumentObjectExecReturn(fired, this);
    }
    refineNotes.erase(this);
    // A result with every face checked, of a feature with no base, is vouched for as one made from
    // valid inputs is: the next feature's boolean doesn't check it again (kernel-9: a plate's two
    // faces with thousands of holes, checked once here, then again in the next cut's input check)
    if (ret == App::DocumentObject::StdReturn && (booleanInputsValid || checkedWhole)) {
        vouchedShape = Shape.getShape().getShape();
    }
    else if (ret != App::DocumentObject::StdReturn
             && (getFeatureBody() || runsAsStudioOwner(this))) {
        // FreeCAD-CH (ops#640 round 8, J13): it ran and failed, as Onshape's red feature: nothing
        // is pending (a recompute would fail it again); it runs again when an input changes. A
        // studio owner too (ops#654 S2)
        purgeTouched();
    }
    if (ret == App::DocumentObject::StdReturn && ends) {
        PartEnded.setValue(true);
    }
    return ret;
}

bool Feature::removalOperands(TopoShape& base, std::vector<TopoShape>& tools) const
{
    if (!removalTools.empty()) {
        base = removalBase;
        tools = removalTools;
        return !base.isNull();
    }
    // A FeatureAddSub's boolean: its base moved into its own frame and its tool, as its preview
    // takes them (FeatureAddSub::updatePreviewShape())
    auto addSub = freecad_cast<const FeatureAddSub*>(this);
    if (!addSub || addSub->AddSubShape.getShape().isNull()) {
        return false;
    }
    base = getBaseTopoShape(/*silent=*/true);
    if (base.isNull()) {
        return false;
    }
    base.move(getInverseLocation(base));
    tools = {addSub->AddSubShape.getShape()};
    return true;
}

void Feature::setTestEmptyResult(const App::DocumentObject* feature, bool on)
{
    std::scoped_lock guard(emptiedMutex);
    if (on) {
        emptied.insert(feature);
    }
    else {
        emptied.erase(feature);
    }
}

std::string Feature::settleNoSolid(bool& ends)
{
    ends = false;
    const TopoDS_Shape result = Shape.getShape().getShape();
    if (!result.IsNull() && TopExp_Explorer(result, TopAbs_SOLID).More()) {
        return {};
    }
    // A Boolean being set up, before its first tool, ran no boolean (review pr1065-r1 F2)
    if (auto boolean = freecad_cast<Boolean*>(this); boolean && boolean->Group.getValues().empty()) {
        return {};
    }
    TopoShape base;
    std::vector<TopoShape> tools;
    const bool known = removalOperands(base, tools);
    if (!known) {
        base = getBaseTopoShape(/*silent=*/true);
    }
    // The first feature, or a base passed through from a failed one: nothing to lose
    if (base.isNull() || !TopExp_Explorer(base.getShape(), TopAbs_SOLID).More()) {
        return {};
    }
    const EndKind kind = endKindOf(*this);
    if (known && kind != EndKind::None && !tools.empty()) {
        std::vector<TopoDS_Shape> toolShapes;
        for (const TopoShape& tool : tools) {
            if (!tool.isNull()) {
                toolShapes.push_back(tool.getShape());
            }
        }
        const double tolerance = endTolerance(*this, base.getShape());
        const bool confirmed = !toolShapes.empty()
            && (kind == EndKind::Remove ? toolsHoldBase(base.getShape(), toolShapes, tolerance)
                                        : toolsMissBase(base.getShape(), toolShapes, tolerance));
        if (confirmed) {
            // Inside the Recompute status, as execute() writes it (Body::writeStoppedShape(),
            // sk1065 7): nothing stays touched, and the empty shape doesn't move the Placement
            ends = true;
            Base::ObjectStatusLocker<App::ObjectStatus, App::DocumentObject> exe(App::Recompute, this);
            Shape.setValue(TopoShape());
            return {};
        }
    }
    return std::string("The geometry kernel lost the part: the result has no solid") + notBuilt;
}

App::DocumentObjectExecReturn* Feature::recomputePreview()
{
    updatePreviewShape();

    return StdReturn;
}

void Feature::setMaterialToBodyMaterial()
{
    auto body = getFeatureBody();
    if (body) {
        // Ensure the part has the same material as the body
        auto feature = dynamic_cast<Part::Feature*>(body);
        if (feature) {
            copyMaterial(feature);
        }
    }
}

void Feature::updateSuppressedShape()
{
    TopoShape res = makeTopoShape(false);
    TopoShape shape = Shape.getShape();
    shape.setPlacement(Base::Placement());
    std::vector<TopoShape> generated;
    if (!shape.isNull()) {
        unsigned count = shape.countSubShapes(TopAbs_FACE);
        for (unsigned i = 1; i <= count; ++i) {
            Data::MappedName mapped = shape.getMappedName(Data::IndexedName::fromConst("Face", i));
            if (mapped && shape.isElementGenerated(mapped)) {
                generated.push_back(shape.getSubTopoShape(TopAbs_FACE, i));
            }
        }
    }
    if (!generated.empty()) {
        res.makeElementCompound(generated);
        res.setPlacement(Placement.getValue());
    }
    SuppressedShape.setValue(res);
}

short Feature::mustExecute() const
{
    if (BaseFeature.isTouched()) {
        return 1;
    }
    // Moving another Body touches neither what this feature reads of it nor this feature: run
    // when the Bodies come apart, and again after that failure once they agree, also in a
    // reopened file (the error is saved with it), so the error clears (ops#308 F5). Only on that
    // failure: any other reran on every recompute (R2-2), and so did this one while the Bodies
    // stayed apart. Not when suppressed or held: then recompute() doesn't fail, and nothing
    // would ever settle (F6). No Body::onChanged(Placement) hook: a moved Body is itself touched,
    // so the next recompute asks here (ops#325); a container moved by an expression in the
    // middle of a recompute touches this when it asks to run (ContainerMoves.h, ops#342)
    if (!Suppressed.getValue() && !placerProperties().empty()) {
        auto moved = [this] {
            // It finds Bodies many times and changes nothing (ops#1303)
            Part::BodyBase::LookupScope scope;
            auto body = getFeatureBody();
            return body && !body->holds(this)
                && placerElsewhere() != (failedElsewhere && isError());
        };
        // The walk reads in-lists, groups and placements a recompute on another thread changes.
        // A recompute's own question (on this thread for any document, or the worker's) walks;
        // the GUI's Refresh poll walks only while the async worker recomputes nothing, in no
        // document, and holds it off meanwhile, else answers as if nothing moved (ops#352, as
        // ops#337's attachment poll)
        bool run = false;
        if (App::isRecomputingOnThisThread() || App::isRecomputeWorkerThread()) {
            run = moved();
        }
        else {
            App::runWhileRecomputeWorkerIdle([&] { run = moved(); });
        }
        if (run) {
            return 1;
        }
    }
    // A Delete part dragged across Bodies, rolled past, deleted or suppressed touches neither
    // this feature nor what it reads: run when its lock comes or goes (ops#635), as above
    if (!Suppressed.getValue()) {
        auto relocked = [this] {
            auto body = getFeatureBody();
            if (!body || body->holds(this)) {
                return false;
            }
            // A Merge-with-all step skipped in an ended part, or no longer (ops#1065); the two
            // questions share their lookups (ops#1303)
            DeletePart::LookupScope scope;
            return DeletePart::deleteLock(this).empty() == (DeletePart::wasLocked(this) && isError())
                || DeletePart::mergeAllSkip(this) != DeletePart::wasSkipped(this);
        };
        bool run = false;
        if (App::isRecomputingOnThisThread() || App::isRecomputeWorkerThread()) {
            run = relocked();
        }
        else {
            App::runWhileRecomputeWorkerIdle([&] { run = relocked(); });
        }
        if (run) {
            return 1;
        }
    }
    return Part::Feature::mustExecute();
}

void Feature::onDocumentRestored()
{
    // The error and its text are restored with the document, before this
    const char* why = isError() ? getDocument()->getErrorDescription(this) : nullptr;
    failedElsewhere = why && std::strstr(why, placedElsewhere);
    DeletePart::setLocked(this, DeletePart::isDeleteLock(why));
    // Every property is restored by now, the enders' PartEnded included (ops#1065)
    DeletePart::setSkipped(this, !isError() && DeletePart::mergeAllSkip(this));
    Part::Feature::onDocumentRestored();
}

TopoShape Feature::makeResultShape(const TopoShape& base) const
{
    if (getSelectedHistoryAlgorithm() == App::HistoryAlgorithm::V1) {
        return TopoShape(base.Tag, base.Hasher, base.getHistoryAlgorithm());
    }
    return makeTopoShape(false);
}

TopoShape Feature::getSolid(const TopoShape& shape) const
{
    if (shape.isNull()) {
        throw Part::NullShapeException("Null shape 1");
    }

    // If single solid rule is not enforced  we simply return the shape as is
    if (singleSolidRuleMode() != Feature::SingleSolidRuleMode::Enforced) {
        return shape;
    }

    int count = shape.countSubShapes(TopAbs_SOLID);
    if (count) {
        auto res = shape.getSubTopoShape(TopAbs_SOLID, 1);
        res.fixSolidOrientation();
        return res;
    }

    return shape;
}

void Feature::onBaseFeatureRerouted(
    App::DocumentObject* /*oldBase*/,
    App::DocumentObject* /*newBase*/,
    bool /*reorder*/
)
{}

namespace
{

/// Whether base's shape, as it stands, has an element of the mapped name
bool holdsName(const App::DocumentObject* base, const std::string& mapped)
{
    auto feature = freecad_cast<const Part::Feature*>(base);
    if (!feature || mapped.empty()) {
        return false;
    }
    const auto& shape = feature->Shape.getShape();
    if (shape.isNull()) {
        return false;
    }
    const std::string name = Data::ComplexGeoData::elementMapPrefix() + mapped;
    return static_cast<bool>(shape.getElementName(name.c_str()).index);
}

// The relink in a reference solver document (ops#7, Task 2 PR 6): the link moves to the new base
// with every reference marked missing, keeping its old mapped name (the shadow) and its saved
// fingerprint, and the solver then resolves them against the new base. An index name never
// carries over from one shape to another: a reference is found exactly by its name (a 1:1
// modified element keeps its incoming name, so an edge the old base only trimmed is the new
// base's full edge), by the solver's evidence, or it breaks with its candidates reported.
// Without the solver (ops#285) the references are found by their name only, as upstream's
// missing references are. Returns false, leaving the link as it is, if a reference has no mapped
// name or a sub-object path, as the name match does.
//
// With \a home (a dress-up's Base, ops#818) each reference also keeps what it was on the base it
// leaves, in its re-target record: that base, the element's mapped name and index, its
// fingerprint and its guess record. When the link comes back to that base the reference is
// written as it was there (as the re-target rule's restore, N1 3.2), unless the name it has now
// is an element of that base's shape as it stands: a move and its undo give the same references.
// The name it got on the base in between is carried back only when the first base has it (an
// element both leave alone, also after an edit the solver followed in between). Where the solver
// found it in between by geometry, that name is another element's history (a draft's edge on the
// boss before the draft), which the first base's shape doesn't hold. At a reorder the first base
// still has its shape from before, so a name it has only once it recomputes counts as not held,
// and the reference comes back as it was. A reference moved on again keeps the record of its
// first base. A repair, accepting a guess and a pick of another element end the record.
bool relinkAsMissing(
    App::PropertyLinkSub& link,
    const Part::TopoShape& oldShape,
    App::DocumentObject* newBase,
    bool solver,
    bool home = false
)
{
    const auto& oldSubs = link.getSubValues();
    const auto& oldShadows = link.getShadowSubs();
    const auto oldRecords = link.getElementRecords();
    const auto oldFingerprints = link.getElementFingerprints();
    App::DocumentObject* oldBase = link.getValue();
    std::vector<std::string> subs;
    std::vector<App::PropertyLinkBase::ShadowSub> shadows;
    std::vector<App::ElementRecords> records;
    std::vector<std::string> fingerprints;
    std::set<std::string> restored;
    for (std::size_t i = 0; i < oldSubs.size(); ++i) {
        const auto& sub = oldSubs[i];
        if (sub.empty()) {
            subs.emplace_back();
            shadows.emplace_back();
            records.emplace_back();
            fingerprints.emplace_back();
            continue;
        }
        if (Data::findElementName(sub.c_str()) != sub.c_str()) {
            return false;
        }
        std::string mapped;
        std::string index;
        if (i < oldShadows.size()) {
            mapped = App::bareMappedName(oldShadows[i].newName);
            const char* element = Data::findElementName(oldShadows[i].oldName.c_str());
            index = element ? element : "";
            if (Data::hasMissingElement(index.c_str())) {
                index.erase(0, std::strlen(Data::MISSING_PREFIX));
            }
        }
        if (mapped.empty() || index.empty()) {
            Data::MappedElement element = oldShape.getElementName(sub.c_str());
            mapped = element.name.toString();
            index = element.index ? element.index.toString() : std::string();
        }
        if (mapped.empty() || index.empty()) {
            return false;
        }
        App::ElementRecords record = i < oldRecords.size() ? oldRecords[i] : App::ElementRecords();
        std::string fingerprint = i < oldFingerprints.size() ? oldFingerprints[i] : std::string();
        if (home && newBase) {
            auto& was = record.retarget;
            // The base the record names, if it is still that object (ops#165)
            auto doc = newBase->getDocument();
            auto first = !was.empty() && doc ? doc->getObject(was.target.c_str()) : nullptr;
            if (first && !was.isTarget(first->getID())) {
                first = nullptr;
            }
            if (first == newBase && holdsName(newBase, mapped)) {
                // Back on the base it left, which has the name the reference has now
                was = App::RetargetRecord();
            }
            else if (first == newBase && !was.origName.empty() && !was.origIndex.empty()) {
                // Back on the base it left: the reference it was there
                mapped = was.origName;
                index = was.origIndex;
                fingerprint = was.origFp;
                App::ElementRecords back;
                back.guess = was.guess;
                record = std::move(back);
                // The pieces the solver expanded it to in between are one reference again
                if (!restored.insert(mapped + "." + index).second) {
                    continue;
                }
            }
            else if (first && first != newBase) {
                // Moved on: the record stays its first base's
            }
            else if (oldBase && oldBase->isAttachedToDocument()) {
                was = App::RetargetRecord();
                was.target = oldBase->getNameInDocument();
                was.targetId = oldBase->getID();
                was.origName = mapped;
                was.origIndex = index;
                was.origFp = fingerprint;
                was.guess = record.guess;
            }
            else {
                was = App::RetargetRecord();
            }
        }
        std::string missing = Data::MISSING_PREFIX + index;
        subs.push_back(missing);
        shadows.emplace_back(
            Data::ComplexGeoData::elementMapPrefix() + mapped + "." + index,
            missing
        );
        records.push_back(std::move(record));
        fingerprints.push_back(std::move(fingerprint));
    }
    link.setValue(newBase, std::move(subs), std::move(shadows));
    if (home) {
        // The setter passed the shadows on: the records and fingerprints are set beside them
        link.setElementRecords(std::move(records));
        // (every one: the setter pairs entries by position, and a restored reference without a
        // fingerprint must not keep the one measured on the base in between)
        for (std::size_t i = 0; i < fingerprints.size(); ++i) {
            link.setElementFingerprint(i, fingerprints[i]);
        }
    }
    // A new base that hasn't computed yet (insert at the roll-back bar, ops#127): its first shape
    // solves the references, since a missing reference is solved on every update of its target
    auto newFeature = freecad_cast<Part::Feature*>(newBase);
    if (newFeature && !newFeature->Shape.getShape().isNull()) {
        // A throw would leave a reorder half-written (fork PR 270 review, L4), as in Rule::solve
        try {
            if (solver) {
                App::solveElementReferences(newBase, {&link}, false, true);
            }
            else {
                link.updateElementReference(newBase, false, true);
            }
        }
        catch (Base::Exception& e) {
            FC_ERR(link.getFullName() << ": " << e.what());
        }
    }
    return true;
}

/// Whether obj comes after the link's owner in the owner's Body: a reorder moved it below
bool comesAfterOwner(const App::PropertyLinkSub& link, const App::DocumentObject* obj)
{
    auto owner = freecad_cast<App::DocumentObject*>(link.getContainer());
    auto body = owner ? Body::findBodyOf(owner) : nullptr;
    if (!body) {
        return false;
    }
    const auto& group = body->Group.getValues();
    auto ownerIt = std::ranges::find(group, owner);
    auto objIt = std::ranges::find(group, obj);
    return ownerIt != group.end() && objIt != group.end() && objIt > ownerIt;
}

// The relink without the solver (upstream's): every reference must match exactly one element of
// the new base by its name (V2) or its geometry (V1), or the link is left as it is. A name that
// matches several elements (a face the new base split in two) is no match: taking the first was
// a silent guess (fork PR 282 review, F3; ops#79's policy for the loose pass)
bool relinkByName(
    App::PropertyLinkSub& link,
    Part::Feature* oldFeature,
    Part::Feature* newFeature
)
{
    const auto& oldShape = oldFeature->Shape.getShape();
    const auto& newShape = newFeature->Shape.getShape();
    if (newShape.isNull()) {
        return false;
    }

    const auto& oldSubs = link.getSubValues();
    std::vector<std::string> newSubs;
    newSubs.reserve(oldSubs.size());

    const App::HistoryAlgorithm& selectedHistoryAlgorithm = oldFeature->getSelectedHistoryAlgorithm();

    for (const auto& sub : oldSubs) {
        if (sub.empty()) {
            newSubs.emplace_back();
            continue;
        }

        Data::MappedElement subMappedElement = oldShape.getElementName(sub.c_str());

        if (!subMappedElement.index) {
            return false;
        }

        std::pair<TopAbs_ShapeEnum, int> subDecodedIndexedName = Part::TopoShape::shapeTypeAndIndex(
            subMappedElement.index
        );
        if (subDecodedIndexedName.second <= 0) {
            return false;
        }

        auto oldSubShape = oldShape.getSubTopoShape(
            subDecodedIndexedName.first,
            subDecodedIndexedName.second,
            true
        );

        if (oldSubShape.isNull()) {
            return false;
        }

        std::vector<std::string> names;

        if (selectedHistoryAlgorithm == App::HistoryAlgorithm::V1) {
            auto matches = newShape.findSubShapesWithSharedVertex(
                oldSubShape,
                &names,
                Data::SearchOption::CheckGeometry
            );

            if (matches.size() != 1) {
                return false;
            }
        }
        else if (selectedHistoryAlgorithm == App::HistoryAlgorithm::V2) {
            std::vector<Data::MappedElement> foundNames
                = Part::Feature::findSimilarNames(subMappedElement.name, newShape);

            if (foundNames.size() == 1) {
                names.push_back(foundNames.front().name.toString());
            }
        }

        if (names.size() != 1) {
            return false;
        }

        newSubs.push_back(names.front());
    }

    link.setValue(newFeature, std::move(newSubs));
    return true;
}

}  // namespace

bool Feature::relinkToMatchingSubelements(
    App::PropertyLinkSub& link,
    App::DocumentObject* oldBase,
    App::DocumentObject* newBase,
    bool reorder
)
{
    if (!oldBase || link.getValue() != oldBase) {
        return false;
    }
    // A reorder that moved the old base below the owner (ops#285): left there, the link would
    // make a dependency cycle, which the reorder's cycle check doesn't see because it plans this
    // link on the new base (N1 3.5).
    const bool cycle = comesAfterOwner(link, oldBase);
    // Any other reorder (ops#291, PLAN decision 50): left on the old base, an earlier object, the
    // link would point at an object no longer before the owner in the chain, which a re-pick can't
    // tell from a link that works. A link left on an earlier object by an insert at the bar (N1
    // 2.2, decision 48) stays as it is.
    const bool follow = cycle || reorder;

    auto oldFeature = freecad_cast<Part::Feature*>(oldBase);
    auto newFeature = freecad_cast<Part::Feature*>(newBase);
    const Part::TopoShape oldShape = oldFeature ? oldFeature->Shape.getShape() : Part::TopoShape();
    const bool solver = link.inSolverDocument();
    // A dress-up's Base keeps what each reference was on the base it leaves (ops#818)
    auto dressUp = freecad_cast<DressUp*>(link.getContainer());
    const bool home = solver && dressUp && &dressUp->Base == &link;
    if (newFeature && !oldShape.isNull()) {
        if (solver) {
            // Also onto a new base without a shape yet (ops#127, N1 2.2)
            if (relinkAsMissing(link, oldShape, newBase, true, home)) {
                return true;
            }
        }
        else if (relinkByName(link, oldFeature, newFeature)) {
            return true;
        }
    }
    // A solver document's relink above needs the old base's shape: from an old base without one
    // (a feature that never computed) the names come from the link's shadows here too, or the link
    // stays on an object no longer before the owner (fork PR 282 round 2 verification, A)
    if (newFeature && follow && (!solver || oldShape.isNull())) {
        if (relinkAsMissing(link, oldShape, newBase, solver, home)) {
            // With its references missing; also from an old base without a shape (one that
            // failed), the names coming from the link's shadows (fork PR 282 review, F2). In a
            // reorder the new base still has its shape from before the reorder, which can hold
            // the owner's own result (a fillet's faces where its edge was): the name is looked up
            // again when the new base recomputes, and a reference found then resolves (an edge
            // the new base leaves alone); one that isn't makes the owner fail until it is
            // re-picked, its error naming the reference (a log line here: review F6)
            FC_LOG(link.getFullName() << ": moved by a reorder to " << newBase->getFullName());
            return true;
        }
    }
    // A solver document keeps its link outside a cycle, as before ops#291 (fork PR 282 review,
    // F1): its relink above fails only on a reference without a name to carry
    if (!cycle && (!follow || solver)) {
        return false;
    }
    // No new base (the owner is now the first solid), or a reference without a name to carry
    // (none in its shadow, and the old base has no shape to read it from): the link is cleared,
    // so the owner fails until it is re-picked (fork PR 270 review, M1 and L3)
    std::string subs;
    for (const auto& sub : link.getSubValues()) {
        subs += (subs.empty() ? "" : ", ") + sub;
    }
    FC_WARN(
        link.getFullName() << ": cleared its link to " << oldBase->getFullName() << " (" << subs
                           << (cycle ? "), which a reorder moved below it"
                                     : "), whose references a reorder couldn't carry")
    );
    link.setValue(nullptr);
    // A dress-up's BaseFeature follows its Base, so the clear has just nulled the BaseFeature the
    // reroute set: put the new base back, or the owner is off the chain and a re-pick doesn't
    // mend it (fork PR 270 round 1 verification)
    auto owner = freecad_cast<Feature*>(link.getContainer());
    if (newBase && owner && !owner->BaseFeature.getValue()) {
        owner->BaseFeature.setValue(newBase);
    }
    return true;
}

Feature::~Feature()
{
    // A new object at this address isn't emptied by an old test's hook (review pr1065-r1)
    setTestEmptyResult(this, false);
    if (countedEnded) {
        DeletePart::noteEnded(-1);
    }
}

void Feature::onChanged(const App::Property* prop)
{
    // Restore and undo set it too: the count follows the property, whoever sets it (ops#1065)
    if (prop == &PartEnded && PartEnded.getValue() != countedEnded) {
        countedEnded = PartEnded.getValue();
        DeletePart::noteEnded(countedEnded ? 1 : -1);
    }
    if (!this->isRestoring() && this->getDocument()
        && !this->getDocument()->isPerformingTransaction()) {
        // Setting BaseFeature doesn't reorder the Body (ops#77). Upstream had a reorder here that
        // never ran: it looked the base's index up into the feature's. Turned on, it would have
        // fired for nearly every new feature (the sketch between a feature and its base counts in
        // Group), and Body::insertObject would have listed the base twice.
        if (prop == &ShapeMaterial) {
            auto body = Body::findBodyOf(this);
            if (body) {
                if (body->ShapeMaterial.getValue().getUUID() != ShapeMaterial.getValue().getUUID()) {
                    body->ShapeMaterial.setValue(ShapeMaterial.getValue());
                }
            }
        }
        else if (prop == &Suppressed) {
            if (Suppressed.getValue()) {
                SuppressedPlacement = Placement.getValue();
                updateSuppressedShape();
            }
            else {
                Placement.setValue(SuppressedPlacement);
                SuppressedPlacement = Base::Placement();
            }
        }
    }
    // ops#524: a Placement set while recomputing runs ahead of the shape until the next shape
    // made (placedAheadOfShape()); the shape's own transform, set from it, isn't one
    if (prop == &Placement && isRecomputing()) {
        std::lock_guard<std::mutex> lock(placedAheadMutex);
        placedAhead.insert(this);
    }
    else if (prop == &Shape && placingShape != this) {
        std::lock_guard<std::mutex> lock(placedAheadMutex);
        placedAhead.erase(this);
    }
    const Feature* outer = placingShape;
    if (prop == &Placement) {
        placingShape = this;
    }
    try {
        Part::Feature::onChanged(prop);
    }
    catch (...) {
        placingShape = outer;
        throw;
    }
    placingShape = outer;
}

int Feature::countSolids(const TopoDS_Shape& shape, TopAbs_ShapeEnum type)
{
    int result = 0;
    if (shape.IsNull()) {
        return result;
    }
    TopExp_Explorer xp;
    xp.Init(shape, type);
    for (; xp.More(); xp.Next()) {
        result++;
    }
    return result;
}

TopoShape Feature::fixSolids(const TopoShape& solids)
{
    if (solids.isNull()) {
        return solids;
    }

    std::vector<TopoDS_Solid> fixSolids;

    TopExp_Explorer xp;
    xp.Init(solids.getShape(), TopAbs_SOLID);
    for (; xp.More(); xp.Next()) {
        TopoDS_Solid solid = TopoDS::Solid(xp.Current());
        BRepCheck_Solid bs(solid);
        if (bs.IsStatusOnShape(solid)) {
            const auto& listOfStatus = bs.StatusOnShape(solid);
            if (listOfStatus.Contains(BRepCheck_EnclosedRegion)) {
                fixSolids.emplace_back(solid);
            }
        }
    }

    if (fixSolids.empty()) {
        return solids;
    }

    TopoDS_Compound comp;
    TopoDS_Builder bb;
    bb.MakeCompound(comp);
    for (const TopoDS_Solid& it : fixSolids) {
        ShapeFix_Solid fix(it);
        fix.Perform();
        bb.Add(comp, fix.Solid());
    }

    TopoShape fixShape = makeTopoShape(comp);
    return fixShape;
}

bool Feature::isSingleSolidRuleSatisfied(const TopoDS_Shape& shape, TopAbs_ShapeEnum type)
{
    if (singleSolidRuleMode() == Feature::SingleSolidRuleMode::Disabled) {
        return true;
    }

    int solidCount = countSolids(shape, type);

    return solidCount <= 1;
}


Feature::SingleSolidRuleMode Feature::singleSolidRuleMode() const
{
    auto body = getFeatureBody();

    // When the feature is not part of an body (which should not happen) let's stay with the default
    if (!body) {
        // FreeCAD-CH ops#654 S2: an owner's tool may have several solids (one per region); its
        // steps keep each part one solid (FeatureApply)
        return runsAsStudioOwner(this) ? SingleSolidRuleMode::Disabled
                                       : SingleSolidRuleMode::Enforced;
    }

    auto areCompoundSolidsAllowed = body->AllowCompound.getValue();

    return areCompoundSolidsAllowed ? SingleSolidRuleMode::Disabled : SingleSolidRuleMode::Enforced;
}

const gp_Pnt Feature::getPointFromFace(const TopoDS_Face& f)
{
    if (!f.Infinite()) {
        TopExp_Explorer exp;
        exp.Init(f, TopAbs_VERTEX);
        if (exp.More()) {
            return BRep_Tool::Pnt(TopoDS::Vertex(exp.Current()));
        }
        // Else try the other method
    }

    // TODO: Other method, e.g. intersect X,Y,Z axis with the (unlimited?) face?
    // Or get a "corner" point if the face is limited?
    throw Base::NotImplementedError("getPointFromFace(): Not implemented yet for this case");
}

Part::Feature* Feature::getBaseObject(bool silent) const
{
    App::DocumentObject* BaseLink = BaseFeature.getValue();
    Part::Feature* BaseObject = nullptr;
    const char* err = nullptr;

    if (BaseLink) {
        if (BaseLink->isDerivedFrom<Part::Feature>()) {
            BaseObject = static_cast<Part::Feature*>(BaseLink);
        }
        if (!BaseObject) {
            err = "No base feature linked";
        }
    }
    else {
        err = "Base property not set";
    }

    // If the function not in silent mode throw the exception describing the error
    if (!silent && err) {
        throw Base::RuntimeError(err);
    }

    return BaseObject;
}

const TopoDS_Shape& Feature::getBaseShape() const
{
    const Part::Feature* BaseObject = getBaseObject();

    if (!BaseObject) {
        throw Base::ValueError("Base feature's shape is not defined");
    }

    if (BaseObject->isDerivedFrom<PartDesign::ShapeBinder>()
        || BaseObject->isDerivedFrom<PartDesign::SubShapeBinder>()) {
        throw Base::ValueError("Base shape of shape binder cannot be used");
    }

    const TopoDS_Shape& result = BaseObject->Shape.getValue();
    if (result.IsNull()) {
        throw Base::ValueError("Base feature's shape is invalid");
    }
    TopExp_Explorer xp(result, TopAbs_SOLID);
    if (!xp.More()) {
        throw Base::ValueError("Base feature's shape is not a solid");
    }

    return result;
}

Part::TopoShape Feature::getBaseTopoShape(bool silent) const
{
    Part::TopoShape result = makeTopoShape(false);

    // FreeCAD-CH ops#654 S2: an owner's base is its in-scope parts at its place in the history
    // (Through all, the Up-to modes, the preview), one compound child per part, in its
    // container's frame as a Body member's base is in its Body's
    if (runsAsStudioOwner(this)) {
        Part::TopoShape scope = studioScopeBaseAt(this);
        if (scope.isNull()) {
            if (!silent) {
                throw Base::ValueError(
                    "No part in this studio feature's scope has a solid before it"
                );
            }
            return result;
        }
        const Base::Placement container = globalPlacement() * Placement.getValue().inverse();
        scope.transformShape(container.inverse().toMatrix(), false, true);
        return scope;
    }

    const Part::Feature* BaseObject = getBaseObject(silent);
    if (!BaseObject) {
        return result;
    }

    if (BaseObject != BaseFeature.getValue()) {
        if (BaseObject->isDerivedFrom<PartDesign::ShapeBinder>()
            || BaseObject->isDerivedFrom<PartDesign::SubShapeBinder>()) {
            if (silent) {
                return result;
            }
            throw Base::ValueError("Base shape of shape binder cannot be used");
        }
    }

    result = BaseObject->Shape.getShape();
    if (!silent) {
        if (result.isNull()) {
            throw Base::ValueError("Base feature's TopoShape is invalid");
        }
        if (!result.hasSubShape(TopAbs_SOLID)) {
            throw Base::ValueError("Base feature's shape is not a solid");
        }
    }
    else if (!result.hasSubShape(TopAbs_SOLID)) {
        result.setShape(TopoDS_Shape());
    }
    return result;
}

namespace
{
/// Whether two locations are the same transform: the translations within Confusion, the rotation
/// parts within Angular
bool isSameTransform(const TopLoc_Location& a, const TopLoc_Location& b)
{
    const gp_Trsf& ta = a.Transformation();
    const gp_Trsf& tb = b.Transformation();
    for (int row = 1; row <= 3; ++row) {
        for (int col = 1; col <= 4; ++col) {
            const double tolerance = col == 4 ? Precision::Confusion() : Precision::Angular();
            if (std::abs(ta.Value(row, col) - tb.Value(row, col)) > tolerance) {
                return false;
            }
        }
    }
    return true;
}
}  // namespace

TopLoc_Location Feature::getInverseLocation(const TopoShape& base) const
{
    TopLoc_Location location = getLocation();
    if (!base.isNull() && isSameTransform(base.getShape().Location(), location)) {
        return base.getShape().Location().Inverted();
    }
    return location.Inverted();
}

Part::BooleanInputCheck Feature::booleanInputCheck() const
{
    // Evidence, not the feature's type: the base is vouched for only while its Shape is the one
    // its own boolean made from inputs that were all valid as given. A boolean of valid inputs
    // can still give an invalid output; upstream checks no input at all.
    const auto base = freecad_cast<const Feature*>(getBaseObject(true));
    if (base && base->isValid() && !base->vouchedShape.IsNull()
        && base->Shape.getShape().getShape().IsPartner(base->vouchedShape)) {
        return Part::BooleanInputCheck::Tools;
    }
    return Part::BooleanInputCheck::All;
}

Part::TopoShape Feature::getTopoShapeInLocalCoordinates(const App::DocumentObject* object) const
{
    if (!object) {
        return {};
    }

    auto body = getFeatureBody();
    const bool isSameBodyFeature = body && object->isDerivedFrom<PartDesign::Feature>()
        && PartDesign::Body::findBodyOf(object) == body;

    if (isSameBodyFeature) {
        return static_cast<const Part::Feature*>(object)->Shape.getShape();
    }

    Part::ShapeOptions options = Part::ShapeOption::ResolveLink;
    if (!body) {
        return Part::Feature::getTopoShape(object, options | Part::ShapeOption::Transform);
    }

    Base::Matrix4D shapePlacement;
    auto shape = Part::Feature::getTopoShape(object, options, nullptr, &shapePlacement);
    if (!shape.isNull()) {
        Base::Matrix4D placement = getDisplayedObjectPlacement(body).inverse().toMatrix();
        placement *= getDisplayedObjectPlacement(object).toMatrix();
        placement *= shapePlacement;
        shape.transformShape(placement, false, true);
    }
    return shape;
}

void Feature::getGeneratedShapes(
    std::vector<int>& faces,
    std::vector<int>& edges,
    std::vector<int>& vertices
) const
{
    static const auto addAllSubShapesToSet = [](const Part::TopoShape& shape,
                                                const Part::TopoShape& face,
                                                TopAbs_ShapeEnum type,
                                                std::set<int>& set) {
        for (auto& subShape : face.getSubShapes(type)) {
            if (int subShapeId = shape.findShape(subShape); subShapeId > 0) {
                set.insert(subShapeId);
            }
        }
    };

    Part::TopoShape shape = Shape.getShape();

    std::set<int> edgeSet;
    std::set<int> vertexSet;

    int count = shape.countSubShapes(TopAbs_FACE);

    for (int faceId = 1; faceId <= count; ++faceId) {
        if (Data::MappedName mapped = shape.getMappedName(Data::IndexedName::fromConst("Face", faceId));
            shape.isElementGenerated(mapped)) {
            faces.push_back(faceId);

            Part::TopoShape face = shape.getSubTopoShape(TopAbs_FACE, faceId);

            addAllSubShapesToSet(shape, face, TopAbs_EDGE, edgeSet);
            addAllSubShapesToSet(shape, face, TopAbs_VERTEX, vertexSet);
        }
    }

    std::ranges::copy(edgeSet, std::back_inserter(edges));
    std::ranges::copy(vertexSet, std::back_inserter(vertices));
}

void Feature::updatePreviewShape()
{
    // no-op
}

PyObject* Feature::getPyObject()
{
    if (PythonObject.is(Py::_None())) {
        // ref counter is set to 1
        PythonObject = Py::Object(new FeaturePy(this), true);
    }
    return Py::new_reference_to(PythonObject);
}

bool Feature::isDatum(const App::DocumentObject* feature)
{
    return feature->isDerivedFrom<App::DatumElement>() || feature->isDerivedFrom<Part::Datum>();
}

gp_Pln Feature::makePlnFromPlane(const App::DocumentObject* obj)
{
    const App::GeoFeature* plane = static_cast<const App::GeoFeature*>(obj);
    if (!plane) {
        throw Base::ValueError("Feature: Null object");
    }

    // In the body's coordinates: a datum element is placed in its coordinate system, the body's
    // Origin (at identity unless set from Python) or a coordinate system placed in the body
    // (ops#198). Not the global placement, which adds the body's own
    Base::Placement placement = plane->Placement.getValue();
    if (auto element = dynamic_cast<const App::DatumElement*>(obj)) {
        if (auto lcs = element->getLCS()) {
            placement = lcs->Placement.getValue() * placement;
        }
    }
    Base::Vector3d pos = placement.getPosition();
    Base::Rotation rot = placement.getRotation();
    Base::Vector3d normal(0, 0, 1);
    rot.multVec(normal, normal);
    return gp_Pln(gp_Pnt(pos.x, pos.y, pos.z), gp_Dir(normal.x, normal.y, normal.z));
}

// TODO: Toponaming April 2024 Deprecated in favor of TopoShape method.  Remove when possible.
TopoDS_Shape Feature::makeShapeFromPlane(const App::DocumentObject* obj)
{
    BRepBuilderAPI_MakeFace builder(makePlnFromPlane(obj));
    if (!builder.IsDone()) {
        throw Base::CADKernelError("Feature: Could not create shape from base plane");
    }

    return builder.Shape();
}

TopoShape Feature::makeTopoShapeFromPlane(const App::DocumentObject* obj)
{
    BRepBuilderAPI_MakeFace builder(makePlnFromPlane(obj));
    if (!builder.IsDone()) {
        throw Base::CADKernelError("Feature: Could not create shape from base plane");
    }

    return Feature::makeTopoShape(obj, builder.Shape(), 0, false);
}

Body* Feature::getFeatureBody() const
{

    auto body = freecad_cast<Body*>(_Body.getValue());
    if (body) {
        return body;
    }

    auto list = getInList();
    for (auto in : list) {
        if (in->isDerivedFrom<Body>() &&                // is Body?
            static_cast<Body*>(in)->hasObject(this)) {  // is part of this Body?

            return static_cast<Body*>(in);
        }
    }

    return nullptr;
}

App::DocumentObject* Feature::getSubObject(
    const char* subname,
    PyObject** pyObj,
    Base::Matrix4D* pmat,
    bool transform,
    int depth
) const
{
    if (subname && subname != Data::findElementName(subname)) {
        const char* dot = strchr(subname, '.');
        if (dot) {
            auto body = PartDesign::Body::findBodyOf(this);
            if (body) {
                auto feat = body->Group.findUsingMap(std::string(subname, dot));
                if (feat) {
                    Base::Matrix4D _mat;
                    if (!transform) {
                        // Normally the parent object is supposed to transform
                        // the sub-object using its own placement. So, if no
                        // transform is requested, (i.e. no parent
                        // transformation), we just need to NOT apply the
                        // transformation.
                        //
                        // But PartDesign features (including sketch) are
                        // supposed to be contained inside a body. It makes
                        // little sense to transform its sub-object. So if 'no
                        // transform' is requested, we need to actively apply
                        // an inverse transform.
                        _mat = Placement.getValue().inverse().toMatrix();
                        if (pmat) {
                            *pmat *= _mat;
                        }
                        else {
                            pmat = &_mat;
                        }
                    }
                    return feat->getSubObject(dot + 1, pyObj, pmat, true, depth + 1);
                }
            }
        }
    }
    return Part::Feature::getSubObject(subname, pyObj, pmat, transform, depth);
}


}  // namespace PartDesign

namespace App
{
/// @cond DOXERR
PROPERTY_SOURCE_TEMPLATE(PartDesign::FeaturePython, PartDesign::Feature)
template<>
const char* PartDesign::FeaturePython::getViewProviderName() const
{
    return "PartDesignGui::ViewProviderPython";
}
template<>
PyObject* PartDesign::FeaturePython::getPyObject()
{
    if (PythonObject.is(Py::_None())) {
        // ref counter is set to 1
        PythonObject = Py::Object(new FeaturePythonPyT<PartDesign::FeaturePy>(this), true);
    }
    return Py::new_reference_to(PythonObject);
}
/// @endcond

// explicit template instantiation
template class PartDesignExport FeaturePythonT<PartDesign::Feature>;
}  // namespace App
