// SPDX-License-Identifier: LGPL-2.1-or-later

/****************************************************************************
 *                                                                          *
 *   This file is part of the FreeCAD CAx development system.               *
 *                                                                          *
 *   This library is free software; you can redistribute it and/or          *
 *   modify it under the terms of the GNU Library General Public            *
 *   License as published by the Free Software Foundation; either           *
 *   version 2 of the License, or (at your option) any later version.       *
 *                                                                          *
 *   This library  is distributed in the hope that it will be useful,       *
 *   but WITHOUT ANY WARRANTY; without even the implied warranty of         *
 *   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the          *
 *   GNU Library General Public License for more details.                   *
 *                                                                          *
 *   You should have received a copy of the GNU Library General Public      *
 *   License along with this library; see the file COPYING.LIB. If not,     *
 *   write to the Free Software Foundation, Inc., 59 Temple Place,          *
 *   Suite 330, Boston, MA  02111-1307, USA                                 *
 *                                                                          *
 ****************************************************************************/

#include <cstring>

#include <QLabel>
#include <QMenu>
#include <QSizePolicy>
#include <QTimer>
#include <QToolButton>

#include <App/Application.h>

#include "ContextBar.h"
#include "Application.h"
#include "Command.h"
#include "ForkKeymap.h"
#include "MainWindow.h"
#include "Workbench.h"
#include "WorkbenchManager.h"

using namespace Gui;

QPointer<ContextBar> ContextBar::self;

namespace
{

// A group whose caption is this sits at the bar's right end
constexpr const char* rightEnd = ">";

using Group = ContextBar::Group;

// FreeCAD-CH (ops#1401): the rows of notes/gui-overhaul-design.md 1.13, in Onshape's order. The
// manipulators' commands (Thicken, Scale, Offset surface, Transform, Insert DXF) are named here
// directly: their modifyToolBars only runs for a workbench's own toolbars, which the switch removes.
const std::vector<Group>& partStudio()
{
    static const std::vector<Group> rows = {
        {"", {"Std_Undo", "Std_Redo"}, {}},
        {"Sketch", {"PartDesign_NewSketch"}, {}},
        {"Create",
         {"PartDesign_Pad", "PartDesign_Revolution", "PartDesign_AdditivePipe", "PartDesign_AdditiveLoft"},
         {"PartDesign_AdditiveHelix", "PartDesign_Thicken", "PartDesign_CompPrimitiveAdditive"}},
        {"Modify",
         {"PartDesign_Fillet", "PartDesign_Chamfer", "PartDesign_Hole"},
         {"PartDesign_Thickness",
          "PartDesign_Draft",
          "PartDesign_ScalePart",
          "PartDesign_OffsetSurface",
          "PartDesign_TransformParts"}},
        {"Pattern",
         {"PartDesign_PolarPattern", "PartDesign_Mirrored"},
         {"PartDesign_LinearPattern",
          "PartDesign_CurvePattern",
          "PartDesign_FaceLinearPattern",
          "PartDesign_FacePolarPattern",
          "PartDesign_FaceMirrored",
          "PartDesign_MultiTransform"}},
        {"Parts", {"PartDesign_Boolean"}, {"PartDesign_Split", "PartDesign_MergeParts", "PartDesign_Derived"}},
        {"Construct",
         {"PartDesign_Plane", "Std_AddVariable"},
         {"PartDesign_Line", "PartDesign_Point", "PartDesign_CoordinateSystem"}},
        {rightEnd, {"Std_ViewFitAll", "Std_ViewGroup", "Std_DrawStyle"}, {}},
    };
    return rows;
}

// One Dimension, one Coincident, one Horizontal/Vertical: the Sketcher's four toolbar settings
// (dimensioning tools, unified coincident, auto horizontal/vertical) don't apply to this bar
const std::vector<Group>& sketch()
{
    static const std::vector<Group> rows = {
        {"Draw",
         {"Sketcher_CreateLine", "Sketcher_CompCreateRectangles", "Sketcher_CreateCircle", "Sketcher_CreateArc"},
         {"Sketcher_Create3PointArc",
          "Sketcher_CreatePolyline",
          "Sketcher_CompCreateConic",
          "Sketcher_CompCreateRegularPolygon",
          "Sketcher_CompSlot",
          "Sketcher_CompCreateBSpline",
          "Sketcher_CreatePoint",
          "Sketcher_CreateText"}},
        {"Edit",
         {"Sketcher_CompCreateFillets", "Sketcher_Trimming", "Sketcher_Offset", "Sketcher_Symmetry"},
         {"Sketcher_Extend",
          "Sketcher_Split",
          "Sketcher_CircularPattern",
          "Sketcher_LinearPattern",
          "Sketcher_CompCurveEdition"}},
        {"", {"Sketcher_CompExternal"}, {"Sketcher_InsertDxf"}},
        {"", {"Sketcher_ToggleConstruction"}, {}},
        {"Constrain",
         {"Sketcher_Dimension",
          "Sketcher_ConstrainCoincidentUnified",
          "Sketcher_CompHorVer",
          "Sketcher_ConstrainParallel",
          "Sketcher_ConstrainPerpendicular",
          "Sketcher_ConstrainTangent",
          "Sketcher_ConstrainEqual"},
         {"Sketcher_ConstrainConcentric",
          "Sketcher_ConstrainMidpoint",
          "Sketcher_ConstrainPierce",
          "Sketcher_ConstrainSymmetric",
          "Sketcher_ConstrainBlock",
          "Sketcher_ConstrainLock"}},
        {"", {"PartDesign_Pad", "PartDesign_Revolution"}, {}},
        {rightEnd, {"Std_ViewFitAll", "Std_ViewGroup", "Std_DrawStyle"}, {}},
    };
    return rows;
}

// FreeCAD-CH (ops#1405, row S3): "Mate" is the one word for joints on the bar
const std::vector<Group>& assembly()
{
    static const std::vector<Group> rows = {
        {"", {"Std_Undo", "Std_Redo"}, {}},
        {"", {"Assembly_Insert"}, {}},
        {"Mate",
         {"Assembly_CreateJointFixed",
          "Assembly_CreateJointRevolute",
          "Assembly_CreateJointSlider",
          "Assembly_CreateJointPlanar",
          "Assembly_CreateJointCylindrical",
          "Assembly_CreateJointBall",
          "Assembly_CreateJointParallel"},
         {"Assembly_CreateJointDistance",
          "Assembly_CreateJointPerpendicular",
          "Assembly_CreateJointAngle",
          "Assembly_CreateJointRackPinion",
          "Assembly_CreateJointScrew",
          "Assembly_CreateJointGearBelt",
          "Assembly_CreateJointRigidGroup",
          "Assembly_ToggleGrounded"}},
        {"Pattern", {"Assembly_CreatePatternLinear", "Assembly_CreatePatternCircular"}, {}},
        {"", {"Assembly_ToggleSnapMode", "Assembly_ToggleShowMatesMode"}, {}},
        {"Tools",
         {},
         {"Assembly_SolveAssembly",
          "Assembly_CreateView",
          "Assembly_CreateSnapshot",
          "Assembly_CreateSimulation",
          "Assembly_CreateBom",
          "Assembly_ExportASMT"}},
        {rightEnd, {"Std_ViewFitAll", "Std_ViewGroup", "Std_DrawStyle"}, {}},
    };
    return rows;
}

// Short on purpose: the team had no drawings in Onshape (design row S3)
const std::vector<Group>& drawing()
{
    static const std::vector<Group> rows = {
        {"", {"Std_Undo", "Std_Redo"}, {}},
        {"Insert",
         {"TechDraw_View"},
         {"TechDraw_ProjectionGroup",
          "TechDraw_SectionView",
          "TechDraw_ComplexSection",
          "TechDraw_DetailView",
          "TechDraw_BrokenView",
          "TechDraw_ActiveView",
          "TechDraw_PageDefault"}},
        {"Dimension",
         {"TechDraw_Dimension"},
         {"TechDraw_LengthDimension",
          "TechDraw_HorizontalDimension",
          "TechDraw_VerticalDimension",
          "TechDraw_RadiusDimension",
          "TechDraw_DiameterDimension",
          "TechDraw_AngleDimension",
          "TechDraw_3PtAngleDimension",
          "TechDraw_AreaDimension"}},
        {"Annotate",
         {"TechDraw_Balloon", "TechDraw_LeaderLine", "TechDraw_FaceCenterLine", "TechDraw_Hatch"},
         {"TechDraw_2LineCenterLine",
          "TechDraw_2PointCenterLine",
          "TechDraw_RichTextAnnotation",
          "TechDraw_WeldSymbol",
          "TechDraw_SurfaceFinishSymbols",
          "TechDraw_GeometricHatch"}},
        {"", {"TechDraw_ExportPagePDF"}, {"TechDraw_ExportPageDXF", "TechDraw_ExportPageSVG", "TechDraw_PrintAll"}},
    };
    return rows;
}

ParameterGrp::handle shellParams()
{
    return App::GetApplication().GetParameterGroupByPath(Shell::paramPath);
}

}  // namespace

const std::vector<ContextBar::Group>& ContextBar::table(Shell::Context context)
{
    static const std::vector<Group> none;
    switch (context) {
        case Shell::Context::PartStudio:
            return partStudio();
        case Shell::Context::Sketch:
            return sketch();
        case Shell::Context::Assembly:
            return assembly();
        case Shell::Context::Drawing:
            return drawing();
        default:
            return none;
    }
}

bool ContextBar::captionsOn()
{
    return shellParams()->GetBool("ContextBarCaptions", true);
}

void ContextBar::create(MainWindow* mw)
{
    if (!self && mw) {
        self = new ContextBar(mw);
    }
}

ContextBar* ContextBar::instance()
{
    return self;
}

ContextBar::ContextBar(MainWindow* mw)
    : QToolBar(mw)
{
    setObjectName(QStringLiteral("ContextBar"));
    setWindowTitle(tr("Context bar"));
    setMovable(false);
    setFloatable(false);
    // Not one of the workbench toolbars: ToolBarManager leaves a toolbar whose toggle action is
    // hidden alone, and the toolbar menu doesn't list it
    toggleViewAction()->setVisible(false);
    mw->addToolBar(Qt::TopToolBarArea, this);
    hide();

    if (Shell* shell = Shell::instance()) {
        connect(shell, &Shell::contextChanged, this, [this](const QString&) { scheduleRebuild(); });
    }
    // A workbench's commands exist once it is loaded: build again after each activation
    workbenchConnection = Application::Instance->signalActivateWorkbench.connect(
        [this](const char*) { scheduleRebuild(); }
    );
    wasOn = Shell::contextBarOn();
    shellParams()->Attach(this);
    ForkKeymap::preferenceGroup()->Attach(this);
    scheduleRebuild();
}

ContextBar::~ContextBar()
{
    shellParams()->Detach(this);
    ForkKeymap::preferenceGroup()->Detach(this);
}

void ContextBar::OnChange(Base::Subject<const char*>& caller, const char* reason)
{
    (void)caller;
    (void)reason;
    // The switch takes effect at once, whether Shell/ContextBar or the keymap changed it: the
    // active workbench builds its toolbars again, or none (Workbench::toolBarsToBuild). Without
    // this a keymap change at run time left no toolbars at all until the next activation
    const bool on = Shell::contextBarOn();
    if (on != wasOn) {
        wasOn = on;
        QTimer::singleShot(0, this, [] {
            if (Workbench* active = WorkbenchManager::instance()->active()) {
                active->activate();
            }
        });
    }
    scheduleRebuild();
}

void ContextBar::scheduleRebuild()
{
    if (pending) {
        return;
    }
    pending = true;
    QTimer::singleShot(0, this, [this] {
        pending = false;
        rebuild();
    });
}

void ContextBar::rebuild()
{
    // The commands' actions belong to their commands; the separators and the widget actions
    // made by addSeparator() and addWidget() belong to the bar and would pile up otherwise. Later,
    // not now: a rebuild can come while an overflow menu's button is still on the stack
    const QList<QAction*> old = actions();
    clear();
    for (QAction* action : old) {
        if (action->parent() == this) {
            action->deleteLater();
        }
    }
    for (const auto& widget : widgets) {
        if (widget) {
            widget->deleteLater();
        }
    }
    widgets.clear();
    built.clear();

    Shell* shell = Shell::instance();
    const auto& rows = table(shell ? shell->context() : Shell::Context::None);
    if (!Shell::contextBarOn() || rows.empty()) {
        hide();
        return;
    }

    CommandManager& commands = Application::Instance->commandManager();
    const bool captions = captionsOn();
    bool first = true;
    for (const Group& group : rows) {
        Shown shownGroup;
        const bool right = std::strcmp(group.caption, rightEnd) == 0;
        shownGroup.caption = right ? "" : group.caption;
        if (right) {
            auto spacer = new QWidget(this);
            spacer->setSizePolicy(QSizePolicy::Expanding, QSizePolicy::Preferred);
            addWidget(spacer);
            widgets.emplace_back(spacer);
        }
        else if (!first) {
            addSeparator();
        }
        first = false;
        if (captions && !shownGroup.caption.empty()) {
            auto label = new QLabel(tr(group.caption), this);
            label->setObjectName(QStringLiteral("ContextBarCaption"));
            label->setContentsMargins(4, 0, 2, 0);
            label->setEnabled(false);  // drawn as a quiet caption
            addWidget(label);
            widgets.emplace_back(label);
        }
        for (const char* name : group.front) {
            if (commands.getCommandByName(name) && commands.addTo(name, this)) {
                shownGroup.front.emplace_back(name);
            }
        }
        if (!group.more.empty()) {
            auto menu = new QMenu(this);
            for (const char* name : group.more) {
                if (commands.getCommandByName(name) && commands.addTo(name, menu)) {
                    shownGroup.more.emplace_back(name);
                }
            }
            if (shownGroup.more.empty()) {
                delete menu;
            }
            else {
                auto more = new QToolButton(this);
                more->setObjectName(QStringLiteral("ContextBarMore"));
                more->setProperty("caption", QString::fromLatin1(group.caption));
                more->setArrowType(Qt::DownArrow);
                more->setAutoRaise(true);
                more->setPopupMode(QToolButton::InstantPopup);
                more->setToolTip(tr("More tools"));
                more->setMenu(menu);
                addWidget(more);
                widgets.emplace_back(more);
                widgets.emplace_back(menu);
            }
        }
        built.push_back(std::move(shownGroup));
    }
    show();
}

#include "moc_ContextBar.cpp"
