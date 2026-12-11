// SPDX-License-Identifier: LGPL-2.1-or-later

/***************************************************************************
 *   Copyright (C) 2015 Alexander Golubev (Fat-Zer) <fatzer2@gmail.com>    *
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
#include <set>
#include <QMessageBox>
#include <QVariant>
#include <gp_Pln.hxx>
#include <Precision.hxx>


#include <App/Origin.h>
#include <App/Datums.h>
#include <App/GroupExtension.h>
#include <App/Link.h>
#include <App/Part.h>
#include <App/DocumentTabs.h>
#include <Base/Tools.h>
#include <Gui/Application.h>
#include <Gui/CommandT.h>
#include <Gui/Document.h>
#include <Gui/DocumentTabBar.h>
#include <Gui/ForkKeymap.h>
#include <Gui/MainWindow.h>
#include <Gui/MDIView.h>
#include <Gui/Selection/Selection.h>
#include <Gui/ViewProviderCoordinateSystem.h>
#include <Mod/PartDesign/App/Body.h>
#include <Mod/PartDesign/App/Feature.h>
#include <Mod/PartDesign/App/FeatureBoolean.h>
#include <Mod/PartDesign/App/FeatureSketchBased.h>
#include <Mod/PartDesign/App/PartDesignParameter.h>
#include <Mod/PartDesign/App/StudioList.h>
#include <Mod/Sketcher/App/SketchObject.h>

#include "Utils.h"
#include "DlgActiveBody.h"
#include "ReferenceSelection.h"
#include "WorkflowManager.h"


FC_LOG_LEVEL_INIT("PartDesignGui", true, true)

//===========================================================================
// Helper for Body
//===========================================================================
using namespace Attacher;

namespace PartDesignGui
{

// TODO: Refactor DocumentObjectItem::getSubName() that has similar logic
App::DocumentObject* getParent(App::DocumentObject* obj, std::string& subname)
{
    auto inlist = obj->getInList();
    for (auto it : inlist) {
        if (it->hasExtension(App::GeoFeatureGroupExtension::getExtensionClassTypeId())) {
            std::string parent;
            parent += obj->getNameInDocument();
            parent += '.';
            subname = parent + subname;
            return getParent(it, subname);
        }
    }

    return obj;
}

bool setEdit(App::DocumentObject* obj, PartDesign::Body* body)
{
    if (!obj || !obj->isAttachedToDocument()) {
        FC_ERR("invalid object");
        return false;
    }
    if (!body) {
        body = getBodyFor(obj, false);
        // FreeCAD-CH (ops#654 S4): a studio feature (an owner) belongs to no Body; its dialog
        // opens on it in the studio
        if (!body && PartDesign::isStudioOwner(obj)) {
            Gui::cmdGuiDocument(
                obj,
                std::ostringstream() << "setEdit(" << Gui::Command::getObjectCmd(obj) << ", 0)"
            );
            return true;
        }
        if (!body) {
            FC_ERR("no body found");
            return false;
        }
    }
    auto* activeView = Gui::Application::Instance->activeView();
    if (!activeView) {
        return false;
    }
    App::DocumentObject* parent = nullptr;
    std::string subname;
    auto activeBody = activeView->getActiveObject<PartDesign::Body*>(PDBODYKEY, &parent, &subname);
    if (activeBody != body) {
        parent = obj;
        subname.clear();
    }
    else {
        subname += obj->getNameInDocument();
        subname += '.';
    }

    Gui::cmdGuiDocument(
        parent,
        std::ostringstream() << "setEdit(" << Gui::Command::getObjectCmd(parent) << ", 0, '"
                             << subname << "')"
    );
    return true;
}

namespace
{
// Why a command can't add to `body`: it is merged into another part, and not rolled back before
// its merged feature (FreeCAD-CH ops#325), or empty
QString mergedBodyRefusal(const PartDesign::Body* body)
{
    PartDesign::Boolean* merge = PartDesign::Boolean::mergeOf(body);
    PartDesign::Body* survivor = merge ? PartDesign::Body::findBodyOf(merge) : nullptr;
    if (!survivor) {
        return {};
    }
    const std::vector<App::DocumentObject*> group = body->Group.getValues();
    const auto tip = std::ranges::find(group, body->Tip.getValue());
    for (auto merged : merge->Group.getValues()) {
        const auto at = std::ranges::find(group, merged);
        if (at != group.end() && tip != group.end() && tip >= at) {
            return QObject::tr(
                       "%1 is merged into %2 at %3; a feature added after it doesn't reach the "
                       "merge. Roll %1 back before %3 to insert there, or delete the Merge."
            )
                .arg(
                    QString::fromUtf8(body->Label.getValue()),
                    QString::fromUtf8(survivor->Label.getValue()),
                    QString::fromUtf8(merged->Label.getValue())
                );
        }
    }
    return {};
}
}  // namespace

// FreeCAD-CH (ops#640 round 6, R6T-1): the Bodies a command may take as its part. Under the
// typed tabs only those of the tab @p view shows (the document's active view when null), as a
// command in an Onshape Part Studio sees only that studio's parts; else all of the document's.
// Declared where it is used (no header names it)
std::vector<App::DocumentObject*> tabBodies(App::Document* doc, Gui::MDIView* view);
std::vector<App::DocumentObject*> tabBodies(App::Document* doc, Gui::MDIView* view)
{
    std::vector<App::DocumentObject*> bodies;
    if (!doc) {
        return bodies;
    }
    bodies = doc->getObjectsOfType(PartDesign::Body::getClassTypeId());
    if (!Gui::DocumentTabs::isOn()) {
        return bodies;
    }
    if (!view) {
        auto gdoc = Gui::Application::Instance->getDocument(doc);
        view = gdoc ? gdoc->getActiveView() : nullptr;
    }
    const std::string tab = view ? Gui::DocumentTabs::tabOfView(view) : std::string();
    if (tab.empty()) {
        return bodies;
    }
    std::erase_if(bodies, [&tab](const App::DocumentObject* body) {
        return App::DocumentTabs::tabNameOf(body) != tab;
    });
    return bodies;
}

/*!
 * \brief Return active body or show a warning message.
 * If \a autoActivate is true (the default) then if there is
 * only single body in the document it will be activated.
 * \param messageIfNot
 * \param autoActivate
 * \return Body
 */
PartDesign::Body* getBody(
    bool messageIfNot,
    bool autoActivate,
    bool assertModern,
    App::DocumentObject** topParent,
    std::string* subname
)
{
    PartDesign::Body* activeBody = nullptr;
    Gui::MDIView* activeView = Gui::Application::Instance->activeView();

    if (activeView) {
        auto doc = activeView->getAppDocument();
        // FreeCAD-CH (R6T-1): under the typed tabs, the single Body of the view's tab
        const auto bodies = tabBodies(doc, activeView);
        bool singleBodyDocument = bodies.size() == 1;
        if (assertModern) {
            activeBody = activeView->getActiveObject<PartDesign::Body*>(PDBODYKEY, topParent, subname);

            if (!activeBody && singleBodyDocument && autoActivate) {
                App::DocumentObject* body = nullptr;
                if (bodies.size() == 1) {
                    body = bodies[0];
                    activeBody = makeBodyActive(body, doc, topParent, subname);
                }
            }
            if (!activeBody && messageIfNot) {
                DlgActiveBody dia(
                    Gui::getMainWindow(),
                    doc,
                    QObject::tr(
                        "To use Part Design, an active body is required in the document. "
                        "Activate a body (double-click) or create a new one."
                        "\n\nFor legacy documents with Part Design objects lacking a body, "
                        "use the migrate function in Part Design to place them into a body."
                    )
                );
                if (dia.exec() == QDialog::DialogCode::Accepted) {
                    activeBody = dia.getActiveBody();
                }
            }
        }
    }

    // A part merged into another, not rolled back before its merged feature: what a command
    // adds would fail (FreeCAD-CH ops#325, design 2.6). A courtesy: the rule is the recompute's
    if (activeBody && messageIfNot) {
        if (QString why = mergedBodyRefusal(activeBody); !why.isEmpty()) {
            QMessageBox::warning(Gui::getMainWindow(), QObject::tr("Merged part"), why);
            return nullptr;
        }
    }

    return activeBody;
}

PartDesign::Body* makeBodyActive(
    App::DocumentObject* body,
    App::Document* doc,
    App::DocumentObject** topParent,
    std::string* subname
)
{
    App::DocumentObject* parent = nullptr;
    std::string sub;

    for (auto& v : body->getParents()) {
        if (v.first->getDocument() != doc) {
            continue;
        }
        if (parent) {
            body = nullptr;
            break;
        }
        parent = v.first;
        sub = v.second;
    }

    if (body) {
        auto _doc = parent ? parent->getDocument() : body->getDocument();
        Gui::cmdGuiDocument(
            _doc,
            std::stringstream() << "ActiveView.setActiveObject('" << PDBODYKEY << "',"
                                << Gui::Command::getObjectCmd(parent ? parent : body) << ",'" << sub
                                << "')"
        );
        return Gui::Application::Instance->activeView()
            ->getActiveObject<PartDesign::Body*>(PDBODYKEY, topParent, subname);
    }

    return dynamic_cast<PartDesign::Body*>(body);
}

void needActiveBodyError()
{
    QMessageBox::warning(
        Gui::getMainWindow(),
        QObject::tr("Active Body Required"),
        QObject::tr(
            "To create a new Part Design object, an active body is required in the document. "
            "Activate an existing body (double-click) or create a new one."
        )
    );
}

// FreeCAD-CH (ops#640 round 6, J22): under the Onshape keymap a new part is "Part N", the lowest
// N free in its studio, as Onshape names parts. Labels are unique in a document unless the
// preference allows duplicates, so then N is also free in the document. Declared where it is used
// (no header names it)
void nameNewPart(PartDesign::Body* body, App::Part* studioHint);
void nameNewPart(PartDesign::Body* body, App::Part* studioHint)
{
    if (!body || !body->isAttachedToDocument() || !Gui::ForkKeymap::isOnshape()) {
        return;
    }
    App::Document* doc = body->getDocument();
    App::Part* studio = App::Part::getPartOfObject(body, /*recursive=*/true);
    if (!studio) {
        studio = studioHint;
    }
    const bool unique = !App::GetApplication()
                             .GetParameterGroupByPath("User parameter:BaseApp/Preferences/Document")
                             ->GetBool("DuplicateLabels", false);
    std::set<std::string> taken;
    for (App::DocumentObject* obj : doc->getObjects()) {
        if (obj == body) {
            continue;
        }
        if (unique
            || (obj->isDerivedFrom<PartDesign::Body>()
                && App::Part::getPartOfObject(obj, /*recursive=*/true) == studio)) {
            taken.insert(obj->Label.getValue());
        }
    }
    std::string label;
    for (int n = 1;; ++n) {
        label = QObject::tr("Part %1").arg(n).toUtf8().toStdString();
        if (!taken.contains(label)) {
            break;
        }
    }
    if (label == body->Label.getValue()) {
        return;
    }
    label = Base::Tools::escapeEncodeString(label);
    Gui::cmdAppObjectArgs(body, "Label = '%s'", label.c_str());
}

// FreeCAD-CH (ops#640, r7 fixes): under the typed tabs a new part is made only in a Part Studio
// tab: with an Assembly tab active, New Sketch or a primitive made a top-level Body (a new implicit
// studio's tab, the assembly out of edit). True (refused, the status bar says why) when the
// active view of @p doc shows another kind of tab, as Derived refuses (activeStudio()). Declared
// where it is used (no header names it)
bool refuseNewPartOutsideStudio(App::Document* doc);
bool refuseNewPartOutsideStudio(App::Document* doc)
{
    if (!doc || !Gui::DocumentTabs::isOn()) {
        return false;
    }
    auto gdoc = Gui::Application::Instance->getDocument(doc);
    Gui::MDIView* view = gdoc ? gdoc->getActiveView() : nullptr;
    const std::string tab = view ? Gui::DocumentTabs::tabOfView(view) : std::string();
    if (tab.empty() || tab == App::DocumentTabs::implicitName()) {
        return false;
    }
    App::DocumentTabs::Kind kind {};
    if (App::DocumentTabs::isTabObject(doc->getObject(tab.c_str()), &kind)
        && kind == App::DocumentTabs::Kind::PartStudio) {
        return false;
    }
    Gui::getMainWindow()->showMessage(QObject::tr("Open a Part Studio tab to sketch"), 5000);
    return true;
}

PartDesign::Body* makeBody(App::Document* doc)
{
    // FreeCAD-CH: not outside a Part Studio tab (each caller handles a null part)
    if (refuseNewPartOutsideStudio(doc)) {
        return nullptr;
    }

    bool allowCompound = PartDesign::PartDesignParameter::instance()->getAllowCompoundDefault();

    // This is intended as a convenience when starting a new document.
    auto bodyName(doc->getUniqueObjectName("Body"));
    Gui::Command::doCommand(
        Gui::Command::Doc,
        "App.getDocument('%s').addObject('PartDesign::Body','%s')",
        doc->getName(),
        bodyName.c_str()
    );
    Gui::Command::doCommand(
        Gui::Command::Doc,
        "App.getDocument('%s').getObject('%s').AllowCompound = %s",
        doc->getName(),
        bodyName.c_str(),
        Gui::asString(allowCompound)
    );


    auto body = dynamic_cast<PartDesign::Body*>(doc->getObject(bodyName.c_str()));
    if (body) {
        // FreeCAD-CH (R6T-1): under the typed tabs a new part is made in the tab's studio (the
        // view's active App::Part, set by the tab), whatever the caller; else the callers put it
        // in the active studio
        if (Gui::DocumentTabs::isOn()) {
            Gui::MDIView* view = Gui::Application::Instance->activeView();
            auto studio = view ? view->getActiveObject<App::Part*>(PARTKEY) : nullptr;
            if (studio && studio->getDocument() == doc && !studio->hasObject(body)) {
                Gui::cmdAppObjectArgs(
                    studio,
                    "addObject(%s)",
                    Gui::Command::getObjectCmd(body).c_str()
                );
            }
        }
        nameNewPart(body, getActivePart());
        makeBodyActive(body, doc);
    }
    return body;
}

PartDesign::Body* getBodyFor(
    const App::DocumentObject* obj,
    bool messageIfNot,
    bool autoActivate,
    bool assertModern,
    App::DocumentObject** topParent,
    std::string* subname
)
{
    if (!obj) {
        return nullptr;
    }

    PartDesign::Body* rv
        = getBody(/*messageIfNot =*/false, autoActivate, assertModern, topParent, subname);
    if (rv && rv->hasObject(obj)) {
        return rv;
    }

    rv = PartDesign::Body::findBodyOf(obj);
    if (rv) {
        return rv;
    }

    if (messageIfNot) {
        QMessageBox::warning(
            Gui::getMainWindow(),
            QObject::tr("Feature is not in a body"),
            QObject::tr(
                "In order to use this feature it needs to belong to a body object in the document."
            )
        );
    }

    return nullptr;
}

App::Part* getActivePart()
{
    Gui::MDIView* activeView = Gui::Application::Instance->activeView();
    if (activeView) {
        auto* obj = activeView->getActiveObject<App::Part*>(PARTKEY);
        if (!obj) {
            obj = activeView->getActiveObject<App::Part*>(ASSEMBLYKEY);
        }
        return obj;
    }
    else {
        return nullptr;
    }
}

App::Origin* raisedOrigin(const PartDesign::Body* body)
{
    // A Body without its Origin throws, as getOrigin() does: the callers catch it as before
    App::Origin* own = body ? body->getOrigin() : nullptr;
    if (!own || !Gui::ForkKeymap::isOnshape()) {
        return own;
    }
    App::Part* studio = App::Part::getPartOfObject(body, /*recursive=*/false);
    const Base::Type assembly = Base::Type::fromName("Assembly::AssemblyObject");
    if (!studio || (!assembly.isBad() && studio->isDerivedFrom(assembly))) {
        return own;
    }
    auto studioOrigin = freecad_cast<App::Origin*>(studio->Origin.getValue());
    if (!studioOrigin || studioOrigin == own) {
        return own;
    }
    try {
        // The studio's Top stands for the Body's own exactly when the Body sits at the studio's
        // origin: then a pick on the raised planes writes the Body's own (ReferenceField,
        // ReferenceSelection, TaskFeaturePick); a moved Body keeps its own (TaskSketchPlane's
        // isOwnStudioOrigin case)
        if (Part::BodyBase::studioOriginFeature(body, studioOrigin->getXY())) {
            return studioOrigin;
        }
    }
    catch (const Base::Exception&) {
        // A damaged studio Origin: the Body's own
    }
    return own;
}

App::Origin* raisedOrigin(App::Origin* origin)
{
    if (!origin) {
        return nullptr;
    }
    for (auto user : origin->getInList()) {
        auto body = freecad_cast<PartDesign::Body*>(user);
        if (body && body->Origin.getValue() == origin) {
            try {
                App::Origin* raised = raisedOrigin(body);
                return raised ? raised : origin;
            }
            catch (const Base::Exception&) {
                return origin;
            }
        }
    }
    return origin;
}

void rememberRaised(QObject* owner, const App::Origin* origin)
{
    if (!owner) {
        return;
    }
    const bool known = origin && origin->isAttachedToDocument();
    owner->setProperty(
        "raisedOriginDoc",
        known ? QString::fromLatin1(origin->getDocument()->getName()) : QString()
    );
    owner->setProperty(
        "raisedOriginName",
        known ? QString::fromLatin1(origin->getNameInDocument()) : QString()
    );
}

bool originMayBeDrawn(const App::LocalCoordinateSystem* lcs)
{
    auto origin = freecad_cast<const App::Origin*>(lcs);
    if (!origin || !origin->isAttachedToDocument() || !Gui::ForkKeymap::isOnshape()) {
        return true;
    }
    for (auto user : origin->getInList()) {
        auto body = freecad_cast<PartDesign::Body*>(user);
        if (body && body->Origin.getValue() == origin) {
            try {
                App::Origin* raised = raisedOrigin(body);
                return !raised || raised == origin;
            }
            catch (const Base::Exception&) {
                return true;
            }
        }
    }
    return true;
}

void refreshOriginDrawn(const PartDesign::Body* body)
{
    if (!body || !Gui::Application::Instance) {
        return;
    }
    auto vp = dynamic_cast<Gui::ViewProviderCoordinateSystem*>(
        Gui::Application::Instance->getViewProvider(body->Origin.getValue())
    );
    if (vp) {
        vp->refreshDrawn();
    }
}

Gui::ViewProviderCoordinateSystem* raisedView(const QObject* owner)
{
    if (!owner || !Gui::Application::Instance) {
        return nullptr;
    }
    const QString docName = owner->property("raisedOriginDoc").toString();
    const QString name = owner->property("raisedOriginName").toString();
    if (docName.isEmpty() || name.isEmpty()) {
        return nullptr;
    }
    App::Document* doc = App::GetApplication().getDocument(docName.toLatin1().constData());
    App::DocumentObject* origin = doc ? doc->getObject(name.toLatin1().constData()) : nullptr;
    return origin ? dynamic_cast<Gui::ViewProviderCoordinateSystem*>(
                        Gui::Application::Instance->getViewProvider(origin)
                    )
                  : nullptr;
}

bool isStudioSelection(const App::DocumentObject* owner, const App::DocumentObject* obj)
{
    if (!owner || !obj) {
        return false;
    }
    for (const auto& sel : Gui::Selection().getSelection(
             obj->getDocument()->getName(),
             Gui::ResolveMode::NoResolve
         )) {
        if (!sel.pObject) {
            continue;
        }
        auto path = sel.pObject->getSubObjectList(sel.SubName);
        if (!path.empty() && path.back() == obj
            && !Part::BodyBase::isStudioPick(owner, sel.pObject, sel.SubName)) {
            return false;
        }
    }
    return Part::BodyBase::isInOneStudio(owner, obj);
}

App::Part* getPartFor(const App::DocumentObject* obj, bool messageIfNot)
{

    if (!obj) {
        return nullptr;
    }

    PartDesign::Body* body = getBodyFor(obj, false);
    if (body) {
        obj = body;
    }

    // get the part
    for (App::Part* p : obj->getDocument()->getObjectsOfType<App::Part>()) {
        if (p->hasObject(obj)) {
            return p;
        }
    }

    if (messageIfNot) {
        QMessageBox::warning(
            Gui::getMainWindow(),
            QObject::tr("Feature is not in a part"),
            QObject::tr(
                "In order to use this feature it needs to belong to a part object in the document."
            )
        );
    }

    return nullptr;
}

// static void buildDefaultPartAndBody(const App::Document* doc)
//{
//   // This adds both the base planes and the body
//     std::string PartName = doc->getUniqueObjectName("Part");
//     //// create a PartDesign Part for now, can be later any kind of Part or an empty one
//     Gui::Command::addModule(Gui::Command::Doc, "PartDesignGui");
//     Gui::Command::doCommand(Gui::Command::Doc, "App.activeDocument().Tip =
//     App.activeDocument().addObject('App::Part','%s')", PartName.c_str());
//     Gui::Command::doCommand(Gui::Command::Doc, "PartDesignGui.setUpPart(App.activeDocument().%s)",
//     PartName.c_str()); Gui::Command::doCommand(Gui::Command::Gui,
//     "Gui.activeView().setActiveObject('Part',App.activeDocument().%s)", PartName.c_str());
// }


void fixSketchSupport(Sketcher::SketchObject* sketch)
{
    App::DocumentObject* support = sketch->AttachmentSupport.getValue();

    if (support) {
        return;  // Sketch is on a face of a solid, do nothing
    }

    const App::Document* doc = sketch->getDocument();
    PartDesign::Body* body = getBodyFor(sketch, /*messageIfNot*/ false);
    if (!body) {
        throw Base::RuntimeError("Could not find a body for the sketch");
    }

    // Get the Origin for the body
    App::Origin* origin = body->getOrigin();  // May throw by itself

    Base::Placement plm = sketch->Placement.getValue();
    Base::Vector3d pnt = plm.getPosition();

    // Currently we only handle positions that are parallel to the base planes
    Base::Rotation rot = plm.getRotation();
    Base::Vector3d sketchVector(0, 0, 1);
    rot.multVec(sketchVector, sketchVector);
    bool reverseSketch = (sketchVector.x + sketchVector.y + sketchVector.z) < 0.0;
    if (reverseSketch) {
        sketchVector *= -1.0;
    }

    App::Plane* plane = nullptr;

    if (sketchVector == Base::Vector3d(0, 0, 1)) {
        plane = origin->getXY();
    }
    else if (sketchVector == Base::Vector3d(0, 1, 0)) {
        plane = origin->getXZ();
    }
    else if (sketchVector == Base::Vector3d(1, 0, 0)) {
        plane = origin->getYZ();
    }
    else {
        throw Base::ValueError("Sketch plane cannot be migrated");
    }
    assert(plane);

    // Find the normal distance from origin to the sketch plane
    gp_Pln pln(gp_Pnt(pnt.x, pnt.y, pnt.z), gp_Dir(sketchVector.x, sketchVector.y, sketchVector.z));
    double offset = pln.Distance(gp_Pnt(0, 0, 0));
    // TODO Issue a message if sketch have coordinates offset inside the plain (2016-08-15, Fat-Zer)

    if (fabs(offset) < Precision::Confusion()) {
        // One of the base planes
        FCMD_OBJ_CMD(sketch, "AttachmentSupport = (" << Gui::Command::getObjectCmd(plane) << ",[''])");
        FCMD_OBJ_CMD(sketch, "MapReversed = " << (reverseSketch ? "True" : "False"));
        FCMD_OBJ_CMD(
            sketch,
            "MapMode = '" << Attacher::AttachEngine::getModeName(Attacher::mmFlatFace) << "'"
        );
    }
    else {
        // Offset to base plane
        // Find out which direction we need to offset
        double a = sketchVector.GetAngle(pnt);
        if ((a < -std::numbers::pi / 2) || (a > std::numbers::pi / 2)) {
            offset *= -1.0;
        }

        std::string Datum = doc->getUniqueObjectName("DatumPlane");
        FCMD_DOC_CMD(doc, "addObject('PartDesign::Plane','" << Datum << "')");
        auto obj = doc->getObject(Datum.c_str());
        FCMD_OBJ_CMD(obj, "AttachmentSupport = [(" << Gui::Command::getObjectCmd(plane) << ",'')]");
        FCMD_OBJ_CMD(obj, "MapMode = '" << AttachEngine::getModeName(Attacher::mmFlatFace) << "'");
        FCMD_OBJ_CMD(obj, "AttachmentOffset.Base.z = " << offset);
        FCMD_OBJ_CMD(
            body,
            "insertObject(" << Gui::Command::getObjectCmd(obj) << ','
                            << Gui::Command::getObjectCmd(sketch) << ")"
        );
        FCMD_OBJ_CMD(sketch, "AttachmentSupport = (" << Gui::Command::getObjectCmd(obj) << ",[''])");
        FCMD_OBJ_CMD(sketch, "MapReversed = " << (reverseSketch ? "True" : "False"));
        FCMD_OBJ_CMD(
            sketch,
            "MapMode = '" << Attacher::AttachEngine::getModeName(Attacher::mmFlatFace) << "'"
        );
    }
}

bool isPartDesignAwareObjecta(App::DocumentObject* obj, bool respectGroups = false)
{
    return (
        obj->isDerivedFrom(PartDesign::Feature::getClassTypeId())
        || PartDesign::Body::isAllowed(obj) || obj->isDerivedFrom(PartDesign::Body::getClassTypeId())
        || (respectGroups
            && (obj->hasExtension(App::GeoFeatureGroupExtension::getExtensionClassTypeId())
                || obj->hasExtension(App::GroupExtension::getExtensionClassTypeId())))
    );
}

bool isAnyNonPartDesignLinksTo(PartDesign::Feature* feature, bool respectGroups)
{
    App::Document* doc = feature->getDocument();

    for (const auto& obj : doc->getObjects()) {
        if (!isPartDesignAwareObjecta(obj, respectGroups)) {
            std::vector<App::Property*> properties;
            obj->getPropertyList(properties);
            for (auto prop : properties) {
                if (prop->isDerivedFrom(App::PropertyLink::getClassTypeId())) {
                    if (static_cast<App::PropertyLink*>(prop)->getValue() == feature) {
                        return true;
                    }
                }
                else if (prop->isDerivedFrom(App::PropertyLinkSub::getClassTypeId())) {
                    if (static_cast<App::PropertyLinkSub*>(prop)->getValue() == feature) {
                        return true;
                    }
                }
                else if (prop->isDerivedFrom(App::PropertyLinkList::getClassTypeId())) {
                    auto values = static_cast<App::PropertyLinkList*>(prop)->getValues();
                    if (std::find(values.begin(), values.end(), feature) != values.end()) {
                        return true;
                    }
                }
                else if (prop->isDerivedFrom(App::PropertyLinkSubList::getClassTypeId())) {
                    auto values = static_cast<App::PropertyLinkSubList*>(prop)->getValues();
                    if (std::find(values.begin(), values.end(), feature) != values.end()) {
                        return true;
                    }
                }
                // (ops#301) an XLink list, or an XLinkSubList: neither derives from the above
                else if (prop->isDerivedFrom(App::PropertyXLinkSubList::getClassTypeId())) {
                    auto values = static_cast<App::PropertyXLinkSubList*>(prop)->getValues();
                    if (std::ranges::find(values, feature) != values.end()) {
                        return true;
                    }
                }
            }
        }
    }

    return false;
}

void relinkToBody(PartDesign::Feature* feature, bool last, std::vector<RelinkedLink>& offLinks)
{
    App::Document* doc = feature->getDocument();
    PartDesign::Body* body = PartDesign::Body::findBodyOf(feature);

    if (!body) {
        throw Base::RuntimeError("Could not find a body for the feature");
    }

    // FreeCAD-CH (PR 255 review M1): an element of a feature before the chain's last is kept on
    // the feature, said: on the body it would name another element of the last feature's shape.
    // So is a link to the whole feature (an empty sub): the body's shape is the last feature's
    // (fork PR 274 round 1 verification), but not a group's own list of its members.
    auto kept = [&](App::DocumentObject* obj, const App::Property* prop, const std::string& sub) {
        if (last) {
            return false;
        }
        if (sub.empty()) {
            auto group = obj->getExtensionByType<App::GroupExtension>(true);
            if (group && prop == &group->Group) {
                return false;
            }
            FC_WARN(
                obj->getFullName() << "." << prop->getName() << " keeps its link to "
                                   << feature->getFullName()
                                   << ": it isn't the body's last feature, so the body would be "
                                      "another shape"
            );
            return true;
        }
        FC_WARN(
            obj->getFullName() << "." << prop->getName() << " keeps its link to "
                               << feature->getFullName() << "." << sub
                               << ": it isn't the body's last feature, so the body's " << sub
                               << " would be another element"
        );
        return true;
    };
    auto keptAny = [&](App::DocumentObject* obj,
                       const App::Property* prop,
                       const std::vector<std::string>& subs) {
        if (subs.empty()) {
            return kept(obj, prop, "");
        }
        return std::ranges::any_of(subs, [&](const std::string& sub) {
            return kept(obj, prop, sub);
        });
    };
    // FreeCAD-CH (PR 329 round 2): links in other documents stay as they are, with a warning. Migrate's
    // transaction is this document's, and a grouped Undo/Redo across documents doesn't keep a
    // link to the body it makes (ops#301). Once per owner (getInList() lists it once per link) and
    // once per link array: its elements link the feature as it does (ops#367).
    const std::vector<App::DocumentObject*> inList = feature->getInList();
    const std::set<App::DocumentObject*> owners(inList.begin(), inList.end());
    std::set<App::DocumentObject*> seen;
    for (auto obj : inList) {
        if (!seen.insert(obj).second || obj->getDocument() == doc
            || isPartDesignAwareObjecta(obj)) {
            continue;
        }
        if (auto element = freecad_cast<App::LinkElement*>(obj)) {
            if (owners.contains(element->getLinkGroup())) {
                continue;
            }
        }
        std::vector<App::Property*> properties;
        obj->getPropertyList(properties);
        for (auto prop : properties) {
            auto propLink = freecad_cast<App::PropertyLinkBase*>(prop);
            if (!propLink || !prop->hasName()) {
                continue;
            }
            std::vector<App::DocumentObject*> links;
            propLink->getLinks(links, true);
            if (std::ranges::find(links, feature) != links.end()) {
                FC_WARN(
                    "In document " << obj->getDocument()->getName() << ", "
                                   << obj->getFullName() << "." << prop->getName()
                                   << " keeps its link to " << feature->getFullName()
                                   << ": Migrate doesn't change other documents; relink it by "
                                      "hand if it should follow "
                                   << body->getFullName()
                );
            }
        }
    }
    for (const auto& obj : doc->getObjects()) {
        if (!isPartDesignAwareObjecta(obj)) {
            std::vector<App::Property*> properties;
            obj->getPropertyList(properties);
            for (auto prop : properties) {
                std::string valueStr;
                // Before PropertyLink, which it derives from: its elements, as a PropertyLinkSub's
                // (ops#276; the whole-object branch dropped them). Also a plain PropertyXLink,
                // which holds elements too (an App::Link's LinkedObject; fork PR 274 review, L3).
                if (prop->isDerivedFrom(App::PropertyXLink::getClassTypeId())) {
                    auto propLink = static_cast<App::PropertyXLink*>(prop);
                    if (propLink->getValue() != feature) {
                        continue;
                    }
                    const auto subs = propLink->getSubValues();
                    if (keptAny(obj, prop, subs)) {
                        continue;
                    }
                    valueStr = subs.empty() ? Gui::Command::getObjectCmd(body)
                                            : buildLinkSubPythonStr(body, subs);
                }
                else if (prop->isDerivedFrom(App::PropertyLink::getClassTypeId())) {
                    App::PropertyLink* propLink = static_cast<App::PropertyLink*>(prop);
                    if (propLink->getValue() != feature || kept(obj, prop, "")) {
                        continue;
                    }
                    valueStr = Gui::Command::getObjectCmd(body);
                }
                else if (prop->isDerivedFrom(App::PropertyLinkSub::getClassTypeId())) {
                    App::PropertyLinkSub* propLink = static_cast<App::PropertyLinkSub*>(prop);
                    if (propLink->getValue() != feature) {
                        continue;
                    }
                    const auto& subs = propLink->getSubValues();
                    if (keptAny(obj, prop, subs)) {
                        continue;
                    }
                    valueStr = buildLinkSubPythonStr(body, propLink->getSubValues());
                }
                else if (prop->isDerivedFrom(App::PropertyLinkList::getClassTypeId())) {
                    App::PropertyLinkList* propLink = static_cast<App::PropertyLinkList*>(prop);
                    std::vector<App::DocumentObject*> linkList = propLink->getValues();
                    bool valueChanged = false;
                    for (auto& link : linkList) {
                        if (link == feature && !kept(obj, prop, "")) {
                            link = body;
                            valueChanged = true;
                        }
                    }
                    if (valueChanged) {
                        valueStr = buildLinkListPythonStr(linkList);
                        // TODO Issue some message here due to it likely will break something
                        //     (2015-08-13, Fat-Zer)
                    }
                }
                // (ops#252: guarded by PropertyLinkSub, handled above, so a sub-list was never
                // relinked)
                else if (prop->isDerivedFrom(App::PropertyLinkSubList::getClassTypeId())) {
                    App::PropertyLinkSubList* propLink = static_cast<App::PropertyLinkSubList*>(prop);
                    std::vector<App::DocumentObject*> linkList = propLink->getValues();
                    const std::vector<std::string> subs = propLink->getSubValues();
                    bool valueChanged = false;
                    for (std::size_t index = 0; index < linkList.size(); ++index) {
                        if (linkList[index] == feature && !kept(obj, prop, subs[index])) {
                            linkList[index] = body;
                            valueChanged = true;
                        }
                    }
                    if (valueChanged) {
                        valueStr = buildLinkSubListPythonStr(linkList, subs);
                        // TODO Issue some message here due to it likely will break something
                        //     (2015-08-13, Fat-Zer)
                    }
                }
                // FreeCAD-CH (ops#301): an XLinkSubList, or an XLink list (derived from it), as
                // (object, [elements]) entries. Neither derives from the lists above, so they
                // were never relinked. An entry on the body already takes the moved elements.
                else if (prop->isDerivedFrom(App::PropertyXLinkSubList::getClassTypeId())) {
                    auto propLink = static_cast<App::PropertyXLinkSubList*>(prop);
                    std::string entries;
                    bool valueChanged = false;
                    bool unresolved = false;
                    for (const auto& link : propLink->getSubListValues()) {
                        App::DocumentObject* target = link.getValue();
                        const auto& subs = link.getSubValues();
                        if (target == feature && !keptAny(obj, prop, subs)) {
                            target = body;
                            valueChanged = true;
                        }
                        unresolved = unresolved || !target;
                        entries += buildLinkSubPythonStr(target, subs) + ",";
                    }
                    // an entry of a document that isn't open would be lost
                    if (valueChanged && unresolved) {
                        FC_WARN(
                            obj->getFullName() << "." << prop->getName() << " keeps its link to "
                                               << feature->getFullName()
                                               << ": it also links a document that isn't open"
                        );
                    }
                    else if (valueChanged) {
                        valueStr = "[" + entries + "]";
                    }
                }

                if (valueStr.empty() || !prop->hasName()) {
                    continue;
                }
                FCMD_OBJ_CMD(obj, prop->getName() << '=' << valueStr);
                // FreeCAD-CH (PR 329 round 2): a link that leaves out its target's own placement
                // (LinkTransform off) showed the feature without it, and the body's shape holds
                // it. Making up for it isn't exact (arrays, links of links, expressions, a
                // placement the migration changes), so Migrate warns instead, once the body is
                // computed and only if the link moved (ops#367)
                auto link = obj->getExtensionByType<App::LinkBaseExtension>(true);
                if (link && prop == link->getLinkedObjectProperty() && !link->linkTransform()) {
                    offLinks.push_back({obj, feature, body});
                }
            }
        }
    }
}

bool isFeatureMovable(App::DocumentObject* const feat)
{
    if (!feat) {
        return false;
    }

    if (auto prim = dynamic_cast<PartDesign::Feature*>(feat)) {
        App::DocumentObject* bf = prim->BaseFeature.getValue();
        if (bf) {
            return false;
        }
    }

    if (auto prim = dynamic_cast<PartDesign::ProfileBased*>(feat)) {
        auto sk = prim->getVerifiedSketch(true);

        if (!isFeatureMovable(sk)) {
            return false;
        }

        if (auto prop = dynamic_cast<App::PropertyLinkList*>(prim->getPropertyByName("Sections"))) {
            if (std::any_of(
                    prop->getValues().begin(),
                    prop->getValues().end(),
                    [](App::DocumentObject* obj) { return !isFeatureMovable(obj); }
                )) {
                return false;
            }
        }

        if (auto prop = dynamic_cast<App::PropertyLinkSubList*>(prim->getPropertyByName("Sections"))) {
            if (std::any_of(
                    prop->getValues().begin(),
                    prop->getValues().end(),
                    [](App::DocumentObject* obj) { return !isFeatureMovable(obj); }
                )) {
                return false;
            }
        }

        if (auto prop = dynamic_cast<App::PropertyLinkSub*>(prim->getPropertyByName("ReferenceAxis"))) {
            App::DocumentObject* axis = prop->getValue();
            if (axis && !isFeatureMovable(axis)) {
                return false;
            }
        }

        if (auto prop = dynamic_cast<App::PropertyLinkSub*>(prim->getPropertyByName("Spine"))) {
            App::DocumentObject* spine = prop->getValue();
            if (spine && !isFeatureMovable(spine)) {
                return false;
            }
        }

        if (auto prop = dynamic_cast<App::PropertyLinkSub*>(prim->getPropertyByName("AuxiliarySpine"))) {
            App::DocumentObject* auxSpine = prop->getValue();
            if (auxSpine && !isFeatureMovable(auxSpine)) {
                return false;
            }
        }
    }

    if (feat->hasExtension(Part::AttachExtension::getExtensionClassTypeId())) {
        auto attachable = feat->getExtensionByType<Part::AttachExtension>();
        App::DocumentObject* support = attachable->AttachmentSupport.getValue();
        if (support && !support->isDerivedFrom<App::DatumElement>()) {
            return false;
        }
    }

    return true;
}

std::vector<App::DocumentObject*> collectMovableDependencies(std::vector<App::DocumentObject*>& features)
{
    std::set<App::DocumentObject*> unique_objs;

    for (auto const& feat : features) {
        // Get sketches and datums from profile based features
        if (auto prim = dynamic_cast<PartDesign::ProfileBased*>(feat)) {
            Part::Part2DObject* sk = prim->getVerifiedSketch(true);
            if (sk) {
                unique_objs.insert(sk);
            }
            if (auto prop = dynamic_cast<App::PropertyLinkList*>(prim->getPropertyByName("Sections"))) {
                for (App::DocumentObject* obj : prop->getValues()) {
                    unique_objs.insert(obj);
                }
            }
            if (auto prop
                = dynamic_cast<App::PropertyLinkSubList*>(prim->getPropertyByName("Sections"))) {
                for (App::DocumentObject* obj : prop->getValues()) {
                    unique_objs.insert(obj);
                }
            }
            if (auto prop
                = dynamic_cast<App::PropertyLinkSub*>(prim->getPropertyByName("ReferenceAxis"))) {
                App::DocumentObject* axis = prop->getValue();
                if (axis && !axis->isDerivedFrom<App::DatumElement>()) {
                    unique_objs.insert(axis);
                }
            }
            if (auto prop = dynamic_cast<App::PropertyLinkSub*>(prim->getPropertyByName("Spine"))) {
                App::DocumentObject* axis = prop->getValue();
                if (axis && !axis->isDerivedFrom<App::DatumElement>()) {
                    unique_objs.insert(axis);
                }
            }
            if (auto prop
                = dynamic_cast<App::PropertyLinkSub*>(prim->getPropertyByName("AuxiliarySpine"))) {
                App::DocumentObject* axis = prop->getValue();
                if (axis && !axis->isDerivedFrom<App::DatumElement>()) {
                    unique_objs.insert(axis);
                }
            }
        }
    }

    std::vector<App::DocumentObject*> result;
    result.reserve(unique_objs.size());
    result.insert(result.begin(), unique_objs.begin(), unique_objs.end());

    return result;
}

void relinkToOrigin(App::DocumentObject* feat, PartDesign::Body* targetbody)
{
    if (feat->hasExtension(Part::AttachExtension::getExtensionClassTypeId())) {
        auto attachable = feat->getExtensionByType<Part::AttachExtension>();
        App::DocumentObject* support = attachable->AttachmentSupport.getValue();
        if (support && support->isDerivedFrom<App::DatumElement>()) {
            auto originfeat = static_cast<App::DatumElement*>(support);
            App::DatumElement* targetOriginFeature = targetbody->getOrigin()->getDatumElement(
                originfeat->Role.getValue()
            );
            if (targetOriginFeature) {
                attachable->AttachmentSupport.setValue(
                    static_cast<App::DocumentObject*>(targetOriginFeature),
                    ""
                );
            }
        }
    }
    else if (feat->isDerivedFrom<PartDesign::ProfileBased>()) {
        auto prim = static_cast<PartDesign::ProfileBased*>(feat);
        if (auto prop = static_cast<App::PropertyLinkSub*>(prim->getPropertyByName("ReferenceAxis"))) {
            App::DocumentObject* axis = prop->getValue();
            if (axis && axis->isDerivedFrom<App::DatumElement>()) {
                auto originfeat = static_cast<App::DatumElement*>(axis);
                App::DatumElement* targetOriginFeature = targetbody->getOrigin()->getDatumElement(
                    originfeat->Role.getValue()
                );
                if (targetOriginFeature) {
                    prop->setValue(
                        static_cast<App::DocumentObject*>(targetOriginFeature),
                        std::vector<std::string>(0)
                    );
                }
            }
        }
    }
}

}  // namespace PartDesignGui
