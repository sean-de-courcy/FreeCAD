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


#include <map>
#include <memory>
#include <set>

#include <BRepExtrema_DistShapeShape.hxx>
#include <Precision.hxx>
#include <TopExp_Explorer.hxx>
#include <algorithm>
#include <utility>
#include <vector>
#include <Standard_Failure.hxx>


#include <App/FeaturePythonPyImp.h>
#include <Mod/Part/App/StepTimes.h>
#include <Mod/Part/App/modelRefine.h>
#include <Mod/Part/App/TopoShapeOpCode.h>
#include <GProp_GProps.hxx>
#include <BRepGProp.hxx>
#include <BRepAlgoAPI_Common.hxx>
#include <BRepBndLib.hxx>
#include <Bnd_Box.hxx>
#include <App/Document.h>
#include <App/Expression.h>
#include <App/ExpressionParser.h>
#include <App/ObjectIdentifier.h>

#include "Body.h"
#include "FeatureAddSub.h"
#include "FeatureDeletePart.h"
#include "FeaturePy.h"
#include "FeatureSketchBased.h"
#include "Pieces.h"
#include "StudioList.h"
#include "StudioOwner.h"

#include <Mod/Part/App/Tools.h>


using namespace PartDesign;

namespace PartDesign
{

extern bool getPDRefineModelParameter();
// StudioList.cpp (FreeCAD-CH ops#654 10.13; declared where used)
PartDesignExport std::string studioMergedAwayWhy(const App::DocumentObject* owner);

namespace
{
bool isOwn(const App::DocumentObject* obj, const App::Property* prop);
bool isCopied(const App::Property* prop);
}  // namespace

PROPERTY_SOURCE(PartDesign::FeatureAddSub, PartDesign::FeatureRefine)

FeatureAddSub::FeatureAddSub()
{
    ADD_PROPERTY(AddSubShape, (TopoDS_Shape()));
    ADD_PROPERTY_TYPE(Operation, (false), "Part Design", App::Prop_None, "Boolean operation to compute");
    Operation.setEnums({"Union", "Subtraction", "Common"});
    ADD_PROPERTY_TYPE(
        SiblingOf,
        (nullptr),
        "Part Design",
        App::Prop_None,
        "The cut this one follows: its parameters by expression, its links by copy (ops#325)"
    );
    // Hidden: the Result box sets them; hidden ones are each feature's own, never bound to a
    // primary's (isOwn)
    ADD_PROPERTY_TYPE(
        MergeWithAll,
        (false),
        "Part Design",
        App::Prop_Hidden,
        "Merge with all: the dialog merges every part the tool touches (ops#640)"
    );
    ADD_PROPERTY_TYPE(
        EmptyMergeScope,
        (false),
        "Part Design",
        App::Prop_Hidden,
        "An Add with no merge scope: with nothing before it in its part and Merge with all off, "
        "it fails 'No merge scope selected' (ops#640)"
    );
}


FeatureAddSub::Type FeatureAddSub::getAddSubType()
{
    return addSubType;
}

FeatureAddSub::BooleanOperation FeatureAddSub::getBooleanOperation()
{
    return booleanOperation;
}

void FeatureAddSub::defineAdditive()
{
    addSubType = FeatureAddSub::Type::Additive;
    Operation.setStatus(App::Property::Status::Hidden, true);
    Operation.setEnums({"Union"});
    Operation.setValue("Union");
}

void FeatureAddSub::defineSubtractive()
{
    addSubType = FeatureAddSub::Type::Subtractive;
    Operation.setStatus(App::Property::Status::Hidden, false);
    Operation.setEnums({"Subtraction", "Common"});
    Operation.setValue("Subtraction");
}

void FeatureAddSub::allowAllOperations()
{
    allOperations = true;
    Operation.setStatus(App::Property::Status::Hidden, false);
    // setEnums keeps the value by name
    Operation.setEnums({"Union", "Subtraction", "Common"});
}

void FeatureAddSub::onDocumentRestored()
{
    // The file's own list came back with the value (a custom enumeration is saved with its list);
    // the restore's purge clears what this touches
    if (allOperations && Operation.getEnum().maxValue() != 2) {
        allowAllOperations();
    }
    FeatureRefine::onDocumentRestored();
}

const char* FeatureAddSub::getBooleanMaker() const
{
    switch (booleanOperation) {
        case BooleanOperation::Subtraction:
            return Part::OpCodes::Cut;
        case BooleanOperation::Common:
            return Part::OpCodes::Common;
        default:
            return Part::OpCodes::Fuse;
    }
}

void FeatureAddSub::onChanged(const App::Property* property)
{
    if (property == &Operation) {
        const char* strOp = Operation.getValueAsString();
        if (strcmp(strOp, "Subtraction") == 0) {
            booleanOperation = BooleanOperation::Subtraction;
            addSubType = Type::Subtractive;
        }
        else if (strcmp(strOp, "Common") == 0) {
            booleanOperation = BooleanOperation::Common;
            addSubType = Type::Subtractive;
        }
        else {
            booleanOperation = BooleanOperation::Union;
            addSubType = Type::Additive;
        }
    }
    // A sibling checks its links against this one's when it recomputes, and no expression reads
    // a link, so no dependency runs it: a link changed here does (ops#325)
    if (isCopied(property) && !isRestoring() && getDocument() && !isOwn(this, property)) {
        for (FeatureAddSub* sibling : getSiblings()) {
            sibling->touch();
        }
    }

    Feature::onChanged(property);
}

short FeatureAddSub::mustExecute() const
{
    if (Refine.isTouched()) {
        return 1;
    }
    return PartDesign::Feature::mustExecute();
}

namespace
{
void syncSiblings(FeatureAddSub* feature);
}

App::DocumentObjectExecReturn* FeatureAddSub::recompute()
{
    auto body = getFeatureBody();
    // A primary gives its siblings its values before their expressions run: those run in their
    // own order, which a value that rewrites others (Hole's ThreadType) defeats (ops#325)
    syncSiblings(this);
    // A sibling whose links aren't its primary's fails until the primary is edited (ops#325)
    const bool runs = !Suppressed.getValue() && !(body && body->holds(this));
    if (runs) {
        if (std::string why = outOfStep(); !why.empty()) {
            // Failed before Feature::recompute(): the part it ended is no longer ended (ops#1065,
            // review pr1065-r1 F1)
            if (PartEnded.getValue()) {
                PartEnded.setValue(false);
            }
            return new App::DocumentObjectExecReturn(why, this);
        }
    }
    // FreeCAD-CH ops#654 S2: a studio feature outside every Body computes only its tool, and
    // fails when its scope resolves to no part at its place, as Onshape's (F2, F3: a pick of a
    // part gone or absorbed resolves to nothing, ignored beside a valid one)
    const bool owner = runsAsStudioOwner(this);
    if (owner && runs && studioScopeOf(this).empty()) {
        purgeTouched();  // as a failure that ran (Feature::recompute())
        // 10.13: a scope of parts merged away says by what (F3: it does not follow them)
        const std::string merged = studioMergedAwayWhy(this);
        return new App::DocumentObjectExecReturn(
            merged.empty() ? std::string("No merge scope selected")
                           : "No merge scope selected: " + merged,
            this
        );
    }
    App::DocumentObjectExecReturn* result = FeatureRefine::recompute();
    if (result == StdReturn && runs) {
        warnIfMissing();
    }
    // FreeCAD-CH ops#654 S2: an Add owner's region that touches none of its parts would be dropped
    // by every step. Onshape makes it a new part (H1a); until P6p it fails the whole feature
    if (result == StdReturn && runs && owner && addSubType == Type::Additive) {
        if (std::string why = studioAddLeftover(this); !why.empty()) {
            AddSubShape.setValue(TopoShape());  // no step applies a part of it
            purgeTouched();
            return new App::DocumentObjectExecReturn(why, this);
        }
    }
    // A subtractive feature with nothing before it cut nothing and returned its tool as material
    // (FreeCAD-CH ops#308 F8: a Body's first Pocket, e.g. on another Body's face, which T1 no
    // longer takes as a base). Checked after the run, so an input's error is reported first; the
    // failure passes the (empty) base through. Not when suppressed or held: those pass their
    // base through already.
    // An Add, Remove or Intersect with an empty merge scope and Merge with all off fails, as
    // Onshape's does: "No merge scope selected" (ops#640 rank 3a, hands-on checks R7(a) and R8).
    // A cut's scope is empty when nothing comes before it; an Add's only when it says so
    // (EmptyMergeScope), as otherwise it is a new part. The cut keeps F8's words after Onshape's.
    // An Add's empty scope is said before its run's failure for want of a solid to reach (round
    // 8, J20: an "Up to next" with nothing before it read "No faces found in this direction");
    // any other failure of the run keeps its words (review R8-4)
    const bool emptyAdd = EmptyMergeScope.getValue() && !MergeWithAll.getValue();
    const bool nothingToReach = result != StdReturn && result
        && (result->Why.find("No faces found in this direction") != std::string::npos
            || result->Why.find("Up to face: No face found") != std::string::npos);
    // A piece step (P6p) has nothing before it by design: it takes its piece as is
    const bool pieceStep = body && isPieceBody(body)
        && body->StudioMadeBy.getValue() == StudioOwner.getValue();
    // A Merge-with-all step in a part that ended before it has nothing to cut by design (ops#1065)
    const bool skippedStep = DeletePart::wasSkipped(this);
    if ((result == StdReturn || (emptyAdd && nothingToReach)) && runs && !owner && !pieceStep
        && !skippedStep
        && (addSubType == Type::Subtractive || emptyAdd) && getBaseTopoShape(true).isNull()) {
        if (result != StdReturn) {
            delete result;
        }
        constexpr const char* noScope = "No merge scope selected";
        if (addSubType == Type::Subtractive) {
            const std::string nothing =
                "Nothing to cut: a subtractive feature needs a solid before it in its Body, or a "
                "BaseFeature";
            return new App::DocumentObjectExecReturn(
                MergeWithAll.getValue() ? nothing : std::string(noScope) + ". " + nothing,
                this
            );
        }
        return new App::DocumentObjectExecReturn(noScope, this);
    }
    if (result != StdReturn || owner || booleanOperation != BooleanOperation::Common
        || Suppressed.getValue()
        || (body && body->holds(this))) {
        return result;
    }
    // A Common keeps only what its tool overlaps: in a base of several solids it removes the
    // ones the tool doesn't reach, whole, with no sign (FreeCAD-CH ops#308 T3). Counted here
    // for every subtractive feature: a base solid with no volume left in the result.
    try {
        const TopoShape base = getBaseTopoShape(true);
        const std::vector<TopoShape> solids = base.getSubTopoShapes(TopAbs_SOLID);
        const TopoDS_Shape& shape = Shape.getValue();
        if (solids.size() < 2) {
            return result;
        }
        Bnd_Box kept;
        if (!shape.IsNull()) {
            BRepBndLib::Add(shape, kept);
        }
        int gone = 0;
        for (const TopoShape& solid : solids) {
            Bnd_Box box;
            BRepBndLib::Add(solid.getShape(), box);
            double volume = 0;
            if (!shape.IsNull() && !kept.IsOut(box)) {
                BRepAlgoAPI_Common common(solid.getShape(), shape);
                if (!common.IsDone()) {
                    continue;  // unknown: not counted
                }
                GProp_GProps props;
                BRepGProp::VolumeProperties(common.Shape(), props);
                volume = props.Mass();
            }
            gone += volume <= Precision::Confusion() ? 1 : 0;
        }
        if (gone > 0) {
            const std::string text = "Common removed " + std::to_string(gone) + " of the "
                + std::to_string(solids.size())
                + " solids of its base entirely: those its tool doesn't overlap";
            if (auto doc = getDocument()) {
                const char* previous = doc->getWarningDescription(this);
                doc->setWarning(
                    this,
                    previous && *previous ? std::string(previous) + "\n" + text : text
                );
            }
        }
    }
    catch (const Standard_Failure&) {
    }
    catch (const Base::Exception&) {
    }
    return result;
}

void FeatureAddSub::getAddSubShape(Part::TopoShape& addShape, Part::TopoShape& subShape)
{
    if (addSubType == Type::Additive) {
        addShape = AddSubShape.getShape();
    }
    else {
        subShape = AddSubShape.getShape();
    }
}

void FeatureAddSub::updatePreviewShape()
{
    // FreeCAD-CH (ops#148, upstream issue 24326): a feature that fails has no preview. Its
    // AddSubShape is the last good one's (e.g. a Pad switched to "To last" with nothing below).
    if (isError()) {
        PreviewShape.setValue(TopoShape());
        return;
    }

    const auto notifyWarning = [](const QString& message) {
        Base::Console().translatedUserWarning(
            "Preview",
            tr("Failure while computing removed volume preview: %1").arg(message).toUtf8()
        );
    };

    // for subtractive shapes we want to also showcase removed volume, not only the tool
    if (getBooleanMaker() != Part::OpCodes::Fuse) {
        TopoShape base = getBaseTopoShape(true);
        base.move(getInverseLocation(base));
        const TopoShape& tool = AddSubShape.getShape();

        if (!tool.isEmpty()) {
            try {
                // Compute removed volume preview (for display)
                TopoShape common = makeTopoShape(false);
                common.makeElementBoolean(
                    Part::OpCodes::Common,
                    {base, tool},
                    "Preview",
                    Precision::Confusion()
                );

                // does CUT change volume?
                GProp_GProps propsBefore, propsAfter;
                BRepGProp::VolumeProperties(base.getShape(), propsBefore);

                TopoShape cut = makeTopoShape(false);
                cut.makeElementBoolean(
                    Part::OpCodes::Cut,
                    {base, tool},
                    "PreviewCheck",
                    Precision::Confusion()
                );

                BRepGProp::VolumeProperties(cut.getShape(), propsAfter);

                const double removed = propsBefore.Mass() - propsAfter.Mass();

                if (removed <= Precision::Confusion()) {
                    notifyWarning(
                        tr("Resulting shape is empty. That may indicate that no material will be "
                           "removed or a problem with the model.")
                    );
                }
                PreviewShape.setValue(common);
                return;
            }
            catch (Standard_Failure& e) {
                notifyWarning(QString::fromUtf8(e.GetMessageString()));
            }
            catch (Base::Exception& e) {
                notifyWarning(QString::fromStdString(e.what()));
            }
            PreviewShape.setValue(base);
            return;
        }
    }

    PreviewShape.setValue(AddSubShape.getShape());
}

// ------------------------------------------------------------------------------------------------
// Siblings (FreeCAD-CH ops#325, B+ Stage 1 3a)

namespace
{
// A property that is the feature's own, not shared with its siblings: its name, its place in its
// Body, its shapes and state, and whatever the user doesn't set
bool isOwn(const App::DocumentObject* obj, const App::Property* prop)
{
    static const std::set<std::string> own {
        "Label",
        "Label2",
        "ExpressionEngine",
        "Visibility",
        "Placement",
        "BaseFeature",
        "_Body",
        "SiblingOf",
        "Shape",
        "AddSubShape",
        "SuppressedShape",
        "Suppressed",
    };
    if (own.contains(prop->getName())) {
        return true;
    }
    // The type's flags only: a feature makes some read-only for a while (Pocket's UpToFace and
    // Length, by Type), and those must follow too, or switching the primary's Type later would
    // leave the sibling's unbound
    const short type = obj->getPropertyType(prop);
    return (type & (App::Prop_ReadOnly | App::Prop_Output | App::Prop_Transient | App::Prop_Hidden))
        || prop->testStatus(App::Property::Output) || prop->testStatus(App::Property::Transient);
}

// A link, copied to each sibling: expressions can't drive links
bool isCopied(const App::Property* prop)
{
    return prop->isDerivedFrom<App::PropertyLinkBase>();
}

// A value, bound to the primary's by expression (enumerations too)
bool isBound(const App::Property* prop)
{
    return prop->isDerivedFrom<App::PropertyBool>() || prop->isDerivedFrom<App::PropertyInteger>()
        || prop->isDerivedFrom<App::PropertyFloat>()
        || prop->isDerivedFrom<App::PropertyEnumeration>()
        || prop->isDerivedFrom<App::PropertyVector>();
}

// Whether two links name the same objects and elements. Not Property::isSame: for two links,
// PropertyLinkBase::isSame is always false
bool sameLinks(const App::Property* one, const App::Property* other)
{
    std::vector<App::DocumentObject*> objects;
    std::vector<App::DocumentObject*> otherObjects;
    std::vector<std::string> subs;
    std::vector<std::string> otherSubs;
    static_cast<const App::PropertyLinkBase*>(one)->getLinks(objects, true, &subs, false);
    static_cast<const App::PropertyLinkBase*>(other)
        ->getLinks(otherObjects, true, &otherSubs, false);
    return objects == otherObjects && subs == otherSubs;
}

// The properties of `obj` that its siblings share
std::vector<App::Property*> sharedProperties(const App::DocumentObject* obj)
{
    std::vector<App::Property*> props;
    obj->getPropertyList(props);
    std::erase_if(props, [obj](const App::Property* prop) {
        return isOwn(obj, prop) || !(isCopied(prop) || isBound(prop));
    });
    return props;
}

std::string label(const App::DocumentObject* obj)
{
    return obj->Label.getValue();
}

// Gives `sibling` the bound values of `primary`, in the primary's property order, until nothing
// changes. A value can rewrite others as it changes (Hole's ThreadType rewrites ThreadSize's list
// and value, and Diameter), and the expression engine sets them in its own order (ThreadSize
// before ThreadType), so a sibling left to its expressions could end on another size, or fail on
// one out of its list (ops#325, PR 304 round 1). An enumeration is pasted with its list.
void pasteBoundValues(const FeatureAddSub* primary, FeatureAddSub* sibling)
{
    const std::vector<App::Property*> shared = sharedProperties(primary);
    for (int pass = 0; pass < 4; ++pass) {
        bool changed = false;
        for (App::Property* prop : shared) {
            if (isCopied(prop)) {
                continue;
            }
            App::Property* mine = sibling->getPropertyByName(prop->getName());
            if (!mine || mine->getTypeId() != prop->getTypeId() || mine->isSame(*prop)) {
                continue;
            }
            std::unique_ptr<App::Property> copy(prop->Copy());
            mine->Paste(*copy);
            changed = true;
        }
        if (!changed) {
            return;
        }
    }
}

// The expression that binds a sibling's `prop` to the primary's, or an error: a primary whose
// name reads as something else (a unit, as "H") can't be named in an expression, and the file
// would keep the text
std::string boundExpression(const FeatureAddSub* primary, const App::Property* prop)
{
    const std::string text = std::string(primary->getNameInDocument()) + "." + prop->getName();
    try {
        App::ExpressionPtr expr(App::Expression::parse(primary, text));
        auto var = freecad_cast<App::VariableExpression*>(expr.get());
        if (var && var->getPath().getProperty() == prop) {
            return text;
        }
    }
    catch (const Base::Exception&) {
    }
    throw Base::ValueError(
        "Siblings: " + label(primary) + "'s name, " + primary->getNameInDocument()
        + ", can't be read in an expression; make the cut in a feature of another name"
    );
}

// The links of `user` besides those of its place in a Body's chain
bool linksBesidesChain(App::DocumentObject* user, const App::DocumentObject* target)
{
    auto feature = freecad_cast<Feature*>(user);
    std::vector<App::Property*> props;
    user->getPropertyList(props);
    std::vector<App::DocumentObject*> links;
    for (auto prop : props) {
        if (!isCopied(prop)
            || (feature && (prop == &feature->BaseFeature || prop == &feature->_Body))) {
            continue;
        }
        links.clear();
        static_cast<App::PropertyLinkBase*>(prop)->getLinks(links, /*all=*/true);
        if (std::ranges::find(links, target) != links.end()) {
            return true;
        }
    }
    return false;
}
}  // namespace

std::vector<FeatureAddSub*> FeatureAddSub::getSiblings() const
{
    std::vector<FeatureAddSub*> found;
    if (App::Document* doc = getDocument()) {
        for (auto obj : doc->getObjectsOfType(FeatureAddSub::getClassTypeId())) {
            auto feature = static_cast<FeatureAddSub*>(obj);
            if (feature->SiblingOf.getValue() == this) {
                found.push_back(feature);
            }
        }
    }
    return found;
}

App::DocumentObject* FeatureAddSub::siblingUser(const FeatureAddSub* sibling)
{
    Body* body = Body::findBodyOf(sibling);
    for (auto user : sibling->getInList()) {
        if (user != body && linksBesidesChain(user, sibling)) {
            return user;
        }
    }
    return nullptr;
}

std::vector<FeatureAddSub*> FeatureAddSub::makeSiblings(
    FeatureAddSub* primary,
    const std::vector<App::DocumentObject*>& bodies
)
{
    Body* body = primary ? Body::findBodyOf(primary) : nullptr;
    if (!body || primary->getAddSubType() != Type::Subtractive
        || !primary->isDerivedFrom<ProfileBased>()) {
        throw Base::ValueError(
            "Siblings: the primary must be a subtractive sketch-based feature in a body"
        );
    }
    if (primary->SiblingOf.getValue()) {
        throw Base::ValueError(
            "Siblings: " + label(primary) + " follows "
            + label(primary->SiblingOf.getValue()) + "; edit that one, or Unlink this one"
        );
    }
    std::vector<Body*> targets;
    for (auto obj : bodies) {
        auto target = freecad_cast<Body*>(obj);
        if (!target) {
            throw Base::ValueError(
                "Siblings: " + (obj ? label(obj) : std::string("None")) + " isn't a body"
            );
        }
        if (target == body) {
            throw Base::ValueError(
                "Siblings: " + label(target) + " is " + label(primary) + "'s own body"
            );
        }
        if (!Part::BodyBase::areStudioSiblings(body, target)) {
            throw Base::ValueError(
                "Siblings: " + label(target) + " isn't a part of " + label(body)
                + "'s studio (one container, placed alike)"
            );
        }
        if (std::ranges::find(targets, target) == targets.end()) {
            targets.push_back(target);
        }
    }

    // Refused before anything changes: a sibling to delete that something uses, and a new one in a
    // rolled-back part, which would land mid-history (the design's critic, point 10)
    std::map<Body*, FeatureAddSub*> existing;
    for (FeatureAddSub* sibling : primary->getSiblings()) {
        existing[Body::findBodyOf(sibling)] = sibling;
    }
    for (const auto& [part, sibling] : existing) {
        if (std::ranges::find(targets, part) != targets.end()) {
            continue;
        }
        if (App::DocumentObject* user = siblingUser(sibling)) {
            throw Base::ValueError(
                "Siblings: " + label(sibling) + " is used by " + label(user)
                + "; it stays until that changes"
            );
        }
    }
    for (Body* target : targets) {
        if (!existing.contains(target) && target->isRolledBack()) {
            throw Base::ValueError("Siblings: Roll " + label(target) + " to the end first");
        }
    }
    const std::vector<App::Property*> shared = sharedProperties(primary);
    std::map<const App::Property*, std::string> expressions;
    if (!targets.empty()) {
        for (App::Property* prop : shared) {
            if (!isCopied(prop)) {
                expressions[prop] = boundExpression(primary, prop);
            }
        }
    }

    App::Document* doc = primary->getDocument();
    for (const auto& [part, sibling] : existing) {
        if (std::ranges::find(targets, part) != targets.end()) {
            continue;
        }
        if (part) {
            part->removeObject(sibling);  // the next solid takes its base (Body::removeObject)
        }
        doc->removeObject(sibling->getNameInDocument());
    }

    std::vector<FeatureAddSub*> result;
    for (Body* target : targets) {
        FeatureAddSub* sibling = existing.contains(target) ? existing[target] : nullptr;
        if (!sibling) {
            sibling = static_cast<FeatureAddSub*>(
                doc->addObject(primary->getTypeId().getName(), primary->getNameInDocument())
            );
            target->addObject(sibling);
            sibling->Label.setValue(label(primary) + " (" + label(target) + ")");
            sibling->SiblingOf.setValue(primary);
        }
        pasteBoundValues(primary, sibling);
        for (App::Property* prop : shared) {
            App::Property* mine = sibling->getPropertyByName(prop->getName());
            if (!mine || mine->getTypeId() != prop->getTypeId()) {
                continue;
            }
            if (isCopied(prop)) {
                if (!sameLinks(mine, prop)) {
                    std::unique_ptr<App::Property> copy(prop->Copy());
                    mine->Paste(*copy);
                }
                continue;
            }
            App::ObjectIdentifier path(*mine);
            const std::string& text = expressions[prop];
            auto bound = sibling->getExpression(path).expression;
            if (!bound || bound->toString() != text) {
                sibling->setExpression(path, App::Expression::parse(sibling, text));
            }
        }
        result.push_back(sibling);
    }
    return result;
}

void FeatureAddSub::unlinkSibling()
{
    std::vector<App::Property*> props;
    getPropertyList(props);
    for (App::Property* prop : props) {
        if (isOwn(this, prop) || !isBound(prop)) {
            continue;
        }
        App::ObjectIdentifier path(*prop);
        if (getExpression(path).expression) {
            setExpression(path, nullptr);
        }
    }
    SiblingOf.setValue(nullptr);
}

namespace
{
// A sibling takes its primary's bound values; a primary gives them to its siblings
void syncSiblings(FeatureAddSub* feature)
{
    if (auto primary = freecad_cast<FeatureAddSub*>(feature->SiblingOf.getValue())) {
        pasteBoundValues(primary, feature);
        return;
    }
    for (FeatureAddSub* sibling : feature->getSiblings()) {
        pasteBoundValues(feature, sibling);
    }
}
}  // namespace

std::string FeatureAddSub::outOfStep() const
{
    auto primary = freecad_cast<FeatureAddSub*>(SiblingOf.getValue());
    if (!primary) {
        return {};
    }
    // A link changed from the property editor or Python, not through the primary's panel (the
    // design's critic, point 3); a value only if re-pasting it didn't settle (syncSiblings)
    for (App::Property* prop : sharedProperties(primary)) {
        App::Property* mine = getPropertyByName(prop->getName());
        if (!mine || mine->getTypeId() != prop->getTypeId()) {
            continue;
        }
        if (isCopied(prop) ? !sameLinks(mine, prop) : !mine->isSame(*prop)) {
            return std::string(prop->getName()) + " is out of step with " + label(primary)
                + ": edit " + label(primary) + " to re-sync, or Unlink this one";
        }
    }
    return {};
}

void FeatureAddSub::warnIfMissing()
{
    Body* body = getFeatureBody();
    if (!SiblingOf.getValue() || !body) {
        return;
    }
    try {
        // Both in the Body's frame: the tool is built in the feature's own
        const TopoShape base = getBaseTopoShape(true);
        TopoShape tool = AddSubShape.getShape();
        tool.setPlacement(Placement.getValue());
        if (base.isNull() || tool.isNull() || shapesTouch(tool.getShape(), base.getShape())) {
            return;
        }
        const std::string text = "doesn't touch " + label(body) + ": its cut misses the part";
        if (auto doc = getDocument()) {
            const char* previous = doc->getWarningDescription(this);
            doc->setWarning(
                this,
                previous && *previous ? std::string(previous) + "\n" + text : text
            );
        }
    }
    catch (const Standard_Failure&) {
    }
    catch (const Base::Exception&) {
    }
}

bool FeatureAddSub::shapesTouch(const TopoDS_Shape& tool, const TopoDS_Shape& part)
{
    if (tool.IsNull() || part.IsNull()) {
        return false;
    }
    Bnd_Box toolBox;
    Bnd_Box partBox;
    BRepBndLib::Add(tool, toolBox, /*useTriangulation=*/false);
    BRepBndLib::Add(part, partBox, /*useTriangulation=*/false);
    toolBox.Enlarge(Precision::Confusion());
    if (toolBox.IsOut(partBox)) {
        return false;
    }
    Part::KernelBudget::StepTimer step("touch.shapesTouch");
    return distanceWithinConfusion(tool, part);
}

namespace
{
// The (edge, face) pairs edgeMeetsFace() computes at most, both directions together: a miss (shapes
// apart, boxes overlapping) computes them and then the whole distance, so this bounds its extra cost
// (ops#870 review: tilted pocketed plates 1 mm apart took 17 s instead of 1.6 s without a budget)
constexpr int contactPairBudget = 256;

// Sub-shapes of @p shape of @p type with their boxes, the largest box first: a contact of two
// overlapping parts usually crosses their large faces and long edges, so it is met early
std::vector<std::pair<TopoDS_Shape, Bnd_Box>> boxedLargestFirst(const TopoDS_Shape& shape,
                                                                TopAbs_ShapeEnum type)
{
    std::vector<std::pair<TopoDS_Shape, Bnd_Box>> boxed;
    for (TopExp_Explorer it(shape, type); it.More(); it.Next()) {
        Bnd_Box box;
        BRepBndLib::Add(it.Current(), box, /*useTriangulation=*/false);
        box.Enlarge(Precision::Confusion());
        boxed.emplace_back(it.Current(), box);
    }
    std::stable_sort(boxed.begin(), boxed.end(), [](const auto& a, const auto& b) {
        const bool aVoid = a.second.IsVoid();
        const bool bVoid = b.second.IsVoid();
        if (aVoid || bVoid) {
            return !aVoid && bVoid;
        }
        return a.second.SquareExtent() > b.second.SquareExtent();
    });
    return boxed;
}

// Whether an edge of @p edges comes within Precision::Confusion() of a face of @p faces, pair by
// pair (boxes first), stopping at the first such pair or when @p budget pairs were computed. A
// pair's distance is one of the terms whose minimum BRepExtrema_DistShapeShape of the whole shapes
// returns, so a hit means the whole distance is within Confusion() too; no hit decides nothing
// (ops#870: the whole distance of a part with thousands of faces took minutes, its first contact
// pair a few milliseconds)
bool edgeMeetsFace(const TopoDS_Shape& edges, const TopoDS_Shape& faces, int& budget)
{
    const auto faceBoxes = boxedLargestFirst(faces, TopAbs_FACE);
    for (const auto& [edge, edgeBox] : boxedLargestFirst(edges, TopAbs_EDGE)) {
        for (const auto& [face, faceBox] : faceBoxes) {
            if (faceBox.IsOut(edgeBox)) {
                continue;
            }
            if (budget-- <= 0) {
                return false;
            }
            BRepExtrema_DistShapeShape distance(edge, face);
            if (distance.IsDone() && distance.Value() <= Precision::Confusion()) {
                return true;
            }
        }
    }
    return false;
}
}  // namespace

bool FeatureAddSub::distanceWithinConfusion(const TopoDS_Shape& one, const TopoDS_Shape& other)
{
    if (one.IsNull() || other.IsNull()) {
        return false;
    }
    Bnd_Box oneBox;
    Bnd_Box otherBox;
    BRepBndLib::Add(one, oneBox, /*useTriangulation=*/false);
    BRepBndLib::Add(other, otherBox, /*useTriangulation=*/false);
    oneBox.Enlarge(Precision::Confusion());
    int budget = contactPairBudget;
    Part::KernelBudget::StepTimer contactStep("touch.edgeMeetsFace");
    if (!oneBox.IsOut(otherBox)
        && (edgeMeetsFace(one, other, budget) || edgeMeetsFace(other, one, budget))) {
        return true;
    }
    contactStep.stop();
    Part::KernelBudget::StepTimer exactStep("touch.exactDistance");
    BRepExtrema_DistShapeShape distance(one, other);
    return distance.IsDone() && distance.Value() <= Precision::Confusion();
}

}  // namespace PartDesign

namespace App
{
/// @cond DOXERR
PROPERTY_SOURCE_TEMPLATE(PartDesign::FeatureAddSubPython, PartDesign::FeatureAddSub)
template<>
const char* PartDesign::FeatureAddSubPython::getViewProviderName() const
{
    return "PartDesignGui::ViewProviderPython";
}
template<>
PyObject* PartDesign::FeatureAddSubPython::getPyObject()
{
    if (PythonObject.is(Py::_None())) {
        // ref counter is set to 1
        PythonObject = Py::Object(new FeaturePythonPyT<PartDesign::FeaturePy>(this), true);
    }
    return Py::new_reference_to(PythonObject);
}
/// @endcond

// explicit template instantiation
template class PartDesignExport FeaturePythonT<PartDesign::FeatureAddSub>;
}  // namespace App


namespace PartDesign
{

PROPERTY_SOURCE(PartDesign::FeatureAdditivePython, PartDesign::FeatureAddSubPython)

FeatureAdditivePython::FeatureAdditivePython()
{
    defineAdditive();
}

FeatureAdditivePython::~FeatureAdditivePython() = default;


PROPERTY_SOURCE(PartDesign::FeatureSubtractivePython, PartDesign::FeatureAddSubPython)

FeatureSubtractivePython::FeatureSubtractivePython()
{
    defineSubtractive();
}

FeatureSubtractivePython::~FeatureSubtractivePython() = default;

}  // namespace PartDesign
