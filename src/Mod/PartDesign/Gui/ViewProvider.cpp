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

#include <algorithm>

#include <QMessageBox>
#include <QAction>
#include <QMenu>
#include <Inventor/nodes/SoSeparator.h>
#include <Inventor/nodes/SoPickStyle.h>
#include <Inventor/events/SoKeyboardEvent.h>
#include <BRep_Builder.hxx>

#include <Base/Exception.h>
#include <Base/ServiceProvider.h>
#include <App/Document.h>
#include <App/DocumentObserver.h>
#include <Gui/Application.h>
#include <Gui/BitmapFactory.h>
#include <Gui/CommandT.h>
#include <Gui/Control.h>
#include <Gui/ForkKeymap.h>
#include <Gui/Document.h>
#include <Gui/Selection/SoFCUnifiedSelection.h>
#include <Gui/Inventor/So3DAnnotation.h>
#include <Gui/MainWindow.h>
#include <Gui/Utilities.h>
#include <Mod/PartDesign/App/Body.h>
#include <Mod/PartDesign/App/FeatureAddSub.h>
#include <Mod/PartDesign/App/FeatureDeletePart.h>
#include <Mod/Part/App/Part2DObject.h>
#include <Mod/Part/Gui/ViewProvider.h>
#include <Mod/Part/Gui/ViewProviderExt.h>
#include <Mod/Part/Gui/SoBrepEdgeSet.h>

#include "ReferenceField.h"
#include "TaskDeletePart.h"
#include "TaskFeatureParameters.h"
#include "Utils.h"
#include "StyleParameters.h"

#include "ViewProvider.h"
#include "ViewProviderPy.h"


using namespace PartDesignGui;

PROPERTY_SOURCE_WITH_EXTENSIONS(PartDesignGui::ViewProvider, PartGui::ViewProviderPart)

ViewProvider::ViewProvider()
{
    ViewProviderSuppressibleExtension::initExtension(this);
    ViewProviderAttachExtension::initExtension(this);
    ViewProviderPreviewExtension::initExtension(this);
}

ViewProvider::~ViewProvider() = default;

void ViewProvider::beforeDelete()
{
    ViewProviderPart::beforeDelete();
}

namespace
{
// The preview's colour: the operation's, adding or cutting. An Extrude's operation can change in
// its dialog (New part / Add / Remove / Intersect, ops#640), so it is read again at each preview
// update, not only once at attach (review gui-3)
void setPreviewColor(App::PropertyColor& color, PartDesign::FeatureAddSub* feature)
{
    auto* styleParameterManager = Base::provideService<Gui::StyleParameters::ParameterManager>();
    const bool isAdditive = feature->getAddSubType() == PartDesign::FeatureAddSub::Type::Additive;
    const Base::Color wanted = isAdditive
        ? styleParameterManager->resolve(PartDesignGui::StyleParameters::PreviewAdditiveColor)
        : styleParameterManager->resolve(PartDesignGui::StyleParameters::PreviewSubtractiveColor);
    if (color.getValue() != wanted) {
        color.setValue(wanted);
    }
}
}  // namespace

void ViewProvider::attach(App::DocumentObject* pcObject)
{
    ViewProviderPart::attach(pcObject);

    if (auto addSubFeature = getObject<PartDesign::FeatureAddSub>()) {
        setPreviewColor(PreviewColor, addSubFeature);
    }
}

bool ViewProvider::doubleClicked()
{
    // A Delete part row reopens its dialog (FreeCAD-CH ops#640 rank 30, blind test F48)
    if (auto deleter = getObject<PartDesign::DeletePart>()) {
        if (!Gui::Control().activeDialog()) {
            Gui::Control().showDialog(new TaskDlgDeletePart(deleter->getDocument(), {}, deleter));
        }
        return true;
    }
    try {
        QString text = QObject::tr("Edit %1").arg(QString::fromUtf8(getObject()->Label.getValue()));
        // FreeCAD-CH (ops#640): 0 under the step lock means the open dialog stayed (its accept
        // failed and showed why): stop here, or trySetEdit would try the accept a second time
        if (getDocument()->openCommand(text.toUtf8()) == 0
            && getDocument()->getDocument()->isStepLocked()) {
            return true;
        }
        Gui::cmdSetEdit(pcObject, Gui::Application::Instance->getUserEditMode());
        // FreeCAD-CH (ops#640, journey J7): a refused edit (a dress-up whose base is gone says
        // so and opens nothing) left its "Edit" command open, and it became an undo step: the
        // first Undo after a delete then did nothing visible. Nothing in edit: nothing to keep
        if (!getDocument()->getInEdit()) {
            getDocument()->abortCommand();
        }
    }
    catch (const Base::Exception&) {
        getDocument()->abortCommand();
    }
    return true;
}

bool ViewProvider::editHoldsOneStep(int ModNum) const
{
    return ModNum == ViewProvider::Default;
}

void ViewProvider::setupContextMenu(QMenu* menu, QObject* receiver, const char* member)
{
    QIcon iconObject = mergeGreyableOverlayIcons(Gui::BitmapFactory().pixmap("Part_ColorFace.svg"));
    QAction* act = menu->addAction(iconObject, QObject::tr("Set Face Colors"), receiver, member);

    act->setData(QVariant((int)ViewProvider::Color));
    // Call the extensions
    Gui::ViewProvider::setupContextMenu(menu, receiver, member);
}

bool ViewProvider::keyPressed(bool pressed, int key)
{
    // Esc there is posted to the task view and resets the edit, a reference field armed or not:
    // one Esc cancels the dialog, as Onshape's (ops#640 rank 25, R1; decision 23 Q1 (a) had the
    // first Esc only end the picking)
    return PartGui::ViewProviderPart::keyPressed(pressed, key);
}

bool ViewProvider::setEdit(int ModNum)
{
    if (ModNum == ViewProvider::Transform) {
        if (forwardToLink()) {
            return true;
        }

        // this is feature so we need to forward the transform to the body
        forwardedViewProvider = getBodyViewProvider();
        return forwardedViewProvider->startEditing(ModNum);
    }
    else if (ModNum == ViewProvider::Default) {
        // When double-clicking on the item for this feature the
        // object unsets and sets its edit mode without closing
        // the task panel
        Gui::TaskView::TaskDialog* dlg = Gui::Control().activeDialog();
        TaskDlgFeatureParameters* featureDlg = qobject_cast<TaskDlgFeatureParameters*>(dlg);
        // NOTE: if the dialog is not partDesigan dialog the featureDlg will be NULL
        if (featureDlg && featureDlg->getViewObject() != this) {
            featureDlg = nullptr;  // another feature left open its task panel
        }
        if (dlg && !featureDlg) {
            QMessageBox msgBox(Gui::getMainWindow());
            msgBox.setText(QObject::tr("A dialog is already open in the task panel"));
            msgBox.setInformativeText(QObject::tr("Close this dialog?"));
            msgBox.setStandardButtons(QMessageBox::Yes | QMessageBox::No);
            msgBox.setDefaultButton(QMessageBox::Yes);

            if (msgBox.exec() == QMessageBox::Yes) {
                Gui::Control().reject();
            }
            else {
                return false;
            }
        }

        // This is handling for an erroneous case where features are for some reason placed outside
        // the body container. That should never happen, but in some cases we find models with a
        // problem like that. Without a Body, no feature is shown again at the end (an earlier
        // edit's would be: ops#212).
        previouslyShownFeature = nullptr;
        if (ViewProviderBody* bodyViewProvider = getBodyViewProvider()) {
            previouslyShownFeature = bodyViewProvider->getShownFeature();
        }
        hadShownFeature = !previouslyShownFeature.expired();
        // A part the user hid shows for the edit, as Onshape's preview does (gaps3 row 7, G3-6)
        bodyShownForEdit = nullptr;
        if (ViewProviderBody* bodyViewProvider = getBodyViewProvider()) {
            if (!bodyViewProvider->isShow()) {
                bodyShownForEdit = bodyViewProvider->getObject();
                bodyViewProvider->show();
            }
        }

        // clear the selection (convenience)
        Gui::Selection().clearSelection();

        // always change to PartDesign WB, remember where we come from
        oldWb = Gui::Command::assureWorkbench("PartDesignWorkbench");

        // start the edit dialog if
        if (!featureDlg) {
            featureDlg = this->getEditDialog();
            if (!featureDlg) {  // Shouldn't generally happen
                throw Base::RuntimeError("Failed to create new edit dialog.");
            }
        }

        Gui::Control().showDialog(featureDlg);
        return true;
    }
    else {
        return PartGui::ViewProviderPart::setEdit(ModNum);
    }
}


TaskDlgFeatureParameters* ViewProvider::getEditDialog()
{
    throw Base::NotImplementedError("getEditDialog() not implemented");
}


void ViewProvider::unsetEdit(int ModNum)
{
    showPreview(false);

    // return to the WB we were in before editing the PartDesign feature
    if (!oldWb.empty()) {
        Gui::Command::assureWorkbench(oldWb.c_str());
    }

    // ensure that after edit we still show the same feature, if it is still there
    // If it was deleted during the edit (ops#187), the Body's Tip is shown, so the Body isn't left
    // empty when nothing else is shown (ops#212). The edit may still show the edited feature's
    // base (Cancel) or the edited feature itself (Show final result): neither is a shown feature
    // the user chose, so the Tip is shown then too (ops#218).
    App::DocumentObject* feature = previouslyShownFeature.get<App::DocumentObject>();
    if (!feature && hadShownFeature) {
        ViewProviderBody* bodyViewProvider = getBodyViewProvider();
        if (bodyViewProvider) {
            PartDesign::Feature* shownFeature = bodyViewProvider->getShownFeature();
            auto edited = freecad_cast<PartDesign::Feature*>(getObject());
            if (!shownFeature
                || (edited
                    && (shownFeature == edited || shownFeature == edited->getBaseObject(true)))) {
                feature = PartDesign::Body::findBodyOf(getObject())->Tip.getValue();
            }
        }
    }
    // set again by the next Default edit: other edit modes (Color) don't, and mustn't show an
    // earlier edit's feature (ops#218)
    previouslyShownFeature = nullptr;
    hadShownFeature = false;
    if (feature) {
        if (auto shown = freecad_cast<ViewProvider*>(Gui::Application::Instance->getViewProvider(feature))) {
            shown->show();
        }
    }
    // The part the user hid is hidden again, OK or Cancel (gaps3 row 7, G3-6)
    if (auto body = bodyShownForEdit.get<App::DocumentObject>()) {
        if (Gui::ViewProvider* bodyView = Gui::Application::Instance->getViewProvider(body)) {
            bodyView->hide();
        }
    }
    bodyShownForEdit = nullptr;

    if (ModNum == ViewProvider::Default) {
        // when pressing ESC make sure to close the dialog
        Gui::Control().closeDialog();
    }
    else {
        PartGui::ViewProviderPart::unsetEdit(ModNum);
    }
}

// FreeCAD-CH (ops#150 W5): the preview overlay's opacity, set by the Preview box's slider
double ViewProvider::previewOpacity()
{
    auto* styleParameterManager = Base::provideService<Gui::StyleParameters::ParameterManager>();
    const long percent = App::GetApplication()
                             .GetParameterGroupByPath(
                                 "User parameter:BaseApp/Preferences/Mod/PartDesign/Preview"
                             )
                             ->GetInt("Opacity", -1);
    if (percent < 0) {
        return styleParameterManager->resolve(StyleParameters::PreviewShapeOpacity).value;
    }
    return static_cast<double>(std::min(percent, 100L)) / 100.0;
}

double ViewProvider::previewToolOpacity()
{
    auto* styleParameterManager = Base::provideService<Gui::StyleParameters::ParameterManager>();
    const double tool = styleParameterManager->resolve(StyleParameters::PreviewToolOpacity).value;
    const double shape = styleParameterManager->resolve(StyleParameters::PreviewShapeOpacity).value;
    if (shape <= 0.0) {
        return tool;
    }
    return std::min(1.0, tool * previewOpacity() / shape);
}

void ViewProvider::updatePreviewOpacity()
{
    if (pcPreviewShape) {
        pcPreviewShape->transparency = 1.0F - static_cast<float>(previewOpacity());
    }
    if (pcToolPreview) {
        pcToolPreview->transparency = 1.0F - static_cast<float>(previewToolOpacity());
    }
}

void ViewProvider::attachPreview()
{
    ViewProviderPreviewExtension::attachPreview();

    auto* styleParameterManager = Base::provideService<Gui::StyleParameters::ParameterManager>();

    const double lineWidth = styleParameterManager->resolve(StyleParameters::PreviewLineWidth).value;

    pcPreviewShape->lineWidth = static_cast<float>(lineWidth);

    pcToolPreview = new PartGui::SoPreviewShape;
    pcToolPreview->color.connectFrom(&pcPreviewShape->color);

    pcPreviewRoot->addChild(pcToolPreview);

    // FreeCAD-CH (ops#150 W5): both opacities follow the slider (the tool's was the theme's)
    updatePreviewOpacity();
}

void ViewProvider::updatePreview()
{
    ViewProviderPreviewExtension::updatePreview();

    if (auto* addSubFeature = getObject<PartDesign::FeatureAddSub>()) {
        setPreviewColor(PreviewColor, addSubFeature);

        // we only want to show the additional tool preview for subtractive features
        if (addSubFeature->getAddSubType() != PartDesign::FeatureAddSub::Type::Subtractive) {
            return;
        }

        // FreeCAD-CH (ops#148): no tool while the feature fails (its AddSubShape is stale)
        Part::TopoShape toolShape;
        if (!addSubFeature->isError()) {
            toolShape = addSubFeature->AddSubShape.getShape();
        }

        updatePreviewShape(toolShape, pcToolPreview);
    }
    else {
        updatePreviewShape({}, pcToolPreview);
    }
}

namespace
{
// The objects a feature is made from: a profile, a loft's or pipe's sections, a pipe's spines
std::vector<App::DocumentObject*> profileObjects(const App::DocumentObject* feature)
{
    std::vector<App::DocumentObject*> objs;
    for (auto name : {"Profile", "Sections", "Spine", "AuxiliarySpine"}) {
        if (auto prop = freecad_cast<App::PropertyLinkBase*>(feature->getPropertyByName(name))) {
            prop->getLinks(objs);
        }
    }
    return objs;
}
}  // namespace

void ViewProvider::makeChildrenVisible(const std::vector<App::DocumentObject*>& keepHidden)
{
    for (const auto child : claimChildren()) {
        if (std::ranges::find(keepHidden, child) != keepHidden.end()) {
            continue;
        }
        if (auto vp = Gui::Application::Instance->getViewProvider(child)) {
            vp->show();
        }
    }
}

void ViewProvider::onChanged(const App::Property* prop)
{

    // if the object is inside of a body we make sure it is the only visible one on activation
    if (prop == &Visibility && Visibility.getValue()) {

        Part::BodyBase* body = Part::BodyBase::findBodyOf(getObject());
        if (body) {

            // hide all features in the body other than this object
            for (App::DocumentObject* obj : body->Group.getValues()) {

                if (obj->isDerivedFrom<PartDesign::Feature>() && obj != getObject()) {
                    auto vpd = freecad_cast<Gui::ViewProviderDocumentObject*>(
                        Gui::Application::Instance->getViewProvider(obj)
                    );
                    if (vpd && vpd->Visibility.getValue()) {
                        vpd->Visibility.setValue(false);
                    }
                }
            }
        }
    }

    PartGui::ViewProviderPartExt::onChanged(prop);
}

Gui::ViewProvider* ViewProvider::startEditing(int ModNum)
{
    // in case of transform we forward the request to body
    if (ModNum == Transform) {
        forwardedViewProvider = nullptr;

        if (!ViewProviderPart::startEditing(ModNum)) {
            return nullptr;
        }

        return forwardedViewProvider;
    }

    return ViewProviderPart::startEditing(ModNum);
}

void ViewProvider::setTipIcon(bool onoff)
{
    isSetTipIcon = onoff;

    signalChangeIcon();
}

QIcon ViewProvider::mergeColorfulOverlayIcons(const QIcon& orig) const
{
    QIcon mergedicon = orig;

    if (isSetTipIcon) {
        static QPixmap px(Gui::BitmapFactory().pixmapFromSvg("PartDesign_Overlay_Tip", QSize(10, 10)));
        mergedicon
            = Gui::BitmapFactoryInst::mergePixmap(mergedicon, px, Gui::BitmapFactoryInst::BottomRight);
    }

    return Gui::ViewProvider::mergeColorfulOverlayIcons(mergedicon);
}

bool ViewProvider::onDelete(const std::vector<std::string>&)
{
    // Std_Delete hands an edited object its own selected sub-elements (the Sketcher deletes
    // geometry that way). A feature in edit isn't deleted, nor taken out of its Body, under its
    // open dialog (ops#143).
    if (isEditing()) {
        return false;
    }

    PartDesign::Feature* feature = getObject<PartDesign::Feature>();

    App::DocumentObject* previousfeat = feature->BaseFeature.getValue();

    // Visibility - we want:
    // 1. If the visible object is not the one being deleted, we leave that one visible.
    // 2. If the visible object is the one being deleted, we make the previous object visible.
    bool previousShown = false;
    if (isShow() && previousfeat && Gui::Application::Instance->getViewProvider(previousfeat)) {
        Gui::Application::Instance->getViewProvider(previousfeat)->show();
        previousShown = true;
    }

    // The deleted feature's sketch (profile, sections, spines) stays hidden, so only the previous
    // feature shows, as when a feature without a sketch is deleted (ops#149, PLAN decision 29).
    // With no previous feature to show (the Body's first feature, shown), the sketch is shown, so
    // the Body isn't left empty (ops#149 review M2). Other children, e.g. a Boolean's tool bodies,
    // are shown again. Taken before removeObject, which may relink the feature.
    std::vector<App::DocumentObject*> keepHidden;
    if (!isShow() || previousShown) {
        keepHidden = profileObjects(feature);
    }
    // Under the Onshape keymap the deleted feature's sketches reappear, as Onshape's (hands-on:
    // a deleted pattern original's sketch reappears), the same as after an undo of the
    // feature's creation (ops#640 round 6, blind test F39). One that another feature still uses
    // stays hidden; a binder too (Onshape has none)
    if (Gui::ForkKeymap::isOnshape()) {
        std::erase_if(keepHidden, [feature](App::DocumentObject* profile) {
            if (!profile || !profile->isDerivedFrom<Part::Part2DObject>()) {
                return false;
            }
            for (App::DocumentObject* user : profile->getInList()) {
                if (user == feature || !user->isDerivedFrom<PartDesign::Feature>()) {
                    continue;
                }
                const std::vector<App::DocumentObject*> used = profileObjects(user);
                if (std::ranges::find(used, profile) != used.end()) {
                    return false;
                }
            }
            return true;
        });
    }

    // find surrounding features in the tree
    Part::BodyBase* body = PartDesign::Body::findBodyOf(getObject());

    if (body) {
        // Deletion from the tree of a feature is handled by Document.removeObject, which has no
        // clue about what a body is. Therefore, Bodies, although an "activable" container, know
        // nothing about what happens at Document level with the features they contain.
        //
        // The Deletion command StdCmdDelete::activated, however does notify the viewprovider
        // corresponding to the feature (not body) of the imminent deletion (before actually doing
        // it).
        //
        // Consequently, the only way of notifying a body of the imminent deletion of one of its
        // features so as to do the clean up required (moving basefeature references, tip
        // management) is from the viewprovider, so we call it here.
        //
        // fixes (#3084)

        FCMD_OBJ_CMD(body, "removeObject(" << Gui::Command::getObjectCmd(feature) << ')');
    }

    makeChildrenVisible(keepHidden);

    // Under the Onshape keymap, the Body of a New part whose last solid feature this was goes
    // in the same step: its sketch stays, in another part's Body where history has it, as
    // Onshape's sketch of no part (ops#640 rank 30, blind test F50)
    auto partBody = freecad_cast<PartDesign::Body*>(body);
    if (partBody && Gui::ForkKeymap::isOnshape() && !partBody->Tip.getValue()
        && std::ranges::none_of(partBody->Group.getValues(), [](const App::DocumentObject* obj) {
               return PartDesign::Body::isSolidFeature(obj);
           })) {
        const bool active = PartDesignGui::getBody(false, false) == partBody;
        App::Document* doc = partBody->getDocument();
        const auto& members = partBody->Group.getValues();
        App::DocumentObjectT first(members.empty() ? nullptr : members.front());
        Gui::Command::doCommand(Gui::Command::Doc, "import PartDesign");
        Gui::Command::doCommand(Gui::Command::Doc,
                                "PartDesign.removeEmptyPart(%s)",
                                Gui::Command::getObjectCmd(partBody).c_str());
        // The part that took the sketch is the active one when the removed one was
        App::DocumentObject* moved = first.getObject();
        PartDesign::Body* taker = moved ? PartDesign::Body::findBodyOf(moved) : nullptr;
        if (active && taker && taker != partBody) {
            PartDesignGui::makeBodyActive(taker, doc);
        }
    }

    return true;
}

void ViewProvider::showPreviousFeature(bool enable)
{
    PartDesign::Feature* feature {getObject<PartDesign::Feature>()};
    PartDesign::Feature* baseFeature {nullptr};

    ViewProvider* baseFeatureViewProvider {nullptr};

    if (!feature) {
        return;
    }

    baseFeature = dynamic_cast<PartDesign::Feature*>(feature->BaseFeature.getValue());
    if (baseFeature) {
        baseFeatureViewProvider = freecad_cast<ViewProvider*>(
            Gui::Application::Instance->getViewProvider(baseFeature)
        );
    }

    if (!baseFeatureViewProvider) {
        baseFeatureViewProvider = this;
    }

    if (enable) {
        baseFeatureViewProvider->show();
        hide();
    }
    else {
        baseFeatureViewProvider->hide();
        show();
    }
}

void ViewProvider::setBodyMode(bool bodymode)
{

    std::vector<App::Property*> props;
    getPropertyList(props);

    auto vp = getBodyViewProvider();
    if (!vp) {
        return;
    }

    for (App::Property* prop : props) {

        // we keep visibility and selectibility per object
        if (prop == &Visibility || prop == &Selectable) {
            continue;
        }

        // we hide only properties which are available in the body, not special ones
        if (!vp->getPropertyByName(prop->getName())) {
            continue;
        }

        prop->setStatus(App::Property::Hidden, bodymode);
    }
}

void ViewProvider::makeTemporaryVisible(bool onoff)
{
    // make sure to not use the overridden versions, as they change properties
    if (onoff) {
        if (VisualTouched) {
            updateVisual();
        }
        Gui::ViewProvider::show();
    }
    else {
        Gui::ViewProvider::hide();
    }
}

PyObject* ViewProvider::getPyObject()
{
    if (!pyViewObject) {
        pyViewObject = new ViewProviderPy(this);
    }
    pyViewObject->IncRef();
    return pyViewObject;
}

const PartGui::ViewProviderPartExt* ViewProvider::meshTwin()
{
    if (hasRenderedMesh()) {
        return nullptr;
    }
    auto body = PartDesign::Body::findBodyOf(getObject());
    return body && body->Tip.getValue() == getObject() ? getBodyViewProvider() : nullptr;
}

ViewProviderBody* ViewProvider::getBodyViewProvider()
{

    auto body = PartDesign::Body::findBodyOf(getObject());
    auto doc = getDocument();
    if (body && doc) {
        auto vp = doc->getViewProvider(body);
        if (vp && vp->isDerivedFrom<ViewProviderBody>()) {
            return static_cast<ViewProviderBody*>(vp);
        }
    }

    return nullptr;
}

void ViewProvider::toggleVisibility()
{
    if (!PartDesign::Body::isSolidFeature(getObject())) {
        Gui::ViewProvider::toggleVisibility();
        return;
    }
    if (auto* bodyVp = getBodyViewProvider()) {
        // When toggling via the global Std_ToggleVisibility shortcut (i.e. from
        // the 3D view), always toggle the whole body
        bodyVp->toggleVisibility();
        return;
    }
    Gui::ViewProvider::toggleVisibility();
}

namespace Gui
{
/// @cond DOXERR
PROPERTY_SOURCE_TEMPLATE(PartDesignGui::ViewProviderPython, PartDesignGui::ViewProvider)
/// @endcond

// explicit template instantiation
template class PartDesignGuiExport ViewProviderFeaturePythonT<PartDesignGui::ViewProvider>;
}  // namespace Gui
