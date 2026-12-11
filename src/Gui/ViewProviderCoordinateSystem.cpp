/***************************************************************************
 *   Copyright (c) 2015 Stefan Tröger <stefantroeger@gmx.net>              *
 *   Copyright (c) 2015 Alexander Golubev (Fat-Zer) <fatzer2@gmail.com>    *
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


#include <Inventor/nodes/SoLightModel.h>
#include <Inventor/nodes/SoSeparator.h>
#include <Inventor/nodes/SoSwitch.h>
#include <QMessageBox>
#include <QCheckBox>


#include <App/Document.h>
#include <App/Origin.h>
#include "Base/Console.h"
#include <Base/Vector3D.h>

#include "ViewProviderCoordinateSystem.h"
#include "Application.h"
#include "Command.h"
#include "Document.h"
#include "ForkKeymap.h"
#include "ViewProviderLine.h"
#include "ViewProviderPlane.h"
#include "ViewProviderPoint.h"


using namespace Gui;


PROPERTY_SOURCE(Gui::ViewProviderCoordinateSystem, Gui::ViewProviderGeoFeatureGroup)

/**
 * Creates the view provider for an object group.
 */
ViewProviderCoordinateSystem::ViewProviderCoordinateSystem()
{
    sPixmap = "Std_CoordinateSystem";
    Visibility.setValue(false);

    pcGroupChildren = new SoGroup();
    pcGroupChildren->ref();

    auto lm = new SoLightModel();
    lm->model = SoLightModel::BASE_COLOR;
    pcRoot->insertChild(lm, 0);
}

ViewProviderCoordinateSystem::~ViewProviderCoordinateSystem()
{
    pcGroupChildren->unref();
    pcGroupChildren = nullptr;
}

std::vector<App::DocumentObject*> ViewProviderCoordinateSystem::claimChildren() const
{
    auto* lcs = getObject<App::LocalCoordinateSystem>();
    if (!lcs) {
        return {};
    }

    std::vector<App::DocumentObject*> childs = lcs->OriginFeatures.getValues();
    auto it = std::find(childs.begin(), childs.end(), lcs);
    if (it != childs.end()) {
        childs.erase(it);
    }
    return childs;
}

std::vector<App::DocumentObject*> ViewProviderCoordinateSystem::claimChildren3D() const
{
    return claimChildren();
}

void ViewProviderCoordinateSystem::attach(App::DocumentObject* pcObject)
{
    Gui::ViewProviderDocumentObject::attach(pcObject);
    addDisplayMaskMode(pcGroupChildren, "Base");
    // The drawn rule reads the keymap (ops#1398)
    handlers.addDelayedHandler(ForkKeymap::preferenceGroup(), std::vector<const char*> {"Keymap"}, [this](ParameterGrp::handle) {
        refreshDrawn();
    });
}

void ViewProviderCoordinateSystem::updateData(const App::Property* prop)
{
    ViewProviderGeoFeatureGroup::updateData(prop);
    // Its elements know their Origin now (App::DatumElement::getLCS()): the Onshape look of an
    // Origin's axes and point (ops#1398)
    auto lcs = getObject<App::LocalCoordinateSystem>();
    if (lcs && prop == &lcs->OriginFeatures) {
        for (App::DocumentObject* obj : lcs->OriginFeatures.getValues()) {
            auto vp = Gui::Application::Instance->getViewProvider(obj);
            if (auto point = dynamic_cast<ViewProviderPoint*>(vp)) {
                point->updatePointSize();
            }
            else if (auto plane = dynamic_cast<ViewProviderPlane*>(vp)) {
                plane->applyLook();
            }
            else if (auto line = dynamic_cast<ViewProviderLine*>(vp)) {
                if (line->Visibility.getValue()) {
                    line->Gui::ViewProvider::show();  // the scene only
                }
            }
        }
    }
}

std::vector<std::string> ViewProviderCoordinateSystem::getDisplayModes() const
{
    return {"Base"};
}

void ViewProviderCoordinateSystem::setDisplayMode(const char* ModeName)
{
    if (strcmp(ModeName, "Base") == 0) {
        setDisplayMaskMode("Base");
    }
    ViewProviderDocumentObject::setDisplayMode(ModeName);
}

namespace
{
// A raise held in memory changes no property: the lists that show an eye (the Features list)
// hear it as a change of the object's Visibility, which makes them reread isShow() (ops#1396)
void notifyShown(Gui::ViewProvider* vp)
{
    auto vpd = dynamic_cast<Gui::ViewProviderDocumentObject*>(vp);
    App::DocumentObject* obj = vpd ? vpd->getObject() : nullptr;
    Gui::Document* doc = vpd ? vpd->getDocument() : nullptr;
    if (obj && doc) {
        doc->signalChangedObject(*vpd, obj->Visibility);
    }
}
}  // namespace

namespace
{
ViewProviderCoordinateSystem::DrawnRule& drawnRule()
{
    static ViewProviderCoordinateSystem::DrawnRule rule;
    return rule;
}
}  // namespace

void ViewProviderCoordinateSystem::setDrawnRule(DrawnRule rule)
{
    drawnRule() = std::move(rule);
}

bool ViewProviderCoordinateSystem::mayBeDrawn() const
{
    auto lcs = getObject<App::LocalCoordinateSystem>();
    return !lcs || !drawnRule() || drawnRule()(lcs);
}

void ViewProviderCoordinateSystem::setModeSwitch()
{
    if (!mayBeDrawn()) {
        // The scene only: no Visibility written, the children's flags untouched (ops#1398)
        getModeSwitch()->whichChild = -1;
        return;
    }
    ViewProviderGeoFeatureGroup::setModeSwitch();
}

void ViewProviderCoordinateSystem::refreshDrawn()
{
    if (!Visibility.getValue() && !isTemporaryVisibility()) {
        return;
    }
    const bool before = isShow();
    setModeSwitch();
    if (before != isShow()) {
        notifyShown(this);
    }
}

void ViewProviderCoordinateSystem::setTemporaryVisibility(DatumElements elements)
{
    auto* lcs = getObject<App::LocalCoordinateSystem>();
    if (!lcs) {
        return;
    }

    bool saveState = tempVisMap.empty();

    // FreeCAD-CH (ops#1396, GUI V1): under the Onshape keymap a raise is held in memory: the scene
    // shows or hides, Visibility stays as it is, so a save keeps the user's flags and the list's
    // eye (which reads isShow()) follows the raise. Kept for a nested call, as the saved state is
    if (saveState) {
        inMemory = ForkKeymap::isOnshape();
    }
    if (inMemory) {
        // Before the axes' show(): ViewProviderLine reads it (ops#1398)
        axesRaised = elements.testFlag(DatumElement::Axes);
        auto raise = [this](Gui::ViewProvider* vp, bool shown) {
            if (!vp) {
                return;
            }
            tempVisMap.emplace(vp, vp->isVisible());
            if (shown) {
                vp->Gui::ViewProvider::show();
            }
            else {
                vp->Gui::ViewProvider::hide();
            }
            notifyShown(vp);
        };
        try {
            for (App::DocumentObject* obj : lcs->axes()) {
                raise(Gui::Application::Instance->getViewProvider(obj),
                      elements.testFlag(DatumElement::Axes));
            }
            for (App::DocumentObject* obj : lcs->planes()) {
                raise(Gui::Application::Instance->getViewProvider(obj),
                      elements.testFlag(DatumElement::Planes));
            }
            raise(Gui::Application::Instance->getViewProvider(lcs->getOrigin()),
                  elements.testFlag(DatumElement::Origin));
        }
        catch (const Base::Exception& ex) {
            Base::Console().error("%s\n", ex.what());
        }
        raise(this, true);
        return;
    }

    try {
        // Remember & Set axis visibility
        for (App::DocumentObject* obj : lcs->axes()) {
            if (auto vp = Gui::Application::Instance->getViewProvider(obj)) {
                if (saveState) {
                    tempVisMap[vp] = vp->isVisible();
                }
                vp->setVisible(elements.testFlag(DatumElement::Axes));
            }
        }

        // Remember & Set plane visibility
        for (App::DocumentObject* obj : lcs->planes()) {
            if (auto vp = Gui::Application::Instance->getViewProvider(obj)) {
                if (saveState) {
                    tempVisMap[vp] = vp->isVisible();
                }
                vp->setVisible(elements.testFlag(DatumElement::Planes));
            }
        }

        // Remember & Set origin point visibility
        App::DocumentObject* obj = lcs->getOrigin();
        if (auto vp = Gui::Application::Instance->getViewProvider(obj)) {
            if (saveState) {
                tempVisMap[vp] = vp->isVisible();
            }
            vp->setVisible(elements.testFlag(DatumElement::Origin));
        }
    }
    catch (const Base::Exception& ex) {
        Base::Console().error("%s\n", ex.what());
    }

    // Remember & Set self visibility. A nested call (a dialog's over a new part studio's planes,
    // ops#605) keeps the first call's saved state, as for the elements above
    if (saveState) {
        tempVisMap[this] = isVisible();
    }
    setVisible(true);
}

void ViewProviderCoordinateSystem::resetTemporaryVisibility()
{
    if (inMemory) {
        // The scene goes back to the saved flag, Visibility, which an eye click during the raise
        // may have changed: what the user set stays (ops#1396). An Origin's axes go back out of
        // the scene under the Onshape keymap (ops#1398)
        axesRaised = false;
        for (const auto& pair : tempVisMap) {
            auto vp = dynamic_cast<Gui::ViewProviderDocumentObject*>(pair.first);
            const bool shown = vp ? vp->Visibility.getValue() : pair.second;
            if (shown) {
                pair.first->Gui::ViewProvider::show();
            }
            else {
                pair.first->Gui::ViewProvider::hide();
            }
            notifyShown(pair.first);
        }
        tempVisMap.clear();
        inMemory = false;
        return;
    }
    for (std::pair<Gui::ViewProvider*, bool> pair : tempVisMap) {
        pair.first->setVisible(pair.second);
    }
    tempVisMap.clear();
}

double ViewProviderCoordinateSystem::defaultSize()
{
    ParameterGrp::handle hGrp = App::GetApplication().GetParameterGroupByPath(
        "User parameter:BaseApp/Preferences/View"
    );
    return hGrp->GetFloat("DatumsSize", 25);
}

bool ViewProviderCoordinateSystem::isTemporaryVisibility()
{
    return !tempVisMap.empty();
}

void ViewProviderCoordinateSystem::setPlaneLabelVisibility(bool val)
{
    auto* lcs = getObject<App::LocalCoordinateSystem>();
    if (!lcs) {
        return;
    }
    for (auto* plane : lcs->planes()) {
        auto* vp = dynamic_cast<Gui::ViewProviderPlane*>(
            Gui::Application::Instance->getViewProvider(plane)
        );
        if (vp) {
            vp->setLabelVisibility(val);
        }
    }
}

void ViewProviderCoordinateSystem::applyDatumObjects(const DatumObjectFunc& func)
{
    auto* lcs = getObject<App::LocalCoordinateSystem>();
    if (!lcs) {
        return;
    }
    const auto& objs = lcs->OriginFeatures.getValues();
    for (auto* obj : objs) {
        auto* vp = dynamic_cast<Gui::ViewProviderDatum*>(
            Gui::Application::Instance->getViewProvider(obj)
        );
        if (vp) {
            func(vp);
        }
    }
}

void ViewProviderCoordinateSystem::setTemporaryScale(double factor)
{
    applyDatumObjects([factor](ViewProviderDatum* vp) { vp->setTemporaryScale(factor); });
}

void ViewProviderCoordinateSystem::resetTemporarySize()
{
    applyDatumObjects([](ViewProviderDatum* vp) { vp->resetTemporarySize(); });
}

bool ViewProviderCoordinateSystem::onDelete(const std::vector<std::string>&)
{
    auto* lcs = getObject<App::LocalCoordinateSystem>();
    if (!lcs) {
        return false;
    }

    if (lcs->is<App::Origin>() && !lcs->getInList().empty()) {
        // Do not allow deletion of origin objects that are not lost.
        return false;
    }

    auto objs = lcs->OriginFeatures.getValues();
    lcs->OriginFeatures.setValues({});

    for (auto obj : objs) {
        Gui::Command::doCommand(
            Gui::Command::Doc,
            "App.getDocument(\"%s\").removeObject(\"%s\")",
            obj->getDocument()->getName(),
            obj->getNameInDocument()
        );
    }

    return true;
}
