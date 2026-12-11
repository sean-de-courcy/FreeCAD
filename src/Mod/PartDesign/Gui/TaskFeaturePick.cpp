// SPDX-License-Identifier: LGPL-2.1-or-later

/******************************************************************************
 *   Copyright (c) 2012 Jan Rheinländer                                       *
 *                                      <jrheinlaender@users.sourceforge.net> *
 *                                                                            *
 *   This file is part of the FreeCAD CAx development system.                 *
 *                                                                            *
 *   This library is free software; you can redistribute it and/or            *
 *   modify it under the terms of the GNU Library General Public              *
 *   License as published by the Free Software Foundation; either             *
 *   version 2 of the License, or (at your option) any later version.         *
 *                                                                            *
 *   This library  is distributed in the hope that it will be useful,         *
 *   but WITHOUT ANY WARRANTY; without even the implied warranty of           *
 *   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the            *
 *   GNU Library General Public License for more details.                     *
 *                                                                            *
 *   You should have received a copy of the GNU Library General Public        *
 *   License along with this library; see the file COPYING.LIB. If not,       *
 *   write to the Free Software Foundation, Inc., 59 Temple Place,            *
 *   Suite 330, Boston, MA  02111-1307, USA                                   *
 *                                                                            *
 ******************************************************************************/


#include <map>

#include <QListIterator>
#include <QListWidgetItem>
#include <QTimer>

#include <BRepBndLib.hxx>
#include <BRepGProp.hxx>
#include <BRep_Tool.hxx>
#include <Bnd_Box.hxx>
#include <GProp_GProps.hxx>
#include <Precision.hxx>
#include <TopExp.hxx>
#include <TopLoc_Location.hxx>
#include <TopTools_IndexedMapOfShape.hxx>
#include <TopoDS.hxx>

#include <algorithm>
#include <cctype>
#include <cmath>
#include <exception>
#include <ranges>

#include <fmt/format.h>

#include <App/Application.h>
#include <App/Document.h>
#include <App/ElementNamingUtils.h>
#include <App/Expression.h>
#include <App/ObjectIdentifier.h>
#include <App/DocumentObserver.h>
#include <App/Origin.h>
#include <App/Datums.h>
#include <App/Part.h>
#include <Base/Console.h>
#include <Gui/Application.h>
#include <Gui/BitmapFactory.h>
#include <Gui/Control.h>
#include <Gui/ViewProviderCoordinateSystem.h>
#include <Mod/PartDesign/App/Body.h>
#include <Mod/PartDesign/App/ShapeBinder.h>
#include <Mod/PartDesign/App/DatumLine.h>
#include <Mod/PartDesign/App/DatumPlane.h>
#include <Mod/PartDesign/App/DatumPoint.h>
#include <Mod/PartDesign/App/FeaturePrimitive.h>
#include <Mod/Sketcher/App/ExternalGeometryFacade.h>
#include <Mod/Sketcher/App/SketchObject.h>

#include "ui_TaskFeaturePick.h"
#include "TaskFeaturePick.h"
#include "Utils.h"

#include <Gui/ViewParams.h>


using namespace PartDesignGui;
using namespace Attacher;

namespace
{
void acceptDialogOf(const std::string& docName)
{
    if (Gui::Document* doc = Gui::Application::Instance->getDocument(docName.c_str())) {
        Gui::Control().accept(doc->getDocument());
    }
}

// A view pick on the studio's plane or axis, raised in place of a Body's own (ops#1396), stands
// for the row of the Body's own (Part::BodyBase::studioOriginFeature), so a list pick and a view
// pick give one support
bool standsForRow(const App::DocumentObject* picked, const QString& rowName, const std::string& docName)
{
    if (!picked || !picked->isDerivedFrom<App::DatumElement>()) {
        return false;
    }
    App::Document* doc = App::GetApplication().getDocument(docName.c_str());
    App::DocumentObject* row = doc ? doc->getObject(rowName.toLatin1().constData()) : nullptr;
    return row && row->isDerivedFrom<App::DatumElement>()
        && Part::BodyBase::studioOriginFeature(row, picked) == row;
}
}  // namespace

// TODO Do ve should snap here to App:Part or GeoFeatureGroup/DocumentObjectGroup ? (2015-09-04,
// Fat-Zer)
const QString TaskFeaturePick::getFeatureStatusString(const featureStatus st)
{
    switch (st) {
        case validFeature:
            return tr("Valid");
        case invalidShape:
            return tr("Invalid shape");
        case noWire:
            return tr("No wire in sketch");
        case isUsed:
            return tr("Sketch already used by other feature");
        case otherBody:
            return tr("Belongs to another body");
        case otherPart:
            return tr("Belongs to another part");
        case notInBody:
            return tr("Doesn't belong to any body");
        case basePlane:
            return tr("Base plane");
        case afterTip:
            return tr("Feature is located after the tip of the body");
    }

    return QString();
}

namespace
{
// Per dialog, per origin it shows: whether a new part studio's planes were shown before it
// (ops#626, rank 52), so they stay after it
std::map<const TaskFeaturePick*, std::vector<bool>> studioPlanesOf;
}  // namespace

TaskFeaturePick::TaskFeaturePick(
    std::vector<App::DocumentObject*>& objects,
    const std::vector<featureStatus>& status,
    bool singleFeatureSelect,
    QWidget* parent
)
    : TaskBox(Gui::BitmapFactory().pixmap("edit-select-all"), tr("Select Attachment"), true, parent)
    , ui(new Ui_TaskFeaturePick)
    , doSelection(false)
{

    proxy = new QWidget(this);
    ui->setupUi(proxy);

    // clang-format off
    connect(ui->checkUsed, &QCheckBox::toggled, this, &TaskFeaturePick::onUpdate);
    connect(ui->checkOtherBody, &QCheckBox::toggled, this, &TaskFeaturePick::onUpdate);
    connect(ui->checkOtherPart, &QCheckBox::toggled, this, &TaskFeaturePick::onUpdate);
    connect(ui->radioIndependent, &QRadioButton::toggled, this, &TaskFeaturePick::onUpdate);
    connect(ui->radioDependent, &QRadioButton::toggled, this, &TaskFeaturePick::onUpdate);
    connect(ui->radioXRef, &QRadioButton::toggled, this, &TaskFeaturePick::onUpdate);
    connect(ui->listWidget, &QListWidget::itemSelectionChanged, this, &TaskFeaturePick::onItemSelectionChanged);
    connect(ui->listWidget, &QListWidget::itemDoubleClicked, this, &TaskFeaturePick::onDoubleClick);
    // clang-format on


    if (!singleFeatureSelect) {
        ui->listWidget->setSelectionMode(QAbstractItemView::ExtendedSelection);
    }

    // NOTE: generally there shouldn't be more then one origin
    std::map<App::Origin*, Gui::DatumElements> originVisStatus;

    auto statusIt = status.cbegin();
    auto objIt = objects.begin();
    assert(status.size() == objects.size());

    bool attached = false;
    for (; statusIt != status.end(); ++statusIt, ++objIt) {
        QListWidgetItem* item = new QListWidgetItem(QStringLiteral("%1 (%2)").arg(
            QString::fromUtf8((*objIt)->Label.getValue()),
            getFeatureStatusString(*statusIt)
        ));
        item->setData(Qt::UserRole, QString::fromLatin1((*objIt)->getNameInDocument()));
        ui->listWidget->addItem(item);

        App::Document* pDoc = (*objIt)->getDocument();
        documentName = pDoc->getName();
        if (!attached) {
            attached = true;
            attachDocument(Gui::Application::Instance->getDocument(pDoc));
        }

        // check if we need to set any origin in temporary visibility mode
        auto* datum = dynamic_cast<App::DatumElement*>(*objIt);
        if ((*statusIt == validFeature || *statusIt == basePlane) && datum) {
            // One origin per studio (ops#1396): the studio's, raised for a Body at its origin; a
            // view pick on it selects the Body's own row (onSelectionChanged)
            auto* origin = raisedOrigin(dynamic_cast<App::Origin*>(datum->getLCS()));
            if (origin) {
                if ((*objIt)->isDerivedFrom<App::Plane>()) {
                    originVisStatus[origin].setFlag(Gui::DatumElement::Planes, true);
                }
                else if ((*objIt)->isDerivedFrom<App::Line>()) {
                    originVisStatus[origin].setFlag(Gui::DatumElement::Axes, true);
                }
            }
        }
    }

    // Setup the origin's temporary visibility
    for (const auto& originPair : originVisStatus) {
        const auto& origin = originPair.first;

        auto* vpo = static_cast<Gui::ViewProviderCoordinateSystem*>(
            Gui::Application::Instance->getViewProvider(origin)
        );
        if (vpo) {
            // A new part studio's planes stay shown after the dialog (ops#626, rank 52)
            studioPlanesOf[this].push_back(vpo->isTemporaryVisibility());
            vpo->setTemporaryVisibility(originVisStatus[origin]);
            vpo->setTemporaryScale(Gui::ViewParams::instance()->getDatumTemporaryScaleFactor());
            vpo->setPlaneLabelVisibility(true);
            origins.push_back(vpo);
        }
    }

    // TODO may be update origin API to show only some objects (2015-08-31, Fat-Zer)

    groupLayout()->addWidget(proxy);
    statuses = status;
    updateList();
}

TaskFeaturePick::~TaskFeaturePick()
{
    std::vector<bool> studioPlanes;
    if (auto found = studioPlanesOf.find(this); found != studioPlanesOf.end()) {
        studioPlanes = found->second;
        studioPlanesOf.erase(found);
    }
    for (std::size_t index = 0; index < origins.size(); ++index) {
        Gui::ViewProviderCoordinateSystem* vpo = origins[index];
        vpo->resetTemporaryVisibility();
        vpo->resetTemporarySize();
        vpo->setPlaneLabelVisibility(false);
        // A new part studio's planes, shown before the dialog, stay (ops#626, rank 52), as
        // SketchWorkflow's attachment dialog leaves them
        if (index < studioPlanes.size() && studioPlanes[index]) {
            vpo->setTemporaryVisibility(Gui::DatumElement::Planes);
            vpo->setPlaneLabelVisibility(true);
        }
    }
}

void TaskFeaturePick::updateList()
{
    int index = 0;

    for (auto status : statuses) {
        QListWidgetItem* item = ui->listWidget->item(index);

        switch (status) {
            case validFeature:
                item->setHidden(false);
                break;
            case invalidShape:
                item->setHidden(true);
                break;
            case isUsed:
                item->setHidden(!ui->checkUsed->isChecked());
                break;
            case noWire:
                item->setHidden(true);
                break;
            case otherBody:
                item->setHidden(!ui->checkOtherBody->isChecked());
                break;
            case otherPart:
                item->setHidden(!ui->checkOtherPart->isChecked());
                break;
            case notInBody:
                item->setHidden(!ui->checkOtherPart->isChecked());
                break;
            case basePlane:
                item->setHidden(false);
                break;
            case afterTip:
                item->setHidden(true);
                break;
        }

        index++;
    }
}

void TaskFeaturePick::onUpdate(bool)
{
    bool enable = false;
    if (ui->checkOtherBody->isChecked() || ui->checkOtherPart->isChecked()) {
        enable = true;
    }

    ui->radioDependent->setEnabled(enable);
    ui->radioIndependent->setEnabled(enable);
    ui->radioXRef->setEnabled(enable);

    updateList();
}

std::vector<App::DocumentObject*> TaskFeaturePick::getFeatures()
{
    features.clear();
    QListIterator<QListWidgetItem*> i(ui->listWidget->selectedItems());
    while (i.hasNext()) {

        auto item = i.next();
        if (item->isHidden()) {
            continue;
        }

        QString t = item->data(Qt::UserRole).toString();
        features.push_back(t);
    }

    std::vector<App::DocumentObject*> result;

    for (const auto& feature : features) {
        result.push_back(
            App::GetApplication().getDocument(documentName.c_str())->getObject(feature.toLatin1().data())
        );
    }

    return result;
}

namespace
{

// FreeCAD-CH (ops#245): a sketch copied into the body is attached to the body's XY plane, with its
// Placement (where the original is, decision 40) as the offset. fixSketchSupport threw for a sketch
// plane not parallel to one of the base planes ("Sketch plane cannot be migrated", in a rotated
// body), and dropped the sketch's offset and rotation in its plane.
// The base plane parallel to the sketch, facing the same way, if there is one (ops#244 L6: an XZ
// sketch read "XY + 90 degrees"); else XY.
void attachInPlace(Sketcher::SketchObject* sketch, PartDesign::Body* body)
{
    App::Origin* origin = body->getOrigin();
    const Base::Placement placement = sketch->Placement.getValue();
    const Base::Vector3d normal = placement.getRotation().multVec(Base::Vector3d(0, 0, 1));
    App::Plane* plane = origin->getXY();
    Base::Placement planePlacement = origin->Placement.getValue() * plane->Placement.getValue();
    for (App::Plane* candidate : origin->planes()) {
        const Base::Placement candidatePlacement =
            origin->Placement.getValue() * candidate->Placement.getValue();
        const Base::Vector3d candidateNormal =
            candidatePlacement.getRotation().multVec(Base::Vector3d(0, 0, 1));
        // the sine of the angle between them, exact near zero
        if (normal.Dot(candidateNormal) > 0
            && normal.Cross(candidateNormal).Length() <= Precision::Angular()) {
            plane = candidate;
            planePlacement = candidatePlacement;
            break;
        }
    }
    sketch->AttachmentSupport.setValue(plane, "");
    sketch->MapReversed.setValue(false);
    sketch->AttachmentOffset.setValue(planePlacement.inverse() * placement);
    sketch->MapMode.setValue(Attacher::mmFlatFace);
}

}  // namespace

std::vector<App::DocumentObject*> TaskFeaturePick::buildFeatures()
{
    int index = 0;
    std::vector<App::DocumentObject*> result;
    // the copies made so far: removed again if a later one fails (ops#244 L6), as they were added
    // outside any transaction
    std::vector<App::DocumentObject*> made;
    auto removeMade = [&]() {
        for (App::DocumentObject* copy : made) {
            if (copy->isAttachedToDocument()) {
                copy->getDocument()->removeObject(copy->getNameInDocument());
            }
        }
        result.clear();
    };
    try {
        auto activeBody = PartDesignGui::getBody(false);
        if (!activeBody) {
            return result;
        }

        auto activePart = PartDesignGui::getPartFor(activeBody, false);

        for (auto status : statuses) {
            QListWidgetItem* item = ui->listWidget->item(index);

            if (item->isSelected() && !item->isHidden()) {
                QString t = item->data(Qt::UserRole).toString();
                auto obj = App::GetApplication()
                               .getDocument(documentName.c_str())
                               ->getObject(t.toLatin1().data());

                // build the dependent copy or reference if wanted by the user
                if (status == otherBody || status == otherPart || status == notInBody) {
                    if (!ui->radioXRef->isChecked()) {
                        // where it's added below
                        App::DocumentObject* target = activeBody;
                        if (status == otherPart && !PartDesignGui::getBodyFor(obj, false)) {
                            target = activePart;
                        }
                        QString refusal;
                        auto copy = makeCopy(
                            obj,
                            "",
                            ui->radioIndependent->isChecked(),
                            target,
                            &refusal
                        );
                        if (!copy) {
                            throw Base::RuntimeError(
                                refusal.isEmpty()
                                    ? fmt::format("'{}' can't be copied", obj->Label.getValue())
                                    : refusal.toStdString()
                            );
                        }
                        made.push_back(copy);

                        if (status == otherBody) {
                            activeBody->addObject(copy);
                        }
                        else if (status == otherPart) {
                            auto oBody = PartDesignGui::getBodyFor(obj, false);
                            if (!oBody) {
                                activePart->addObject(copy);
                            }
                            else {
                                activeBody->addObject(copy);
                            }
                        }
                        else if (status == notInBody) {
                            activeBody->addObject(copy);
                            // doesn't supposed to get here anything but sketch but to be on the
                            // safe side better to check
                            if (auto* sketch = freecad_cast<Sketcher::SketchObject*>(copy)) {
                                attachInPlace(sketch, activeBody);
                            }
                        }
                        result.push_back(copy);
                    }
                    else {
                        result.push_back(obj);
                    }
                }
                else {
                    result.push_back(obj);
                }
            }

            index++;
        }
    }
    catch (const Base::Exception& e) {
        e.reportException();
        removeMade();
    }
    catch (Py::Exception& e) {
        // reported by code analyzers
        e.clear();
        Base::Console().warning("Unexpected PyCXX exception\n");
        removeMade();
    }
    catch (const boost::exception&) {
        // reported by code analyzers
        Base::Console().warning("Unexpected boost exception\n");
        removeMade();
    }
    // FreeCAD-CH (ops#244, PR 246 verification): an OCC or standard exception from a copy left
    // the copies made before it in the document
    catch (const Standard_Failure& e) {
        Base::Console().error("A copy failed: %s\n", e.GetMessageString());
        removeMade();
    }
    catch (const std::exception& e) {
        Base::Console().error("A copy failed: %s\n", e.what());
        removeMade();
    }

    return result;
}

namespace
{

// An independent copy of a primitive: a shape binder of its whole shape, without a support
// (ops#244 P3, P5)
bool isPrimitiveCopy(const App::DocumentObject* original, const App::DocumentObject* copy)
{
    auto* binder = freecad_cast<const PartDesign::ShapeBinder*>(copy);
    return binder && binder->Support.getValues().empty() && !binder->TraceSupport.getValue()
        && original->isDerivedFrom<PartDesign::FeaturePrimitive>();
}

// Whether the object's recompute would change its shape: it must execute, or something it depends
// on was changed (whose recompute then enforces its own). Touched alone (a recompute that wouldn't
// execute it) doesn't count for the object itself (PR 261 review L1, L3). A dependency graph that
// can't be walked (a cycle, too deep) counts as stale: said, rather than the copy failing (PR 261
// verification).
bool isStale(const App::DocumentObject* obj)
{
    try {
        if (obj->mustRecompute()) {
            return true;
        }
        const std::vector<App::DocumentObject*> deps = obj->getOutListRecursive();
        return std::ranges::any_of(deps, [](const App::DocumentObject* dep) {
            return dep->isTouched() || dep->mustRecompute();
        });
    }
    catch (const Base::Exception&) {
        return true;
    }
}

// A copy that fails after it was added is removed again (PR 261 review L1): the callers' cleanup
// only knows the copies returned to them
class RemoveOnThrow
{
public:
    explicit RemoveOnThrow(App::DocumentObject*& copy)
        : copy(copy)
    {}
    RemoveOnThrow(const RemoveOnThrow&) = delete;
    RemoveOnThrow& operator=(const RemoveOnThrow&) = delete;
    ~RemoveOnThrow()
    {
        if (std::uncaught_exceptions() <= exceptions || !copy || !copy->isAttachedToDocument()) {
            return;
        }
        try {
            copy->getDocument()->removeObject(copy->getNameInDocument());
        }
        catch (...) {  // NOLINT(bugprone-empty-catch): already unwinding
        }
    }

private:
    App::DocumentObject*& copy;
    const int exceptions = std::uncaught_exceptions();
};

}  // namespace

App::DocumentObject* TaskFeaturePick::copySketchIntoBody(
    App::DocumentObject* sketch,
    App::DocumentObject* body,
    QString* refusal
)
{
    auto activeBody = freecad_cast<PartDesign::Body*>(body);
    if (!activeBody || !sketch) {
        return nullptr;
    }
    App::DocumentObject* copy = makeCopy(sketch, "", /*independent=*/true, activeBody, refusal);
    if (!copy) {
        return nullptr;
    }
    activeBody->addObject(copy);
    if (auto* copied = freecad_cast<Sketcher::SketchObject*>(copy)) {
        attachInPlace(copied, activeBody);
    }
    return copy;
}

App::DocumentObject* TaskFeaturePick::makeCopy(
    App::DocumentObject* obj,
    std::string sub,
    bool independent,
    App::DocumentObject* target,
    QString* refusal
)
{

    App::DocumentObject* copy = nullptr;
    auto refuse = [&](const QString& why) -> App::DocumentObject* {
        if (refusal) {
            *refusal = why;
        }
        return nullptr;
    };
    // Check for null to avoid segfault
    if (!obj) {
        return copy;
    }
    const QString label = QString::fromUtf8(obj->Label.getValue());
    // FreeCAD-CH (ops#244 P4): the copy goes into its target's document. It was made in the
    // active document, which needn't be the target's (the target's addObject then failed). A
    // dependent copy links the original, and these links don't reach another document.
    App::Document* doc =
        target ? target->getDocument() : App::GetApplication().getActiveDocument();
    if (!doc) {
        return copy;
    }
    const RemoveOnThrow removeOnThrow(copy);
    if (!independent && obj->getDocument() != doc) {
        return refuse(QObject::tr(
                          "'%1' is in another document, which a dependent copy can't link. Make "
                          "an independent copy instead."
        )
                          .arg(label));
    }
    // FreeCAD-CH (ops#244 L4): a sketch's axes and root point aren't in its shape, so a shape
    // binder of one bound nothing (the pick became "V_Axis1", which names no element). An
    // independent copy is a sketch, which has them. Any element the shape doesn't have (also
    // N_Axis, AxisN, ExternalEdgeN: PR 246 review L5).
    if (!independent && obj->isDerivedFrom<Sketcher::SketchObject>()) {
        const std::string element = Data::oldElementName(sub.c_str());
        bool inShape = false;
        try {
            inShape = !static_cast<Part::Feature*>(obj)
                           ->Shape.getShape()
                           .getSubShape(element.c_str(), /*silent=*/true)
                           .IsNull();
        }
        catch (const Base::Exception&) {
        }
        catch (const Standard_Failure&) {
        }
        if (!element.empty() && !inShape) {
            return refuse(QObject::tr(
                              "%1 of '%2' isn't part of the sketch's shape, so a dependent copy "
                              "can't hold it. Make an independent copy instead."
            )
                              .arg(QString::fromStdString(element), label));
        }
    }
    // FreeCAD-CH (ops#244 P3, P5): an independent copy of a primitive is a shape binder of its
    // shape (below), as other features' are. A primitive copy in a body joined its solid chain:
    // the body's previous Tip became its BaseFeature, so its recompute fused it with (or cut it
    // from) the body's solid, not the original's shape (P5), and one made while a feature was in
    // edit became that feature's base, a cycle (P3). The user's decision, 2026-10-11.
    if (independent && obj->isDerivedFrom<Sketcher::SketchObject>()) {

        // we do know that the created instance is a document object, as obj is one. But we do not
        // know which exact type
        const auto name = fmt::format("Copy{}", obj->getNameInDocument());
        copy = doc->addObject(obj->getTypeId().getName(), name.c_str());

        // copy over all properties
        std::vector<App::Property*> props;
        obj->getPropertyList(props);

        for (App::Property* prop : props) {

            // independent copies don't have links and are not attached. Every link property,
            // also an XLink list or container (a dynamic one would be made and pasted below,
            // PR 224 review L2); the ExpressionEngine is one too: the expressions are made again
            // for the copy, below
            if (prop->isDerivedFrom<App::PropertyLinkBase>()
                || (prop->getGroup() && strcmp(prop->getGroup(), "Attachment") == 0)) {
                continue;
            }

            // FreeCAD-CH (ops#236): paired by name. The two lists were walked side by side, and
            // the original's dynamic properties (listed first) put every pair one place off (a
            // Paste between other types threw a bad cast). A dynamic property is made on the copy.
            const char* propName = prop->getName();
            App::Property* cprop = copy->getPropertyByName(propName);
            if (!cprop) {
                cprop = copy->addDynamicProperty(
                    prop->getTypeId().getName(),
                    propName,
                    prop->getGroup(),
                    prop->getDocumentation(),
                    prop->getType()
                );
                // with the status bits set after it was made: Hidden, ReadOnly, ... (PR 224
                // review L3)
                if (cprop) {
                    cprop->setStatusValue(prop->getStatus());
                }
            }
            if (!cprop || cprop->getTypeId() != prop->getTypeId()) {
                continue;
            }

            if (strcmp(propName, "Label") == 0) {
                static_cast<App::PropertyString*>(cprop)->setValue(name.c_str());
                continue;
            }

            cprop->Paste(*prop);
        }

        // FreeCAD-CH (ops#241, PR 224 review M2): the copy keeps the original's global place.
        // Detached (the Attachment group isn't copied), it is placed by its Placement alone, which
        // is relative to its container: the pasted one placed it in the target container's frame
        // as the original is in its own, so a copy into a body placed otherwise moved, silently.
        if (auto* geoCopy = freecad_cast<App::GeoFeature*>(copy)) {
            const Base::Placement targetPlacement =
                target ? App::GeoFeature::getGlobalPlacement(target) : Base::Placement();
            geoCopy->Placement.setValue(
                targetPlacement.inverse() * App::GeoFeature::getGlobalPlacement(obj)
            );
        }

        // FreeCAD-CH (ops#236): the expressions belong to the copy. Pasted, their paths and
        // expressions kept the original as their owner: they read the original's values, a
        // constraint deletion on the copy didn't renumber them, and the copy's recompute threw
        // "Invalid property owner". Made again from their text, for the copy.
        // An expression that names its own object (Sketch.Constraints.Len, <<Label>>...) prints
        // as .Constraints.Len, so it names the copy (PR 224 review M1, tested). One on Label isn't
        // made again: it would replace the copy's label (L4).
        // An expression on Placement gives the original's place in its own container: where the
        // copy's container is placed otherwise (its Placement converted above), its recompute
        // would move the copy back there, silently (PR 224 round 2). Not made again then, with a
        // warning.
        const Base::Placement& copyPlacement =
            static_cast<App::GeoFeature*>(copy)->Placement.getValue();
        const bool movedPlacement = !copyPlacement.isSame(
            static_cast<App::GeoFeature*>(obj)->Placement.getValue(),
            Precision::Confusion()
        );
        for (const auto& [path, expression] : obj->ExpressionEngine.getExpressions()) {
            if (path.getPropertyName() == "Label") {
                continue;
            }
            if (movedPlacement && path.getPropertyName() == "Placement") {
                Base::Console().warning(
                    "The copy '%s' of '%s' doesn't take the expression of %s: its container is "
                    "placed otherwise\n",
                    copy->Label.getValue(),
                    obj->Label.getValue(),
                    path.toString().c_str()
                );
                continue;
            }
            // A copy into another document (P4) would read Sheet.A1 or <<Params>>.Width there
            // (PR 246 review L6): a same-named object gives another value, silently. Not made
            // again, with a warning.
            if (obj->getDocument() != doc) {
                std::vector<std::string> labels;
                const auto others = expression->getDepObjects(&labels);
                if (!labels.empty() || std::ranges::any_of(others, [&](const auto& entry) {
                        return entry.first != obj;
                    })) {
                    Base::Console().warning(
                        "The copy '%s' of '%s' doesn't take the expression of %s: it reads other "
                        "objects of '%s', and the copy is in '%s'\n",
                        copy->Label.getValue(),
                        obj->Label.getValue(),
                        path.toString().c_str(),
                        obj->getDocument()->Label.getValue(),
                        doc->Label.getValue()
                    );
                    continue;
                }
            }
            try {
                copy->setExpression(
                    App::ObjectIdentifier::parse(copy, path.toString()),
                    App::Expression::parse(copy, expression->toString())
                );
            }
            catch (const Base::Exception& e) {
                Base::Console().warning(
                    "The copy '%s' of '%s' doesn't take the expression of %s: %s\n",
                    copy->Label.getValue(),
                    obj->Label.getValue(),
                    path.toString().c_str(),
                    e.what()
                );
            }
        }

        // An independent copy links nothing outside (its links weren't copied). Its projections
        // stay, detached as a parked link's are (SketchObject::parkExternalGeometry): no
        // reference, not Missing. So the constraints on them, its degrees of freedom and its
        // Shape (defining external edges included) stay the original's, and its recompute keeps
        // them fixed: a reference left on a projection would be linked again by
        // rebuildExternalGeometry's re-check of missing elements. The copy only: the original is
        // never touched (ops#233: delConstraintsToExternal() ran on obj, once per property).
        if (auto* sketchCopy = freecad_cast<Sketcher::SketchObject*>(copy)) {
            std::vector<Part::Geometry*> external = sketchCopy->ExternalGeo.getValues();
            if (external.size() > 2) {
                for (auto it = external.begin() + 2; it != external.end(); ++it) {
                    *it = (*it)->clone();
                    auto facade = Sketcher::ExternalGeometryFacade::getFacade(*it);
                    facade->setRef(std::string());
                    facade->setFlag(Sketcher::ExternalGeometryExtension::Missing, false);
                }
                sketchCopy->ExternalGeo.setValues(std::move(external));
            }
            sketchCopy->ExternalTypes.setValues({});
            // Constraints were pasted before ExternalGeo (declaration order), against the axes
            // alone: a constraint on a projection was marked invalid, and an invalid list reads
            // as empty (no constraints solved, none shown, the next addConstraint drops them all)
            sketchCopy->Constraints.checkConstraintIndices(
                sketchCopy->getHighestCurveIndex(),
                -sketchCopy->getExternalGeometryCount()
            );
            sketchCopy->Constraints.acceptGeometry(sketchCopy->getCompleteGeometry());
        }

        // The pasted Shape names its elements after the original (its element map), and the
        // copy's first recompute names them after the copy: a link a caller sets before that maps
        // names the copy then loses ("?Face1"), and the reference comes back resolved by
        // geometry, with a Warning. So the copy gets its own Shape here, before any caller links
        // it (ops#230; the Pipe panel did it for its spines and sections since ops#225). A sketch
        // copy has no attachment and links nothing outside (above).
        // A recomputed copy has its own element names, so a caller's Face1/Edge1 would no longer
        // be flagged when it names another element than the one picked (PR 223 review N1): the
        // callers link the picked element instead (copiedElement).
        if (!copy->recomputeFeature()) {
            Base::Console().warning(
                "The copy '%s' of '%s' doesn't recompute: %s\n",
                copy->Label.getValue(),
                obj->Label.getValue(),
                copy->getStatusString()
            );
        }
    }
    else {

        const std::string name = (!independent ? std::string("Reference") : std::string("Copy"))
            + obj->getNameInDocument();
        const std::string entity = sub;

        Part::PropertyPartShape* shapeProp = nullptr;

        // TODO Replace it with commands (2015-09-11, Fat-Zer)
        if (obj->isDerivedFrom<Part::Datum>()) {
            // we need to reference the individual datums and make again datums. This is important
            // as datum adjust their size dependent on the part size, hence simply copying the shape
            // is not enough
            long int mode = mmDeactivated;
            if (obj->is<PartDesign::Point>()) {
                mode = mm0Vertex;
            }
            else if (obj->is<PartDesign::Line>()) {
                mode = mm1TwoPoints;
            }
            else if (obj->is<PartDesign::Plane>()) {
                mode = mmFlatFace;
            }
            else {
                // a legacy coordinate system: its copy came unattached at the origin, without the
                // picked axis or plane (PR 227 review L1)
                return refuse(QObject::tr("'%1' can't be copied. Make a cross-reference instead.")
                                  .arg(label));
            }
            // A dependent copy is attached to the original, and the attacher reads the original's
            // placement in its own body: in a body placed otherwise, the copy would sit elsewhere,
            // silently (PR 227 review M1)
            if (!independent) {
                const Base::Placement container = App::GeoFeature::getGlobalPlacement(obj)
                    * static_cast<App::GeoFeature*>(obj)->Placement.getValue().inverse();
                const Base::Placement targetPlacement =
                    target ? App::GeoFeature::getGlobalPlacement(target) : Base::Placement();
                if (!PartDesign::ShapeBinder::samePlace(container, targetPlacement)) {
                    return refuse(
                        QObject::tr(
                            "A dependent copy of '%1' would not be where '%1' is: the container "
                            "of '%1' is placed differently from this one. Make an independent "
                            "copy instead."
                        )
                            .arg(label)
                    );
                }
            }

            // FreeCAD-CH (ops#244 P6): a datum of the original's type. Part::Datum is abstract:
            // addObject<Part::Datum> made nothing, and the null was dereferenced below.
            copy = doc->addObject(obj->getTypeId().getName(), name.c_str());
            if (!copy) {
                return refuse(QObject::tr("'%1' can't be copied.").arg(label));
            }
            Part::Datum* datumCopy = static_cast<Part::Datum*>(copy);

            // TODO Recheck this. This looks strange in case of independent copy (2015-10-31,
            // Fat-Zer)
            if (!independent) {
                datumCopy->AttachmentSupport.setValue(obj, entity.c_str());
                datumCopy->MapMode.setValue(mode);
            }
            else {
                // A datum's shape is made from its Placement (setting the Shape set the Placement
                // the original has in its own container): where the original is, as for the
                // copies above (decision 40), with the original's size
                for (const char* sizeName : {"ResizeMode", "Length", "Width"}) {
                    App::Property* size = obj->getPropertyByName(sizeName);
                    App::Property* copySize = copy->getPropertyByName(sizeName);
                    if (size && copySize && size->getTypeId() == copySize->getTypeId()) {
                        copySize->Paste(*size);
                    }
                }
                const Base::Placement targetPlacement =
                    target ? App::GeoFeature::getGlobalPlacement(target) : Base::Placement();
                datumCopy->Placement.setValue(
                    targetPlacement.inverse() * App::GeoFeature::getGlobalPlacement(obj)
                );
            }
        }
        else if (obj->is<PartDesign::ShapeBinder>() || obj->isDerivedFrom<Part::Feature>()) {

            auto* shapeBinderObj = doc->addObject<PartDesign::ShapeBinder>(name.c_str());
            copy = shapeBinderObj;
            if (!independent) {
                // FreeCAD-CH (ops#244, decision 40): where the original is. Without TraceSupport
                // the binder takes the support's place in its own container, so across containers
                // placed otherwise it moved, silently; with it, the binder follows both
                // containers' global placements, now and after either moves.
                shapeBinderObj->Support.setValue(obj, entity.c_str());
                shapeBinderObj->TraceSupport.setValue(true);
            }
            else {
                shapeProp = &shapeBinderObj->Shape;
            }
        }
        else if (obj->isDerivedFrom<App::Plane>() || obj->isDerivedFrom<App::Line>()) {

            auto* shapeBinderObj = doc->addObject<PartDesign::ShapeBinder>(name.c_str());
            copy = shapeBinderObj;
            if (!independent) {
                shapeBinderObj->Support.setValue(obj, entity.c_str());
                shapeBinderObj->TraceSupport.setValue(true);  // as above (ops#244)
            }
            else {
                std::vector<std::string> subvalues;
                subvalues.push_back(entity);
                // FreeCAD-CH (ops#244 P6): from the original (the new binder is empty), where the
                // original is (decision 40): its shape is placed in the original's body
                auto* geoObj = static_cast<App::GeoFeature*>(obj);
                Part::TopoShape shape =
                    PartDesign::ShapeBinder::buildShapeFromReferences(geoObj, subvalues);
                shapeBinderObj->Shape.setValue(shape);
                const Base::Placement targetPlacement =
                    target ? App::GeoFeature::getGlobalPlacement(target) : Base::Placement();
                shapeBinderObj->Placement.setValue(
                    targetPlacement.inverse() * geoObj->globalPlacement()
                );
            }
        }

        if (independent && shapeProp) {
            auto* featureObj = static_cast<Part::Feature*>(obj);
            // A primitive's copy binds its whole shape (ops#244 P3, P5): it has the original's
            // elements under their index names, as the primitive copy it replaces had
            // (copiedElement), so the callers' checks of the picked element still hold
            const bool whole = entity.empty() || isPrimitiveCopy(obj, copy);
            shapeProp->setValue(
                whole ? featureObj->Shape.getValue()
                      : featureObj->Shape.getShape().getSubShape(entity.c_str())
            );
            // FreeCAD-CH (PR 224 round 2, decision 40): where the original is, as for the copies
            // above. The binder took the shape's placement, relative to the original's container:
            // a copy into a container placed otherwise moved, silently. (A dependent binder traces
            // its support instead, ops#244.)
            auto* binder = static_cast<PartDesign::ShapeBinder*>(copy);
            const Base::Placement container = App::GeoFeature::getGlobalPlacement(obj)
                * featureObj->Placement.getValue().inverse();
            const Base::Placement targetPlacement =
                target ? App::GeoFeature::getGlobalPlacement(target) : Base::Placement();
            binder->Placement.setValue(
                targetPlacement.inverse() * container * binder->Placement.getValue()
            );
            // Said once the callers keep the copy: they remove one whose picked element differs
            // (copiedElement, PR 261 review)
            if (sub.empty() || copiedElement(obj, copy, sub)) {
                // The copy takes the shape as last computed, the one shown. An original changed
                // and not recomputed (or something it is made from) would give its new shape on
                // its recompute, which the copy never takes: said, not silent (a primitive copy
                // recomputed itself, which a check of the picked element then stopped)
                if (isStale(obj)) {
                    Base::Console().warning(
                        "'%s' isn't up to date: its copy '%s' takes its shape as last computed\n",
                        obj->Label.getValue(),
                        copy->Label.getValue()
                    );
                }
                // A primitive's shape is the body's solid at that feature, made on its base
                // (decided on PR 261's review, as for the copy of a pad): an additive one's fused
                // with the base, a subtractive one's cut from it
                auto* primitive = freecad_cast<PartDesign::FeaturePrimitive*>(obj);
                App::DocumentObject* base = primitive ? primitive->BaseFeature.getValue() : nullptr;
                if (whole && base) {
                    Base::Console().warning(
                        "The copy '%s' of '%s' is the body's solid at '%s' (on '%s'), not '%s' "
                        "alone\n",
                        copy->Label.getValue(),
                        obj->Label.getValue(),
                        obj->Label.getValue(),
                        base->Label.getValue(),
                        obj->Label.getValue()
                    );
                }
            }
        }
    }

    return copy;
}

namespace
{

// The shape of an element, or null when it can't be read; placed globally (by the object's global
// placement) when `placed`
TopoDS_Shape elementShape(App::DocumentObject* obj, const std::string& sub, bool placed)
{
    const Part::ShapeOptions options = Part::ShapeOption::NeedSubElement
        | Part::ShapeOption::ResolveLink;
    try {
        TopoDS_Shape shape = Part::Feature::getTopoShape(obj, options, sub.c_str()).getShape();
        if (placed && !shape.IsNull()) {
            const Base::Placement global = App::GeoFeature::getGlobalPlacement(obj);
            shape = shape.Moved(TopLoc_Location(Part::TopoShape::convert(global.toMatrix())));
        }
        return shape;
    }
    catch (const Base::Exception&) {
    }
    catch (const Standard_Failure&) {
    }
    return {};
}

}  // namespace

// The properties that tell one element from another: its type, its length, area or point, and
// its centre of mass, in the frames described below. The Pipe panel's copy step uses it too
// (ops#234, ops#243).
bool TaskFeaturePick::sameElement(
    App::DocumentObject* original,
    App::DocumentObject* copy,
    const std::string& sub
)
{
    if (sub.empty() || original == copy) {
        return true;
    }
    // An independent copy keeps the original's global place, so its own Placement differs from
    // the original's when their containers are placed differently (PR 224 review M2, round 2):
    // both are compared without it, in their own frame. A dependent copy (a shape binder with a
    // support, which traces it: ops#244) globally, where it is where the original is.
    auto* binder = freecad_cast<PartDesign::ShapeBinder*>(copy);
    const bool placed = binder && binder->TraceSupport.getValue();
    TopoDS_Shape before = elementShape(original, sub, placed);
    TopoDS_Shape after = elementShape(copy, sub, placed);
    // The reference is already broken on the original: on a copy that has the element it would
    // name another one, silently; and where neither has it (?Edge3 after a recompute of the
    // original lost it), the copy would carry the broken reference on (ops#243 L4)
    if (before.IsNull() || after.IsNull() || after.ShapeType() != before.ShapeType()) {
        return false;
    }
    auto measure = [](const TopoDS_Shape& shape, double& size, gp_Pnt& center) {
        GProp_GProps props;
        switch (shape.ShapeType()) {
            case TopAbs_VERTEX:
                size = 0;
                center = BRep_Tool::Pnt(TopoDS::Vertex(shape));
                return;
            case TopAbs_EDGE:
            case TopAbs_WIRE:
                BRepGProp::LinearProperties(shape, props);
                break;
            default:
                BRepGProp::SurfaceProperties(shape, props);
                break;
        }
        size = props.Mass();
        center = props.CentreOfMass();
    };
    double sizeBefore = 0;
    double sizeAfter = 0;
    gp_Pnt centerBefore;
    gp_Pnt centerAfter;
    try {
        measure(before, sizeBefore, centerBefore);
        measure(after, sizeAfter, centerAfter);
    }
    catch (const Standard_Failure&) {
        return false;  // not shown to be the same
    }
    const double tolerance = Precision::Confusion() * std::max(1.0, std::abs(sizeBefore));
    if (std::abs(sizeAfter - sizeBefore) > tolerance
        || centerAfter.Distance(centerBefore) > Precision::Confusion() * 10) {
        return false;
    }
    // FreeCAD-CH (ops#244 L5): where it lies too. Two elements of the same size and centre can lie
    // otherwise: the two diagonals of a square, two equal faces turned about their centre. Their
    // vertices (as a set: an edge may run the other way) and their bounding boxes (a closed edge
    // has a single vertex) tell them apart.
    auto vertices = [](const TopoDS_Shape& shape) {
        TopTools_IndexedMapOfShape map;
        TopExp::MapShapes(shape, TopAbs_VERTEX, map);
        std::vector<gp_Pnt> points;
        for (int i = 1; i <= map.Extent(); ++i) {
            points.push_back(BRep_Tool::Pnt(TopoDS::Vertex(map(i))));
        }
        return points;
    };
    const double closeEnough = Precision::Confusion() * 10;
    try {
        const std::vector<gp_Pnt> pointsBefore = vertices(before);
        const std::vector<gp_Pnt> pointsAfter = vertices(after);
        if (pointsBefore.size() != pointsAfter.size()) {
            return false;
        }
        for (const gp_Pnt& point : pointsBefore) {
            if (std::ranges::none_of(pointsAfter, [&](const gp_Pnt& other) {
                    return other.Distance(point) <= closeEnough;
                })) {
                return false;
            }
        }
        Bnd_Box boxBefore;
        Bnd_Box boxAfter;
        BRepBndLib::AddOptimal(before, boxBefore, false, false);
        BRepBndLib::AddOptimal(after, boxAfter, false, false);
        if (boxBefore.IsVoid() != boxAfter.IsVoid()) {
            return false;
        }
        if (!boxBefore.IsVoid()) {
            // AddOptimal's box of a large or curved element is only that close (PR 246 review
            // L4): the tolerance grows with its diagonal
            const double nearBox = std::max(
                closeEnough,
                1e-9 * boxBefore.CornerMin().Distance(boxBefore.CornerMax())
            );
            return boxBefore.CornerMin().Distance(boxAfter.CornerMin()) <= nearBox
                && boxBefore.CornerMax().Distance(boxAfter.CornerMax()) <= nearBox;
        }
    }
    catch (const Standard_Failure&) {
        return false;  // not shown to be the same
    }
    return true;
}

QString TaskFeaturePick::copyDiffers(App::DocumentObject* original, const std::string& sub)
{
    const QString label = QString::fromUtf8(original->Label.getValue());
    const std::string index = Data::oldElementName(sub.c_str());
    // a pick that names no element (PR 227 review L3: the message showed an empty name)
    if (index.empty()) {
        return QObject::tr(
                   "The selection '%1' of '%2' names no element. Select the element again, or "
                   "make a cross-reference instead."
        )
            .arg(QString::fromStdString(sub), label);
    }
    return QObject::tr(
               "%1 of '%2' is another element on its copy, whose shape differs (or the element "
               "can't be read). If '%2' isn't up to date, recompute it and select the element "
               "again; otherwise make a cross-reference instead."
    )
        .arg(QString::fromStdString(index), label);
}

std::optional<std::string> TaskFeaturePick::copiedElement(
    App::DocumentObject* original,
    App::DocumentObject* copy,
    const std::string& sub
)
{
    const std::string index = Data::oldElementName(sub.c_str());
    if (!copy || sub.empty() || original == copy || PartDesign::Feature::isDatum(copy)) {
        return std::string();
    }
    // a sub that names no element (PR 227 review L3)
    if (index.empty()) {
        return std::nullopt;
    }
    // An independent sketch copy (recomputed by makeCopy) or primitive copy (a shape binder of
    // the whole shape: ops#244 P3, P5) has the original's elements under the same index names
    if (isPrimitiveCopy(original, copy)
        || (copy->getTypeId() == original->getTypeId()
            && copy->isDerivedFrom<Sketcher::SketchObject>())) {
        if (!sameElement(original, copy, index)) {
            return std::nullopt;
        }
        return index;
    }
    // a shape binder of that element alone
    std::string kind = index;
    kind.erase(std::remove_if(kind.begin(), kind.end(), &isdigit), kind.end());
    return kind + "1";
}

bool TaskFeaturePick::isSingleSelectionEnabled() const
{
    ParameterGrp::handle hGrp = App::GetApplication()
                                    .GetUserParameter()
                                    .GetGroup("BaseApp")
                                    ->GetGroup("Preferences")
                                    ->GetGroup("Selection");
    return hGrp->GetBool("singleClickFeatureSelect", true);
}

void TaskFeaturePick::onSelectionChanged(const Gui::SelectionChanges& msg)
{
    if (doSelection) {
        return;
    }
    doSelection = true;
    ui->listWidget->clearSelection();
    for (Gui::SelectionSingleton::SelObj obj : Gui::Selection().getSelection()) {
        for (int row = 0; row < ui->listWidget->count(); row++) {
            QListWidgetItem* item = ui->listWidget->item(row);
            QString t = item->data(Qt::UserRole).toString();
            if (t.compare(QString::fromLatin1(obj.FeatName)) == 0
                || standsForRow(obj.pObject, t, documentName)) {
                item->setSelected(true);

                if (msg.Type == Gui::SelectionChanges::AddSelection) {
                    std::string docNameCopy = documentName;
                    if (isSingleSelectionEnabled()) {
                        QMetaObject::invokeMethod(
                            qobject_cast<Gui::ControlSingleton*>(&Gui::Control()),
                            [docNameCopy] { acceptDialogOf(docNameCopy); },
                            Qt::QueuedConnection
                        );
                    }
                }
            }
        }
    }
    doSelection = false;
}

void TaskFeaturePick::onItemSelectionChanged()
{
    if (doSelection) {
        return;
    }
    doSelection = true;
    ui->listWidget->blockSignals(true);
    Gui::Selection().clearSelection();
    for (int row = 0; row < ui->listWidget->count(); row++) {
        QListWidgetItem* item = ui->listWidget->item(row);
        QString t = item->data(Qt::UserRole).toString();
        if (item->isSelected()) {
            Gui::Selection().addSelection(documentName.c_str(), t.toLatin1());
        }
    }
    ui->listWidget->blockSignals(false);
    doSelection = false;
}

void TaskFeaturePick::onDoubleClick(QListWidgetItem* item)
{
    if (doSelection) {
        return;
    }
    doSelection = true;
    QString t = item->data(Qt::UserRole).toString();
    Gui::Selection().addSelection(documentName.c_str(), t.toLatin1());
    doSelection = false;

    std::string docNameCopy = documentName;
    QMetaObject::invokeMethod(
        qobject_cast<Gui::ControlSingleton*>(&Gui::Control()),
        [docNameCopy] { acceptDialogOf(docNameCopy); },
        Qt::QueuedConnection
    );
}

void TaskFeaturePick::slotDeletedObject(const Gui::ViewProviderDocumentObject& Obj)
{
    if (const auto it = std::ranges::find(origins, &Obj); it != origins.end()) {
        origins.erase(it);
    }
}

void TaskFeaturePick::slotUndoDocument(const Gui::Document& doc)
{
    if (origins.empty()) {
        // The document may be closed before the timer fires, so look it up again by name
        QTimer::singleShot(100, [docT = App::DocumentT(doc.getDocument())]() {
            if (App::Document* appDoc = docT.getDocument()) {
                Gui::Control().closeDialog(appDoc);
            }
        });
    }
}

void TaskFeaturePick::slotDeleteDocument(const Gui::Document&)
{
    origins.clear();
}

void TaskFeaturePick::showExternal(bool val)
{
    ui->checkOtherBody->setChecked(val);
    ui->checkOtherPart->setChecked(val);
    updateList();
}


//**************************************************************************
//**************************************************************************
// TaskDialog
//++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++

TaskDlgFeaturePick::TaskDlgFeaturePick(
    std::vector<App::DocumentObject*>& objects,
    const std::vector<TaskFeaturePick::featureStatus>& status,
    std::function<bool(std::vector<App::DocumentObject*>)> afunc,
    std::function<void(std::vector<App::DocumentObject*>)> wfunc,
    bool singleFeatureSelect,
    std::function<void(void)> abortfunc /* = NULL */
)
    : TaskDialog()
    , accepted(false)
{
    pick = new TaskFeaturePick(objects, status, singleFeatureSelect);
    Content.push_back(pick);

    acceptFunction = afunc;
    workFunction = wfunc;
    abortFunction = abortfunc;
}

TaskDlgFeaturePick::~TaskDlgFeaturePick()
{
    // do the work now as before in accept() the dialog is still open, hence the work
    // function could not open another dialog
    if (accepted) {
        try {
            workFunction(pick->buildFeatures());
        }
        catch (...) {
        }
    }
    else if (abortFunction) {

        // Get rid of the TaskFeaturePick before the TaskDialog dtor does. The
        // TaskFeaturePick holds pointers to things (ie any implicitly created
        // Body objects) that might be modified/removed by abortFunction.
        for (auto it : Content) {
            delete it;
        }
        Content.clear();

        try {
            abortFunction();
        }
        catch (...) {
        }
    }
}

//==== calls from the TaskView ===============================================================


void TaskDlgFeaturePick::open()
{}

void TaskDlgFeaturePick::clicked(int)
{}

bool TaskDlgFeaturePick::accept()
{
    accepted = acceptFunction(pick->getFeatures());
    return accepted;
}

bool TaskDlgFeaturePick::reject()
{
    accepted = false;
    return true;
}

void TaskDlgFeaturePick::showExternal(bool val)
{
    pick->showExternal(val);
}


#include "moc_TaskFeaturePick.cpp"
