// SPDX-License-Identifier: LGPL-2.1-or-later

/***************************************************************************
 *   Copyright (c) 2009 Jürgen Riegel <juergen.riegel@web.de>              *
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
#include <vector>

#include <QMenu>
#include <QVBoxLayout>

#include <App/Document.h>
#include <App/DocumentObserver.h>
#include <Base/Exception.h>
#include <Gui/BitmapFactory.h>
#include <Gui/Command.h>
#include <Gui/Control.h>
#include <Gui/ForkKeymap.h>
#include <Gui/MainWindow.h>
#include <Mod/Sketcher/App/SketchObject.h>

#include "TaskDlgEditSketch.h"
#include "ViewProviderSketch.h"


using namespace SketcherGui;

namespace sp = std::placeholders;

namespace
{
// FreeCAD-CH (ops#640): the panels other modules add (TaskDlgEditSketch::addContentFactory)
std::vector<TaskDlgEditSketch::ContentFactory>& contentFactories()
{
    static std::vector<TaskDlgEditSketch::ContentFactory> factories;
    return factories;
}
}  // namespace

void TaskDlgEditSketch::addContentFactory(ContentFactory factory)
{
    auto& factories = contentFactories();
    if (factory && std::ranges::find(factories, factory) == factories.end()) {
        factories.push_back(factory);
    }
}

bool TaskDlgEditSketch::hasContentFactories()
{
    return !contentFactories().empty();
}

TaskDlgEditSketch* TaskDlgEditSketch::ofSketchView(const ViewProviderSketch* view)
{
    auto dlg = qobject_cast<TaskDlgEditSketch*>(Gui::Control().activeDialog());
    return dlg && view && dlg->getSketchView() == view ? dlg : nullptr;
}

void TaskDlgEditSketch::removeNewSketch(const App::DocumentObjectT& sketchT)
{
    App::DocumentObject* sketch = sketchT.getObject();
    if (!sketch || !sketch->isAttachedToDocument()) {
        return;
    }
    App::Document* doc = sketch->getDocument();
    // Its own step: Ctrl+Z brings the sketch back, as Onshape's "Restore" does
    doc->openTransaction(QT_TRANSLATE_NOOP("Command", "Cancel New Sketch"));
    try {
        Gui::Command::doCommand(
            Gui::Command::Doc,
            "App.getDocument('%s').removeObject('%s')",
            doc->getName(),
            sketch->getNameInDocument()
        );
        doc->commitTransaction();
    }
    catch (const Base::Exception& e) {
        e.reportException();
        doc->abortTransaction();
    }
}

//**************************************************************************
//**************************************************************************
// TaskDialog
//++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++

TaskDlgEditSketch::TaskDlgEditSketch(ViewProviderSketch* sketchView)
    : TaskDialog()
    , sketchView(sketchView)
{
    assert(sketchView);
    roleOnEscape = QDialogButtonBox::ButtonRole::AcceptRole;

    ToolSettings = new TaskSketcherTool(sketchView);
    Constraints = new TaskSketcherConstraints(sketchView);
    Elements = new TaskSketcherElements(sketchView);
    Messages = new TaskSketcherMessages(sketchView);
    SolverAdvanced = new TaskSketcherSolverAdvanced(sketchView);

    ParameterGrp::handle hGrp = App::GetApplication().GetParameterGroupByPath(
        "User parameter:BaseApp/Preferences/Mod/Sketcher"
    );
    // FreeCAD-CH (ops#640): Esc with no tool running keeps the sketch open, as in Onshape
    setEscapeButtonEnabled(hGrp->GetBool("LeaveSketchWithEscape", false));
    setAutoCloseOnResetEdit(true);

    // FreeCAD-CH (ops#640): other modules' panels first (the Sketch plane box, at the top as in
    // Onshape's sketch dialog)
    for (ContentFactory factory : contentFactories()) {
        if (QWidget* panel = factory(sketchView)) {
            Content.push_back(panel);
        }
    }

    Content.push_back(Messages);
    Content.push_back(ToolSettings);

    // FreeCAD-CH (ops#1411, GUI C4): Onshape's sketch panel holds the plane, the status line and
    // the four checkboxes; the lists and the advanced solver open from the "..." menu
    onshapePanel = Gui::ForkKeymap::isOnshape();
    const bool solverAdvanced = hGrp->GetBool("ShowSolverAdvancedWidget", false);
    if (!onshapePanel) {
        if (solverAdvanced) {
            Content.push_back(SolverAdvanced);
        }

        Content.push_back(Constraints);
        Content.push_back(Elements);

        if (!hGrp->GetBool("ExpandedMessagesWidget", true)) {
            Messages->hideGroupBox();
        }
        if (!hGrp->GetBool("ExpandedSolverAdvancedWidget", false)) {
            SolverAdvanced->hideGroupBox();
        }
        if (!hGrp->GetBool("ExpandedConstraintsWidget", true)) {
            Constraints->hideGroupBox();
        }
        if (!hGrp->GetBool("ExpandedElementsWidget", true)) {
            Elements->hideGroupBox();
        }
    }
    else {
        arrangeOnshapePanel(solverAdvanced);
    }

    connectionToolSettings = sketchView->registerToolChanged(
        std::bind(&SketcherGui::TaskDlgEditSketch::slotToolChanged, this, sp::_1)
    );

    ToolSettings->setHidden(true);

    associateToObject3dView(sketchView->getObject());
}

TaskDlgEditSketch::~TaskDlgEditSketch()
{
    // FreeCAD-CH (ops#1411, GUI C4): a floating panel gives its box back before it goes, so the
    // box is deleted once, with the Content below
    // (a panel the main window already deleted took its box with it)
    std::vector<QWidget*> gone;
    for (auto& [box, panel] : floatingPanels) {
        if (panel) {
            box->setParent(nullptr);
            delete panel.data();
        }
        else {
            gone.push_back(box);
        }
    }
    floatingPanels.clear();
    // a box that went with its panel is forgotten, so no member points at it
    auto forget = [&gone](auto*& member) {
        if (std::ranges::find(gone, static_cast<QWidget*>(member)) != gone.end()) {
            member = nullptr;
        }
    };
    forget(Constraints);
    forget(Elements);
    forget(SolverAdvanced);

    // to make sure to delete the advanced solver panel
    // it must be part to the 'Content' array
    for (QWidget* box : {static_cast<QWidget*>(SolverAdvanced),
                         static_cast<QWidget*>(Constraints),
                         static_cast<QWidget*>(Elements)}) {
        if (!box) {
            continue;
        }
        if (const auto it = std::ranges::find(Content, box); it == Content.end()) {
            Content.push_back(box);
        }
    }

    connectionToolSettings.disconnect();
    connectionLabel.disconnect();
}

void TaskDlgEditSketch::arrangeOnshapePanel(bool solverAdvanced)
{
    // The first box's header is the card's title: the sketch's name, unfoldable (the Sketch plane
    // box when PartDesign gave one, else the status box). The others lose their headers; the
    // tool's options are one row, shown while a tool with options runs (slotToolChanged)
    Gui::TaskView::TaskBox* title = nullptr;
    for (QWidget* wgt : Content) {
        auto box = qobject_cast<Gui::TaskView::TaskBox*>(wgt);
        if (!box) {
            continue;
        }
        if (!title) {
            title = box;
            box->setHeader(true);
            box->setExpandable(false);
        }
        else {
            box->setHeader(false);
        }
    }
    auto sketch = sketchView->getSketchObject();
    if (title && sketch) {
        title->setHeaderText(QString::fromUtf8(sketch->Label.getValue()));
        title->setHeaderIcon(Gui::BitmapFactory().pixmap("Sketcher_Sketch"));
        Messages->setTitleBox(title);
        QPointer<Gui::TaskView::TaskBox> titleBox(title);
        const App::DocumentObjectT sketchT(sketch);
        connectionLabel = sketch->getDocument()->signalChangedObject.connect(
            [titleBox, sketchT](const App::DocumentObject& obj, const App::Property& prop) {
                auto edited = sketchT.getObject();
                if (titleBox && &obj == edited && &prop == &edited->Label) {
                    titleBox->setHeaderText(QString::fromUtf8(edited->Label.getValue()));
                }
            }
        );
    }

    // Each list is made at once in its own floating panel, hidden until "..." opens it: a tool
    // window owned by the main window, so the list is found and kept up to date as in the panel
    auto* lists = new QMenu(Messages);
    auto addList = [this, lists](Gui::TaskView::TaskBox* box, const QString& text, const char* name) {
        auto* panel = new QWidget(Gui::getMainWindow(), Qt::Tool);
        panel->setObjectName(QStringLiteral("sketchFloatingPanel"));
        panel->setWindowTitle(text);
        auto* layout = new QVBoxLayout(panel);
        layout->setContentsMargins(0, 0, 0, 0);
        box->setHeader(false);
        layout->addWidget(box);
        panel->resize(340, 420);
        floatingPanels[box] = panel;

        QAction* action = lists->addAction(text);
        action->setObjectName(QString::fromLatin1(name));
        QPointer<Gui::TaskView::TaskBox> target(box);
        connect(action, &QAction::triggered, this, [this, target]() {
            if (target) {
                showFloating(target);
            }
        });
    };
    addList(Constraints, tr("Constraints"), "sketchConstraintsAction");
    addList(Elements, tr("Elements"), "sketchElementsAction");
    if (solverAdvanced) {
        addList(SolverAdvanced, tr("Advanced solver"), "sketchSolverAction");
    }
    Messages->useMoreMenu(lists);
}

void TaskDlgEditSketch::showFloating(Gui::TaskView::TaskBox* box)
{
    QWidget* panel = floatingPanels[box].data();
    if (!panel) {
        return;
    }
    if (!panel->isVisible()) {
        // Beside the sketch panel, at its top. (ops#1419: measured on the column the status box
        // sits in, since the card's form folds the box itself away and keeps the column)
        const QWidget* column = Messages->parentWidget() ? Messages->parentWidget() : Messages;
        panel->move(Messages->isVisible()
                        ? column->mapToGlobal(QPoint(column->width() + 8, 0))
                        : Gui::getMainWindow()->mapToGlobal(QPoint(0, 0)));
    }
    panel->show();
    panel->raise();
    panel->activateWindow();
}

void TaskDlgEditSketch::slotToolChanged(const std::string& toolname)
{
    bool widgetvisible = false;

    if (toolname != "DSH_None") {
        widgetvisible = sketchView->toolManager.isWidgetVisible();

        ToolSettings->toolChanged(toolname);
    }

    ToolSettings->setHidden(!widgetvisible);
}

//==== calls from the TaskView ===============================================================


void TaskDlgEditSketch::open()
{}

void TaskDlgEditSketch::closed()
{}

void TaskDlgEditSketch::clicked(int)
{}

bool TaskDlgEditSketch::reject()
{
    ViewProviderSketch* view = sketchView;
    std::string document = getDocumentName();  // needed because resetEdit() deletes this instance
    // FreeCAD-CH (ops#640, hands-on R1): Onshape's cancel of a new sketch removes it
    const bool removeSketch = newSketch;
    const App::DocumentObjectT sketchT(view->getObject());
    view->editingCancelled = true;
    Gui::Command::doCommand(Gui::Command::Gui, "Gui.getDocument('%s').resetEdit()", document.c_str());
    view->editingCancelled = false;
    if (removeSketch) {
        removeNewSketch(sketchT);
    }

    return true;
}

bool TaskDlgEditSketch::accept()
{
    std::string document = getDocumentName();  // needed because resetEdit() deletes this instance
    // FreeCAD-CH (ops#640): a new sketch closed while it still waits for its plane, with nothing
    // in it, goes as a cancelled one does: there was nothing to draw on
    auto sketch = dynamic_cast<Sketcher::SketchObject*>(sketchView->getObject());
    const bool removeSketch = newSketch && toolsBlocked && sketch
        && sketch->Geometry.getSize() == 0 && sketch->Constraints.getSize() == 0;
    const App::DocumentObjectT sketchT(sketch);
    Gui::Command::doCommand(Gui::Command::Gui, "Gui.getDocument('%s').resetEdit()", document.c_str());
    if (removeSketch) {
        removeNewSketch(sketchT);
    }
    Gui::Command::doCommand(Gui::Command::Doc, "App.getDocument('%s').recompute()", document.c_str());

    return true;
}

void TaskDlgEditSketch::saveDialogState() const
{
    // FreeCAD-CH (ops#1411, GUI C4): Onshape's panel folds nothing, so it has no fold to keep
    if (onshapePanel) {
        return;
    }
    ParameterGrp::handle hGrp = App::GetApplication().GetParameterGroupByPath(
        "User parameter:BaseApp/Preferences/Mod/Sketcher"
    );
    hGrp->SetBool("ExpandedMessagesWidget", Messages->isGroupVisible());
    hGrp->SetBool("ExpandedSolverAdvancedWidget", SolverAdvanced->isGroupVisible());
    hGrp->SetBool("ExpandedConstraintsWidget", Constraints->isGroupVisible());
    hGrp->SetBool("ExpandedElementsWidget", Elements->isGroupVisible());
}

QDialogButtonBox::StandardButtons TaskDlgEditSketch::getStandardButtons() const
{
    return QDialogButtonBox::Ok | QDialogButtonBox::Cancel;
}

void TaskDlgEditSketch::autoClosedOnResetEdit()
{
    saveDialogState();
}

void TaskDlgEditSketch::autoClosedOnClosedView()
{
    // FreeCAD-CH (ops#640): the view (or its document) closing is no cancel: the sketch stays
    newSketch = false;
    // Make sure the edit mode is exited when the view is closed.
    reject();
}

#include "moc_TaskDlgEditSketch.cpp"
