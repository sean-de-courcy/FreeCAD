// SPDX-License-Identifier: LGPL-2.1-or-later

/***************************************************************************
 *   Copyright (c) 2008 Jürgen Riegel <juergen.riegel@web.de>              *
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

#include <QApplication>
#include <QCheckBox>
#include <QComboBox>
#include <QGridLayout>
#include <QVBoxLayout>
#include <QInputDialog>
#include <QLabel>
#include <QMenu>
#include <QMessageBox>
#include <QSignalBlocker>
#include <QWidgetAction>

#include <algorithm>
#include <iterator>
#include <map>
#include <set>

#include <Precision.hxx>
#include <Inventor/nodes/SoCamera.h>


#include <App/DocumentObjectGroup.h>
#include <App/Datums.h>
#include <App/ReferenceRepair.h>
#include <Base/Tools.h>
#include <Gui/Action.h>
#include <Gui/Application.h>
#include <Gui/BitmapFactory.h>
#include <Gui/ChShell.h>
#include <Gui/CommandT.h>
#include <Gui/Control.h>
#include <Gui/Document.h>
#include <Gui/ForkKeymap.h>
#include <Gui/MainWindow.h>
#include <Gui/Notifications.h>
#include <Gui/PrefWidgets.h>
#include <Gui/QuantitySpinBox.h>
#include <Gui/Selection/SelectionFilter.h>
#include <Gui/Selection/SelectionObject.h>
#include <Gui/View3DInventor.h>
#include <Gui/View3DInventorViewer.h>
#include <App/DocumentObserver.h>
#include <App/GeoFeature.h>
#include <Mod/Part/App/Attacher.h>
#include <Mod/Part/App/BodyBase.h>
#include <Mod/Part/App/Part2DObject.h>
#include <Mod/Part/App/PartFeature.h>
#include <Mod/Part/Gui/AttacherTexts.h>
#include <Mod/Sketcher/App/Constraint.h>
#include <Mod/Sketcher/App/ExternalGeometryFacade.h>
#include <Mod/Sketcher/App/SketchObject.h>

#include "SketchMirrorDialog.h"
#include "SketchOrientationDialog.h"
#include "TaskDlgEditSketch.h"
#include "TaskSketcherValidation.h"
#include "Utils.h"
#include "ViewProviderSketch.h"
#include "Command.h"
#include "PickRefusal.h"  // FreeCAD-CH (ops#1455): wrongPick

// Hint: this is to prevent to re-format big parts of the file. Remove it later again.
// clang-format off
using namespace std;
using namespace SketcherGui;
using namespace Part;
using namespace Attacher;


namespace SketcherGui
{

class ExceptionWrongInput: public Base::Exception
{
public:
    ExceptionWrongInput()
        : ErrMsg(QString())
    {}

    // Pass untranslated strings, enclosed in QT_TR_NOOP()
    explicit ExceptionWrongInput(const char* ErrMsg)
    {
        this->ErrMsg = QObject::tr(ErrMsg);
        this->setMessage(ErrMsg);
    }

    ~ExceptionWrongInput() noexcept override
    {}

    QString ErrMsg;
};


Attacher::eMapMode SuggestAutoMapMode(Attacher::SuggestResult::eSuggestResult* pMsgId = nullptr,
                                      QString* message = nullptr,
                                      std::vector<Attacher::eMapMode>* allmodes = nullptr)
{
    // convert pointers into valid references, to avoid checking for null pointers everywhere
    Attacher::SuggestResult::eSuggestResult buf;
    if (!pMsgId)
        pMsgId = &buf;
    Attacher::SuggestResult::eSuggestResult& msg = *pMsgId;
    QString buf2;
    if (!message)
        message = &buf2;
    QString& msg_str = *message;

    App::PropertyLinkSubList tmpSupport;
    Gui::Selection().getAsPropertyLinkSubList(tmpSupport);

    Attacher::SuggestResult sugr;
    AttachEngine3D eng;
    eng.setUp(tmpSupport);
    eng.suggestMapModes(sugr);
    if (allmodes)
        *allmodes = sugr.allApplicableModes;
    msg = sugr.message;
    switch (msg) {
        case Attacher::SuggestResult::srOK:
            break;
        case Attacher::SuggestResult::srNoModesFit:
            msg_str = QObject::tr("There are no modes that accept the selected set of subelements");
            break;
        case Attacher::SuggestResult::srLinkBroken:
            msg_str = QObject::tr("Broken link to support subelements");
            break;
        case Attacher::SuggestResult::srUnexpectedError:
            msg_str = QObject::tr("Unexpected error");
            break;
        case Attacher::SuggestResult::srIncompatibleGeometry:
            if (tmpSupport.getSubValues()[0].substr(0, 4) == std::string("Face"))
                msg_str = QObject::tr("Face is non-planar");
            else
                msg_str = QObject::tr("Selected shapes are of wrong form (e.g., a curved edge "
                                      "where a straight one is needed)");
            break;
        default:
            msg_str = QObject::tr("Unexpected error");
            assert(0 /*no message for eSuggestResult enum item*/);
    }

    return sugr.bestFitMode;
}
}// namespace SketcherGui


/* Sketch commands =======================================================*/
DEF_STD_CMD_A(CmdSketcherNewSketch)

CmdSketcherNewSketch::CmdSketcherNewSketch()
    : Command("Sketcher_NewSketch")
{
    sAppModule = "Sketcher";
    sGroup = "Sketcher";
    sMenuText = QT_TR_NOOP("Sketch");  // FreeCAD-CH (ops#796): Onshape's word
    sToolTipText = QT_TR_NOOP("Creates a new sketch");
    sWhatsThis = "Sketcher_NewSketch";
    sStatusTip = sToolTipText;
    sPixmap = "Sketcher_NewSketch";
}

void CmdSketcherNewSketch::activated(int iMsg)
{
    Q_UNUSED(iMsg);
    Attacher::eMapMode mapmode = Attacher::mmDeactivated;
    std::string groupName;
    bool bAttach = false;
    bool groupSelected = false;
    if (Gui::Selection().countObjectsOfType<App::DocumentObjectGroup>() > 0) {
        auto selection = Gui::Selection().getSelection();
        if (selection.size() > 1) {
            Gui::TranslatedUserWarning(
                getActiveGuiDocument(),
                QObject::tr("Invalid Selection"),
                QObject::tr("Too many objects selected"));
                return;
        }

        groupName = selection[0].FeatName;
        groupSelected = true;
    }
    else if (Gui::Selection().hasSelection()) {
        Attacher::SuggestResult::eSuggestResult msgid = Attacher::SuggestResult::srOK;
        QString msg_str;
        std::vector<Attacher::eMapMode> validModes;
        mapmode = SuggestAutoMapMode(&msgid, &msg_str, &validModes);
        if (msgid == Attacher::SuggestResult::srOK)
            bAttach = true;
        if (msgid != Attacher::SuggestResult::srOK
            && msgid != Attacher::SuggestResult::srNoModesFit) {
            Gui::TranslatedUserWarning(
                getActiveGuiDocument(),
                QObject::tr("Sketch mapping"),
                QObject::tr("Cannot map the sketch to the selected object. %1.").arg(msg_str));
            return;
        }
        if (validModes.size() > 1) {
            validModes.insert(validModes.begin(), Attacher::mmDeactivated);
            bool ok;
            QStringList items;
            items.push_back(QObject::tr("Do not attach"));
            int iSugg = 0;// index of the auto-suggested mode in the list of valid modes
            for (size_t i = 0; i < validModes.size(); ++i) {
                auto uiStrings =
                    AttacherGui::getUIStrings(AttachEnginePlane::getClassTypeId(), validModes[i]);
                items.push_back(uiStrings[0]);
                if (validModes[i] == mapmode)
                    iSugg = items.size() - 1;
            }
            QString text = QInputDialog::getItem(
                Gui::getMainWindow(),
                qApp->translate("Sketcher_NewSketch", "Sketch Attachment"),
                qApp->translate("Sketcher_NewSketch",
                                "Select the method to attach this sketch to selected object"),
                items,
                iSugg,
                false,
                &ok,
                Qt::MSWindowsFixedSizeDialogHint);
            if (!ok)
                return;
            int index = items.indexOf(text);
            if (index == 0) {
                bAttach = false;
                mapmode = Attacher::mmDeactivated;
            }
            else {
                bAttach = true;
                mapmode = validModes[index - 1];
            }
        }
    }

    if (bAttach) {

        std::vector<Gui::SelectionObject> objects = Gui::Selection().getSelectionEx();
        App::PropertyLinkSubList support;
        Gui::Selection().getAsPropertyLinkSubList(support);
        std::string supportString = support.getPyReprString();

        // create Sketch on Face
        std::string FeatName = getUniqueObjectName("Sketch");

        openCommand(QT_TRANSLATE_NOOP("Command", "Create a new sketch on a face"));
        doCommand(Doc,
                  "App.activeDocument().addObject('Sketcher::SketchObject', '%s')",
                  FeatName.c_str());
        doCommand(Doc, "App.activeDocument().%s.Label = 'Sketch'", FeatName.c_str());
        if (mapmode < Attacher::mmDummy_NumberOfModes)
            doCommand(Gui,
                      "App.activeDocument().%s.MapMode = \"%s\"",
                      FeatName.c_str(),
                      AttachEngine::getModeName(mapmode).c_str());
        else
            assert(0 /* mapmode index out of range */);
        doCommand(
            Gui, "App.activeDocument().%s.AttachmentSupport = %s", FeatName.c_str(), supportString.c_str());
        doCommand(Gui, "App.activeDocument().recompute()");// recompute the sketch placement based
                                                           // on its support
        doCommand(Gui, "Gui.activeDocument().setEdit('%s')", FeatName.c_str());

        Part::Feature* part = static_cast<Part::Feature*>(
            support.getValue());// if multi-part support, this will return 0
        if (part) {
            App::DocumentObjectGroup* grp = part->getGroup();
            if (grp) {
                doCommand(Doc,
                          "App.activeDocument().%s.addObject(App.activeDocument().%s)",
                          grp->getNameInDocument(),
                          FeatName.c_str());
            }
        }
        commitCommand();
    }
    else {
        // ask user for orientation
        SketchOrientationDialog Dlg;

        Dlg.adjustSize();
        if (Dlg.exec() != QDialog::Accepted)
            return;// canceled
        Base::Vector3d p = Dlg.Pos.getPosition();
        Base::Rotation r = Dlg.Pos.getRotation();

        std::string FeatName = getUniqueObjectName("Sketch");

        openCommand(QT_TRANSLATE_NOOP("Command", "Create a new sketch"));
        if (groupSelected) {
            doCommand(Doc,
                    "App.activeDocument().getObject('%s').addObject(App.activeDocument().addObject('Sketcher::SketchObject', '%s'))",
                    groupName.c_str(),
                    FeatName.c_str());
        }
        else {
            doCommand(Doc,
                  "App.activeDocument().addObject('Sketcher::SketchObject', '%s')",
                  FeatName.c_str());
        }
        doCommand(Doc, "App.activeDocument().%s.Label = 'Sketch'", FeatName.c_str());

        doCommand(Doc,
                  "App.activeDocument().%s.Placement = App.Placement(App.Vector(%f, %f, %f), "
                  "App.Rotation(%f, %f, %f, %f))",
                  FeatName.c_str(),
                  p.x,
                  p.y,
                  p.z,
                  r[0],
                  r[1],
                  r[2],
                  r[3]);
        doCommand(Doc,
                  "App.activeDocument().%s.MapMode = \"%s\"",
                  FeatName.c_str(),
                  AttachEngine::getModeName(Attacher::mmDeactivated).c_str());
        doCommand(Gui, "Gui.activeDocument().setEdit('%s')", FeatName.c_str());
        commitCommand();
    }
}

bool CmdSketcherNewSketch::isActive()
{
    if (getActiveGuiDocument())
        return true;
    else
        return false;
}

DEF_STD_CMD_A(CmdSketcherEditSketch)

CmdSketcherEditSketch::CmdSketcherEditSketch()
    : Command("Sketcher_EditSketch")
{
    sAppModule = "Sketcher";
    sGroup = "Sketcher";
    sMenuText = QT_TR_NOOP("Edit Sketch");
    sToolTipText = QT_TR_NOOP("Opens the selected sketch for editing");
    sWhatsThis = "Sketcher_EditSketch";
    sStatusTip = sToolTipText;
    sPixmap = "Sketcher_EditSketch";
}

void CmdSketcherEditSketch::activated(int iMsg)
{
    Q_UNUSED(iMsg);
    Gui::SelectionFilter SketchFilter("SELECT Sketcher::SketchObject COUNT 1");

    if (SketchFilter.match()) {
        Sketcher::SketchObject* Sketch =
            static_cast<Sketcher::SketchObject*>(SketchFilter.Result[0][0].getObject());
        doCommand(Gui, "Gui.activeDocument().setEdit('%s')", Sketch->getNameInDocument());
    }
}

bool CmdSketcherEditSketch::isActive()
{
    return Gui::Selection().countObjectsOfType<Sketcher::SketchObject>() == 1;
}

DEF_STD_CMD_A(CmdSketcherLeaveSketch)

CmdSketcherLeaveSketch::CmdSketcherLeaveSketch()
    : Command("Sketcher_LeaveSketch")
{
    sAppModule = "Sketcher";
    sGroup = "Sketcher";
    sMenuText = QT_TR_NOOP("Leave Sketch");
    sToolTipText = QT_TR_NOOP("Finishes editing the active sketch. Press Escape to exit.");
    sWhatsThis = "Sketcher_LeaveSketch";
    sStatusTip = sToolTipText;
    sPixmap = "Sketcher_LeaveSketch";
    eType = 0;
}

void CmdSketcherLeaveSketch::activated(int iMsg)
{
    Q_UNUSED(iMsg);
    Gui::Document* doc = getActiveGuiDocument();

    if (doc) {
        // checks if a Sketch Viewprovider is in Edit and is in no special mode
        SketcherGui::ViewProviderSketch* vp =
            dynamic_cast<SketcherGui::ViewProviderSketch*>(doc->getInEdit());
        if (vp && vp->getSketchMode() != ViewProviderSketch::STATUS_NONE)
            vp->purgeHandler();
    }

    // See also TaskDlgEditSketch::reject
    doCommand(Gui, "Gui.activeDocument().resetEdit()");
    doCommand(Doc, "App.ActiveDocument.recompute()");
}

bool CmdSketcherLeaveSketch::isActive()
{
    return isSketchInEdit(getActiveGuiDocument());
}

// Cancel sketch edition

DEF_STD_CMD_A(CmdSketcherCancelSketch)

CmdSketcherCancelSketch::CmdSketcherCancelSketch()
    : Command("Sketcher_CancelSketch")
{
    sAppModule = "Sketcher";
    sGroup = "Sketcher";
    sMenuText = QT_TR_NOOP("Cancel Editing");
    sToolTipText = QT_TR_NOOP("Leaves 'edit' mode and reverts any changes");
    sWhatsThis = "Sketcher_CancelSketch";
    sStatusTip = sToolTipText;
    sPixmap = "Sketcher_CancelSketch";
    eType = 0;
}

void CmdSketcherCancelSketch::activated(int iMsg)
{
    Q_UNUSED(iMsg);
    Gui::Document* doc = getActiveGuiDocument();
    if (!doc) {
        return;
    }

    auto* vp = dynamic_cast<SketcherGui::ViewProviderSketch*>(doc->getInEdit());
    if (!vp) {
        return;
    }

    if (vp->getSketchMode() != ViewProviderSketch::STATUS_NONE) {
        vp->purgeHandler();
    }

    // FreeCAD-CH (ops#640, hands-on R1): a cancelled new sketch goes, as with the dialog's Cancel
    TaskDlgEditSketch* dlg = TaskDlgEditSketch::ofSketchView(vp);
    const bool removeSketch = dlg && dlg->isNewSketch();
    const App::DocumentObjectT sketchT(vp->getObject());
    vp->editingCancelled = true;
    doCommand(Gui, "Gui.activeDocument().resetEdit()");
    vp->editingCancelled = false;
    if (removeSketch) {
        TaskDlgEditSketch::removeNewSketch(sketchT);
    }
}

bool CmdSketcherCancelSketch::isActive()
{
    return isSketchInEdit(getActiveGuiDocument());
}

//===========================================================================
// Sketcher_LeaveGroup
//===========================================================================
class CmdSketcherLeaveGroup : public Gui::GroupCommand
{
public:
    CmdSketcherLeaveGroup() : GroupCommand("Sketcher_LeaveGroup")
    {
        sAppModule = "Sketcher";
        sGroup = "Sketcher";
        sMenuText = QT_TR_NOOP("Leave");
        sToolTipText = QT_TR_NOOP("Leaves the sketch editing mode");
        sWhatsThis = "Sketcher_LeaveGroup";
        sStatusTip = sToolTipText;
        eType = 0;

        setCheckable(false);
        setRememberLast(false);

        addCommand("Sketcher_LeaveSketch");
        addCommand("Sketcher_CancelSketch");
    }

    const char* className() const override { return "CmdSketcherLeaveGroup"; }
};

DEF_STD_CMD_A(CmdSketcherStopOperation)

CmdSketcherStopOperation::CmdSketcherStopOperation()
    : Command("Sketcher_StopOperation")
{
    sAppModule = "Sketcher";
    sGroup = "Sketcher";
    sMenuText = QT_TR_NOOP("Stop Operation");
    sToolTipText = QT_TR_NOOP("Stops the active operation while in edit mode");


    sWhatsThis = "Sketcher_StopOperation";
    sStatusTip = sToolTipText;
    sPixmap = "process-stop";
    eType = 0;
}

void CmdSketcherStopOperation::activated(int iMsg)
{
    Q_UNUSED(iMsg);
    Gui::Document* doc = getActiveGuiDocument();

    if (doc) {
        SketcherGui::ViewProviderSketch* vp =
            dynamic_cast<SketcherGui::ViewProviderSketch*>(doc->getInEdit());
        if (vp) {
            vp->purgeHandler();
        }
    }
}

bool CmdSketcherStopOperation::isActive()
{
    return isSketchInEdit(getActiveGuiDocument());
}

DEF_STD_CMD_A(CmdSketcherReorientSketch)

CmdSketcherReorientSketch::CmdSketcherReorientSketch()
    : Command("Sketcher_ReorientSketch")
{
    sAppModule = "Sketcher";
    sGroup = "Sketcher";
    sMenuText = QT_TR_NOOP("Reorient Sketch");
    sToolTipText = QT_TR_NOOP("Places the selected sketch on one of the global coordinate planes.\n"
                              "This will clear the AttachmentSupport property.");
    sWhatsThis = "Sketcher_ReorientSketch";
    sStatusTip = sToolTipText;
    sPixmap = "Sketcher_ReorientSketch";
}

void CmdSketcherReorientSketch::activated(int iMsg)
{
    Q_UNUSED(iMsg);
    Sketcher::SketchObject* sketch =
        Gui::Selection().getObjectsOfType<Sketcher::SketchObject>().front();
    // FreeCAD-CH (ops#252): detached with the new placement, in its transaction, once the
    // orientation is chosen. Before, the support was cleared here, outside any transaction, so a
    // cancel left the sketch detached and an undo didn't attach it again
    bool detach = false;
    if (sketch->AttachmentSupport.getValue()) {
        int ret = QMessageBox::question(
            Gui::getMainWindow(),
            qApp->translate("Sketcher_ReorientSketch", "Sketch Has Support"),
            qApp->translate("Sketcher_ReorientSketch",
                            "Sketch with a support face cannot be reoriented.\n"
                            "Detach it from the support?"),
            QMessageBox::Yes | QMessageBox::No);
        if (ret == QMessageBox::No)
            return;
        detach = true;
    }

    // ask user for orientation
    SketchOrientationDialog Dlg;

    if (Dlg.exec() != QDialog::Accepted)
        return;// canceled
    Base::Vector3d p = Dlg.Pos.getPosition();
    Base::Rotation r = Dlg.Pos.getRotation();

    // do the right view direction
    std::string camstring;
    switch (Dlg.DirType) {
        case 0:
            camstring = "#Inventor V2.1 ascii\\n"
                        "OrthographicCamera {\\n"
                        " viewportMapping ADJUST_CAMERA\\n"
                        "  position 0 0 87\\n"
                        "  orientation 0 0 1  0\\n"
                        "  nearDistance -112.88701\\n"
                        "  farDistance 287.28702\\n"
                        "  aspectRatio 1\\n"
                        "  focalDistance 87\\n"
                        "  height 143.52005 }";
            break;
        case 1:
            camstring = "#Inventor V2.1 ascii\\n"
                        "OrthographicCamera {\\n"
                        " viewportMapping ADJUST_CAMERA\\n"
                        "  position 0 0 -87\\n"
                        "  orientation -1 0 0  3.1415927\\n"
                        "  nearDistance -112.88701\\n"
                        "  farDistance 287.28702\\n "
                        "  aspectRatio 1\\n"
                        "  focalDistance 87\\n"
                        "  height 143.52005 }";
            break;
        case 2:
            camstring = "#Inventor V2.1 ascii\\n"
                        "OrthographicCamera {\\n"
                        " viewportMapping ADJUST_CAMERA\\n"
                        "  position 0 -87 0\\n"
                        "  orientation -1 0 0  4.712389\\n"
                        "  nearDistance -112.88701\\n"
                        "  farDistance 287.28702\\n"
                        "  aspectRatio 1\\n"
                        "  focalDistance 87\\n"
                        "  height 143.52005\\n\\n}";
            break;
        case 3:
            camstring = "#Inventor V2.1 ascii\\n"
                        "OrthographicCamera {\\n"
                        " viewportMapping ADJUST_CAMERA\\n"
                        "  position 0 87 0\\n"
                        "  orientation 0 0.70710683 0.70710683  3.1415927\\n"
                        "  nearDistance -112.88701\\n"
                        "  farDistance 287.28702\\n"
                        "  aspectRatio 1\\n"
                        "  focalDistance 87\\n"
                        "  height 143.52005\\n\\n}";
            break;
        case 4:
            camstring = "#Inventor V2.1 ascii\\n"
                        "OrthographicCamera {\\n"
                        " viewportMapping ADJUST_CAMERA\\n"
                        "  position 87 0 0\\n"
                        "  orientation 0.57735026 0.57735026 0.57735026  2.0943952\\n"
                        "  nearDistance -112.887\\n"
                        "  farDistance 287.28699\\n"
                        "  aspectRatio 1\\n"
                        "  focalDistance 87\\n"
                        "  height 143.52005\\n\\n}";
            break;
        case 5:
            camstring = "#Inventor V2.1 ascii\\n"
                        "OrthographicCamera {\\n"
                        " viewportMapping ADJUST_CAMERA\\n"
                        "  position -87 0 0\\n"
                        "  orientation -0.57735026 0.57735026 0.57735026  4.1887903\\n"
                        "  nearDistance -112.887\\n"
                        "  farDistance 287.28699\\n"
                        "  aspectRatio 1\\n"
                        "  focalDistance 87\\n"
                        "  height 143.52005\\n\\n}";
            break;
    }

    openCommand(QT_TRANSLATE_NOOP("Command", "Reorient sketch"));
    if (detach) {
        Gui::cmdAppObjectArgs(sketch, "AttachmentSupport = None");
    }
    Gui::cmdAppObjectArgs(
        sketch,
        "Placement = App.Placement(App.Vector(%f, %f, %f), App.Rotation(%f, %f, %f, %f))",
        p.x,
        p.y,
        p.z,
        r[0],
        r[1],
        r[2],
        r[3]);
    doCommand(Gui, "Gui.ActiveDocument.setEdit('%s')", sketch->getNameInDocument());
    commitCommand();
}

bool CmdSketcherReorientSketch::isActive()
{
    return Gui::Selection().countObjectsOfType<Sketcher::SketchObject>() == 1;
}

namespace
{
/// The objects' labels for a list to choose from; a label that more than one has gets the
/// object's name too, so the user can tell them apart (ops#252, as PartDesign's Move Feature)
QStringList labelsToChoose(const std::vector<App::DocumentObject*>& objs)
{
    std::map<std::string, int> count;
    for (auto obj : objs) {
        ++count[obj->Label.getStrValue()];
    }
    QStringList items;
    for (auto obj : objs) {
        QString text = QString::fromUtf8(obj->Label.getValue());
        if (count[obj->Label.getStrValue()] > 1) {
            text += QStringLiteral(" (%1)").arg(QString::fromLatin1(obj->getNameInDocument()));
        }
        items.push_back(text);
    }
    return items;
}

/// The row the user chose in a list dialog, or -1 when cancelled: by its row, not by its text,
/// which another row can have too (ops#252)
int chooseItem(const QString& title, const QString& label, const QStringList& items)
{
    QInputDialog dialog(Gui::getMainWindow(), Qt::MSWindowsFixedSizeDialogHint);
    dialog.setWindowTitle(title);
    dialog.setLabelText(label);
    dialog.setComboBoxItems(items);
    dialog.setComboBoxEditable(false);
    if (dialog.exec() != QDialog::Accepted) {
        return -1;
    }
    auto combo = dialog.findChild<QComboBox*>();
    return combo ? combo->currentIndex() : -1;
}

/// FreeCAD-CH (ops#640, rank 2): arms the Sketch plane field of the sketch dialog open now
/// (PartDesign's box, which Sketcher can't name: found by its object name, armed through its
/// property), as a click on it would. False if there is none.
bool armSketchPlaneField()
{
    auto dlg = qobject_cast<TaskDlgEditSketch*>(Gui::Control().activeDialog());
    if (!dlg) {
        return false;
    }
    // (ops#1419: with the card's form, which holds the fields the card laid out)
    for (QWidget* panel : Gui::ChShell::dialogWidgets(dlg->getDialogContent())) {
        if (auto field = panel->findChild<QWidget*>(QStringLiteral("fieldAttachmentSupport"))) {
            return field->setProperty("armed", true);
        }
    }
    return false;
}

/// A plane a sketch can lie on: a planar face, or an origin or datum plane.
bool isSketchPlane(App::DocumentObject* obj, const std::string& sub)
{
    if (!obj) {
        return false;
    }
    if (obj->isDerivedFrom<App::Plane>()) {
        return true;
    }
    const Part::TopoShape shape = Part::Feature::getTopoShape(
        obj,
        Part::ShapeOption::NeedSubElement | Part::ShapeOption::ResolveLink,
        sub.c_str()
    );
    return !shape.isNull() && shape.isPlanarFace();
}

/** FreeCAD-CH (ops#640, rank 2): Attach Sketch with Onshape's keymap, without the two lists. In
 * the sketch editor it arms the Sketch plane field. One sketch and one plane (a planar face, an
 * origin or datum plane) selected: the sketch goes on the plane (Flat face, from the Body's
 * origin) at once. The sketch alone: it opens with its Sketch plane field armed. False for
 * anything else, which goes on to the lists.
 */
bool attachSketchOnshape()
{
    Gui::Document* guiDocument = Gui::Application::Instance->activeDocument();
    if (guiDocument && dynamic_cast<ViewProviderSketch*>(guiDocument->getInEdit())) {
        return armSketchPlaneField();
    }

    Part2DObject* sketch = nullptr;
    App::DocumentObject* plane = nullptr;
    std::string planeSub;
    int references = 0;
    std::vector<Gui::SelectionObject> selected = Gui::Selection().getSelectionEx();
    for (auto& selection : selected) {
        App::DocumentObject* obj = selection.getObject();
        const std::vector<std::string>& subs = selection.getSubNames();
        if (obj && obj->isDerivedFrom<Part2DObject>() && subs.empty()) {
            if (sketch) {
                return false;  // which one is the lists' question
            }
            sketch = static_cast<Part2DObject*>(obj);
            continue;
        }
        if (subs.empty()) {
            ++references;
            plane = obj;
            planeSub.clear();
        }
        for (const auto& sub : subs) {
            ++references;
            plane = obj;
            planeSub = sub;
        }
    }
    if (!sketch || !sketch->getDocument()) {
        return false;
    }

    if (references == 0) {
        // The field is PartDesignGui's: without it the lists ask for the plane
        if (!TaskDlgEditSketch::hasContentFactories()) {
            return false;
        }
        Gui::Selection().clearSelection();
        Gui::Command::doCommand(
            Gui::Command::Gui,
            "Gui.getDocument('%s').setEdit('%s')",
            sketch->getDocument()->getName(),
            sketch->getNameInDocument()
        );
        armSketchPlaneField();
        return true;
    }
    if (references != 1 || plane == sketch || !isSketchPlane(plane, planeSub)) {
        return false;
    }
    if (plane->isDerivedFrom<App::Plane>()) {
        planeSub.clear();  // the plane whole, whatever part of it the pick named
    }
    // Only what the sketch may link as it is: its own Body's, from before it, or a studio
    // sibling's (the Sketch plane field's rule). Anything else would fail as a link out of the
    // allowed scope, or make the sketch depend on what comes after it
    if (Part::BodyBase* body = Part::BodyBase::findBodyOf(sketch)) {
        const bool own = body->hasObject(plane);
        if ((!own && !Part::BodyBase::isInOneStudio(sketch, plane))
            || (own && body->isAfter(plane, sketch))) {
            Gui::TranslatedUserWarning(
                sketch->getDocument()->Label.getStrValue(),
                qApp->translate("Sketcher_MapSketch", "Map sketch"),
                qApp->translate(
                    "Sketcher_MapSketch",
                    "Select a face or a plane of the sketch's part studio, from before the sketch."
                )
            );
            return true;
        }
    }
    if (const std::vector<App::DocumentObject*> input = plane->getOutListRecursive();
        std::ranges::find(input, sketch) != input.end()) {
        Gui::TranslatedUserWarning(
            sketch->getDocument()->Label.getStrValue(),
            qApp->translate("Sketcher_MapSketch", "Map sketch"),
            qApp->translate(
                "Sketcher_MapSketch",
                "The plane depends on the sketch. Circular dependencies are not allowed."
            )
        );
        return true;
    }

    App::PropertyLinkSubList support;
    support.setValue(plane, planeSub.empty() ? std::vector<std::string>() : std::vector<std::string> {planeSub});
    const std::string flatFace = AttachEngine::getModeName(mmFlatFace);
    const int tid =
        Gui::Command::openActiveDocumentCommand(QT_TRANSLATE_NOOP("Command", "Attach sketch"));
    // Another mode goes off first, so neither support is positioned in the other's mode
    if (flatFace != sketch->MapMode.getValueAsString()) {
        Gui::cmdAppObjectArgs(
            sketch, "MapMode = \"%s\"", AttachEngine::getModeName(mmDeactivated).c_str());
    }
    // A support picked here takes the Body's origin, as in TaskAttacher (ops#311)
    Gui::cmdAppObjectArgs(sketch, "MapOrigin = 'Body'");
    Gui::cmdAppObjectArgs(sketch, "AttachmentSupport = %s", support.getPyReprString().c_str());
    Gui::cmdAppObjectArgs(sketch, "MapMode = \"%s\"", flatFace.c_str());
    // The recompute is part of the step, so its undo puts the model back too
    Gui::Command::doCommand(Gui::Command::Gui, "App.activeDocument().recompute()");
    Gui::Command::commitCommand(tid);
    return true;
}
}  // namespace

DEF_STD_CMD_A(CmdSketcherMapSketch)

CmdSketcherMapSketch::CmdSketcherMapSketch()
    : Command("Sketcher_MapSketch")
{
    sAppModule = "Sketcher";
    sGroup = "Sketcher";
    sMenuText = QT_TR_NOOP("Attach Sketch");
    sToolTipText = QT_TR_NOOP(
        "Attaches a sketch to the selected geometry element");
    sWhatsThis = "Sketcher_MapSketch";
    sStatusTip = sToolTipText;
    sPixmap = "Sketcher_MapSketch";
}

void CmdSketcherMapSketch::activated(int iMsg)
{
    Q_UNUSED(iMsg);
    QString msg_str;
    // FreeCAD-CH (ops#640, rank 2): Onshape's keymap takes a plane in the Sketch plane field
    if (Gui::ForkKeymap::isOnshape() && attachSketchOnshape()) {
        return;
    }
    try {
        Attacher::eMapMode suggMapMode;
        std::vector<Attacher::eMapMode> validModes;

        // check that selection is valid for at least some mapping mode.
        Attacher::SuggestResult::eSuggestResult msgid = Attacher::SuggestResult::srOK;
        suggMapMode = SuggestAutoMapMode(&msgid, &msg_str, &validModes);
        bool sketchInSelection = false;
        std::vector<App::DocumentObject*> selectedSketches = Gui::Selection()
                .getObjectsOfType(Part::Part2DObject::getClassTypeId());
        App::Document* doc = App::GetApplication().getActiveDocument();
        std::vector<App::DocumentObject*> sketches =
            doc->getObjectsOfType(Part::Part2DObject::getClassTypeId());

        /** remove any sketches that are in the current selection to avoid
         *  the case where the user attaches the sketch to itself issue #17629
         *  circular dependency check happens later, but a sketch does not appear
         *  in its own outlist, so we remove it from the dialog list proactively
         *  rather than wait and generate an error after the fact.
         */
        const auto newEnd = std::ranges::remove_if(sketches,
            [&selectedSketches, &sketchInSelection](App::DocumentObject* obj) {
                if (const auto sketch = dynamic_cast<Part::Part2DObject*>(obj);
                    sketch && std::ranges::find(selectedSketches, sketch) != selectedSketches.end()) {
                    sketchInSelection = true;
                    return true;
                }
                return false;
            }).begin();
        sketches.erase(newEnd, sketches.end());

        if (sketches.empty()) {
            Gui::TranslatedUserWarning(
                doc->Label.getStrValue(),
                qApp->translate("Sketcher_MapSketch", "No sketch found"),
                sketchInSelection
                ? qApp->translate("Sketcher_MapSketch", "Cannot attach sketch to itself!")
                : qApp->translate("Sketcher_MapSketch", "The document does not contain a sketch"));

            return;
        }
        std::sort(sketches.begin(), sketches.end(), [](const auto &a, const auto &b) {
            return QString::fromUtf8(a->Label.getValue()) < QString::fromUtf8(b->Label.getValue());
        });

        // FreeCAD-CH (ops#252): the sketch goes by the chosen row; by the label's text, the first
        // of two sketches with one label was taken
        int index = chooseItem(
            qApp->translate("Sketcher_MapSketch", "Select Sketch"),
            sketchInSelection
            ? qApp->translate("Sketcher_MapSketch",
                "Select a sketch (some sketches not shown to prevent a circular dependency)")
            : qApp->translate("Sketcher_MapSketch", "Select a sketch from the list"),
            labelsToChoose(sketches));
        if (index < 0 || index >= static_cast<int>(sketches.size()))
            return;
        Part2DObject* sketch = static_cast<Part2DObject*>(sketches[index]);

        // check circular dependency
        std::vector<Gui::SelectionObject> selobjs = Gui::Selection().getSelectionEx();
        for (size_t i = 0; i < selobjs.size(); ++i) {
            App::DocumentObject* part = static_cast<Part::Feature*>(selobjs[i].getObject());
            if (!part) {
                assert(0);
                throw Base::ValueError(
                    "Unexpected null pointer in CmdSketcherMapSketch::activated");
            }
            if (std::vector<App::DocumentObject*> input = part->getOutListRecursive();
                std::ranges::find(input, sketch) != input.end()) {
                throw ExceptionWrongInput(
                    QT_TR_NOOP("Some of the selected objects depend on the sketch to be mapped. "
                               "Circular dependencies are not allowed."));
            }
        }

        // Ask for a new mode.
        // outline:
        //  * find out the modes that are compatible with selection.
        //  * Test if current mode is OK.
        //  * fill in the dialog
        //  * execute the dialog
        //  * collect dialog result
        //  * action

        bool bAttach = true;
        bool bCurIncompatible = false;
        // * find out the modes that are compatible with selection.
        const auto  curMapMode = eMapMode(sketch->MapMode.getValue());
        // * Test if current mode is OK.
        if (std::ranges::find(validModes, curMapMode) == validModes.end())
            bCurIncompatible = true;

        // * fill in the dialog
        validModes.insert(validModes.begin(), Attacher::mmDeactivated);
        if (bCurIncompatible)
            validModes.push_back(curMapMode);
        bool ok;
        QStringList items;
        items.push_back(QObject::tr("Do not attach"));
        int iSugg = 0;// index of the auto-suggested mode in the list of valid modes
        int iCurr = 0;// index of current mode in the list of valid modes
        for (size_t i = 0; i < validModes.size(); ++i) {
            // Get the 2-element vector of caption, tooltip -- this class cannot use the tooltip,
            // so it is just ignored.
            auto uiStrings =
                AttacherGui::getUIStrings(AttachEnginePlane::getClassTypeId(), validModes[i]);
            items.push_back(uiStrings[0]);
            if (validModes[i] == curMapMode) {
                iCurr = items.size() - 1;
                items.back().append(
                    bCurIncompatible
                        ? qApp->translate("Sketcher_MapSketch", " (incompatible with selection)")
                        : qApp->translate("Sketcher_MapSketch", " (current)"));
            }
            if (validModes[i] == suggMapMode) {
                iSugg = items.size() - 1;
                if (iSugg == 1) {
                    iSugg = 0;// redirect deactivate to detach
                }
                else {
                    items.back().append(qApp->translate("Sketcher_MapSketch", " (suggested)"));
                }
            }
        }
        // * execute the dialog
        QString text = QInputDialog::getItem(
            Gui::getMainWindow(),
            qApp->translate("Sketcher_MapSketch", "Sketch Attachment"),
            bCurIncompatible
                ? qApp->translate(
                    "Sketcher_MapSketch",
                    "Current attachment mode is incompatible with the new selection.\n"
                    "Select the method to attach this sketch to selected objects.")
                : qApp->translate("Sketcher_MapSketch",
                                  "Select the method to attach this sketch to selected objects."),
            items,
            bCurIncompatible ? iSugg : iCurr,
            false,
            &ok,
            Qt::MSWindowsFixedSizeDialogHint);
        // * collect dialog result
        if (!ok)
            return;
        index = items.indexOf(text);
        if (index == 0) {
            bAttach = false;
            suggMapMode = Attacher::mmDeactivated;
        }
        else {
            bAttach = true;
            suggMapMode = validModes[index - 1];
        }

        // * action
        if (bAttach) {
            App::PropertyLinkSubList support;
            Gui::Selection().getAsPropertyLinkSubList(support);
            std::string supportString = support.getPyReprString();

            openCommand(QT_TRANSLATE_NOOP("Command", "Attach sketch"));
            Gui::cmdAppObjectArgs(
                sketch, "MapMode = \"%s\"", AttachEngine::getModeName(suggMapMode).c_str());
            Gui::cmdAppObjectArgs(sketch, "AttachmentSupport = %s", supportString.c_str());
            // FreeCAD-CH (ops#311): a support picked here takes the Body's origin, as in
            // TaskAttacher
            Gui::cmdAppObjectArgs(sketch, "MapOrigin = 'Body'");
            // commitCommand();
            commitCommand();
            doCommand(Gui, "App.activeDocument().recompute()");
        }
        else {
            openCommand(QT_TRANSLATE_NOOP("Command", "Detach sketch"));
            Gui::cmdAppObjectArgs(
                sketch, "MapMode = \"%s\"", AttachEngine::getModeName(suggMapMode).c_str());
            Gui::cmdAppObjectArgs(sketch, "AttachmentSupport = None");
            // commitCommand();
            commitCommand();
            doCommand(Gui, "App.activeDocument().recompute()");
        }
    }
    catch (ExceptionWrongInput& e) {
        Gui::TranslatedUserWarning(getActiveGuiDocument(),
                                   qApp->translate("Sketcher_MapSketch", "Map sketch"),
                                   qApp->translate("Sketcher_MapSketch",
                                                   "Can't map a sketch to support:\n"
                                                   "%1")
                                       .arg(e.ErrMsg.length() ? e.ErrMsg : msg_str));
    }
}

bool CmdSketcherMapSketch::isActive()
{
    // FreeCAD-CH (ops#640, rank 2): in the sketch editor it arms the Sketch plane field
    if (Gui::ForkKeymap::isOnshape() && isSketchInEdit(getActiveGuiDocument())) {
        return true;
    }
    App::Document* doc = App::GetApplication().getActiveDocument();
    std::vector<Gui::SelectionObject> selobjs = Gui::Selection().getSelectionEx();
    return doc && doc->countObjectsOfType<Part::Part2DObject>() > 0 && !selobjs.empty();
}

DEF_STD_CMD_A(CmdSketcherViewSketch)

CmdSketcherViewSketch::CmdSketcherViewSketch()
    : Command("Sketcher_ViewSketch")
{
    sAppModule = "Sketcher";
    sGroup = "Sketcher";
    sMenuText = QT_TR_NOOP("Align View to Sketch");
    sToolTipText = QT_TR_NOOP("Aligns the camera orientation perpendicular to the active sketch plane");
    sWhatsThis = "Sketcher_ViewSketch";
    sStatusTip = sToolTipText;
    sPixmap = "Sketcher_ViewSketch";
    sAccel = "Q, P";
    eType = 0;
}

void CmdSketcherViewSketch::activated(int iMsg)
{
    Q_UNUSED(iMsg);

    if (Gui::Application::Instance->isInEdit(getActiveGuiDocument())) {
        runCommand(Gui,
                   "Gui.ActiveDocument.ActiveView.setCameraOrientation("
                   "App.Placement(Gui.ActiveDocument.EditingTransform).Rotation.Q)");
    }
}

bool CmdSketcherViewSketch::isActive()
{
    return isSketchInEdit(getActiveGuiDocument());
}

// FreeCAD-CH (ops#1397, GUI V4): Onshape leaves the camera where it is on sketch entry (Ward,
// 12-11, question 5) and turns it from the sketch's right-click menu instead: View normal to
// sketch, in the 3D view's menu on a sketch pick and on the sketch's Features-list row (both under
// the Onshape keymap only). It looks along the sketch's normal (the camera's orientation is the sketch's global rotation, as
// Sketcher_ViewSketch's in edit) and fits the sketch, with or without the sketch in edit.
namespace
{

/// The one sketch the selection is in (whole or by its elements) and its global placement
/// along the selection's path; nullptr when the selection holds anything else.
Sketcher::SketchObject* selectedSketch(Base::Placement& placement)
{
    Sketcher::SketchObject* found = nullptr;
    for (const auto& sel : Gui::Selection().getSelection(nullptr, Gui::ResolveMode::NoResolve)) {
        if (!sel.pObject) {
            return nullptr;
        }
        const std::string sub = sel.SubName ? sel.SubName : "";
        auto sketch = freecad_cast<Sketcher::SketchObject*>(sel.pObject->getSubObject(sub.c_str()));
        if (!sketch || (found && found != sketch)) {
            return nullptr;
        }
        if (!found) {
            found = sketch;
            placement = sel.pObject == sketch
                ? App::GeoFeature::getGlobalPlacement(sketch)
                : App::GeoFeature::getGlobalPlacement(sketch, sel.pObject, sub);
        }
    }
    return found;
}

/// Turns the viewer to look along the sketch's normal and fits the sketch, at once (the turn
/// and the fit would each start an animation, and the second stops the first mid-turn).
void viewNormalToSketch(Gui::View3DInventorViewer* viewer,
                        Sketcher::SketchObject* sketch,
                        const Base::Placement& placement)
{
    SoCamera* camera = viewer->getSoRenderManager()->getCamera();
    if (!camera) {
        return;
    }
    // Animation off for the turn and the fit, and back as it was even if either throws
    struct AnimationOff
    {
        Gui::View3DInventorViewer* viewer;
        bool animated;
        explicit AnimationOff(Gui::View3DInventorViewer* v)
            : viewer(v)
            , animated(v->isAnimationEnabled())
        {
            viewer->setAnimationEnabled(false);
        }
        ~AnimationOff()
        {
            viewer->setAnimationEnabled(animated);
        }
        AnimationOff(const AnimationOff&) = delete;
        AnimationOff& operator=(const AnimationOff&) = delete;
    } animationOff(viewer);
    // As Sketcher's edit entry with OrientViewOnEdit: the focal point on the sketch's origin, then
    // the turn about it
    SbVec3f direction;
    camera->orientation.getValue().multVec(SbVec3f(0, 0, -1), direction);
    const Base::Vector3d origin = placement.getPosition();
    camera->position.setValue(
        SbVec3f(float(origin.x), float(origin.y), float(origin.z))
        - camera->focalDistance.getValue() * direction
    );
    const Base::Rotation& rotation = placement.getRotation();
    viewer->setCameraOrientation(
        SbRotation(float(rotation[0]), float(rotation[1]), float(rotation[2]), float(rotation[3]))
    );
    if (sketch->Geometry.getSize() > 0 || sketch->ExternalGeometry.getSize() > 0) {
        viewer->viewObjects({App::SubObjectT(sketch, "")});
    }
}

}  // namespace

DEF_STD_CMD_A(CmdSketcherViewSketchNormal)

CmdSketcherViewSketchNormal::CmdSketcherViewSketchNormal()
    : Command("Sketcher_ViewSketchNormal")
{
    sAppModule = "Sketcher";
    sGroup = "Sketcher";
    sMenuText = QT_TR_NOOP("View normal to sketch");
    sToolTipText = QT_TR_NOOP("Turns the view normal to the selected sketch and fits it");
    sWhatsThis = "Sketcher_ViewSketchNormal";
    sStatusTip = sToolTipText;
    sPixmap = "Sketcher_ViewSketch";
    eType = Alter3DView;
}

void CmdSketcherViewSketchNormal::activated(int iMsg)
{
    Q_UNUSED(iMsg);
    auto view = qobject_cast<Gui::View3DInventor*>(Gui::Application::Instance->activeView());
    if (!view || !view->getViewer()) {
        return;
    }
    Base::Placement placement;
    Sketcher::SketchObject* sketch = selectedSketch(placement);
    Gui::Document* guiDoc = getActiveGuiDocument();
    auto inEdit = guiDoc ? dynamic_cast<ViewProviderSketch*>(guiDoc->getInEdit()) : nullptr;
    if (inEdit && (!sketch || inEdit->getSketchObject() == sketch)) {
        // in edit (a link's sketch too): the editing transform, as Sketcher_ViewSketch
        sketch = inEdit->getSketchObject();
        placement = Base::Placement(guiDoc->getEditingTransform());
    }
    if (sketch) {
        viewNormalToSketch(view->getViewer(), sketch, placement);
    }
}

bool CmdSketcherViewSketchNormal::isActive()
{
    if (!qobject_cast<Gui::View3DInventor*>(Gui::Application::Instance->activeView())) {
        return false;
    }
    // Edit first: the selection walk copies the whole selection (thousands of elements after a
    // box select in edit) and this runs on every command poll
    if (isSketchInEdit(getActiveGuiDocument())) {
        return true;
    }
    Base::Placement placement;
    return selectedSketch(placement) != nullptr;
}

// FreeCAD-CH (ops#644): Onshape's repair of a missing sketch reference from inside the sketch: each
// reference with a closest match takes it (a missing one its first candidate, a guessed one is
// accepted), in one undo step. The References dialog (Repair References in the tree's menu) still
// lists every candidate.
// Where no reference is left to match, it accepts the lines a recompute turned to a guessed side
// (ops#1455, ops#1486; SketchObject::getTurnedConstraints()), and only those the status line names: it
// offers one of the two at a time, and neither beside a conflict or a failed solve.
DEF_STD_CMD_A(CmdSketcherUseClosestReferenceMatches)

CmdSketcherUseClosestReferenceMatches::CmdSketcherUseClosestReferenceMatches()
    : Command("Sketcher_UseClosestReferenceMatches")
{
    sAppModule = "Sketcher";
    sGroup = "Sketcher";
    sMenuText = QT_TR_NOOP("Use Closest Reference Matches");
    sToolTipText = QT_TR_NOOP("Each missing reference of the sketch takes its closest match, and "
                              "a guessed one is accepted as it stands. With none left, the "
                              "lines that turned are accepted as they run");
    sWhatsThis = "Sketcher_UseClosestReferenceMatches";
    sStatusTip = sToolTipText;
    eType = ForEdit;
}

void CmdSketcherUseClosestReferenceMatches::activated(int iMsg)
{
    Q_UNUSED(iMsg);
    auto* vp = dynamic_cast<ViewProviderSketch*>(getActiveGuiDocument()->getInEdit());
    if (!vp) {
        return;
    }
    Sketcher::SketchObject* sketch = vp->getSketchObject();
    std::vector<App::ReferenceRow> rows = referencesToMatch(sketch);
    const std::vector<int> turned = rows.empty() ? vp->turnedToAccept()
                                                 : std::vector<int>();
    if (rows.empty() && turned.empty()) {
        return;
    }

    openCommand(rows.empty() ? QT_TRANSLATE_NOOP("Command", "Accept turned lines")
                             : QT_TRANSLATE_NOOP("Command", "Use closest reference matches"));
    try {
        if (!turned.empty()) {
            std::string indices;
            for (int index : turned) {
                indices += (indices.empty() ? "" : ", ") + std::to_string(index);
            }
            Gui::cmdAppObjectArgs(sketch, "acceptTurnedConstraints([%s])", indices);
        }
        for (const App::ReferenceRow& row : rows) {
            // the rows name the sketch's own properties
            auto* prop = const_cast<App::PropertyLinkBase*>(row.prop);
            if (row.status == "guessed") {
                App::acceptReference(prop, row.localIndex);
            }
            else {
                App::repairReference(prop, row.localIndex, row.candidates.front().index);
            }
        }
    }
    catch (const Base::Exception& e) {
        abortCommand();
        Gui::TranslatedUserError(sketch,
                                 QObject::tr("Reference not repaired"),
                                 QString::fromStdString(e.what()));
        return;
    }
    // in the same step: a matched reference can end the mark of a turned line, which Undo brings back
    try {
        doCommand(Gui, "App.activeDocument().recompute()");
    }
    catch (...) {
        commitCommand();  // the step holds what was accepted; the error is told as ever
        throw;
    }
    commitCommand();
}

bool CmdSketcherUseClosestReferenceMatches::isActive()
{
    return isSketchInEdit(getActiveGuiDocument());
}

DEF_STD_CMD_A(CmdSketcherValidateSketch)

CmdSketcherValidateSketch::CmdSketcherValidateSketch()
    : Command("Sketcher_ValidateSketch")
{
    sAppModule = "Sketcher";
    sGroup = "Sketcher";
    sMenuText = QT_TR_NOOP("Validate Sketch");
    sToolTipText = QT_TR_NOOP("Validates a sketch by checking for missing coincidences,\n"
                              "invalid constraints, and degenerate geometry");
    sWhatsThis = "Sketcher_ValidateSketch";
    sStatusTip = sToolTipText;
    eType = 0;
    sPixmap = "Sketcher_ValidateSketch";
}

void CmdSketcherValidateSketch::activated(int iMsg)
{
    Q_UNUSED(iMsg);
    std::vector<Gui::SelectionObject> selection =
        getSelection().getSelectionEx(nullptr, Sketcher::SketchObject::getClassTypeId());
    if (selection.size() != 1) {
        wrongPick(
            getActiveGuiDocument(),
            qApp->translate("CmdSketcherValidateSketch", "Wrong selection"),
            qApp->translate("CmdSketcherValidateSketch", "Select only 1 sketch."));
        return;
    }

    Sketcher::SketchObject* Obj = static_cast<Sketcher::SketchObject*>(selection[0].getObject());
    Gui::Control().showDialog(new TaskSketcherValidation(Obj));
}

bool CmdSketcherValidateSketch::isActive()
{
    if (Gui::Control().activeDialog())
        return false;
    return Gui::Selection().countObjectsOfType<Sketcher::SketchObject>() == 1;
}

DEF_STD_CMD_A(CmdSketcherMirrorSketch)

CmdSketcherMirrorSketch::CmdSketcherMirrorSketch()
    : Command("Sketcher_MirrorSketch")
{
    sAppModule = "Sketcher";
    sGroup = "Sketcher";
    sMenuText = QT_TR_NOOP("Mirror Sketch");
    sToolTipText = QT_TR_NOOP("Creates a new mirrored sketch for each selected sketch\n"
                              "by using the X or Y axes, or the origin point,\n"
                              "as mirroring reference");
    sWhatsThis = "Sketcher_MirrorSketch";
    sStatusTip = sToolTipText;
    eType = 0;
    sPixmap = "Sketcher_MirrorSketch";
}

void CmdSketcherMirrorSketch::activated(int iMsg)
{
    Q_UNUSED(iMsg);
    std::vector<Gui::SelectionObject> selection =
        getSelection().getSelectionEx(nullptr, Sketcher::SketchObject::getClassTypeId());
    if (selection.empty()) {
        wrongPick(
            getActiveGuiDocument(),
            qApp->translate("CmdSketcherMirrorSketch", "Wrong selection"),
            qApp->translate("CmdSketcherMirrorSketch", "Select at least 1 sketch"));
        return;
    }

    int refgeoid = -1;
    Sketcher::PointPos refposid = Sketcher::PointPos::none;
    // Ask the user the type of mirroring
    SketchMirrorDialog smd;
    if (smd.exec() != QDialog::Accepted)
        return;

    refgeoid = smd.RefGeoid;
    refposid = smd.RefPosid;

    App::Document* doc = App::GetApplication().getActiveDocument();
    openCommand(QT_TRANSLATE_NOOP("Command", "Create a mirrored sketch for each selected sketch"));

    for (std::vector<Gui::SelectionObject>::const_iterator it = selection.begin();
         it != selection.end();
         ++it) {
        // create Sketch
        std::string FeatName = getUniqueObjectName("MirroredSketch");
        doCommand(Doc,
                  "App.activeDocument().addObject('Sketcher::SketchObject', '%s')",
                  FeatName.c_str());
        Sketcher::SketchObject* mirrorsketch =
            static_cast<Sketcher::SketchObject*>(doc->getObject(FeatName.c_str()));

        const Sketcher::SketchObject* Obj =
            static_cast<const Sketcher::SketchObject*>((*it).getObject());
        Base::Placement pl = Obj->Placement.getValue();
        Base::Vector3d p = pl.getPosition();
        Base::Rotation r = pl.getRotation();

        doCommand(Doc,
                  "App.activeDocument().%s.Placement = App.Placement(App.Vector(%f, %f, %f), "
                  "App.Rotation(%f, %f, %f, %f))",
                  FeatName.c_str(),
                  p.x,
                  p.y,
                  p.z,
                  r[0],
                  r[1],
                  r[2],
                  r[3]);

        Sketcher::SketchObject* tempsketch = new Sketcher::SketchObject();
        int addedGeometries = tempsketch->addGeometry(Obj->getInternalGeometry());
        int addedConstraints = tempsketch->addConstraints(Obj->Constraints.getValues());

        std::vector<int> geoIdList;

        for (int i = 0; i <= addedGeometries; i++)
            geoIdList.push_back(i);

        tempsketch->addSymmetric(geoIdList, refgeoid, refposid);

        std::vector<Part::Geometry*> tempgeo = tempsketch->getInternalGeometry();
        std::vector<Sketcher::Constraint*> tempconstr = tempsketch->Constraints.getValues();

        // If value of addedGeometries or addedConstraints is -1, it gets added to vector begin
        // iterator and that is invalid
        std::vector<Part::Geometry*> mirrorgeo(tempgeo.begin() + (addedGeometries + 1),
                                               tempgeo.end());
        std::vector<Sketcher::Constraint*> mirrorconstr(tempconstr.begin() + (addedConstraints + 1),
                                                        tempconstr.end());

        // FreeCAD-CH (ops#252): only the mirrored geometry's GeoIds move, in every element; the
        // test was `||` (any GeoId but GeoUndef, the axes too) and read First to Third only.
        // addSymmetric names only the mirrored geometry, so this changes no result today
        for (auto* constr : mirrorconstr) {
            for (size_t i = 0; i < constr->getElementsSize(); ++i) {
                const int geoId = constr->getGeoId(i);
                if (geoId >= 0) {
                    constr->setGeoId(i, geoId - (addedGeometries + 1));
                }
            }
        }

        mirrorsketch->addGeometry(mirrorgeo);
        mirrorsketch->addConstraints(mirrorconstr);
        delete tempsketch;
    }

    commitCommand();
    doCommand(Gui, "App.activeDocument().recompute()");
}

bool CmdSketcherMirrorSketch::isActive()
{
    return Gui::Selection().countObjectsOfType<Sketcher::SketchObject>() > 0;
}

// Private helpers for CmdSketcherMergeSketches::activated()
namespace {

    // Import the external geometries of srcSketches into dstSketch, and build for each source a
    // mapping: srcGeoId -> dstGeoId.
    //
    // Rules (FreeCAD-CH, ops#248):
    //   - An external object out of scope for dstSketch is not imported; its geometries map to
    //     GeoUndef
    //   - A link keeps its type (projection, intersection or both); links of several sources to
    //     the same element give one link with every type they ask for
    //   - A source geometry maps to a dstSketch geometry of the same link and the same kind (a
    //     projection to one the projection gave, an intersection to one the intersection gave)
    //     with the same shape, never by position. No match maps to GeoUndef, and the constraints
    //     on it are skipped. Shapes are compared in sketch coordinates: a source in another
    //     plane finds no match for a geometry that lands elsewhere there
    //   - All links are added before any mapping is made, so that no later addition changes a
    //     geometry an earlier mapping uses
    //   - A dstSketch geometry paired with a defining source geometry is defining; a link is
    //     frozen when it is in every source that links it and its frozen geometries all paired,
    //     else it follows the model, with a message (ops#261)
    //
    std::vector<std::map<int, int>> importExternalGeometry(
        const std::vector<const Sketcher::SketchObject*>& srcSketches,
        Sketcher::SketchObject* dstSketch)
    {
        // helper: check if the external object is in scope for dstSketch
        auto isExternalObjectInScope =
            [&](const App::DocumentObject* srcExtObj) -> bool {
            if (dstSketch->getDocument() != srcExtObj->getDocument()) {
                return false; // different documents, not in scope
            }
            auto dstBody = Part::BodyBase::findBodyOf(dstSketch);
            auto srcBody = Part::BodyBase::findBodyOf(srcExtObj);
            if (dstBody != srcBody) {
                return false; // different bodies, not in scope
            }
            return true; // in scope
        };

        // helper: print a warning for a source's external geometry that has no match
        auto printSkipped = [](const QString& element, const QString& srcName, const QString& label) {
            QString msg = label.isEmpty()
                ? qApp->translate(
                      "CmdSketcherMergeSketches",
                      "External geometry %1 of '%2' has no match in the merged sketch.\n")
                      .arg(element, srcName)
                : qApp->translate(
                      "CmdSketcherMergeSketches",
                      "External geometry %1 of '%2' (%3) has no match in the merged sketch.\n")
                      .arg(element, srcName, label);
            Base::Console().warning(msg.toUtf8().constData());
        };

        // helper: srcSketch's subNames, a mapped name with its element (FreeCAD-CH, ops#629): the
        // mapped name alone (the old suffix stripped) gave the add a missing reference, so every
        // link to a named element, a Part primitive's (C2's MLN names) or a feature's, was lost
        auto getExtSubs = [](const Sketcher::SketchObject* srcSketch) {
            return srcSketch->ExternalGeometry.getSubValues(true);
        };

        // helper: the Ids of dstSketch's external geometries (not the axes)
        auto dstGeometryIds = [&]() {
            std::set<long> ids;
            const auto& geos = dstSketch->getExternalGeometry();
            for (size_t k = 2; k < geos.size(); ++k) {
                ids.insert(Sketcher::GeometryFacade::getId(geos[k]));
            }
            return ids;
        };

        // --- 1) the links to add, in the order the sources give them, and their types ---

        struct Link
        {
            App::DocumentObject* obj;
            std::string sub;
            bool projection;
            bool intersection;
            // the Ids of the dst geometries that each add gave
            std::set<long> projectionIds;
            std::set<long> intersectionIds;
            // Object.Element, for messages
            std::string label;
        };
        std::vector<Link> links;
        // per source, per ExternalGeometry entry: its index in links, or -1 (out of scope)
        std::vector<std::vector<int>> entryLinks(srcSketches.size());

        for (size_t s = 0; s < srcSketches.size(); ++s) {
            const auto* srcSketch = srcSketches[s];
            const auto& srcExtObjs = srcSketch->ExternalGeometry.getValues();
            const auto srcExtSubs = getExtSubs(srcSketch);
            const auto& srcOldSubs = srcSketch->ExternalGeometry.getSubValues(false);

            for (size_t i = 0; i < srcExtObjs.size() && i < srcExtSubs.size(); ++i) {
                auto* srcExtObj = srcExtObjs[i];
                const auto& srcExtSub = srcExtSubs[i];

                if (!isExternalObjectInScope(srcExtObj)) {
                    QString msg = qApp->translate(
                        "CmdSketcherMergeSketches",
                        "External geometry '%1' is out of scope:\n")
                        .arg(QString::fromStdString(
                            std::string(srcExtObj->getNameInDocument()) + "." + srcOldSubs[i]));
                    Base::Console().message(msg.toUtf8().constData());
                    entryLinks[s].push_back(-1);
                    continue;
                }

                // the kind alone: a merged link is the user's (ops#634)
                const long type = Sketcher::SketchObject::externalKind(
                    srcSketch->externalType(static_cast<int>(i)));
                bool projection = type != static_cast<int>(Sketcher::ExtType::Intersection);
                bool intersection = type != static_cast<int>(Sketcher::ExtType::Projection);
                auto it = std::ranges::find_if(links, [&](const Link& link) {
                    return link.obj == srcExtObj && link.sub == srcExtSub;
                });
                if (it == links.end()) {
                    links.push_back({srcExtObj, srcExtSub, false, false, {}, {},
                                     std::string(srcExtObj->getNameInDocument()) + "."
                                         + srcOldSubs[i]});
                    it = std::prev(links.end());
                }
                it->projection = it->projection || projection;
                it->intersection = it->intersection || intersection;
                entryLinks[s].push_back(static_cast<int>(it - links.begin()));
            }
        }

        // --- 2) add them to dst, and note which geometries each add gave; a failed add gives
        //        none, so its source geometries find no match ---

        // the Ids an add gave: the new ones (the projection is added first, so an intersection
        // added to it keeps the projection's Ids on the projection's geometries)
        auto addAndCollect = [&](const Link& link, bool intersection, std::set<long>& ids) {
            auto before = dstGeometryIds();
            if (dstSketch->addExternal(link.obj, link.sub.c_str(), false, intersection) < 0) {
                return;
            }
            for (long id : dstGeometryIds()) {
                if (!before.count(id)) {
                    ids.insert(id);
                }
            }
        };
        for (auto& link : links) {
            if (link.projection) {
                addAndCollect(link, false, link.projectionIds);
            }
            if (link.intersection) {
                addAndCollect(link, true, link.intersectionIds);
            }
        }

        // --- 3) map each source geometry to a dst geometry of its link and kind, by shape ---

        const auto& dstGeos = dstSketch->getExternalGeometry();
        std::vector<std::map<int, int>> maps(srcSketches.size());
        for (size_t s = 0; s < srcSketches.size(); ++s) {
            const auto* srcSketch = srcSketches[s];
            auto& extGeoIdMap = maps[s];
            const QString srcName = QString::fromUtf8(srcSketch->getNameInDocument());

            // the geometries a constraint of the source uses
            std::set<int> used;
            for (const auto* constraint : srcSketch->Constraints.getValues()) {
                for (size_t e = 0; e < constraint->getElementsSize(); ++e) {
                    used.insert(constraint->getGeoId(e));
                }
            }

            // the candidates for each source geometry Id: the Ids its link's adds of its kinds
            // gave. An Id that two entries claim has none (ops#267)
            struct Candidates
            {
                const Link* link = nullptr;
                bool projection = false;
                bool intersection = false;
            };
            std::map<long, Candidates> candidatesOf;
            std::set<long> claimedTwice;
            for (size_t i = 0; i < entryLinks[s].size(); ++i) {
                if (entryLinks[s][i] < 0) {
                    continue;
                }
                const auto& link = links[entryLinks[s][i]];
                const long type = Sketcher::SketchObject::externalKind(
                    srcSketch->externalType(static_cast<int>(i)));
                Candidates candidates {&link,
                                       type != static_cast<int>(Sketcher::ExtType::Intersection),
                                       type != static_cast<int>(Sketcher::ExtType::Projection)};
                for (long id : srcSketch->externalGeometryIds(static_cast<int>(i))) {
                    if (!candidatesOf.emplace(id, candidates).second) {
                        claimedTwice.insert(id);
                    }
                }
            }
            for (long id : claimedTwice) {
                candidatesOf.erase(id);
            }

            std::set<int> taken;
            int srcGeoId = 0;
            for (const auto* geo : srcSketch->getExternalGeometry()) {
                --srcGeoId;
                if (srcGeoId > Sketcher::GeoEnum::RefExt) {
                    extGeoIdMap[srcGeoId] = srcGeoId; // the H/V axes
                    continue;
                }
                extGeoIdMap[srcGeoId] = Sketcher::GeoEnum::GeoUndef;
                // the name the user sees: GeoId -3 is ExternalEdge1
                const QString element =
                    QStringLiteral("ExternalEdge%1").arg(Sketcher::GeoEnum::RefExt + 1 - srcGeoId);
                const auto egf = Sketcher::ExternalGeometryFacade::getFacade(geo);
                auto found = candidatesOf.find(Sketcher::GeometryFacade::getId(geo));
                if (found != candidatesOf.end()) {
                    auto candidates = found->second;
                    // a geometry of a link of both kinds pairs only with its own kind, when it
                    // says which (ops#264); one saved before doesn't
                    const bool isProjection =
                        egf->testFlag(Sketcher::ExternalGeometryExtension::Projection);
                    const bool isIntersection =
                        egf->testFlag(Sketcher::ExternalGeometryExtension::Intersection);
                    if (candidates.projection && candidates.intersection
                        && isProjection != isIntersection) {
                        candidates.projection = isProjection;
                        candidates.intersection = isIntersection;
                    }
                    // the first free dst geometry of a kind with the same shape: within one
                    // kind, equal candidates are the same geometry
                    auto firstMatch = [&](const std::set<long>& ids) {
                        int dstGeoId = 0;
                        for (const auto* dstGeo : dstGeos) {
                            --dstGeoId;
                            if (dstGeoId > Sketcher::GeoEnum::RefExt || taken.count(dstGeoId)
                                || !ids.count(Sketcher::GeometryFacade::getId(dstGeo))) {
                                continue;
                            }
                            if (geo->isSame(*dstGeo, Precision::Confusion(), Precision::Angular())) {
                                return dstGeoId;
                            }
                        }
                        return int(Sketcher::GeoEnum::GeoUndef);
                    };
                    const int projectionMatch = candidates.projection
                        ? firstMatch(candidates.link->projectionIds)
                        : int(Sketcher::GeoEnum::GeoUndef);
                    const int intersectionMatch = candidates.intersection
                        ? firstMatch(candidates.link->intersectionIds)
                        : int(Sketcher::GeoEnum::GeoUndef);
                    const int match = projectionMatch != Sketcher::GeoEnum::GeoUndef
                        ? projectionMatch
                        : intersectionMatch;
                    if (projectionMatch != Sketcher::GeoEnum::GeoUndef
                        && intersectionMatch != Sketcher::GeoEnum::GeoUndef) {
                        // the same shape from both kinds, and nothing says which this is: the
                        // projection, as before; the two can part when the model changes
                        QString msg = qApp->translate(
                            "CmdSketcherMergeSketches",
                            "External geometry %1 of '%2' (%3) has the shape of both the "
                            "projection and the intersection of its link, and nothing says which "
                            "it is: it is paired with the projection.\n")
                            .arg(element,
                                 srcName,
                                 QString::fromStdString(candidates.link->label));
                        Base::Console().warning(msg.toUtf8().constData());
                    }
                    if (match != Sketcher::GeoEnum::GeoUndef) {
                        extGeoIdMap[srcGeoId] = match;
                        taken.insert(match);
                    }
                }
                // what an unpaired geometry loses: the constraints on it (each is named when it
                // is skipped), or its part of the shape
                if (extGeoIdMap[srcGeoId] == Sketcher::GeoEnum::GeoUndef
                    && (used.count(srcGeoId)
                        || egf->testFlag(Sketcher::ExternalGeometryExtension::Defining))) {
                    printSkipped(element,
                                 srcName,
                                 found != candidatesOf.end()
                                     ? QString::fromStdString(found->second.link->label)
                                     : QString());
                }
            }
        }

        // --- 4) carry the sources' Defining and Frozen states over (ops#261): the links were
        //        added non-defining and live ---

        using Sketcher::ExternalGeometryExtension;
        using Sketcher::ExternalGeometryFacade;
        // A dst geometry is defining when a source geometry paired with it is: the merged Shape
        // holds what each source's Shape held
        std::set<int> definingGeoIds;
        // per link, the sources in which its entry is frozen and those in which it is live
        struct FreezeState
        {
            QStringList frozenIn;
            QStringList liveIn;
            bool unmatched = false;  // a frozen geometry found no match
        };
        std::vector<FreezeState> freezeStates(links.size());
        for (size_t s = 0; s < srcSketches.size(); ++s) {
            const auto* srcSketch = srcSketches[s];
            const auto& extGeoIdMap = maps[s];
            auto dstGeoIdOf = [&](int srcGeoId) {
                auto it = extGeoIdMap.find(srcGeoId);
                return it == extGeoIdMap.end() ? int(Sketcher::GeoEnum::GeoUndef) : it->second;
            };
            const auto& srcGeos = srcSketch->getExternalGeometry();
            std::map<long, int> srcGeoIdOf;  // a source geometry's GeoId, by its Id
            for (size_t k = 2; k < srcGeos.size(); ++k) {
                const int srcGeoId = -static_cast<int>(k) - 1;
                srcGeoIdOf[Sketcher::GeometryFacade::getId(srcGeos[k])] = srcGeoId;
                const int dstGeoId = dstGeoIdOf(srcGeoId);
                if (dstGeoId != Sketcher::GeoEnum::GeoUndef
                    && ExternalGeometryFacade::getFacade(srcGeos[k])
                           ->testFlag(ExternalGeometryExtension::Defining)) {
                    definingGeoIds.insert(dstGeoId);
                }
            }
            const QString srcName = QString::fromUtf8(srcSketch->getNameInDocument());
            for (size_t i = 0; i < entryLinks[s].size(); ++i) {
                if (entryLinks[s][i] < 0) {
                    continue;
                }
                // as the rebuild reads it: frozen when one of its geometries is, unless synced
                bool frozen = false;
                bool sync = false;
                bool unmatched = false;
                for (long id : srcSketch->externalGeometryIds(static_cast<int>(i))) {
                    auto it = srcGeoIdOf.find(id);
                    if (it == srcGeoIdOf.end()) {
                        continue;
                    }
                    auto egf = ExternalGeometryFacade::getFacade(srcGeos[-it->second - 1]);
                    frozen = frozen || egf->testFlag(ExternalGeometryExtension::Frozen);
                    sync = sync || egf->testFlag(ExternalGeometryExtension::Sync);
                    unmatched = unmatched
                        || dstGeoIdOf(it->second) == Sketcher::GeoEnum::GeoUndef;
                }
                auto& state = freezeStates[entryLinks[s][i]];
                if (frozen && !sync) {
                    state.frozenIn.append(srcName);
                    state.unmatched = state.unmatched || unmatched;
                }
                else {
                    state.liveIn.append(srcName);
                }
            }
        }

        for (int dstGeoId : definingGeoIds) {
            const int index = -dstGeoId - 1;
            if (index >= 0 && index < static_cast<int>(dstGeos.size())
                && !ExternalGeometryFacade::getFacade(dstGeos[index])
                        ->testFlag(ExternalGeometryExtension::Defining)) {
                dstSketch->toggleConstruction(dstGeoId);
            }
        }

        // A link is frozen as a whole. It is frozen here when every source that links it has it
        // frozen and its frozen geometries all found their match; otherwise it follows the model,
        // and a message says so
        for (size_t l = 0; l < links.size(); ++l) {
            const auto& state = freezeStates[l];
            if (state.frozenIn.isEmpty()) {
                continue;
            }
            if (state.liveIn.isEmpty() && !state.unmatched) {
                int frozenGeoId = Sketcher::GeoEnum::GeoUndef;
                int dstGeoId = 0;
                for (const auto* dstGeo : dstSketch->getExternalGeometry()) {
                    --dstGeoId;
                    const long id = Sketcher::GeometryFacade::getId(dstGeo);
                    if (dstGeoId <= Sketcher::GeoEnum::RefExt
                        && (links[l].projectionIds.count(id) || links[l].intersectionIds.count(id))) {
                        frozenGeoId = dstGeoId;
                        break;
                    }
                }
                if (frozenGeoId != Sketcher::GeoEnum::GeoUndef) {
                    // freezes every geometry of the link; the call flips the flag, so a link
                    // frozen already is left alone (ops#267)
                    if (!ExternalGeometryFacade::getFacade(
                             dstSketch->getGeometry(frozenGeoId))
                             ->testFlag(ExternalGeometryExtension::Frozen)) {
                        dstSketch->toggleExternalGeometryFlag(
                            {frozenGeoId},
                            {ExternalGeometryExtension::Frozen}
                        );
                    }
                    continue;
                }
            }
            // the frozen geometry finds no match when the model changed since it froze, or when
            // the source lies elsewhere than the first sketch (ops#267: say both)
            const QString label = QString::fromStdString(links[l].label);
            const QString frozenIn = state.frozenIn.join(QStringLiteral("', '"));
            const QString liveIn = state.liveIn.join(QStringLiteral("', '"));
            QString msg;
            if (state.liveIn.isEmpty()) {
                msg = qApp->translate(
                          "CmdSketcherMergeSketches",
                          "External geometry '%1' is frozen in '%2', and its frozen geometry has "
                          "no match in the merged sketch (the model changed since it froze, or "
                          "the sketch lies elsewhere than the first one): in the merged sketch it "
                          "follows the model.\n")
                          .arg(label, frozenIn);
            }
            else if (state.unmatched) {
                msg = qApp->translate(
                          "CmdSketcherMergeSketches",
                          "External geometry '%1' is frozen in '%2' but not in '%3', and its frozen "
                          "geometry has no match in the merged sketch: in the merged sketch it "
                          "follows the model.\n")
                          .arg(label, frozenIn, liveIn);
            }
            else {
                msg = qApp->translate(
                          "CmdSketcherMergeSketches",
                          "External geometry '%1' is frozen in '%2' but not in '%3': in the merged "
                          "sketch it follows the model.\n")
                          .arg(label, frozenIn, liveIn);
            }
            Base::Console().warning(msg.toUtf8().constData());
        }

        return maps;
    }
}

DEF_STD_CMD_A(CmdSketcherMergeSketches)

CmdSketcherMergeSketches::CmdSketcherMergeSketches()
    : Command("Sketcher_MergeSketches")
{
    sAppModule = "Sketcher";
    sGroup = "Sketcher";
    sMenuText = QT_TR_NOOP("Merge Sketches");
    sToolTipText = QT_TR_NOOP("Creates a new sketch by merging at least 2 selected sketches");
    sWhatsThis = "Sketcher_MergeSketches";
    sStatusTip = sToolTipText;
    eType = 0;
    sPixmap = "Sketcher_MergeSketch";
}

void CmdSketcherMergeSketches::activated(int iMsg)
{
    Q_UNUSED(iMsg);
    std::vector<Gui::SelectionObject> selection =
        getSelection().getSelectionEx(nullptr, Sketcher::SketchObject::getClassTypeId());
    if (selection.size() < 2) {
        wrongPick(
            getActiveGuiDocument(),
            qApp->translate("CmdSketcherMergeSketches", "Wrong selection"),
            qApp->translate("CmdSketcherMergeSketches", "Select at least 2 sketches"));
        return;
    }

    App::Document* doc = App::GetApplication().getActiveDocument();

    // create Sketch
    std::string FeatName = getUniqueObjectName("Sketch");

    openCommand(QT_TRANSLATE_NOOP("Command", "Merge sketches"));
    // an exception leaves no half-merged sketch and no open transaction (FreeCAD-CH, ops#267)
    bool committed = false;
    Base::ScopeGuard abortUnlessCommitted([&]() {
        if (!committed) {
            // runs from a destructor, maybe while an exception unwinds: a throw here would
            // terminate (PR 250 review L3)
            try {
                abortCommand();
            }
            catch (...) {
                Base::Console().error("Merge Sketches: failed to abort its transaction\n");
            }
        }
    });

    std::set<Part::BodyBase*> bodies;
    for (const auto& sel : selection) {
        const auto* srcSketch = static_cast<const Sketcher::SketchObject*>(sel.getObject());
        bodies.insert(Part::BodyBase::findBodyOf(srcSketch));
    }
    if (bodies.size() == 1 && *bodies.begin() != nullptr) {
        // all sketches belong to the same body → create merged sketch inside the body
        doCommand(
            Doc,
            "App.activeDocument().%s.newObject('Sketcher::SketchObject', '%s')",
            (*bodies.begin())->getNameInDocument(),
            FeatName.c_str());
    } else {
        // otherwise, create the merged sketch at the document level
        doCommand(
            Doc,
            "App.activeDocument().addObject('Sketcher::SketchObject', '%s')",
            FeatName.c_str());
    }
    auto* mergeSketch = static_cast<Sketcher::SketchObject*>(doc->getObject(FeatName.c_str()));

    // apply the placement of the first sketch in the list (#0002434), before the external
    // geometry is projected into the merged sketch (FreeCAD-CH, ops#248: set at the end, it let
    // the links project on the default plane, and the recompute then projected them again)
    doCommand(Doc,
              "App.activeDocument().%s.Placement = App.activeDocument().%s.Placement",
              FeatName.c_str(),
              selection.front().getFeatName());

    std::vector<const Sketcher::SketchObject*> srcSketches;
    for (const auto& sel : selection) {
        srcSketches.push_back(static_cast<const Sketcher::SketchObject*>(sel.getObject()));
    }
    // FreeCAD-CH (ops#252): each sketch's geometry keeps its sketch coordinates, so a sketch
    // placed elsewhere lands in the first one's plane, somewhere other than where it is: say so
    for (const auto* srcSketch : srcSketches) {
        if (!srcSketch->Placement.getValue().isSame(srcSketches.front()->Placement.getValue(),
                                                    Precision::Confusion())) {
            Base::Console().warning(
                "Merge Sketches: '%s' is placed differently from '%s'. Its geometry is merged at "
                "the same sketch coordinates in the placement of '%s', not where it is.\n",
                srcSketch->Label.getValue(),
                srcSketches.front()->Label.getValue(),
                srcSketches.front()->Label.getValue());
        }
    }
    auto extGeoIdMaps = importExternalGeometry(srcSketches, mergeSketch);

    int baseGeometry = 0;
    int baseConstraints = 0;

    // constraint indices to delete after merging
    std::vector<int> constraintsToDelete;
    // per source, the index of its first constraint's copy before the deletions
    std::vector<int> firstConstraints;

    // helper: remap GeoId for merged constraints; return false if remapping fails
    auto remapGeoId =
        [&](int& geoId,
            const std::map<int, int>& extGeoIdMap) -> bool {
        if (geoId == Sketcher::GeoEnum::GeoUndef
            || geoId == Sketcher::GeoEnum::HAxis
            || geoId == Sketcher::GeoEnum::VAxis) {
            return true;
        }

        // external reference
        if (geoId <= Sketcher::GeoEnum::RefExt) {
            auto it = extGeoIdMap.find(geoId);
            if (it == extGeoIdMap.end()) {
                return false; // not in map
            }
            if (it->second == Sketcher::GeoEnum::GeoUndef) {
                return false; // invalid (not imported)
            }
            geoId = it->second;
            return true;
        }

        // internal reference
        int newId = geoId + baseGeometry;
        if (newId >= static_cast<int>(mergeSketch->getInternalGeometry().size())) {
            return false; // out of range
        }
        geoId = newId;
        return true;
    };

    for (size_t s = 0; s < srcSketches.size(); ++s) {
        const auto* srcSketch = srcSketches[s];
        const auto& extGeoIdMap = extGeoIdMaps[s];

        // addGeometry() returns Geometry.getSize()-1 (last index, not an error code).
        // Adding 1 restores it to the total count.
        int afterGeometry = 1 + mergeSketch->addGeometry(srcSketch->getInternalGeometry());

        // addCopyOfConstraints() returns Constraints.getSize()-1 (last index, not an error code).
        // Adding 1 restores it to the total count.
        int afterConstraints = 1 + mergeSketch->addCopyOfConstraints(*srcSketch);
        int addedConstraints = afterConstraints - baseConstraints;
        int srcConstraints = srcSketch->Constraints.getValues().size();

        if (addedConstraints < 0) {
            throw Base::ValueError("Constraint error in CmdSketcherMergeSketches");
        }
        if (addedConstraints != srcConstraints) {
            QString msg = qApp->translate(
                "CmdSketcherMergeSketches",
                "Copied %1 of %2 constraints from '%3'. Some were skipped.\n")
                .arg(addedConstraints)
                .arg(srcConstraints)
                .arg(srcSketch->getNameInDocument());
            Base::Console().message(msg.toUtf8().constData());
        }
        if (addedConstraints > 0) {
            for (int i = 0; i < addedConstraints; i++) {
                int index = i + baseConstraints;
                auto* constraint = mergeSketch->Constraints.getValues()[index];
                // FreeCAD-CH (ops#247): every element, not only First/Second/Third (a Group or
                // a Text holds more)
                bool remapped = true;
                size_t e = 0;
                for (; e < constraint->getElementsSize(); ++e) {
                    int geoId = constraint->getGeoId(e);
                    if (!remapGeoId(geoId, extGeoIdMap)) {
                        remapped = false;
                        break;
                    }
                    constraint->setGeoId(e, geoId);
                }
                if (!remapped) {
                    constraintsToDelete.push_back(index);
                    // the element, and the geometry as the user sees it (ops#267)
                    const int geoId = constraint->getGeoId(e);
                    const QString geometry = geoId >= 0
                        ? QStringLiteral("Edge%1").arg(geoId + 1)
                        : QStringLiteral("ExternalEdge%1").arg(Sketcher::GeoEnum::RefExt + 1 - geoId);
                    QString msg = qApp->translate(
                        "CmdSketcherMergeSketches",
                        "Skipping constraint #%1 of '%2': its element %3 references unmerged "
                        "geometry (%4).\n")
                        .arg(i+1)
                        .arg(QString::fromUtf8(srcSketch->getNameInDocument()))
                        .arg(e + 1)
                        .arg(geometry);
                    Base::Console().message(msg.toUtf8().constData());
                    continue;
                }
            }
        }

        firstConstraints.push_back(baseConstraints);
        baseGeometry = afterGeometry;
        baseConstraints = afterConstraints;
    }

    // delete in descending order to keep indices valid
    std::sort(constraintsToDelete.begin(), constraintsToDelete.end(), std::greater<int>());
    for (int index : constraintsToDelete) {
        mergeSketch->delConstraint(index);
    }

    // FreeCAD-CH (ops#267): the expressions, once the constraints have their final indices: each
    // source constraint's index here, or -1 when it was skipped
    std::sort(constraintsToDelete.begin(), constraintsToDelete.end());
    for (size_t s = 0; s < srcSketches.size(); ++s) {
        std::vector<int> indexMap(srcSketches[s]->Constraints.getSize(), -1);
        for (size_t j = 0; j < indexMap.size(); ++j) {
            const int index = firstConstraints[s] + static_cast<int>(j);
            auto deleted = std::lower_bound(constraintsToDelete.begin(), constraintsToDelete.end(), index);
            if (deleted == constraintsToDelete.end() || *deleted != index) {
                indexMap[j] = index - static_cast<int>(deleted - constraintsToDelete.begin());
            }
        }
        mergeSketch->addCopyOfExpressions(*srcSketches[s], indexMap);
    }

    committed = true;
    commitCommand();
    doCommand(Doc, "App.activeDocument().recompute()");
}

bool CmdSketcherMergeSketches::isActive()
{
    return Gui::Selection().countObjectsOfType<Sketcher::SketchObject>() > 1;
}

// Acknowledgement of idea and original python macro goes to SpritKopf:
// https://github.com/Spritkopf/freecad-macros/blob/master/clip-sketch/clip_sketch.FCMacro
// https://forum.freecad.org/viewtopic.php?p=231481#p231085
DEF_STD_CMD_A(CmdSketcherViewSection)

CmdSketcherViewSection::CmdSketcherViewSection()
    : Command("Sketcher_ViewSection")
{
    sAppModule = "Sketcher";
    sGroup = "Sketcher";
    sMenuText = QT_TR_NOOP("Toggle Section View");
    sToolTipText = QT_TR_NOOP("Toggles between section view and full view");
    sWhatsThis = "Sketcher_ViewSection";
    sStatusTip = sToolTipText;
    sPixmap = "Sketcher_ViewSection";
    sAccel = "Q, S";
    eType = 0;
}

void CmdSketcherViewSection::activated(int iMsg)
{
    Q_UNUSED(iMsg);
    QString cmdStr =
        QLatin1String(  "ActiveSketch = App.getDocument('%1').getObject('%2')\n"
                        "ActiveSketch.ViewObject.TempoVis.sketchClipPlane(ActiveSketch, Gui.ActiveDocument, None, %3)\n");
    Gui::Document* doc = getActiveGuiDocument();

    if (!doc) {
        return;
    }
    SketcherGui::ViewProviderSketch* vp =
        freecad_cast<SketcherGui::ViewProviderSketch*>(doc->getInEdit());
    if (!vp) {
        return;
    }
    QLatin1String revert = vp->getViewOrientationFactor() < 0 ? QLatin1String("True") : QLatin1String("False");

    cmdStr = cmdStr.arg(doc->getDocument()->getName(), vp->getSketchObject()->getNameInDocument(), revert);
    doCommand(Doc, cmdStr.toLatin1());
}

bool CmdSketcherViewSection::isActive()
{
    return isSketchInEdit(getActiveGuiDocument());
}

/* Grid tool */
GridSpaceAction::GridSpaceAction(QObject* parent)
    : QWidgetAction(parent)
{
    setEnabled(false);
}

void GridSpaceAction::updateWidget()
{
    auto* sketchView = getView();

    if (sketchView) {

        auto updateCheckBox = [](QCheckBox* checkbox, bool value) {
            auto checked = checkbox->checkState() == Qt::Checked;

            if (value != checked) {
                const QSignalBlocker blocker(checkbox);
                checkbox->setChecked(value);
            }
        };

        auto updateCheckBoxFromProperty = [updateCheckBox](QCheckBox* checkbox,
                                                            App::PropertyBool& property) {
            auto propvalue = property.getValue();

            updateCheckBox(checkbox, propvalue);
        };

        updateCheckBoxFromProperty(gridShow, sketchView->ShowGrid);

        updateCheckBoxFromProperty(gridAutoSpacing, sketchView->GridAuto);

        ParameterGrp::handle hGrp = getParameterPath();
        updateCheckBox(snapToGrid, hGrp->GetBool("SnapToGrid", false));

        gridSizeBox->setValue(sketchView->GridSize.getValue());
    }
}

void GridSpaceAction::languageChange()
{
    gridShow->setText(tr("Display grid"));
    gridShow->setToolTip(tr("Toggles the visibility of the grid in the active sketch"));
    gridShow->setStatusTip(gridAutoSpacing->toolTip());

    gridAutoSpacing->setText(tr("Grid auto-spacing"));
    gridAutoSpacing->setToolTip(tr("Automatically adjusts the grid spacing based on the zoom level"));
    gridAutoSpacing->setStatusTip(gridAutoSpacing->toolTip());

    sizeLabel->setText(tr("Spacing"));
    gridSizeBox->setToolTip(tr("Distance between two subsequent grid lines"));

    snapToGrid->setText(tr("Snap to grid"));
    snapToGrid->setToolTip(
        tr("New points will snap to the nearest grid line.\nPoints must be set closer than a "
            "fifth of the grid spacing to a grid line to snap."));
    snapToGrid->setStatusTip(snapToGrid->toolTip());
}

QWidget* GridSpaceAction::createWidget(QWidget* parent)
{
    gridShow = new QCheckBox();

    gridAutoSpacing = new QCheckBox();

    snapToGrid = new QCheckBox();

    sizeLabel = new QLabel();

    gridSizeBox = new Gui::QuantitySpinBox();
    gridSizeBox->setProperty("unit", QVariant(QStringLiteral("mm")));
    gridSizeBox->setObjectName(QStringLiteral("gridSize"));
    gridSizeBox->setMaximum(99999999.0);
    gridSizeBox->setMinimum(0.001);

    QWidget* gridSizeW = new QWidget(parent);
    auto* layout = new QGridLayout(gridSizeW);
    layout->addWidget(gridShow, 0, 0, 1, 2);
    layout->addWidget(gridAutoSpacing, 1, 0, 1, 2);
    layout->addWidget(snapToGrid, 2, 0, 1, 2);
    layout->addWidget(sizeLabel, 3, 0);
    layout->addWidget(gridSizeBox, 3, 1);

    languageChange();

#if QT_VERSION >= QT_VERSION_CHECK(6,7,0)
    QObject::connect(gridShow, &QCheckBox::checkStateChanged, [this](int state) {
#else
    QObject::connect(gridShow, &QCheckBox::stateChanged, [this](int state) {
#endif
        auto* sketchView = getView();

        if (sketchView) {
            auto enable = (state == Qt::Checked);
            sketchView->ShowGrid.setValue(enable);
        }
    });

#if QT_VERSION >= QT_VERSION_CHECK(6,7,0)
    QObject::connect(gridAutoSpacing, &QCheckBox::checkStateChanged, [this](int state) {
#else
    QObject::connect(gridAutoSpacing, &QCheckBox::stateChanged, [this](int state) {
#endif
        auto* sketchView = getView();

        if (sketchView) {
            auto enable = (state == Qt::Checked);
            sketchView->GridAuto.setValue(enable);
        }
    });

#if QT_VERSION >= QT_VERSION_CHECK(6,7,0)
    QObject::connect(snapToGrid, &QCheckBox::checkStateChanged, [this](int state) {
#else
    QObject::connect(snapToGrid, &QCheckBox::stateChanged, [this](int state) {
#endif
        ParameterGrp::handle hGrp = this->getParameterPath();
        hGrp->SetBool("SnapToGrid", state == Qt::Checked);
    });

    QObject::connect(gridSizeBox,
                        qOverload<double>(&Gui::QuantitySpinBox::valueChanged),
                        [this](double val) {
                            auto* sketchView = getView();
                            if (sketchView) {
                                sketchView->GridSize.setValue(val);
                            }
                        });

    return gridSizeW;
}

ViewProviderSketch* GridSpaceAction::getView()
{
    Gui::Document* doc = Gui::Application::Instance->activeDocument();

    if (doc) {
        return dynamic_cast<SketcherGui::ViewProviderSketch*>(doc->getInEdit());
    }

    return nullptr;
}

ParameterGrp::handle GridSpaceAction::getParameterPath()
    {
        return App::GetApplication().GetParameterGroupByPath(
            "User parameter:BaseApp/Preferences/Mod/Sketcher/Snap");
    }


class CmdSketcherGrid: public Gui::Command
{
public:
    CmdSketcherGrid();
    ~CmdSketcherGrid() override
    {}
    const char* className() const override
    {
        return "CmdSketcherGrid";
    }
    void languageChange() override;

protected:
    void activated(int iMsg) override;
    bool isActive() override;
    Gui::Action* createAction() override;

public:
    CmdSketcherGrid(const CmdSketcherGrid&) = delete;
    CmdSketcherGrid(CmdSketcherGrid&&) = delete;
    CmdSketcherGrid& operator=(const CmdSketcherGrid&) = delete;
    CmdSketcherGrid& operator=(CmdSketcherGrid&&) = delete;
};

CmdSketcherGrid::CmdSketcherGrid()
    : Command("Sketcher_Grid")
{
    sAppModule = "Sketcher";
    sGroup = "Sketcher";
    sMenuText = QT_TR_NOOP("Toggle Grid");
    sToolTipText =
        QT_TR_NOOP("Toggles the grid display in the active sketch");
    sWhatsThis = "Sketcher_Grid";
    sStatusTip = sToolTipText;
    eType = 0;
}

void CmdSketcherGrid::activated(int iMsg)
{
    Q_UNUSED(iMsg);

    Gui::Document* doc = getActiveGuiDocument();
    assert(doc);
    auto* sketchView = dynamic_cast<SketcherGui::ViewProviderSketch*>(doc->getInEdit());
    assert(sketchView);

    auto value = sketchView->ShowGrid.getValue();
    sketchView->ShowGrid.setValue(!value);
}

Gui::Action* CmdSketcherGrid::createAction()
{
    auto* pcAction = new Gui::ActionGroup(this, Gui::getMainWindow());
    pcAction->setDropDownMenu(true);
    pcAction->setExclusive(false);
    applyCommandData(this->className(), pcAction);

    GridSpaceAction* gsa = new GridSpaceAction(pcAction);
    pcAction->addAction(gsa);

    _pcAction = pcAction;

    QObject::connect(pcAction, &Gui::ActionGroup::aboutToShow, [gsa](QMenu* menu) {
        Q_UNUSED(menu)
        gsa->updateWidget();
    });

    return pcAction;
}

void CmdSketcherGrid::languageChange()
{
    Command::languageChange();

    if (!_pcAction)
        return;

    Gui::ActionGroup* pcAction = qobject_cast<Gui::ActionGroup*>(_pcAction);
    QList<QAction*> a = pcAction->actions();

    auto* gsa = static_cast<GridSpaceAction*>(a[0]);
    gsa->languageChange();
}

bool CmdSketcherGrid::isActive()
{
    auto* vp = getInactiveHandlerEditModeSketchViewProvider();

    if (vp) {
        return true;
    }

    return false;
}

/* Snap tool */
SnapSpaceAction::SnapSpaceAction(QObject* parent)
        : QWidgetAction(parent)
    {
        setEnabled(false);
    }

void SnapSpaceAction::updateWidget(bool snapenabled)
{

    auto updateCheckBox = [](QCheckBox* checkbox, bool value) {
        auto checked = checkbox->checkState() == Qt::Checked;

        if (value != checked) {
            const QSignalBlocker blocker(checkbox);
            checkbox->setChecked(value);
        }
    };

    auto updateSpinBox = [](Gui::QuantitySpinBox* spinbox, double value) {
        auto currentvalue = spinbox->rawValue();

        if (currentvalue != value) {
            const QSignalBlocker blocker(spinbox);
            spinbox->setValue(value);
        }
    };

    ParameterGrp::handle hGrp = getParameterPath();

    updateCheckBox(snapToObjects, hGrp->GetBool("SnapToObjects", true));

    updateSpinBox(snapAngle, hGrp->GetFloat("SnapAngle", 5.0));

    snapToObjects->setEnabled(snapenabled);
    angleLabel->setEnabled(snapenabled);
    snapAngle->setEnabled(snapenabled);
}

void SnapSpaceAction::languageChange()
{
    snapToObjects->setText(tr("Snap to objects"));
    snapToObjects->setToolTip(tr("New points will snap to the currently preselected object. It "
                                    "will also snap to the middle of lines and arcs."));
    snapToObjects->setStatusTip(snapToObjects->toolTip());

    angleLabel->setText(tr("Snap angle"));
    snapAngle->setToolTip(
        tr("Angular step for tools that use 'Snap at angle'. Hold Ctrl to "
            "enable 'Snap at angle'. The angle starts from the positive X axis of the sketch."));
}

QWidget* SnapSpaceAction::createWidget(QWidget* parent)
{
    snapToObjects = new QCheckBox();

    angleLabel = new QLabel();

    snapAngle = new Gui::QuantitySpinBox();
    snapAngle->setProperty("unit", QVariant(QStringLiteral("deg")));
    snapAngle->setObjectName(QStringLiteral("snapAngle"));
    snapAngle->setMaximum(99999999.0);
    snapAngle->setMinimum(0);

    QWidget* snapW = new QWidget(parent);
    auto* layout = new QGridLayout(snapW);
    layout->addWidget(snapToObjects, 0, 0, 1, 2);
    layout->addWidget(angleLabel, 1, 0);
    layout->addWidget(snapAngle, 1, 1);

    languageChange();

#if QT_VERSION >= QT_VERSION_CHECK(6,7,0)
    QObject::connect(snapToObjects, &QCheckBox::checkStateChanged, [this](int state) {
#else
    QObject::connect(snapToObjects, &QCheckBox::stateChanged, [this](int state) {
#endif
        ParameterGrp::handle hGrp = this->getParameterPath();
        hGrp->SetBool("SnapToObjects", state == Qt::Checked);
    });

    QObject::connect(
        snapAngle, qOverload<double>(&Gui::QuantitySpinBox::valueChanged), [this](double val) {
            ParameterGrp::handle hGrp = this->getParameterPath();
            hGrp->SetFloat("SnapAngle", val);
        });

    return snapW;
}

ParameterGrp::handle SnapSpaceAction::getParameterPath()
{
    return App::GetApplication().GetParameterGroupByPath(
        "User parameter:BaseApp/Preferences/Mod/Sketcher/Snap");
}


class CmdSketcherSnap: public Gui::Command, public ParameterGrp::ObserverType
{
public:
    CmdSketcherSnap();
    ~CmdSketcherSnap() override;
    CmdSketcherSnap(const CmdSketcherSnap&) = delete;
    CmdSketcherSnap(CmdSketcherSnap&&) = delete;
    CmdSketcherSnap& operator=(const CmdSketcherSnap&) = delete;
    CmdSketcherSnap& operator=(CmdSketcherSnap&&) = delete;
    const char* className() const override
    {
        return "CmdSketcherSnap";
    }
    void languageChange() override;

    void OnChange(Base::Subject<const char*>& rCaller, const char* sReason) override;

protected:
    void activated(int iMsg) override;
    bool isActive() override;
    Gui::Action* createAction() override;

private:
    ParameterGrp::handle getParameterPath()
    {
        return App::GetApplication().GetParameterGroupByPath(
            "User parameter:BaseApp/Preferences/Mod/Sketcher/Snap");
    }

    bool snapEnabled = true;
};

CmdSketcherSnap::CmdSketcherSnap()
    : Command("Sketcher_Snap")
{
    sAppModule = "Sketcher";
    sGroup = "Sketcher";
    sMenuText = QT_TR_NOOP("Toggle Snap");
    sToolTipText =
        QT_TR_NOOP("Toggles snapping");
    sWhatsThis = "Sketcher_Snap";
    sStatusTip = sToolTipText;
    eType = 0;

    ParameterGrp::handle hGrp = this->getParameterPath();
    hGrp->Attach(this);
}

CmdSketcherSnap::~CmdSketcherSnap()
{

    ParameterGrp::handle hGrp = this->getParameterPath();
    hGrp->Detach(this);
}

void CmdSketcherSnap::OnChange(Base::Subject<const char*>& rCaller, const char* sReason)
{
    Q_UNUSED(rCaller)

    if (strcmp(sReason, "Snap") == 0) {
        snapEnabled = getParameterPath()->GetBool("Snap", true);
    }
}

void CmdSketcherSnap::activated(int iMsg)
{
    Q_UNUSED(iMsg);

    getParameterPath()->SetBool("Snap", !snapEnabled);

    // Update the widget :
    if (!_pcAction)
        return;

    Gui::ActionGroup* pcAction = qobject_cast<Gui::ActionGroup*>(_pcAction);
    QList<QAction*> a = pcAction->actions();

    auto* ssa = static_cast<SnapSpaceAction*>(a[0]);
    ssa->updateWidget(snapEnabled);
}

Gui::Action* CmdSketcherSnap::createAction()
{
    auto* pcAction = new Gui::ActionGroup(this, Gui::getMainWindow());
    pcAction->setDropDownMenu(true);
    pcAction->setExclusive(false);
    applyCommandData(this->className(), pcAction);

    SnapSpaceAction* ssa = new SnapSpaceAction(pcAction);
    pcAction->addAction(ssa);

    _pcAction = pcAction;

    QObject::connect(pcAction, &Gui::ActionGroup::aboutToShow, [ssa, this](QMenu* menu) {
        Q_UNUSED(menu)
        ssa->updateWidget(snapEnabled);
    });

    return pcAction;
}

void CmdSketcherSnap::languageChange()
{
    Command::languageChange();

    if (!_pcAction)
        return;

    Gui::ActionGroup* pcAction = qobject_cast<Gui::ActionGroup*>(_pcAction);
    QList<QAction*> a = pcAction->actions();

    auto* ssa = static_cast<SnapSpaceAction*>(a[0]);
    ssa->languageChange();
}

bool CmdSketcherSnap::isActive()
{
    auto* vp = getInactiveHandlerEditModeSketchViewProvider();

    if (vp) {
        return true;
    }

    return false;
}


/* Rendering Order */
RenderingOrderAction::RenderingOrderAction(QObject* parent)
        : QWidgetAction(parent)
{
    setEnabled(false);
}

void RenderingOrderAction::updateWidget()
{
    auto hGrp = getParameterPath();

    // 1->Normal Geometry, 2->Construction, 3->External
    int topid = hGrp->GetInt("TopRenderGeometryId", 1);
    int midid = hGrp->GetInt("MidRenderGeometryId", 2);
    int lowid = hGrp->GetInt("LowRenderGeometryId", 3);

    auto idToText = [](int id) -> QString {
        switch (id) {
        case 1:
            return tr("Normal geometry");
        case 2:
            return tr("Construction geometry");
        case 3:
            return tr("External geometry");
        default:
            // Fallback for an unexpected ID
            return tr("Unknown geometry");
        }
    };

    {
        QSignalBlocker block(this);
        list->clear();

        QListWidgetItem* itemTop = new QListWidgetItem;
        itemTop->setData(Qt::UserRole, QVariant(topid));
        itemTop->setText(idToText(topid));
        list->insertItem(0, itemTop);

        QListWidgetItem* itemMid = new QListWidgetItem;
        itemMid->setData(Qt::UserRole, QVariant(midid));
        itemMid->setText(idToText(midid));
        list->insertItem(1, itemMid);

        QListWidgetItem* itemLow = new QListWidgetItem;
        itemLow->setData(Qt::UserRole, QVariant(lowid));
        itemLow->setText(idToText(lowid));
        list->insertItem(2, itemLow);
    }
}

void RenderingOrderAction::languageChange()
{
    updateWidget();
}

QWidget* RenderingOrderAction::createWidget(QWidget* parent)
{
    list = new QListWidget();
    list->setDragDropMode(QAbstractItemView::InternalMove);
    list->setDefaultDropAction(Qt::MoveAction);
    list->setSelectionMode(QAbstractItemView::SingleSelection);
    list->setDragEnabled(true);
    list->setFixedSize(200, 50);


    QWidget* renderingWidget = new QWidget(parent);
    auto* label = new QLabel(tr("Rendering order"), renderingWidget);
    auto* layout = new QVBoxLayout(renderingWidget);
    layout->addWidget(label);
    layout->addWidget(list);

    languageChange();

    // Handle change in the order of the list entries
    QObject::connect(list->model(),
                        &QAbstractItemModel::rowsMoved,
                        [this](const QModelIndex& sourceParent,
                            int sourceStart,
                            int sourceEnd,
                            const QModelIndex& destinationParent,
                            int destinationRow) {
                            Q_UNUSED(sourceParent)
                            Q_UNUSED(sourceStart)
                            Q_UNUSED(sourceEnd)
                            Q_UNUSED(destinationParent)
                            Q_UNUSED(destinationRow)

                            int topid = list->item(0)->data(Qt::UserRole).toInt();
                            int midid = list->item(1)->data(Qt::UserRole).toInt();
                            int lowid = list->item(2)->data(Qt::UserRole).toInt();

                            auto hGrp = getParameterPath();

                            hGrp->SetInt("TopRenderGeometryId", topid);
                            hGrp->SetInt("MidRenderGeometryId", midid);
                            hGrp->SetInt("LowRenderGeometryId", lowid);
                        });

    return renderingWidget;
}

ParameterGrp::handle RenderingOrderAction::getParameterPath()
    {
        return App::GetApplication().GetParameterGroupByPath(
            "User parameter:BaseApp/Preferences/Mod/Sketcher/General");
    }


class CmdRenderingOrder: public Gui::Command, public ParameterGrp::ObserverType
{
    enum class ElementType
    {
        Normal = 1,
        Construction = 2,
        External = 3,
    };

public:
    CmdRenderingOrder();
    ~CmdRenderingOrder() override;
    CmdRenderingOrder(const CmdRenderingOrder&) = delete;
    CmdRenderingOrder(CmdRenderingOrder&&) = delete;
    CmdRenderingOrder& operator=(const CmdRenderingOrder&) = delete;
    CmdRenderingOrder& operator=(CmdRenderingOrder&&) = delete;
    const char* className() const override
    {
        return "CmdRenderingOrder";
    }
    void languageChange() override;
    void OnChange(Base::Subject<const char*>& rCaller, const char* sReason) override;

protected:
    void activated(int iMsg) override;
    bool isActive() override;
    Gui::Action* createAction() override;

private:
    ParameterGrp::handle getParameterPath()
    {
        return App::GetApplication().GetParameterGroupByPath(
            "User parameter:BaseApp/Preferences/Mod/Sketcher/General");
    }

    ElementType TopElement = ElementType::Normal;
};

CmdRenderingOrder::CmdRenderingOrder()
    : Command("Sketcher_RenderingOrder")
{
    sAppModule = "Sketcher";
    sGroup = "Sketcher";
    sMenuText = QT_TR_NOOP("Rendering Order");
    sToolTipText = QT_TR_NOOP("Reorders items in the rendering order");
    sWhatsThis = "Sketcher_RenderingOrder";
    sStatusTip = sToolTipText;
    eType = 0;

    ParameterGrp::handle hGrp = this->getParameterPath();
    hGrp->Attach(this);

    TopElement = static_cast<ElementType>(getParameterPath()->GetInt("TopRenderGeometryId", 1));
}

CmdRenderingOrder::~CmdRenderingOrder()
{

    ParameterGrp::handle hGrp = this->getParameterPath();
    hGrp->Detach(this);
}

void CmdRenderingOrder::OnChange(Base::Subject<const char*>& rCaller, const char* sReason)
{
    Q_UNUSED(rCaller)

    if (strcmp(sReason, "TopRenderGeometryId") == 0) {
        TopElement = static_cast<ElementType>(getParameterPath()->GetInt("TopRenderGeometryId", 1));
    }
}

void CmdRenderingOrder::activated(int iMsg)
{
    Q_UNUSED(iMsg);
}

Gui::Action* CmdRenderingOrder::createAction()
{
    auto* pcAction = new Gui::ActionGroup(this, Gui::getMainWindow());
    pcAction->setDropDownMenu(true);
    pcAction->setExclusive(false);
    applyCommandData(this->className(), pcAction);

    RenderingOrderAction* roa = new RenderingOrderAction(pcAction);
    pcAction->addAction(roa);

    _pcAction = pcAction;

    QObject::connect(pcAction, &Gui::ActionGroup::aboutToShow, [roa](QMenu* menu) {
        Q_UNUSED(menu)
        roa->updateWidget();
    });

    return pcAction;
}

void CmdRenderingOrder::languageChange()
{
    Command::languageChange();

    if (!_pcAction)
        return;

    Gui::ActionGroup* pcAction = qobject_cast<Gui::ActionGroup*>(_pcAction);
    QList<QAction*> a = pcAction->actions();

    auto* roa = static_cast<RenderingOrderAction*>(a[0]);
    roa->languageChange();
}

bool CmdRenderingOrder::isActive()
{
    return isSketchInEdit(getActiveGuiDocument());
    ;
}


void CreateSketcherCommands()
{
    Gui::CommandManager& rcCmdMgr = Gui::Application::Instance->commandManager();

    rcCmdMgr.addCommand(new CmdSketcherNewSketch());
    rcCmdMgr.addCommand(new CmdSketcherCancelSketch());
    rcCmdMgr.addCommand(new CmdSketcherEditSketch());
    rcCmdMgr.addCommand(new CmdSketcherLeaveSketch());
    rcCmdMgr.addCommand(new CmdSketcherLeaveGroup());
    rcCmdMgr.addCommand(new CmdSketcherStopOperation());
    rcCmdMgr.addCommand(new CmdSketcherReorientSketch());
    rcCmdMgr.addCommand(new CmdSketcherMapSketch());
    rcCmdMgr.addCommand(new CmdSketcherViewSketch());
    rcCmdMgr.addCommand(new CmdSketcherViewSketchNormal());  // FreeCAD-CH, ops#1397
    rcCmdMgr.addCommand(new CmdSketcherUseClosestReferenceMatches());  // FreeCAD-CH (ops#644)
    rcCmdMgr.addCommand(new CmdSketcherValidateSketch());
    rcCmdMgr.addCommand(new CmdSketcherMirrorSketch());
    rcCmdMgr.addCommand(new CmdSketcherMergeSketches());
    rcCmdMgr.addCommand(new CmdSketcherViewSection());
    rcCmdMgr.addCommand(new CmdSketcherGrid());
    rcCmdMgr.addCommand(new CmdSketcherSnap());
    rcCmdMgr.addCommand(new CmdRenderingOrder());
}
// clang-format on
