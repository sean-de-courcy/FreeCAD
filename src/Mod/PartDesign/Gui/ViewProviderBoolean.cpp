// SPDX-License-Identifier: LGPL-2.1-or-later

/***************************************************************************
 *   Copyright (c) 2013 Jan Rheinländer                                    *
 *                                   <jrheinlaender@users.sourceforge.net> *
 *   Copyright (c) 2025 Kacper Donat <kacper@kadet.net>                    *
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

#include <QMenu>
#include <Inventor/nodes/SoTransform.h>

#include <algorithm>
#include <set>
#include <utility>

#include "ViewProviderBoolean.h"

#include "StyleParameters.h"
#include "TaskBooleanParameters.h"

#include <Base/ServiceProvider.h>
#include <Mod/PartDesign/App/FeatureBoolean.h>
#include <App/Document.h>
#include <App/GeoFeatureGroupExtension.h>
#include <App/GroupExtension.h>
#include <Gui/ActiveObjectList.h>
#include <Gui/Application.h>
#include <Gui/BitmapFactory.h>
#include <Gui/CommandT.h>
#include <Gui/Control.h>
#include <Gui/Command.h>
#include <Gui/Document.h>
#include <Gui/MainWindow.h>
#include <Gui/MDIView.h>
#include <Gui/Utilities.h>
#include <Gui/View3DInventor.h>
#include <Gui/View3DInventorViewer.h>
#include <Gui/ViewProviderDocumentObject.h>
#include <Mod/PartDesign/App/Body.h>
#include <Mod/Sketcher/Gui/TaskDlgEditSketch.h>


using namespace PartDesignGui;

PROPERTY_SOURCE_WITH_EXTENSIONS(PartDesignGui::ViewProviderBoolean, PartDesignGui::ViewProvider)

const char* PartDesignGui::ViewProviderBoolean::DisplayEnum[] = {"Result", "Tools", nullptr};

static Part::TopoShape getBooleanPreviewShape(
    const PartDesign::Boolean* boolean,
    const App::DocumentObject* object
)
{
    if (!boolean || !object) {
        return {};
    }

    if (boolean->UseLegacyBodyPlacement.getValue()) {
        return Part::Feature::getTopoShape(
            object,
            Part::ShapeOption::ResolveLink | Part::ShapeOption::Transform
        );
    }

    return boolean->getTopoShapeInLocalCoordinates(object);
}

static bool referencesObject(
    const App::DocumentObject* object,
    const App::DocumentObject* target,
    std::set<const App::DocumentObject*>& visited
)
{
    if (!object || !target || !visited.insert(object).second) {
        return false;
    }
    if (object == target) {
        return true;
    }

    auto* group = object->getExtensionByType<App::GroupExtension>(/*no_except=*/true);
    if (!group) {
        return false;
    }

    return std::ranges::any_of(group->Group.getValues(), [target, &visited](const auto* child) {
        return referencesObject(child, target, visited);
    });
}

static bool referencesObject(const App::DocumentObject* object, const App::DocumentObject* target)
{
    std::set<const App::DocumentObject*> visited;
    return referencesObject(object, target, visited);
}


ViewProviderBoolean::ViewProviderBoolean()
    : pcToolsDisplay(new SoGroup)
    , pcToolsPreview(new SoGroup)
    , pcBasePreviewToggle(new SoToggleSwitch)
{
    sPixmap = "PartDesign_Boolean.svg";

    ViewProviderGeoFeatureGroupExtension::initExtension(this);
    addDisplayMaskMode(pcToolsDisplay, "BooleanTools");

    ADD_PROPERTY(Display, ((long)0));
    Display.setEnums(DisplayEnum);
}

ViewProviderBoolean::~ViewProviderBoolean() = default;

void ViewProviderBoolean::attach(App::DocumentObject* pcObject)
{
    ViewProvider::attach(pcObject);
    _bodyActivationConn = getDocument()->signalActivatedViewProvider.connect(
        [this](const Gui::ViewProviderDocumentObject* vp, const char* name) {
            onBodyActivated(vp, name);
        }
    );
}

void ViewProviderBoolean::update(const App::Property* prop)
{
    Gui::ViewProviderDocumentObject::update(prop);
}

const char* ViewProviderBoolean::getConfiguredDisplayMode()
{
    if (Display.getValue() != 0) {
        return "BooleanTools";
    }

    if (auto bodyViewProvider = getBodyViewProvider()) {
        return bodyViewProvider->DisplayMode.getValueAsString();
    }

    return getDefaultDisplayMode();
}

static void setTemporaryVisible(Gui::ViewProvider* vp, bool visible)
{
    // This is scene-graph-only visibility and must not mutate App Visibility.
    if (visible) {
        vp->Gui::ViewProvider::show();
    }
    else {
        vp->Gui::ViewProvider::hide();
    }
}

static void removeFromTopLevelSceneGraph(Gui::Document* document, Gui::ViewProvider* viewProvider)
{
    if (!document || !viewProvider) {
        return;
    }

    for (auto* view : document->getMDIViewsOfType(Gui::View3DInventor::getClassTypeId(), true)) {
        if (auto* view3d = freecad_cast<Gui::View3DInventor*>(view)) {
            view3d->getViewer()->removeViewProvider(viewProvider);
        }
    }
}

static bool addToTopLevelSceneGraph(Gui::Document* document, Gui::ViewProvider* viewProvider)
{
    if (!document || !viewProvider) {
        return false;
    }

    bool added = false;
    for (auto* view : document->getMDIViewsOfType(Gui::View3DInventor::getClassTypeId(), true)) {
        if (auto* view3d = freecad_cast<Gui::View3DInventor*>(view)) {
            auto* viewer = view3d->getViewer();
            if (!viewer->hasViewProvider(viewProvider)) {
                viewer->addViewProvider(viewProvider);
                added = true;
            }
        }
    }
    return added;
}

void ViewProviderBoolean::exposeViewProvider(
    ActiveBodyExposure& exposure,
    App::DocumentObject* object,
    bool groupMode,
    bool topLevel
)
{
    if (!object) {
        return;
    }

    auto* vp = Gui::Application::Instance->getViewProvider(object);
    if (!vp) {
        return;
    }

    const auto alreadyStored
        = std::ranges::any_of(exposure.viewProviders, [object](const ViewProviderExposure& state) {
              return state.object.get<App::DocumentObject>() == object;
          });
    if (!alreadyStored) {
        exposure.viewProviders.push_back(
            ViewProviderExposure {
                .object = App::DocumentObjectWeakPtrT(object),
                .mode = vp->getActualMode(),
                .wasVisible = vp->Gui::ViewProvider::isShow(),
                .topLevelExposed = false,
            }
        );
    }
    if (groupMode) {
        vp->setDisplayMaskMode("Group");
    }
    setTemporaryVisible(vp, true);
    if (topLevel) {
        auto state = std::ranges::find_if(
            exposure.viewProviders,
            [object](const ViewProviderExposure& stored) {
                return stored.object.get<App::DocumentObject>() == object;
            }
        );
        if (state != exposure.viewProviders.end()) {
            const bool added = addToTopLevelSceneGraph(getDocument(), vp);
            state->topLevelExposed = state->topLevelExposed || added;
        }
    }
}

void ViewProviderBoolean::restoreActiveBodyExposure()
{
    if (!_activeBodyExposure) {
        return;
    }

    auto exposure = std::move(*_activeBodyExposure);
    _activeBodyExposure.reset();

    for (auto it = exposure.viewProviders.rbegin(); it != exposure.viewProviders.rend(); ++it) {
        auto* object = it->object.get<App::DocumentObject>();
        if (object) {
            if (auto* vp = Gui::Application::Instance->getViewProvider(object)) {
                if (it->topLevelExposed) {
                    removeFromTopLevelSceneGraph(getDocument(), vp);
                }
                vp->setDefaultMode(it->mode);
                setTemporaryVisible(vp, it->wasVisible);
            }
        }
    }

    setDefaultMode(exposure.booleanMode);
    setTemporaryVisible(this, exposure.booleanWasVisible);
}

void ViewProviderBoolean::syncActiveBodyVisibility()
{
    auto* activeView = getDocument()->getActiveView();
    auto* activeBody = activeView ? activeView->getActiveObject<App::DocumentObject*>(PDBODYKEY)
                                  : nullptr;
    auto* activeBodyVP = activeBody
        ? Gui::Application::Instance->getViewProvider<Gui::ViewProviderDocumentObject>(activeBody)
        : nullptr;
    onBodyActivated(activeBodyVP, PDBODYKEY);
}

void ViewProviderBoolean::onBodyActivated(const Gui::ViewProviderDocumentObject* vp, const char* name)
{
    if (strcmp(name, PDBODYKEY) != 0) {
        return;
    }

    auto* feature = getObject<PartDesign::Boolean>();
    if (!feature) {
        return;
    }

    App::DocumentObject* activatedBody = vp ? vp->getObject() : nullptr;
    App::DocumentObject* matchingMember = nullptr;
    if (activatedBody) {
        for (auto* member : feature->Group.getValues()) {
            if (referencesObject(member, activatedBody)) {
                matchingMember = member;
                break;
            }
        }
    }

    const bool indirectActivation = matchingMember && matchingMember != activatedBody;
    const bool sameExposure = matchingMember && _activeBodyExposure
        && _activeBodyExposure->body.get<App::DocumentObject>() == matchingMember
        && _activeBodyExposure->indirect == indirectActivation;
    if (!sameExposure) {
        restoreActiveBodyExposure();
    }
    if (!matchingMember) {
        return;
    }

    if (!sameExposure) {
        _activeBodyExposure.emplace(
            ActiveBodyExposure {
                .body = App::DocumentObjectWeakPtrT(matchingMember),
                .booleanMode = getActualMode(),
                .booleanWasVisible = Gui::ViewProvider::isShow(),
                .indirect = indirectActivation,
                .viewProviders = {},
            }
        );
    }

    auto& exposure = *_activeBodyExposure;
    std::set<App::DocumentObject*> exposedGroups;
    std::vector<App::DocumentObject*> groups;

    auto* placementOwner = activatedBody ? activatedBody : matchingMember;
    for (auto* group = App::GeoFeatureGroupExtension::getGroupOfObject(placementOwner);
         group && exposedGroups.insert(group).second;
         group = App::GeoFeatureGroupExtension::getGroupOfObject(group)) {
        groups.push_back(group);
    }

    for (auto it = groups.rbegin(); it != groups.rend(); ++it) {
        exposeViewProvider(exposure, *it, true, it == groups.rbegin());
    }

    exposeViewProvider(exposure, matchingMember, true, groups.empty());
}

void ViewProviderBoolean::setupContextMenu(QMenu* menu, QObject* receiver, const char* member)
{
    addDefaultAction(menu, QObject::tr("Edit Boolean"));

    auto feature = getObject<PartDesign::Boolean>();
    auto accepted = feature
        ? freecad_cast<App::PropertyBool*>(feature->getPropertyByName("MergeAccepted"))
        : nullptr;
    if (accepted && !accepted->getValue()) {
        QAction* act = menu->addAction(QObject::tr("Accept Merge"));
        act->setObjectName(QStringLiteral("acceptMerge"));
        QObject::connect(act, &QAction::triggered, [this]() { acceptMerge(); });
    }

    ViewProvider::setupContextMenu(menu, receiver, member);
}

void ViewProviderBoolean::acceptMerge()
{
    auto feature = getObject<PartDesign::Boolean>();
    if (!feature || !feature->isMerge()) {
        return;
    }
    Gui::Document* doc = Gui::Application::Instance->getDocument(feature->getDocument());
    // FreeCAD-CH (ops#640): with a feature dialog open, openCommand accepts it first; 0 under
    // the step lock means it stayed, and the merge would land in the dialog's step
    if (doc->openCommand(QT_TRANSLATE_NOOP("Command", "Accept Merge")) == 0
        && doc->getDocument()->isStepLocked()) {
        return;
    }
    FCMD_OBJ_CMD(feature, "MergeAccepted = True");
    Gui::cmdAppDocument(feature, "recompute()");
    doc->commitCommand();
}

QIcon ViewProviderBoolean::mergeColorfulOverlayIcons(const QIcon& orig) const
{
    QIcon merged = orig;
    auto feature = getObject<PartDesign::Boolean>();
    auto accepted = feature
        ? freecad_cast<App::PropertyBool*>(feature->getPropertyByName("MergeAccepted"))
        : nullptr;
    // While it computes, the document's warning marks it (the tree's own overlay)
    if (accepted && !accepted->getValue() && !feature->isWarning()) {
        static QPixmap warning(Gui::BitmapFactory().pixmapFromSvg("Warning", QSize(10, 10)));
        merged = Gui::BitmapFactoryInst::mergePixmap(merged, warning, Gui::BitmapFactoryInst::TopRight);
    }
    return ViewProvider::mergeColorfulOverlayIcons(merged);
}

bool ViewProviderBoolean::onDelete(const std::vector<std::string>& s)
{
    if (isEditing()) {  // see ViewProvider::onDelete (ops#143)
        return false;
    }

    auto* feature = getObject<PartDesign::Boolean>();

    restoreActiveBodyExposure();

    // if abort command deleted the object the bodies are visible again
    for (auto body : feature->Group.getValues()) {
        if (auto vp = Gui::Application::Instance->getViewProvider(body)) {
            vp->show();
        }
    }

    return ViewProvider::onDelete(s);
}

void ViewProviderBoolean::beforeDelete()
{
    auto* feature = getObject<PartDesign::Boolean>();
    const bool removing = feature && feature->testStatus(App::ObjectStatus::Remove);
    const auto members = removing ? feature->Group.getValues() : std::vector<App::DocumentObject*> {};

    restoreActiveBodyExposure();

    // Object removal unclaims the tools before this callback. Put each member back at its real
    // scene-graph location after restoring the temporary exposure.
    for (auto* member : members) {
        auto* memberVP = Gui::Application::Instance->getViewProvider(member);
        if (App::GeoFeatureGroupExtension::getGroupOfObject(member)) {
            removeFromTopLevelSceneGraph(getDocument(), memberVP);
        }
        else {
            addToTopLevelSceneGraph(getDocument(), memberVP);
        }
    }

    ViewProvider::beforeDelete();
}

const char* ViewProviderBoolean::getDefaultDisplayMode() const
{
    return "Flat Lines";
}

void ViewProviderBoolean::setDisplayMode(const char* ModeName)
{
    ViewProvider::setDisplayMode(ModeName);

    if (Display.getValue() != 0) {
        setDisplayMaskMode("BooleanTools");
    }
}

std::vector<App::DocumentObject*> ViewProviderBoolean::claimChildren3D() const
{
    auto* feature = getObject<PartDesign::Boolean>();
    return feature ? feature->Group.getValues() : std::vector<App::DocumentObject*> {};
}

void ViewProviderBoolean::onChanged(const App::Property* prop)
{

    ViewProvider::onChanged(prop);

    if (prop == &Display) {
        // FreeCAD-CH (ops#1303 fix 2b): Result leaves the tools unmeshed (the open restores Display too)
        _toolsDisplayStale = true;
        if (toolsDisplayWanted()) {
            updateToolsDisplay();
        }
        const bool wasShown = Gui::ViewProvider::isShow();
        setDisplayMode(getConfiguredDisplayMode());
        if (_activeBodyExposure) {
            _activeBodyExposure->booleanMode = getActualMode();
        }
        if (!wasShown) {
            // FreeCAD-CH (ops#1500): a mode moves the switch, which shows a hidden Boolean
            setTemporaryVisible(this, false);
        }
    }

    if (prop == &Visibility) {
        updateBasePreviewVisibility();
        if (_activeBodyExposure) {
            _activeBodyExposure->booleanWasVisible = Visibility.getValue();
        }
        syncActiveBodyVisibility();
    }
}

void ViewProviderBoolean::updateData(const App::Property* prop)
{
    auto feature = getObject<PartDesign::Boolean>();

    if (prop == &feature->Type) {
        const auto* styleParameterManager
            = Base::provideService<Gui::StyleParameters::ParameterManager>();
        const auto type = feature->Type.getValueAsString();

        const std::map<std::string_view, Gui::StyleParameters::ParameterDefinition<Base::Color>> lookup {
            {"Cut", StyleParameters::PreviewSubtractiveColor},
            {"Common", StyleParameters::PreviewCommonColor},
            {"Fuse", StyleParameters::PreviewAdditiveColor},
        };

        if (lookup.contains(type)) {
            PreviewColor.setValue(styleParameterManager->resolve(lookup.at(type)));
        }

        updateBasePreviewVisibility();
    }

    ViewProvider::updateData(prop);
    // FreeCAD-CH (ops#1303 fix 2b): mesh the tools only when they can be seen; setModeSwitch()
    // fills them when the switch moves onto them (was: on every property change, the open too)
    _toolsDisplayStale = true;
    if (toolsDisplayWanted()) {
        updateToolsDisplay();
    }

    if (std::strcmp(prop->getName() ? prop->getName() : "", "MergeAccepted") == 0) {
        signalChangeIcon();  // the tree's mark (FreeCAD-CH ops#325)
    }

    if (prop == &feature->Group) {
        syncActiveBodyVisibility();
    }
}

void ViewProviderBoolean::attachPreview()
{
    ViewProvider::attachPreview();

    pcPreviewRoot->addChild(this->pcToolsPreview);
    pcPreviewRoot->addChild(this->pcBasePreviewToggle);
}

// FreeCAD-CH (ops#150 W5): the opacity slider reaches the tool and base shapes too
void ViewProviderBoolean::updatePreviewOpacity()
{
    ViewProvider::updatePreviewOpacity();

    // The tool and base shapes of the last updatePreview()
    const auto transparency = static_cast<float>(1.0 - previewToolOpacity());
    for (SoGroup* group : {pcToolsPreview.get(), static_cast<SoGroup*>(pcBasePreviewToggle.get())}) {
        for (int i = 0; i < group->getNumChildren(); ++i) {
            SoNode* child = group->getChild(i);
            if (child->isOfType(PartGui::SoPreviewShape::getClassTypeId())) {
                static_cast<PartGui::SoPreviewShape*>(child)->transparency = transparency;
            }
        }
    }
}

void ViewProviderBoolean::updatePreview()
{
    // FreeCAD-CH (ops#150 W5): scaled by the opacity slider (was the theme's alone)
    const double toolTransparency = 1.0 - previewToolOpacity();

    auto boolean = getObject<PartDesign::Boolean>();

    if (!boolean) {
        return;
    }

    const auto addToolPreview = [this, toolTransparency, boolean](App::DocumentObject* tool) {
        const auto feature = freecad_cast<Part::Feature*>(tool);

        if (!feature) {
            return;
        }

        Part::TopoShape toolShape = getBooleanPreviewShape(boolean, feature);
        if (toolShape.isNull()) {
            return;
        }

        auto pcToolPreview = new PartGui::SoPreviewShape;
        updatePreviewShape(toolShape, pcToolPreview);

        pcToolPreview->transparency.setValue(static_cast<float>(toolTransparency));
        pcToolPreview->color.connectFrom(&pcPreviewShape->color);
        pcToolPreview->lineWidth.connectFrom(&pcPreviewShape->lineWidth);

        pcToolsPreview->addChild(pcToolPreview);
    };

    const auto addBaseShapePreview = [this, toolTransparency, boolean]() {
        auto baseFeature = dynamic_cast<PartDesign::Feature*>(boolean->BaseFeature.getValue());
        if (!baseFeature) {
            return;
        }

        auto baseFeatureViewProvider = freecad_cast<ViewProvider*>(
            Gui::Application::Instance->getViewProvider(baseFeature)
        );
        if (!baseFeatureViewProvider) {
            return;
        }

        Part::TopoShape baseShape = getBooleanPreviewShape(boolean, baseFeature);
        if (baseShape.isNull()) {
            return;
        }

        auto pcBaseShapePreview = new PartGui::SoPreviewShape;
        updatePreviewShape(baseShape, pcBaseShapePreview);

        pcBaseShapePreview->transparency.setValue(static_cast<float>(toolTransparency));
        pcBaseShapePreview->color.setValue(
            baseFeatureViewProvider->ShapeAppearance.getDiffuseColor().asValue<SbColor>()
        );
        pcBaseShapePreview->lineWidth.connectFrom(&pcPreviewShape->lineWidth);

        pcBasePreviewToggle->addChild(pcBaseShapePreview);
    };

    try {
        const auto& tools = boolean->Group.getValues();

        if (tools.empty()) {
            return;
        }

        Gui::coinRemoveAllChildren(pcToolsPreview);
        Gui::coinRemoveAllChildren(pcBasePreviewToggle);

        addBaseShapePreview();
        std::ranges::for_each(tools, addToolPreview);
    }
    catch (const Base::Exception& e) {
        e.reportException();
    }

    ViewProvider::updatePreview();
}

void ViewProviderBoolean::updateToolsDisplay()
{
    auto boolean = getObject<PartDesign::Boolean>();
    if (!boolean) {
        return;
    }

    Gui::coinRemoveAllChildren(pcToolsDisplay);

    const auto addTool = [this, boolean](App::DocumentObject* tool) {
        auto* feature = freecad_cast<Part::Feature*>(tool);
        if (!feature) {
            return;
        }

        auto shape = getBooleanPreviewShape(boolean, feature);
        if (shape.isNull()) {
            return;
        }

        auto* preview = new PartGui::SoPreviewShape;
        updatePreviewShape(shape, preview);
        preview->color.connectFrom(&pcPreviewShape->color);
        preview->lineWidth.connectFrom(&pcPreviewShape->lineWidth);
        preview->transparency.setValue(0.0F);
        pcToolsDisplay->addChild(preview);
    };

    std::ranges::for_each(boolean->Group.getValues(), addTool);
    _toolsDisplayStale = false;
}

bool ViewProviderBoolean::toolsDisplayWanted() const
{
    if (Display.getValue() != 0) {
        return true;
    }
    const int index = pcModeSwitch->findChild(pcToolsDisplay.get());
    if (index < 0) {
        return false;
    }
    return pcModeSwitch->whichChild.getValue() == index || getActualMode() == index
        || getDefaultMode() == index;
}

void ViewProviderBoolean::setModeSwitch()
{
    if (_toolsDisplayStale && toolsDisplayWanted()) {
        updateToolsDisplay();
    }
    ViewProvider::setModeSwitch();
}

TaskDlgFeatureParameters* ViewProviderBoolean::getEditDialog()
{
    return new TaskDlgBooleanParameters(this);
}

void ViewProviderBoolean::updateBasePreviewVisibility()
{
    auto feature = getObject<PartDesign::Boolean>();

    // enable base preview for Common operation only and when the final result is shown
    pcBasePreviewToggle->on = strcmp(feature->Type.getValueAsString(), "Common") == 0
        && Visibility.getValue();
}
