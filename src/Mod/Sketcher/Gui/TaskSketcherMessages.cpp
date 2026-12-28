// SPDX-License-Identifier: LGPL-2.1-or-later

/***************************************************************************
 *   Copyright (c) 2011 Jürgen Riegel <juergen.riegel@web.de>              *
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

#include <QAction>
#include <QApplication>
#include <QMenu>
#include <QCheckBox>
#include <QFrame>
#include <QBoxLayout>
#include <QLayout>
#include <QToolButton>

#include <Gui/Application.h>
#include <Gui/BitmapFactory.h>
#include <Gui/ForkKeymap.h>
#include <Gui/Selection/Selection.h>
#include <Gui/Command.h>
#include <Gui/CommandT.h>
#include <Gui/Widgets.h>
#include <Mod/Sketcher/App/SketchObject.h>

#include "Command.h"
#include "TaskSketcherMessages.h"
#include "Utils.h"
#include "ViewProviderSketch.h"


// clang-format off
using namespace SketcherGui;
using namespace Gui::TaskView;
namespace sp = std::placeholders;

TaskSketcherMessages::TaskSketcherMessages(ViewProviderSketch* sketchView)
    : TaskSolverMessages(Gui::BitmapFactory().pixmap("Sketcher_Sketch"), tr("Sketch Edit"))
    , sketchView(sketchView)
{
    createSettingsButtonActions();
    createRepeatedLink();
    offerTimer.setSingleShot(true);
    connect(&offerTimer, &QTimer::timeout, this, [this]() { offerShown = true; });

    // FreeCAD-CH (ops#640 polish P4): Onshape's sketch dialog checkboxes, under the solver's
    // message and in Onshape's order. Disable imprinting is the sketch's own (a property, one undo
    // step); Show constraints and Show expressions are the user's preferences, whose observer in
    // edit mode (EditModeCoinManager) redraws the sketch.
    auto* disableImprinting = new QCheckBox(tr("Disable imprinting"));
    disableImprinting->setObjectName(QStringLiteral("disableImprinting"));
    disableImprinting->setToolTip(tr("The edges of the face the sketch lies on don't split its "
        "regions"));
    disableImprinting->setChecked(sketchView->getSketchObject()->DisableImprinting.getValue());
    groupLayout()->addWidget(disableImprinting);
    connect(disableImprinting, &QCheckBox::toggled, this, [this](bool checked) {
        auto* sketch = this->sketchView->getSketchObject();
        if (sketch->DisableImprinting.getValue() == checked) {
            return;
        }
        this->sketchView->getDocument()->openCommand(QT_TRANSLATE_NOOP("Command", "Disable imprinting"));
        Gui::cmdAppObjectArgs(sketch, "DisableImprinting = %s", checked ? "True" : "False");
        this->sketchView->getDocument()->commitCommand();
        tryAutoRecomputeIfNotSolve(sketch);
    });

    // FreeCAD-CH (ops#640 polish P1): Onshape's "Show constraints"
    auto* showConstraints = new QCheckBox(tr("Show constraints"));
    showConstraints->setObjectName(QStringLiteral("showConstraints"));
    showConstraints->setToolTip(tr("Draws every constraint. Off, only the dimensions and the "
        "constraints of the curve or point under the cursor are drawn"));
    showConstraints->setChecked(ViewProviderSketch::showConstraintsPreference());
    groupLayout()->addWidget(showConstraints);
    connect(showConstraints, &QCheckBox::toggled, this, [](bool checked) {
        ViewProviderSketch::setShowConstraintsPreference(checked);
    });

    auto* showExpressions = new QCheckBox(tr("Show expressions"));
    showExpressions->setObjectName(QStringLiteral("showExpressions"));
    showExpressions->setToolTip(tr("A dimension set by an expression shows the expression "
        "instead of its value"));
    showExpressions->setChecked(ViewProviderSketch::showExpressionsPreference());
    groupLayout()->addWidget(showExpressions);
    connect(showExpressions, &QCheckBox::toggled, this, [](bool checked) {
        ViewProviderSketch::setShowExpressionsPreference(checked);
    });

    // FreeCAD-CH (ops#640 polish P1b): Onshape's "Show errors", its fourth box
    auto* showErrors = new QCheckBox(tr("Show errors"));
    showErrors->setObjectName(QStringLiteral("showErrors"));
    showErrors->setToolTip(tr("Draws the conflicting, redundant and malformed constraints"));
    showErrors->setChecked(ViewProviderSketch::showErrorsPreference());
    groupLayout()->addWidget(showErrors);
    connect(showErrors, &QCheckBox::toggled, this, [](bool checked) {
        ViewProviderSketch::setShowErrorsPreference(checked);
    });

    // FreeCAD-CH (ops#1411, GUI C4): under the Onshape keymap the status is Onshape's one line,
    // "4 degrees of freedom" (still the link selecting what is free) or "Fully defined"
    connectionSetUp = sketchView->signalSetUp.connect(
        [this](const QString& state, const QString& msg, const QString& link, const QString& linkText) {
            if (Gui::ForkKeymap::isOnshape() && state == QStringLiteral("under_constrained")) {
                const int dofs = this->sketchView->getSketchObject()->getLastDoF();
                slotSetUp(state, QString(), link,
                          dofs == 1 ? tr("1 degree of freedom")
                                    : tr("%n degrees of freedom", "", dofs));
            }
            else if (Gui::ForkKeymap::isOnshape() && state == QStringLiteral("fully_constrained")) {
                slotSetUp(state, tr("Fully defined"), link, linkText);
            }
            else {
                slotSetUp(state, msg, link, linkText);
            }
            updateRepeatedLink(state);
        });
    connectionTitle = sketchView->signalSetUp.connect(
        [this](const QString& state, const QString&, const QString&, const QString&) {
            lastState = state;
            updateTitleColour(state);
        });
}

TaskSketcherMessages::~TaskSketcherMessages()
{
    connectionSetUp.disconnect();
    connectionTitle.disconnect();
}

void TaskSketcherMessages::updateTitleColour(const QString& state)
{
    // The box's title is the header's one tool button (QSint's TaskHeader holds the title and
    // the fold arrow, a label)
    QToolButton* title = nullptr;
    QWidget* box = titleBox ? titleBox.data() : this;
    for (auto* frame : box->findChildren<QFrame*>()) {
        if (QLatin1String(frame->metaObject()->className()) == QLatin1String("QSint::TaskHeader")) {
            title = frame->findChild<QToolButton*>();
            break;
        }
    }
    if (!title) {
        return;
    }
    const bool failed = state == QStringLiteral("conflicting_constraints")
        || state == QStringLiteral("malformed_constraints")
        || sketchView->getSketchObject()->getLastSolvedAroundConflict();
    // Onshape's error title red (#AA252D, PL3a and PL4c, as the feature dialogs' title); the FreeCAD
    // keymap keeps the scheme's colour
    title->setStyleSheet(Gui::ForkKeymap::isOnshape() && failed
                             ? QStringLiteral("color: #AA252D;")
                             : QString());
}

// With the box, not at the first repeat: the card (chshell/formspecs/sketcher.py) moves the status
// line's widgets into its own row as the dialog opens, before the first solve (ops#1515)
void TaskSketcherMessages::createRepeatedLink()
{
    auto* status = findChild<Gui::UrlLabel*>(QStringLiteral("labelStatusLink"));
    auto* row = status && status->parentWidget() ? qobject_cast<QBoxLayout*>(status->parentWidget()->layout())
                                                 : nullptr;
    if (!row) {
        return;
    }
    repeatedLink = new Gui::UrlLabel(status->parentWidget());
    repeatedLink->setObjectName(QStringLiteral("repeatedConstraintsLink"));
    repeatedLink->setLaunchExternal(false);
    repeatedLink->setUrl(QStringLiteral("#repeated"));
    repeatedLink->setStyleSheet(QStringLiteral("color: palette(mid);"));
    repeatedLink->setToolTip(tr("Constraints that repeat what the others impose and agree with "
                                "them. Selects these constraints."));
    row->insertWidget(row->indexOf(status) + 1, repeatedLink);
    repeatedLink->hide();
    connect(repeatedLink, &Gui::UrlLabel::linkClicked, this, [](const QString&) {
        Gui::Application::Instance->commandManager().runCommandByName(
            "Sketcher_SelectRedundantConstraints");
    });
}

void TaskSketcherMessages::updateRepeatedLink(const QString& state)
{
    if (!repeatedLink) {
        return;
    }
    const Sketcher::SketchObject* sketch = sketchView->getSketchObject();
    const int repeats = static_cast<int>(sketch->getLastRedundant().size());
    // the DoF states only: a conflict, malformed constraints or a failed solve outrank the repeats
    const bool dofState = state == QStringLiteral("under_constrained")
        || state == QStringLiteral("fully_constrained")
        || state == QStringLiteral("partially_redundant_constraints");
    const bool shown = Gui::ForkKeymap::isOnshape() && dofState && repeats > 0
        && !sketch->getLastSolvedAroundConflict() && sketchView->solverMarks().quietRepeats;
    const QString text = repeats == 1 ? tr("1 repeated constraint")
                                      : tr("%n repeated constraints", "", repeats);
    repeatedLink->setText(shown ? text : QString());
    repeatedLink->setVisible(shown);
}

void TaskSketcherMessages::setTitleBox(QWidget* box)
{
    titleBox = box;
    updateTitleColour(lastState);
}

void TaskSketcherMessages::useMoreMenu(QMenu* lists)
{
    QToolButton* settings = getSettingsButton();
    auto* update = findChild<QToolButton*>(QStringLiteral("manualUpdate"));
    QLayout* row = settings->parentWidget()->layout();
    if (!row) {
        return;
    }
    lists->setParent(this, lists->windowFlags());
    lists->addSeparator();
    QAction* updateAction = lists->addAction(
        Gui::BitmapFactory().iconFromTheme("view-refresh"), tr("Update"));
    updateAction->setObjectName(QStringLiteral("sketchUpdateAction"));
    updateAction->setToolTip(update ? update->toolTip() : QString());
    connect(updateAction, &QAction::triggered, this, []() { Gui::Command::updateActive(); });
    if (QMenu* menu = settings->menu()) {
        menu->setTitle(tr("Settings"));
        menu->setIcon(settings->icon());
        lists->addMenu(menu);
    }
    if (update) {
        update->hide();
    }
    settings->hide();

    auto* more = new QToolButton(settings->parentWidget());
    more->setObjectName(QStringLiteral("sketchMoreButton"));
    more->setText(QStringLiteral("..."));
    more->setToolTip(tr("Constraints, elements, update and settings"));
    more->setAutoRaise(true);
    more->setPopupMode(QToolButton::InstantPopup);
    more->setMenu(lists);
    row->addWidget(more);
}

void TaskSketcherMessages::offerTurnedLines(const std::vector<int>& constraints)
{
    if (constraints == offered) {
        return;
    }
    offered = constraints;
    offerShown = false;
    offerTimer.stop();
    // Counted from when the event loop runs again, so that a click made while the line read something
    // else (the second of a double click, one during a long recompute) comes too early
    QTimer::singleShot(0, this, [this]() { offerTimer.start(QApplication::doubleClickInterval()); });
}

void TaskSketcherMessages::acceptTurnedLines()
{
    // a change since the line was written would have renewed it
    if (!offerShown || offered.empty() || offered != sketchView->turnedToAccept()) {
        return;
    }
    std::string indices;
    for (int index : offered) {
        indices += (indices.empty() ? "" : ", ") + std::to_string(index);
    }
    Sketcher::SketchObject* sketch = sketchView->getSketchObject();
    // the sketch's own document: another one can be active while this panel shows
    const int step = sketch->getDocument()->setActiveTransaction(
        App::TransactionName {.name = QT_TRANSLATE_NOOP("Command", "Accept turned lines"),
                              .temporary = false});
    try {
        Gui::cmdAppObjectArgs(sketch, "acceptTurnedConstraints([%s])", indices);
    }
    catch (const Base::Exception& e) {
        Gui::Command::abortCommand(step);
        e.reportException();
        return;
    }
    try {
        Gui::cmdAppDocument(sketch->getDocument(), "recompute()");
    }
    catch (const Base::Exception& e) {
        e.reportException();
    }
    Gui::Command::commitCommand(step);
}

void TaskSketcherMessages::updateToolTip(const QString& link)
{
    const bool turned = link == QStringLiteral("#turnedlines");
    offerTurnedLines(turned ? sketchView->turnedToAccept() : std::vector<int>());
    if (link == QStringLiteral("#conflicting")) {
        setLinkTooltip(tr("Selects these conflicting constraints"));
    }
    else if (link == QStringLiteral("#redundant")) {
        setLinkTooltip(tr("Selects these redundant constraints"));
    }
    else if (link == QStringLiteral("#dofs")) {
        setLinkTooltip(tr("The sketch has unconstrained elements giving rise to those "
            "Degrees Of Freedom. Selects these unconstrained elements."));
    }
    else if (link == QStringLiteral("#malformed")) {
        setLinkTooltip(tr("Selects these malformed constraints"));
    }
    else if (turned) {  // FreeCAD-CH (ops#1455)
        setLinkTooltip(tr("A recompute turned these lines, and they could have turned the other way. "
                          "Accepts them as they run, in one undo step."));
    }
    else if (link == QStringLiteral("#closestmatches")) {  // FreeCAD-CH (ops#644)
        setLinkTooltip(tr("Each missing reference takes its closest match, in one undo step. "
                          "Repair References, in the sketch's menu in the tree, lists every "
                          "candidate."));
    }
    else if (link == QStringLiteral("#partiallyredundant")) {
        setLinkTooltip(
            tr("Some constraints in combination are partially redundant. Selects these "
               "partially redundant constraints."));
    }
}

void TaskSketcherMessages::onLabelStatusLinkClicked(const QString& str)
{
    // FreeCAD-CH (ops#1455): the link's text names what was not applied first, which need not be in
    // the list its command selects: selected with it
    auto selectNotApplied = [this]() {
        const auto* obj = sketchView->getSketchObject();
        if (!Gui::ForkKeymap::isOnshape() || !obj->getLastSolvedAroundConflict()) {
            return;
        }
        for (int index : obj->getLastNotApplied()) {
            Gui::Selection().addSelection(
                obj->getDocument()->getName(),
                obj->getNameInDocument(),
                Sketcher::PropertyConstraintList::getConstraintName(index).c_str()
            );
        }
    };
    if (str == QStringLiteral("#conflicting")) {
        Gui::Application::Instance->commandManager().runCommandByName("Sketcher_SelectConflictingConstraints");
        selectNotApplied();
        // FreeCAD-CH (ops#1455 PR 4, 3a): the conflict in view when it is off screen
        if (Gui::ForkKeymap::isOnshape()) {
            sketchView->fitViewToConstraints(sketchView->solverMarks().conflicting);
        }
    }
    else if (str == QStringLiteral("#redundant")) {
        Gui::Application::Instance->commandManager().runCommandByName("Sketcher_SelectRedundantConstraints");
        selectNotApplied();
        // FreeCAD-CH (ops#1455 PR 4, 3a): a repeat that does not hold, solved around, is the
        // conflict (its link is this one)
        if (Gui::ForkKeymap::isOnshape() && sketchView->getSketchObject()->getLastSolvedAroundConflict()) {
            std::set<int> repeats;
            for (int number : sketchView->getSketchObject()->getLastRedundant()) {
                repeats.insert(number - 1);
            }
            sketchView->fitViewToConstraints(repeats);
        }
    }
    else if (str == QStringLiteral("#dofs")) {
        Gui::Application::Instance->commandManager().runCommandByName("Sketcher_SelectElementsWithDoFs");
    }
    else if (str == QStringLiteral("#malformed")) {
        Gui::Application::Instance->commandManager().runCommandByName("Sketcher_SelectMalformedConstraints");
    }
    else if (str == QStringLiteral("#closestmatches")) {  // FreeCAD-CH (ops#644)
        Gui::Application::Instance->commandManager().runCommandByName("Sketcher_UseClosestReferenceMatches");
    }
    else if (str == QStringLiteral("#turnedlines")) {  // FreeCAD-CH (ops#1455)
        acceptTurnedLines();
    }
    else if (str == QStringLiteral("#partiallyredundant")) {
        Gui::Application::Instance->commandManager().runCommandByName("Sketcher_SelectPartiallyRedundantConstraints");
        selectNotApplied();
    }
}

void TaskSketcherMessages::createSettingsButtonActions()
{
    QToolButton* btn = getSettingsButton();
    btn->show();

    // Set Auto Update in the 'Manual Update' button menu.
    ParameterGrp::handle hGrp = App::GetApplication().GetParameterGroupByPath(
        "User parameter:BaseApp/Preferences/Mod/Sketcher");
    bool state = hGrp->GetBool("AutoRecompute", false);

    sketchView->getSketchObject()->noRecomputes = !state;

    auto* autoUpdateAction = new QWidgetAction(this);
    auto* containerWidget = new QWidget();
    auto* layout = new QGridLayout(containerWidget);
    auto* checkbox = new QCheckBox(tr("Auto-update"));
    checkbox->setToolTip(tr("Executes a recomputation of active document after every sketch action"));
    checkbox->setChecked(state);
    layout->addWidget(checkbox, 0, 0, 1, 2);
    containerWidget->setLayout(layout);
    autoUpdateAction->setDefaultWidget(containerWidget);

    connect(checkbox, &QCheckBox::toggled, this, [this](bool checked) {
        ParameterGrp::handle hGrp = App::GetApplication().GetParameterGroupByPath(
            "User parameter:BaseApp/Preferences/Mod/Sketcher");
        hGrp->SetBool("AutoRecompute", checked);
        sketchView->getSketchObject()->noRecomputes = !checked;
    });

    auto* gridAction = new GridSpaceAction(this);
    auto* snapAction = new SnapSpaceAction(this);
    auto* renderingAction = new RenderingOrderAction(this);

    QMenu* myMenu = new QMenu(this);
    myMenu->addAction(autoUpdateAction);
    myMenu->addSeparator();
    myMenu->addAction(gridAction);
    myMenu->addSeparator();
    myMenu->addAction(snapAction);
    myMenu->addSeparator();
    myMenu->addAction(renderingAction);
    btn->setMenu(myMenu);

    QObject::connect(myMenu, &QMenu::aboutToShow, [gridAction, snapAction, renderingAction]() {
        gridAction->updateWidget();
        snapAction->updateWidget(true);
        renderingAction->updateWidget();
    });

    QObject::connect(btn, &QToolButton::clicked, btn, &QToolButton::showMenu);
}

#include "moc_TaskSketcherMessages.cpp"
// clang-format on
