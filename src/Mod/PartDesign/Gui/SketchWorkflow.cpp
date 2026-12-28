// SPDX-License-Identifier: LGPL-2.1-or-later

/**************************************************************************
 *   Copyright (c) 2022 Werner Mayer <wmayer[at]users.sourceforge.net>     *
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

#include <TopoDS.hxx>
#include <TopoDS_Face.hxx>
#include <boost/signals2.hpp>
#include <map>
#include <string>
#include <vector>
#include <QApplication>
#include <QMessageBox>


#include "SketchWorkflow.h"
#include "DlgActiveBody.h"
#include "TaskFeaturePick.h"
#include "TaskSketchPlane.h"
#include "Utils.h"
#include "ViewProviderBody.h"
#include "WorkflowManager.h"
#include "ui_DlgReference.h"
#include <Mod/PartDesign/App/Body.h>
#include <App/GeoFeatureGroupExtension.h>
#include <Mod/PartDesign/App/StudioEdit.h>
#include <Mod/PartDesign/App/StudioList.h>
#include <Mod/PartDesign/App/DatumPlane.h>
#include <Mod/PartDesign/App/ShapeBinder.h>
#include <Mod/Part/App/AttachExtension.h>
#include <Mod/Part/App/Attacher.h>
#include <Mod/Part/App/Part2DObject.h>
#include <Mod/Part/App/TopoShape.h>
#include <Mod/Sketcher/Gui/TaskDlgEditSketch.h>
#include <Mod/Sketcher/Gui/ViewProviderSketch.h>

#include <App/Document.h>
#include <App/ElementNamingUtils.h>
#include <Base/Console.h>
#include <App/DocumentObserver.h>
#include <App/Link.h>
#include <App/Origin.h>
#include <App/Datums.h>
#include <App/Part.h>
#include <Gui/Application.h>
#include <Gui/Command.h>
#include <Gui/Control.h>
#include <Gui/Document.h>
#include <Gui/ForkKeymap.h>
#include <Gui/MainWindow.h>
#include <Gui/ViewParams.h>
#include <Gui/ViewProviderPlane.h>
#include <Gui/Selection/Selection.h>
#include <Gui/Selection/SelectionFilter.h>

using namespace PartDesignGui;

// FreeCAD-CH (ops#640): Utils.cpp's (no header names it): true (refused, said why) when a new
// part would be made outside a Part Studio tab
namespace PartDesignGui
{
bool refuseNewPartOutsideStudio(App::Document* doc);
}

namespace
{
/// FreeCAD-CH (ops#794): a new sketch in a studio with a history list goes at the list's bar, as
/// Onshape's history puts it where it is made. Left to the list's adoption, a Body member made by
/// a command joins after the entry before it in its own Body, so a sketch on one part's face went
/// above the later features of the studio's other parts. Inside the command's transaction
void sketchAtTheBar(App::DocumentObject* sketch, PartDesign::Body* body)
{
    if (!sketch || !body) {
        return;
    }
    auto studio = freecad_cast<App::Part*>(App::GeoFeatureGroupExtension::getGroupOfObject(body));
    if (!PartDesign::StudioList::of(body->getDocument(), studio, false)
        || PartDesign::StudioList::holding(sketch)) {
        return;
    }
    std::string why;
    if (!PartDesign::studioInsert(sketch, -1, &why)) {
        Base::Console().log("New Sketch: the sketch stays at its Body's place (%s)\n", why.c_str());
    }
}
struct RejectException
{
};

struct WrongSelectionException
{
};

struct WrongSupportException
{
};

struct SupportNotPlanarException
{
};

struct MissingPlanesException
{
};

// A new part studio (Std_New in PartDesign, ops#605 2f) shows its Origin's planes, through the
// origin's temporary visibility. They stay shown after the first sketch, as Onshape's default
// planes do (ops#626, rank 52)
Gui::ViewProviderCoordinateSystem* originViewProvider(PartDesign::Body* body)
{
    App::DocumentObject* origin = body ? raisedOrigin(body) : nullptr;
    return origin ? dynamic_cast<Gui::ViewProviderCoordinateSystem*>(
                        Gui::Application::Instance->getViewProvider(origin)
                    )
                  : nullptr;
}

bool studioPlanesShown(PartDesign::Body* body)
{
    auto* vpo = originViewProvider(body);
    return vpo && vpo->isTemporaryVisibility();
}

void showStudioPlanes(Gui::ViewProviderCoordinateSystem* vpo)
{
    if (vpo) {
        vpo->setTemporaryVisibility(Gui::DatumElement::Planes);
        vpo->setPlaneLabelVisibility(true);
    }
}

// FreeCAD-CH (ops#640, hands-on R1): the sketch New Sketch just opened is a new one: its dialog's
// Cancel removes it, as Onshape's cancel of a new sketch does (Onshape's keymap only)
void markNewSketch(App::DocumentObject* sketch)
{
    if (!sketch || !Gui::ForkKeymap::isOnshape()) {
        return;
    }
    auto dlg = qobject_cast<SketcherGui::TaskDlgEditSketch*>(Gui::Control().activeDialog());
    if (dlg && dlg->getSketchView() && dlg->getSketchView()->getObject() == sketch) {
        dlg->setNewSketch(true);
    }
}

// The copy's element under the picked face's name isn't that face (PR 223 review N1)
struct CopyMismatchException
{
    QString message;
    QString title = QObject::tr("Copy differs");
};

class SupportFaceValidator
{
public:
    explicit SupportFaceValidator(Gui::SelectionObject faceSelection)
        : faceSelection(faceSelection)
    {}

    void handleSelectedBody(PartDesign::Body* activeBody)
    {
        App::DocumentObject* object = faceSelection.getObject();
        std::vector<std::string> elements = faceSelection.getSubNames();

        // In case the selected face belongs to the body then it means its
        // Display Mode Body is set to Tip. But the body face is not allowed
        // to be used as support because otherwise it would cause a cyclic
        // dependency. So, instead we use the tip object as reference.
        // https://forum.freecad.org/viewtopic.php?f=3&t=37448
        // FreeCAD-CH (ops#325): so is another Body of the studio, picked whole: a support on
        // that Body would depend on all of it, features that use this one included (a cycle)
        auto body = freecad_cast<PartDesign::Body*>(object);
        if (body
            && (body == activeBody
                || Part::BodyBase::isInOneStudio(activeBody, body->Tip.getValue()))) {
            App::DocumentObject* tip = body->Tip.getValue();
            if (tip && tip->isDerivedFrom<Part::Feature>() && elements.size() == 1) {
                Gui::SelectionChanges msg;
                msg.pDocName = faceSelection.getDocName();
                msg.pObjectName = tip->getNameInDocument();
                msg.pSubName = elements[0].c_str();
                msg.TypeName = tip->getTypeId().getName();
                msg.pTypeName = msg.TypeName.c_str();

                faceSelection = Gui::SelectionObject {msg};

                // automatically switch to 'Through' mode
                if (body == activeBody) {
                    setThroughModeOfBody(activeBody);
                }
            }
        }
    }

    void throwIfInvalid()
    {
        App::DocumentObject* object = faceSelection.getObject();
        std::vector<std::string> elements = faceSelection.getSubNames();

        Part::Feature* partobject = dynamic_cast<Part::Feature*>(object);
        if (!partobject) {
            throw WrongSelectionException();
        }

        if (elements.size() != 1) {
            throw WrongSelectionException();
        }

        // get the selected sub shape (a Face)
        const Part::TopoShape& shape = partobject->Shape.getValue();
        Part::TopoShape subshape(shape.getSubShape(elements[0].c_str()));
        if (subshape.isNull()) {
            throw WrongSupportException();
        }

        if (!subshape.isPlanar(Attacher::AttachEnginePlane::planarPrecision())) {
            throw SupportNotPlanarException();
        }
    }

    std::string getSupport() const
    {
        return faceSelection.getAsPropertyLinkSubString();
    }

    App::DocumentObject* getObject() const
    {
        return faceSelection.getObject();
    }

private:
    void setThroughModeOfBody(PartDesign::Body* activeBody)
    {
        // automatically switch to 'Through' mode
        PartDesignGui::ViewProviderBody* vpBody = dynamic_cast<PartDesignGui::ViewProviderBody*>(
            Gui::Application::Instance->getViewProvider(activeBody)
        );
        if (vpBody) {
            vpBody->DisplayModeBody.setValue("Through");
        }
    }

private:
    mutable Gui::SelectionObject faceSelection;
};

class SupportPlaneValidator
{
public:
    explicit SupportPlaneValidator(Gui::SelectionObject faceSelection)
        : faceSelection(faceSelection)
    {}

    std::string getSupport() const
    {
        return faceSelection.getAsPropertyLinkSubString();
    }

    App::DocumentObject* getObject() const
    {
        return faceSelection.getObject();
    }

private:
    mutable Gui::SelectionObject faceSelection;
};

class SketchPreselection
{
public:
    SketchPreselection(
        Gui::Document* guidocument,
        PartDesign::Body* activeBody,
        std::tuple<Gui::SelectionFilter, Gui::SelectionFilter, Gui::SelectionFilter> filter
    )
        : guidocument(guidocument)
        , activeBody(activeBody)
        , faceFilter(std::get<0>(filter))
        , planeFilter(std::get<1>(filter))
        , sketchFilter(std::get<2>(filter))
    {}

    bool matches()
    {
        return faceFilter.match() || planeFilter.match() || sketchFilter.match();
    }

    // True only when a single planar face or datum plane is selected (not a sketch).
    // Used for the fast-path that skips the attachment dialog.
    bool isSingleFaceOrPlane()
    {
        return (faceFilter.match() || planeFilter.match()) && !sketchFilter.match();
    }

    std::string getSupport() const
    {
        return supportString;
    }

    void createSupport()
    {
        createBodyOrThrow();

        // get the selected object
        App::DocumentObject* selectedObject {};

        if (faceFilter.match()) {
            Gui::SelectionObject faceSelObject = faceFilter.Result[0][0];
            SupportFaceValidator validator {faceSelObject};
            validator.handleSelectedBody(activeBody);
            validator.throwIfInvalid();

            selectedObject = validator.getObject();
            supportString = validator.getSupport();
        }
        else if (planeFilter.match()) {
            SupportPlaneValidator validator(planeFilter.Result[0][0]);
            selectedObject = validator.getObject();
            supportString = validator.getSupport();
        }
        else {
            // For a sketch, the support is the object itself with no sub-element.
            Gui::SelectionObject sketchSelObject = sketchFilter.Result[0][0];
            selectedObject = sketchSelObject.getObject();
            supportString = sketchSelObject.getAsPropertyLinkSubString();
        }

        handleIfSupportOutOfBody(selectedObject);
    }

    void createSketchOnSupport(const std::string& supportString)
    {
        // create Sketch on Face or Plane
        App::Document* appdocument = guidocument->getDocument();
        std::string FeatName = appdocument->getUniqueObjectName("Sketch");

        guidocument->openCommand(QT_TRANSLATE_NOOP("Command", "Sketch on Face"));
        FCMD_OBJ_CMD(activeBody, "newObject('Sketcher::SketchObject','" << FeatName << "')");
        sketchAtTheBar(activeBody->getDocument()->getObject(FeatName.c_str()), activeBody);
        auto Feat = activeBody->getDocument()->getObject(FeatName.c_str());
        FCMD_OBJ_CMD(Feat, "Label = 'Sketch'");
        FCMD_OBJ_CMD(Feat, "AttachmentSupport = " << supportString);
        if (sketchFilter.match()) {
            FCMD_OBJ_CMD(
                Feat,
                "MapMode = '" << Attacher::AttachEngine::getModeName(Attacher::mmObjectXY) << "'"
            );
        }
        else {  // For Face or Plane
            FCMD_OBJ_CMD(
                Feat,
                "MapMode = '" << Attacher::AttachEngine::getModeName(Attacher::mmFlatFace) << "'"
            );
        }
        Gui::Command::updateActive();
        PartDesignGui::setEdit(Feat, activeBody);
        markNewSketch(Feat);
    }

private:
    void createBodyOrThrow()
    {
        if (!activeBody) {
            activeBody = PartDesignGui::getBody(/* messageIfNot = */ true);
            if (activeBody) {
                tryAddNewBodyToActivePart();
            }
            else {
                throw RejectException();
            }
        }
    }

    void tryAddNewBodyToActivePart()
    {
        App::Part* activePart = PartDesignGui::getActivePart();
        if (activePart) {
            activePart->addObject(activeBody);
        }
    }

    void handleIfSupportOutOfBody(App::DocumentObject* selectedObject)
    {
        // FreeCAD-CH (ops#325): another part of the same studio is a cross-reference, with no
        // dialog
        if (!activeBody->hasObject(selectedObject)
            && !PartDesignGui::isStudioSelection(activeBody, selectedObject)) {
            if (!selectedObject->isDerivedFrom(App::Plane::getClassTypeId())) {
                // TODO check here if the plane associated with right part/body (2015-09-01, Fat-Zer)

                // check the prerequisites for the selected objects
                // the user has to decide which option we should take if external references are used
                //  TODO share this with UnifiedDatumCommand() (2015-10-20, Fat-Zer)
                QDialog dia(Gui::getMainWindow());
                PartDesignGui::Ui_DlgReference dlg;
                dlg.setupUi(&dia);
                dia.setModal(true);
                int result = dia.exec();
                if (result == QDialog::Rejected) {
                    throw RejectException();
                }

                if (!dlg.radioXRef->isChecked()) {
                    guidocument->openCommand(QT_TRANSLATE_NOOP("Command", "Make copy"));
                    try {
                        auto copy = makeCopy(selectedObject, dlg.radioIndependent->isChecked());
                        supportString = supportFromCopy(copy);
                    }
                    catch (const CopyMismatchException&) {
                        guidocument->abortCommand();
                        throw;
                    }
                    guidocument->commitCommand();
                }
            }
        }
    }

    App::DocumentObject* makeCopy(App::DocumentObject* selectedObject, bool independent)
    {
        std::string sub;
        if (faceFilter.match()) {
            sub = faceFilter.Result[0][0].getSubNames()[0];
        }
        QString refusal;
        auto copy = PartDesignGui::TaskFeaturePick::makeCopy(
            selectedObject,
            sub,
            independent,
            activeBody,
            &refusal
        );
        // nothing to attach to (PR 227 review L2: the null went into the body)
        if (!copy) {
            throw CopyMismatchException {
                refusal.isEmpty()
                    ? QObject::tr("'%1' can't be copied. Make a cross-reference instead.")
                          .arg(QString::fromUtf8(selectedObject->Label.getValue()))
                    : refusal,
                QObject::tr("No copy")
            };
        }

        // The picked face on the copy (ops#244 P1: Face1, whatever face was picked, on a copy of
        // a primitive on a base, which keeps the original's elements): the same index on a copy
        // that has the original's elements, once it's shown to be the same face (PR 223 review N1),
        // or Face1 of a shape binder of that face
        copiedFace = "Face1";
        if (!sub.empty()) {
            const std::optional<std::string> element =
                PartDesignGui::TaskFeaturePick::copiedElement(selectedObject, copy, sub);
            if (!element) {
                const std::string index = Data::oldElementName(sub.c_str());
                // removed here too, not left to the command's abort (PR 223 verification L2)
                copy->getDocument()->removeObject(copy->getNameInDocument());
                const QString label = QString::fromUtf8(selectedObject->Label.getValue());
                throw CopyMismatchException {
                    QObject::tr(
                        "%1 of '%2' is another face on its copy, whose shape differs (or the "
                        "face can't be read). If '%2' isn't up to date, recompute it and select "
                        "the face again; otherwise make a cross-reference instead."
                    )
                        .arg(QString::fromStdString(index), label)
                };
            }
            if (!element->empty()) {
                copiedFace = *element;
            }
        }

        addToBodyOrPart(copy);

        return copy;
    }

    std::string supportFromCopy(App::DocumentObject* copy)
    {
        std::string supportString;
        if (planeFilter.match()) {
            supportString = Gui::Command::getObjectCmd(copy, "(", ",'')");
        }
        else {
            // it is ensured that only a single face is selected, hence it is Face1 of a
            // shapebinder, or the picked face of a copy with the original's elements (makeCopy
            // above)
            const std::string end = ",'" + copiedFace + "')";
            supportString = Gui::Command::getObjectCmd(copy, "(", end.c_str());
        }
        return supportString;
    }

    void addToBodyOrPart(App::DocumentObject* object)
    {
        auto activePart = PartDesignGui::getPartFor(activeBody, false);
        if (activeBody) {
            activeBody->addObject(object);
        }
        else if (activePart) {
            activePart->addObject(object);
        }
    }

private:
    Gui::Document* guidocument;
    PartDesign::Body* activeBody;
    Gui::SelectionFilter faceFilter;
    Gui::SelectionFilter planeFilter;
    Gui::SelectionFilter sketchFilter;
    std::string supportString;
    std::string copiedFace {"Face1"};
};

class PlaneFinder
{
public:
    PlaneFinder(App::Document* appdocument, PartDesign::Body* activeBody)
        : appdocument(appdocument)
        , activeBody(activeBody)
    {}

    std::vector<App::DocumentObject*> getPlanes() const
    {
        return planes;
    }

    std::vector<PartDesignGui::TaskFeaturePick::featureStatus> getStatus() const
    {
        return status;
    }

    unsigned countValidPlanes() const
    {
        return validPlaneCount;
    }

    void findBasePlanes()
    {
        try {
            tryFindBasePlanes();
        }
        catch (const Base::Exception& ex) {
            Base::Console().error("%s\n", ex.what());
        }
    }

    void findDatumPlanes()
    {
        App::GeoFeatureGroupExtension* geoGroup = getGroupExtensionOfBody();
        const std::vector<Base::Type> types
            = {PartDesign::Plane::getClassTypeId(), App::Plane::getClassTypeId()};
        auto datumPlanes = appdocument->getObjectsOfType(types);

        for (auto plane : datumPlanes) {
            if (std::find(planes.begin(), planes.end(), plane) != planes.end()) {
                continue;  // Skip if already in planes (for base planes)
            }

            planes.push_back(plane);
            // Check whether this plane belongs to the active body
            if (activeBody->hasObject(plane, true)) {
                if (!activeBody->isAfterInsertPoint(plane)) {
                    validPlaneCount++;
                    status.push_back(PartDesignGui::TaskFeaturePick::validFeature);
                }
                else {
                    status.push_back(PartDesignGui::TaskFeaturePick::afterTip);
                }
            }
            else {
                PartDesign::Body* planeBody = PartDesign::Body::findBodyOf(plane);
                if (planeBody) {
                    if ((geoGroup && geoGroup->hasObject(planeBody, true))
                        || !App::GeoFeatureGroupExtension::getGroupOfObject(planeBody)) {
                        status.push_back(PartDesignGui::TaskFeaturePick::otherBody);
                    }
                    else {
                        status.push_back(PartDesignGui::TaskFeaturePick::otherPart);
                    }
                }
                else {
                    if ((geoGroup && geoGroup->hasObject(plane, true))
                        || App::GeoFeatureGroupExtension::getGroupOfObject(plane)) {
                        status.push_back(PartDesignGui::TaskFeaturePick::otherPart);
                    }
                    else {
                        status.push_back(PartDesignGui::TaskFeaturePick::notInBody);
                    }
                }
            }
        }
    }

    void findShapeBinderPlanes()
    {

        // Collect also shape binders consisting of a single planar face
        auto shapeBinders(appdocument->getObjectsOfType(PartDesign::ShapeBinder::getClassTypeId()));
        auto binders(appdocument->getObjectsOfType(PartDesign::SubShapeBinder::getClassTypeId()));
        shapeBinders.insert(shapeBinders.end(), binders.begin(), binders.end());
        for (auto binder : shapeBinders) {
            // Check whether this plane belongs to the active body
            if (activeBody->hasObject(binder)) {
                Part::TopoShape shape = static_cast<Part::Feature*>(binder)->Shape.getShape();
                if (shape.isPlanar()) {
                    if (!activeBody->isAfterInsertPoint(binder)) {
                        validPlaneCount++;
                        planes.push_back(binder);
                        status.push_back(PartDesignGui::TaskFeaturePick::validFeature);
                    }
                }
            }
        }
    }

private:
    void tryFindBasePlanes()
    {
        auto* origin = activeBody->getOrigin();
        for (auto plane : origin->planes()) {
            planes.push_back(plane);
            status.push_back(PartDesignGui::TaskFeaturePick::basePlane);
            validPlaneCount++;
        }
    }

    App::GeoFeatureGroupExtension* getGroupExtensionOfBody() const
    {
        App::GeoFeatureGroupExtension* geoGroup {nullptr};
        if (activeBody) {
            auto group(App::GeoFeatureGroupExtension::getGroupOfObject(activeBody));
            if (group) {
                geoGroup = group->getExtensionByType<App::GeoFeatureGroupExtension>();
            }
        }

        return geoGroup;
    }

private:
    App::Document* appdocument;
    PartDesign::Body* activeBody;
    unsigned validPlaneCount = 0;
    std::vector<App::DocumentObject*> planes;
    std::vector<PartDesignGui::TaskFeaturePick::featureStatus> status;
};

class SketchRequestSelection
{
public:
    SketchRequestSelection(Gui::Document* guidocument, PartDesign::Body* activeBody)
        : guidocument(guidocument)
        , activeBody(activeBody)
    {}

    void findSupport()
    {
        try {
            // Start command early, so undo will undo any Body creation
            guidocument->openCommand(QT_TRANSLATE_NOOP("Command", "New Sketch"));
            tryFindSupport();
        }
        catch (const RejectException&) {
            guidocument->abortCommand();
            throw;
        }
        catch (const MissingPlanesException&) {
            guidocument->abortCommand();
            throw;
        }
    }

private:
    void tryFindSupport()
    {
        createBodyOrThrow();

        createSketchAndShowAttachment();
    }

    void createBodyOrThrow()
    {
        if (!activeBody) {
            App::Document* appdocument = guidocument->getDocument();
            activeBody = PartDesignGui::makeBody(appdocument);
            if (activeBody) {
                tryAddNewBodyToActivePart();
            }
            else {
                throw RejectException();
            }
        }
    }

    void tryAddNewBodyToActivePart()
    {
        App::Part* activePart = PartDesignGui::getActivePart();
        if (activePart) {
            activePart->addObject(activeBody);
        }
    }

    // The Origin raised, by name: the dialog's callbacks reset that one even when the Body is
    // gone or raisedOrigin's answer changed in between (ops#1396 review)
    App::DocumentObjectT setOriginTemporaryVisibility()
    {
        auto* origin = raisedOrigin(activeBody);
        auto* vpo = dynamic_cast<Gui::ViewProviderCoordinateSystem*>(
            Gui::Application::Instance->getViewProvider(origin)
        );
        if (vpo) {
            vpo->setTemporaryVisibility(Gui::DatumElement::Planes | Gui::DatumElement::Axes);
            vpo->setPlaneLabelVisibility(true);
        }
        return App::DocumentObjectT(origin);
    }

    void createSketchAndShowAttachment()
    {
        // A new part studio shows its planes (Std_New, ops#605 2f): the dialog's own temporary
        // visibility ends with it, so they are shown again after it (ops#626)
        const bool studioPlanes = studioPlanesShown(activeBody);
        const App::DocumentObjectT originRef = setOriginTemporaryVisibility();

        // Capture selection before clearing it to pre-populate the attachment dialog.
        // This mirrors UnifiedDatumCommand: use attacher to find the best fit mode.
        App::PropertyLinkSubList support;
        Gui::Selection().getAsPropertyLinkSubList(support);
        support.removeValue(activeBody);

        // Don't pre-populate when the selection contains sketches. A sketch selected
        // from prior work should not automatically become the attachment reference —
        // the user can choose a face or plane in the dialog.
        bool hasSketch = std::ranges::any_of(support.getValues(), [](App::DocumentObject* obj) {
            return obj && obj->isDerivedFrom<Part::Part2DObject>();
        });

        // Create sketch
        App::Document* doc = activeBody->getDocument();
        std::string FeatName = doc->getUniqueObjectName("Sketch");
        FCMD_OBJ_CMD(activeBody, "newObject('Sketcher::SketchObject','" << FeatName << "')");
        sketchAtTheBar(activeBody->getDocument()->getObject(FeatName.c_str()), activeBody);
        auto sketch = doc->getObject(FeatName.c_str());
        FCMD_OBJ_CMD(sketch, "Label = 'Sketch'");

        if (!hasSketch && support.getSize() > 0) {
            if (auto* pcAttach = sketch->getExtensionByType<Part::AttachExtension>()) {
                pcAttach->attacher().setReferences(support);
                Attacher::SuggestResult sugr;
                pcAttach->attacher().suggestMapModes(sugr);
                if (sugr.message == Attacher::SuggestResult::srOK) {
                    FCMD_OBJ_CMD(sketch, "AttachmentSupport = " << support.getPyReprString());
                    FCMD_OBJ_CMD(
                        sketch,
                        "MapMode = '" << Attacher::AttachEngine::getModeName(sugr.bestFitMode) << "'"
                    );
                    Gui::Command::updateActive();
                }
            }
        }

        // The attachment dialog can outlive the body and sketch (e.g. they are deleted while it
        // is open), so the callbacks look them up by name instead of holding raw pointers.
        auto onAccept = [bodyRef = App::DocumentObjectT(activeBody),
                         sketchRef = App::DocumentObjectT(sketch),
                         originRef,
                         studioPlanes]() {
            // The raised Origin goes back first, Body or not: a studio's Origin outlives it
            resetOriginVisibility(originRef);
            // The studio's planes stay (ops#626)
            if (studioPlanes) {
                showStudioPlanes(originView(originRef));
            }
            auto* partDesignBody = bodyRef.getObjectAs<PartDesign::Body>();
            if (!partDesignBody) {
                return;
            }

            Gui::Selection().clearSelection();

            if (auto* sketchObj = sketchRef.getObject()) {
                PartDesignGui::setEdit(sketchObj, partDesignBody);
                markNewSketch(sketchObj);
            }
        };
        auto onReject = [originRef, studioPlanes]() {
            resetOriginVisibility(originRef);
            if (studioPlanes) {
                showStudioPlanes(originView(originRef));
            }
        };

        Gui::Selection().clearSelection();

        // Open attachment dialog
        auto* vps = dynamic_cast<SketcherGui::ViewProviderSketch*>(
            Gui::Application::Instance->getViewProvider(sketch)
        );
        vps->showAttachmentEditor(onAccept, onReject);
    }

    static Gui::ViewProviderCoordinateSystem* originView(const App::DocumentObjectT& originRef)
    {
        App::DocumentObject* origin = originRef.getObject();
        return origin ? dynamic_cast<Gui::ViewProviderCoordinateSystem*>(
                            Gui::Application::Instance->getViewProvider(origin)
                        )
                      : nullptr;
    }

    static void resetOriginVisibility(const App::DocumentObjectT& originRef)
    {
        if (auto* vpo = originView(originRef)) {
            vpo->resetTemporaryVisibility();
            vpo->resetTemporarySize();
            vpo->setPlaneLabelVisibility(false);
        }
    }

    void findAndSelectPlane()
    {
        App::Document* appdocument = guidocument->getDocument();
        PlaneFinder planeFinder {appdocument, activeBody};

        planeFinder.findBasePlanes();
        planeFinder.findDatumPlanes();
        planeFinder.findShapeBinderPlanes();

        std::vector<App::DocumentObject*> planes = planeFinder.getPlanes();
        std::vector<PartDesignGui::TaskFeaturePick::featureStatus> status = planeFinder.getStatus();
        unsigned validPlaneCount = planeFinder.countValidPlanes();

        for (auto& plane : planes) {
            auto* planeViewProvider
                = Gui::Application::Instance->getViewProvider<Gui::ViewProviderPlane>(plane);

            // skip updating planes from coordinate systems
            if (!planeViewProvider || !planeViewProvider->getRole().empty()) {
                continue;
            }

            planeViewProvider->setLabelVisibility(true);
            planeViewProvider->setTemporaryScale(
                Gui::ViewParams::instance()->getDatumTemporaryScaleFactor()
            );
        }

        //
        // Lambda definitions
        //
        App::Document* documentOfBody = appdocument;
        PartDesign::Body* partDesignBody = activeBody;

        auto restorePlaneVisibility = [planes]() {
            for (auto& plane : planes) {
                auto* planeViewProvider
                    = Gui::Application::Instance->getViewProvider<Gui::ViewProviderPlane>(plane);
                if (!planeViewProvider) {
                    continue;
                }

                planeViewProvider->resetTemporarySize();
                planeViewProvider->setLabelVisibility(false);
            }
        };

        // Determines if user made a valid selection in dialog
        auto acceptFunction =
            [restorePlaneVisibility](const std::vector<App::DocumentObject*>& features) -> bool {
            restorePlaneVisibility();
            return !features.empty();
        };

        // Called by dialog when user hits "OK" and accepter returns true
        auto processFunction = [documentOfBody,
                                partDesignBody](const std::vector<App::DocumentObject*>& features) {
            SketchRequestSelection::createSketch(documentOfBody, partDesignBody, features);
        };

        // Called by dialog for "Cancel", or "OK" if accepter returns false
        std::string docname = documentOfBody->getName();
        auto rejectFunction = [docname, restorePlaneVisibility]() {
            restorePlaneVisibility();
            Gui::Document* document = Gui::Application::Instance->getDocument(docname.c_str());
            if (document) {
                document->abortCommand();
            }
        };

        //
        // End of lambda definitions
        //

        if (validPlaneCount == 0) {
            throw MissingPlanesException();
        }
        else if (validPlaneCount == 1) {
            processFunction(planes);
        }
        else if (validPlaneCount > 1) {
            checkForShownDialog();
            Gui::Selection().clearSelection();

            // Show dialog and let user pick plane
            Gui::Control().showDialog(new PartDesignGui::TaskDlgFeaturePick(
                planes,
                status,
                acceptFunction,
                processFunction,
                true,
                rejectFunction
            ));
        }
    }

    void checkForShownDialog()
    {
        App::Document* appdocument = guidocument->getDocument();
        Gui::TaskView::TaskDialog* dlg = Gui::Control().activeDialog(appdocument);
        PartDesignGui::TaskDlgFeaturePick* pickDlg
            = qobject_cast<PartDesignGui::TaskDlgFeaturePick*>(dlg);
        if (dlg && !pickDlg) {
            QMessageBox msgBox(Gui::getMainWindow());
            msgBox.setText(QObject::tr("A dialog is already open in the task panel"));
            msgBox.setInformativeText(QObject::tr("Close this dialog?"));
            msgBox.setStandardButtons(QMessageBox::Yes | QMessageBox::No);
            msgBox.setDefaultButton(QMessageBox::Yes);
            int ret = msgBox.exec();
            if (ret == QMessageBox::Yes) {
                Gui::Control().closeDialog();
            }
            else {
                throw RejectException();
            }
        }

        if (dlg) {
            Gui::Control().closeDialog();
        }
    }

    static void createSketch(
        App::Document* documentOfBody,
        PartDesign::Body* partDesignBody,
        const std::vector<App::DocumentObject*>& features
    )
    {
        // may happen when the user switched to an empty document while the
        // dialog is open
        if (features.empty()) {
            return;
        }
        std::string FeatName = documentOfBody->getUniqueObjectName("Sketch");
        auto* plane = static_cast<App::Plane*>(features.front());
        auto* lcs = plane->getLCS();

        std::string supportString;
        if (lcs) {
            supportString = Gui::Command::getObjectCmd(lcs, "(") + ",['"
                + plane->getNameInDocument() + "'])";
        }
        else {
            supportString = Gui::Command::getObjectCmd(plane, "(", ",[''])");
        }

        App::Document* doc = partDesignBody->getDocument();
        if (!doc->hasPendingTransaction()) {
            doc->openTransaction(QT_TRANSLATE_NOOP("Command", "New Sketch"));
        }

        FCMD_OBJ_CMD(partDesignBody, "newObject('Sketcher::SketchObject','" << FeatName << "')");
        sketchAtTheBar(partDesignBody->getDocument()->getObject(FeatName.c_str()), partDesignBody);
        auto Feat = doc->getObject(FeatName.c_str());
        FCMD_OBJ_CMD(Feat, "Label = 'Sketch'");
        FCMD_OBJ_CMD(Feat, "AttachmentSupport = " << supportString);
        FCMD_OBJ_CMD(
            Feat,
            "MapMode = '" << Attacher::AttachEngine::getModeName(Attacher::mmFlatFace) << "'"
        );
        Gui::Command::updateActive();  // Make sure the AttachmentSupport's Placement property is updated
        PartDesignGui::setEdit(Feat, partDesignBody);
        markNewSketch(Feat);
    }

private:
    Gui::Document* guidocument;
    PartDesign::Body* activeBody;
};

// FreeCAD-CH (ops#640, rank 2): New Sketch with no plane to take, in Onshape's way (hands-on C-1).
// The sketch opens with no plane, its Sketch plane field armed under a "Select a sketch plane"
// banner, and the Body's planes shown; a sketch tool started before a pick is cancelled, so
// nothing is drawn before the plane is picked. No attachment dialog, no list of planes.
void createSketchToPickPlane(Gui::Document* guidocument, PartDesign::Body* activeBody)
{
    App::Document* appdocument = guidocument->getDocument();
    // Undo takes the Body made for it too
    guidocument->openCommand(QT_TRANSLATE_NOOP("Command", "New Sketch"));
    if (!activeBody) {
        activeBody = PartDesignGui::makeBody(appdocument);
        if (!activeBody) {
            guidocument->abortCommand();
            return;
        }
        if (App::Part* activePart = PartDesignGui::getActivePart()) {
            activePart->addObject(activeBody);
        }
    }
    std::string FeatName = appdocument->getUniqueObjectName("Sketch");
    FCMD_OBJ_CMD(activeBody, "newObject('Sketcher::SketchObject','" << FeatName << "')");
    sketchAtTheBar(activeBody->getDocument()->getObject(FeatName.c_str()), activeBody);
    auto sketch = appdocument->getObject(FeatName.c_str());
    if (!sketch) {
        guidocument->abortCommand();
        return;
    }
    FCMD_OBJ_CMD(sketch, "Label = 'Sketch'");
    // No plane yet: the first pick in the Sketch plane field gives it one
    FCMD_OBJ_CMD(
        sketch,
        "MapMode = '" << Attacher::AttachEngine::getModeName(Attacher::mmDeactivated) << "'"
    );
    Gui::Command::updateActive();
    Gui::Selection().clearSelection();
    PartDesignGui::setEdit(sketch, activeBody);
    markNewSketch(sketch);
    // The box shows the Body's planes for the pick, for the dialog's life when they weren't shown
    // (a new part studio's stay shown, ops#626)
    if (TaskSketchPlane* box = TaskSketchPlane::ofActiveDialog()) {
        box->awaitPlane();
    }
}

// FreeCAD-CH (ops#640, J1T B): New Sketch with the Part Studio's own Top, Front or Right selected
// (the Features list's rows, or the plane in the view): the sketch goes on it, in the active Body
// or, in a studio with no part yet, a new Body there, as Onshape's sketch on Top asks nothing (the
// stock path asked for an active Body). The Body's own plane stands for the studio's
// (BodyBase::studioOriginFeature). False, nothing done, for any other selection.
bool createSketchOnStudioPlane(Gui::Document* guidocument, PartDesign::Body* activeBody)
{
    App::Document* appdocument = guidocument->getDocument();
    const auto selection = Gui::Selection().getSelection(appdocument->getName());
    if (selection.size() != 1) {
        return false;
    }
    auto plane = freecad_cast<App::Plane*>(selection.front().pObject);
    App::LocalCoordinateSystem* lcs = plane ? plane->getLCS() : nullptr;
    if (!lcs) {
        return false;
    }
    App::Part* studio = nullptr;
    for (auto user : lcs->getInList()) {
        auto part = freecad_cast<App::Part*>(user);
        if (part && part->Origin.getValue() == lcs) {
            studio = part;
            break;
        }
    }
    const Base::Type assembly = Base::Type::fromName("Assembly::AssemblyObject");
    if (!studio || (!assembly.isBad() && studio->isDerivedFrom(assembly))) {
        return false;  // a Body's own plane, or an assembly's: the usual way
    }
    App::DocumentObject* own = nullptr;
    if (activeBody) {
        own = Part::BodyBase::studioOriginFeature(activeBody, plane);
        if (!own) {
            return false;  // another studio's plane, or the Body placed off the studio's origin
        }
        guidocument->openCommand(QT_TRANSLATE_NOOP("Command", "New Sketch"));
    }
    else {
        if (PartDesignGui::getActivePart() != studio) {
            return false;
        }
        // Undo takes the Body made for it too
        guidocument->openCommand(QT_TRANSLATE_NOOP("Command", "New Sketch"));
        activeBody = PartDesignGui::makeBody(appdocument);
        if (!activeBody) {
            guidocument->abortCommand();
            return true;
        }
        studio->addObject(activeBody);
        own = Part::BodyBase::studioOriginFeature(activeBody, plane);
        if (!own) {
            guidocument->abortCommand();
            return false;
        }
    }
    std::string FeatName = appdocument->getUniqueObjectName("Sketch");
    FCMD_OBJ_CMD(activeBody, "newObject('Sketcher::SketchObject','" << FeatName << "')");
    sketchAtTheBar(activeBody->getDocument()->getObject(FeatName.c_str()), activeBody);
    auto sketch = appdocument->getObject(FeatName.c_str());
    if (!sketch) {
        guidocument->abortCommand();
        return true;
    }
    FCMD_OBJ_CMD(sketch, "Label = 'Sketch'");
    FCMD_OBJ_CMD(sketch, "AttachmentSupport = (" << Gui::Command::getObjectCmd(own) << ",[''])");
    FCMD_OBJ_CMD(
        sketch,
        "MapMode = '" << Attacher::AttachEngine::getModeName(Attacher::mmFlatFace) << "'"
    );
    Gui::Command::updateActive();
    Gui::Selection().clearSelection();
    PartDesignGui::setEdit(sketch, activeBody);
    markNewSketch(sketch);
    return true;
}

}  // namespace

SketchWorkflow::SketchWorkflow(Gui::Document* document)
    : guidocument(document)
{
    appdocument = guidocument->getDocument();
}

void SketchWorkflow::createSketch()
{
    try {
        tryCreateSketch();
    }
    catch (const RejectException&) {
    }
    catch (const WrongSelectionException&) {
        QMessageBox::warning(
            Gui::getMainWindow(),
            QObject::tr("Several sub-elements selected"),
            QObject::tr("Select a single face as support for a sketch!")
        );
    }
    catch (const WrongSupportException&) {
        QMessageBox::warning(
            Gui::getMainWindow(),
            QObject::tr("No support face selected"),
            QObject::tr("Select a face as support for a sketch!")
        );
    }
    catch (const SupportNotPlanarException&) {
        QMessageBox::warning(
            Gui::getMainWindow(),
            QObject::tr("No planar support"),
            QObject::tr("Need a planar face as support for a sketch!")
        );
    }
    catch (const MissingPlanesException&) {
        QMessageBox::warning(
            Gui::getMainWindow(),
            QObject::tr("No valid planes in this document"),
            QObject::tr("Create a plane first or select a face to sketch on")
        );
    }
    catch (const CopyMismatchException& e) {
        QMessageBox::warning(Gui::getMainWindow(), e.title, e.message);
    }
}

void SketchWorkflow::tryCreateSketch()
{
    auto result = shouldCreateBody();
    auto shouldMakeBody = std::get<0>(result);
    activeBody = std::get<1>(result);
    if (shouldAbort(shouldMakeBody)) {
        return;
    }
    // FreeCAD-CH (ops#640): no new part outside a Part Studio tab (an Assembly's), refused before
    // any pick or dialog
    if (shouldMakeBody && PartDesignGui::refuseNewPartOutsideStudio(appdocument)) {
        return;
    }

    bool useAttachment = App::GetApplication()
                             .GetParameterGroupByPath(
                                 "User parameter:BaseApp/Preferences/Mod/PartDesign"
                             )
                             ->GetBool("NewSketchUseAttachmentDialog", false);

    bool shiftHeld = QApplication::queryKeyboardModifiers() & Qt::ShiftModifier;

    // FreeCAD-CH (ops#640, J1T B): the studio's own Top, Front or Right selected
    if (!useAttachment && !shiftHeld && Gui::ForkKeymap::isOnshape()
        && createSketchOnStudioPlane(guidocument, activeBody)) {
        return;
    }

    auto filters = getFilters();
    SketchPreselection sketchOnFace {guidocument, activeBody, filters};

    // Fast path: single face or datum plane, preference off, Shift not held.
    // If the face turns out to be non-planar or otherwise invalid, fall through
    // to the attachment dialog instead of showing an error.
    // A selected sketch, multiple references, no selection, Shift, or preference on
    // all go through the attachment dialog.
    if (!useAttachment && !shiftHeld && sketchOnFace.isSingleFaceOrPlane()) {
        try {
            sketchOnFace.createSupport();
            sketchOnFace.createSketchOnSupport(sketchOnFace.getSupport());
            return;
        }
        catch (const WrongSupportException&) {
            // Fall through to attachment dialog
        }
        catch (const WrongSelectionException&) {
            // Fall through to attachment dialog
        }
        catch (const SupportNotPlanarException&) {
            // Fall through to attachment dialog
        }
    }

    // FreeCAD-CH (ops#640, rank 2): with Onshape's keymap, anything but a single planar face or
    // plane (nothing, a curved face, a sketch, several references) opens the sketch with no plane
    // and its Sketch plane field armed (hands-on C-1). Shift and the preference still give the
    // attachment dialog.
    if (!useAttachment && !shiftHeld && Gui::ForkKeymap::isOnshape()) {
        createSketchToPickPlane(guidocument, activeBody);
        return;
    }

    SketchRequestSelection requestSelection {guidocument, activeBody};
    requestSelection.findSupport();
}

// FreeCAD-CH (R6T-1): Utils.cpp's, the Bodies of the view's typed tab
namespace PartDesignGui
{
std::vector<App::DocumentObject*> tabBodies(App::Document* doc, Gui::MDIView* view);
}

std::tuple<bool, PartDesign::Body*> SketchWorkflow::shouldCreateBody()
{
    auto shouldMakeBody {false};

    // We need either an active Body, or for there to be no Body
    // objects (in which case, just make one) to make a new sketch.
    // If we are inside a link, we need to use its placement.
    App::DocumentObject* topParent;
    PartDesign::Body* pdBody
        = PartDesignGui::getBody(/* messageIfNot = */ false, true, true, &topParent);
    if (pdBody && topParent->isLink()) {
        auto* xLink = dynamic_cast<App::Link*>(topParent);
        pdBody->Placement.setValue(xLink->Placement.getValue());
    }
    if (!pdBody) {
        // FreeCAD-CH (ops#793): no part active (after a reopen nothing is) and a face, edge or
        // feature of one of the tab's parts picked: that part, with no question, as Onshape's
        // sketch on a face is the face's part's (the walk's "Active Body Required" on reopen)
        const auto bodies = PartDesignGui::tabBodies(appdocument, nullptr);
        for (auto& sel : Gui::Selection().getSelectionEx(appdocument->getName())) {
            App::DocumentObject* obj = sel.getObject();
            auto owner = freecad_cast<PartDesign::Body*>(obj);
            if (!owner && obj) {
                owner = PartDesign::Body::findBodyOf(obj);
            }
            if (owner && std::ranges::find(bodies, owner) != bodies.end()) {
                pdBody = owner;
            }
            break;
        }
    }
    if (!pdBody) {
        // FreeCAD-CH (R6T-1): under the typed tabs a sketch in a studio with no part makes one
        // there, as Onshape's sketch in an empty Part Studio does
        if (PartDesignGui::tabBodies(appdocument, nullptr).empty()) {
            shouldMakeBody = true;
        }
        else {
            PartDesignGui::DlgActiveBody dia(Gui::getMainWindow(), appdocument);
            if (dia.exec() == QDialog::Accepted) {
                pdBody = dia.getActiveBody();
            }
        }
    }

    return std::make_tuple(shouldMakeBody, pdBody);
}

bool SketchWorkflow::shouldAbort(bool shouldMakeBody) const
{
    return !shouldMakeBody && !activeBody;
}

std::tuple<Gui::SelectionFilter, Gui::SelectionFilter, Gui::SelectionFilter> SketchWorkflow::getFilters() const
{
    // Hint:
    // The behaviour of this command has changed with respect to a selected sketch:
    // It doesn't try any more to edit a selected sketch but always tries to create
    // a new sketch.
    // See https://forum.freecad.org/viewtopic.php?f=3&t=44070

    Gui::SelectionFilter FaceFilter("SELECT Part::Feature SUBELEMENT Face COUNT 1");
    Gui::SelectionFilter PlaneFilter("SELECT App::Plane COUNT 1", activeBody);
    Gui::SelectionFilter PlaneFilter2("SELECT PartDesign::Plane COUNT 1", activeBody);
    Gui::SelectionFilter SketchFilter("SELECT Part::Part2DObject COUNT 1", activeBody);

    if (PlaneFilter2.match()) {
        PlaneFilter = PlaneFilter2;
    }

    return std::make_tuple(FaceFilter, PlaneFilter, SketchFilter);
}
