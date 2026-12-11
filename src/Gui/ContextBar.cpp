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
#include <map>

#include <QApplication>
#include <QHelpEvent>
#include <QLabel>
#include <QMenu>
#include <QSizePolicy>
#include <QTextDocumentFragment>
#include <QTimer>
#include <QToolButton>
#include <QToolTip>

#include <App/Application.h>

#include "ContextBar.h"
#include "Action.h"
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
        {"", {"Std_Undo", "Std_Redo"}, {}},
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

// FreeCAD-CH (ops#1407, row S4): Undo and Redo head every bar; the Variable Studio has no other
const std::vector<Group>& variableStudio()
{
    static const std::vector<Group> rows = {
        {"", {"Std_Undo", "Std_Redo"}, {}},
    };
    return rows;
}

// FreeCAD-CH (ops#1407, row S4, the text pass deferred from S2): the bar's names, one style,
// sentence case, Onshape's words. Only the bar shows them; the commands keep their own texts
const std::map<std::string, const char*>& entryNames()
{
    static const std::map<std::string, const char*> names = {
        {"Std_Undo", QT_TRANSLATE_NOOP("ContextBar", "Undo")},
        {"Std_Redo", QT_TRANSLATE_NOOP("ContextBar", "Redo")},
        {"PartDesign_NewSketch", QT_TRANSLATE_NOOP("ContextBar", "Sketch")},
        {"PartDesign_Pad", QT_TRANSLATE_NOOP("ContextBar", "Extrude")},
        {"PartDesign_Revolution", QT_TRANSLATE_NOOP("ContextBar", "Revolve")},
        {"PartDesign_AdditivePipe", QT_TRANSLATE_NOOP("ContextBar", "Sweep")},
        {"PartDesign_AdditiveLoft", QT_TRANSLATE_NOOP("ContextBar", "Loft")},
        {"PartDesign_AdditiveHelix", QT_TRANSLATE_NOOP("ContextBar", "Helix")},
        {"PartDesign_Thicken", QT_TRANSLATE_NOOP("ContextBar", "Thicken")},
        {"PartDesign_CompPrimitiveAdditive", QT_TRANSLATE_NOOP("ContextBar", "Primitive")},
        {"PartDesign_Fillet", QT_TRANSLATE_NOOP("ContextBar", "Fillet")},
        {"PartDesign_Chamfer", QT_TRANSLATE_NOOP("ContextBar", "Chamfer")},
        {"PartDesign_Hole", QT_TRANSLATE_NOOP("ContextBar", "Hole")},
        {"PartDesign_Thickness", QT_TRANSLATE_NOOP("ContextBar", "Shell")},
        {"PartDesign_Draft", QT_TRANSLATE_NOOP("ContextBar", "Draft")},
        {"PartDesign_ScalePart", QT_TRANSLATE_NOOP("ContextBar", "Scale")},
        {"PartDesign_OffsetSurface", QT_TRANSLATE_NOOP("ContextBar", "Offset surface")},
        {"PartDesign_TransformParts", QT_TRANSLATE_NOOP("ContextBar", "Transform")},
        {"PartDesign_PolarPattern", QT_TRANSLATE_NOOP("ContextBar", "Circular pattern")},
        {"PartDesign_Mirrored", QT_TRANSLATE_NOOP("ContextBar", "Mirror")},
        {"PartDesign_LinearPattern", QT_TRANSLATE_NOOP("ContextBar", "Linear pattern")},
        {"PartDesign_CurvePattern", QT_TRANSLATE_NOOP("ContextBar", "Curve pattern")},
        {"PartDesign_FaceLinearPattern", QT_TRANSLATE_NOOP("ContextBar", "Face linear pattern")},
        {"PartDesign_FacePolarPattern", QT_TRANSLATE_NOOP("ContextBar", "Face circular pattern")},
        {"PartDesign_FaceMirrored", QT_TRANSLATE_NOOP("ContextBar", "Face mirror")},
        {"PartDesign_MultiTransform", QT_TRANSLATE_NOOP("ContextBar", "Multi-transform")},
        {"PartDesign_Boolean", QT_TRANSLATE_NOOP("ContextBar", "Boolean")},
        {"PartDesign_Split", QT_TRANSLATE_NOOP("ContextBar", "Split")},
        {"PartDesign_MergeParts", QT_TRANSLATE_NOOP("ContextBar", "Merge parts")},
        {"PartDesign_Derived", QT_TRANSLATE_NOOP("ContextBar", "Derived")},
        {"PartDesign_Plane", QT_TRANSLATE_NOOP("ContextBar", "Plane")},
        {"Std_AddVariable", QT_TRANSLATE_NOOP("ContextBar", "Variable")},
        {"PartDesign_Line", QT_TRANSLATE_NOOP("ContextBar", "Axis")},
        {"PartDesign_Point", QT_TRANSLATE_NOOP("ContextBar", "Point")},
        {"PartDesign_CoordinateSystem", QT_TRANSLATE_NOOP("ContextBar", "Coordinate system")},
        {"Std_ViewFitAll", QT_TRANSLATE_NOOP("ContextBar", "Zoom to fit")},
        {"Std_ViewGroup", QT_TRANSLATE_NOOP("ContextBar", "Named views")},
        {"Std_DrawStyle", QT_TRANSLATE_NOOP("ContextBar", "Render mode")},
        {"Sketcher_CreateLine", QT_TRANSLATE_NOOP("ContextBar", "Line")},
        {"Sketcher_CompCreateRectangles", QT_TRANSLATE_NOOP("ContextBar", "Rectangle")},
        {"Sketcher_CreateCircle", QT_TRANSLATE_NOOP("ContextBar", "Circle")},
        {"Sketcher_CreateArc", QT_TRANSLATE_NOOP("ContextBar", "Center point arc")},
        {"Sketcher_Create3PointArc", QT_TRANSLATE_NOOP("ContextBar", "3 point arc")},
        {"Sketcher_CreatePolyline", QT_TRANSLATE_NOOP("ContextBar", "Polyline")},
        {"Sketcher_CompCreateConic", QT_TRANSLATE_NOOP("ContextBar", "Ellipse")},
        {"Sketcher_CompCreateRegularPolygon", QT_TRANSLATE_NOOP("ContextBar", "Polygon")},
        {"Sketcher_CompSlot", QT_TRANSLATE_NOOP("ContextBar", "Slot")},
        {"Sketcher_CompCreateBSpline", QT_TRANSLATE_NOOP("ContextBar", "Spline")},
        {"Sketcher_CreatePoint", QT_TRANSLATE_NOOP("ContextBar", "Point")},
        {"Sketcher_CreateText", QT_TRANSLATE_NOOP("ContextBar", "Text")},
        {"Sketcher_CompCreateFillets", QT_TRANSLATE_NOOP("ContextBar", "Fillet")},
        {"Sketcher_Trimming", QT_TRANSLATE_NOOP("ContextBar", "Trim")},
        {"Sketcher_Offset", QT_TRANSLATE_NOOP("ContextBar", "Offset")},
        {"Sketcher_Symmetry", QT_TRANSLATE_NOOP("ContextBar", "Mirror")},
        {"Sketcher_Extend", QT_TRANSLATE_NOOP("ContextBar", "Extend")},
        {"Sketcher_Split", QT_TRANSLATE_NOOP("ContextBar", "Split")},
        {"Sketcher_CircularPattern", QT_TRANSLATE_NOOP("ContextBar", "Circular pattern")},
        {"Sketcher_LinearPattern", QT_TRANSLATE_NOOP("ContextBar", "Linear pattern")},
        {"Sketcher_CompCurveEdition", QT_TRANSLATE_NOOP("ContextBar", "Edit curve")},
        {"Sketcher_CompExternal", QT_TRANSLATE_NOOP("ContextBar", "Use")},
        {"Sketcher_InsertDxf", QT_TRANSLATE_NOOP("ContextBar", "Insert DXF")},
        {"Sketcher_ToggleConstruction", QT_TRANSLATE_NOOP("ContextBar", "Construction")},
        {"Sketcher_Dimension", QT_TRANSLATE_NOOP("ContextBar", "Dimension")},
        {"Sketcher_ConstrainCoincidentUnified", QT_TRANSLATE_NOOP("ContextBar", "Coincident")},
        {"Sketcher_CompHorVer", QT_TRANSLATE_NOOP("ContextBar", "Horizontal or vertical")},
        {"Sketcher_ConstrainParallel", QT_TRANSLATE_NOOP("ContextBar", "Parallel")},
        {"Sketcher_ConstrainPerpendicular", QT_TRANSLATE_NOOP("ContextBar", "Perpendicular")},
        {"Sketcher_ConstrainTangent", QT_TRANSLATE_NOOP("ContextBar", "Tangent")},
        {"Sketcher_ConstrainEqual", QT_TRANSLATE_NOOP("ContextBar", "Equal")},
        {"Sketcher_ConstrainConcentric", QT_TRANSLATE_NOOP("ContextBar", "Concentric")},
        {"Sketcher_ConstrainMidpoint", QT_TRANSLATE_NOOP("ContextBar", "Midpoint")},
        {"Sketcher_ConstrainPierce", QT_TRANSLATE_NOOP("ContextBar", "Pierce")},
        {"Sketcher_ConstrainSymmetric", QT_TRANSLATE_NOOP("ContextBar", "Symmetric")},
        {"Sketcher_ConstrainBlock", QT_TRANSLATE_NOOP("ContextBar", "Block")},
        {"Sketcher_ConstrainLock", QT_TRANSLATE_NOOP("ContextBar", "Fix")},
        {"Assembly_Insert", QT_TRANSLATE_NOOP("ContextBar", "Insert")},
        {"Assembly_CreateJointFixed", QT_TRANSLATE_NOOP("ContextBar", "Fastened")},
        {"Assembly_CreateJointRevolute", QT_TRANSLATE_NOOP("ContextBar", "Revolute")},
        {"Assembly_CreateJointSlider", QT_TRANSLATE_NOOP("ContextBar", "Slider")},
        {"Assembly_CreateJointPlanar", QT_TRANSLATE_NOOP("ContextBar", "Planar")},
        {"Assembly_CreateJointCylindrical", QT_TRANSLATE_NOOP("ContextBar", "Cylindrical")},
        {"Assembly_CreateJointBall", QT_TRANSLATE_NOOP("ContextBar", "Ball")},
        {"Assembly_CreateJointParallel", QT_TRANSLATE_NOOP("ContextBar", "Parallel")},
        {"Assembly_CreateJointDistance", QT_TRANSLATE_NOOP("ContextBar", "Distance")},
        {"Assembly_CreateJointPerpendicular", QT_TRANSLATE_NOOP("ContextBar", "Perpendicular")},
        {"Assembly_CreateJointAngle", QT_TRANSLATE_NOOP("ContextBar", "Angle")},
        {"Assembly_CreateJointRackPinion", QT_TRANSLATE_NOOP("ContextBar", "Rack and pinion")},
        {"Assembly_CreateJointScrew", QT_TRANSLATE_NOOP("ContextBar", "Screw")},
        {"Assembly_CreateJointGearBelt", QT_TRANSLATE_NOOP("ContextBar", "Gear or belt")},
        {"Assembly_CreateJointRigidGroup", QT_TRANSLATE_NOOP("ContextBar", "Group")},
        {"Assembly_ToggleGrounded", QT_TRANSLATE_NOOP("ContextBar", "Fix")},
        {"Assembly_CreatePatternLinear", QT_TRANSLATE_NOOP("ContextBar", "Linear pattern")},
        {"Assembly_CreatePatternCircular", QT_TRANSLATE_NOOP("ContextBar", "Circular pattern")},
        {"Assembly_ToggleSnapMode", QT_TRANSLATE_NOOP("ContextBar", "Snap mode")},
        {"Assembly_ToggleShowMatesMode", QT_TRANSLATE_NOOP("ContextBar", "Show mates")},
        {"Assembly_SolveAssembly", QT_TRANSLATE_NOOP("ContextBar", "Solve")},
        {"Assembly_CreateView", QT_TRANSLATE_NOOP("ContextBar", "Exploded view")},
        {"Assembly_CreateSnapshot", QT_TRANSLATE_NOOP("ContextBar", "Snapshot")},
        {"Assembly_CreateSimulation", QT_TRANSLATE_NOOP("ContextBar", "Simulation")},
        {"Assembly_CreateBom", QT_TRANSLATE_NOOP("ContextBar", "Bill of materials")},
        {"Assembly_ExportASMT", QT_TRANSLATE_NOOP("ContextBar", "Export ASMT")},
        {"TechDraw_View", QT_TRANSLATE_NOOP("ContextBar", "Insert view")},
        {"TechDraw_ProjectionGroup", QT_TRANSLATE_NOOP("ContextBar", "Projected view")},
        {"TechDraw_SectionView", QT_TRANSLATE_NOOP("ContextBar", "Section view")},
        {"TechDraw_ComplexSection", QT_TRANSLATE_NOOP("ContextBar", "Complex section view")},
        {"TechDraw_DetailView", QT_TRANSLATE_NOOP("ContextBar", "Detail view")},
        {"TechDraw_BrokenView", QT_TRANSLATE_NOOP("ContextBar", "Broken view")},
        {"TechDraw_ActiveView", QT_TRANSLATE_NOOP("ContextBar", "Active view")},
        {"TechDraw_PageDefault", QT_TRANSLATE_NOOP("ContextBar", "New sheet")},
        {"TechDraw_Dimension", QT_TRANSLATE_NOOP("ContextBar", "Dimension")},
        {"TechDraw_LengthDimension", QT_TRANSLATE_NOOP("ContextBar", "Length")},
        {"TechDraw_HorizontalDimension", QT_TRANSLATE_NOOP("ContextBar", "Horizontal")},
        {"TechDraw_VerticalDimension", QT_TRANSLATE_NOOP("ContextBar", "Vertical")},
        {"TechDraw_RadiusDimension", QT_TRANSLATE_NOOP("ContextBar", "Radius")},
        {"TechDraw_DiameterDimension", QT_TRANSLATE_NOOP("ContextBar", "Diameter")},
        {"TechDraw_AngleDimension", QT_TRANSLATE_NOOP("ContextBar", "Angle")},
        {"TechDraw_3PtAngleDimension", QT_TRANSLATE_NOOP("ContextBar", "3 point angle")},
        {"TechDraw_AreaDimension", QT_TRANSLATE_NOOP("ContextBar", "Area")},
        {"TechDraw_Balloon", QT_TRANSLATE_NOOP("ContextBar", "Balloon")},
        {"TechDraw_LeaderLine", QT_TRANSLATE_NOOP("ContextBar", "Leader")},
        {"TechDraw_FaceCenterLine", QT_TRANSLATE_NOOP("ContextBar", "Centerline")},
        {"TechDraw_Hatch", QT_TRANSLATE_NOOP("ContextBar", "Hatch")},
        {"TechDraw_2LineCenterLine", QT_TRANSLATE_NOOP("ContextBar", "Centerline between lines")},
        {"TechDraw_2PointCenterLine", QT_TRANSLATE_NOOP("ContextBar", "Centerline between points")},
        {"TechDraw_RichTextAnnotation", QT_TRANSLATE_NOOP("ContextBar", "Note")},
        {"TechDraw_WeldSymbol", QT_TRANSLATE_NOOP("ContextBar", "Weld symbol")},
        {"TechDraw_SurfaceFinishSymbols", QT_TRANSLATE_NOOP("ContextBar", "Surface finish")},
        {"TechDraw_GeometricHatch", QT_TRANSLATE_NOOP("ContextBar", "Geometric hatch")},
        {"TechDraw_ExportPagePDF", QT_TRANSLATE_NOOP("ContextBar", "Export PDF")},
        {"TechDraw_ExportPageDXF", QT_TRANSLATE_NOOP("ContextBar", "Export DXF")},
        {"TechDraw_ExportPageSVG", QT_TRANSLATE_NOOP("ContextBar", "Export SVG")},
        {"TechDraw_PrintAll", QT_TRANSLATE_NOOP("ContextBar", "Print all")},
    };
    return names;
}

// The first sentence of a command's tooltip, as plain text
QString firstSentence(const QString& html)
{
    QString text = QTextDocumentFragment::fromHtml(html).toPlainText().simplified();
    const int end = text.indexOf(QLatin1String(". "));
    if (end >= 0) {
        text = text.left(end + 1);
    }
    if (!text.isEmpty() && !text.endsWith(QLatin1Char('.'))) {
        text += QLatin1Char('.');
    }
    return text;
}

QAction* commandAction(const char* name)
{
    Command* command = Application::Instance->commandManager().getCommandByName(name);
    Action* action = command ? command->getAction() : nullptr;
    return action ? action->action() : nullptr;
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
        case Shell::Context::VariableStudio:
            return variableStudio();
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

QString ContextBar::entryName(const char* command)
{
    const auto& names = entryNames();
    auto it = names.find(command);
    if (it != names.end()) {
        return QApplication::translate("ContextBar", it->second);
    }
    Command* cmd = Application::Instance->commandManager().getCommandByName(command);
    if (!cmd) {
        return QString::fromLatin1(command);
    }
    return QApplication::translate(cmd->className(), cmd->getMenuText()).remove(QLatin1Char('&'));
}

QString ContextBar::entryToolTip(const char* command)
{
    QString tip = QStringLiteral("<b>%1</b>").arg(entryName(command).toHtmlEscaped());
    QAction* action = commandAction(command);
    const QKeySequence key = action ? action->shortcut() : QKeySequence();
    if (!key.isEmpty()) {
        tip += QStringLiteral(" (%1)").arg(key.toString(QKeySequence::NativeText).toHtmlEscaped());
    }
    Command* cmd = Application::Instance->commandManager().getCommandByName(command);
    const QString sentence = cmd && cmd->getToolTipText()
        ? firstSentence(QApplication::translate(cmd->className(), cmd->getToolTipText()))
        : QString();
    if (!sentence.isEmpty()) {
        tip += QStringLiteral("<br>") + sentence.toHtmlEscaped();
    }
    return tip;
}

bool ContextBar::eventFilter(QObject* watched, QEvent* event)
{
    // A front button's tooltip is the bar's: the command's own action resets the button's
    // tooltip on every change, so it is answered here
    if (event->type() == QEvent::ToolTip) {
        const QByteArray name = watched->property("contextBarCommand").toByteArray();
        if (!name.isEmpty()) {
            auto help = static_cast<QHelpEvent*>(event);
            QToolTip::showText(help->globalPos(), entryToolTip(name.constData()), static_cast<QWidget*>(watched));
            return true;
        }
    }
    return QToolBar::eventFilter(watched, event);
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
    if (Shell::contextBarOn()) {
        Shell::nameContextMenu();
    }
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
                if (QWidget* button = widgetForAction(commandAction(name))) {
                    button->setProperty("contextBarCommand", QByteArray(name));
                    button->installEventFilter(this);
                }
            }
        }
        if (!group.more.empty()) {
            auto menu = new QMenu(this);
            menu->setToolTipsVisible(true);
            QStringList moreNames;
            for (const char* name : group.more) {
                Command* cmd = commands.getCommandByName(name);
                if (!cmd) {
                    continue;
                }
                // A group command keeps its own submenu; a plain one gets an entry with the
                // bar's name and tooltip that runs the command's own action
                cmd->initAction();
                Action* own = cmd->getAction();
                if (!own || qobject_cast<ActionGroup*>(own)) {
                    if (!commands.addTo(name, menu)) {
                        continue;
                    }
                }
                else {
                    QAction* source = own->action();
                    QString text = entryName(name);
                    if (!source->shortcut().isEmpty()) {
                        text += QLatin1Char('\t') + source->shortcut().toString(QKeySequence::NativeText);
                    }
                    auto entry = new QAction(source->icon(), text, menu);
                    entry->setObjectName(QString::fromLatin1(name));
                    entry->setToolTip(entryToolTip(name));
                    entry->setEnabled(source->isEnabled());
                    connect(source, &QAction::changed, entry, [entry, source] {
                        entry->setEnabled(source->isEnabled());
                        entry->setIcon(source->icon());
                    });
                    connect(entry, &QAction::triggered, source, [source] { source->trigger(); });
                    menu->addAction(entry);
                }
                shownGroup.more.emplace_back(name);
                moreNames << entryName(name);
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
                more->setToolTip(
                    QStringLiteral("<b>%1</b><br>%2.").arg(tr("More"), moreNames.join(QLatin1String(", ")).toHtmlEscaped())
                );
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
