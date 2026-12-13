// SPDX-License-Identifier: LGPL-2.1-or-later
/****************************************************************************
 *                                                                          *
 *   Copyright (c) 2023 Ondsel <development@ondsel.com>                     *
 *                                                                          *
 *   This file is part of FreeCAD.                                          *
 *                                                                          *
 *   FreeCAD is free software: you can redistribute it and/or modify it     *
 *   under the terms of the GNU Lesser General Public License as            *
 *   published by the Free Software Foundation, either version 2.1 of the   *
 *   License, or (at your option) any later version.                        *
 *                                                                          *
 *   FreeCAD is distributed in the hope that it will be useful, but         *
 *   WITHOUT ANY WARRANTY; without even the implied warranty of             *
 *   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU       *
 *   Lesser General Public License for more details.                        *
 *                                                                          *
 *   You should have received a copy of the GNU Lesser General Public       *
 *   License along with FreeCAD. If not, see                                *
 *   <https://www.gnu.org/licenses/>.                                       *
 *                                                                          *
 ***************************************************************************/


#include <boost/core/ignore_unused.hpp>
#include <QApplication>
#include <QKeyEvent>
#include <QLineEdit>
#include <QMessageBox>
#include <QTimer>
#include <QMenu>
#include <QString>
#include <vector>
#include <sstream>
#include <iostream>
#include <Inventor/nodes/SoSeparator.h>
#include <Inventor/draggers/SoDragger.h>
#include <Inventor/events/SoKeyboardEvent.h>
#include <Inventor/nodes/SoSwitch.h>
#include <Inventor/nodes/SoTransform.h>
#include <Inventor/sensors/SoFieldSensor.h>
#include <Inventor/sensors/SoSensor.h>


#include <chrono>
#include <functional>
#include <memory>
#include <numbers>
#include <set>
#include <utility>
#include <algorithm>
#include <iterator>
#include <Inventor/SoPath.h>
#include <Inventor/SoPickedPoint.h>
#include <Inventor/details/SoDetail.h>

#include <App/Link.h>
#include <App/Document.h>
#include <App/DocumentObject.h>
#include <App/ExpressionParser.h>
#include <App/Part.h>
#include <App/GeoFeature.h>
#include <App/Services.h>
#include <Base/ServiceProvider.h>

#include <Base/Quantity.h>
#include <Base/Tools.h>

#include <Gui/ActionFunction.h>
#include <Gui/Application.h>
#include <Gui/BitmapFactory.h>
#include <Gui/CommandT.h>
#include <Gui/Control.h>
#include <Gui/ForkKeymap.h>
#include <Gui/ViewProviderCoordinateSystem.h>
#include <Gui/TaskView/TaskView.h>
#include <Gui/Workbench.h>
#include <Gui/WorkbenchManager.h>
#include <Gui/Inventor/Draggers/SoLinearDragger.h>
#include <Gui/Inventor/Draggers/SoRotationDragger.h>
#include <Gui/Inventor/Draggers/SoTransformDragger.h>
#include <Gui/MDIView.h>
#include <Gui/MainWindow.h>
#include <Gui/View3DInventor.h>
#include <Gui/View3DInventorViewer.h>
#include <Gui/ViewProviderLink.h>
#include <Gui/ViewProviderGeometryObject.h>
#include <Gui/ViewParams.h>
#include <Gui/Selection/SoFCSelectionAction.h>

#include <Mod/Assembly/App/AssemblyLink.h>
#include <Mod/Assembly/App/AssemblyObject.h>
#include <Mod/Assembly/App/AssemblyUtils.h>
#include <Mod/Assembly/App/Groups.h>
#include <Mod/PartDesign/App/Body.h>

#include "TaskAssemblyMessages.h"

#include "ViewProviderAssembly.h"
#include "ViewProviderAssemblyPy.h"

#include <Gui/Utilities.h>


using namespace Assembly;
using namespace AssemblyGui;

namespace
{
// FreeCAD-CH (ops#640, C8): the value box beside the triad. Enter applies the typed value and keeps
// the box open for the next one (GC-T2); Esc closes it and keeps the move. Neither key reaches the
// 3D view, whose Esc would leave the assembly's edit.
class TriadValueBox: public QLineEdit
{
public:
    explicit TriadValueBox(QWidget* parent)
        : QLineEdit(parent)
    {}
    std::function<void()> onEnter;
    std::function<void()> onEscape;

protected:
    void keyPressEvent(QKeyEvent* event) override
    {
        if (event->key() == Qt::Key_Return || event->key() == Qt::Key_Enter) {
            if (onEnter) {
                onEnter();
            }
            event->accept();
            return;
        }
        if (event->key() == Qt::Key_Escape) {
            if (onEscape) {
                onEscape();
            }
            event->accept();
            return;
        }
        QLineEdit::keyPressEvent(event);
    }
};

// The triad's drags are smooth: the dragger rounds each move to whole increments, so they are made
// small (the typed value is the exact one). The dragger's defaults (1 mm, 22.5 degrees) come back
// when the triad is put away, for the other users of this dragger (the exploded view's).
constexpr double triadTranslationIncrement = 1e-4;  // mm
constexpr double triadRotationIncrement = 1e-5;     // radians
constexpr double defaultTranslationIncrement = 1.0;
constexpr double defaultRotationIncrement = std::numbers::pi / 8.0;

Base::Vector3d triadAxis(int index)
{
    return Base::Vector3d(index == 0 ? 1.0 : 0.0, index == 1 ? 1.0 : 0.0, index == 2 ? 1.0 : 0.0);
}

// The triad's child draggers and the handle each one is
const std::vector<std::pair<const char*, AssemblyGui::ViewProviderAssembly::TriadHandle>>& triadParts()
{
    using H = AssemblyGui::ViewProviderAssembly::TriadHandle;
    static const std::vector<std::pair<const char*, H>> parts {
        {"xTranslatorDragger", H::TranslateX},
        {"yTranslatorDragger", H::TranslateY},
        {"zTranslatorDragger", H::TranslateZ},
        {"xRotatorDragger", H::RotateX},
        {"yRotatorDragger", H::RotateY},
        {"zRotatorDragger", H::RotateZ},
        {"xyPlanarTranslatorDragger", H::Plane},
        {"yzPlanarTranslatorDragger", H::Plane},
        {"zxPlanarTranslatorDragger", H::Plane},
    };
    return parts;
}

// The dragger that handles a triad part's drags: the arrows and rings are containers (interaction
// kits, not draggers) holding it as their "dragger" part; the plane squares are draggers themselves
SoDragger* triadPartDragger(Gui::SoTransformDragger* triad, const char* name)
{
    SoNode* part = triad ? triad->getPart(name, false) : nullptr;
    if (auto* linear = dynamic_cast<Gui::SoLinearDraggerContainer*>(part)) {
        return linear->getDragger();
    }
    if (auto* rotation = dynamic_cast<Gui::SoRotationDraggerContainer*>(part)) {
        return rotation->getDragger();
    }
    return dynamic_cast<SoDragger*>(part);
}
}  // namespace

void printPlacement(Base::Placement plc, const char* name)
{
    Base::Vector3d pos = plc.getPosition();
    Base::Vector3d axis;
    double angle;
    Base::Rotation rot = plc.getRotation();
    rot.getRawValue(axis, angle);
    Base::Console().warning(
        "placement %s : position (%.1f, %.1f, %.1f) - axis (%.1f, %.1f, %.1f) angle %.1f\n",
        name,
        pos.x,
        pos.y,
        pos.z,
        axis.x,
        axis.y,
        axis.z,
        angle
    );
}

PROPERTY_SOURCE(AssemblyGui::ViewProviderAssembly, Gui::ViewProviderPart)

ViewProviderAssembly::ViewProviderAssembly()
    : SelectionObserver(false)
    , dragMode(DragMode::None)
    , canStartDragging(false)
    , partMoving(false)
    , enableMovement(true)
    , moveOnlyPreselected(false)
    , moveInCommand(true)
    , ctrlPressed(false)
    , forceSolveOnMoveForRigid(false)
    , lastClickTime(0)
    , jointVisibilitiesBackup({})
    , docsToMove({})
{
    m_preTransactionConn = App::GetApplication().signalBeforeOpenTransaction.connect(
        std::bind(&ViewProviderAssembly::slotAboutToOpenTransaction, this, std::placeholders::_1)
    );
}

ViewProviderAssembly::~ViewProviderAssembly()
{
    m_preTransactionConn.disconnect();
    disconnectEditSignals();

    updateTaskPanel(false);
};

QIcon ViewProviderAssembly::getIcon() const
{
    return Gui::BitmapFactory().pixmap("Geoassembly.svg");
}

void ViewProviderAssembly::setupContextMenu(QMenu* menu, QObject* receiver, const char* member)
{
    auto func = new Gui::ActionFunction(menu);

    QAction* act = menu->addAction(QObject::tr("Active object"));
    act->setCheckable(true);
    act->setChecked(isActivePart(ASSEMBLYKEY));
    func->trigger(act, [this]() { this->doubleClicked(); });

    ViewProviderDragger::setupContextMenu(menu, receiver, member);  // NOLINT
}

bool ViewProviderAssembly::doubleClicked()
{
    if (isInEditMode()) {
        autoCollapseOnDeactivation = true;
        getDocument()->setEditRestore(false);
        getDocument()->resetEdit();
    }
    else {
        // assure the Assembly workbench
        if (App::GetApplication()
                .GetUserParameter()
                .GetGroup("BaseApp")
                ->GetGroup("Preferences")
                ->GetGroup("Mod/Assembly")
                ->GetBool("SwitchToWB", true)) {
            Gui::Command::assureWorkbench("AssemblyWorkbench");
        }

        // Part is not 'Active' so we enter edit mode to make it so.
        getDocument()->setEdit(this);
    }

    Gui::Selection().clearSelection();
    return true;
}

bool ViewProviderAssembly::canDragObject(App::DocumentObject* obj) const
{
    // The user should not be able to drag the joint group out of the assembly
    return obj && !obj->is<Assembly::JointGroup>();
}

bool ViewProviderAssembly::canDragObjectToTarget(App::DocumentObject* obj, App::DocumentObject* target) const
{
    // If a solid is removed from the assembly, its joints need to be removed.
    bool prompted = false;
    auto* assemblyPart = getObject<AssemblyObject>();

    // If target is null then it's being dropped on a doc.
    if (target && assemblyPart->hasObject(target)) {
        // If the obj stays in assembly then its ok.
        return true;
    }

    // Combine the joints and groundedJoints vectors into one for simplicity.
    std::vector<App::DocumentObject*> allJoints = assemblyPart->getJoints();
    std::vector<App::DocumentObject*> groundedJoints = assemblyPart->getGroundedJoints();
    allJoints.insert(allJoints.end(), groundedJoints.begin(), groundedJoints.end());

    for (auto joint : allJoints) {
        // getLinkObjFromProp returns nullptr if the property doesn't exist.
        App::DocumentObject* part1 = getMovingPartFromRef(joint, "Reference1");
        App::DocumentObject* part2 = getMovingPartFromRef(joint, "Reference2");
        App::DocumentObject* obj1 = getObjFromJointRef(joint, "Reference1");
        App::DocumentObject* obj2 = getObjFromJointRef(joint, "Reference2");
        App::DocumentObject* obj3 = getObjFromProp(joint, "ObjectToGround");
        if (obj == obj1 || obj == obj2 || obj == part1 || obj == part2 || obj == obj3) {
            if (!prompted) {
                prompted = true;
                QMessageBox msgBox(Gui::getMainWindow());
                msgBox.setText(tr("The object is associated to one or more joints."));
                msgBox.setInformativeText(
                    tr("Do you want to move the object and delete associated joints?")
                );
                msgBox.setStandardButtons(QMessageBox::Yes | QMessageBox::No);
                msgBox.setDefaultButton(QMessageBox::No);
                int ret = msgBox.exec();

                if (ret == QMessageBox::No) {
                    return false;
                }
            }
            Gui::Command::doCommand(
                Gui::Command::Gui,
                "App.activeDocument().removeObject('%s')",
                joint->getNameInDocument()
            );
        }
    }
    return true;
}

void ViewProviderAssembly::updateData(const App::Property* prop)
{
    auto* obj = static_cast<Assembly::AssemblyObject*>(pcObject);
    if (prop == &obj->Group) {
        // Defer the icon update until the event loop is idle.
        // This ensures the assembly has had a chance to recompute its
        // connectivity state before we query it.

        // We can't capture the raw 'obj' pointer because it may be deleted
        // by the time the timer fires. Instead, we capture the names of the
        // document and the object, and look them up again.
        if (!obj->getDocument()) {
            return;  // Should not happen, but a good safeguard
        }
        const std::string docName = obj->getDocument()->getName();
        const std::string objName = obj->getNameInDocument();

        QTimer::singleShot(0, [docName, objName]() {
            // Re-acquire the document and the object safely.
            App::Document* doc = App::GetApplication().getDocument(docName.c_str());
            if (!doc) {
                return;  // Document was closed
            }

            auto* pcObj = doc->getObject(objName.c_str());
            auto* obj = static_cast<Assembly::AssemblyObject*>(pcObj);

            // Now we can safely check if the object still exists and is attached.
            if (!obj || !obj->isAttachedToDocument()) {
                return;
            }

            std::vector<App::DocumentObject*> joints = obj->getJoints();
            for (auto* joint : joints) {
                Gui::ViewProvider* jointVp = Gui::Application::Instance->getViewProvider(joint);
                if (jointVp) {
                    jointVp->signalChangeIcon();
                }
            }
        });
    }
    else {
        Gui::ViewProviderPart::updateData(prop);
    }
}

bool ViewProviderAssembly::setEdit(int mode)
{
    if (mode == ViewProvider::Default) {
        // Ask that this edit mode be restored. For example if it is quit to edit a sketch.
        getDocument()->setEditRestore(true);
        autoCollapseOnDeactivation = false;

        // Set the part as 'Activated' ie bold in the tree.
        Gui::Command::doCommand(
            Gui::Command::Gui,
            "appDoc = App.getDocument('%s')\n"
            "Gui.getDocument(appDoc).ActiveView.setActiveObject('%s', "
            "appDoc.getObject('%s'))",
            this->getObject()->getDocument()->getName(),
            ASSEMBLYKEY,
            this->getObject()->getNameInDocument()
        );

        setDragger();
        attachSelection();
        showOriginPointOnly(true);

        updateTaskPanel(true);

        // FreeCAD-CH (ops#651): an assembly enters edit again each time its tab is activated, and
        // a document may hold several. A connection left from an earlier edit would outlive this
        // view provider and call it after its document is closed ("Illegal storage access" at the
        // next workbench switch), so the edit's connections are always made afresh
        disconnectEditSignals();

        auto* assembly = getObject<AssemblyObject>();
        connectSolverUpdate = assembly->signalSolverUpdate.connect([this] {
            UpdateSolverInformation();
        });

        connectActivatedVP = getDocument()->signalActivatedViewProvider.connect(
            std::bind(
                &ViewProviderAssembly::slotActivatedVP,
                this,
                std::placeholders::_1,
                std::placeholders::_2
            )
        );

        // FreeCAD-CH (ops#640, round 6 fixes): one connection per edit (disconnectEditSignals()
        // above). A second setEdit (the typed tabs' switches, an edit restored after a sketch's)
        // overwrote the handle, and the lost connection called a deleted view provider at the
        // next workbench switch once the document was closed
        workbenchConnection = QObject::connect(
            Gui::getMainWindow(),
            &Gui::MainWindow::workbenchActivated,
            [this](const QString& name) { this->onWorkbenchActivated(name); }
        );

        // FreeCAD-CH (ops#640 round 7, gap A10): the "Solver messages" panel can only join a task
        // dialog, so it is added again each time one opens during the edit (a joint's, Insert's)
        if (auto* taskView = Gui::Control().taskPanel()) {
            taskViewConnection = QObject::connect(
                taskView,
                &Gui::TaskView::TaskView::taskUpdate,
                [this]() {
                    auto* workbench = Gui::WorkbenchManager::instance()->active();
                    if (isInEditMode() && workbench && workbench->name() == "AssemblyWorkbench") {
                        updateTaskPanel(true);
                    }
                }
            );
        }

        assembly->recomputeFeature(true);

        return true;
    }
    return ViewProviderPart::setEdit(mode);
}

void ViewProviderAssembly::unsetEdit(int mode)
{
    endTriadOriginPress();
    if (mode == ViewProvider::Default) {
        canStartDragging = false;
        partMoving = false;
        docsToMove.clear();

        unsetDragger();
        detachSelection();
        showOriginPointOnly(false);

        // Before the early return below: a document being closed has no active view (ops#651)
        disconnectEditSignals();

        // Check if the view is still active before trying to deactivate the assembly.
        auto activeView = getDocument()->getActiveView();
        if (!activeView) {
            return;
        }

        // Set the part as not 'Activated' ie not bold in the tree.
        if (isActivePart(ASSEMBLYKEY)) {
            Gui::Command::doCommand(
                Gui::Command::Gui,
                "appDoc = App.getDocument('%s')\n"
                "Gui.getDocument(appDoc).ActiveView.setActiveObject('%s', None)",
                this->getObject()->getDocument()->getName(),
                ASSEMBLYKEY
            );
        }

        updateTaskPanel(false);

        return;
    }
    ViewProviderPart::unsetEdit(mode);
}

Gui::ViewProviderCoordinateSystem* ViewProviderAssembly::originView() const
{
    auto* assembly = getObject<AssemblyObject>();
    App::DocumentObject* origin = assembly ? assembly->Origin.getValue() : nullptr;
    return origin ? dynamic_cast<Gui::ViewProviderCoordinateSystem*>(
                        Gui::Application::Instance->getViewProvider(origin)
                    )
                  : nullptr;
}

void ViewProviderAssembly::showOriginPointOnly(bool on)
{
    // FreeCAD-CH (ops#1404, GUI V1 (d)): under the Onshape keymap the Assembly tab draws the
    // assembly origin's point and nothing else of it, as Onshape's; V1's raise in memory, so
    // Visibility stays as saved (R3). A second setEdit (a tab switch) keeps the one raise
    if (on == originPointShown) {
        return;
    }
    if (on && !Gui::ForkKeymap::isOnshape()) {
        return;
    }
    originPointShown = on;
    auto* vp = originView();
    if (!vp) {
        return;
    }
    if (on) {
        vp->setTemporaryVisibility(Gui::DatumElement::Origin);
    }
    else {
        vp->resetTemporaryVisibility();
    }
}

void ViewProviderAssembly::disconnectEditSignals()
{
    QObject::disconnect(workbenchConnection);
    workbenchConnection = {};
    QObject::disconnect(taskViewConnection);
    taskViewConnection = {};
    connectSolverUpdate.disconnect();
    connectActivatedVP.disconnect();
}

void ViewProviderAssembly::slotActivatedVP(const Gui::ViewProviderDocumentObject* vp, const char* name)
{
    if (name && strcmp(name, ASSEMBLYKEY) == 0) {

        // If the new active VP is NOT this assembly (meaning we lost activation or it was cleared)
        if (vp != this && isInEditMode()) {
            autoCollapseOnDeactivation = true;
            getDocument()->setEditRestore(false);
            getDocument()->resetEdit();
        }
    }
}

void ViewProviderAssembly::setDragger()
{
    // Create the dragger coin object
    assert(!asmDragger);
    asmDragger = new Gui::SoTransformDragger();
    asmDragger->setAxisColors(
        Gui::ViewParams::instance()->getAxisXColor(),
        Gui::ViewParams::instance()->getAxisYColor(),
        Gui::ViewParams::instance()->getAxisZColor()
    );
    asmDragger->draggerSize.setValue(Gui::ViewParams::instance()->getDraggerScale());

    asmDraggerSwitch = new SoSwitch(SO_SWITCH_NONE);
    asmDraggerSwitch->addChild(asmDragger);

    pcRoot->insertChild(asmDraggerSwitch, 0);
    asmDraggerSwitch->ref();
    asmDragger->ref();
}

void ViewProviderAssembly::unsetDragger()
{
    pcRoot->removeChild(asmDraggerSwitch);
    if (asmDragger) {
        asmDragger->unref();
        asmDragger = nullptr;
    }
    if (asmDraggerSwitch) {
        asmDraggerSwitch->unref();
        asmDraggerSwitch = nullptr;
    }
}

void ViewProviderAssembly::setEditViewer(Gui::View3DInventorViewer* viewer, int ModNum)
{
    ViewProviderPart::setEditViewer(viewer, ModNum);

    if (asmDragger && viewer) {
        asmDragger->setUpAutoScale(viewer->getSoRenderManager()->getCamera());
    }
}

bool ViewProviderAssembly::isInEditMode() const
{
    return asmDragger != nullptr;
}

App::DocumentObject* ViewProviderAssembly::getActivePart() const
{
    auto activeView = getDocument()->getActiveView();
    if (!activeView) {
        return nullptr;
    }
    return activeView->getActiveObject<App::DocumentObject*>(ASSEMBLYKEY);
}

bool ViewProviderAssembly::keyPressed(bool pressed, int key)
{
    if (key == SoKeyboardEvent::LEFT_ALT || key == SoKeyboardEvent::RIGHT_ALT) {
        triadAltHeld = pressed;  // C10's Alt+click; the key stays the viewer's
        return false;
    }
    if (key == SoKeyboardEvent::ESCAPE) {
        if (isInEditMode()) {
            if (Gui::Control().activeDialog(nullptr)) {
                return true;
            }

            ParameterGrp::handle hPgr = App::GetApplication().GetParameterGroupByPath(
                "User parameter:BaseApp/Preferences/Mod/Assembly"
            );

            return !hPgr->GetBool("LeaveEditWithEscape", true);
        }
    }

    if (key == SoKeyboardEvent::LEFT_CONTROL || key == SoKeyboardEvent::RIGHT_CONTROL) {
        ctrlPressed = pressed;
    }
    return false;  // handle all other key events
}

bool ViewProviderAssembly::mouseMove(const SbVec2s& cursorPos, Gui::View3DInventorViewer* viewer)
{
    try {
        return tryMouseMove(cursorPos, viewer);
    }
    catch (const Base::Exception& e) {
        Base::Console().warning("%s\n", e.what());
        return false;
    }
}

bool ViewProviderAssembly::tryMouseMove(const SbVec2s& cursorPos, Gui::View3DInventorViewer* viewer)
{
    if (!isInEditMode()) {
        return false;
    }

    // Initialize or cancel the dragging of parts
    if (canStartDragging) {
        canStartDragging = false;

        // FreeCAD-CH (ops#640, C8): remember the triad, which getSelectedObjectsWithinAssembly()
        // takes the moving parts from
        triadShownBeforeMove = getDraggerVisibility();
        triadAnchor = nullptr;
        if (triadShownBeforeMove && !docsToMove.empty()) {
            triadAnchor = docsToMove[0].obj;
            if (auto* pPlc = triadAnchor->getPlacementProperty()) {
                triadAnchorPlc = pPlc->getValue();
            }
        }

        if (enableMovement && getSelectedObjectsWithinAssembly()) {
            initMove(cursorPos, viewer);
        }

        if (triadShownBeforeMove) {
            if (partMoving) {
                endMoveDragger();  // back at endMove(), moved with the part
            }
            else {
                restoreTriadAfterMove();
            }
        }
    }

    // Do the dragging of parts
    if (partMoving) {
        Base::Vector3d newPos, newPosRot;
        if (dragMode == DragMode::RotationOnPlane) {
            SbVec3f vec = viewer->getPointOnXYPlaneOfPlacement(cursorPos, jcsGlobalPlc);
            newPosRot = Base::Vector3d(vec[0], vec[1], vec[2]);
        }
        else if (dragMode == DragMode::TranslationOnAxis) {
            Base::Vector3d zAxis = jcsGlobalPlc.getRotation().multVec(Base::Vector3d(0., 0., 1.));
            Base::Vector3d pos = jcsGlobalPlc.getPosition();
            SbVec3f axisCenter(pos.x, pos.y, pos.z);
            SbVec3f axis(zAxis.x, zAxis.y, zAxis.z);
            SbVec3f vec = viewer->getPointOnLine(cursorPos, axisCenter, axis);
            newPos = Base::Vector3d(vec[0], vec[1], vec[2]);
        }
        else if (dragMode == DragMode::TranslationOnAxisAndRotationOnePlane) {
            SbVec3f vec = viewer->getPointOnXYPlaneOfPlacement(cursorPos, jcsGlobalPlc);
            newPosRot = Base::Vector3d(vec[0], vec[1], vec[2]);

            Base::Vector3d zAxis = jcsGlobalPlc.getRotation().multVec(Base::Vector3d(0., 0., 1.));
            Base::Vector3d pos = jcsGlobalPlc.getPosition();
            SbVec3f axisCenter(pos.x, pos.y, pos.z);
            SbVec3f axis(zAxis.x, zAxis.y, zAxis.z);
            vec = viewer->getPointOnLine(cursorPos, axisCenter, axis);
            newPos = Base::Vector3d(vec[0], vec[1], vec[2]);
        }
        else if (dragMode == DragMode::TranslationOnPlane) {
            SbVec3f vec = viewer->getPointOnXYPlaneOfPlacement(cursorPos, jcsGlobalPlc);
            newPos = Base::Vector3d(vec[0], vec[1], vec[2]);
        }
        else {
            SbVec3f vec = viewer->getPointOnFocalPlane(cursorPos);
            newPos = Base::Vector3d(vec[0], vec[1], vec[2]);
        }

        for (auto& objToMove : docsToMove) {
            App::DocumentObject* obj = objToMove.obj;
            auto* propPlacement = obj->getPlacementProperty();
            if (propPlacement) {
                Base::Placement plc = objToMove.plc;

                if (dragMode == DragMode::RotationOnPlane) {
                    Base::Vector3d center = jcsGlobalPlc.getPosition();
                    Base::Vector3d norm = jcsGlobalPlc.getRotation().multVec(
                        Base::Vector3d(0., 0., -1.)
                    );
                    double angle
                        = (newPosRot - center).GetAngleOriented(initialPositionRot - center, norm);
                    Base::Rotation zRotation = Base::Rotation(Base::Vector3d(0., 0., 1.), angle);
                    Base::Placement rotatedGlovalJcsPlc = jcsGlobalPlc
                        * Base::Placement(Base::Vector3d(), zRotation);
                    Base::Placement jcsPlcRelativeToPart = plc.inverse() * jcsGlobalPlc;
                    plc = rotatedGlovalJcsPlc * jcsPlcRelativeToPart.inverse();
                }
                else if (dragMode == DragMode::Ball) {
                    Base::Vector3d center = jcsGlobalPlc.getPosition();
                    // Vectors from joint center to initial click and current drag position
                    Base::Vector3d u = initialPosition - center;
                    Base::Vector3d v = newPos - center;

                    // Ensure vectors are valid to prevent singularities
                    if (u.Length() > Precision::Confusion() && v.Length() > Precision::Confusion()) {
                        // Calculate rotation that moves vector u to v
                        Base::Rotation rot;
                        rot.setValue(u, v);

                        // Apply this rotation to the global joint placement (around the joint center)
                        Base::Placement rotatedGlobalJcsPlc = jcsGlobalPlc;
                        rotatedGlobalJcsPlc.setRotation(rot * jcsGlobalPlc.getRotation());

                        // Calculate the initial offset of the part relative to the joint
                        // and apply the new global joint placement to find the new part placement.
                        Base::Placement jcsPlcRelativeToPart = plc.inverse() * jcsGlobalPlc;
                        plc = rotatedGlobalJcsPlc * jcsPlcRelativeToPart.inverse();
                    }
                }
                else if (dragMode == DragMode::TranslationOnAxis) {
                    Base::Vector3d pos = plc.getPosition() + (newPos - initialPosition);
                    plc.setPosition(pos);
                }
                else if (dragMode == DragMode::TranslationOnAxisAndRotationOnePlane) {
                    Base::Vector3d pos = plc.getPosition() + (newPos - initialPosition);
                    plc.setPosition(pos);

                    Base::Placement newJcsGlobalPlc = jcsGlobalPlc;
                    newJcsGlobalPlc.setPosition(
                        jcsGlobalPlc.getPosition() + (newPos - initialPosition)
                    );

                    Base::Vector3d center = newJcsGlobalPlc.getPosition();
                    Base::Vector3d norm = newJcsGlobalPlc.getRotation().multVec(
                        Base::Vector3d(0., 0., -1.)
                    );

                    Base::Vector3d projInitialPositionRot
                        = initialPositionRot.ProjectToPlane(newJcsGlobalPlc.getPosition(), norm);
                    boost::ignore_unused(projInitialPositionRot);
                    double angle
                        = (newPosRot - center).GetAngleOriented(initialPositionRot - center, norm);
                    Base::Rotation zRotation = Base::Rotation(Base::Vector3d(0., 0., 1.), angle);
                    Base::Placement rotatedGlovalJcsPlc = newJcsGlobalPlc
                        * Base::Placement(Base::Vector3d(), zRotation);
                    Base::Placement jcsPlcRelativeToPart = plc.inverse() * newJcsGlobalPlc;
                    plc = rotatedGlovalJcsPlc * jcsPlcRelativeToPart.inverse();
                }
                else if (dragMode == DragMode::TranslationOnPlane) {
                    Base::Vector3d pos = plc.getPosition() + (newPos - initialPosition);
                    plc.setPosition(pos);
                }
                else {  // DragMode::Translation
                    Base::Vector3d delta = newPos - prevPosition;

                    Base::Vector3d pos = propPlacement->getValue().getPosition() + delta;
                    plc.setPosition(pos);
                }
                propPlacement->setValue(plc);
            }
        }

        prevPosition = newPos;

        auto* assemblyPart = getObject<AssemblyObject>();
        ParameterGrp::handle hGrp = App::GetApplication().GetParameterGroupByPath(
            "User parameter:BaseApp/Preferences/Mod/Assembly"
        );
        bool solveOnMove = hGrp->GetBool("SolveOnMove", true);
        // HACK: Re-solve assembly to update rigid groups while dragging.
        if (solveOnMove && (dragMode != DragMode::TranslationNoSolve || forceSolveOnMoveForRigid)) {
            if (forceSolveOnMoveForRigid) {
                assemblyPart->solve();
            }
            else {
                assemblyPart->doDragStep();
            }
        }
        else {
            assemblyPart->redrawJointPlacements(assemblyPart->getJoints());
        }
    }
    return false;
}

bool ViewProviderAssembly::mouseButtonPressed(
    int Button,
    bool pressed,
    const SbVec2s& cursorPos,
    const Gui::View3DInventorViewer* viewer
)
{
    if (!isInEditMode()) {
        return false;
    }

    // Left Mouse button ****************************************************
    if (Button == 1) {
        // FreeCAD-CH (ops#640, C10): Alt (Option) + click on a point of any part, while the triad
        // shows, moves the triad alone there (snapped to an edge's end as the Transform dialog's
        // pick does); the selection stays, and a ring then turns the parts about that point
        if (!pressed && triadOriginPress) {
            endTriadOriginPress();
            return true;
        }
        const bool alt = triadAltHeld
            || QApplication::keyboardModifiers().testFlag(Qt::AltModifier);
        if (pressed && alt && getDraggerVisibility() && !pressIsOnTriad(cursorPos, viewer)) {
            const auto& pre = Gui::Selection().getPreselection();
            auto* root = pre.Object.getObject();
            if (root && pre.pSubName && *pre.pSubName) {
                Base::Vector3d cursor(pre.x, pre.y, pre.z);
                moveTriadOriginTo(triadOriginPick(root, pre.pSubName, cursor));
                triadOriginPress = true;
                // the selection root would add the clicked element on the release, before this
                // view provider sees it: no selection until that release
                auto* view = const_cast<Gui::View3DInventorViewer*>(viewer);
                if (view && view->isSelectionEnabled()) {
                    view->setSelectionEnabled(false);
                    triadOriginViewer = view;
                }
                return true;
            }
        }
        // FreeCAD-CH (ops#640, C8): the triad shows whenever a free instance is selected, so a press
        // beside the triad still drags the part; a press on the triad is the dragger's.
        if (pressed && (!getDraggerVisibility() || !pressIsOnTriad(cursorPos, viewer))) {
            // Check for double-click
            auto now = std::chrono::steady_clock::now();
            long nowMillis
                = std::chrono::duration_cast<std::chrono::milliseconds>(now.time_since_epoch()).count();
            if (nowMillis - lastClickTime < 500) {
                auto* joint = getSelectedJoint();
                if (joint) {
                    // Double-click detected
                    // We start by clearing selection such that the second click selects the joint
                    // and not the assembly.
                    Gui::Selection().clearSelection();
                    // singleShot timer to make sure this happens after the release of the click.
                    // Else the release will trigger a removeSelection of what
                    // doubleClickedIn3dView adds to the selection.
                    QTimer::singleShot(50, [this]() { doubleClickedIn3dView(); });
                    return true;
                }
            }
            // First click detected
            lastClickTime = nowMillis;

            canStartDragging = true;
        }
        else {  // Button 1 released
            // release event is not received when user click on a part for selection.
            // So we use SelectionObserver to know if something got selected.

            canStartDragging = false;
            if (partMoving) {
                endMove();
                return true;
            }
        }
    }
    return false;
}

void ViewProviderAssembly::doubleClickedIn3dView()
{
    // Double clicking on a joint should start editing it.
    auto* joint = getSelectedJoint();

    if (joint) {
        std::string obj_name = joint->getNameInDocument();
        std::string doc_name = joint->getDocument()->getName();

        std::string cmd = "import JointObject\n"
                          "obj = App.getDocument('"
            + doc_name + "').getObject('" + obj_name
            + "')\n"
              "Gui.Control.showDialog(JointObject.TaskAssemblyCreateJoint(0, obj))";

        Gui::Command::runCommand(Gui::Command::App, cmd.c_str());
    }
}

bool ViewProviderAssembly::canDragObjectIn3d(App::DocumentObject* obj) const
{
    if (!obj) {
        return false;
    }

    if (auto* asmLink = dynamic_cast<Assembly::AssemblyLink*>(obj)) {
        if (!asmLink->isRigid()) {
            return false;
        }
    }

    auto* assemblyPart = getObject<AssemblyObject>();

    // Check if the selected object is a child of the assembly
    if (!assemblyPart->hasObject(obj, true)) {
        // hasObject does not detect LinkElements (see
        // https://github.com/FreeCAD/FreeCAD/issues/16113) the following block can be removed if
        // the issue is fixed :
        auto* linkEl = dynamic_cast<App::LinkElement*>(obj);
        if (linkEl) {
            auto* linkGroup = linkEl->getLinkGroup();
            if (assemblyPart->hasObject(linkGroup, true)) {
                return true;
            }
        }
        return false;
    }

    auto* propPlacement = obj->getPlacementProperty();
    if (!propPlacement) {
        return false;
    }

    // We have to exclude Grounded joints as they happen to have a Placement prop
    auto* propLink = dynamic_cast<App::PropertyLink*>(obj->getPropertyByName("ObjectToGround"));
    if (propLink) {
        return false;
    }

    // We have to exclude grounded objects as they should not move.
    if (assemblyPart->isPartGrounded(obj)) {
        return false;
    }
    return true;
}

App::DocumentObject* ViewProviderAssembly::getSelectedJoint()
{
    auto sel = Gui::Selection().getSelectionEx("", App::DocumentObject::getClassTypeId());

    if (sel.size() == 1) {  // Handle double click only if only one obj selected.
        App::DocumentObject* obj = sel[0].getObject();
        if (obj) {
            auto* prop = dynamic_cast<App::PropertyBool*>(obj->getPropertyByName("EnableLengthMin"));
            if (prop) {
                return obj;
            }
        }
    }
    return nullptr;
}

bool ViewProviderAssembly::getSelectedObjectsWithinAssembly(bool addPreselection, bool onlySolids)
{
    // check the current selection, and check if any of the selected objects are within this
    // App::Part
    //  If any, put them into the vector docsToMove and return true.
    //  Get the document
    docsToMove.clear();

    // Get the assembly object for this ViewProvider
    auto* assemblyPart = getObject<AssemblyObject>();

    if (!assemblyPart) {
        return false;
    }

    if (!moveOnlyPreselected) {
        for (auto& selObj : Gui::Selection().getSelectionEx(
                 "",
                 App::DocumentObject::getClassTypeId(),
                 Gui::ResolveMode::NoResolve
             )) {
            // getSubNames() returns ["Body001.Pad.Face14", "Body002.Pad.Face7"]
            //  if you have several objects within the same assembly selected.

            std::vector<std::string> objsSubNames = selObj.getSubNames();
            for (auto& subNamesStr : objsSubNames) {
                std::vector<std::string> subNames = Base::Tools::splitSubName(subNamesStr);
                if (subNames.empty()) {
                    continue;
                }
                // FreeCAD-CH (ops#640, C8): a face, edge or vertex picked on a free instance shows
                // the triad too (Onshape: clicking an instance shows it, GC-T1)

                App::DocumentObject* selRoot = selObj.getObject();
                App::DocumentObject* obj = getObjFromRef(selRoot, subNamesStr);
                if (!obj) {
                    // In case of sub-assembly, the jointgroup would trigger the dragger.
                    continue;
                }

                collectMovableObjects(selRoot, subNamesStr, obj, onlySolids);
            }
        }
    }

    // This function is called before the selection is updated. So if a user click and drag a part
    // it is not selected at that point. So we need to get the preselection too.
    if (addPreselection && Gui::Selection().hasPreselection()) {

        App::DocumentObject* selRoot = Gui::Selection().getPreselection().Object.getObject();
        std::string sub = Gui::Selection().getPreselection().pSubName;

        App::DocumentObject* obj = getMovingPartFromSel(assemblyPart, selRoot, sub);
        if (canDragObjectIn3d(obj)) {

            bool alreadyIn = false;
            for (auto& movingObj : docsToMove) {
                App::DocumentObject* obji = movingObj.obj;
                if (obji == obj) {
                    alreadyIn = true;
                    break;
                }
            }

            if (!alreadyIn) {
                auto* pPlc = obj->getPlacementProperty();
                if (!ctrlPressed && !moveOnlyPreselected) {
                    docsToMove.clear();
                }

                docsToMove.emplace_back(obj, pPlc->getValue(), selRoot, sub);
            }
        }
    }

    if (onlySolids) {
        // FreeCAD-CH (ops#683, C4): the triad moves what the mouse drag moves (findDragMode): an
        // ungrounded part brings the parts joined to it, a rigid group's members included (GB11)
        addPartsJoinedToMoving();
    }

    return !docsToMove.empty();
}

void ViewProviderAssembly::addPartsJoinedToMoving()
{
    auto* assemblyPart = getObject<AssemblyObject>();
    if (!assemblyPart) {
        return;
    }
    auto has = [this](App::DocumentObject* obj) {
        return std::ranges::any_of(docsToMove, [obj](const MovingObject& m) { return m.obj == obj; });
    };
    // A rigid group is no joint: the mouse drag's solve moves its other members after the moved one
    // (AssemblyObject::syncActiveRigidGroupPlacements); the triad, which doesn't solve, takes them here
    const auto rigidGroups = assemblyPart->getRigidGroups();
    for (size_t i = 0; i < docsToMove.size(); ++i) {
        App::DocumentObject* member = docsToMove[i].obj;
        const std::string name = member->getNameInDocument();
        const std::string& sub = docsToMove[i].sub;
        // the picked member's path in the selection, for its partners' ("A.Face6" -> "B.")
        size_t at = sub.rfind("." + name + ".");
        std::string prefix = at == std::string::npos ? std::string() : sub.substr(0, at + 1);
        App::DocumentObject* selRoot = docsToMove[i].rootObj;
        for (auto* group : rigidGroups) {
            auto* prop = dynamic_cast<App::PropertyLinkList*>(
                group ? group->getPropertyByName("ObjectsToRigidGroup") : nullptr
            );
            const auto members = prop ? prop->getValues() : std::vector<App::DocumentObject*>();
            if (std::ranges::find(members, member) == members.end()) {
                continue;
            }
            for (auto* other : members) {
                auto* pPlc = other ? other->getPlacementProperty() : nullptr;
                if (!pPlc || has(other)) {
                    continue;
                }
                docsToMove.emplace_back(
                    other,
                    pPlc->getValue(),
                    selRoot,
                    prefix + other->getNameInDocument() + "."
                );
            }
        }
    }

    const size_t picked = docsToMove.size();
    for (size_t i = 0; i < picked; ++i) {
        for (auto& partRef : assemblyPart->getDownstreamParts(docsToMove[i].obj, nullptr)) {
            if (!partRef.obj || !partRef.ref || has(partRef.obj)) {
                continue;
            }
            auto* pPlc = partRef.obj->getPlacementProperty();
            App::DocumentObject* selRoot = partRef.ref->getValue();
            std::vector<std::string> subs = partRef.ref->getSubValues();
            if (!pPlc || !selRoot || subs.empty()) {
                continue;
            }
            docsToMove.emplace_back(partRef.obj, pPlc->getValue(), selRoot, subs[0]);
        }
    }
}

void ViewProviderAssembly::collectMovableObjects(
    App::DocumentObject* selRoot,
    const std::string& subNamePrefix,
    App::DocumentObject* currentObject,
    bool onlySolids
)
{
    // Get the AssemblyObject for context
    auto* assemblyPart = getObject<AssemblyObject>();

    // Handling of special case: flexible AssemblyLink
    auto* asmLink = dynamic_cast<Assembly::AssemblyLink*>(currentObject);
    if (asmLink && !asmLink->isRigid()) {
        std::vector<App::DocumentObject*> children = asmLink->Group.getValues();
        for (auto* child : children) {
            // Recurse on children, appending the child's name to the subName prefix
            std::string newSubNamePrefix = subNamePrefix + child->getNameInDocument() + ".";
            if (child->isDerivedFrom<App::Link>() && child->isLinkGroup()) {
                auto* link = static_cast<App::Link*>(child);
                std::vector<App::DocumentObject*> elts = link->ElementList.getValues();
                for (auto* elt : elts) {
                    std::string eltSubNamePrefix = newSubNamePrefix + elt->getNameInDocument() + ".";
                    collectMovableObjects(selRoot, eltSubNamePrefix, elt, onlySolids);
                }
            }
            else {
                collectMovableObjects(selRoot, newSubNamePrefix, child, onlySolids);
            }
        }
        return;
    }

    // Base case: This is not a flexible link, process it as a potential movable part.
    if (onlySolids
        && !(
            currentObject->isDerivedFrom<App::Part>() || currentObject->isDerivedFrom<Part::Feature>()
            || currentObject->isDerivedFrom<App::Link>()
            || currentObject->isDerivedFrom<App::LinkElement>()
        )) {
        return;
    }

    App::DocumentObject* part = getMovingPartFromSel(assemblyPart, selRoot, subNamePrefix);

    if (onlySolids && assemblyPart->isPartConnected(part)) {
        return;  // No dragger for connected parts.
    }

    if (canDragObjectIn3d(part)) {
        auto* pPlc = part->getPlacementProperty();
        if (pPlc) {
            docsToMove.emplace_back(part, pPlc->getValue(), selRoot, subNamePrefix);
        }
    }
}

ViewProviderAssembly::DragMode ViewProviderAssembly::findDragMode()
{
    auto addPartsToMove = [&](const std::vector<Assembly::ObjRef>& refs) {
        for (auto& partRef : refs) {
            auto obj = partRef.obj;
            auto ref = partRef.ref;
            if (!obj || !ref) {
                continue;
            }

            auto* pPlc = obj->getPlacementProperty();
            if (!pPlc) {
                continue;
            }

            App::DocumentObject* selRoot = ref->getValue();
            if (!selRoot) {
                continue;
            }
            std::vector<std::string> subs = ref->getSubValues();
            if (subs.empty()) {
                continue;
            }

            docsToMove.emplace_back(obj, pPlc->getValue(), selRoot, subs[0]);
        }
    };

    if (docsToMove.size() == 1) {
        auto* assemblyPart = getObject<AssemblyObject>();
        std::string pName;
        movingJoint = assemblyPart->getJointOfPartConnectingToGround(docsToMove[0].obj, pName);

        if (!movingJoint) {
            // In this case the user is moving an object that is not grounded
            // Then we want to also move other parts that may be connected to it.
            // In particular for case of flexible subassemblies or it looks really weird
            std::vector<Assembly::ObjRef> connectedParts
                = assemblyPart->getDownstreamParts(docsToMove[0].obj, movingJoint);

            addPartsToMove(connectedParts);
            return DragMode::TranslationNoSolve;
        }

        JointType jointType = getJointType(movingJoint);
        if (jointType == JointType::Fixed) {
            // If fixed joint we need to find the upstream joint to find move mode.
            // For example : Gnd -(revolute)- A -(fixed)- B : if user try to move B, then we should
            // actually move A
            movingJoint = nullptr;  // reinitialize because getUpstreamMovingPart will call
            // getJointOfPartConnectingToGround again which will find the same joint.
            auto* upPart = assemblyPart->getUpstreamMovingPart(docsToMove[0].obj, movingJoint, pName);
            if (!movingJoint) {
                return DragMode::Translation;
            }
            docsToMove.clear();
            if (!upPart) {
                return DragMode::None;
            }

            auto* pPlc = upPart->getPlacementProperty();
            if (pPlc) {
                auto* ref = dynamic_cast<App::PropertyXLinkSub*>(
                    movingJoint->getPropertyByName(pName.c_str())
                );

                App::DocumentObject* selRoot = ref->getValue();
                if (!selRoot) {
                    return DragMode::None;
                }
                std::vector<std::string> subs = ref->getSubValues();
                if (subs.empty()) {
                    return DragMode::None;
                }

                docsToMove.emplace_back(upPart, pPlc->getValue(), selRoot, subs[0]);
            }

            jointType = getJointType(movingJoint);
        }

        const char* plcPropName = (pName == "Reference1") ? "Placement1" : "Placement2";

        // jcsPlc is relative to the Object
        jcsPlc = App::GeoFeature::getPlacementFromProp(movingJoint, plcPropName);

        // Make jcsGlobalPlc relative to the origin of the doc
        auto* ref = dynamic_cast<App::PropertyXLinkSub*>(movingJoint->getPropertyByName(pName.c_str()));
        if (!ref) {
            return DragMode::Translation;
        }
        Base::Placement asmPlc = App::GeoFeature::getGlobalPlacement(getObject<AssemblyObject>());
        Base::Placement global_plc = asmPlc * App::GeoFeature::getGlobalPlacement(nullptr, ref);
        jcsGlobalPlc = global_plc * jcsPlc;

        // Add downstream parts so that they move together
        std::vector<Assembly::ObjRef> downstreamParts
            = assemblyPart->getDownstreamParts(docsToMove[0].obj, movingJoint);
        addPartsToMove(downstreamParts);

        if (jointType == JointType::Revolute) {
            return DragMode::RotationOnPlane;
        }
        else if (jointType == JointType::Slider) {
            return DragMode::TranslationOnAxis;
        }
        else if (jointType == JointType::Cylindrical) {
            return DragMode::TranslationOnAxisAndRotationOnePlane;
        }
        else if (jointType == JointType::Ball) {
            return DragMode::Ball;
        }
        else if (jointType == JointType::Distance) {
            //  depends on the type of distance. For example plane-plane:
            DistanceType distanceType = getDistanceType(movingJoint);
            if (distanceType == DistanceType::PlanePlane || distanceType == DistanceType::Other) {
                return DragMode::TranslationOnPlane;
            }
        }
    }
    return DragMode::Translation;
}

void ViewProviderAssembly::initMove(const SbVec2s& cursorPos, Gui::View3DInventorViewer* viewer)
{
    try {
        tryInitMove(cursorPos, viewer);
    }
    catch (const Base::Exception& e) {
        Base::Console().warning("%s\n", e.what());
    }
}

void ViewProviderAssembly::tryInitMove(const SbVec2s& cursorPos, Gui::View3DInventorViewer* viewer)
{
    dragMode = findDragMode();
    if (dragMode == DragMode::None) {
        return;
    }

    auto* assemblyPart = getObject<AssemblyObject>();
    // When the user drag parts, we switch off all joints visibility and only show the movingjoint
    jointVisibilitiesBackup.clear();
    auto joints = assemblyPart->getJoints();
    for (auto* joint : joints) {
        if (!joint) {
            continue;
        }
        bool visible = joint->Visibility.getValue();
        jointVisibilitiesBackup.push_back({joint, visible});
        if (movingJoint == joint) {
            if (!visible) {
                joint->Visibility.setValue(true);
            }
        }
        else if (visible) {
            joint->Visibility.setValue(false);
        }
        joint->purgeTouched();
    }

    SbVec3f vec;
    if (dragMode == DragMode::RotationOnPlane) {
        vec = viewer->getPointOnXYPlaneOfPlacement(cursorPos, jcsGlobalPlc);
        initialPositionRot = Base::Vector3d(vec[0], vec[1], vec[2]);
    }
    else if (dragMode == DragMode::TranslationOnAxis) {
        Base::Vector3d zAxis = jcsGlobalPlc.getRotation().multVec(Base::Vector3d(0., 0., 1.));
        Base::Vector3d pos = jcsGlobalPlc.getPosition();
        SbVec3f axisCenter(pos.x, pos.y, pos.z);
        SbVec3f axis(zAxis.x, zAxis.y, zAxis.z);
        vec = viewer->getPointOnLine(cursorPos, axisCenter, axis);
        initialPosition = Base::Vector3d(vec[0], vec[1], vec[2]);
    }
    else if (dragMode == DragMode::TranslationOnAxisAndRotationOnePlane) {
        vec = viewer->getPointOnXYPlaneOfPlacement(cursorPos, jcsGlobalPlc);
        initialPositionRot = Base::Vector3d(vec[0], vec[1], vec[2]);

        Base::Vector3d zAxis = jcsGlobalPlc.getRotation().multVec(Base::Vector3d(0., 0., 1.));
        Base::Vector3d pos = jcsGlobalPlc.getPosition();
        SbVec3f axisCenter(pos.x, pos.y, pos.z);
        SbVec3f axis(zAxis.x, zAxis.y, zAxis.z);
        vec = viewer->getPointOnLine(cursorPos, axisCenter, axis);
        initialPosition = Base::Vector3d(vec[0], vec[1], vec[2]);
    }
    else if (dragMode == DragMode::TranslationOnPlane) {
        vec = viewer->getPointOnXYPlaneOfPlacement(cursorPos, jcsGlobalPlc);
        initialPosition = Base::Vector3d(vec[0], vec[1], vec[2]);
    }
    else {
        vec = viewer->getPointOnFocalPlane(cursorPos);
        initialPosition = Base::Vector3d(vec[0], vec[1], vec[2]);
        prevPosition = initialPosition;
    }

    if (moveInCommand) {
        getDocument()->openCommand(tr("Move part").toStdString().c_str());
    }
    partMoving = true;

    // prevent selection while moving
    viewer->setSelectionEnabled(false);

    ParameterGrp::handle hGrp = App::GetApplication().GetParameterGroupByPath(
        "User parameter:BaseApp/Preferences/Mod/Assembly"
    );
    bool solveOnMove = hGrp->GetBool("SolveOnMove", true);
    std::vector<App::DocumentObject*> dragParts;
    for (auto& movingObj : docsToMove) {
        dragParts.push_back(movingObj.obj);
    }
    forceSolveOnMoveForRigid = assemblyPart->requiresRigidSolveForMove(dragParts);

    if (solveOnMove && (dragMode != DragMode::TranslationNoSolve || forceSolveOnMoveForRigid)) {
        objectMasses.clear();
        for (auto& movingObj : docsToMove) {
            objectMasses.push_back({movingObj.obj, 10.0});
        }

        assemblyPart->setObjMasses(objectMasses);
        assemblyPart->preDrag(dragParts);
    }
    else {
        assemblyPart->redrawJointPlacements(assemblyPart->getJoints());
    }
}

void ViewProviderAssembly::endMove()
{
    docsToMove.clear();
    partMoving = false;
    canStartDragging = false;
    forceSolveOnMoveForRigid = false;

    auto* assemblyPart = getObject<AssemblyObject>();
    auto joints = assemblyPart->getJoints();
    for (auto pair : jointVisibilitiesBackup) {
        bool visible = pair.first->Visibility.getValue();
        if (visible != pair.second) {
            pair.first->Visibility.setValue(pair.second);
            pair.first->purgeTouched();
        }
    }

    movingJoint = nullptr;

    // enable selection after the move
    auto* view = dynamic_cast<Gui::View3DInventor*>(getDocument()->getActiveView());
    if (view) {
        view->getViewer()->setSelectionEnabled(true);
    }

    ParameterGrp::handle hGrp = App::GetApplication().GetParameterGroupByPath(
        "User parameter:BaseApp/Preferences/Mod/Assembly"
    );
    bool solveOnMove = hGrp->GetBool("SolveOnMove", true);
    if (solveOnMove) {
        assemblyPart->postDrag();
        assemblyPart->setObjMasses({});
    }

    if (moveInCommand) {
        getDocument()->commitCommand();
    }

    if (triadShownBeforeMove) {
        restoreTriadAfterMove();
    }
}

void ViewProviderAssembly::restoreTriadAfterMove()
{
    // FreeCAD-CH (ops#640, C8): the triad comes back where it was, moved as its first part moved
    triadShownBeforeMove = false;
    Base::Placement at = triadShownAt(triadPlc);
    if (triadAnchor) {
        if (auto* pPlc = triadAnchor->getPlacementProperty()) {
            Base::Placement delta = pPlc->getValue() * triadAnchorPlc.inverse();
            Base::Placement asmPlc
                = App::GeoFeature::getGlobalPlacement(getObject<AssemblyObject>());
            delta = asmPlc * delta * asmPlc.inverse();
            Base::Vector3d moved;
            delta.multVec(at.getPosition(), moved);
            at.setPosition(moved);
        }
    }
    triadAnchor = nullptr;
    if (enableMovement && getSelectedObjectsWithinAssembly(false, true)) {
        if (getDraggerVisibility()) {
            endMoveDragger();
        }
        showTriadAt(at);
    }
}

void ViewProviderAssembly::initMoveDragger(const Base::Vector3d* pickedPoint)
{
    // FreeCAD-CH (ops#640, C8): Onshape's triad sits at the clicked point, aligned with the
    // assembly's axes (GC-T1); an instance added to the selection shares the triad where it is
    // (GC-T8). Without a picked point (a pick in the tree) it sits at the bounding box's centre.
    Base::Placement at;
    if (getDraggerVisibility()) {
        at = triadShownAt(triadPlc);
    }
    else {
        Base::Placement asmPlc = App::GeoFeature::getGlobalPlacement(getObject<AssemblyObject>());
        at = Base::Placement(
            pickedPoint ? *pickedPoint : getCenterOfBoundingBox(docsToMove),
            asmPlc.getRotation()
        );
    }
    showTriadAt(at);
}

Base::Placement ViewProviderAssembly::triadShownAt(const Base::Placement& plc) const
{
    // The parts' move keeps the triad's origin where it puts it; the axes are the assembly's
    Base::Placement asmPlc = App::GeoFeature::getGlobalPlacement(getObject<AssemblyObject>());
    return {plc.getPosition(), asmPlc.getRotation()};
}

void ViewProviderAssembly::showTriadAt(const Base::Placement& plc)
{
    closeTriadBox();
    triadDragging = false;
    triadHandle = TriadHandle::None;
    setDraggerVisibility(true);

    // The moving objects' plc were read when docsToMove was filled: the triad's start
    triadPlc = plc;
    triadShownPlc = plc;
    draggerInitPlc = plc;
    setDraggerPlacement(plc);

    asmDragger->translationIncrement.setValue(triadTranslationIncrement);
    asmDragger->rotationIncrement.setValue(triadRotationIncrement);

    // Registered once, whatever showed the triad before. Start and finish on each handle's own
    // dragger, which tells the handle; the motion on the triad's, as before.
    setTriadCallbacks(false);
    setTriadCallbacks(true);
}

void ViewProviderAssembly::endTriadOriginPress()
{
    triadOriginPress = false;
    if (triadOriginViewer) {
        triadOriginViewer->setSelectionEnabled(true);
    }
    triadOriginViewer = nullptr;
}

void ViewProviderAssembly::endMoveDragger()
{
    endTriadOriginPress();
    closeTriadBox();
    if (triadDragging) {
        // the selection changed in the middle of a drag: keep what was moved
        triadDragging = false;
        if (moveInCommand) {
            getDocument()->commitCommand();
        }
    }
    if (getDraggerVisibility()) {
        setTriadCallbacks(false);
        asmDragger->translationIncrement.setValue(defaultTranslationIncrement);
        asmDragger->rotationIncrement.setValue(defaultRotationIncrement);
        setDraggerVisibility(false);
    }
}

void ViewProviderAssembly::draggerMotionCallback(void* data, SoDragger* d)
{
    boost::ignore_unused(d);
    auto sudoThis = static_cast<ViewProviderAssembly*>(data);

    if (!sudoThis->triadDragging) {
        // a motion without a start (should not happen): measure from here
        sudoThis->triadDragStartPlc = sudoThis->triadPlc;
        sudoThis->triadDragStartShown = sudoThis->triadShownPlc;
        sudoThis->triadDragStartFields = sudoThis->getDraggerPlacement();
    }

    // The dragger's fields are single precision: take their change since the drag started and
    // apply it to the exact placement the drag started from.
    Base::Placement delta
        = sudoThis->getDraggerPlacement() * sudoThis->triadDragStartFields.inverse();
    Base::Placement triad = delta * sudoThis->triadDragStartPlc;
    sudoThis->triadPlc = triad;
    sudoThis->triadShownPlc = delta * sudoThis->triadDragStartShown;

    Base::Placement movePlc = triad * sudoThis->draggerInitPlc.inverse();

    // Transform the global delta `movePlc` in case the assembly is transformed.
    Base::Placement asmPlc = App::GeoFeature::getGlobalPlacement(sudoThis->getObject<AssemblyObject>());
    if (!asmPlc.isIdentity()) {
        movePlc = asmPlc.inverse() * movePlc * asmPlc;
    }

    for (auto& movingObj : sudoThis->docsToMove) {
        App::DocumentObject* obj = movingObj.obj;

        auto* pPlc = obj->getPlacementProperty();
        if (pPlc) {
            pPlc->setValue(movePlc * movingObj.plc);
        }
    }
}

void ViewProviderAssembly::setTriadCallbacks(bool on)
{
    if (!asmDragger) {
        return;
    }
    if (on) {
        asmDragger->addMotionCallback(draggerMotionCallback, this);
    }
    else {
        asmDragger->removeMotionCallback(draggerMotionCallback, this);
    }
    for (const auto& [name, handle] : triadParts()) {
        boost::ignore_unused(handle);
        auto* child = triadPartDragger(asmDragger, name);
        if (!child) {
            continue;
        }
        if (on) {
            child->addStartCallback(draggerStartCallback, this);
            child->addFinishCallback(draggerFinishCallback, this);
        }
        else {
            child->removeStartCallback(draggerStartCallback, this);
            child->removeFinishCallback(draggerFinishCallback, this);
        }
    }
}

void ViewProviderAssembly::draggerStartCallback(void* data, SoDragger* d)
{
    auto sudoThis = static_cast<ViewProviderAssembly*>(data);
    sudoThis->beginTriadDrag(sudoThis->triadHandleOf(d));
}

void ViewProviderAssembly::draggerFinishCallback(void* data, SoDragger* d)
{
    boost::ignore_unused(d);
    static_cast<ViewProviderAssembly*>(data)->endTriadDrag();
}

ViewProviderAssembly::TriadHandle ViewProviderAssembly::triadHandleOf(SoDragger* child) const
{
    if (!asmDragger || !child) {
        return TriadHandle::None;
    }
    for (const auto& [name, handle] : triadParts()) {
        if (child == triadPartDragger(asmDragger, name)) {
            return handle;
        }
    }
    return TriadHandle::None;
}

bool ViewProviderAssembly::pressIsOnTriad(
    const SbVec2s& cursorPos,
    const Gui::View3DInventorViewer* viewer
) const
{
    if (!viewer || !asmDragger) {
        return false;
    }
    std::unique_ptr<SoPickedPoint> pp(viewer->pickPoint(cursorPos));
    return pp && pp->getPath() && pp->getPath()->containsNode(asmDragger);
}

void ViewProviderAssembly::beginTriadDrag(TriadHandle handle)
{
    closeTriadBox();
    if (triadDragging && moveInCommand) {
        getDocument()->commitCommand();  // a start without a finish: close the earlier step
    }
    triadHandle = handle;
    triadDragStartPlc = triadPlc;
    triadDragStartShown = triadShownPlc;
    triadDragStartFields = getDraggerPlacement();
    triadDragging = true;
    // One undo step per drag ("Move part", as the mouse drag's); the triad opened none before
    if (moveInCommand) {
        getDocument()->openCommand(tr("Move part").toStdString().c_str());
    }
}

void ViewProviderAssembly::moveTriadTo(const Base::Placement& triad)
{
    if (!getDraggerVisibility()) {
        return;
    }
    if (!triadDragging) {
        triadDragStartPlc = triadPlc;
        triadDragStartShown = triadShownPlc;
    }
    // as the motion callback: the shown triad's change since the drag started moves the parts
    triadPlc = triad * triadDragStartShown.inverse() * triadDragStartPlc;
    triadShownPlc = triad;
    if (!triadDragging) {
        // a move outside a drag: back on the assembly's axes; the next value is measured from here
        triadShownPlc = triadShownAt(triadPlc);
        triadDragStartPlc = triadPlc;
        triadDragStartShown = triadShownPlc;
    }
    // Setting the fields can run the motion callback, which recomputes both from the single
    // precision fields: keep the exact ones
    const Base::Placement exactPlc = triadPlc;
    const Base::Placement exactShown = triadShownPlc;
    setDraggerPlacement(triadShownPlc);
    triadPlc = exactPlc;
    triadShownPlc = exactShown;
    if (!triadDragging) {
        triadDragStartFields = getDraggerPlacement();
    }

    // The parts follow the parts' move, not the shown triad (which keeps the assembly's axes
    // between drags, so a ring drag after typed turns would otherwise drop them)
    Base::Placement movePlc = triadPlc * draggerInitPlc.inverse();
    Base::Placement asmPlc = App::GeoFeature::getGlobalPlacement(getObject<AssemblyObject>());
    if (!asmPlc.isIdentity()) {
        movePlc = asmPlc.inverse() * movePlc * asmPlc;
    }
    for (auto& movingObj : docsToMove) {
        if (auto* pPlc = movingObj.obj->getPlacementProperty()) {
            pPlc->setValue(movePlc * movingObj.plc);
        }
    }
}

void ViewProviderAssembly::moveTriadOriginTo(const Base::Vector3d& point)
{
    if (!getDraggerVisibility()) {
        return;
    }
    endTriadDrag();
    // The parts' move starts again here: what they are at now (earlier drags and typed values
    // of this selection included) is the new start, and the triad's move is the identity
    for (auto& movingObj : docsToMove) {
        if (auto* pPlc = movingObj.obj->getPlacementProperty()) {
            movingObj.plc = pPlc->getValue();
        }
    }
    Base::Placement asmPlc = App::GeoFeature::getGlobalPlacement(getObject<AssemblyObject>());
    showTriadAt(Base::Placement(point, asmPlc.getRotation()));
}

Base::Vector3d ViewProviderAssembly::triadOriginPick(
    App::DocumentObject* root,
    const std::string& subName,
    const Base::Vector3d& cursor
) const
{
    auto* provider = Base::provideService<App::SubObjectPlacementProvider>();
    if (!provider || !root) {
        return cursor;
    }
    App::SubObjectT pick(root, subName.c_str());
    auto* leaf = pick.getSubObject();
    if (!leaf) {
        return cursor;
    }
    try {
        // as TaskTransform::referencePlacementFromSelection: the element's owner to the world
        Base::Placement global = App::GeoFeature::getGlobalPlacement(leaf, root, subName);
        if (auto snapped = provider->snapPosition(pick, cursor, global.toMatrix())) {
            return *snapped;
        }
    }
    catch (const Base::Exception&) {
        // no shape to snap to: the cursor
    }
    return cursor;
}

void ViewProviderAssembly::endTriadDrag()
{
    if (!triadDragging) {
        return;
    }
    triadDragging = false;
    if (moveInCommand) {
        getDocument()->commitCommand();
    }
    // The triad keeps the assembly's axes (GC-T1; after a ring turn unverified, design 4b's
    // reading): a ring drag turned it with the part, it turns back, the part stays turned
    triadShownPlc = triadShownAt(triadPlc);
    setDraggerPlacement(triadShownPlc);
    // An arrow or a ring gets the box with what it moved (GC-T2, GC-T3); a plane square none (GC-T4)
    if (triadHandle != TriadHandle::None && triadHandle != TriadHandle::Plane) {
        openTriadBox();
    }
}

double ViewProviderAssembly::getTriadValue() const
{
    switch (triadHandle) {
        case TriadHandle::TranslateX:
        case TriadHandle::TranslateY:
        case TriadHandle::TranslateZ: {
            int i = static_cast<int>(triadHandle) - static_cast<int>(TriadHandle::TranslateX);
            Base::Vector3d axis = triadDragStartShown.getRotation().multVec(triadAxis(i));
            return (triadPlc.getPosition() - triadDragStartPlc.getPosition()) * axis;
        }
        case TriadHandle::RotateX:
        case TriadHandle::RotateY:
        case TriadHandle::RotateZ: {
            int i = static_cast<int>(triadHandle) - static_cast<int>(TriadHandle::RotateX);
            Base::Vector3d axis = triadDragStartShown.getRotation().multVec(triadAxis(i));
            Base::Rotation rel
                = triadPlc.getRotation() * triadDragStartPlc.getRotation().inverse();
            Base::Vector3d relAxis;
            double angle = 0.0;
            rel.getRawValue(relAxis, angle);
            if (relAxis * axis < 0) {
                angle = -angle;
            }
            // (-180, 180]
            while (angle > std::numbers::pi) {
                angle -= 2 * std::numbers::pi;
            }
            while (angle <= -std::numbers::pi) {
                angle += 2 * std::numbers::pi;
            }
            return Base::toDegrees(angle);
        }
        default:
            return 0.0;
    }
}

Base::Placement ViewProviderAssembly::triadTarget(TriadHandle handle, double value) const
{
    // Along or about the handle's axis as the triad showed it when the drag started
    Base::Placement start = triadDragStartPlc;
    Base::Rotation axes = triadDragStartShown.getRotation();
    switch (handle) {
        case TriadHandle::TranslateX:
        case TriadHandle::TranslateY:
        case TriadHandle::TranslateZ: {
            int i = static_cast<int>(handle) - static_cast<int>(TriadHandle::TranslateX);
            Base::Vector3d axis = axes.multVec(triadAxis(i));
            return {start.getPosition() + axis * value, start.getRotation()};
        }
        case TriadHandle::RotateX:
        case TriadHandle::RotateY:
        case TriadHandle::RotateZ: {
            // about the handle's axis through the triad's origin (GC-T3)
            int i = static_cast<int>(handle) - static_cast<int>(TriadHandle::RotateX);
            Base::Vector3d axis = axes.multVec(triadAxis(i));
            Base::Rotation turn(axis, Base::toRadians(value));
            return {start.getPosition(), turn * start.getRotation()};
        }
        default:
            return start;
    }
}

bool ViewProviderAssembly::applyTriadValue(const std::string& text)
{
    if (triadHandle == TriadHandle::None || triadHandle == TriadHandle::Plane
        || !getDraggerVisibility()) {
        return false;
    }
    bool rotation = triadHandle == TriadHandle::RotateX || triadHandle == TriadHandle::RotateY
        || triadHandle == TriadHandle::RotateZ;

    // An expression, evaluated once (`10 mm + 5 mm`, `#name`); nothing is stored (GC-T2)
    double value = 0.0;
    try {
        App::ExpressionPtr expr = App::Expression::parse(getObject(), text);
        if (!expr) {
            throw Base::ValueError("empty");
        }
        std::unique_ptr<App::Expression> result(expr->eval());
        auto* number = freecad_cast<App::NumberExpression*>(result.get());
        if (!number) {
            throw Base::ValueError("not a number");
        }
        const Base::Quantity& q = number->getQuantity();
        const Base::Unit wanted = rotation ? Base::Unit::Angle : Base::Unit::Length;
        if (!q.isDimensionless() && q.getUnit() != wanted) {
            throw Base::ValueError("wrong unit");
        }
        value = q.getValue();  // mm or degrees; a bare number is taken in those
    }
    catch (const Base::Exception&) {
        if (triadBox) {
            triadBox->setStyleSheet(QStringLiteral("color: red;"));
        }
        return false;
    }

    // The typed value replaces the move, measured from where the drag started (GC-T2), in an undo
    // step of its own (Ctrl+Z goes back one typed value at a time)
    if (moveInCommand) {
        getDocument()->openCommand(tr("Move part").toStdString().c_str());
    }
    Base::Placement start = triadDragStartPlc;
    Base::Placement target = triadTarget(triadHandle, value);
    triadPlc = target;
    triadShownPlc = triadShownAt(target);
    setDraggerPlacement(triadShownPlc);
    Base::Placement movePlc = target * draggerInitPlc.inverse();
    Base::Placement asmPlc = App::GeoFeature::getGlobalPlacement(getObject<AssemblyObject>());
    if (!asmPlc.isIdentity()) {
        movePlc = asmPlc.inverse() * movePlc * asmPlc;
    }
    for (auto& movingObj : docsToMove) {
        if (auto* pPlc = movingObj.obj->getPlacementProperty()) {
            pPlc->setValue(movePlc * movingObj.plc);
        }
    }
    triadDragStartPlc = start;  // the next value is measured from the same start
    if (moveInCommand) {
        getDocument()->commitCommand();
    }
    if (triadBox) {
        triadBox->setStyleSheet(QString());
        triadBox->selectAll();
    }
    return true;
}

void ViewProviderAssembly::openTriadBox()
{
    closeTriadBox();
    auto* view = dynamic_cast<Gui::View3DInventor*>(getDocument()->getActiveView());
    if (!view) {
        return;
    }
    Gui::View3DInventorViewer* viewer = view->getViewer();
    QWidget* parent = viewer->parentWidget() ? viewer->parentWidget() : viewer;

    bool rotation = triadHandle == TriadHandle::RotateX || triadHandle == TriadHandle::RotateY
        || triadHandle == TriadHandle::RotateZ;
    Base::Quantity q(getTriadValue(), rotation ? Base::Unit::Angle : Base::Unit::Length);

    auto* box = new TriadValueBox(parent);
    box->setObjectName(QStringLiteral("AssemblyTriadValue"));
    box->setText(QString::fromStdString(q.getUserString()));
    box->onEnter = [this, box]() { applyTriadValue(box->text().toStdString()); };
    box->onEscape = [this]() { closeTriadBox(); };
    box->adjustSize();

    // Beside the triad's origin
    QPoint at = viewer->toQPoint(viewer->getPointOnViewport(
        Base::convertTo<SbVec3f>(triadPlc.getPosition())
    ));
    if (parent != viewer) {
        at = viewer->mapTo(parent, at);
    }
    const int offset = 16;
    int x = std::clamp(at.x() + offset, 0, std::max(0, parent->width() - box->width()));
    int y = std::clamp(at.y() + offset, 0, std::max(0, parent->height() - box->height()));
    box->move(x, y);
    box->show();
    box->raise();
    box->setFocus();
    box->selectAll();
    triadBox = box;
}

void ViewProviderAssembly::closeTriadBox()
{
    if (triadBox) {
        QLineEdit* box = triadBox;
        triadBox = nullptr;
        box->hide();
        box->deleteLater();
    }
}

bool ViewProviderAssembly::isTriadBoxOpen() const
{
    return !triadBox.isNull();
}

QLineEdit* ViewProviderAssembly::getTriadBox() const
{
    return triadBox;
}

void ViewProviderAssembly::onSelectionChanged(const Gui::SelectionChanges& msg)
{
    // onSelectionChanged is called from both Selection.cpp and SelectionObserver.
    // In the case where you have nested assemblies, that would cause issues. See #27532
    bool singleAssembly
        = getDocument()->getDocument()->getObjectsOfType<Assembly::AssemblyObject>().size() == 1;
    if (!isInEditMode() && !singleAssembly) {
        return;
    }

    // Joint components isolation
    if (msg.Type == Gui::SelectionChanges::AddSelection) {
        auto selection = Gui::Selection().getSelection();
        if (selection.size() == 1) {
            App::DocumentObject* obj = selection[0].pObject;
            if (obj
                && (obj->getPropertyByName("JointType") || obj->getPropertyByName("ObjectToGround"))) {
                isolateJointReferences(obj);
                return;
            }
            else if (explodeTemporarily(obj)) {
                return;
            }
        }
        else {
            clearIsolate();
            clearTemporaryExplosion();
        }
    }
    if (msg.Type == Gui::SelectionChanges::ClrSelection
        || msg.Type == Gui::SelectionChanges::RmvSelection) {
        clearIsolate();
        clearTemporaryExplosion();
    }

    if (!isInEditMode()) {
        return;
    }

    if (msg.Type == Gui::SelectionChanges::AddSelection
        || msg.Type == Gui::SelectionChanges::ClrSelection
        || msg.Type == Gui::SelectionChanges::RmvSelection) {
        canStartDragging = false;
    }

    if (msg.Type == Gui::SelectionChanges::AddSelection) {
        // If selected object is a single solid show dragger and init dragger move

        if (enableMovement && getSelectedObjectsWithinAssembly(false, true)) {
            // FreeCAD-CH (ops#640, C8): a pick in the 3D view carries the clicked point; a
            // scripted pick of an element with a point is taken the same way
            std::vector<std::string> names;
            if (msg.pSubName && *msg.pSubName) {
                names = Base::Tools::splitSubName(msg.pSubName);
            }
            bool element = !names.empty() && !names.back().empty();
            bool point = msg.hasPickedPoint || (element && (msg.x != 0 || msg.y != 0 || msg.z != 0));
            Base::Vector3d picked(msg.x, msg.y, msg.z);
            // FreeCAD-CH (ops#1404, GUI V1 (d)): under the Onshape keymap the triad shows on a
            // click (a pick with its point, GC-T1), never by itself: not for a selection without
            // a point (Insert's, the tree's, a script's). One already shown takes the new instance
            if (point || getDraggerVisibility() || !Gui::ForkKeymap::isOnshape()) {
                initMoveDragger(point ? &picked : nullptr);
            }
        }
    }
    if (msg.Type == Gui::SelectionChanges::ClrSelection
        || msg.Type == Gui::SelectionChanges::RmvSelection) {
        if (enableMovement) {
            endMoveDragger();
        }
    }
}

bool ViewProviderAssembly::onDelete(const std::vector<std::string>& subNames)
{
    // Delete the assembly groups when assembly is deleted
    for (auto obj : getObject()->getOutList()) {
        if (obj->is<Assembly::JointGroup>() || obj->is<Assembly::ViewGroup>()
            || obj->is<Assembly::BomGroup>()) {

            // Delete the group content first.
            Gui::Command::doCommand(
                Gui::Command::Doc,
                "doc = App.getDocument(\"%s\")\n"
                "objName = \"%s\"\n"
                "doc.getObject(objName).removeObjectsFromDocument()\n"
                "doc.removeObject(objName)\n",
                obj->getDocument()->getName(),
                obj->getNameInDocument()
            );
        }
    }

    return ViewProviderPart::onDelete(subNames);
}

bool ViewProviderAssembly::canDelete(App::DocumentObject* objBeingDeleted) const
{
    bool res = ViewProviderPart::canDelete(objBeingDeleted);
    if (res) {
        // If a component is deleted, then we delete the joints as well.
        auto* assemblyPart = getObject<AssemblyObject>();

        std::vector<App::DocumentObject*> objToDel;
        std::vector<App::DocumentObject*> objsBeingDeleted;
        objsBeingDeleted.push_back(objBeingDeleted);

        auto addSubComponents
            = std::function<void(AssemblyLink*, std::vector<App::DocumentObject*>&)> {};
        addSubComponents = [&](AssemblyLink* asmLink, std::vector<App::DocumentObject*>& objs) {
            std::vector<App::DocumentObject*> assemblyLinkGroup = asmLink->Group.getValues();
            for (auto* obj : assemblyLinkGroup) {
                auto* subAsmLink = freecad_cast<AssemblyLink*>(obj);
                auto* link = dynamic_cast<App::Link*>(obj);
                if (subAsmLink || link) {
                    if (std::ranges::find(objs, obj) == objs.end()) {
                        objs.push_back(obj);
                        if (subAsmLink && !asmLink->isRigid()) {
                            addSubComponents(subAsmLink, objs);
                        }
                    }
                }
            }
        };

        auto* asmLink = dynamic_cast<Assembly::AssemblyLink*>(objBeingDeleted);
        if (asmLink && !asmLink->isRigid()) {
            addSubComponents(asmLink, objsBeingDeleted);
        }

        for (auto* obj : objsBeingDeleted) {
            // List its joints
            std::vector<App::DocumentObject*> joints = assemblyPart->getJointsOfObj(obj);
            for (auto* joint : joints) {
                if (std::ranges::find(objToDel, joint) == objToDel.end()) {
                    objToDel.push_back(joint);
                }
            }
            joints = assemblyPart->getJointsOfPart(obj);
            for (auto* joint : joints) {
                if (std::ranges::find(objToDel, joint) == objToDel.end()) {
                    objToDel.push_back(joint);
                }
            }

            // List its grounded joints
            std::vector<App::DocumentObject*> inList = obj->getInList();
            for (auto* parent : inList) {
                if (!parent) {
                    continue;
                }

                if (parent->getPropertyByName("ObjectToGround")) {
                    if (std::ranges::find(objToDel, parent) == objToDel.end()) {
                        objToDel.push_back(parent);
                    }
                }
            }
        }

        // Deletes them.
        for (auto* joint : objToDel) {
            if (joint && joint->getNameInDocument() != nullptr) {
                Gui::Command::doCommand(
                    Gui::Command::Doc,
                    "App.getDocument(\"%s\").removeObject(\"%s\")",
                    joint->getDocument()->getName(),
                    joint->getNameInDocument()
                );
            }
        }
    }
    return res;
}

void ViewProviderAssembly::setDraggerVisibility(bool val)
{
    asmDraggerSwitch->whichChild = val ? SO_SWITCH_ALL : SO_SWITCH_NONE;
}
bool ViewProviderAssembly::getDraggerVisibility()
{
    if (!isInEditMode()) {
        return false;
    }

    return asmDraggerSwitch->whichChild.getValue() == SO_SWITCH_ALL;
}

void ViewProviderAssembly::setDraggerPlacement(Base::Placement plc)
{
    asmDragger->rotation.setValue(Base::convertTo<SbRotation>(plc.getRotation()));
    asmDragger->translation.setValue(Base::convertTo<SbVec3f>(plc.getPosition()));
}

Base::Placement ViewProviderAssembly::getDraggerPlacement()
{
    return {
        Base::convertTo<Base::Vector3d>(asmDragger->translation.getValue()),
        Base::convertTo<Base::Rotation>(asmDragger->rotation.getValue())
    };
}

Gui::SoTransformDragger* ViewProviderAssembly::getDragger()
{
    return asmDragger;
}

PyObject* ViewProviderAssembly::getPyObject()
{
    if (!pyViewObject) {
        pyViewObject = new ViewProviderAssemblyPy(this);
    }
    pyViewObject->IncRef();
    return pyViewObject;
}

void ViewProviderAssembly::applyIsolationRecursively(
    App::DocumentObject* current,
    std::set<App::DocumentObject*>& isolateSet,
    IsolateMode mode,
    std::set<App::DocumentObject*>& visited
)
{
    if (!current || !visited.insert(current).second) {
        return;  // Object is null or already processed
    }

    bool isolate = isolateSet.count(current);

    if (auto* group = dynamic_cast<App::DocumentObjectGroup*>(current)) {
        for (auto* child : group->Group.getValues()) {
            applyIsolationRecursively(child, isolateSet, mode, visited);
        }
        return;
    }
    else if (auto* part = dynamic_cast<App::Part*>(current)) {
        // As App::Part currently don't have material override
        // (there is in LinkStage and RealThunder said he'll try to PR later)
        // we have to recursively apply to children of App::Parts.

        // If Part is in isolateSet, then all its children should be added to isolateSet
        if (isolate) {
            for (auto* child : part->Group.getValues()) {
                isolateSet.insert(child);
            }
        }
        for (auto* child : part->Group.getValues()) {
            applyIsolationRecursively(child, isolateSet, mode, visited);
        }
        return;
    }

    auto* vp = Gui::Application::Instance->getViewProvider(current);
    auto* vpl = dynamic_cast<Gui::ViewProviderLink*>(vp);
    auto* vpg = dynamic_cast<Gui::ViewProviderGeometryObject*>(vp);
    if (!vpl && !vpg) {
        return;  // we process only geometric objects and links.
    }

    // Backup the initial values.
    ComponentState state;
    state.visibility = current->Visibility.getValue();
    if (vpl) {
        state.selectable = vpl->Selectable.getValue();
    }
    else {
        state.selectable = vpg->Selectable.getValue();
    }
    stateBackup[current] = state;

    if (mode == IsolateMode::Hidden) {
        current->Visibility.setValue(isolate);
        return;
    }

    if (isolate && !state.visibility) {  // force visibility for isolated objects
        current->Visibility.setValue(true);
    }

    if (vpl) {
        vpl->Selectable.setValue(isolate);
    }
    else if (vpg) {
        vpg->Selectable.setValue(isolate);
    }

    if (!isolate) {
        float trans = mode == IsolateMode::Transparent ? 0.8 : 1.0;
        Base::Color transparentColor(App::Material::getDefaultAppearance().diffuseColor);
        transparentColor.setTransparency(trans);
        std::map<std::string, Base::Color> colorMap;
        colorMap["Face"] = transparentColor;  // The "Face" wildcard targets all faces

        Gui::SoSelectionElementAction action(Gui::SoSelectionElementAction::Color, true);
        action.swapColors(colorMap);
        action.apply(vp->getRoot());
    }
}

void ViewProviderAssembly::isolateComponents(std::set<App::DocumentObject*>& isolateSet, IsolateMode mode)
{
    if (!stateBackup.empty()) {
        clearIsolate();
    }

    auto* assembly = getObject<AssemblyObject>();
    if (!assembly) {
        return;
    }

    std::vector<App::DocumentObject*> topLevelChildren = assembly->Group.getValues();

    std::set<App::DocumentObject*> visited;
    for (auto* child : topLevelChildren) {
        applyIsolationRecursively(child, isolateSet, mode, visited);
    }
}

void ViewProviderAssembly::isolateJointReferences(App::DocumentObject* joint, IsolateMode mode)
{
    if (!joint || isolatedJoint == joint) {
        return;
    }

    clearIsolate();

    if (auto* prop = joint->getPropertyByName<App::PropertyLink>("ObjectToGround")) {
        auto* groundedObj = prop->getValue();

        isolatedJoint = joint;
        isolatedJointVisibilityBackup = joint->Visibility.getValue();
        joint->Visibility.setValue(true);

        std::set<App::DocumentObject*> isolateSet = {groundedObj};
        isolateComponents(isolateSet, mode);
        return;
    }

    App::DocumentObject* part1 = getMovingPartFromRef(joint, "Reference1");
    App::DocumentObject* part2 = getMovingPartFromRef(joint, "Reference2");
    if (!part1 || !part2) {
        return;
    }

    isolatedJoint = joint;
    isolatedJointVisibilityBackup = joint->Visibility.getValue();
    if (!isolatedJointVisibilityBackup) {
        joint->Visibility.setValue(true);
    }

    std::set<App::DocumentObject*> isolateSet = {part1, part2};
    isolateComponents(isolateSet, mode);

    highlightJointElements(joint);
}

void ViewProviderAssembly::clearIsolate()
{
    if (isolatedJoint) {
        if (!isolatedJointVisibilityBackup) {
            isolatedJoint->Visibility.setValue(false);
        }
        isolatedJoint = nullptr;

        clearJointElementHighlight();
    }

    for (const auto& pair : stateBackup) {
        App::DocumentObject* component = pair.first;
        const ComponentState& state = pair.second;
        if (!component || !component->isAttachedToDocument()) {
            continue;
        }

        component->Visibility.setValue(state.visibility);
        auto* vp = Gui::Application::Instance->getViewProvider(component);
        if (auto* vpl = dynamic_cast<Gui::ViewProviderLink*>(vp)) {
            vpl->Selectable.setValue(state.selectable);
        }
        else if (auto* vpg = dynamic_cast<Gui::ViewProviderGeometryObject*>(vp)) {
            vpg->Selectable.setValue(state.selectable);
        }
        Gui::SoSelectionElementAction action(Gui::SoSelectionElementAction::Color, true);
        action.apply(vp->getRoot());
    }

    stateBackup.clear();
}

void ViewProviderAssembly::highlightJointElements(App::DocumentObject* joint)
{
    clearJointElementHighlight();

    SbColor defaultHighlightColor(0.8f, 0.1f, 0.1f);
    uint32_t defaultPacked = defaultHighlightColor.getPackedValue();
    ParameterGrp::handle hGrp = Gui::WindowParameter::getDefaultParameter()->GetGroup("View");
    uint32_t packedColor = hGrp->GetUnsigned("HighlightColor", defaultPacked);
    Base::Color highlightColor(packedColor);

    std::set<std::string> processedElements;

    const char* refNames[] = {"Reference1", "Reference2"};
    for (const char* refName : refNames) {
        auto* propRef = dynamic_cast<App::PropertyXLinkSub*>(joint->getPropertyByName(refName));
        if (!propRef || propRef->getSubValues().empty()) {
            continue;
        }
        const auto& el = propRef->getSubValues()[0];

        if (el.empty() || processedElements.count(el)) {
            continue;
        }
        processedElements.insert(el);  // Mark as processed.

        auto* path = static_cast<SoFullPath*>(new SoPath(20));
        SoDetail* detail = nullptr;

        if (this->getDetailPath(el.c_str(), path, true, detail)) {
            const char* elementNameCStr = Data::findElementName(el.c_str());
            if (!elementNameCStr || !elementNameCStr[0]) {
                continue;
            }
            std::string elementName(elementNameCStr);

            Gui::SoSelectionElementAction action(Gui::SoSelectionElementAction::Color, true);

            std::map<std::string, Base::Color> colorMap;
            colorMap[elementName] = highlightColor;
            action.swapColors(colorMap);

            path->ref();
            action.apply(path);
        }
        delete detail;
    }
}

void ViewProviderAssembly::clearJointElementHighlight()
{
    Gui::SoSelectionElementAction action(Gui::SoSelectionElementAction::Color, true);
    // An empty color map tells nodes to clear their secondary color.
    action.apply(this->getRoot());
}

void ViewProviderAssembly::slotAboutToOpenTransaction(const std::string& cmdName)
{
    Q_UNUSED(cmdName);
    this->clearIsolate();
    this->clearTemporaryExplosion();
}

bool ViewProviderAssembly::explodeTemporarily(App::DocumentObject* explodedView)
{
    if (!explodedView || temporaryExplosion == explodedView) {
        return false;
    }

    clearTemporaryExplosion();

    Base::PyGILStateLocker lock;

    App::PropertyPythonObject* proxy = explodedView
        ? dynamic_cast<App::PropertyPythonObject*>(explodedView->getPropertyByName("Proxy"))
        : nullptr;

    if (!proxy) {
        return false;
    }

    Py::Object jointPy = proxy->getValue();

    if (!jointPy.hasAttr("explodeTemporarily")) {
        return false;
    }

    Py::Object attr = jointPy.getAttr("explodeTemporarily");
    if (attr.ptr() && attr.isCallable()) {
        Py::Tuple args(1);
        args.setItem(0, Py::asObject(explodedView->getPyObject()));
        Py::Callable(attr).apply(args);
        temporaryExplosion = explodedView;
        temporaryExplosion->purgeTouched();
        return true;
    }

    return false;
}

void ViewProviderAssembly::clearTemporaryExplosion()
{
    if (!temporaryExplosion) {
        return;
    }

    Base::PyGILStateLocker lock;

    App::PropertyPythonObject* proxy = temporaryExplosion
        ? dynamic_cast<App::PropertyPythonObject*>(temporaryExplosion->getPropertyByName("Proxy"))
        : nullptr;

    if (!proxy) {
        return;
    }

    Py::Object jointPy = proxy->getValue();

    if (!jointPy.hasAttr("restoreAssembly")) {
        return;
    }

    Py::Object attr = jointPy.getAttr("restoreAssembly");
    if (attr.ptr() && attr.isCallable()) {
        Py::Tuple args(1);
        args.setItem(0, Py::asObject(temporaryExplosion->getPyObject()));
        Py::Callable(attr).apply(args);
        temporaryExplosion->purgeTouched();
        temporaryExplosion = nullptr;
    }
}

// UTILS
Base::Vector3d ViewProviderAssembly::getCenterOfBoundingBox(const std::vector<MovingObject>& movingObjs)
{
    int count = 0;
    Base::Vector3d center;  // feujhzef

    for (auto& movingObj : movingObjs) {
        Gui::ViewProvider* viewProvider = Gui::Application::Instance->getViewProvider(movingObj.obj);
        if (!viewProvider) {
            continue;
        }

        const Base::BoundBox3d& boundingBox = viewProvider->getBoundingBox();
        if (!boundingBox.IsValid()) {
            continue;
        }

        Base::Vector3d bboxCenter = boundingBox.GetCenter();

        // bboxCenter does not take into account obj global placement
        Base::Placement plc(bboxCenter, Base::Rotation());
        // Change plc to be relative to the object placement.
        Base::Placement objPlc = App::GeoFeature::getPlacementFromProp(movingObj.obj, "Placement");
        plc = objPlc.inverse() * plc;
        // Change plc to be relative to the origin of the document.
        Base::Placement global_plc
            = App::GeoFeature::getGlobalPlacement(movingObj.obj, movingObj.rootObj, movingObj.sub);
        plc = global_plc * plc;
        bboxCenter = plc.getPosition();

        center += bboxCenter;
        ++count;
    }

    if (count > 0) {
        center /= static_cast<double>(count);
    }

    return center;
}

inline QString objListHelper(const AssemblyObject* assembly, const std::vector<std::string>& names)
{
    if (!assembly) {
        return QString();
    }
    App::Document* doc = assembly->getDocument();

    std::vector<App::DocumentObject*> joints;
    for (const auto& name : names) {
        if (auto* obj = doc->getObject(name.c_str())) {
            joints.push_back(obj);
        }
    }

    QString results;
    if (joints.size() < 3) {  // The 3 is a bit heuristic... more than that and we shift formats
        for (const auto joint : joints) {
            if (!results.isEmpty()) {
                results.append(QStringLiteral(", "));
            }
            results.append(
                QStringLiteral("%1").arg(QString::fromLatin1(joint->Label.getStrValue().c_str()))
            );
        }
    }
    else {
        const int numToShow = 2;
        int more = joints.size() - numToShow;
        for (int i = 0; i < numToShow; ++i) {
            results.append(QStringLiteral("%1, ").arg(
                QString::fromLatin1(joints[i]->Label.getStrValue().c_str())
            ));
        }
        results.append(ViewProviderAssembly::tr("and %1 more").arg(more));
    }
    return results;
}

void ViewProviderAssembly::UpdateSolverInformation()
{
    // Updates Solver Information with the Last solver execution at AssemblyObject level
    auto* assembly = getObject<AssemblyObject>();

    int dofs = assembly->getLastDoF();
    bool hasRedundancies = assembly->getLastHasRedundancies();
    bool hasMalformed = assembly->getLastHasMalformedConstraints();

    // FreeCAD-CH (ops#640, rank 60; Onshape hands-on E3): a joint the solve found redundant
    // carries an error mark in the tree (JointObject's getOverlayIcons reads RedundantJoints), so
    // every joint's icon is redrawn after each solve
    if (auto* jointGroup = assembly->getJointGroup()) {
        for (auto* joint : jointGroup->getObjects()) {
            if (auto* vp = Gui::Application::Instance->getViewProvider(joint)) {
                vp->signalChangeIcon();
            }
        }
    }

    // FreeCAD-CH (ops#640 round 7, gaps A10, A11): the joints in error (a pick whose face is gone)
    // first, as Onshape's red mates: the solve leaves them out, so they are named here, never
    // dropped silently; the link selects them in the tree
    std::vector<std::string> errorJoints;
    if (auto* jointGroup = assembly->getJointGroup()) {
        for (auto* joint : jointGroup->getObjects()) {
            auto* suppressed = dynamic_cast<App::PropertyBool*>(joint->getPropertyByName("Suppressed"));
            if (joint->isError() && !(suppressed && suppressed->getValue())) {
                errorJoints.emplace_back(joint->getNameInDocument());
            }
        }
    }

    if (assembly->isEmpty()) {
        signalSetUp(QStringLiteral("empty"), tr("Empty Assembly"), QString(), QString());
    }
    else if (!errorJoints.empty()) {
        signalSetUp(
            QStringLiteral("joints_in_error"),
            tr("Joints in error:") + QLatin1String(" "),
            QStringLiteral("#errors"),
            QStringLiteral("(%1)").arg(objListHelper(assembly, errorJoints))
        );
    }
    else if (dofs < 0 || /*hasConflicts*/ hasRedundancies) {  // over-constrained
        // Currently the solver does not distinguish between conflicts and redundancies.
        /*signalSetUp(QStringLiteral("conflicting_constraints"),
                    tr("Over-constrained:") + QLatin1String(" "),
                    QStringLiteral("#conflicting"),
                    QStringLiteral("(%1)").arg(objListHelper(assembly,
           assembly->getLastConflicting())));*/
        // So for now we report like follows:
        // Onshape's words for it (hands-on E3: "Mate overdefines the assembly")
        signalSetUp(
            QStringLiteral("conflicting_constraints"),
            tr("Joints overdefine the assembly:") + QLatin1String(" "),
            QStringLiteral("#conflicting"),
            QStringLiteral("(%1)").arg(objListHelper(assembly, assembly->getLastRedundant()))
        );
    }
    else if (hasMalformed) {  // malformed joints
        signalSetUp(
            QStringLiteral("malformed_constraints"),
            tr("Malformed joints:") + QLatin1String(" "),
            QStringLiteral("#malformed"),
            QStringLiteral("(%1)").arg(objListHelper(assembly, assembly->getLastMalformed()))
        );
    }
    // Currently the solver does not distinguish between conflicts and redundancies.
    /* else if (hasRedundancies) {
        signalSetUp(QStringLiteral("redundant_constraints"),
                    tr("Redundant joints:") + QLatin1String(" "),
                    QStringLiteral("#redundant"),
                    QStringLiteral("(%1)").arg(objListHelper(assembly,
    assembly->getLastRedundant())));
    }
    else if (hasPartiallyRedundant) {
        signalSetUp(
            QStringLiteral("partially_redundant_constraints"),
            tr("Partially redundant:") + QLatin1String(" "),
            QStringLiteral("#partiallyredundant"),
            QStringLiteral("(%1)").arg(objListHelper(assembly,
    assembly->getLastPartiallyRedundant())));
    }*/
    else if (assembly->getLastSolverStatus() != 0) {
        signalSetUp(
            QStringLiteral("solver_failed"),
            tr("Solver failed to converge"),
            QStringLiteral(""),
            QStringLiteral("")
        );
    }
    else if (dofs > 0) {
        signalSetUp(
            QStringLiteral("under_constrained"),
            tr("Under-constrained:") + QLatin1String(" "),
            QStringLiteral("#dofs"),
            tr("%n Degrees of Freedom", "", dofs)
        );
    }
    else {
        signalSetUp(QStringLiteral("fully_constrained"), tr("Fully constrained"), QString(), QString());
    }
}

void ViewProviderAssembly::onWorkbenchActivated(const QString& name)
{
    bool isAssemblyWb = (name == QLatin1String("AssemblyWorkbench"));
    updateTaskPanel(isAssemblyWb);
}

void ViewProviderAssembly::updateTaskPanel(bool show)
{
    Gui::TaskView::TaskView* taskView = Gui::Control().taskPanel();
    if (!taskView) {
        return;
    }

    // FreeCAD-CH (R7A-1): nothing to do, and the object isn't read. The destructor calls this,
    // maybe after its object is gone (a deleted assembly's undo step, dropped at the document's
    // close, deletes the object before its view provider)
    if (show == !taskSolver.isNull()) {
        return;
    }

    // FreeCAD-CH (ops#640 round 7): the panel joins the document's task dialog when there is one;
    // made while none is open it would never be shown, so it is made only when it can join
    if (show) {
        App::Document* doc = this->getObject()->getDocument();
        if (!Gui::Control().activeDialog(doc)) {
            return;
        }
        taskSolver = new TaskAssemblyMessages(this);
        taskSolverDoc = doc;
        taskView->addContextualPanel(taskSolver, doc);
        UpdateSolverInformation();
    }
    else {
        // The document it joined, kept when it was added (R7A-1: no getObject() on this path);
        // the task view's key only, never dereferenced
        taskView->removeContextualPanel(taskSolver, taskSolverDoc);
        taskSolver = nullptr;
        taskSolverDoc = nullptr;
    }
}
