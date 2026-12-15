// SPDX-License-Identifier: LGPL-2.1-or-later

/***************************************************************************
 *   Copyright (c) 2008 Werner Mayer <wmayer[at]users.sourceforge.net>     *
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
#include <string_view>
#include <vector>

#include <Standard_Failure.hxx>

#include <QApplication>

#include <App/Document.h>
#include <App/ElementNamingUtils.h>
#include <Gui/Action.h>
#include <Gui/Application.h>
#include <Gui/Command.h>
#include <Gui/ForkKeymap.h>
#include <Gui/MDIView.h>
#include <Gui/MenuManager.h>
#include <Gui/Selection/Selection.h>
#include <Mod/Part/App/Attacher.h>
#include <Mod/Part/App/PartFeature.h>
#include <Mod/Part/App/TopoShape.h>
#include <Mod/Sketcher/App/SketchObject.h>
#include <Mod/PartDesign/App/Body.h>
#include <Mod/PartDesign/App/FeatureMultiTransform.h>

#include "FeatureRows.h"
#include "TaskReferences.h"
#include "Utils.h"
#include "Workbench.h"
#include "WorkflowManager.h"

using namespace PartDesignGui;

/// @namespace PartDesignGui @class Workbench
TYPESYSTEM_SOURCE(PartDesignGui::Workbench, Gui::StdWorkbench)

Workbench::Workbench() = default;

Workbench::~Workbench()
{
    WorkflowManager::destruct();
}

namespace
{

std::string_view subElementKind(const std::vector<Gui::SelectionSingleton::SelObj>& selection)
{
    std::string_view kind;
    for (const auto& sel : selection) {
        std::string_view sub = sel.SubName ? sel.SubName : "";
        std::string_view thisKind;
        if (sub.starts_with("Face")) {
            thisKind = "Face";
        }
        else if (sub.starts_with("Edge")) {
            thisKind = "Edge";
        }
        if (thisKind.empty() || sel.pObject != selection.front().pObject
            || (!kind.empty() && thisKind != kind)) {
            return {};
        }
        kind = thisKind;
    }
    return kind;
}

/// The Body PartDesign's commands act in: the active Body or, with none active, the document's
/// only Body, which they activate themselves (PartDesignGui::getBody with autoActivate); nullptr
/// where they would ask instead (a dialog)
PartDesign::Body* commandBody()
{
    if (PartDesign::Body* active = PartDesignGui::getBody(false, false)) {
        return active;
    }
    Gui::MDIView* view = Gui::Application::Instance->activeView();
    App::Document* doc = view ? view->getAppDocument() : nullptr;
    if (!doc) {
        return nullptr;
    }
    const auto bodies = doc->getObjectsOfType<PartDesign::Body>();
    return bodies.size() == 1 ? bodies.front() : nullptr;
}

/// Whether sub names a planar face of obj's shape: Sketch on face (PartDesign_NewSketch) refuses
/// the others
bool isPlanarFace(App::DocumentObject* obj, const char* sub)
{
    auto feature = freecad_cast<Part::Feature*>(obj);
    if (!feature || !sub || !*sub) {
        return false;
    }
    try {
        const Part::TopoShape face(feature->Shape.getShape().getSubShape(sub, /*silent=*/true));
        return !face.isNull() && face.isPlanar(Attacher::AttachEnginePlane::planarPrecision());
    }
    catch (const Base::Exception&) {
        return false;
    }
    catch (const Standard_Failure&) {
        return false;
    }
}

/// Whether every selected object is a Body or one of its features, all of one Body: Onshape's
/// Delete part deletes that Body (the fork's Delete part feature, ops#635)
bool selectionIsInOnePart(const std::vector<Gui::SelectionSingleton::SelObj>& selection)
{
    PartDesign::Body* part = nullptr;
    for (const auto& sel : selection) {
        App::DocumentObject* obj = sel.pObject;
        auto body = freecad_cast<PartDesign::Body*>(obj);
        if (!body) {
            body = PartDesignGui::getBodyFor(obj, false, false, true);
            if (!body || !body->hasObject(obj)) {
                return false;
            }
        }
        if (part && part != body) {
            return false;
        }
        part = body;
    }
    return part != nullptr;
}

}  // namespace

void Workbench::setupContextMenu(const char* recipient, Gui::MenuItem* item) const
{
    auto selection = Gui::Selection().getSelection();
    // FreeCAD-CH (ops#640): in the 3D view, under the fork's keymap, Onshape's menu: the body's
    // own entries (Move tip, the roll-back bar) go under a More submenu, which Gui::StdWorkbench
    // fills and puts last. Without the keymap the menu is FreeCAD's.
    const bool inView = strcmp(recipient, "View") == 0;
    const bool onshape = inView && Gui::ForkKeymap::isOnshape();
    Gui::MenuItem* more = nullptr;
    Gui::MenuItem* bodyItem = item;
    if (onshape) {
        more = new Gui::MenuItem;
        more->setCommand("More");
        bodyItem = more;
    }
    // Add move Tip Command
    if (!selection.empty()) {
        App::DocumentObject* feature = selection.front().pObject;
        PartDesign::Body* body = nullptr;

        body = PartDesignGui::getBodyFor(feature, false, false, true);
        // lote of assertion so feature should be marked as a tip
        if (selection.size() == 1 && feature && body
            && (feature->isDerivedFrom<PartDesign::Feature>()
                || (feature->isDerivedFrom<Part::Feature>()
                    && body->BaseFeature.getValue() == feature))) {
            *bodyItem << "PartDesign_MoveTip";
        }
        // The roll-back bar (ops#127): on a feature, sketch or datum of a body, and to the end
        // while the body is rolled back
        if (selection.size() == 1 && feature && body && body->hasObject(feature)) {
            *bodyItem << "PartDesign_RollTo";
        }
        // A selected Body is its own (getBodyFor finds no Body containing it)
        auto rollBody = body ? body : freecad_cast<PartDesign::Body*>(feature);
        if (selection.size() == 1 && rollBody && rollBody->isRolledBack()) {
            *bodyItem << "PartDesign_RollToEnd";
        }

        if (onshape && feature && Gui::Selection().hasPreselection()) {
            // Onshape's first entries, on an entity under the cursor (no preselection is empty
            // space) and only where the commands take the pick: Sketch on face on one planar
            // face, Fillet and Chamfer on faces or edges of a solid feature of any part, the
            // active Body or not (ops#640 rank 14: the dress-up goes into the pick's Body; a
            // sketch's edges would make a failing Fillet)
            const std::string_view kind = subElementKind(selection);
            PartDesign::Body* target = kind.empty() ? nullptr : commandBody();
            // Onshape's Edit <feature>... and Edit <sketch>... (GB16): the feature that made the
            // face, and its sketch, by name
            if (kind == "Face" && selection.size() == 1) {
                const std::string element = Data::oldElementName(selection.front().SubName);
                App::DocumentObject* creator = FeatureRows::creatorOf(feature, element.c_str());
                App::DocumentObject* sketch = FeatureRows::sketchOf(creator);
                auto& commands = Gui::Application::Instance->commandManager();
                // the shared action's text: the object's name in this menu, the command's own
                // text otherwise (toolbars, Customize)
                auto label = [&commands](const char* name, App::DocumentObject* obj) {
                    Gui::Command* command = commands.getCommandByName(name);
                    Gui::Action* action = command ? command->getAction() : nullptr;
                    if (action) {
                        action->setText(
                            obj ? QApplication::translate("Workbench", "Edit %1...")
                                      .arg(QString::fromUtf8(obj->Label.getValue()))
                                : QCoreApplication::translate(command->className(), command->getMenuText())
                        );
                    }
                };
                label("PartDesign_EditPickFeature", creator);
                label("PartDesign_EditPickSketch", sketch);
                if (creator) {
                    *item << "PartDesign_EditPickFeature";
                }
                if (sketch) {
                    *item << "PartDesign_EditPickSketch";
                }
            }
            // the sketch goes into target without a dialog: it holds the face's feature, or
            // (ops#325) the feature is a sibling part's of its studio
            if (kind == "Face" && selection.size() == 1 && target
                && (target->hasObject(feature) || PartDesignGui::isStudioSelection(target, feature))
                && isPlanarFace(feature, selection.front().SubName)) {
                // Onshape's New sketch... then Extrude... on a planar face (the face is the profile)
                *item << "PartDesign_NewSketch" << "PartDesign_Pad";
            }
            // body: the active Body when it holds the feature, else the feature's own
            if (!kind.empty() && body && body->hasObject(feature)
                && (feature->isDerivedFrom<PartDesign::Feature>()
                    || body->BaseFeature.getValue() == feature)) {
                *item << "PartDesign_Fillet" << "PartDesign_Chamfer";
            }
        }

        if (strcmp(recipient, "Tree") == 0) {
            // A guessed, partly resolved or broken reference (ops#127)
            if (selection.size() == 1 && TaskReferences::hasRows(feature)) {
                *item << "PartDesign_RepairReferences";
            }

            Gui::MDIView* activeView = Gui::Application::Instance->activeView();

            if (activeView) {
                if (feature && feature->isDerivedFrom<PartDesign::Body>()) {
                    *item << "Std_ToggleFreeze";
                }

                if (activeView->getAppDocument()->countObjectsOfType<PartDesign::Body>() > 0) {
                    bool addMoveFeature = true;
                    bool addMoveFeatureInTree = (body != nullptr);
                    for (auto sel : selection) {
                        // if at least one selected feature cannot be moved to a body
                        // disable the entry
                        if (addMoveFeature && !PartDesign::Body::isAllowed(sel.pObject)) {
                            addMoveFeature = false;
                        }
                        // if all at least one selected feature doesn't belong to the same body
                        // disable the menu entry
                        if (addMoveFeatureInTree && !body->hasObject(sel.pObject)) {
                            addMoveFeatureInTree = false;
                        }

                        if (!addMoveFeatureInTree && !addMoveFeature) {
                            break;
                        }
                    }
                    if (addMoveFeature) {
                        *item << "PartDesign_MoveFeature";
                    }
                    if (addMoveFeatureInTree) {
                        *item << "PartDesign_MoveFeatureInTree";
                    }
                }
            }
            if (Gui::Selection().countObjectsOfType<PartDesign::Transformed>()
                    - Gui::Selection().countObjectsOfType<PartDesign::MultiTransform>()
                == 1) {
                *item << "PartDesign_MultiTransform";
            }
        }
    }

    if (item->hasItems()) {
        *item << "Separator";
    }
    if (more) {
        if (more->hasItems()) {
            *item << more;
        }
        else {
            delete more;
        }
    }
    Gui::StdWorkbench::setupContextMenu(recipient, item);

    // Onshape's Hide all planes / Show all planes on empty space (ops#1398, GUI V2), after Show
    // parts: no preselection is empty space, as Gui::StdWorkbench decides
    if (onshape && !(Gui::Selection().hasPreselection() && !selection.empty())) {
        if (Gui::MenuItem* showParts = item->findItem("Std_ShowParts")) {
            Gui::MenuItem* before = item->afterItem(showParts);
            for (const char* name : {"PartDesign_HideAllPlanes", "PartDesign_ShowAllPlanes"}) {
                auto entry = new Gui::MenuItem;
                entry->setCommand(name);
                if (!before || !item->insertItem(before, entry)) {
                    item->appendItem(entry);
                }
            }
        }
    }

    // Onshape's Section view... on a face (GB16), after the Hide and Isolate group
    if (onshape && Gui::Selection().hasPreselection() && subElementKind(selection) == "Face") {
        if (Gui::MenuItem* before = item->findItem("Std_SelectOther")) {
            auto section = new Gui::MenuItem;
            section->setCommand("Std_SectionView");
            if (!item->insertItem(before, section)) {
                delete section;
            }
        }
    }

    // FreeCAD-CH (ops#1397, GUI V4): View normal to sketch on a sketch's pick, where View normal
    // to stands on a face (the camera stays put on sketch entry, as Onshape's: Ward, 12-11,
    // question 5)
    if (onshape && Gui::Selection().hasPreselection() && !selection.empty()
        && std::all_of(selection.begin(), selection.end(), [&selection](const auto& sel) {
               return sel.pObject && sel.pObject == selection.front().pObject
                   && sel.pObject->template isDerivedFrom<Sketcher::SketchObject>();
           })) {
        if (Gui::MenuItem* before = item->findItem("Std_ViewFitSelection")) {
            auto viewSketch = new Gui::MenuItem;
            viewSketch->setCommand("Sketcher_ViewSketchNormal");
            if (!item->insertItem(before, viewSketch)) {
                delete viewSketch;
            }
        }
    }

    // Onshape's Delete part on a Body or its features: Std_DeletePart deletes the part (Std_Delete
    // on the Body, which ViewProviderBody::onDelete makes a Delete part feature of its history,
    // ops#635); the feature's own Delete stays under More
    if (onshape && !selection.empty() && selectionIsInOnePart(selection)) {
        if (Gui::MenuItem* deleteItem = item->findItem("Std_Delete")) {
            deleteItem->setCommand("Std_DeletePart");
            if (Gui::MenuItem* moreItem = item->findItem("More")) {
                *moreItem << "Std_Delete";
            }
        }
    }
}

void Workbench::activated()
{
    Gui::Workbench::activated();

    WorkflowManager::init();
}

void Workbench::deactivated()
{
    // reset the active Body
    Gui::Command::doCommand(Gui::Command::Doc, "import PartDesignGui");

    Gui::Workbench::deactivated();
}
