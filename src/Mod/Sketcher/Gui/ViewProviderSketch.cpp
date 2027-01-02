// SPDX-License-Identifier: LGPL-2.1-or-later

/***************************************************************************
 *   Copyright (c) 2009 Juergen Riegel <juergen.riegel@web.de>             *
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

#include <boost/bind/bind.hpp>
#include <boost/core/ignore_unused.hpp>
#include <Inventor/SbBox3f.h>
#include <Inventor/SbViewVolume.h>
#include <Inventor/SbLine.h>
#include <Inventor/SbTime.h>
#include <Inventor/SoPickedPoint.h>
#include <Inventor/actions/SoRayPickAction.h>
#include <Inventor/actions/SoGetBoundingBoxAction.h>
#include <Inventor/details/SoPointDetail.h>
#include <Inventor/events/SoKeyboardEvent.h>
#include <Inventor/lists/SoPickedPointList.h>
#include <Inventor/nodes/SoCamera.h>
#include <Inventor/nodes/SoPickStyle.h>
#include <Inventor/nodes/SoSwitch.h>
#include <Inventor/nodes/SoShapeHints.h>
#include <Inventor/nodes/SoSeparator.h>
#include <Inventor/nodes/SoTransform.h>
#include <Inventor/details/SoFaceDetail.h>
#include <Inventor/nodes/SoAnnotation.h>
#include <Inventor/nodes/SoBaseColor.h>
#include <Inventor/nodes/SoCoordinate3.h>
#include <Inventor/nodes/SoDrawStyle.h>
#include <Inventor/nodes/SoLineSet.h>

#include <QApplication>
#include <QFontMetricsF>
#include <QHelpEvent>
#include <QListWidget>
#include <QMenu>
#include <QMessageBox>
#include <QScreen>
#include <QTextStream>
#include <QTimer>
#include <QToolTip>
#include <QWindow>

#include <algorithm>
#include <cmath>
#include <cstring>
#include <limits>
#include <numbers>
#include <sstream>

#include <fmt/format.h>

#include <App/Application.h>
#include <App/Document.h>
#include <App/ElementNamingUtils.h>
#include <App/ObjectIdentifier.h>  // FreeCAD-CH (ops#152)
#include <App/ReferenceRepair.h>   // FreeCAD-CH (ops#644)
#include <Base/BaseClass.h>
#include <Base/Console.h>
#include <Base/Converter.h>
#include <Base/ServiceProvider.h>
#include <Base/Tools.h>  // FreeCAD-CH (ops#1395): ObjectStatusLocker
#include <Base/Vector3D.h>
#include <Base/Writer.h>  // FreeCAD-CH (ops#640): the Cancel's check
#include <Gui/Application.h>
#include <Gui/BitmapFactory.h>
#include <Gui/CommandT.h>
#include <Gui/Control.h>
#include <Gui/Document.h>
#include <Gui/ForkKeymap.h>  // FreeCAD-CH (ops#640 polish P1): ShowConstraints' default
#include <Gui/MainWindow.h>
#include <Gui/MenuManager.h>
#include <Gui/Selection/Selection.h>
#include <Gui/Selection/SelectionObject.h>
#include <Gui/Selection/SelectionView.h>
#include <Gui/Selection/SoFCUnifiedSelection.h>
// #include <Gui/Inventor/SoFCSwitch.h>
#include <Gui/Utilities.h>
#include <Gui/VariableDisplay.h>  // FreeCAD-CH (ops#152)
#include <Gui/Navigation/NavigationStyle.h>
#include <Gui/View3DInventor.h>
#include <Gui/View3DInventorViewer.h>
#include <Mod/Part/App/Geometry.h>
#include <Mod/Sketcher/App/ExternalGeometryFacade.h>
#include <Mod/Sketcher/App/GeoList.h>
#include <Mod/Sketcher/App/GeometryFacade.h>
#include <Mod/Part/App/TopoShape.h>  // FreeCAD-CH (ops#1392 B0)
#include <Mod/Sketcher/App/ParkedReference.h>
#include <Mod/Sketcher/App/SketchImprint.h>  // FreeCAD-CH (ops#1455)
#include <Mod/Sketcher/App/SketchObject.h>
#include <Mod/Sketcher/App/SolverGeometryExtension.h>

#include "DrawSketchHandler.h"
#include "DrawSketchHandlerDragAutoConstraint.h"
#include "DrawSketchHandlerExternal.h"  // FreeCAD-CH (ops#634): ModelPickSelection
#include "SketchEnterTarget.h"  // FreeCAD-CH (ops#640): the Fillet tool's Enter
#include "ConflictRefusal.h"  // FreeCAD-CH (ops#640, rank 45)
#include "EditDatumDialog.h"
#include "EditTextDialog.h"
#include "EditModeCoinManager.h"
#include "SnapManager.h"
#include "StyleParameters.h"
#include "TaskDlgEditSketch.h"
#include "TaskSketcherValidation.h"
#include "Utils.h"
#include "ViewProviderSketch.h"
#include "ViewProviderSketchGeometryExtension.h"

#include <BinTools.hxx>
#include <BRep_Builder.hxx>
#include <BRepExtrema_DistShapeShape.hxx>
#include <Precision.hxx>
#include <BRepClass_FaceClassifier.hxx>
#include <BRepGProp.hxx>
#include <BRepAdaptor_Curve.hxx>
#include <Standard_Failure.hxx>
#include <TopLoc_Location.hxx>
#include <GCPnts_TangentialDeflection.hxx>
#include <GProp_GProps.hxx>
#include <TopExp.hxx>
#include <TopoDS.hxx>
#include <TopoDS_Compound.hxx>
#include <TopoDS_Face.hxx>
#include <TopTools_IndexedDataMapOfShapeListOfShape.hxx>
#include <TopTools_IndexedMapOfShape.hxx>
#include <TopTools_ListOfListOfShape.hxx>

#include <Mod/Part/Gui/SoFCShapeObject.h>


// clang-format off
FC_LOG_LEVEL_INIT("Sketch", true, true)

using namespace SketcherGui;
using namespace Sketcher;
namespace sp = std::placeholders;

namespace Gui
{
/// FreeCAD-CH (ops#640, hands-on B5-5): defined and explained in Gui/Document.cpp (not in
/// Document.h): undoes the open sketch session, or returns -1 having done nothing
GuiExport int undoOpenSketchSession(const App::Document* doc);
}  // namespace Gui

namespace
{
/** FreeCAD-CH (ops#640, hands-on B5-5): what a Cancel that undid the edit's transactions checks,
 * as it was when the edit started: the constraints, the external links and the number of
 * elements. Not the geometry's coordinates: the edit's own solve (setEdit) and the undo's
 * (onUndoRedoFinished) may rewrite them, and the solve gives them again from the constraints. */
std::string cancelCheckOf(Sketcher::SketchObject* sketch)
{
    Base::StringWriter writer;
    sketch->Constraints.Save(writer);
    sketch->ExternalGeometry.Save(writer);
    writer.Stream() << sketch->Geometry.getSize() << ' ' << sketch->ExternalGeo.getSize();
    return writer.getString();
}

/// The saved form of a sketch's geometry and constraints (FreeCAD-CH ops#1395): whether a solve
/// changed anything
std::string geometryCheckOf(Sketcher::SketchObject* sketch)
{
    Base::StringWriter writer;
    sketch->Geometry.Save(writer);
    sketch->Constraints.Save(writer);
    return writer.getString();
}

/// The check of each sketch in edit, taken when its edit started (no member: no header change)
std::map<const ViewProviderSketch*, std::string>& cancelChecks()
{
    static std::map<const ViewProviderSketch*, std::string> checks;
    return checks;
}

/// What the regions drawn in edit are built from (regionsBuiltFrom, FreeCAD-CH ops#1455)
std::string regionInputs(
    const Sketcher::SketchObject& sketch,
    const std::vector<Part::TopoShape>& edges,
    double deviation,
    double angularDeflection
)
{
    if (Sketcher::hasImprint(sketch)) {
        return {};
    }
    std::ostringstream out(std::ios::binary);
    const auto number = [&out](const auto& value) {
        out.write(reinterpret_cast<const char*>(&value), sizeof(value));
    };
    number(deviation);
    number(angularDeflection);
    number(sketch.MakeInternals.getValue());
    number(sketch._InternalFaceVersion.getValue());
    BRep_Builder builder;
    TopoDS_Compound all;
    builder.MakeCompound(all);
    for (const auto& edge : edges) {
        if (edge.isNull()) {
            return {};
        }
        builder.Add(all, edge.getShape());
    }
    BinTools::Write(all, out, false, false, BinTools_FormatVersion_CURRENT);
    return out ? out.str() : std::string();
}

bool isFiniteVector(const SbVec3f& vector)
{
    return std::isfinite(vector[0]) && std::isfinite(vector[1]) && std::isfinite(vector[2]);
}

bool isFiniteVector(const Base::Vector3d& vector)
{
    return std::isfinite(vector.x) && std::isfinite(vector.y) && std::isfinite(vector.z);
}

/// Redraws sketch in the editor once the current change is done. The record of its parked
/// projections (ops#131) is written after the geometry it marks has been drawn, so the colours
/// wait for it (ops#166). (Its removal comes with the projection's own redraw.)
void redrawParked(const App::DocumentObject* sketch)
{
    if (!sketch || !sketch->isAttachedToDocument()) {
        return;
    }
    std::string doc = sketch->getDocument()->getName();
    std::string name = sketch->getNameInDocument();
    QTimer::singleShot(0, [doc, name]() {
        auto appDoc = App::GetApplication().getDocument(doc.c_str());
        auto obj = appDoc ? appDoc->getObject(name.c_str()) : nullptr;
        auto vp = obj ? freecad_cast<ViewProviderSketch*>(
                      Gui::Application::Instance->getViewProvider(obj))
                      : nullptr;
        if (vp && vp->isInEditMode()) {
            vp->draw(false, true);
        }
    });
}

bool isParkedRecord(const App::Property& prop)
{
    return prop.getName() && std::strcmp(prop.getName(), Sketcher::ParkedRecordProperty) == 0
        && freecad_cast<Sketcher::SketchObject*>(prop.getContainer());
}
}  // namespace

/************** ViewProviderSketch::ParameterObserver *********************/

template<typename T>
T getSketcherGeneralParameter(const std::string& string, T defaultvalue)
{
    ParameterGrp::handle hGrp = App::GetApplication().GetParameterGroupByPath(
        "User parameter:BaseApp/Preferences/Mod/Sketcher/General");

    if constexpr (std::is_same_v<decltype(defaultvalue), unsigned int>) {
        return static_cast<unsigned int>(hGrp->GetUnsigned(string.c_str(), defaultvalue));
    }
    else if constexpr (std::is_same_v<decltype(defaultvalue), int>) {
        return static_cast<int>(hGrp->GetInt(string.c_str(), defaultvalue));
    }
}

template<typename T>
T getPreferencesViewParameter(const std::string& string, T defaultvalue)
{
    ParameterGrp::handle hGrp = App::GetApplication().GetParameterGroupByPath(
        "User parameter:BaseApp/Preferences/View");

    if constexpr (std::is_same_v<decltype(defaultvalue), unsigned int>) {
        return static_cast<unsigned int>(hGrp->GetUnsigned(string.c_str(), defaultvalue));
    }
    else if constexpr (std::is_same_v<decltype(defaultvalue), int>) {
        return static_cast<int>(hGrp->GetInt(string.c_str(), defaultvalue));
    }
}

ViewProviderSketch::ParameterObserver::ParameterObserver(ViewProviderSketch& client)
    : Client(client)
{}

ViewProviderSketch::ParameterObserver::~ParameterObserver()
{
    unsubscribeToParameters();
}

void ViewProviderSketch::ParameterObserver::updateBoolProperty(const std::string& string,
                                                               App::Property* property,
                                                               bool defaultvalue)
{
    ParameterGrp::handle hGrp = App::GetApplication().GetParameterGroupByPath(
        "User parameter:BaseApp/Preferences/Mod/Sketcher/General");

    auto boolprop = static_cast<App::PropertyBool*>(property);
    boolprop->setValue(hGrp->GetBool(string.c_str(), defaultvalue));
}

void ViewProviderSketch::ParameterObserver::updateColorProperty(const std::string& string,
                                                                App::Property* property, float r,
                                                                float g, float b)
{
    ParameterGrp::handle hGrp =
        App::GetApplication().GetParameterGroupByPath("User parameter:BaseApp/Preferences/View");

    auto colorprop = static_cast<App::PropertyColor*>(property);

    colorprop->setValue(r, g, b);

    Base::Color elementAppColor = colorprop->getValue();
    unsigned long color = (unsigned long)(elementAppColor.getPackedValue());
    color = hGrp->GetUnsigned(string.c_str(), color);
    elementAppColor.setPackedValue((uint32_t)color);
    colorprop->setValue(elementAppColor);
}

void ViewProviderSketch::ParameterObserver::updateShapeAppearanceProperty(const std::string& string, App::Property* property)
{
    auto matProp = static_cast<App::PropertyMaterialList*>(property);

    ParameterGrp::handle hGrp = App::GetApplication().GetParameterGroupByPath("User parameter:BaseApp/Preferences/Mod/Sketcher/General");
    unsigned long shcol = hGrp->GetUnsigned(string.c_str(), 0xf59f0040);
    float r = ((shcol >> 24) & 0xff) / 255.0;
    float g = ((shcol >> 16) & 0xff) / 255.0;
    float b = ((shcol >> 8) & 0xff) / 255.0;
    float a = (shcol & 0xff) / 255.0;
    matProp->setDiffuseColor(r, g, b);
    matProp->setTransparency(1 - a);
}

void ViewProviderSketch::ParameterObserver::updateGridSize(const std::string& string,
                                                           App::Property* property)
{
    (void)property;
    (void)string;

    ParameterGrp::handle hGrp = App::GetApplication().GetParameterGroupByPath(
        "User parameter:BaseApp/Preferences/Mod/Sketcher/General");

    Client.GridSize.setValue(
        Base::Quantity::parse(hGrp->GetGroup("GridSize")->GetASCII("GridSize", "10.0"))
            .getValue());
}

void ViewProviderSketch::ParameterObserver::updateEscapeKeyBehaviour(const std::string& string,
                                                                     App::Property* property)
{
    (void)property;
    (void)string;

    ParameterGrp::handle hSketch = App::GetApplication().GetParameterGroupByPath(
        "User parameter:BaseApp/Preferences/Mod/Sketcher");
    Client.viewProviderParameters.handleEscapeButton =
        // FreeCAD-CH (ops#640): off by default, as in Onshape, where Esc leaves the running tool only
        !hSketch->GetBool("LeaveSketchWithEscape", false);
}

void ViewProviderSketch::ParameterObserver::updateAutoRecompute(const std::string& string,
                                                                App::Property* property)
{
    (void)property;
    (void)string;

    ParameterGrp::handle hGrp = App::GetApplication().GetParameterGroupByPath(
        "User parameter:BaseApp/Preferences/Mod/Sketcher");
    Client.viewProviderParameters.autoRecompute = hGrp->GetBool("AutoRecompute", false);
}

void ViewProviderSketch::ParameterObserver::updateRecalculateInitialSolutionWhileDragging(
    const std::string& string, App::Property* property)
{
    (void)property;
    (void)string;

    ParameterGrp::handle hGrp2 = App::GetApplication().GetParameterGroupByPath(
        "User parameter:BaseApp/Preferences/Mod/Sketcher");

    Client.viewProviderParameters.recalculateInitialSolutionWhileDragging =
        hGrp2->GetBool("RecalculateInitialSolutionWhileDragging", true);
}

void ViewProviderSketch::ParameterObserver::subscribeToParameters()
{
    try {
        ParameterGrp::handle hGrp = App::GetApplication().GetParameterGroupByPath(
            "User parameter:BaseApp/Preferences/Mod/Sketcher/General");
        hGrp->Attach(this);

        ParameterGrp::handle hGrp2 = App::GetApplication().GetParameterGroupByPath(
            "User parameter:BaseApp/Preferences/Mod/Sketcher");
        hGrp2->Attach(this);

        ParameterGrp::handle hGrpv = App::GetApplication().GetParameterGroupByPath(
            "User parameter:BaseApp/Preferences/View");
        hGrpv->Attach(this);
    }
    catch (const Base::ValueError& e) {// ensure that if parameter strings are not well-formed, the
                                       // exception is not propagated
        Base::Console().developerError(
            "ViewProviderSketch", "Malformed parameter string: %s\n", e.what());
    }
}

void ViewProviderSketch::ParameterObserver::unsubscribeToParameters()
{
    try {
        ParameterGrp::handle hGrp = App::GetApplication().GetParameterGroupByPath(
            "User parameter:BaseApp/Preferences/Mod/Sketcher/General");
        hGrp->Detach(this);

        ParameterGrp::handle hGrp2 = App::GetApplication().GetParameterGroupByPath(
            "User parameter:BaseApp/Preferences/Mod/Sketcher");
        hGrp2->Detach(this);

        ParameterGrp::handle hGrpv = App::GetApplication().GetParameterGroupByPath(
            "User parameter:BaseApp/Preferences/View");
        hGrpv->Detach(this);
    }
    catch (const Base::ValueError& e) {// ensure that if parameter strings are not well-formed, the
                                       // exception is not propagated
        Base::Console().developerError(
            "ViewProviderSketch", "Malformed parameter string: %s\n", e.what());
    }
}

void ViewProviderSketch::ParameterObserver::initParameters()
{
    // once initialize the map with the properties

    SbColor defaultGridColor(0.7f, 0.7f, 0.7f);
    unsigned int packedDefaultGridColor = defaultGridColor.getPackedValue();

    parameterMap = {
        {"HideDependent",
         {[this](const std::string& string, App::Property* property) {
              updateBoolProperty(string, property, true);
          },
          &Client.HideDependent}},
        {"ShowLinks",
         {[this](const std::string& string, App::Property* property) {
              updateBoolProperty(string, property, true);
          },
          &Client.ShowLinks}},
        {"ShowSupport",
         {[this](const std::string& string, App::Property* property) {
              updateBoolProperty(string, property, true);
          },
          &Client.ShowSupport}},
        {"RestoreCamera",
         {[this](const std::string& string, App::Property* property) {
              updateBoolProperty(string, property, true);
          },
          &Client.RestoreCamera}},
        {"ForceOrtho",
         {[this](const std::string& string, App::Property* property) {
              updateBoolProperty(string, property, false);
          },
          &Client.ForceOrtho}},
        {"SectionView",
         {[this](const std::string& string, App::Property* property) {
              updateBoolProperty(string, property, false);
          },
          &Client.SectionView}},
        {"AutoConstraints",
         {[this](const std::string& string, App::Property* property) {
              updateBoolProperty(string, property, true);
          },
          &Client.Autoconstraints}},
        {"AvoidRedundantAutoconstraints",
         {[this](const std::string& string, App::Property* property) {
              updateBoolProperty(string, property, true);
          },
          &Client.AvoidRedundant}},
        {"LeaveSketchWithEscape",
         {[this](const std::string& string, App::Property* property) {
              updateEscapeKeyBehaviour(string, property);
          },
          nullptr}},
        {"AutoRecompute",
         {[this](const std::string& string, App::Property* property) {
              updateAutoRecompute(string, property);
          },
          nullptr}},
        {"RecalculateInitialSolutionWhileDragging",
         {[this](const std::string& string, App::Property* property) {
              updateRecalculateInitialSolutionWhileDragging(string, property);
          },
          nullptr}},
        {"GridSizePixelThreshold",
         {[this](const std::string& string, [[maybe_unused]] App::Property* property) {
              auto v = getSketcherGeneralParameter(string, 15);
              Client.setGridSizePixelThreshold(v);
          },
          nullptr}},
        {"GridNumberSubdivision",
         {[this](const std::string& string, [[maybe_unused]] App::Property* property) {
              auto v = getSketcherGeneralParameter(string, 10);
              Client.setGridNumberSubdivision(v);
          },
          nullptr}},
        {"GridLinePattern",
         {[this](const std::string& string, [[maybe_unused]] App::Property* property) {
              auto v = getSketcherGeneralParameter(string, 0xffff);
              Client.setGridLinePattern(v);
          },
          nullptr}},
        {"GridDivLinePattern",
         {[this](const std::string& string, [[maybe_unused]] App::Property* property) {
              auto v = getSketcherGeneralParameter(string, 0xffff);
              Client.setGridDivLinePattern(v);
          },
          nullptr}},
        {"GridLineWidth",
         {[this](const std::string& string, [[maybe_unused]] App::Property* property) {
              auto v = getSketcherGeneralParameter(string, 1);
              Client.setGridLineWidth(v);
          },
          nullptr}},
        {"GridDivLineWidth",
         {[this](const std::string& string, [[maybe_unused]] App::Property* property) {
              auto v = getSketcherGeneralParameter(string, 2);
              Client.setGridDivLineWidth(v);
          },
          nullptr}},
        {"GridLineColor",
         {[this, packedDefaultGridColor](const std::string& string,
                                         [[maybe_unused]] App::Property* property) {
              auto v = getSketcherGeneralParameter(string, packedDefaultGridColor);
              auto color = Base::Color(v);
              Client.setGridLineColor(color);
          },
          nullptr}},
        {"GridDivLineColor",
         {[this, packedDefaultGridColor](const std::string& string,
                                         [[maybe_unused]] App::Property* property) {
              auto v = getSketcherGeneralParameter(string, packedDefaultGridColor);
              auto color = Base::Color(v);
              Client.setGridDivLineColor(color);
          },
          nullptr}},
        {"GridTransparency",
         {[this](const std::string& string, [[maybe_unused]] App::Property* property) {
              auto v = getSketcherGeneralParameter(string, 60);
              Client.setGridTransparency(static_cast<float>(v) / 100.0f);
          },
          nullptr}},
        {"SegmentsPerGeometry",
         {[this](const std::string& string,
                                         [[maybe_unused]] App::Property* property) {
              auto v = getPreferencesViewParameter(string, 50); //LINT
              Client.viewProviderParameters.stdCountSegments = v;
          },
          nullptr}},
        {"SketchEdgeColor",
         {[this](const std::string& string, App::Property* property) {
              if (Client.AutoColor.getValue()) {
                  updateColorProperty(string, property, 1.0f, 1.0f, 1.0f);
              }
          },
          &Client.LineColor}},
        {"SketchVertexColor",
         {[this](const std::string& string, App::Property* property) {
              if (Client.AutoColor.getValue()) {
                  updateColorProperty(string, property, 1.0f, 1.0f, 1.0f);
              }
          },
          &Client.PointColor}},
        {"SketchFaceColor",
         {[this](const std::string& string, App::Property* property) {
              if (Client.AutoColor.getValue()) {
                  updateShapeAppearanceProperty(string, property);
              }
          },
          &Client.ShapeAppearance}},
    };

    for (auto& val : parameterMap) {
        auto string = val.first;
        auto update = std::get<0>(val.second);
        auto property = std::get<1>(val.second);

        update(string, property);
    }

    // unsubscribed parameters which update a property on just once upon construction (and before
    // restore if properties are being restored from a file)
    updateBoolProperty("ShowGrid", &Client.ShowGrid, true);
    updateBoolProperty("GridAuto", &Client.GridAuto, true);
    updateGridSize("GridSize", &Client.GridSize);
}

void ViewProviderSketch::ParameterObserver::OnChange(Base::Subject<const char*>& rCaller,
                                                     const char* sReason)
{
    (void)rCaller;

    updateFromParameter(sReason);
}

void SketcherGui::ViewProviderSketch::ParameterObserver::updateFromParameter(const char* parameter)
{
    auto key = parameterMap.find(parameter);

    if (key != parameterMap.end()) {
        auto string = key->first;
        auto update = std::get<0>(key->second);
        auto property = std::get<1>(key->second);

        update(string, property);
    }
}


/************** ViewProviderSketch::ToolManager *********************/
ViewProviderSketch::ToolManager::ToolManager(ViewProviderSketch * vp): vp(vp)
{}

std::unique_ptr<QWidget> ViewProviderSketch::ToolManager::createToolWidget() const
{
    if(vp && vp->sketchHandler) {
        return vp->sketchHandler->createToolWidget();
    }
    else {
        return nullptr;
    }
}

bool ViewProviderSketch::ToolManager::isWidgetVisible() const
{
    if(vp && vp->sketchHandler) {
        return vp->sketchHandler->isWidgetVisible();
    }
    else {
        return false;
    }
}

QPixmap ViewProviderSketch::ToolManager::getToolIcon() const
{
    if(vp && vp->sketchHandler) {
        return vp->sketchHandler->getToolIcon();
    }
    else {
        return QPixmap();
    }
}

QString ViewProviderSketch::ToolManager::getToolWidgetText() const
{
    if(vp && vp->sketchHandler) {
        return vp->sketchHandler->getToolWidgetText();
    }
    else {
        return QString();
    }
}

/*************************** SoSketchFaces **************************/

SO_NODE_SOURCE(SoSketchFaces);

SoSketchFaces::SoSketchFaces(){
    SO_NODE_CONSTRUCTOR(SoSketchFaces);

    SO_NODE_ADD_FIELD(color, (SbColor(1.0f, 1.0f, 1.0f)));
    SO_NODE_ADD_FIELD(transparency, (0.8));
    //
    auto* material = new SoMaterial;
    material->diffuseColor.connectFrom(&color);
    material->transparency.connectFrom(&transparency);

    // Enable two-sided lighting so faces are visible from both sides
    auto* shapeHints = new SoShapeHints;
    shapeHints->shapeType = SoShapeHints::UNKNOWN_SHAPE_TYPE;
    shapeHints->vertexOrdering = SoShapeHints::COUNTERCLOCKWISE;

    SoSeparator::addChild(material);
    SoSeparator::addChild(shapeHints);
    SoSeparator::addChild(coords);
    SoSeparator::addChild(norm);
    SoSeparator::addChild(faceset);
}

void SoSketchFaces::initClass()
{
    SO_NODE_INIT_CLASS(SoSketchFaces, SoFCShape, "FCShape");
}

void SoSketchFaces::doAction(SoAction* action)
{
    // FreeCAD-CH (ops#640 polish P7, SP10-Q1/Q5): Onshape leaves a hovered region's fill as it
    // is and draws its boundary curves in the hover colour
    if (onHoverHighlight && Gui::ForkKeymap::isOnshape()
        && action->isOfType(Gui::SoHighlightElementAction::getClassTypeId())) {
        auto* highlight = static_cast<Gui::SoHighlightElementAction*>(action);
        const SoDetail* detail = highlight->getElement();
        int face = 0;
        if (highlight->isHighlighted() && detail
            && detail->isOfType(SoFaceDetail::getClassTypeId())) {
            face = static_cast<const SoFaceDetail*>(detail)->getPartIndex() + 1;
        }
        onHoverHighlight(face, highlight->getColor());
        return;
    }
    inherited::doAction(action);
}

/*************************** ViewProviderSketch **************************/

// Struct for holding previous click information
SbTime ViewProviderSketch::DoubleClick::prvClickTime;
SbVec2s ViewProviderSketch::DoubleClick::prvClickPos;// used by double-click-detector
SbVec2s ViewProviderSketch::DoubleClick::prvCursorPos;
SbVec2s ViewProviderSketch::DoubleClick::newCursorPos;

//**************************************************************************
// Construction/Destruction

/* TRANSLATOR SketcherGui::ViewProviderSketch */
PROPERTY_SOURCE_WITH_EXTENSIONS(SketcherGui::ViewProviderSketch, PartGui::ViewProvider2DObject)


ViewProviderSketch::ViewProviderSketch()
    : SelectionObserver(false)
    , toolManager(this)
    , editingCancelled(false)
    , Mode(STATUS_NONE)
    , pcSketchFaces(new SoSketchFaces)
    , pcSketchFacesToggle(new SoToggleSwitch)
    , pcSelectedRegionsRoot(new SoSwitch)
    , pcSelectedRegions(new SoSketchFaces)
    , listener(nullptr)
    , editCoinManager(nullptr)
    , snapManager(nullptr)
    , pObserver(std::make_unique<ViewProviderSketch::ParameterObserver>(*this))
    , sketchHandler(nullptr)
    , viewOrientationFactor(1)
    , blockContextMenu(false)
{
    PartGui::ViewProviderAttachExtension::initExtension(this);
    PartGui::ViewProviderGridExtension::initExtension(this);

    ADD_PROPERTY_TYPE(Autoconstraints,
                      (true),
                      "Auto Constraints",
                      (App::PropertyType)(App::Prop_None),
                      "Create auto constraints");
    ADD_PROPERTY_TYPE(AvoidRedundant,
                      (true),
                      "Auto Constraints",
                      (App::PropertyType)(App::Prop_None),
                      "Avoid redundant autoconstraint");
    ADD_PROPERTY_TYPE(
        TempoVis,
        (Py::None()),
        "Visibility automation",
        (App::PropertyType)(App::Prop_ReadOnly),
        "Object that handles hiding and showing other objects when entering/leaving sketch.");
    // FreeCAD-CH (ops#1395): the edit's visibility automation is not a change of the document
    // (setEdit sets it, unsetEdit clears it): entering a sketch left the document modified
    TempoVis.setStatus(App::Property::NoModify, true);
    ADD_PROPERTY_TYPE(
        HideDependent,
        (true),
        "Visibility automation",
        (App::PropertyType)(App::Prop_ReadOnly),
        "If true, all objects that depend on the sketch are hidden when opening editing.");
    ADD_PROPERTY_TYPE(
        ShowLinks,
        (true),
        "Visibility automation",
        (App::PropertyType)(App::Prop_ReadOnly),
        "If true, all objects used in links to external geometry are shown when opening sketch.");
    ADD_PROPERTY_TYPE(
        ShowSupport,
        (true),
        "Visibility automation",
        (App::PropertyType)(App::Prop_ReadOnly),
        "If true, all objects this sketch is attached to are shown when opening sketch.");
    ADD_PROPERTY_TYPE(RestoreCamera,
                      (true),
                      "Visibility automation",
                      (App::PropertyType)(App::Prop_ReadOnly),
                      "If true, camera position before entering sketch is remembered, and restored "
                      "after closing it.");
    ADD_PROPERTY_TYPE(
        ForceOrtho,
        (false),
        "Visibility automation",
        (App::PropertyType)(App::Prop_ReadOnly),
        "If true, camera type will be forced to orthographic view when entering editing mode.");
    ADD_PROPERTY_TYPE(
        SectionView,
        (false),
        "Visibility automation",
        (App::PropertyType)(App::Prop_ReadOnly),
        "If true, only objects (or part of) located behind the sketch plane are visible.");
    ADD_PROPERTY_TYPE(EditingWorkbench,
                      ("SketcherWorkbench"),
                      "Visibility automation",
                      (App::PropertyType)(App::Prop_ReadOnly),
                      "Name of the workbench to activate when editing this sketch.");
    ADD_PROPERTY_TYPE(VisualLayerList,
                      (VisualLayer()),
                      "Layers",
                      (App::PropertyType)(App::Prop_ReadOnly),
                      "Information about the Visual Representation of layers");

    ADD_PROPERTY_TYPE(
        AutoColor,
        (true),
        "Object Style",
        (App::PropertyType)(App::Prop_None),
        "If true, this sketch will be colored based on user preferences. Turn it off to set color explicitly.");

    // TODO: This is part of a naive minimal implementation to substitute rendering order
    // Three equally visual layers to enable/disable layer.
    std::vector<VisualLayer> layers;
    layers.emplace_back();                // Normal layer
    layers.emplace_back(0x7E7E);          // Discontinuous line layer
    layers.emplace_back(0xFFFF, 3, false);// Hidden layer

    VisualLayerList.setValues(std::move(layers));

    ParameterGrp::handle hGrp =
        App::GetApplication().GetParameterGroupByPath("User parameter:BaseApp/Preferences/View");
    const int defaultSketchVertexSize = 4;
    auto psize = hGrp->GetInt("DefaultShapePointSize", defaultSketchVertexSize);

    PointSize.setValue(psize);

    // visibility automation and other parameters: update parameter and property defaults to follow
    // preferences
    pObserver->initParameters();
    pObserver->subscribeToParameters();

    sPixmap = "Sketcher_Sketch";

    // rubberband selection
    rubberband = std::make_unique<Gui::Rubberband>();

    cameraSensor.setFunction(&ViewProviderSketch::camSensCB);

    updateColorPropertiesVisibility();

    pcSketchFacesToggle->addChild(pcSketchFaces);

    // FreeCAD-CH (selection parity SQ11): the selected regions, unpickable so the edit mode's
    // picks still find the sketch's points, curves and constraints under them
    auto selectedRegions = new SoSeparator;
    auto unpickable = new SoPickStyle;
    unpickable->style = SoPickStyle::UNPICKABLE;
    selectedRegions->addChild(unpickable);
    selectedRegions->addChild(pcSelectedRegions);
    pcSelectedRegionsRoot->addChild(selectedRegions);
    pcSelectedRegionsRoot->whichChild = SO_SWITCH_NONE;

    // FreeCAD-CH (ops#640 polish P7): the 3D view's hovered region's boundary curves
    pcRegionHoverRoot = new SoSwitch;
    pcRegionHoverRoot->setName("RegionHoverEdges");
    auto regionHover = new SoAnnotation;
    auto regionHoverPick = new SoPickStyle;
    regionHoverPick->style = SoPickStyle::UNPICKABLE;
    regionHoverColor = new SoBaseColor;
    regionHoverStyle = new SoDrawStyle;
    regionHoverCoords = new SoCoordinate3;
    regionHoverLines = new SoLineSet;
    regionHover->addChild(regionHoverPick);
    regionHover->addChild(regionHoverColor);
    regionHover->addChild(regionHoverStyle);
    regionHover->addChild(regionHoverCoords);
    regionHover->addChild(regionHoverLines);
    pcRegionHoverRoot->addChild(regionHover);
    pcRegionHoverRoot->whichChild = SO_SWITCH_NONE;
    pcSketchFaces->onHoverHighlight = [this](int face, const SbColor& color) {
        showRegionHover(face, color);
    };
}

ViewProviderSketch::~ViewProviderSketch()
{
    connectionToolWidget.disconnect();
    connectChangedObject.disconnect();  // the application's signal outlives a closed document's
    pcSketchFaces->onHoverHighlight = nullptr;  // FreeCAD-CH (ops#640 polish P7)
}

void ViewProviderSketch::slotUndoDocument(const Gui::Document& /*doc*/)
{
    // If undo is triggered during a drag operation, the drag must be canceled to avoid using
    // stale geometry IDs, which would lead to a crash.
    if (!drag.Dragged.empty() || !drag.DragConstraintSet.empty()) {
        drag.reset();
        setSketchMode(STATUS_NONE);
        resetPositionText();
    }

    // Note 1: this slot is only operative during edit mode (see signal connection/disconnection)
    // Note 2: ViewProviderSketch::UpdateData does not generate updates during undo/redo
    //         transactions as mid-transaction data may not be in a valid state (e.g. constraints
    //         may reference invalid geometry). However undo/redo notify SketchObject after the
    //         undo/redo and before this slot is called.
    // Note 3: Note that recomputes are no longer inhibited during the call to this slot.
    forceUpdateData();
}

void ViewProviderSketch::slotRedoDocument(const Gui::Document& /*doc*/)
{
    // If redo is triggered during a drag operation, the drag must be canceled to avoid using
    // stale geometry IDs, which would lead to a crash.
    if (!drag.Dragged.empty() || !drag.DragConstraintSet.empty()) {
        drag.reset();
        setSketchMode(STATUS_NONE);
        resetPositionText();
    }

    // Note 1: this slot is only operative during edit mode (see signal connection/disconnection)
    // Note 2: ViewProviderSketch::UpdateData does not generate updates during undo/redo
    //         transactions as mid-transaction data may not be in a valid state (e.g. constraints
    //         may reference invalid geometry). However undo/redo notify SketchObject after the
    //         undo/redo and before this slot is called.
    // Note 3: Note that recomputes are no longer inhibited during the call to this slot.
    forceUpdateData();
}

void ViewProviderSketch::forceUpdateData()
{
    if (!getSketchObject()
             ->noRecomputes) {// the sketch was already solved in SketchObject in onUndoRedoFinished
        Gui::Command::updateActive();
    }
}

/***************************** handler management ************************************/

void ViewProviderSketch::activateHandler(std::unique_ptr<DrawSketchHandler> newHandler)
{
    assert(editCoinManager);
    assert(!sketchHandler);

    sketchHandler = std::move(newHandler);
    // FreeCAD-CH (ops#640 polish P7, SP10-Q2): a tool shows no region hover; one begun before
    // the tool ends with it
    if (updateHoveredRegion(0, 0.0, 0.0)) {
        updateColor();
    }
    setSketchMode(STATUS_SKETCH_UseHandler);
    // FreeCAD-CH (ops#634): a handler takes the model picks it wants itself (a constraint tool
    // turns selection on with its own gate); a drawing tool must get every click
    setModelPicking(getEditViewer(), false);
    sketchHandler->activate(this);

    // make sure receiver has focus so immediately pressing Escape will be handled by
    // ViewProviderSketch::keyPressed() and dismiss the active handler, and not the entire
    // sketcher editor
    ensureFocus();
}

void ViewProviderSketch::deactivateHandler()
{
    assert(isInEditMode());
    if (sketchHandler) {
        sketchHandler->deactivate();
        sketchHandler = nullptr;
        setModelPicking(getEditViewer(), true);
        redrawRegionsSoon();  // FreeCAD-CH (ops#1455): the tool's longer wait ends
    }
    setSketchMode(STATUS_NONE);
}

bool ViewProviderSketch::takesModelPick() const
{
    // Only while idle or between a press on no sketch element and its release: a drag of sketch
    // geometry or a box released over a model edge stays the sketch's
    if (Mode != STATUS_NONE && Mode != STATUS_SKETCH_StartRubberBand) {
        return false;
    }
    return !isInEditMode()
        || !(preselection.isPreselectPointValid() || preselection.isPreselectCurveValid()
             || preselection.isCrossPreselected() || !preselection.PreselectConstraintSet.empty());
}

Gui::View3DInventorViewer* ViewProviderSketch::getEditViewer() const
{
    auto editDoc = Gui::Application::Instance->editDocument([this](Gui::Document* editdoc) {
        return editdoc->getEditViewProvider() == this;
    });
    if (!editDoc) {
        return nullptr;
    }
    // The view the sketch is edited in, active or not. None while the edit is ending:
    // unsetEditViewer ran before unsetEdit's deactivateHandler
    for (auto* mdi : editDoc->getMDIViewsOfType(Gui::View3DInventor::getClassTypeId())) {
        auto* viewer = static_cast<Gui::View3DInventor*>(mdi)->getViewer();
        if (viewer->getEditingViewProvider() == this) {
            return viewer;
        }
    }
    return nullptr;
}

void ViewProviderSketch::setModelPicking(Gui::View3DInventorViewer* viewer, bool on)
{
    if (!viewer) {
        return;
    }
    viewer->setSelectionEnabled(on);
    viewer->setSelectionAdditive(on);
    auto* document = getObject()->getDocument();
    if (on) {
        Gui::Selection().addSelectionGate(new ModelPickSelection(getObject()));
    }
    else if (dynamic_cast<const ModelPickSelection*>(Gui::Selection().getSelectionGate(document))) {
        Gui::Selection().rmvSelectionGate();
    }
}

/// removes the active handler
void ViewProviderSketch::purgeHandler()
{
    deactivateHandler();
    Gui::Selection().clearSelection();

    // FreeCAD-CH (ops#634): sketch selection plus the model picks of plain edit mode, in the view
    // the sketch is edited in (not another view that happens to be active)
    setModelPicking(getEditViewer(), true);

    // Give back the focus to the MDI to make sure VPSketch receive keyboard events.
    ensureFocus();
}

void ViewProviderSketch::setAxisPickStyle(bool on)
{
    assert(isInEditMode());
    editCoinManager->setAxisPickStyle(on);
}

void ViewProviderSketch::moveCursorToSketchPoint(Base::Vector2d point)
{

    SbVec3f sbpoint(point.x, point.y, 0.f);

    Gui::MDIView* mdi = this->getActiveView();
    Gui::View3DInventor* view = qobject_cast<Gui::View3DInventor*>(mdi);

    if (!view)
        return;

    Gui::View3DInventorViewer* viewer = view->getViewer();

    SbVec2s screencoords = viewer->getPointOnViewport(sbpoint);

    short x, y;
    screencoords.getValue(x, y);

    short height = viewer->getGLWidget()->height();// Coin3D origin bottom left, QT origin top left

    QPoint newPos = viewer->getGLWidget()->mapToGlobal(QPoint(x, height - y));

    QCursor::setPos(newPos);
}

bool ViewProviderSketch::getConstraintLabelScreenPos(int constrId,
                                                     QPoint& globalPos,
                                                     QRect& viewRect) const
{
    if (!isInEditMode() || !editCoinManager) {
        return false;
    }

    Base::Vector3d center;
    if (!editCoinManager->getDatumLabelTextCenter(constrId, center)) {
        return false;
    }

    auto* view = qobject_cast<Gui::View3DInventor*>(getActiveView());
    if (!view) {
        return false;
    }
    Gui::View3DInventorViewer* viewer = view->getViewer();

    Base::Vector3d pnt;
    getEditingPlacement().multVec(center, pnt);
    SbVec2s onViewport = viewer->getPointOnViewport(
        SbVec3f(static_cast<float>(pnt.x), static_cast<float>(pnt.y), static_cast<float>(pnt.z)));

    globalPos = viewer->mapToGlobal(viewer->toQPoint(onViewport));
    viewRect = QRect(viewer->mapToGlobal(QPoint(0, 0)), viewer->size());
    return true;
}

void ViewProviderSketch::ensureFocus()
{
    Gui::MDIView* mdi = Gui::Application::Instance->activeDocument()->getActiveView();
    mdi->setFocus();
}

void ViewProviderSketch::preselectAtPoint(Base::Vector2d point)
{
    if (Mode != STATUS_SELECT_Point && Mode != STATUS_SELECT_Edge
        && Mode != STATUS_SELECT_Constraint && Mode != STATUS_SKETCH_Drag
        && Mode != STATUS_SKETCH_DragConstraint
        && Mode != STATUS_SKETCH_UseRubberBand) {

        Gui::MDIView* mdi = this->getActiveView();
        Gui::View3DInventor* view = qobject_cast<Gui::View3DInventor*>(mdi);

        if (!view)
            return;

        Gui::View3DInventorViewer* viewer = view->getViewer();

        Base::Placement Plm = getEditingPlacement();

        auto inPlacementCoords = [&Plm](const Base::Vector3d & point) {
            Base::Vector3d pnt;
            Plm.multVec(point, pnt);
            return pnt;
        };

        auto pnt = inPlacementCoords(Base::Vector3d(point.x,point.y,0));

        SbVec3f sbpoint(static_cast<float>(pnt.x), static_cast<float>(pnt.y), static_cast<float>(pnt.z));

        SbVec2s screencoords = viewer->getPointOnViewport(sbpoint);
        auto result = getPreselectionResultAtViewportPos(screencoords, viewer);
        cachePreselectionResult(screencoords, result);

        if (detectAndShowPreselection(result) && sketchHandler) {
            sketchHandler->applyCursor();
        }
    }
}

// **********************************************************************************

void ViewProviderSketch::setSketchMode(SketchMode mode)
{
    Mode = mode;
    Gui::Application::Instance->commandManager().testActive();
}

SoPickedPointList ViewProviderSketch::getPickedPointsOnRay(
    const SbVec2s& pos,
    const Gui::View3DInventorViewer* viewer
) const
{
    SoPickedPointList picks;
    if (!viewer || !isInEditMode()) {
        return picks;
    }

    auto root = new SoSeparator;
    root->ref();
    root->addChild(viewer->getSoRenderManager()->getCamera());

    auto trans = new SoTransform;
    trans->ref();
    trans->setMatrix(Base::convertTo<SbMatrix>(getDocument()->getEditingTransform()));
    root->addChild(trans);
    root->addChild(editCoinManager->getRootEditNode());

    SoRayPickAction rp(viewer->getSoRenderManager()->getViewportRegion());
    rp.setPickAll(true);
    rp.setPoint(pos);
    rp.setRadius(viewer->getPickRadius());
    rp.apply(root);

    const SoPickedPointList& pickedPoints = rp.getPickedPointList();
    for (int i = 0; i < pickedPoints.getLength(); ++i) {
        if (SoPickedPoint* pickedPoint = pickedPoints[i]) {
            picks.append(new SoPickedPoint(*pickedPoint));
        }
    }

    root->unref();
    trans->unref();

    return picks;
}

EditModeCoinManager::PreselectionResult ViewProviderSketch::getPreselectionResultAtViewportPos(
    const SbVec2s& pos,
    const Gui::View3DInventorViewer* viewer
) const
{
    SoPickedPointList points = getPickedPointsOnRay(pos, viewer);
    int hoveredPointIndex = EditModeCoinManager::PreselectionResult::InvalidPoint;
    if (viewProviderParameters.hasLastPreselectionResult
        && viewProviderParameters.lastPreselectionResult.Kind
            == EditModeCoinManager::PreselectionResult::HitKind::Point) {
        hoveredPointIndex = viewProviderParameters.lastPreselectionResult.PointIndex;
    }

    return editCoinManager->detectPreselection(points, pos, hoveredPointIndex);
}

void ViewProviderSketch::cachePreselectionResult(
    const SbVec2s& pos,
    const EditModeCoinManager::PreselectionResult& result
)
{
    viewProviderParameters.lastPreselectionCursorPos = pos;
    viewProviderParameters.lastPreselectionResult = result;
    viewProviderParameters.hasLastPreselectionResult = result.hasWinner();
}

EditModeCoinManager::PreselectionResult ViewProviderSketch::resolveClickPreselectionResult(
    const EditModeCoinManager::PreselectionResult& clickResult,
    const SbVec2s& cursorPos,
    const Gui::View3DInventorViewer* viewer
) const
{
    if (!viewer || !viewProviderParameters.hasLastPreselectionResult) {
        return clickResult;
    }
    if (const auto* navigation = viewer->navigationStyle(); navigation && navigation->isStartingDrag()) {
        return clickResult;  // FreeCAD-CH (ops#1623): the mouse has moved on since this press
    }

    short dx = 0;
    short dy = 0;
    (cursorPos - viewProviderParameters.lastPreselectionCursorPos).getValue(dx, dy);

    float distanceSquared = static_cast<float>(dx) * static_cast<float>(dx)
        + static_cast<float>(dy) * static_cast<float>(dy);
    float pickRadius = viewer->getPickRadius();
    if (distanceSquared > pickRadius * pickRadius) {
        return clickResult;
    }

    return viewProviderParameters.lastPreselectionResult;
}

namespace
{

/// The sub-element names of a preselection result: one, or one per constraint
std::vector<std::string> preselectionNames(const EditModeCoinManager::PreselectionResult& result)
{
    std::vector<std::string> subElementNames;
    switch (result.Kind) {
        case EditModeCoinManager::PreselectionResult::HitKind::Point:
            subElementNames.emplace_back("Vertex" + std::to_string(result.PointIndex + 1));
            break;
        case EditModeCoinManager::PreselectionResult::HitKind::Edge:
            if (result.GeoIndex >= 0) {
                subElementNames.emplace_back("Edge" + std::to_string(result.GeoIndex + 1));
            }
            else {
                subElementNames.emplace_back(
                    "ExternalEdge"
                    + std::to_string(-result.GeoIndex + Sketcher::GeoEnum::RefExt + 1)
                );
            }
            break;
        case EditModeCoinManager::PreselectionResult::HitKind::Axis:
            switch (result.Cross) {
                case EditModeCoinManager::PreselectionResult::Axes::RootPoint:
                    subElementNames.emplace_back("RootPoint");
                    break;
                case EditModeCoinManager::PreselectionResult::Axes::HorizontalAxis:
                    subElementNames.emplace_back("H_Axis");
                    break;
                case EditModeCoinManager::PreselectionResult::Axes::VerticalAxis:
                    subElementNames.emplace_back("V_Axis");
                    break;
                case EditModeCoinManager::PreselectionResult::Axes::None:
                    break;
            }
            break;
        case EditModeCoinManager::PreselectionResult::HitKind::Constraint:
            subElementNames.reserve(result.ConstrIndices.size());
            for (int constraintId : result.ConstrIndices) {
                subElementNames.emplace_back(
                    Sketcher::PropertyConstraintList::getConstraintName(constraintId)
                );
            }
            break;
        case EditModeCoinManager::PreselectionResult::HitKind::None:
            break;
    }
    return subElementNames;
}

}  // namespace

bool ViewProviderSketch::getPreselectionAtViewportPos(
    const SbVec2s& pos,
    const Gui::View3DInventorViewer* viewer,
    std::vector<std::string>& subElementNames,
    Base::Vector3d& pickedPoint
)
{
    subElementNames.clear();

    EditModeCoinManager::PreselectionResult result = getPreselectionResultAtViewportPos(pos, viewer);
    if (!result.hasWinner() || !result.hasPickedPoint()) {
        return false;
    }

    pickedPoint = result.pickedPoint();
    subElementNames = preselectionNames(result);
    return !subElementNames.empty();
}

void ViewProviderSketch::getSelectOtherPicks(
    const SbVec2s& pos,
    const Gui::View3DInventorViewer* viewer,
    std::vector<Gui::PickData>& picks
)
{
    using Result = EditModeCoinManager::PreselectionResult;

    picks.clear();
    // as for a hover: not while a tool, a drag or a box selection runs
    if (!isInEditMode() || Mode != STATUS_NONE || sketchHandler) {
        return;
    }

    Sketcher::SketchObject* sketch = getSketchObject();
    const std::string docName = sketch->getDocument()->getName();
    const std::string objName = sketch->getNameInDocument();
    // An entry finds the sketch again when it runs, and does nothing once the sketch has left the
    // edit or something else runs in it
    auto idleSketch = [docName, objName]() -> ViewProviderSketch* {
        App::Document* doc = App::GetApplication().getDocument(docName.c_str());
        App::DocumentObject* obj = doc ? doc->getObject(objName.c_str()) : nullptr;
        auto* vp = obj ? dynamic_cast<ViewProviderSketch*>(
                             Gui::Application::Instance->getViewProvider(obj)
                         )
                       : nullptr;
        return vp && vp->isInEditMode() && vp->Mode == STATUS_NONE && !vp->sketchHandler ? vp
                                                                                          : nullptr;
    };

    // the hover's point first, as the hover keeps it among points within reach
    int hoveredPointIndex = Result::InvalidPoint;
    if (viewProviderParameters.hasLastPreselectionResult
        && viewProviderParameters.lastPreselectionResult.Kind == Result::HitKind::Point) {
        hoveredPointIndex = viewProviderParameters.lastPreselectionResult.PointIndex;
    }

    std::set<std::string> seen;
    SoPickedPointList points = getPickedPointsOnRay(pos, viewer);
    for (Result result : editCoinManager->detectAllPreselections(points, pos, hoveredPointIndex)) {
        if (!result.hasPickedPoint()) {
            continue;
        }
        // an edge in a group is shown and taken as the group's handle, as for a hover
        if (result.Kind == Result::HitKind::Edge) {
            result.GeoIndex = sketch->getGroupHandleIfInGroup(result.GeoIndex);
        }
        std::vector<std::string> names = preselectionNames(result);
        if (names.size() != 1 || !seen.insert(names.front()).second) {
            continue;
        }
        const std::string name = names.front();
        const Base::Vector3d pickedPoint = result.pickedPoint();

        Gui::PickData pick;
        pick.obj = sketch;
        pick.element = name;
        pick.docName = docName;
        pick.objName = objName;
        pick.subName = name;
        pick.preselect = [idleSketch, result]() {
            if (ViewProviderSketch* vp = idleSketch()) {
                if (vp->detectAndShowPreselection(result)) {
                    if (vp->updateGlyphHover()) {  // FreeCAD-CH (ops#640 polish P1b)
                        vp->editCoinManager->updateVirtualSpace();
                    }
                    vp->editCoinManager->drawConstraintIcons();
                    vp->updateColor();
                }
            }
        };
        pick.select = [idleSketch, name, pickedPoint]() {
            if (ViewProviderSketch* vp = idleSketch()) {
                std::stringstream ss;
                ss << name;
                vp->preselectToSelection(ss, pickedPoint, /*toggle=*/false);
            }
        };
        picks.push_back(std::move(pick));
    }
}

bool ViewProviderSketch::keyPressed(bool pressed, int key)
{
    if (getEditingMode() != ViewProviderSketch::Default) {
        return ViewProvider2DObject::keyPressed(pressed, key);
    }

    switch (key) {
        case SoKeyboardEvent::ESCAPE: {
            // make the handler quit but not the edit mode
            if (isInEditMode() && sketchHandler) {
                sketchHandler->registerPressedKey(pressed, key); // delegate
                return true;
            }
            if (isInEditMode() && !drag.DragConstraintSet.empty()) {
                if (!pressed) {
                    drag.DragConstraintSet.clear();
                }
                return true;
            }
            if (isInEditMode() && !drag.Dragged.empty()) {
                if (!pressed) {
                    cancelDragMove();
                    setSketchMode(STATUS_NONE);
                }
                return true;
            }
            if (isInEditMode()) {
                // #0001479: 'Escape' key dismissing dialog cancels Sketch editing
                // If we receive a button release event but not a press event before
                // then ignore this one.
                if (!pressed && !viewProviderParameters.buttonPress)
                    return true;
                viewProviderParameters.buttonPress = pressed;

                // More control over Sketcher edit mode Esc key behavior
                // https://forum.freecad.org/viewtopic.php?f=3&t=42207
                return viewProviderParameters.handleEscapeButton;
            }
            return false;
        } break;
        case SoKeyboardEvent::RETURN:  // ENTER is the same key
        case SoKeyboardEvent::PAD_ENTER: {
            // FreeCAD-CH (ops#640, hands-on C-4): a tool waiting for Enter (the Fillet tool's
            // previewed corner) takes it; it may be gone after it
            if (isInEditMode() && sketchHandler) {
                auto* target = dynamic_cast<SketchEnterTarget*>(sketchHandler.get());
                if (target && target->takesEnter()) {
                    if (pressed) {
                        target->enterPressed();
                    }
                    return true;
                }
                sketchHandler->registerPressedKey(pressed, key);
            }
        } break;
        default: {
            if (isInEditMode() && sketchHandler)
                sketchHandler->registerPressedKey(pressed, key);
        }
    }

    return true;// handle all other key events
}

void ViewProviderSketch::setAngleSnapping(bool enable, Base::Vector2d referencePoint)
{
    assert(snapManager);
    snapManager->setAngleSnapping(enable, referencePoint);
}

bool ViewProviderSketch::getProjectingLine(const SbVec2s& pnt,
                                           const Gui::View3DInventorViewer* viewer,
                                           SbLine& line) const
{
    if (!viewer || !viewer->getSoRenderManager()) {
        return false;
    }

    const SbViewportRegion& vp = viewer->getSoRenderManager()->getViewportRegion();
    const SbVec2s viewportPixels = vp.getViewportSizePixels();
    if (viewportPixels[0] <= 0 || viewportPixels[1] <= 0) {
        return false;
    }

    short x, y;
    pnt.getValue(x, y);
    SbVec2f VPsize = vp.getViewportSize();
    float dX, dY;
    VPsize.getValue(dX, dY);

    float fRatio = vp.getViewportAspectRatio();
    if (!std::isfinite(dX) || !std::isfinite(dY) || !std::isfinite(fRatio)
        || fRatio <= std::numeric_limits<float>::epsilon()) {
        return false;
    }

    float pX = static_cast<float>(x) / static_cast<float>(viewportPixels[0]);
    float pY = static_cast<float>(y) / static_cast<float>(viewportPixels[1]);

    // now calculate the real points respecting aspect ratio information
    //
    if (fRatio > 1.0f) {
        pX = (pX - 0.5f * dX) * fRatio + 0.5f * dX;
    }
    else if (fRatio < 1.0f) {
        pY = (pY - 0.5f * dY) / fRatio + 0.5f * dY;
    }

    if (!std::isfinite(pX) || !std::isfinite(pY)) {
        return false;
    }

    SoCamera* pCam = viewer->getSoRenderManager()->getCamera();
    if (!pCam) {
        return false;
    }

    SbViewVolume vol = pCam->getViewVolume();

    vol.projectPointToLine(SbVec2f(pX, pY), line);
    return isFiniteVector(line.getPosition()) && isFiniteVector(line.getDirection());
}

Base::Placement ViewProviderSketch::getEditingPlacement() const
{
    auto editDoc = Gui::Application::Instance->editDocument([this](Gui::Document* editdoc) {
        return editdoc->getInEdit() == this;
    });
    if (!editDoc) {
        return getSketchObject()->globalPlacement();
    }

    // TODO: won't work if there is scale. Hmm... what to do...
    return Base::Placement(editDoc->getEditingTransform());
}

bool ViewProviderSketch::getCoordsOnSketchPlane(const SbVec3f& point, const SbVec3f& normal,
                                                double& u, double& v) const
{
    if (!isFiniteVector(point) || !isFiniteVector(normal)) {
        return false;
    }

    // Plane form
    Base::Vector3d R0(0, 0, 0), RN(0, 0, 1), RX(1, 0, 0), RY(0, 1, 0);

    // move to position of Sketch
    Base::Placement Plz = getEditingPlacement();
    R0 = Plz.getPosition();
    Base::Rotation tmp(Plz.getRotation());
    tmp.multVec(RN, RN);
    tmp.multVec(RX, RX);
    tmp.multVec(RY, RY);
    Plz.setRotation(tmp);

    // line
    Base::Vector3d R1(point[0], point[1], point[2]), RA(normal[0], normal[1], normal[2]);
    if (!isFiniteVector(R0) || !isFiniteVector(RN) || !isFiniteVector(RX) || !isFiniteVector(RY)
        || !isFiniteVector(R1) || !isFiniteVector(RA)) {
        return false;
    }

    const double denominator = RN * RA;
    if (!std::isfinite(denominator) || fabs(denominator) < std::numeric_limits<float>::epsilon()) {
        return false;
    }

    // intersection point on plane
    const double distance = (RN * (R0 - R1)) / denominator;
    if (!std::isfinite(distance)) {
        return false;
    }

    Base::Vector3d S = R1 + distance * RA;
    if (!isFiniteVector(S)) {
        return false;
    }

    // distance to x Axle of the sketch
    S.TransformToCoordinateSystem(R0, RX, RY);
    if (!isFiniteVector(S)) {
        return false;
    }

    u = S.x;
    v = S.y;
    return std::isfinite(u) && std::isfinite(v);
}

bool ViewProviderSketch::mouseButtonPressed(int Button, bool pressed, const SbVec2s& cursorPos,
                                            const Gui::View3DInventorViewer* viewer)
{
    if (getEditingMode() != ViewProviderSketch::Default) {
        return ViewProvider2DObject::mouseButtonPressed(Button, pressed, cursorPos, viewer);
    }
    assert(isInEditMode());

    // Calculate 3d point to the mouse position
    SbLine line;
    if (!getProjectingLine(cursorPos, viewer, line)) {
        return false;
    }
    SbVec3f point = line.getPosition();
    SbVec3f normal = line.getDirection();

    // use scoped_ptr to make sure that instance gets deleted in all cases
    boost::scoped_ptr<SoPickedPoint> pp(this->getPointOnRay(cursorPos, viewer));
    EditModeCoinManager::PreselectionResult clickResult
        = getPreselectionResultAtViewportPos(cursorPos, viewer);
    EditModeCoinManager::PreselectionResult resolvedClickResult
        = resolveClickPreselectionResult(clickResult, cursorPos, viewer);

    // Radius maximum to allow double click event
    const int dblClickRadius = 5;

    double x = std::numeric_limits<double>::quiet_NaN();
    double y = std::numeric_limits<double>::quiet_NaN();
    SbVec3f pos = point;
    Base::Vector3d selectionPoint = Base::convertTo<Base::Vector3d>(point);

    if (resolvedClickResult.hasPickedPoint()) {
        pos = Base::convertTo<SbVec3f>(resolvedClickResult.pickedPoint());
        selectionPoint = resolvedClickResult.pickedPoint();
    }
    else if (pp) {
        const SoDetail* detail = pp->getDetail();
        if (detail && detail->getTypeId() == SoPointDetail::getClassTypeId()) {
            pos = pp->getPoint();
        }
        selectionPoint = Base::convertTo<Base::Vector3d>(pp->getPoint());
    }
    const bool hasSelectionPoint = resolvedClickResult.hasPickedPoint() || static_cast<bool>(pp);

    std::unique_ptr<SnapManager::SnapHandle> snapHandle;
    if (!getCoordsOnSketchPlane(pos, normal, x, y)) {
        return false;
    }
    snapHandle = std::make_unique<SnapManager::SnapHandle>(snapManager.get(), Base::Vector2d(x, y));

    // Left Mouse button ****************************************************
    if (Button == 1) {
        if (pressed) {
            // Do things depending on the mode of the user interaction
            switch (Mode) {
                case STATUS_NONE: {
                    bool done = false;
                    detectAndShowPreselection(resolvedClickResult);

                    switch (resolvedClickResult.Kind) {
                        case EditModeCoinManager::PreselectionResult::HitKind::Point:
                            setSketchMode(STATUS_SELECT_Point);
                            done = true;
                            break;
                        case EditModeCoinManager::PreselectionResult::HitKind::Edge:
                            setSketchMode(STATUS_SELECT_Edge);
                            done = true;
                            break;
                        case EditModeCoinManager::PreselectionResult::HitKind::Axis:
                            setSketchMode(STATUS_SELECT_Cross);
                            done = true;
                            break;
                        case EditModeCoinManager::PreselectionResult::HitKind::Constraint:
                            setSketchMode(STATUS_SELECT_Constraint);
                            done = true;
                            break;
                        case EditModeCoinManager::PreselectionResult::HitKind::None:
                            break;
                    }

                    // Double click events variables
                    float dci = (float)QApplication::doubleClickInterval() / 1000.0F;

                    modelPickedInClick = false;  // FreeCAD-CH (ops#634)
                    // FreeCAD-CH (ops#1623): a click and then a drag from the same place
                    const auto* navigation = viewer->navigationStyle();
                    if (done && !(navigation && navigation->isStartingDrag())
                        && SbVec2f(cursorPos - DoubleClick::prvClickPos).length() < dblClickRadius
                        && (SbTime::getTimeOfDay() - DoubleClick::prvClickTime).getValue() < dci) {

                        // Double Click Event Occurred
                        editDoubleClicked();
                        // Reset Double Click Static Variables
                        DoubleClick::prvClickTime = SbTime();
                        DoubleClick::prvClickPos = SbVec2s(
                            -16000,
                            -16000);// certainly far away from any clickable place, to avoid
                                    // re-trigger of double-click if next click happens fast.
                        if (Mode != STATUS_SELECT_Wire) {
                            setSketchMode(STATUS_NONE);
                        }
                    }
                    else {
                        DoubleClick::prvClickTime = SbTime::getTimeOfDay();
                        DoubleClick::prvClickPos = cursorPos;
                        DoubleClick::prvCursorPos = cursorPos;
                        DoubleClick::newCursorPos = cursorPos;
                        if (!done) {
                            setSketchMode(STATUS_SKETCH_StartRubberBand);
                        }
                    }

                    return done;
                }
                case STATUS_SKETCH_UseHandler: {
                    Base::Vector2d snappedPos = snapHandle->compute();
                    return sketchHandler->pressButton(snappedPos);
                }
                default:
                    return false;
            }
        }
        else {// Button 1 released
            // Do things depending on the mode of the user interaction
            switch (Mode) {
                case STATUS_SELECT_Point:
                    if (hasSelectionPoint) {
                        //  Do selection
                        std::stringstream ss;
                        ss << "Vertex" << preselection.getPreselectionVertexIndex();

                        preselectToSelection(ss, selectionPoint, true);
                    }
                    setSketchMode(STATUS_NONE);
                    return true;
                case STATUS_SELECT_Edge:
                    if (hasSelectionPoint) {
                        std::stringstream ss;
                        if (preselection.isEdge())
                            ss << "Edge" << preselection.getPreselectionEdgeIndex();
                        else// external geometry
                            ss << "ExternalEdge" << preselection.getPreselectionExternalEdgeIndex();

                        preselectToSelection(ss, selectionPoint, true);
                    }
                    setSketchMode(STATUS_NONE);
                    return true;
                case STATUS_SELECT_Cross:
                    if (hasSelectionPoint) {
                        std::stringstream ss;
                        switch (preselection.PreselectCross) {
                            case Preselection::Axes::RootPoint:
                                ss << "RootPoint";
                                break;
                            case Preselection::Axes::HorizontalAxis:
                                ss << "H_Axis";
                                break;
                            case Preselection::Axes::VerticalAxis:
                                ss << "V_Axis";
                                break;
                            default:
                                break;
                        }

                        preselectToSelection(ss, selectionPoint, true);
                    }
                    setSketchMode(STATUS_NONE);
                    return true;
                case STATUS_SELECT_Wire: {
                    toggleWireSelection(preselection.PreselectCurve);
                    setSketchMode(STATUS_NONE);
                    return true;
                }
                case STATUS_SELECT_Constraint: {
                    if (hasSelectionPoint) {
                        auto sels = preselection.PreselectConstraintSet;
                        for (int id : sels) {
                            std::stringstream ss;
                            ss << Sketcher::PropertyConstraintList::getConstraintName(id);

                            preselectToSelection(ss, selectionPoint, true);
                        }
                    }
                    setSketchMode(STATUS_NONE);
                    return true;
                }
                case STATUS_SKETCH_Drag: {
                    Base::Vector2d snappedPos = snapHandle->compute();
                    commitDragMove(snappedPos.x, snappedPos.y);
                    setSketchMode(STATUS_NONE);
                    return true;
                }
                case STATUS_SKETCH_DragConstraint: {
                    if (!drag.DragConstraintSet.empty()) {
                        auto idset = drag.DragConstraintSet;
                        // restore the old positions before opening the transaction and setting the new positions
                        for (int id : idset) {
                            moveConstraint(id, Base::Vector2d(drag.xInit, drag.yInit));
                        }

                        getDocument()->openCommand(QT_TRANSLATE_NOOP("Command", "Drag Constraint"));
                        std::vector<Sketcher::Constraint*> constraints = getConstraints();

                        // get snapped position
                        Base::Vector2d snappedPos = snapHandle->compute();

                        for (int id : idset) {
                            Sketcher::Constraint* constr = constraints[id]->clone();
                            moveConstraint(constr, id, snappedPos);
                            constraints[id] = constr;
                        }
                        Sketcher::SketchObject* obj = getSketchObject();
                        {
                            // Disable Constraints notifications for this change
                            // so that it does not trigger a solve
                            bool enableNotify = obj->Constraints.enableNotify(false);
                            obj->Constraints.setValues(std::move(constraints));
                            obj->Constraints.enableNotify(enableNotify);
                        }

                        preselection.PreselectConstraintSet = drag.DragConstraintSet;
                        drag.DragConstraintSet.clear();
                        getDocument()->commitCommand();
                        // We didn't actually solve because this is only a cosmetic change
                        // but we still need to redraw
                        slotSolverUpdate();
                    }
                    setSketchMode(STATUS_NONE);
                    return true;
                }
                case STATUS_SKETCH_StartRubberBand:// a single click happened, so clear selection
                                                   // unless user hold control.
                    // FreeCAD-CH (ops#634): unless the click picked a model element
                    if (modelPickedInClick) {
                        modelPickedInClick = false;
                    }
                    // FreeCAD-CH (selection parity SQ11): a click inside a closed profile
                    // takes its region, toggled as the sketch's other elements are (Onshape
                    // picks regions in an open sketch)
                    else if (const int face = internalFaceAt(x, y); face > 0) {
                        std::stringstream ss;
                        ss << "InternalFace" << face;
                        Base::Vector3d onPlane;
                        getEditingPlacement().multVec(Base::Vector3d(x, y, 0.0), onPlane);
                        preselectToSelection(ss, onPlane, true);
                    }
                    else if (!(QApplication::keyboardModifiers() & Qt::ControlModifier)) {
                        Gui::Selection().clearSelection();
                    }
                    setSketchMode(STATUS_NONE);
                    return true;
                case STATUS_SKETCH_UseRubberBand:
                    doBoxSelection(DoubleClick::prvCursorPos, cursorPos, viewer);
                    rubberband->setWorking(false);
                    blockContextMenu = true;

                    // use draw(false, false) to avoid solver geometry with outdated construction flags
                    draw(false, false);

                    // a redraw is required in order to clear the rubberband
                    const_cast<Gui::View3DInventorViewer*>(viewer)->redraw();
                    setSketchMode(STATUS_NONE);
                    return true;
                case STATUS_SKETCH_UseHandler: {
                    sketchHandler->applyCursor();
                    Base::Vector2d snappedPos = snapHandle->compute();
                    return sketchHandler->releaseButton(snappedPos);
                }
                case STATUS_NONE:
                default:
                    return false;
            }
        }
    }
    // Right mouse button ****************************************************
    else if (Button == 2) {
        if (pressed) {
            blockContextMenu = false;

            // Do things depending on the mode of the user interaction
            switch (Mode) {
                case STATUS_NONE: {
                    detectAndShowPreselection(resolvedClickResult);

                    switch (resolvedClickResult.Kind) {
                        case EditModeCoinManager::PreselectionResult::HitKind::Point:
                            setSketchMode(STATUS_SELECT_Point);
                            break;
                        case EditModeCoinManager::PreselectionResult::HitKind::Edge:
                            setSketchMode(STATUS_SELECT_Edge);
                            break;
                        case EditModeCoinManager::PreselectionResult::HitKind::Axis:
                            setSketchMode(STATUS_SELECT_Cross);
                            break;
                        case EditModeCoinManager::PreselectionResult::HitKind::Constraint:
                            setSketchMode(STATUS_SELECT_Constraint);
                            break;
                        case EditModeCoinManager::PreselectionResult::HitKind::None:
                            break;
                    }
                    break;
                }
                case STATUS_SKETCH_UseRubberBand:
                    // Cancel rubberband
                    rubberband->setWorking(false);
                    blockContextMenu = true;

                    // a redraw is required in order to clear the rubberband
                    draw(true, false);
                    const_cast<Gui::View3DInventorViewer*>(viewer)->redraw();
                    setSketchMode(STATUS_NONE);
                    return true;
                default:
                    break;
            }
        }
        else if (!pressed) {
            switch (Mode) {
                case STATUS_SKETCH_UseHandler:
                    // delegate to handler whether to quit or do otherwise
                    sketchHandler->pressRightButton(Base::Vector2d(x, y));
                    return true;
                case STATUS_NONE:
                    generateContextMenu(viewer);
                    return true;
                case STATUS_SELECT_Point:
                    if (hasSelectionPoint) {
                        //  Do selection
                        std::stringstream ss;
                        ss << "Vertex" << preselection.getPreselectionVertexIndex();

                        preselectToSelection(ss, selectionPoint, false);
                    }
                    setSketchMode(STATUS_NONE);
                    generateContextMenu(viewer);
                    return true;
                case STATUS_SELECT_Edge:
                    if (hasSelectionPoint) {
                        std::stringstream ss;
                        if (preselection.isEdge()) {
                            ss << "Edge" << preselection.getPreselectionEdgeIndex();
                        }
                        else {  // external geometry
                            ss << "ExternalEdge" << preselection.getPreselectionExternalEdgeIndex();
                        }

                        preselectToSelection(ss, selectionPoint, false);
                    }
                    setSketchMode(STATUS_NONE);
                    generateContextMenu(viewer);
                    return true;
                case STATUS_SELECT_Cross:
                    if (hasSelectionPoint) {
                        std::stringstream ss;
                        switch (preselection.PreselectCross) {
                            case Preselection::Axes::RootPoint:
                                ss << "RootPoint";
                                break;
                            case Preselection::Axes::HorizontalAxis:
                                ss << "H_Axis";
                                break;
                            case Preselection::Axes::VerticalAxis:
                                ss << "V_Axis";
                                break;
                            default:
                                break;
                        }

                        preselectToSelection(ss, selectionPoint, false);
                    }
                    setSketchMode(STATUS_NONE);
                    generateContextMenu(viewer);
                    return true;
                case STATUS_SELECT_Constraint: {
                    if (hasSelectionPoint) {
                        auto sels = preselection.PreselectConstraintSet;
                        for (int id : sels) {
                            std::stringstream ss;
                            ss << Sketcher::PropertyConstraintList::getConstraintName(id);

                            preselectToSelection(ss, selectionPoint, false);
                        }
                    }
                    setSketchMode(STATUS_NONE);
                    generateContextMenu(viewer);
                    return true;
                }
                case STATUS_SKETCH_Drag:
                case STATUS_SKETCH_DragConstraint:
                case STATUS_SKETCH_StartRubberBand:
                case STATUS_SKETCH_UseRubberBand:
                case STATUS_SELECT_Wire:
                    break;
            }
        }
    }

    return false;
}

bool ViewProviderSketch::mouseWheelEvent(int delta, const SbVec2s& cursorPos,
                                         const Gui::View3DInventorViewer* viewer)
{
    if (getEditingMode() != ViewProviderSketch::Default) {
        return ViewProvider2DObject::mouseWheelEvent(delta, cursorPos, viewer);
    }

    assert(isInEditMode());

    editCoinManager->drawConstraintIcons();

    return true;
}

void ViewProviderSketch::editDoubleClicked()
{
    if (preselection.isPreselectPointValid()) {
        Base::Console().log("double click point:%d\n", preselection.PreselectPoint);
    }
    else if (preselection.isPreselectCurveValid()) {
        int geoId = preselection.PreselectCurve;
        Sketcher::SketchObject* sketch = getSketchObject();

        // Check if the preselected edge is the handle of a Text constraint
        int textConstrId = -1;
        const auto& constraints = sketch->Constraints.getValues();
        for (int i = 0; i < static_cast<int>(constraints.size()); ++i) {
            if (constraints[i]->Type == Sketcher::Text && constraints[i]->hasElement(0)) {
                if (constraints[i]->getGeoId(0) == geoId) {
                    textConstrId = i;
                    break;
                }
            }
        }

        if (textConstrId != -1) {
            EditTextDialog editTextDialog(this, textConstrId);
            editTextDialog.exec();
            setSketchMode(STATUS_NONE);
        }
        // FreeCAD-CH (sketch patterns): a double click on a pattern's copy edits the pattern
        else if (const int pattern = patternOfGeometry(sketch, geoId, true); pattern != -1) {
            editPattern(sketch, pattern);
            setSketchMode(STATUS_NONE);
        }
        // FreeCAD-CH (selection parity P6, oracle 8 SQ9): a double click on a sketch line selects
        // nothing, as in Onshape (its chains come from a menu); upstream selected the whole
        // closed chain (STATUS_SELECT_Wire). The release that follows clears the selection.
    }
    else if (preselection.isCrossPreselected()) {
        Base::Console().log("double click cross:%d\n",
                            static_cast<int>(preselection.PreselectCross));
    }
    else if (!preselection.PreselectConstraintSet.empty()) {
        // Find the constraint
        const std::vector<Sketcher::Constraint*>& constrlist =
            getSketchObject()->Constraints.getValues();

        auto sels = preselection.PreselectConstraintSet;
        for (int id : sels) {

            Constraint* Constr = constrlist[id];

            // if its the right constraint
            if (Constr->isDimensional()) {
                int tid = getDocument()->openCommand(
                    QT_TRANSLATE_NOOP("Command", "Modify sketch constraints"));
                // The value field at the label, or the dialog (DimensionValueInPlace). It closes
                // the transaction.
                askDatumValues(getSketchObject(), {id}, tid, DatumRequest::ExistingConstraint);
            }
            else if (Constr->Type == Sketcher::Text) {
                EditTextDialog editTextDialog(this, id);
                editTextDialog.exec();
            }
        }
    }
}

void ViewProviderSketch::toggleWireSelection(int clickedGeoId)
{
    Sketcher::SketchObject* obj = getSketchObject();

    const Part::Geometry* geo1 = obj->getGeometry(clickedGeoId);
    if (!geo1 || isPoint(*geo1) || isCircle(*geo1) || isEllipse(*geo1) || isPeriodicBSplineCurve(*geo1)) {
        return;
    }

    auto getSelectionName = [](int id) {
        std::stringstream ss;
        if (id >= 0) {
            ss << "Edge" << (id + 1);
        }
        else {
            ss << "ExternalEdge" << (Sketcher::GeoEnum::RefExt - id + 1);
        }
        return ss.str();
    };

    bool selecting = isSelected(getSelectionName(clickedGeoId));

    struct CandidateEdge {
        int geoId;
        Base::Vector3d pStart;
        Base::Vector3d pEnd;
    };
    std::vector<CandidateEdge> candidateEdges;

    auto addCandidate = [&obj, &candidateEdges](int geoId) {
        const Part::Geometry* geo = obj->getGeometry(geoId);
        if (!geo || isPoint(*geo) || isCircle(*geo) || isEllipse(*geo) || isPeriodicBSplineCurve(*geo)) {
            return;
        }
        Base::Vector3d p1 = obj->getPoint(geoId, PointPos::start);
        Base::Vector3d p2 = obj->getPoint(geoId, PointPos::end);
        candidateEdges.push_back({geoId, p1, p2});
    };

    for (int geoId = 0; geoId <= obj->getHighestCurveIndex(); geoId++) {
        addCandidate(geoId);
    }
    for (int extGeoId = 0; extGeoId < obj->getExternalGeometryCount(); extGeoId++) {
        addCandidate(Sketcher::GeoEnum::RefExt - extGeoId);
    }

    std::vector<CandidateEdge> connectedEdges;
    auto itClicked = candidateEdges.end();
    for (auto it = candidateEdges.begin(); it != candidateEdges.end(); ++it) {
        if (it->geoId == clickedGeoId) {
            itClicked = it;
            break;
        }
    }

    if (itClicked != candidateEdges.end()) {
        connectedEdges.push_back(*itClicked);
        candidateEdges.erase(itClicked);
    }
    else {
        return;
    }

    bool partHasBeenAdded = true;
    while (partHasBeenAdded) {
        partHasBeenAdded = false;

        for (auto it = candidateEdges.begin(); it != candidateEdges.end(); ++it) {
            bool connected = false;
            for (const auto& conEdge : connectedEdges) {
                if ((it->pStart - conEdge.pStart).Length() < Precision::Confusion()
                    || (it->pStart - conEdge.pEnd).Length() < Precision::Confusion()
                    || (it->pEnd - conEdge.pStart).Length() < Precision::Confusion()
                    || (it->pEnd - conEdge.pEnd).Length() < Precision::Confusion()) {
                    connected = true;
                    break;
                }
            }

            if (connected) {
                connectedEdges.push_back(*it);
                candidateEdges.erase(it);
                partHasBeenAdded = true;
                break;
            }
        }
    }

    for (const auto& edge : connectedEdges) {
        std::string selName = getSelectionName(edge.geoId);
        if (!selecting && isSelected(selName)) {
            rmvSelection(selName);
        }
        else if (selecting && !isSelected(selName)) {
            addSelection2(selName);
        }
    }
}

bool ViewProviderSketch::mouseMove(const SbVec2s& cursorPos, Gui::View3DInventorViewer* viewer)
{
    if (getEditingMode() != ViewProviderSketch::Default) {
        return ViewProvider2DObject::mouseMove(cursorPos, viewer);
    }

    // maximum radius for mouse moves when selecting a geometry before switching to drag mode
    const int dragIgnoredDistance = 3;

    static bool selectableConstraints = true;

    if (Mode < STATUS_SKETCH_UseHandler) {
        bool tmpSelCons = QApplication::keyboardModifiers() & Qt::ShiftModifier;
        if (tmpSelCons != !selectableConstraints) {
            selectableConstraints = !tmpSelCons;
            editCoinManager->setConstraintSelectability(selectableConstraints);
        }
    }

    if (!isInEditMode()) {
        return false;
    }
    if (regionsTimer && regionsTimer->isActive()) {
        redrawRegionsSoon();  // FreeCAD-CH (ops#1455): not while the pointer moves
    }

    // ignore small moves after selection
    switch (Mode) {
        case STATUS_SELECT_Point:
        case STATUS_SELECT_Edge:
        case STATUS_SELECT_Constraint:
        case STATUS_SKETCH_StartRubberBand:
            short dx, dy;
            (cursorPos - DoubleClick::prvCursorPos).getValue(dx, dy);
            if (std::abs(dx) < dragIgnoredDistance && std::abs(dy) < dragIgnoredDistance) {
                return false;
            }
        default:
            break;
    }

    // Calculate 3d point to the mouse position
    SbLine line;
    if (!getProjectingLine(cursorPos, viewer, line)) {
        return false;
    }

    std::unique_ptr<SnapManager::SnapHandle> snapHandle;
    double x, y;
    if (!getCoordsOnSketchPlane(line.getPosition(), line.getDirection(), x, y)) {
        return false;
    }
    snapHandle = std::make_unique<SnapManager::SnapHandle>(snapManager.get(), Base::Vector2d(x, y));

    bool preselectChanged = false;
    if (Mode != STATUS_SELECT_Point && Mode != STATUS_SELECT_Edge
        && Mode != STATUS_SELECT_Constraint && Mode != STATUS_SKETCH_Drag
        && Mode != STATUS_SKETCH_DragConstraint && Mode != STATUS_SKETCH_UseRubberBand) {
        auto result = getPreselectionResultAtViewportPos(cursorPos, viewer);
        cachePreselectionResult(cursorPos, result);
        preselectChanged = detectAndShowPreselection(result);
    }

    switch (Mode) {
        case STATUS_NONE: {
            // FreeCAD-CH (ops#640 polish P7): Onshape tints the region under the pointer when
            // none of the sketch's elements is under it
            const bool element = preselection.isPreselectPointValid()
                || preselection.isPreselectCurveValid() || preselection.isCrossPreselected()
                || !preselection.PreselectConstraintSet.empty();
            int region = Gui::ForkKeymap::isOnshape() && !element ? internalFaceAt(x, y) : 0;
            // SP10-Q4: hovering a selected region changes nothing
            if (region > 0 && isSelected("InternalFace" + std::to_string(region))) {
                region = 0;
            }
            const bool regionChanged = updateHoveredRegion(region, x, y);
            if (regionChanged && !preselectChanged) {
                updateColor();
            }
            if (preselectChanged) {
                if (updateGlyphHover()) {  // FreeCAD-CH (ops#640 polish P1b)
                    editCoinManager->updateVirtualSpace();
                }
                editCoinManager->drawConstraintIcons();
                updateColor();
                return true;
            }
            return regionChanged;
        }
        case STATUS_SELECT_Point:
            if (!getSolvedSketch().hasConflicts() && preselection.isPreselectPointValid()) {
                int geoId;
                Sketcher::PointPos pos;
                getSketchObject()->getGeoVertexIndex(preselection.PreselectPoint, geoId, pos);

                initDragging(geoId, pos, viewer);
            }
            else {
                setSketchMode(STATUS_NONE);
            }
            resetPreselectPoint();
            return true;
        case STATUS_SELECT_Edge:
            if (!getSolvedSketch().hasConflicts() && preselection.isPreselectCurveValid()) {
                int geoId = preselection.PreselectCurve;
                Sketcher::PointPos pos = Sketcher::PointPos::none;

                initDragging(geoId, pos, viewer);
            }
            else {
                setSketchMode(STATUS_NONE);
            }
            resetPreselectPoint();
            return true;
        case STATUS_SELECT_Constraint: {
            setSketchMode(STATUS_SKETCH_DragConstraint);
            drag.DragConstraintSet = preselection.PreselectConstraintSet;
            Base::Vector2d selectionPos = snapHandle->compute();
            drag.xInit = selectionPos.x;
            drag.yInit = selectionPos.y;
            resetPreselectPoint();
            return true;
        }
        case STATUS_SKETCH_Drag: {
            Base::Vector2d dragPos = snapHandle->compute();
            const bool temporaryMoveSucceeded = doDragStep(dragPos.x, dragPos.y);

            if (dragAutoConstraintHandler) {
                if (temporaryMoveSucceeded) {
                    dragAutoConstraintHandler->update(drag.Dragged, dragPos);
                }
                else {
                    dragAutoConstraintHandler->clear();
                }
            }
            return true;
        }
        case STATUS_SKETCH_DragConstraint:
            if (!drag.DragConstraintSet.empty()) {
                Base::Vector2d dragPos = snapHandle->compute();
                auto idset = drag.DragConstraintSet;
                for (int id : idset) {
                    moveConstraint(id, Base::Vector2d(dragPos.x, dragPos.y));
                }
            }
            return true;
        case STATUS_SKETCH_UseHandler:
            sketchHandler->mouseMove(*snapHandle);
            if (preselectChanged) {
                editCoinManager->drawConstraintIcons();
                sketchHandler->applyCursor();
                updateColor();
            }
            return true;
        case STATUS_SKETCH_StartRubberBand: {
            // FreeCAD-CH (ops#634): the click picked a model element and the 3D view's selection
            // took its release: no button is down, no rubber band
            if (modelPickedInClick) {
                modelPickedInClick = false;
                setSketchMode(STATUS_NONE);
                return false;
            }
            setSketchMode(STATUS_SKETCH_UseRubberBand);
            rubberband->setWorking(true);
            return true;
        }
        case STATUS_SKETCH_UseRubberBand: {
            // Here we must use the device-pixel-ratio to compute the correct y coordinate
            // (#0003130)
            qreal dpr = viewer->getGLWidget()->devicePixelRatioF();
            DoubleClick::newCursorPos = cursorPos;

            // depending on selection direction (touch selection (right to left) or window selection (left to right))
            // set the appropriate color and line style using theme design tokens
            bool isRightToLeft = DoubleClick::prvCursorPos.getValue()[0] > DoubleClick::newCursorPos.getValue()[0];

            auto* styleParameterManager = Base::provideService<Gui::StyleParameters::ParameterManager>();

            // try to get colors from theme tokens
            auto touchColorValue = styleParameterManager->resolve(StyleParameters::SketcherRubberbandTouchSelectionColor).asValue<Base::Color>();
            auto windowColorValue = styleParameterManager->resolve(StyleParameters::SketcherRubberbandWindowSelectionColor).asValue<Base::Color>();

            auto color = isRightToLeft ? touchColorValue : windowColorValue;

            rubberband->setColor(color.r, color.g, color.b, color.a);
            rubberband->setLineStipple(isRightToLeft);  // dashed for touch, solid for window

            rubberband->setCoords(
                DoubleClick::prvCursorPos.getValue()[0],
                viewer->getGLWidget()->height() * dpr - DoubleClick::prvCursorPos.getValue()[1],
                DoubleClick::newCursorPos.getValue()[0],
                viewer->getGLWidget()->height() * dpr - DoubleClick::newCursorPos.getValue()[1]);
            viewer->redraw();
            return true;
        }
        default:
            return false;
    }

    return false;
}

void ViewProviderSketch::initDragging(int geoId, Sketcher::PointPos pos, Gui::View3DInventorViewer* viewer)
{
    if (geoId < 0) {
        return; // don't drag externals
    }

    // If we are trying to drag an edge that is in a group, we drag the group handle instead.
    int oldgeoId = geoId;
    geoId = getSketchObject()->getGroupHandleIfInGroup(geoId);
    if (oldgeoId != geoId) {
        // if replaced then we want to move the edge of the handle, not a point.
        pos = PointPos::none;
    }

    drag.reset();
    if (dragAutoConstraintHandler) {
        dragAutoConstraintHandler->clear();
    }
    setSketchMode(STATUS_SKETCH_Drag);
    drag.Dragged.emplace_back(geoId, pos);

    // Adding selected geos that should be dragged as well.
    for (auto geoIdi : selection.SelCurvSet) {
        if (geoIdi < 0) {
            continue; //skip externals
        }

        // If in a group, we drag the group handle instead.
        geoIdi = getSketchObject()->getGroupHandleIfInGroup(geoIdi);

        if (geoIdi == geoId) {
            // geoId is already added because it was the preselected.
            // 2 cases : either the edge was added or a point of it.
            // If its a point then we replace it by the edge.
            // If it's the edge it's replaced by itself so it's ok.

            // for arcs preserve mid point drags for rigid movement
            const Part::Geometry* geo = getSketchObject()->getGeometry(geoIdi);
            bool isArcMidDrag = (pos == Sketcher::PointPos::mid) && isArcOfCircle(*geo);

            if (!isArcMidDrag) {
                drag.Dragged[0].Pos = Sketcher::PointPos::none;
            }
        }
        else {
            // For group dragging, we skip the internal geos.
            const Part::Geometry* geo = getSketchObject()->getGeometry(geoId);
            if (!GeometryFacade::isInternalAligned(geo)) {
                drag.Dragged.emplace_back(geoIdi);
            }
        }
    }
    for (auto& pointId : selection.SelPointSet) {
        int geoIdi = 0;
        Sketcher::PointPos posi;
        getSketchObject()->getGeoVertexIndex(pointId, geoIdi, posi);
        if (geoIdi < 0) {
            continue; //skip externals
        }

        bool add = true;
        for (auto& pair : drag.Dragged) {
            int geoIdj = pair.GeoId;
            Sketcher::PointPos posj = pair.Pos;
            if (geoIdi == geoIdj && (posi == posj || posj == Sketcher::PointPos::none)) {
                add = false;
                break;
            }
        }
        if (add) {
            drag.Dragged.emplace_back(geoIdi, posi);
        }
    }

    if (!dragAutoConstraintHandler) {
        dragAutoConstraintHandler = std::make_unique<DrawSketchHandlerDragAutoConstraint>();
        dragAutoConstraintHandler->setSketchGui(this);
    }
    dragAutoConstraintHandler->initDragging(drag.Dragged);

    auto cancelDrag = [&]() {
        if (dragAutoConstraintHandler) {
            dragAutoConstraintHandler->clear();
        }
        drag.reset();
        setSketchMode(STATUS_NONE);
    };

    auto setRelative = [&]() {
        drag.relative = true;

        // Calculate the click position and use it as the initial point
        SbLine line2;
        if (!getProjectingLine(DoubleClick::prvCursorPos, viewer, line2)) {
            cancelDrag();
            return false;
        }

        double x, y;
        if (!getCoordsOnSketchPlane(line2.getPosition(), line2.getDirection(), x, y)) {
            cancelDrag();
            return false;
        }

        auto snapHandle = std::make_unique<SnapManager::SnapHandle>(snapManager.get(), Base::Vector2d(x, y));
        Base::Vector2d snappedPos = snapHandle->compute();
        drag.xInit = snappedPos.x;
        drag.yInit = snappedPos.y;
        return true;
    };

    if (drag.Dragged.size() == 1 && pos == Sketcher::PointPos::none) {
        const Part::Geometry* geo = getSketchObject()->getGeometry(geoId);

        // BSpline Control points are edge draggable only if their radius is movable
        // This is because dragging gives unwanted cosmetic results due to the scale ratio.
        // This is an heuristic as it does not check all indirect routes.
        if (GeometryFacade::isInternalType(geo, InternalType::BSplineControlPoint)) {
            if (geo->hasExtension(Sketcher::SolverGeometryExtension::getClassTypeId())) {
                auto solvext =
                    std::static_pointer_cast<const Sketcher::SolverGeometryExtension>(
                        geo->getExtension(
                            Sketcher::SolverGeometryExtension::getClassTypeId())
                        .lock());

                // Edge parameters are Independent, so weight won't move
                if (solvext->getEdge() == Sketcher::SolverGeometryExtension::Independent) {
                    setSketchMode(STATUS_NONE);
                    return;
                }

                // The B-Spline is constrained to be non-rational (equal weights), moving
                // produces a bad effect because OCCT will normalize the values of the
                // weights.
                auto grp = getSolvedSketch().getDependencyGroup(geoId,
                    Sketcher::PointPos::none);

                int bsplinegeoid = -1;

                std::vector<int> polegeoids;

                for (auto c : getSketchObject()->Constraints.getValues()) {
                    if (c->Type == Sketcher::InternalAlignment
                        && c->AlignmentType == BSplineControlPoint
                        && c->First == geoId) {

                        bsplinegeoid = c->Second;
                        break;
                    }
                }

                if (bsplinegeoid == -1) {
                    setSketchMode(STATUS_NONE);
                    return;
                }

                for (auto c : getSketchObject()->Constraints.getValues()) {
                    if (c->Type == Sketcher::InternalAlignment
                        && c->AlignmentType == BSplineControlPoint
                        && c->Second == bsplinegeoid) {

                        polegeoids.push_back(c->First);
                    }
                }

                bool allingroup = true;

                for (auto polegeoid : polegeoids) {
                    std::pair<int, Sketcher::PointPos> thispole =
                        std::make_pair(polegeoid, Sketcher::PointPos::none);

                    if (grp.find(thispole) == grp.end())// not found
                        allingroup = false;
                }

                if (allingroup) {// it is constrained to be non-rational
                    setSketchMode(STATUS_NONE);
                    return;
                }
            }
        }

        if (geo->is<Part::GeomLineSegment>() || geo->is<Part::GeomBSplineCurve>()
            || isEllipse(*geo) || isArcOfEllipse(*geo)
            || isArcOfHyperbola(*geo) || isArcOfParabola(*geo)) {
            if (!setRelative()) {
                return;
            }
        }

        if (geo->is<Part::GeomBSplineCurve>()) {
            getSketchObject()->initTemporaryBSplinePieceMove(
                geoId,
                Sketcher::PointPos::none,
                Base::Vector3d(drag.xInit, drag.yInit, 0.0),
                false);
            return;
        }
    }
    else if (drag.Dragged.size() > 1) {
        if (!setRelative()) {
            return;
        }
    }

    getSketchObject()->initTemporaryMove(drag.Dragged, false);
}

bool ViewProviderSketch::doDragStep(double x, double y)
{
    Base::Vector3d vec(x - drag.xInit, y - drag.yInit, 0);

    if (drag.Dragged.size() == 1) {
        // special single bspline point handling.
        Sketcher::PointPos PosId = drag.Dragged[0].Pos;

        if (PosId == Sketcher::PointPos::none) {
            int GeoId = drag.Dragged[0].GeoId;
            auto geo = getSketchObject()->getGeometry(GeoId);
            auto gf = GeometryFacade::getFacade(geo);

            // BSpline weights have a radius corresponding to the weight value
            // However, in order for them proportional to the B-Spline size,
            // the scenograph has a size scalefactor times the weight
            // This code normalizes the information sent to the solver.
            if (gf->getInternalType() == InternalType::BSplineControlPoint) {
                auto circle = static_cast<const Part::GeomCircle*>(geo);
                Base::Vector3d center = circle->getCenter();

                Base::Vector3d dir = vec - center;

                double scalefactor = 1.0;

                if (circle->hasExtension(
                    SketcherGui::ViewProviderSketchGeometryExtension::getClassTypeId())) {
                    auto vpext = std::static_pointer_cast<
                        const SketcherGui::ViewProviderSketchGeometryExtension>(
                            circle
                            ->getExtension(SketcherGui::ViewProviderSketchGeometryExtension::
                                getClassTypeId())
                            .lock());

                    scalefactor = vpext->getRepresentationFactor();
                }

                vec = center + dir / scalefactor;
            }
        }
    }

    if (getSketchObject()->moveGeometriesTemporary(drag.Dragged, vec, drag.relative) == 0) {
        setPositionText(Base::Vector2d(x, y));
        draw(true, false);
        return true;
    }

    return false;
}

namespace
{

/// FreeCAD-CH (ops#1455): whether each geometry is where it was
bool isUnmoved(
    const std::vector<std::unique_ptr<Part::Geometry>>& before,
    const std::vector<Part::Geometry*>& after
)
{
    constexpr double angleTolerance = 1e-9;
    return std::ranges::equal(before, after, [](const auto& was, const Part::Geometry* is) {
        if (was->template is<Part::GeomLineSegment>() && is->is<Part::GeomLineSegment>()) {
            const auto* oldLine = static_cast<const Part::GeomLineSegment*>(was.get());
            const auto* newLine = static_cast<const Part::GeomLineSegment*>(is);
            return Base::Distance(oldLine->getStartPoint(), newLine->getStartPoint())
                <= Precision::Confusion()
                && Base::Distance(oldLine->getEndPoint(), newLine->getEndPoint())
                <= Precision::Confusion();
        }
        if (!was->isSame(*is, Precision::Confusion(), angleTolerance)) {
            return false;
        }
        if (was->isDerivedFrom(Part::GeomArcOfConic::getClassTypeId())) {
            // its angles alone let the ends of a large arc move by more than the tolerance
            const auto* oldArc = static_cast<const Part::GeomArcOfConic*>(was.get());
            const auto* newArc = static_cast<const Part::GeomArcOfConic*>(is);
            return Base::Distance(oldArc->getStartPoint(true), newArc->getStartPoint(true))
                <= Precision::Confusion()
                && Base::Distance(oldArc->getEndPoint(true), newArc->getEndPoint(true))
                <= Precision::Confusion();
        }
        return true;
    });
}

}  // namespace

void ViewProviderSketch::cancelDragMove()
{
    if (dragAutoConstraintHandler) {
        dragAutoConstraintHandler->clear();
    }
    drag.reset();
    resetPositionText();
    // the steps moved only the solver's copy: it is set up again from the sketch
    getSketchObject()->solve(false);
    draw(false, true);
}

void ViewProviderSketch::commitDragMove(double x, double y)
{
    const char* cmdName = (drag.Dragged.size() == 1) ?
        (drag.Dragged[0].Pos == Sketcher::PointPos::none ?
        QT_TRANSLATE_NOOP("Command", "Drag Curve") : QT_TRANSLATE_NOOP("Command", "Drag Point"))
        : QT_TRANSLATE_NOOP("Command", "Drag geometries");

    getDocument()->openCommand(cmdName);

    Base::Vector3d vec(x - drag.xInit, y - drag.yInit, 0);

    if (drag.Dragged.size() == 1) {
        // special single bspline point handling.
        Sketcher::PointPos PosId = drag.Dragged[0].Pos;

        if (PosId == Sketcher::PointPos::none) {
            int GeoId = drag.Dragged[0].GeoId;
            auto geo = getSketchObject()->getGeometry(GeoId);
            auto gf = GeometryFacade::getFacade(geo);

            // BSpline weights have a radius corresponding to the weight value
            // However, in order for them proportional to the B-Spline size,
            // the scenograph has a size scalefactor times the weight
            // This code normalizes the information sent to the solver.
            if (gf->getInternalType() == InternalType::BSplineControlPoint) {
                auto circle = static_cast<const Part::GeomCircle*>(geo);
                Base::Vector3d center = circle->getCenter();

                Base::Vector3d dir = vec - center;

                double scalefactor = 1.0;

                if (circle->hasExtension(
                    SketcherGui::ViewProviderSketchGeometryExtension::
                    getClassTypeId())) {
                    auto vpext = std::static_pointer_cast<
                        const SketcherGui::ViewProviderSketchGeometryExtension>(
                            circle
                            ->getExtension(
                                SketcherGui::ViewProviderSketchGeometryExtension::
                                getClassTypeId())
                            .lock());

                    scalefactor = vpext->getRepresentationFactor();
                }

                vec = center + dir / scalefactor;
            }
        }
    }

    std::stringstream cmd;
    cmd << "moveGeometries(";
    cmd << "[";
    for (size_t i = 0; i < drag.Dragged.size(); ++i) {
        if (i > 0) {
            cmd << ", ";
        }
        cmd << "(" << drag.Dragged[i].GeoId << ", " << static_cast<int>(drag.Dragged[i].Pos) << ")";
    }
    cmd << "], App.Vector(" << vec.x << ", " << vec.y << ", 0)";

    if (drag.relative) {
        cmd << ", True";
    }
    cmd << ")";

    std::vector<std::unique_ptr<Part::Geometry>> before;
    for (const Part::Geometry* geo : getSketchObject()->Geometry.getValues()) {
        before.emplace_back(geo->clone());
    }
    const int constraintsBefore = getSketchObject()->Constraints.getSize();

    try {
        Gui::cmdAppObjectArgs(getObject(), cmd.str().c_str());
        if (dragAutoConstraintHandler) {
            dragAutoConstraintHandler->create(drag.Dragged);
        }
    }
    catch (const Base::Exception& e) {
        getDocument()->abortCommand();
        Base::Console().developerError("ViewProviderSketch", "Drag: %s\n", e.what());
        if (dragAutoConstraintHandler) {
            dragAutoConstraintHandler->clear();
        }
        drag.reset();
        resetPositionText();
        return;
    }

    // FreeCAD-CH (ops#1455): a drag that moved nothing (a line held at an end) leaves no undo step
    if (getSketchObject()->Constraints.getSize() == constraintsBefore
        && isUnmoved(before, getSketchObject()->Geometry.getValues())) {
        const auto keepingItsPast = getSketchObject()->givingUpAnIdleMove();
        getDocument()->abortCommand();
    }
    else {
        getDocument()->commitCommand();
    }

    tryAutoRecomputeIfNotSolve(getSketchObject());
    if (dragAutoConstraintHandler) {
        dragAutoConstraintHandler->clear();
    }
    drag.reset();
    resetPositionText();
}

void ViewProviderSketch::moveConstraint(int constNum, const Base::Vector2d& toPos, OffsetMode offset)
{
    if (auto constr = getConstraint(constNum)) {
        moveConstraint(constr, constNum, toPos, offset);
    }
}

void ViewProviderSketch::moveConstraint(Sketcher::Constraint* Constr, int constNum, const Base::Vector2d& toPos, OffsetMode offset)
{
    // are we in edit?
    if (!isInEditMode())
        return;

    Sketcher::SketchObject* obj = getSketchObject();

    if (Constr->Type == Distance || Constr->Type == DistanceX || Constr->Type == DistanceY
        || Constr->Type == Radius || Constr->Type == Diameter || Constr->Type == Weight) {

        Base::Vector3d p1(0., 0., 0.), p2(0., 0., 0.);
        if (Constr->SecondPos != Sketcher::PointPos::none) {// point to point distance
            p1 = obj->getPoint(Constr->First, Constr->FirstPos);
            p2 = obj->getPoint(Constr->Second, Constr->SecondPos);
        }
        else if (Constr->Second != GeoEnum::GeoUndef) {
            p1 = obj->getPoint(Constr->First, Constr->FirstPos);
            const Part::Geometry *geo1 = obj->getGeometry(Constr->First);
            const Part::Geometry *geo2 = obj->getGeometry(Constr->Second);

            if (isLineSegment(*geo2)) {
                if (isCircleOrArc(*geo1) && Constr->FirstPos == Sketcher::PointPos::none){
                    std::swap(geo1, geo2); // see below
                }
                else {
                    // point to line distance
                    auto lineSeg = static_cast<const Part::GeomLineSegment *>(geo2); //NOLINT
                    Base::Vector3d l2p1 = lineSeg->getStartPoint();
                    Base::Vector3d l2p2 = lineSeg->getEndPoint();
                    // calculate the projection of p1 onto line2
                    p2.ProjectToLine(p1-l2p1, l2p2-l2p1);
                    p2 += p1;
                }
            }

            if (isCircleOrArc(*geo2)) {
                if (Constr->FirstPos != Sketcher::PointPos::none){ // circular to point distance
                    auto [rad, ct] = getRadiusCenterCircleArc(geo2);

                    Base::Vector3d v = p1 - ct;
                    v = v.Normalize();
                    p2 = ct + rad * v;
                }
                else if (isCircleOrArc(*geo1)) { // circular to circular distance
                    GetCirclesMinimalDistance(geo1, geo2, p1, p2);
                }
                else if (isLineSegment(*geo1)){ // circular to line distance
                    auto lineSeg = static_cast<const Part::GeomLineSegment*>(geo1); //NOLINT
                    Base::Vector3d l2p1 = lineSeg->getStartPoint();
                    Base::Vector3d l2p2 = lineSeg->getEndPoint();

                    auto [rad, ct] = getRadiusCenterCircleArc(geo2);

                    p1.ProjectToLine(ct - l2p1, l2p2 - l2p1);// project on the line translated to origin
                    Base::Vector3d v = p1;
                    p1 += ct;
                    v.Normalize();
                    p2 = ct + v * rad;
                }
            }
        }
        else if (Constr->FirstPos != Sketcher::PointPos::none) {
            p2 = obj->getPoint(Constr->First, Constr->FirstPos);
        }
        else if (Constr->First != GeoEnum::GeoUndef) {
            const Part::Geometry* geo = obj->getGeometry(Constr->First);
            if (geo->is<Part::GeomLineSegment>()) {
                const Part::GeomLineSegment* lineSeg =
                    static_cast<const Part::GeomLineSegment*>(geo);
                p1 = lineSeg->getStartPoint();
                p2 = lineSeg->getEndPoint();
            }
            else if (geo->is<Part::GeomArcOfCircle>()) {
                auto* arc = static_cast<const Part::GeomArcOfCircle*>(geo);
                Base::Vector3d center = arc->getCenter();
                double startangle, endangle;
                arc->getRange(startangle, endangle, /*emulateCCW=*/true);

                if (Constr->Type == Distance && Constr->Second == GeoEnum::GeoUndef){
                    double arcAngle = (startangle + endangle) / 2.;
                    Base::Vector2d arcDirection(std::cos(arcAngle), std::sin(arcAngle));
                    Base::Vector2d centerToToPos = toPos - Base::Vector2d(center.x, center.y);
                    Constr->LabelDistance = centerToToPos * arcDirection;


                    draw(true, false);
                    return;
                }
                else {
                    // radius and diameter
                    p1 = center;
                    double angle = Constr->LabelPosition;
                    if (angle == 10) {
                        angle = (startangle + endangle) / 2;
                    }
                    else {
                        Base::Vector3d tmpDir = Base::Vector3d(toPos.x, toPos.y, 0) - p1;
                        angle = atan2(tmpDir.y, tmpDir.x);
                    }
                    double radius = arc->getRadius();
                    if (Constr->Type == Sketcher::Diameter) {
                        p1 = center - radius * Base::Vector3d(cos(angle), sin(angle), 0.);
                    }

                    p2 = center + radius * Base::Vector3d(cos(angle), sin(angle), 0.);
                }
            }
            else if (geo->is<Part::GeomCircle>()) {
                const Part::GeomCircle* circle = static_cast<const Part::GeomCircle*>(geo);
                double radius = circle->getRadius();
                Base::Vector3d center = circle->getCenter();
                p1 = center;

                Base::Vector3d tmpDir = Base::Vector3d(toPos.x, toPos.y, 0) - p1;

                Base::Vector3d dir = radius * tmpDir.Normalize();

                if (Constr->Type == Sketcher::Diameter)
                    p1 = center - dir;

                if (Constr->Type == Sketcher::Weight) {

                    double scalefactor = 1.0;

                    if (circle->hasExtension(
                            SketcherGui::ViewProviderSketchGeometryExtension::getClassTypeId())) {
                        auto vpext = std::static_pointer_cast<
                            const SketcherGui::ViewProviderSketchGeometryExtension>(
                            circle
                                ->getExtension(SketcherGui::ViewProviderSketchGeometryExtension::
                                                   getClassTypeId())
                                .lock());

                        scalefactor = vpext->getRepresentationFactor();
                    }

                    p2 = center + dir * scalefactor;
                }
                else
                    p2 = center + dir;
            }
            else
                return;
        }
        else
            return;
        Base::Vector3d vec = Base::Vector3d(toPos.x, toPos.y, 0) - p2;

        Base::Vector3d dir;
        if (Constr->Type == Distance || Constr->Type == Radius || Constr->Type == Diameter
            || Constr->Type == Weight)
            dir = (p2 - p1).Normalize();
        else if (Constr->Type == DistanceX)
            dir = Base::Vector3d((p2.x - p1.x >= std::numeric_limits<float>::epsilon()) ? 1 : -1, 0, 0);
        else if (Constr->Type == DistanceY)
            dir = Base::Vector3d(0, (p2.y - p1.y >= std::numeric_limits<float>::epsilon()) ? 1 : -1, 0);

        double offsetVal = 0.0;
        if (offset == OffsetConstraint) {
            if (auto* view = qobject_cast<Gui::View3DInventor*>(this->getActiveView())) {
                Gui::View3DInventorViewer* viewer = view->getViewer();
                float fHeight = -1.0;
                float fWidth = -1.0;
                viewer->getDimensions(fHeight, fWidth);
                offsetVal = (fHeight + fWidth) * 0.01;
            }
        }

        if (Constr->Type == Radius || Constr->Type == Diameter || Constr->Type == Weight) {
            double distance = vec.x * dir.x + vec.y * dir.y;
            if (distance > offsetVal) {
                distance -= offsetVal;
            }
            Constr->LabelDistance = distance;
            Constr->LabelPosition = atan2(dir.y, dir.x);
        }
        else {
            Base::Vector3d normal(-dir.y, dir.x, 0);
            double distance = vec.x * normal.x + vec.y * normal.y - offsetVal;
            Constr->LabelDistance = distance;
            if (Constr->Type == Distance || Constr->Type == DistanceX
                || Constr->Type == DistanceY) {
                vec = Base::Vector3d(toPos.x, toPos.y, 0) - (p2 + p1) / 2;
                Constr->LabelPosition = vec.x * dir.x + vec.y * dir.y;
            }
        }
    }
    else if (Constr->Type == Angle) {
        moveAngleConstraint(Constr, constNum, toPos);
    }

    draw(true, false);
}

void ViewProviderSketch::moveAngleConstraint(Sketcher::Constraint* constr, int constNum, const Base::Vector2d& toPos)
{
    Sketcher::SketchObject* obj = getSketchObject();
    Base::Vector3d p0(0., 0., 0.);
    double factor = 0.5;
    if (constr->Second != GeoEnum::GeoUndef) {// line to line angle
        if (constr->Third == GeoEnum::GeoUndef) {// angle between two lines
            const Part::Geometry* geo1 = obj->getGeometry(constr->First);
            const Part::Geometry* geo2 = obj->getGeometry(constr->Second);

            if (!isLineSegment(*geo1) || !isLineSegment(*geo2)) {
                return;
            }
            const auto* lineSeg1 = static_cast<const Part::GeomLineSegment*>(geo1);
            const auto* lineSeg2 = static_cast<const Part::GeomLineSegment*>(geo2);

            Base::Vector2d l1[2], l2[2];
            l1[0] = Base::Vector2d(lineSeg1->getStartPoint().x, lineSeg1->getStartPoint().y);
            l1[1] = Base::Vector2d(lineSeg1->getEndPoint().x, lineSeg1->getEndPoint().y);
            l2[0] = Base::Vector2d(lineSeg2->getStartPoint().x, lineSeg2->getStartPoint().y);
            l2[1] = Base::Vector2d(lineSeg2->getEndPoint().x, lineSeg2->getEndPoint().y);

            // First we will check if the angle needs to be reversed to its supplementary
            bool flip1 = (constr->FirstPos == Sketcher::PointPos::end);
            bool flip2 = (constr->SecondPos == Sketcher::PointPos::end) != constr->isHalfTurn();
            Base::Vector2d p11 = flip1 ? l1[1] : l1[0];
            Base::Vector2d p12 = flip1 ? l1[0] : l1[1];
            Base::Vector2d p21 = flip2 ? l2[1] : l2[0];
            Base::Vector2d p22 = flip2 ? l2[0] : l2[1];

            // Get the intersection point in 2d of the two lines if possible
            Base::Line2d line1(p11, p12);
            Base::Line2d line2(p21, p22);
            Base::Vector2d intersection = Base::Vector2d(0., 0.);
            if (!line1.Intersect(line2, intersection)) {
                return;
            }

            Base::Vector2d dir1 = p12 - p11;
            Base::Vector2d dir2 = p22 - p21;

            Base::Vector2d ap3 = intersection + dir1 + dir2;

            auto isLeftOfLine = [](Base::Vector2d a, Base::Vector2d b, Base::Vector2d c) {
                return (b.x - a.x) * (c.y - a.y) - (b.y - a.y) * (c.x - a.x) > 0;
            };

            bool sign1 = isLeftOfLine(p11, p12, ap3);
            bool sign2 = isLeftOfLine(p21, p22, ap3);

            bool sign3 = isLeftOfLine(p11, p12, toPos);
            bool sign4 = isLeftOfLine(p21, p22, toPos);

            bool reverse = !(sign1 == sign3 && sign2 == sign4) && !(sign1 != sign3 && sign2 != sign4);

            if (reverse) {
                obj->reverseAngleConstraintToSupplementary(constr, constNum);

                ap3 = intersection + dir1 - dir2; //- dir2 instead of std::swap(dir1, dir2) and dir1 = -dir1
                sign1 = isLeftOfLine(p11, p12, ap3);
                sign2 = isLeftOfLine(p21, p22, ap3);
            }

            bool inverse = !(sign1 == sign3 && sign2 == sign4);
            if (inverse) {
                obj->inverseAngleConstraint(constr);
            }

            p0 = Base::Vector3d(intersection.x, intersection.y, 0.);
        }
        else {// angle-via-point
            Base::Vector3d p = getSolvedSketch().getPoint(constr->Third, constr->ThirdPos);
            p0 = Base::Vector3d(p.x, p.y, 0);
            Base::Vector3d dir1 = getSolvedSketch().calculateNormalAtPoint(constr->First, p.x, p.y);
            dir1.RotateZ(-std::numbers::pi / 2);// convert to vector of tangency by rotating
            Base::Vector3d dir2 = getSolvedSketch().calculateNormalAtPoint(constr->Second, p.x, p.y);
            dir2.RotateZ(-std::numbers::pi / 2);

            Base::Vector3d vec = Base::Vector3d(toPos.x, toPos.y, 0) - p0;
            factor = factor * Base::sgn<double>((dir1 + dir2) * vec);
        }
    }
    else if (constr->First != GeoEnum::GeoUndef) {// line/arc angle
        const Part::Geometry* geo = obj->getGeometry(constr->First);

        if (isLineSegment(*geo)) {
            const auto* lineSeg = static_cast<const Part::GeomLineSegment*>(geo);
            p0 = (lineSeg->getEndPoint() + lineSeg->getStartPoint()) / 2;
        }
        else if (isArcOfCircle(*geo)) {
            const auto* arc = static_cast<const Part::GeomArcOfCircle*>(geo);
            Base::Vector3d center = arc->getCenter();
            double startangle, endangle;
            arc->getRange(startangle, endangle, /*emulateCCW=*/true);
            double arcAngle = (startangle + endangle) / 2.;
            Base::Vector2d arcDirection(std::cos(arcAngle), std::sin(arcAngle));
            Base::Vector2d centerToToPos = toPos - Base::Vector2d(center.x, center.y);
            constr->LabelDistance = factor * centerToToPos * arcDirection;
            return;
        }
        else {
            return;
        }
    }
    else {
        return;
    }

    Base::Vector3d vec = Base::Vector3d(toPos.x, toPos.y, 0) - p0;
    constr->LabelDistance = factor * vec.Length();
}

bool ViewProviderSketch::isSelectable() const
{
    if (isEditing())
        return false;
    else
        return PartGui::ViewProvider2DObject::isSelectable();
}

Base::BoundBox3d ViewProviderSketch::_getBoundingBox(
    const char* subname,
    const Base::Matrix4D* mat,
    bool transform,
    const Gui::View3DInventorViewer* viewer,
    int depth) const
{
    // If not in edit mode, delegate to parent class.
    if (!isInEditMode()) {
        return PartGui::ViewProvider2DObject::_getBoundingBox(subname, mat, transform, viewer, depth);
    }

    // Prepare the transformation matrix
    Base::Matrix4D m;
    if (mat) {
        m = *mat;
    }

    // In Edit Mode, apply EditPlacement if transformation is requested
    if (transform) {
        m = m * getEditingPlacement().toMatrix();
    }

    Base::BoundBox3d bbox;
    std::string name(subname ? subname : "");

    // Handle hierarchy or TNP naming (remove prefixes like Body.Sketch.)
    auto lastDot = name.find_last_of('.');
    if (lastDot != std::string::npos) {
        name = name.substr(lastDot + 1);
    }

    Sketcher::SketchObject* obj = getSketchObject();

    // Helper to merge the bounding box of a specific geometry ID
    auto addGeometryBBox = [&](int geoId) {
        if (auto* geo = obj->getGeometry(geoId)) {
            bbox.Add(geo->getBoundBox());
        }
    };

    // Case 1: Whole Sketch (empty) or Axes
    if (name.empty() || name == "H_Axis" || name == "V_Axis") {
        // Add Internal Geometry
        for (int i = 0; i <= obj->getHighestCurveIndex(); ++i) {
            addGeometryBBox(i);
        }
        // Add External Geometry
        for (int i = 0; i < obj->getExternalGeometryCount(); ++i) {
            addGeometryBBox(Sketcher::GeoEnum::RefExt - i);
        }
        // Add Root Point
        bbox.Add(Base::Vector3d(0.0, 0.0, 0.0));
    }
    // Case 2: Specific sub-element selected
    else {
        // Check for "Edge" or "edge"
        if (name.size() > 4 && (name.compare(0, 4, "Edge") == 0 || name.compare(0, 4, "edge") == 0)) {
            int geoId = std::atoi(name.substr(4).c_str()) - 1;
            addGeometryBBox(geoId);
        }
        // Check for "ExternalEdge" or "externaledge"
        else if (name.size() > 12 && (name.compare(0, 12, "ExternalEdge") == 0 || name.compare(0, 12, "externaledge") == 0)) {
            int idx = std::atoi(name.substr(12).c_str()) - 1;
            int geoId = Sketcher::GeoEnum::RefExt - idx;
            addGeometryBBox(geoId);
        }
        // Check for "Vertex" or "vertex"
        else if (name.size() > 6 && (name.compare(0, 6, "Vertex") == 0 || name.compare(0, 6, "vertex") == 0)) {
            int vtId = std::atoi(name.substr(6).c_str()) - 1;
            int geoId = Sketcher::GeoEnum::GeoUndef;
            Sketcher::PointPos posId = Sketcher::PointPos::none;

            obj->getGeoVertexIndex(vtId, geoId, posId);
            if (geoId != Sketcher::GeoEnum::GeoUndef) {
                Base::Vector3d pt = obj->getPoint(geoId, posId);
                bbox.Add(pt);
            }
        }
        else if (name == "RootPoint" || name == "rootpoint") {
            bbox.Add(Base::Vector3d(0.0, 0.0, 0.0));
        }
    }

    // Apply the accumulated transformation
    if (bbox.IsValid()) {
        bbox = bbox.Transformed(m);
    }

    return bbox;
}

void ViewProviderSketch::onSelectionChanged(const Gui::SelectionChanges& msg)
{
    // are we in edit?
    if (isInEditMode()) {
        // ignore external object
        if (!msg.Object.getObjectName().empty()
            && msg.Object.getDocument() != getObject()->getDocument())
            return;

        bool handled = false;
        if (Mode == STATUS_SKETCH_UseHandler) {
            handled = sketchHandler->onSelectionChanged(msg);
        }
        if (handled) {
            return;
        }

        // FreeCAD-CH (ops#634): a model edge or vertex picked in plain edit mode. The press found
        // no sketch element and readied a rubber band, whose release would clear the selection
        // just made: the click is the model pick's, and its release is taken without a clear.
        // So is a click that removes a selected model pick (the 3D view takes its release too)
        if ((msg.Type == Gui::SelectionChanges::AddSelection
             || msg.Type == Gui::SelectionChanges::RmvSelection)
            && Mode == STATUS_SKETCH_StartRubberBand && msg.Object.getSubObject() != getObject()) {
            modelPickedInClick = true;
            // FreeCAD-CH (selection parity P3): idle at once. The release goes to the 3D view's
            // selection, so the press state stayed until the mouse moved, and every constraint
            // command (active only while idle) did nothing when run right after the pick (a key)
            setSketchMode(STATUS_NONE);
        }

        // FreeCAD-CH (selection parity SQ11): the selected regions' shading
        if (msg.Type == Gui::SelectionChanges::AddSelection
            || msg.Type == Gui::SelectionChanges::RmvSelection
            || msg.Type == Gui::SelectionChanges::SetSelection
            || msg.Type == Gui::SelectionChanges::ClrSelection) {
            updateSelectedRegions();
        }

        std::string temp;
        if (msg.Type == Gui::SelectionChanges::ClrSelection) {
            // if something selected in this object?
            if (!selection.SelPointSet.empty() || !selection.SelCurvSet.empty()
                || !selection.SelConstraintSet.empty()) {
                // clear our selection and update the color of the viewed edges and points
                clearSelectPoints();
                selection.SelCurvSet.clear();
                selection.SelConstraintSet.clear();
                if (!showConstraintsPreference()) {  // FreeCAD-CH (ops#640 polish P1)
                    editCoinManager->updateVirtualSpace();
                }
                editCoinManager->drawConstraintIcons();
                updateColor();
            }
        }
        else if (msg.Type == Gui::SelectionChanges::AddSelection) {
            // is it this object??
            if (strcmp(msg.pDocName, getSketchObject()->getDocument()->getName()) == 0
                && strcmp(msg.pObjectName, getSketchObject()->getNameInDocument()) == 0) {
                if (msg.pSubName) {
                    std::string shapetype(msg.pSubName);
                    if (shapetype.size() > 4 && shapetype.substr(0, 4) == "Edge") {
                        int GeoId = std::atoi(&shapetype[4]) - 1;
                        selection.SelCurvSet.insert(GeoId);

                        // Check if this is in a group.
                        // If so we cancel this addition and select the group instead
                        int handleId = getSketchObject()->getGroupHandleIfInGroup(GeoId);
                        if (handleId != GeoId) {
                            // Remove the selected edge
                            Gui::Selection().rmvSelection(msg.pDocName, msg.pObjectName, msg.pSubName);
                            std::string sub = "Edge" + std::to_string(handleId + 1);
                            Gui::Selection().addSelection(msg.pDocName, msg.pObjectName, sub.c_str());
                        }
                    }
                    else if (shapetype.size() > 12 && shapetype.substr(0, 12) == "ExternalEdge") {
                        int GeoId = std::atoi(&shapetype[12]) - 1;
                        GeoId = -GeoId - 3;
                        selection.SelCurvSet.insert(GeoId);
                    }
                    else if (shapetype.size() > 6 && shapetype.substr(0, 6) == "Vertex") {
                        int VtId = std::atoi(&shapetype[6]) - 1;
                        addSelectPoint(VtId);
                    }
                    else if (shapetype == "RootPoint") {
                        addSelectPoint(Selection::RootPoint);
                    }
                    else if (shapetype == "H_Axis") {
                        selection.SelCurvSet.insert(Selection::HorizontalAxis);
                    }
                    else if (shapetype == "V_Axis") {
                        selection.SelCurvSet.insert(Selection::VerticalAxis);
                    }
                    else if (shapetype.size() > 10 && shapetype.substr(0, 10) == "Constraint") {
                        int ConstrId =
                            Sketcher::PropertyConstraintList::getIndexFromConstraintName(shapetype);
                        selection.SelConstraintSet.insert(ConstrId);
                        if (!selection.selectionBuffering) {
                            if (!showConstraintsPreference()) {  // FreeCAD-CH (ops#640 P1)
                                editCoinManager->updateVirtualSpace();
                            }
                            editCoinManager->drawConstraintIcons();
                        }
                    }
                    updateColor();
                }
            }
        }
        else if (msg.Type == Gui::SelectionChanges::RmvSelection) {
            // Are there any objects selected
            if (!selection.SelPointSet.empty() || !selection.SelCurvSet.empty()
                || !selection.SelConstraintSet.empty()) {
                // is it this object??
                if (strcmp(msg.pDocName, getSketchObject()->getDocument()->getName()) == 0
                    && strcmp(msg.pObjectName, getSketchObject()->getNameInDocument()) == 0) {
                    if (msg.pSubName) {
                        std::string shapetype(msg.pSubName);
                        if (shapetype.size() > 4 && shapetype.substr(0, 4) == "Edge") {
                            int GeoId = std::atoi(&shapetype[4]) - 1;
                            selection.SelCurvSet.erase(GeoId);
                        }
                        else if (shapetype.size() > 12
                                 && shapetype.substr(0, 12) == "ExternalEdge") {
                            int GeoId = std::atoi(&shapetype[12]) - 1;
                            GeoId = -GeoId - 3;
                            selection.SelCurvSet.erase(GeoId);
                        }
                        else if (shapetype.size() > 6 && shapetype.substr(0, 6) == "Vertex") {
                            int VtId = std::atoi(&shapetype[6]) - 1;
                            removeSelectPoint(VtId);
                        }
                        else if (shapetype == "RootPoint") {
                            removeSelectPoint(Sketcher::GeoEnum::RtPnt);
                        }
                        else if (shapetype == "H_Axis") {
                            selection.SelCurvSet.erase(Sketcher::GeoEnum::HAxis);
                        }
                        else if (shapetype == "V_Axis") {
                            selection.SelCurvSet.erase(Sketcher::GeoEnum::VAxis);
                        }
                        else if (shapetype.size() > 10 && shapetype.substr(0, 10) == "Constraint") {
                            int ConstrId =
                                Sketcher::PropertyConstraintList::getIndexFromConstraintName(
                                    shapetype);
                            selection.SelConstraintSet.erase(ConstrId);
                            if (!showConstraintsPreference()) {  // FreeCAD-CH (ops#640 P1)
                                editCoinManager->updateVirtualSpace();
                            }
                            editCoinManager->drawConstraintIcons();
                        }
                        updateColor();
                    }
                }
            }
        }
        else if (msg.Type == Gui::SelectionChanges::SetSelection) {
            // remove all items
            // selectionView->clear();
            // std::vector<SelectionSingleton::SelObj> objs =
            // Gui::Selection().getSelection(Reason.pDocName); for
            // (std::vector<SelectionSingleton::SelObj>::iterator it = objs.begin(); it !=
            // objs.end(); ++it) {
            //    // build name
            //    temp = it->DocName;
            //    temp += ".";
            //    temp += it->FeatName;
            //    if (it->SubName && it->SubName[0] != '\0') {
            //        temp += ".";
            //        temp += it->SubName;
            //    }
            //    new QListWidgetItem(QString::fromLatin1(temp.c_str()), selectionView);
            //}
        }
        else if (msg.Type == Gui::SelectionChanges::SetPreselect) {
            if (strcmp(msg.pDocName, getSketchObject()->getDocument()->getName()) == 0
                && strcmp(msg.pObjectName, getSketchObject()->getNameInDocument()) == 0) {
                if (msg.pSubName) {
                    std::string shapetype(msg.pSubName);
                    if (shapetype.size() > 4 && shapetype.substr(0, 4) == "Edge") {
                        int GeoId = std::atoi(&shapetype[4]) - 1;
                        resetPreselectPoint();
                        preselection.PreselectCurve = GeoId;
                    }
                    else if (shapetype.size() > 12 && shapetype.substr(0, 12) == "ExternalEdge") {
                        int GeoId = std::atoi(&shapetype[12]) - 1;
                        GeoId = -GeoId - 3;
                        resetPreselectPoint();
                        preselection.PreselectCurve = GeoId;
                    }
                    else if (shapetype.size() > 6 && shapetype.substr(0, 6) == "Vertex") {
                        int PtIndex = std::atoi(&shapetype[6]) - 1;
                        setPreselectPoint(PtIndex);
                    }
                }
            }
        }
        else if (msg.Type == Gui::SelectionChanges::RmvPreselect) {
            // FreeCAD-CH (ops#634): with the 3D view's selection on in plain edit mode, its
            // preselection of what lies under the cursor (a refused face too) first removes the
            // sketch's own (SelectionSingleton::setPreselect). Between a press on a sketch element
            // and its release or the move that starts its drag, that preselection is what the
            // click selects or the drag moves: it stays
            if (Mode != STATUS_SELECT_Point && Mode != STATUS_SELECT_Edge
                && Mode != STATUS_SELECT_Constraint && Mode != STATUS_SELECT_Cross
                && Mode != STATUS_SELECT_Wire) {
                resetPreselectPoint();
                // FreeCAD-CH (ops#640 polish P1b): this removal comes before the move's own
                // detection, which then finds no preselection to change and skips the glyph
                // hover: the hovered curve's glyphs would stay. Start their timer here (with
                // nothing preselected it never asks for a redraw)
                updateGlyphHover();
                // FreeCAD-CH (ops#640 polish P7): the 3D view's pick that ends the region's
                // preselection (the pointer left the region) takes the move: the hover ends here
                if (hoveredRegion > 0 && !updatingRegionPreselection) {
                    hoveredRegion = 0;
                    hoveredRegionCurves.clear();
                    updateColor();
                }
            }
        }
    }
}

bool ViewProviderSketch::detectAndShowPreselection(
    const EditModeCoinManager::PreselectionResult& result
)
{
    assert(isInEditMode());

    // Event filter to intercept the delayed tooltip event from Qt
    class ToolTipFilter : public QObject {
    public:
        bool eventFilter(QObject *obj, QEvent *event) override {
            if (event->type() == QEvent::ToolTip) {
                // When Qt's idle timer fires, this event is sent.
                // We intercept it to show the tooltip.
                QHelpEvent *helpEvent = static_cast<QHelpEvent *>(event);
                QWidget *widget = qobject_cast<QWidget *>(obj);
                if (widget && !widget->toolTip().isEmpty()) {
                    QToolTip::showText(helpEvent->globalPos(), widget->toolTip(), widget);
                    return true; // Mark as handled so default processing doesn't hide it
                }
            }
            return QObject::eventFilter(obj, event);
        }
    };
    static ToolTipFilter filter;

    auto updateToolTip = [this](const QString& text = QString()) {
        auto* view = qobject_cast<Gui::View3DInventor*>(this->getActiveView());
        QWidget* widget = view ? view->getViewer()->getGLWidget() : nullptr;

        if (!widget) return;

        if (text.isEmpty()) {
            // Hide tooltip and cleanup
            QToolTip::hideText();
            widget->removeEventFilter(&filter);
            widget->setToolTip(QString());
        } else {
            // 1. Set the tooltip text on the widget.
            // This arm's Qt's internal timer to fire QEvent::ToolTip after the standard delay.
            widget->setToolTip(text);

            // 2. Install the filter to catch that event.
            // We remove it first to ensure we don't install it multiple times.
            widget->removeEventFilter(&filter);
            widget->installEventFilter(&filter);
        }
    };

    if (result.hasWinner()) {
        if (result.Kind == EditModeCoinManager::PreselectionResult::HitKind::Point
            && result.PointIndex != preselection.PreselectPoint) {// if a new point is hit
            const auto& pickedPoint = result.pickedPoint();
            std::stringstream ss;
            ss << "Vertex" << result.PointIndex + 1;
            bool accepted =
                setPreselect(
                    ss.str(),
                    pickedPoint.x,
                    pickedPoint.y,
                    pickedPoint.z)
                != 0;
            preselection.blockedPreselection = !accepted;
            if (accepted) {
                setPreselectPoint(result.PointIndex);
                updateToolTip(); // Clear tooltip on point selection

                return true;
            }
        }
        else if (result.Kind == EditModeCoinManager::PreselectionResult::HitKind::Edge
                 && result.GeoIndex != preselection.PreselectCurve) {// if a new curve is hit

            // If the picked edge is part of a text/group, treat the handle as the preselected item
            int geoIndex = result.GeoIndex;
            int handleId = getSketchObject()->getGroupHandleIfInGroup(geoIndex);
            if (handleId != geoIndex) {
                if (handleId == preselection.PreselectCurve) {
                    if (result.hasPickedPoint()) {
                        const auto& pickedPoint = result.pickedPoint();
                        Gui::Selection().setPreselectCoord(
                            pickedPoint.x, pickedPoint.y, pickedPoint.z);
                    }
                    return false;
                }
                geoIndex = handleId;
            }

            std::stringstream ss;
            if (geoIndex >= 0)
                ss << "Edge" << geoIndex + 1;
            else// external geometry
                ss << "ExternalEdge"
                   << -geoIndex + Sketcher::GeoEnum::RefExt
                        + 1;// convert index start from -3 to 1
            const auto& pickedPoint = result.pickedPoint();
            bool accepted =
                setPreselect(
                    ss.str(),
                    pickedPoint.x,
                    pickedPoint.y,
                    pickedPoint.z)
                != 0;
            preselection.blockedPreselection = !accepted;
            if (accepted) {
                resetPreselectPoint();
                preselection.PreselectCurve = geoIndex;
                updateToolTip(); // Clear tooltip on curve selection

                return true;
            }
        }
        else if (result.Kind == EditModeCoinManager::PreselectionResult::HitKind::Axis
                 && static_cast<int>(result.Cross)
                     != static_cast<int>(preselection.PreselectCross)) {// if a cross line is hit
            const auto& pickedPoint = result.pickedPoint();
            std::stringstream ss;
            switch (result.Cross) {
                case EditModeCoinManager::PreselectionResult::Axes::RootPoint:
                    ss << "RootPoint";
                    break;
                case EditModeCoinManager::PreselectionResult::Axes::HorizontalAxis:
                    ss << "H_Axis";
                    break;
                case EditModeCoinManager::PreselectionResult::Axes::VerticalAxis:
                    ss << "V_Axis";
                    break;
                case EditModeCoinManager::PreselectionResult::Axes::None:
                    break;// silent warning - be explicit
            }
            bool accepted =
                setPreselect(
                    ss.str(),
                    pickedPoint.x,
                    pickedPoint.y,
                    pickedPoint.z)
                != 0;
            preselection.blockedPreselection = !accepted;
            if (accepted) {
                if (result.Cross == EditModeCoinManager::PreselectionResult::Axes::RootPoint)
                    setPreselectRootPoint();
                else
                    resetPreselectPoint();
                preselection.PreselectCross =
                    static_cast<Preselection::Axes>(static_cast<int>(result.Cross));
                updateToolTip(); // Clear tooltip on axis selection

                return true;
            }
        }
        else if (result.Kind == EditModeCoinManager::PreselectionResult::HitKind::Constraint
                 && result.ConstrIndices
                     != preselection.PreselectConstraintSet) {// if a constraint is hit
            const auto& pickedPoint = result.pickedPoint();
            bool accepted = true;
            for (std::set<int>::iterator it = result.ConstrIndices.begin();
                 it != result.ConstrIndices.end();
                 ++it) {
                std::stringstream ss;
                ss << Sketcher::PropertyConstraintList::getConstraintName(*it);

                accepted &=
                    setPreselect(
                        ss.str(),
                        pickedPoint.x,
                        pickedPoint.y,
                        pickedPoint.z)
                    != 0;

                preselection.blockedPreselection = !accepted;
            }
            if (accepted) {
                resetPreselectPoint();
                preselection.PreselectConstraintSet = result.ConstrIndices;

                // Build tooltip text for expressions
                QString tooltipText;
                for (int id : result.ConstrIndices) {
                    if (constraintHasExpression(id)) {
                        // FreeCAD-CH (ops#152): variables as #Name, with where each lives
                        auto sketch = getSketchObject();
                        auto expr = sketch->getExpression(sketch->Constraints.createPath(id)).expression;
                        if (expr) {
                            tooltipText = QString::fromUtf8("\U0001D453\U0001D465 = ")
                                + Gui::expressionToolTipText(expr.get());
                            break;
                        }
                    }
                }
                updateToolTip(tooltipText);

                return true;// Preselection changed
            }
        }
        if (result.hasPickedPoint()) {
            const auto& pickedPoint = result.pickedPoint();
            Gui::Selection().setPreselectCoord(
                pickedPoint.x, pickedPoint.y, pickedPoint.z);
        }
    }
    else if (preselection.isPreselectCurveValid() || preselection.isPreselectPointValid()
             || !preselection.PreselectConstraintSet.empty() || preselection.isCrossPreselected()
             || preselection.blockedPreselection) {
        resetPreselectPoint();
        preselection.blockedPreselection = false;
        updateToolTip(); // Clear tooltip when no point picked
        // when no point is preselected, the cursor will stay as Qt::ForbiddenCursor
        // because the code hasn't entered SelectionSingleton::setPreselect
        // so the cursor has to be restored to normal
        const Gui::Document* doc = Gui::Application::Instance->activeDocument();
        if (!doc)
        {
          return false;
        }
        Gui::MDIView* mdi = doc->getActiveView();
        if (!mdi)
        {
          return false;
        }
        mdi->restoreOverrideCursor();
        return true;
    }

    return false;
}

void ViewProviderSketch::centerSelection()
{
    Gui::MDIView* mdi = this->getActiveView();
    Gui::View3DInventor* view = qobject_cast<Gui::View3DInventor*>(mdi);
    if (!view || !isInEditMode())
        return;

    SoGroup* group = editCoinManager->getSelectedConstraints();

    Gui::View3DInventorViewer* viewer = view->getViewer();
    SoGetBoundingBoxAction action(viewer->getSoRenderManager()->getViewportRegion());
    action.apply(group);
    group->unref();

    SbBox3f box = action.getBoundingBox();
    if (!box.isEmpty()) {
        SoCamera* camera = viewer->getSoRenderManager()->getCamera();
        SbVec3f direction;
        camera->orientation.getValue().multVec(SbVec3f(0, 0, 1), direction);
        SbVec3f box_cnt = box.getCenter();
        SbVec3f cam_pos = box_cnt + camera->focalDistance.getValue() * direction;
        camera->position.setValue(cam_pos);
    }
}

void ViewProviderSketch::doBoxSelection(const SbVec2s& startPos, const SbVec2s& endPos,
                                        const Gui::View3DInventorViewer* viewer)
{
    std::vector<SbVec2s> corners0;
    corners0.push_back(startPos);
    corners0.push_back(endPos);
    std::vector<SbVec2f> corners = viewer->getGLPolygon(corners0);

    // all calculations with polygon and proj are in dimensionless [0 1] screen coordinates
    Base::Polygon2d polygon;
    polygon.Add(Base::Vector2d(corners[0].getValue()[0], corners[0].getValue()[1]));
    polygon.Add(Base::Vector2d(corners[0].getValue()[0], corners[1].getValue()[1]));
    polygon.Add(Base::Vector2d(corners[1].getValue()[0], corners[1].getValue()[1]));
    polygon.Add(Base::Vector2d(corners[1].getValue()[0], corners[0].getValue()[1]));

    Gui::ViewVolumeProjection proj(viewer->getSoRenderManager()->getCamera()->getViewVolume());

    Sketcher::SketchObject* sketchObject = getSketchObject();

    Base::Placement Plm = getEditingPlacement();

    int intGeoCount = sketchObject->getHighestCurveIndex() + 1;
    int extGeoCount = sketchObject->getExternalGeometryCount();

    const std::vector<Part::Geometry*> geomlist =
        sketchObject->getCompleteGeometry();// without memory allocation
    assert(int(geomlist.size()) == extGeoCount + intGeoCount);
    assert(int(geomlist.size()) >= 2);

    auto inBBCoords = [&Plm, &proj](const Base::Vector3d & point) {
        Base::Vector3d pnt;
        Plm.multVec(point, pnt);
        return proj(pnt);
    };

    int VertexId = -1; // the loop below should be in sync with the main loop in
                       // ViewProviderSketch::draw so that the vertex indices are calculated
                       // correctly
    int GeoId = 0;

    bool touchMode = false;
    // check if selection goes from the right to the left side (for touch-selection where even
    // partially boxed objects get selected)
    if (corners[0].getValue()[0] > corners[1].getValue()[0])
        touchMode = true;

    std::vector<std::string> batchSelection;
    batchSelection.reserve(geomlist.size());

    auto addConvertedName = [this, sketchObject, &batchSelection](const std::string& suffix) {
        std::string finalName = editSubName + sketchObject->convertSubName(suffix);
        batchSelection.push_back(finalName);
    };

    auto selectVertex = [&addConvertedName](int vertexid) {
        std::stringstream ss;
        ss << "Vertex" << vertexid;
        addConvertedName(ss.str());
    };

    auto selectEdge = [&addConvertedName](int edgeid) {
        std::stringstream ss;
        if (edgeid >= 0) {
            ss << "Edge" << edgeid;
        }
        else {
            ss << "ExternalEdge" << -edgeid - 1;
        }
        addConvertedName(ss.str());
    };

    auto selectVertexIfInsideBox = [&polygon, &VertexId, &selectVertex](const Base::Vector3d & point) {
        if (polygon.Contains(Base::Vector2d(point.x, point.y))) {
            selectVertex( VertexId + 1);
            return true; // inside
        }

        return false; // outside
    };

    auto selectEdgeIfInsideBox = [&touchMode, &polygon, &GeoId, &inBBCoords, &selectEdge,
                                  numSegments = viewProviderParameters.stdCountSegments](auto geo){

        if constexpr (std::is_same<decltype(geo), Part::GeomBSplineCurve>::value) {
            numSegments *= geo->countKnots();  // one less segments than knots
        }

        double segment = (geo->getLastParameter() - geo->getFirstParameter()) / numSegments;

        bool bpolyInside = true;

        for (int i = 0; i < numSegments; i++) {
            Base::Vector3d pnt = geo->value(geo->getFirstParameter() + i * segment);
            pnt = inBBCoords(pnt);
            if (!polygon.Contains(Base::Vector2d(pnt.x, pnt.y))) {
                    bpolyInside = false;
                    if (!touchMode) {
                        break;
                    }
                }
                else if (touchMode) {
                    bpolyInside = true;
                    break;
            }
        }

        if (bpolyInside) {
            selectEdge(GeoId+1);
        }
    };

    selection.selectionBuffering = true;

    for (std::vector<Part::Geometry*>::const_iterator it = geomlist.begin();
         it != geomlist.end() - 2;
         ++it, ++GeoId) {

        if (GeoId >= intGeoCount)
            GeoId = -extGeoCount;

        if ((*it)->is<Part::GeomPoint>()) {
            // ----- Check if single point lies inside box selection -----/
            const Part::GeomPoint* point = static_cast<const Part::GeomPoint*>(*it);
            Base::Vector3d pnt0 = inBBCoords(point->getPoint());
            VertexId++;

            selectVertexIfInsideBox(pnt0);
        }
        else if ((*it)->is<Part::GeomLineSegment>()) {
            // ----- Check if line segment lies inside box selection -----/
            const Part::GeomLineSegment* lineSeg = static_cast<const Part::GeomLineSegment*>(*it);
            Base::Vector3d pnt1 = inBBCoords(lineSeg->getStartPoint());
            Base::Vector3d pnt2 = inBBCoords(lineSeg->getEndPoint());

            VertexId++;
            bool pnt1Inside = selectVertexIfInsideBox(pnt1);

            VertexId++;
            bool pnt2Inside = selectVertexIfInsideBox(pnt2);
            polygon.Contains(Base::Vector2d(pnt1.x, pnt1.y));
            polygon.Contains(Base::Vector2d(pnt2.x, pnt2.y));


            if ((pnt1Inside && pnt2Inside) && !touchMode) {
                selectEdge(GeoId+1);
            }
            // check if line intersects with polygon
            else if (touchMode) {
                Base::Polygon2d lineAsPolygon;
                lineAsPolygon.Add(Base::Vector2d(pnt1.x, pnt1.y));
                lineAsPolygon.Add(Base::Vector2d(pnt2.x, pnt2.y));
                std::list<Base::Polygon2d> resultList;
                polygon.Intersect(lineAsPolygon, resultList);
                if (!resultList.empty()) {
                    selectEdge(GeoId+1);
                }
            }
        }
        else if ((*it)->isDerivedFrom<Part::GeomConic>()) {
            // ----- Check if circle lies inside box selection -----/
            /// TODO: Make it impossible to miss the conic if it's big and the selection pretty
            /// thin.
            const Part::GeomConic* circle = static_cast<const Part::GeomConic*>(*it);
            Base::Vector3d pnt0 = inBBCoords(circle->getCenter());
            VertexId++;

            bool pnt0Inside = selectVertexIfInsideBox(pnt0);

            if (pnt0Inside || touchMode) {
                selectEdgeIfInsideBox(circle);
            }
        }
        else if ((*it)->isDerivedFrom<Part::GeomArcOfConic>()) {
            // Check if arc lies inside box selection
            const Part::GeomArcOfConic* aoc = static_cast<const Part::GeomArcOfConic*>(*it);

            Base::Vector3d pnt0 = inBBCoords(aoc->getStartPoint(/*emulateCCW=*/true));
            VertexId++;
            bool pnt0Inside = selectVertexIfInsideBox(pnt0);

            Base::Vector3d pnt1 = inBBCoords(aoc->getEndPoint(/*emulateCCW=*/true));
            VertexId++;
            bool pnt1Inside = selectVertexIfInsideBox(pnt1);

            Base::Vector3d pnt2 = inBBCoords(aoc->getCenter());
            VertexId++;
            selectVertexIfInsideBox(pnt2);

            if ((pnt0Inside && pnt1Inside) || touchMode) {
                selectEdgeIfInsideBox(aoc);
            }
        }
        else if ((*it)->is<Part::GeomBSplineCurve>()) {
            const Part::GeomBSplineCurve* spline = static_cast<const Part::GeomBSplineCurve*>(*it);

            Base::Vector3d pnt1 = inBBCoords(spline->getStartPoint());
            VertexId++;
            bool pnt1Inside = selectVertexIfInsideBox(pnt1);

            Base::Vector3d pnt2 = inBBCoords(spline->getEndPoint());
            VertexId++;
            bool pnt2Inside = selectVertexIfInsideBox(pnt2);

            if ((pnt1Inside && pnt2Inside) || touchMode) {
                selectEdgeIfInsideBox(spline);
            }
        }
        else {
            Base::Console().developerError("ViewProviderSketch::doBoxSelection",
                                           "Geometry type is unsupported. Selection may be unsynchronised and fail.");
        }
    }

    Base::Vector3d pnt0 = proj(Plm.getPosition());
    if (polygon.Contains(Base::Vector2d(pnt0.x, pnt0.y))) {
        addConvertedName("RootPoint");
    }

    if (!batchSelection.empty()) {
        Gui::Selection().addSelections(
            editDocName.c_str(),
            editObjName.c_str(),
            batchSelection
        );
    }

    selection.selectionBuffering = false;
    if (!showConstraintsPreference()) {  // FreeCAD-CH (ops#640 polish P1): follows the selection
        editCoinManager->updateVirtualSpace();
    }
    editCoinManager->drawConstraintIcons();
    updateColor();
}

bool ViewProviderSketch::isConstructionMode() const
{
    return geometryCreationMode == GeometryCreationMode::Construction;
}

void ViewProviderSketch::setGeometryCreationMode(GeometryCreationMode newMode)
{
    if (geometryCreationMode == newMode) {
        return;
    }

    geometryCreationMode = newMode;

    if (!editCoinManager) {
        return;
    }

    editCoinManager->updateEditCurveAppearance(newMode);

    Gui::MDIView* mdi = getActiveView();
    if (mdi && mdi->isDerivedFrom<Gui::View3DInventor>()) {
        static_cast<Gui::View3DInventor*>(mdi)->getViewer()->redraw();
    }
}

GeometryCreationMode ViewProviderSketch::getGeometryCreationMode() const
{
    return geometryCreationMode;
}

void ViewProviderSketch::updateColor()
{
    assert(isInEditMode());

    if (!selection.selectionBuffering) {
        editCoinManager->updateColor();
    }
}

bool ViewProviderSketch::selectAll()
{
    // logic of this func has been stolen partly from doBoxSelection()
    if (!isInEditMode()) {
        return false;
    }

    // Check if the focus is on the constraints or element list widget.
    QWidget* focusedWidget = QApplication::focusWidget();
    auto* focusedList = qobject_cast<QListWidget*>(focusedWidget);
    bool focusOnConstraintWidget = false;
    bool focusOnElementWidget = false;
    if (focusedList) {
        if (focusedWidget->objectName().toStdString() == "listWidgetConstraints") {
            focusOnConstraintWidget = true;
        }
        else if (focusedWidget->objectName().toStdString() == "listWidgetElements") {
            focusOnElementWidget = true;
        }
        else {
            focusedList = nullptr;
        }
    }

    std::vector<int> ids;
    if (focusedList) {
        for (int i = 0; i < focusedList->count(); ++i) {
            QListWidgetItem* item = focusedList->item(i);
            if (item && !item->isHidden()) {
                ids.push_back(item->data(Qt::UserRole).toInt());
            }
        }
    }

    bool noWidgetSelected = !focusOnConstraintWidget && !focusOnElementWidget;

    Sketcher::SketchObject* sketchObject = getSketchObject();
    if (!sketchObject) {
        return false;
    }

    Gui::Selection().clearSelection();

    std::vector<std::string> batchSelection;
    // Heuristic reservation: Geometry count * 3 (start/end/edge) + Constraint count
    batchSelection.reserve(
        sketchObject->Geometry.getValues().size() * 3 + sketchObject->Constraints.getSize()
    );

    auto addConvertedName = [this, sketchObject, &batchSelection](const std::string& suffix) {
        std::string finalName = editSubName + sketchObject->convertSubName(suffix);
        batchSelection.push_back(finalName);
    };

    selection.selectionBuffering = true;
    if (focusOnElementWidget || noWidgetSelected) {
        int intGeoCount = sketchObject->getHighestCurveIndex() + 1;
        int extGeoCount = sketchObject->getExternalGeometryCount();

        const std::vector<Part::Geometry*> geomlist = sketchObject->getCompleteGeometry();

        int GeoId = 0;

        auto selectVertex = [this, &addConvertedName](int geoId, Sketcher::PointPos pos) {
            int vertexId = this->getSketchObject()->getVertexIndexGeoPos(geoId, pos);
            addConvertedName(fmt::format("Vertex{}", vertexId + 1));
        };

        auto selectEdge = [&addConvertedName](int GeoId) {
            if (GeoId >= 0) {
                addConvertedName(fmt::format("Edge{}", GeoId + 1));
            }
            else {
                addConvertedName(fmt::format("ExternalEdge{}", GeoEnum::RefExt - GeoId + 1));
            }
        };

        bool hasUnselectedGeometry = false;

        for (std::vector<Part::Geometry*>::const_iterator it = geomlist.begin();
             it != geomlist.end() - 2; // -2 to exclude H_Axis and V_Axis
             ++it, ++GeoId) {

            if (GeoId >= intGeoCount) {
                GeoId = -extGeoCount;
            }

            if (focusedList && std::ranges::find(ids, GeoId) == ids.end()) {
                continue;
            }

            if ((*it)->is<Part::GeomPoint>()) {
                selectVertex(GeoId, Sketcher::PointPos::start);
            }
            else if ((*it)->is<Part::GeomLineSegment>() || (*it)->is<Part::GeomBSplineCurve>()) {
                selectVertex(GeoId, Sketcher::PointPos::start);
                selectVertex(GeoId, Sketcher::PointPos::end);
                selectEdge(GeoId);
            }
            else if ((*it)->isDerivedFrom<Part::GeomConic>()) {
                selectVertex(GeoId, Sketcher::PointPos::mid);
                selectEdge(GeoId);
            }
            else if ((*it)->isDerivedFrom<Part::GeomArcOfConic>()) {
                selectVertex(GeoId, Sketcher::PointPos::start);
                selectVertex(GeoId, Sketcher::PointPos::end);
                selectVertex(GeoId, Sketcher::PointPos::mid);
                selectEdge(GeoId);
            }
            else {
                hasUnselectedGeometry = true;
            }
        }

        if (!focusOnElementWidget) {
            addConvertedName("RootPoint");
        }

        if (hasUnselectedGeometry) {
            Base::Console().error("Select All: Not all geometry was selected");
        }
    }

    if (focusOnConstraintWidget || noWidgetSelected) {
        const std::vector<Sketcher::Constraint*>& constraints = sketchObject->Constraints.getValues();
        for (size_t i = 0; i < constraints.size(); ++i) {
            if (focusedList && std::ranges::find(ids, i) == ids.end()) {
                continue;
            }
            addConvertedName(fmt::format("Constraint{}", i + 1));
        }
    }

    if (!batchSelection.empty()) {
        Gui::Selection().addSelections(
            editDocName.c_str(),
            editObjName.c_str(),
            batchSelection
        );
    }

    selection.selectionBuffering = false;
    if (!showConstraintsPreference()) {  // FreeCAD-CH (ops#640 polish P1): follows the selection
        editCoinManager->updateVirtualSpace();
    }
    editCoinManager->drawConstraintIcons();
    updateColor();

    return true;
}

bool ViewProviderSketch::doubleClicked()
{
    Gui::Application::Instance->activeDocument()->setEdit(this);
    return true;
}

float ViewProviderSketch::getScaleFactor() const
{
    assert(isInEditMode());
    Gui::MDIView* mdi =
        Gui::Application::Instance->editViewOfNode(editCoinManager->getRootEditNode());
    if (mdi && mdi->isDerivedFrom<Gui::View3DInventor>()) {
        Gui::View3DInventorViewer* viewer = static_cast<Gui::View3DInventor*>(mdi)->getViewer();
        SoCamera* camera = viewer->getSoRenderManager()->getCamera();
        float scale = camera->getViewVolume(camera->aspectRatio.getValue())
                          .getWorldToScreenScale(SbVec3f(0.f, 0.f, 0.f), 0.1f)
            / 3;
        return scale;
    }
    else {
        return 1.f;
    }
}

// This function ensures that the geometry used for drawing takes into account:
// 1. the OCC mandated weight, which is normalised for non-rational BSplines, but not normalised for
// rational BSplines. That includes properly sizing for drawing any weight constraint. This function
// ensures that both the geometry of the SketchObject and solver are updated with the new value of
// the scaling factor (via the extension)
// 2. the scaling factor, including inserting the scaling factor into the
// ViewProviderSketchGeometryExtension so as to enable That ensures that dragging operations on the
// circles of the poles of the B-Splines are properly rendered.
//
// This function takes a reference to a vector of deep copies to delete. These deep copies are
// necessary to transparently perform (1) while doing (2).
void ViewProviderSketch::scaleBSplinePoleCirclesAndUpdateSolverAndSketchObjectGeometry(
    GeoListFacade& geolistfacade, bool geometrywithmemoryallocation)
{
    // In order to allow one to tweak geometry and insert scaling factors, this function needs to
    // change the geometry vector. This is highly exceptional for a drawing function and special
    // care needs to be taken. This is valid because:
    // 1. The treatment is exceptional and no other appropriate place is available to perform this
    // tweak
    // 2. The original object needs to remain const for the benefit of all other class hierarchy of
    // drawing functions
    // 3. When referring to actual geometry, the modified pointers are short lived, as they are
    // destroyed after drawing
    auto& tempGeo = geolistfacade.geomlist;

    int GeoId = 0;
    for (auto it = tempGeo.begin(); it != tempGeo.end() - 2; ++it, GeoId++) {
        if (GeoId >= geolistfacade.getInternalCount())
            GeoId = -geolistfacade.getExternalCount();

        if ((*it)->getGeometry()->is<Part::GeomCircle>()) {// circle
            const Part::GeomCircle* circle =
                static_cast<const Part::GeomCircle*>((*it)->getGeometry());
            auto& gf = (*it);

            // BSpline weights have a radius corresponding to the weight value
            // However, in order for them proportional to the B-Spline size,
            // the scenograph has a size scalefactor times the weight
            //
            // This code produces the scaled up version of the geometry for the scenograph
            if (gf->getInternalType() == InternalType::BSplineControlPoint) {
                for (auto c : getSketchObject()->Constraints.getValues()) {
                    if (c->Type == InternalAlignment && c->AlignmentType == BSplineControlPoint
                        && c->First == GeoId) {
                        auto bspline = dynamic_cast<const Part::GeomBSplineCurve*>(
                            tempGeo[c->Second]->getGeometry());

                        if (bspline) {
                            auto weights = bspline->getWeights();

                            double weight = 1.0;
                            if (c->InternalAlignmentIndex < int(weights.size()))
                                weight = weights[c->InternalAlignmentIndex];

                            // tentative scaling factor:
                            // proportional to the length of the bspline
                            // inversely proportional to the number of poles
                            double scalefactor = bspline->length(bspline->getFirstParameter(),
                                                                 bspline->getLastParameter())
                                / 10.0 / weights.size();

                            double vradius = weight * scalefactor;
                            if (!bspline->isRational()) {
                                // OCCT sets the weights to 1.0 if a bspline is non-rational, but if
                                // the user has a weight constraint on any pole it would cause a
                                // visual artifact of having a constraint with a different radius
                                // and an unscaled circle so better scale the circles.
                                std::vector<int> polegeoids;
                                polegeoids.reserve(weights.size());

                                for (auto ic : getSketchObject()->Constraints.getValues()) {
                                    if (ic->Type == InternalAlignment
                                        && ic->AlignmentType == BSplineControlPoint
                                        && ic->Second == c->Second) {
                                        polegeoids.push_back(ic->First);
                                    }
                                }

                                for (auto ic : getSketchObject()->Constraints.getValues()) {
                                    if (ic->Type == Weight) {

                                        if (auto pos = std::ranges::find(polegeoids, ic->First);
                                            pos != polegeoids.end()) {
                                            vradius = ic->getValue() * scalefactor;
                                            break;// one is enough, otherwise it would not be
                                                  // non-rational
                                        }
                                    }
                                }
                            }

                            Part::GeomCircle* tmpcircle;

                            if (geometrywithmemoryallocation) {// with memory allocation
                                tmpcircle = const_cast<Part::GeomCircle*>(circle);
                                tmpcircle->setRadius(vradius);
                            }
                            else {// without memory allocation
                                tmpcircle = static_cast<Part::GeomCircle*>(circle->clone());
                                tmpcircle->setRadius(vradius);
                                tempGeo[GeoId] = GeometryFacade::getFacade(
                                    tmpcircle, true);// this is the circle that will be drawn, with
                                                     // the updated vradius, the facade takes
                                                     // ownership and will deallocate.
                            }

                            if (!circle->hasExtension(
                                    SketcherGui::ViewProviderSketchGeometryExtension::
                                        getClassTypeId())) {
                                // It is ok to add this kind of extension to a const geometry
                                // because:
                                // 1. It does not modify the object in a way that affects property
                                // state, just ViewProvider representation
                                // 2. If it is lost (for example upon undo), redrawing will
                                // reinstate it with the correct value
                                const_cast<Part::GeomCircle*>(circle)->setExtension(
                                    std::make_unique<
                                        SketcherGui::ViewProviderSketchGeometryExtension>());
                            }

                            auto vpext = std::const_pointer_cast<
                                SketcherGui::ViewProviderSketchGeometryExtension>(
                                std::static_pointer_cast<
                                    const SketcherGui::ViewProviderSketchGeometryExtension>(
                                    circle
                                        ->getExtension(
                                            SketcherGui::ViewProviderSketchGeometryExtension::
                                                getClassTypeId())
                                        .lock()));

                            vpext->setRepresentationFactor(scalefactor);

                            // save scale factor for any prospective dragging operation
                            // 1. Solver must be updated, in case a dragging operation starts
                            // 2. if temp geometry is being used (with memory allocation), then the
                            // copy we have here must be updated. If
                            //    no temp geometry is being used, then the normal geometry must be
                            //    updated.
                            // make solver be ready for a dragging operation
                            auto solverext = vpext->copy();

                            getSketchObject()->updateSolverExtension(GeoId, std::move(solverext));
                        }
                        break;
                    }
                }
            }
        }
    }
}

void ViewProviderSketch::draw(bool temp /*=false*/, bool rebuildinformationoverlay /*=true*/)
{
    assert(isInEditMode());

    // ============== Retrieve geometry to be represented =================================

    auto geolistfacade = temp ? getSolvedSketch().extractGeoListFacade() :// with memory allocation
        getSketchObject()->getGeoListFacade();// without memory allocation

    assert(int(geolistfacade.geomlist.size()) >= 2);

    // ============== Prepare geometry for representation ==================================

    // ************ Manage BSpline pole circle scaling  ****************************

    // This function ensures that the geometry used for drawing takes into account:
    // 1. the OCC mandated weight, which is normalised for non-rational BSplines, but not normalised
    // for rational BSplines. That includes properly sizing for drawing any weight constraint. This
    // function ensures that both the geometry of the SketchObject and solver are updated with the
    // new value of the scaling factor (via the extension)
    // 2. the scaling factor, including inserting the scaling factor into the
    // ViewProviderSketchGeometryExtension so as to enable That ensures that dragging operations on
    // the circles of the poles of the B-Splines are properly rendered.
    //
    // This function takes a reference to a vector of deep copies to delete. These deep copies are
    // necessary to transparently perform (1) while doing (2).

    scaleBSplinePoleCirclesAndUpdateSolverAndSketchObjectGeometry(geolistfacade, temp);

    // ============== Render geometry, constraints and geometry information overlays
    // ==================================

    editCoinManager->processGeometryConstraintsInformationOverlay(geolistfacade,
                                                                  rebuildinformationoverlay);

    // Avoids unneeded calls to pixmapFromSvg
    if (Mode == STATUS_NONE || Mode == STATUS_SKETCH_UseHandler) {
        editCoinManager->drawConstraintIcons(geolistfacade);
        editCoinManager->updateColor(geolistfacade);
    }

    Gui::MDIView* mdi = this->getActiveView();
    if (mdi && mdi->isDerivedFrom<Gui::View3DInventor>()) {
        static_cast<Gui::View3DInventor*>(mdi)->getViewer()->redraw();
    }
}

void ViewProviderSketch::setIsShownVirtualSpace(bool isshownvirtualspace)
{
    viewProviderParameters.isShownVirtualSpace = isshownvirtualspace;

    editCoinManager->updateVirtualSpace();

    signalConstraintsChanged();
}

bool ViewProviderSketch::getIsShownVirtualSpace() const
{
    return viewProviderParameters.isShownVirtualSpace;
}

namespace
{
ParameterGrp::handle sketcherGeneralGroup()
{
    return App::GetApplication().GetParameterGroupByPath(
        "User parameter:BaseApp/Preferences/Mod/Sketcher/General");
}
}  // namespace

bool ViewProviderSketch::showConstraintsPreference()
{
    // FreeCAD-CH (ops#640 polish P1): Onshape draws no constraint glyph until "Show constraints"
    // is on; FreeCAD's keymap keeps FreeCAD's every glyph drawn
    return sketcherGeneralGroup()->GetBool("ShowConstraints", !Gui::ForkKeymap::isOnshape());
}

void ViewProviderSketch::setShowConstraintsPreference(bool show)
{
    // the edit mode's parameter observer (EditModeCoinManager) redraws the open sketch
    sketcherGeneralGroup()->SetBool("ShowConstraints", show);
}

bool ViewProviderSketch::showExpressionsPreference()
{
    // FreeCAD-CH (ops#640 polish P4): Onshape's "Show expressions", off by default
    return sketcherGeneralGroup()->GetBool("ShowExpressions", false);
}

void ViewProviderSketch::setShowExpressionsPreference(bool show)
{
    // the edit mode's parameter observer (EditModeCoinManager) redraws the labels
    sketcherGeneralGroup()->SetBool("ShowExpressions", show);
}

bool ViewProviderSketch::showErrorsPreference()
{
    // FreeCAD-CH (ops#640 polish P1b): Onshape's "Show errors", off by default
    return sketcherGeneralGroup()->GetBool("ShowErrors", false);
}

void ViewProviderSketch::setShowErrorsPreference(bool show)
{
    // the edit mode's parameter observer (EditModeCoinManager) redraws the open sketch
    sketcherGeneralGroup()->SetBool("ShowErrors", show);
}

void ViewProviderSketch::updateConstraintsShownByHover()
{
    if (!isInEditMode() || !editCoinManager || showConstraintsPreference()) {
        return;
    }
    editCoinManager->updateVirtualSpace();
    editCoinManager->drawConstraintIcons();
}

bool ViewProviderSketch::updateGlyphHover()
{
    // FreeCAD-CH (ops#640 polish P1b): Onshape draws a curve's constraint glyphs while it is
    // hovered (PL1b). FreeCAD draws them beside the curve, away from the cursor, so they stay
    // ~0.8 s after the hover leaves, and while one of them is hovered, to be clicked
    if (showConstraintsPreference()) {
        return false;
    }
    GlyphHover hovered;
    if (preselection.isPreselectPointValid()) {
        hovered.point = preselection.PreselectPoint;
    }
    else if (preselection.isPreselectCurveValid()) {
        hovered.curve = preselection.PreselectCurve;
    }
    if (hovered.curve || hovered.point) {
        if (glyphHoverTimer) {
            glyphHoverTimer->stop();
        }
        if (hovered.curve == glyphHover.curve && hovered.point == glyphHover.point) {
            return false;
        }
        glyphHover = hovered;
        return true;
    }
    if (!glyphHover.curve && !glyphHover.point) {
        return false;
    }
    if (!preselection.PreselectConstraintSet.empty()) {  // a glyph is hovered: keep it
        if (glyphHoverTimer) {
            glyphHoverTimer->stop();
        }
        return false;
    }
    if (!glyphHoverTimer) {
        glyphHoverTimer = std::make_unique<QTimer>();
        glyphHoverTimer->setSingleShot(true);
        glyphHoverTimer->setInterval(800);
        QObject::connect(glyphHoverTimer.get(), &QTimer::timeout, [this]() {
            glyphHover = GlyphHover();
            updateConstraintsShownByHover();
        });
    }
    if (!glyphHoverTimer->isActive()) {
        glyphHoverTimer->start();
    }
    return false;
}

void ViewProviderSketch::clearGlyphHover()
{
    if (glyphHoverTimer) {
        glyphHoverTimer->stop();
    }
    glyphHover = GlyphHover();
}


void ViewProviderSketch::drawEdit(const std::vector<Base::Vector2d>& EditCurve)
{
    editCoinManager->drawEdit(EditCurve, geometryCreationMode);
}

void ViewProviderSketch::drawEdit(const std::list<std::vector<Base::Vector2d>>& list)
{
    editCoinManager->drawEdit(list, geometryCreationMode);
}

void ViewProviderSketch::drawLineExtensionAutoConstraintHint(
    const std::vector<Base::Vector2d>& HintCurve
)
{
    editCoinManager->drawLineExtensionAutoConstraintHint(HintCurve);
}

void ViewProviderSketch::drawParallelPerpendicularHint(
    const std::vector<Base::Vector2d>& HintLines,
    int activeLineIndex
)
{
    editCoinManager->drawParallelPerpendicularHint(HintLines, activeLineIndex);
}

bool ViewProviderSketch::isLineExtensionAutoConstraintHintVisible(
    const std::vector<Base::Vector2d>& HintCurve
) const
{
    Gui::MDIView* mdi = this->getActiveView();
    Gui::View3DInventor* view = qobject_cast<Gui::View3DInventor*>(mdi);
    if (!view || !isInEditMode()) {
        return false;
    }

    Gui::View3DInventorViewer* viewer = view->getViewer();
    if (!viewer || !viewer->getGLWidget()) {
        return false;
    }

    const int width = viewer->getGLWidget()->width();
    const int height = viewer->getGLWidget()->height();
    if (width <= 0 || height <= 0) {
        return false;
    }

    for (const auto& point : HintCurve) {
        const SbVec2f screenCoordinates = getScreenCoordinates(
            SbVec2f(static_cast<float>(point.x), static_cast<float>(point.y))
        );
        if (screenCoordinates[0] < 0.0F || screenCoordinates[0] > width
            || screenCoordinates[1] < 0.0F || screenCoordinates[1] > height) {
            return false;
        }
    }

    return true;
}

void ViewProviderSketch::drawEditMarkers(const std::vector<Base::Vector2d>& EditMarkers,
                                         unsigned int augmentationlevel)
{
    editCoinManager->drawEditMarkers(EditMarkers, augmentationlevel);
}

void ViewProviderSketch::updateData(const App::Property* prop) {
    if (std::string(prop->getName()) != "ShapeMaterial") {
        // We don't want material to override the colors of sketches.
        ViewProvider2DObject::updateData(prop);
    }

    if (prop == &getSketchObject()->ExternalGeo || prop == &getSketchObject()->ExternalGeometry) {
        signalChangeIcon();
    }

    // FreeCAD-CH (ops#1392 B0): a solve in edit wrote new geometry; the regions follow it in
    // slotSolverUpdate (redrawRegionsInEdit)
    if (prop == &getSketchObject()->Geometry && isInEditMode()) {
        regionsStale = true;
    }

    if (prop == &getSketchObject()->InternalShape) {
        regionsStale = false;
        regionsPreviewed = false;
        previewRegions.Nullify();
        const auto& shape = getSketchObject()->InternalShape.getValue();
        setupCoinGeometry(shape,
                pcSketchFaces,
                Deviation.getValue(),
                AngularDeflection.getValue());
        updateSelectedRegions();  // FreeCAD-CH (selection parity SQ11)
        // FreeCAD-CH (ops#640 polish P7): the regions are new: the next move finds the hovered one
        hoveredRegion = 0;
        hoveredRegionCurves.clear();
    }

    if (prop != &getSketchObject()->Constraints) {
        signalElementsChanged();
    }
    // FreeCAD-CH (ops#1455): the marks of turned lines are set after the last solve, which has
    // already told the status line
    else if (isInEditMode() && getSketchObject()->getTurnedConstraints() != turnedShown) {
        UpdateSolverInformation();
    }

    if (isInEditMode() && isParkedRecord(*prop)) {
        redrawParked(getSketchObject());
    }
}

void ViewProviderSketch::slotSolverUpdate()
{
    if (!isInEditMode()) {
        return;
    }
    ++changeStamp;  // FreeCAD-CH (ops#1455): a solve can change with no property written

    // FreeCAD-CH (ops#640, rank 45): a constraint that conflicts is refused, not shown collapsed
    checkAddedConstraint(*this);

    // At this point, we do not need to solve the Sketch
    // If we are adding geometry an update can be triggered before the sketch is actually
    // solved. Because a solve is mandatory to any addition (at least to update the DoF of the
    // solver), only when the solver geometry is the same in number than the sketch geometry an
    // update should trigger a redraw. This reduces even more the number of redraws per
    // insertion of geometry

    // solver information is also updated when no matching geometry, so that if a solving fails
    // this failed solving info is presented to the user
    UpdateSolverInformation();// just update the solver window with the last SketchObject
                              // solving information

    if (getSketchObject()->getExternalGeometryCount()
            + getSketchObject()->getHighestCurveIndex() + 1
        == getSolvedSketch().getGeometrySize()) {

        auto editDoc = Gui::Application::Instance->editDocument([this](Gui::Document* editdoc) {
            return editdoc->getEditViewProvider() == this;
        });

        Gui::MDIView* mdi = nullptr;

        if (editDoc) {
            mdi = editDoc->getActiveView();
        }
        if (mdi && mdi->isDerivedFrom<Gui::View3DInventor>()) {
            draw(false, true);
            redrawRegionsSoon();  // FreeCAD-CH (ops#1392 B0, ops#1455)
        }

        signalConstraintsChanged();
    }
}

void ViewProviderSketch::redrawRegionsSoon()
{
    // A recompute of this sketch draws its new InternalShape itself (updateData)
    if (!regionsStale || !isInEditMode() || isRestoring() || getSketchObject()->isRecomputing()) {
        return;
    }
    if (!regionsTimer) {
        regionsTimer = std::make_unique<QTimer>();
        regionsTimer->setSingleShot(true);
        QObject::connect(regionsTimer.get(), &QTimer::timeout, [this]() {
            if (!regionsStale || !isInEditMode()) {
                return;
            }
            const bool pressed = QApplication::mouseButtons() != Qt::NoButton
                || (Mode != STATUS_NONE && Mode != STATUS_SKETCH_UseHandler);
            const App::Document* doc = getSketchObject()->getDocument();
            if (pressed || !doc || doc->testStatus(App::Document::Recomputing)) {
                redrawRegionsSoon();
                return;
            }
            const bool hovered = hoveredRegion > 0;
            redrawRegionsInEdit();
            if (hovered && hoveredRegion == 0) {
                updateColor();  // its curves were drawn hovered; the next move finds it again
            }
        });
    }
    constexpr int pauseMs = 150;
    constexpr int pauseInToolMs = 500;
    regionsTimer->start(sketchHandler ? pauseInToolMs : pauseMs);
}

void ViewProviderSketch::redrawRegionsInEdit()
{
    // ops#1392 B0 bug 2 (walk-through 10, "the picture lies while editing"): a typed dimension
    // solved the sketch and its curves were drawn anew, but the closed regions' shading is built
    // from InternalShape (updateData), which only SketchObject::execute writes; a sketch's edit
    // holds the recompute (Sketcher's AutoRecompute is off by default), so the regions kept their
    // old size until the sketch was left. Here they are drawn from the solved geometry as
    // buildShape() makes them: its non-construction curves and its defining external edges, the
    // faces by buildInternals(). Display only: no property is written; the next recompute's
    // InternalShape replaces them. Not inside the sketch's own recompute, which writes it next
    auto sketch = getSketchObject();
    if (!regionsStale || !isInEditMode() || isRestoring() || sketch->isRecomputing()) {
        return;
    }
    regionsStale = false;
    try {
        std::vector<Part::TopoShape> edges;
        for (auto geo : sketch->getInternalGeometry()) {
            if (geo && !GeometryFacade::getConstruction(geo)
                && !geo->isDerivedFrom<Part::GeomPoint>()) {
                edges.emplace_back(geo->toShape());
            }
        }
        const auto& external = sketch->ExternalGeo.getValues();
        for (std::size_t i = 2; i < external.size(); ++i) {
            auto geo = external[i];
            if (geo && !geo->isDerivedFrom<Part::GeomPoint>()
                && ExternalGeometryFacade::getFacade(geo)->testFlag(
                    ExternalGeometryExtension::Defining
                )) {
                edges.emplace_back(geo->toShape());
            }
        }
        // FreeCAD-CH (ops#1455): the regions drawn were built from the same curves
        std::string inputs =
            regionInputs(*sketch, edges, Deviation.getValue(), AngularDeflection.getValue());
        if (regionsPreviewed && !inputs.empty() && inputs == regionsBuiltFrom) {
            // As after a build: a deleted construction curve renumbers the hovered ones
            hoveredRegion = 0;
            hoveredRegionCurves.clear();
            return;
        }
        regionsBuiltFrom.clear();
        // The number of builds, for the tests (ops#1455): one per edit, none within it
        constexpr const char* builds = "sketchRegionBuilds";
        Gui::getMainWindow()->setProperty(builds, Gui::getMainWindow()->property(builds).toInt() + 1);
        Part::TopoShape regions;
        if (!edges.empty()) {
            Part::TopoShape wires(0);
            wires.makeElementWires(edges);
            regions = sketch->buildInternals(wires.located(TopLoc_Location()));
        }
        setupCoinGeometry(regions.getShape(), pcSketchFaces, Deviation.getValue(), AngularDeflection.getValue());
        regionsPreviewed = true;
        previewRegions = regions.getShape();
        regionsBuiltFrom = std::move(inputs);
        // As for a new InternalShape (updateData): the selected regions' shading follows the
        // regions drawn (b0 review 4), and the next move finds the hovered one (picking
        // recomputes a touched sketch first, internalFaceAt)
        updateSelectedRegions();
        hoveredRegion = 0;
        hoveredRegionCurves.clear();
    }
    catch (const Standard_Failure&) {
        // The regions stay as they were drawn; the next recompute draws them
    }
    catch (const Base::Exception&) {
    }
}

void ViewProviderSketch::slotConstraintAdded(Sketcher::Constraint* constraint)
{
    if (!constraint) {
        return;
    }

    noteConstraintAdded(*this, *constraint);  // FreeCAD-CH (ops#640, rank 45)

    // Auto-scale label distance for dimensional constraints
    if (constraint->Type == Distance || constraint->Type == DistanceX || constraint->Type == DistanceY) {
        // If label distance is default (10.0), scale it based on view.
        // We use a small epsilon for float comparison.
        if (std::abs(constraint->LabelDistance - 10.f) < 1e-5) {
            float scale = getScaleFactor();
            constraint->LabelDistance = 2.f * scale;
        }
    }
}

void ViewProviderSketch::onChanged(const App::Property* prop)
{
    ViewProvider2DObject::onChanged(prop);

    if (prop == &VisualLayerList) {
        if (isInEditMode()) {
            // Configure and rebuild Coin SceneGraph
            editCoinManager->updateGeometryLayersConfiguration();
        }
        return;
    }

    if (prop == &AutoColor) {
        updateColorPropertiesVisibility();
        updateAutomaticColorProperties();
        return;
    }

    if (prop == &Visibility) {
        pcSketchFacesToggle->on = Visibility.getValue();
        return;
    }

    if (prop == &ShapeAppearance) {
        pcSketchFaces->color.setValue(Base::convertTo<SbColor>(ShapeAppearance.getDiffuseColor()));
        setRegionEmphasis(regionEmphasis);
    }
}

void SketcherGui::ViewProviderSketch::setRegionEmphasis(bool on)
{
    regionEmphasis = on;
    const float saved = ShapeAppearance.getTransparency();
    // Half as transparent: the default 0.8 draws at 0.4
    pcSketchFaces->transparency.setValue(on ? saved / 2.0F : saved);
}

void SketcherGui::ViewProviderSketch::updateColorPropertiesVisibility()
{
    auto usesAutomaticColors = AutoColor.getValue();

    // when auto color is enabled don't save color information in the document
    // so it does not cause unnecessary updates if multiple users use different colors
    LineColor.setStatus(App::Property::Transient, usesAutomaticColors);
    PointColor.setStatus(App::Property::Transient, usesAutomaticColors);
    ShapeAppearance.setStatus(App::Property::Transient, usesAutomaticColors);

    // and mark this property as read-only hidden so it's not possible to change manually
    LineColor.setStatus(App::Property::ReadOnly, usesAutomaticColors);
    LineColor.setStatus(App::Property::Hidden, usesAutomaticColors);
    PointColor.setStatus(App::Property::ReadOnly, usesAutomaticColors);
    PointColor.setStatus(App::Property::Hidden, usesAutomaticColors);
    ShapeAppearance.setStatus(App::Property::ReadOnly, usesAutomaticColors);
    ShapeAppearance.setStatus(App::Property::Hidden, usesAutomaticColors);
}

void SketcherGui::ViewProviderSketch::updateAutomaticColorProperties()
{
    if (!AutoColor.getValue()) {
        return;
    }

    pObserver->updateFromParameter("SketchEdgeColor");
    pObserver->updateFromParameter("SketchVertexColor");
    pObserver->updateFromParameter("SketchFaceColor");
}

void SketcherGui::ViewProviderSketch::startRestoring()
{
    // small hack: before restoring mark AutoColor property as non-touched
    // this allows us to test if this property was restored in the finishRestoring method
    AutoColor.setStatus(App::Property::Touched, false);
}

void SketcherGui::ViewProviderSketch::finishRestoring()
{
    ViewProvider2DObject::finishRestoring();

    // if AutoColor was not touched it means that the document is from older version of FreeCAD
    // that meaans that we need to run migration strategy and come up with a proper value
    if (!AutoColor.isTouched()) {
        // white is the normally provided default for FreeCAD sketch colors
        auto white = Base::Color(1.f, 1.f, 1.f, 1.f);

        auto colorWasNeverChanged =
            LineColor.getValue() == white &&
            PointColor.getValue() == white;

        AutoColor.setValue(colorWasNeverChanged);
    }

    if (AutoColor.getValue()) {
        // update colors according to current user preferences
        updateAutomaticColorProperties();

        updateColorPropertiesVisibility();
    }

    if (getSketchObject()->MakeInternals.getValue()) {
        updateVisual();
    }
}

// clang-format on
bool ViewProviderSketch::getElementPicked(const SoPickedPoint* pp, std::string& subname) const
{
    if (pp->getPath()->containsNode(pcSketchFaces) && !isInEditMode()) {
        if (ViewProvider2DObject::getElementPicked(pp, subname)) {
            subname = SketchObject::internalPrefix() + subname;
            auto& elementMap = getSketchObject()->getInternalElementMap();

            if (auto it = elementMap.find(subname); it != elementMap.end()) {
                subname = it->second;
            }

            return true;
        }
    }

    return ViewProvider2DObject::getElementPicked(pp, subname);
}

std::vector<std::pair<std::string, std::string>> ViewProviderSketch::getRelatedElements(
    const std::string& subname,
    const SbVec3f& pickPoint
) const
{
    std::vector<std::pair<std::string, std::string>> result;

    if (!subname.starts_with("Edge") && !subname.starts_with("InternalEdge")) {
        return result;
    }

    const auto& internalShape = getSketchObject()->InternalShape.getShape();
    if (internalShape.isNull()) {
        return result;
    }

    const TopoDS_Shape& shape = internalShape.getShape();

    TopTools_IndexedDataMapOfShapeListOfShape edgeToFaces;
    TopExp::MapShapesAndAncestors(shape, TopAbs_EDGE, TopAbs_FACE, edgeToFaces);

    TopTools_IndexedMapOfShape faceMap;
    TopExp::MapShapes(shape, TopAbs_FACE, faceMap);

    // The picked name may refer to an unsplit edge in the main Shape; use the pick
    // point to select the specific split segment the user actually clicked.
    gp_Pnt pickPt(pickPoint[0], pickPoint[1], pickPoint[2]);
    TopoDS_Vertex pickVertex;
    BRep_Builder().MakeVertex(pickVertex, pickPt, Precision::Confusion());

    double bestDist = std::numeric_limits<double>::max();
    int bestEdgeIdx = 0;
    for (int i = 1; i <= edgeToFaces.Extent(); i++) {
        BRepExtrema_DistShapeShape dist(pickVertex, edgeToFaces.FindKey(i));
        if (dist.IsDone() && dist.Value() < bestDist) {
            bestDist = dist.Value();
            bestEdgeIdx = i;
        }
    }

    if (bestEdgeIdx == 0) {
        return result;
    }

    const TopTools_ListOfShape& faces = edgeToFaces.FindFromIndex(bestEdgeIdx);
    for (TopTools_ListIteratorOfListOfShape it(faces); it.More(); it.Next()) {
        int faceIdx = faceMap.FindIndex(it.Value());
        if (faceIdx > 0) {
            std::string idx = std::to_string(faceIdx);
            result.push_back({"Face" + idx, SketchObject::internalPrefix() + "Face" + idx});
        }
    }

    return result;
}

bool ViewProviderSketch::getDetailPath(
    const char* subname,
    SoFullPath* pPath,
    bool append,
    SoDetail*& det
) const
{
    const auto getLastPartOfName = [](const char* subname) -> const char* {
        const char* realName = strrchr(subname, '.');

        return realName ? realName + 1 : subname;
    };

    if (!isInEditMode() && subname) {
        const char* realName = getLastPartOfName(subname);

        realName = SketchObject::convertInternalName(realName);
        if (realName) {
            auto len = pPath->getLength();
            if (append) {
                pPath->append(pcRoot);
                pPath->append(pcAnnotation);
                pPath->append(pcSketchFacesToggle);
            }

            if (!ViewProvider2DObject::getDetailPath(realName, pPath, false, det)) {
                pPath->truncate(len);
                return false;
            }
            return true;
        }
    }

    return ViewProvider2DObject::getDetailPath(subname, pPath, append, det);
}
// clang-format off

void ViewProviderSketch::attach(App::DocumentObject* pcFeat)
{
    ViewProvider2DObject::attach(pcFeat);

    getOrCreateAnnotation()->addChild(pcSketchFacesToggle);
    getOrCreateAnnotation()->addChild(pcRegionHoverRoot);  // FreeCAD-CH (ops#640 polish P7)
}

void ViewProviderSketch::setupContextMenu(QMenu* menu, QObject* receiver, const char* member)
{
    QAction* act = menu->addAction(tr("Edit Sketch"), receiver, member);
    act->setData(QVariant((int)ViewProvider::Default));
    // Call the extensions
    ViewProvider::setupContextMenu(menu, receiver, member);
}

bool ViewProviderSketch::setEdit(int ModNum)
{
    if (ModNum != ViewProviderSketch::Default) {
        return PartGui::ViewProvider2DObject::setEdit(ModNum);
    }

    // Make a backup of the sketch object in case the user cancel editing.
    sketchBackup.str("");
    sketchBackup.clear();
    getObject()->dumpToStream(sketchBackup, 0);
    sketchBackup.seekg(0);
    cancelChecks()[this] = cancelCheckOf(getSketchObject());  // FreeCAD-CH (ops#640, B5-5)

    // When double-clicking on the item for this sketch the
    // object unsets and sets its edit mode without closing
    // the task panel
    Gui::TaskView::TaskDialog* dlg = Gui::Control().activeDialog();
    TaskDlgEditSketch* sketchDlg = qobject_cast<TaskDlgEditSketch*>(dlg);
    if (sketchDlg && sketchDlg->getSketchView() != this) {
        sketchDlg = nullptr;// another sketch left open its task panel
    }
    if (dlg && !sketchDlg) {
        QMessageBox msgBox(Gui::getMainWindow());
        msgBox.setText(tr("A dialog is already open in the task panel"));
        msgBox.setInformativeText(tr("Close this dialog?"));
        msgBox.setStandardButtons(QMessageBox::Yes | QMessageBox::No);
        msgBox.setDefaultButton(QMessageBox::Yes);
        int ret = msgBox.exec();
        if (ret == QMessageBox::Yes) {
            Gui::Control().closeDialog();
        }
        else {
            return false;
        }
    }

    Sketcher::SketchObject* sketch = getSketchObject();

    if(sketch->isFreezed()) {
        return false; // Disallow edit of a frozen sketch
    }

    if (!sketch->evaluateConstraints()) {
        QMessageBox box(Gui::getMainWindow());
        box.setIcon(QMessageBox::Critical);
        box.setWindowTitle(tr("Invalid Sketch"));
        box.setText(tr("Open the sketch validation tool?"));
        box.setInformativeText(tr("The sketch is invalid and cannot be edited."));
        box.setStandardButtons(QMessageBox::Yes | QMessageBox::No);
        box.setDefaultButton(QMessageBox::Yes);
        switch (box.exec()) {
            case QMessageBox::Yes:
                Gui::Control().showDialog(new TaskSketcherValidation(getSketchObject()));
                break;
            default:
                break;
        }
        return false;
    }

    // clear the selection (convenience)
    Gui::Selection().clearSelection();
    Gui::Selection().rmvPreselect();

    auto gridnode = getGridNode();
    Base::Placement plm = getEditingPlacement();
    setGridOrientation(plm.getPosition(), plm.getRotation());
    addNodeToRoot(gridnode);

    // create the container for the additional edit data
    assert(!isInEditMode());
    preselection.reset();
    selection.reset();
    editCoinManager = std::make_unique<EditModeCoinManager>(*this);
    snapManager = std::make_unique<SnapManager>(*this);
    pcSelectedRegionsRoot->whichChild = SO_SWITCH_NONE;
    editCoinManager->getRootEditNode()->addChild(pcSelectedRegionsRoot);
    hoveredRegion = 0;
    hoveredRegionCurves.clear();


    App::DocumentObject* editObj = getSketchObject();
    std::string editSubName;
    ViewProviderDocumentObject* editVp = nullptr;

    auto editDoc = Gui::Application::Instance->editDocument([this](Gui::Document* editdoc) {
        return editdoc->getEditViewProvider() == this;
    });

    if (editDoc) {
        editDoc->getInEdit(&editVp, &editSubName);
        if (editVp) {
            editObj = editVp->getObject();
        }
        setGridEnabled(dynamic_cast<Gui::View3DInventor*>(editDoc->getActiveView()));
    }

    // visibility automation
    try {
        Gui::Command::addModule(Gui::Command::Gui, "Show");
        try {
            QString cmdstr =
                QStringLiteral(
                    "ActiveSketch = App.getDocument('%1').getObject('%2')\n"
                    "tv = Show.TempoVis(App.ActiveDocument, tag= ActiveSketch.ViewObject.TypeId)\n"
                    "ActiveSketch.ViewObject.TempoVis = tv\n"
                    "if ActiveSketch.ViewObject.EditingWorkbench:\n"
                    "  tv.activateWorkbench(ActiveSketch.ViewObject.EditingWorkbench)\n"
                    "if ActiveSketch.ViewObject.HideDependent:\n"
                    "  tv.hide(tv.get_all_dependent(%3, '%4'))\n"
                    "if ActiveSketch.ViewObject.ShowSupport:\n"
                    "  tv.show([ref[0] for ref in ActiveSketch.AttachmentSupport if not (ref[0].isDerivedFrom(\"App::Plane\") or ref[0].isDerivedFrom(\"App::LocalCoordinateSystem\"))])\n"
                    "if ActiveSketch.ViewObject.ShowLinks:\n"
                    "  tv.show([ref[0] for ref in ActiveSketch.ExternalGeometry])\n"
                    "tv.sketchClipPlane(ActiveSketch, Gui.ActiveDocument, ActiveSketch.ViewObject.SectionView)\n"
                    "tv.hide(ActiveSketch)\n"
                    "del(tv)\n"
                    "del(ActiveSketch)\n")
                    .arg(QString::fromLatin1(getDocument()->getDocument()->getName()),
                         QString::fromLatin1(getSketchObject()->getNameInDocument()),
                         QString::fromLatin1(Gui::Command::getObjectCmd(editObj).c_str()),
                         QString::fromLatin1(editSubName.c_str()));
            QByteArray cmdstr_bytearray = cmdstr.toLatin1();
            Gui::Command::runCommand(Gui::Command::Gui, cmdstr_bytearray);
        }
        catch (Base::PyException& e) {
            Base::Console().developerError(
                "ViewProviderSketch", "setEdit: visibility automation failed with an error: \n");
            e.reportException();
        }
    }
    catch (Base::PyException&) {
        Base::Console().developerWarning(
            "ViewProviderSketch",
            "setEdit: could not import Show module. Visibility automation will not work.\n");
    }

    // start the edit dialog
    if (!sketchDlg) {
        sketchDlg = new TaskDlgEditSketch(this);
    }

    connectionToolWidget = sketchDlg->registerToolWidgetChanged(std::bind(&SketcherGui::ViewProviderSketch::slotToolWidgetChanged, this, sp::_1));

    Gui::Control().showDialog(sketchDlg);

    // This call to the solver is needed to initialize the DoF and solve time controls
    // The false parameter indicates that the geometry of the SketchObject shall not be updateData
    // so as not to trigger an onChanged that would set the document as modified and trigger a
    // recompute if we just close the sketch without touching anything.
    if (getSketchObject()->AttachmentSupport.getValue()) {
        if (!getSketchObject()->evaluateSupport())
            getSketchObject()->validateExternalLinks();
    }

    //NOLINTBEGIN
    connectConstraintAdded = getSketchObject()->signalConstraintAdded.connect(
        std::bind(&ViewProviderSketch::slotConstraintAdded, this, sp::_1));
    connectUndoDocument = getDocument()->signalUndoDocument.connect(
        std::bind(&ViewProviderSketch::slotUndoDocument, this, sp::_1));
    connectRedoDocument = getDocument()->signalRedoDocument.connect(
        std::bind(&ViewProviderSketch::slotRedoDocument, this, sp::_1));
    connectSolverUpdate = getSketchObject()
            ->signalSolverUpdate.connect(boost::bind(&ViewProviderSketch::slotSolverUpdate, this));
    // FreeCAD-CH (ops#1455): any object's, since a recompute also reads external sources,
    // the support and the objects its expressions name
    recomputedStamp = 0;
    connectChangedObject = App::GetApplication().signalChangedObject.connect(
        [this](const App::DocumentObject&, const App::Property&) { ++changeStamp; });
    //NOLINTEND


    // There are geometry extensions introduced by the solver and geometry extensions introduced by
    // the viewprovider.
    // 1. It is important that the solver has geometry with updated extensions.
    // 2. It is important that the viewprovider has up-to-date solver information
    //
    // The decision is to maintain the "first solve then draw" order, which is consistent with the
    // rest of the Sketcher for example in geometry creation. Then, the ViewProvider is responsible
    // for updating the solver geometry when appropriate, as it is the ViewProvider that is
    // introducing its geometry extensions.
    //
    // In order to have updated solver information, solve must take "true", this cause the Geometry
    // property to be updated with the solver information, including solver extensions, and triggers
    // a draw(true) via ViewProvider::UpdateData.
    try {
        // FreeCAD-CH (ops#1395): the solve rewrites Geometry (with it Constraints, through
        // acceptGeometry, and FullyConstrained) even when it moves nothing, which touched the
        // sketch and marked a saved document modified on entering it, and Close then recomputed
        // the sketch and its dependents. Written without touching; only a solve that changed
        // them touches the sketch, as before.
        Sketcher::SketchObject* sketch = getSketchObject();
        const std::string before = geometryCheckOf(sketch);
        App::Property* solved[] = {&sketch->Geometry, &sketch->Constraints, &sketch->FullyConstrained};
        bool touchedBefore[3];
        for (int i = 0; i < 3; ++i) {
            touchedBefore[i] = solved[i]->isTouched();
        }
        {
            using Locker = Base::ObjectStatusLocker<App::Property::Status, App::Property>;
            Locker geometryOutput(App::Property::Output, &sketch->Geometry);
            Locker geometryNoModify(App::Property::NoModify, &sketch->Geometry);
            Locker constraintsOutput(App::Property::Output, &sketch->Constraints);
            Locker constraintsNoModify(App::Property::NoModify, &sketch->Constraints);
            Locker fullyOutput(App::Property::Output, &sketch->FullyConstrained);
            Locker fullyNoModify(App::Property::NoModify, &sketch->FullyConstrained);
            sketch->solve(true);
        }
        if (geometryCheckOf(sketch) != before) {
            sketch->touch();
        }
        else {
            // The properties' own marks too, or mustExecute() still asks Close's recompute to
            // run the sketch and its dependents
            for (int i = 0; i < 3; ++i) {
                if (!touchedBefore[i]) {
                    solved[i]->purgeTouched();
                }
            }
        }

        // Enable solver initial solution update while dragging.
        getSketchObject()->setRecalculateInitialSolutionWhileMovingPoint(
            viewProviderParameters.recalculateInitialSolutionWhileDragging);
    }
    catch (const Base::Exception& e) {
        e.reportException();
    }
    catch (const Standard_Failure& e) {
        Base::Console().error("ViewProviderSketch::setEdit: %s\n", e.GetMessageString());
    }

    // intercept del key press from main app
    listener = std::make_unique<ShortcutListener>(this);

    Gui::getMainWindow()->installEventFilter(listener.get());
    if (editDoc && editDoc->isActive()) {
        setupActiveAndInEdit();
    }

    return true;
}
void ViewProviderSketch::setupActiveAndInEdit()
{
    if (!listener) {
        // intercept del key press from main app
        listener = std::make_unique<ShortcutListener>(this);

        Gui::getMainWindow()->installEventFilter(listener.get());
    }
    attachSelection();

    // Give focus to the MDI so that keyboard events are caught after starting edit.
    // Else pressing ESC right after starting edit will not be caught to exit edit mode.
    ensureFocus();
}
void ViewProviderSketch::unsetupActiveAndInEdit()
{
    if (listener) {
        Gui::getMainWindow()->removeEventFilter(listener.get());
        listener.reset();
    }
    detachSelection();
}
void ViewProviderSketch::setActive(bool active)
{
    bool inEdit = isInEditMode();
    if (active && inEdit) {
        setupActiveAndInEdit();
    } else {
        unsetupActiveAndInEdit();
    }
}

QString ViewProviderSketch::appendConflictMsg(const std::vector<int>& conflicting)
{
    return appendConstraintMsg(tr("Remove the following constraint:"),
                               tr("Remove at least one of the following constraints:"),
                               conflicting);
}

QString ViewProviderSketch::appendRedundantMsg(const std::vector<int>& redundant)
{
    return appendConstraintMsg(tr("Remove the following redundant constraint:"),
                               tr("Remove the following redundant constraints:"),
                               redundant);
}

QString ViewProviderSketch::appendPartiallyRedundantMsg(const std::vector<int>& partiallyredundant)
{
    return appendConstraintMsg(tr("The following constraint is partially redundant:"),
                               tr("The following constraints are partially redundant:"),
                               partiallyredundant);
}

QString ViewProviderSketch::appendMalformedMsg(const std::vector<int>& malformed)
{
    return appendConstraintMsg(tr("Remove the following malformed constraint:"),
                               tr("Remove the following malformed constraints:"),
                               malformed);
}

QString ViewProviderSketch::appendConstraintMsg(const QString& singularmsg,
                                                const QString& pluralmsg,
                                                const std::vector<int>& vector)
{
    QString msg;
    QTextStream ss(&msg);
    if (!vector.empty()) {
        if (vector.size() == 1)
            ss << singularmsg;
        else
            ss << pluralmsg;
        ss << "\n";
        ss << vector[0];
        for (unsigned int i = 1; i < vector.size(); i++)
            ss << ", " << vector[i];

        ss << "\n";
    }
    return msg;
}

inline QString intListHelper(const std::vector<int>& ints)
{
    QString results;
    if (ints.size() < 8) {// The 8 is a bit heuristic... more than that and we shift formats
        for (const auto i : ints) {
            if (results.isEmpty())
                results.append(QStringLiteral("%1").arg(i));
            else
                results.append(QStringLiteral(", %1").arg(i));
        }
    }
    else {
        const int numToShow = 3;
        int more = ints.size() - numToShow;
        for (int i = 0; i < numToShow; ++i) {
            results.append(QStringLiteral("%1, ").arg(ints[i]));
        }
        results.append(QCoreApplication::translate("ViewProviderSketch", "and %1 more").arg(more));
    }
    std::string testString = results.toStdString();
    return results;
}

std::vector<int> ViewProviderSketch::turnedToAccept() const
{
    std::vector<int> offered;
    if (turnedOffered) {
        std::ranges::set_intersection(
            turnedShown, getSketchObject()->getTurnedConstraints(), std::back_inserter(offered));
    }
    return offered;
}

void ViewProviderSketch::UpdateSolverInformation()
{
    std::vector<int> turned = getSketchObject()->getTurnedConstraints();
    turnedShown = turned;
    turnedOffered = false;
    // Updates Solver Information with the Last solver execution at SketchObject level
    int dofs = getSketchObject()->getLastDoF();
    bool hasConflicts = getSketchObject()->getLastHasConflicts();
    bool hasRedundancies = getSketchObject()->getLastHasRedundancies();
    bool hasPartiallyRedundant = getSketchObject()->getLastHasPartialRedundancies();
    bool hasMalformed = getSketchObject()->getLastHasMalformedConstraints();
    // FreeCAD-CH (ops#640): the conflict was solved around (its constraints left out, the rest
    // solved): Onshape's banner text (PL1d)
    const bool solvedAround = getSketchObject()->getLastSolvedAroundConflict();
    const QString couldNotSolve = tr("Sketch could not be solved.") + QLatin1String(" ");
    // FreeCAD-CH (ops#1455): under Onshape's keymap a conflict has this one title, and its link
    // names what the solve left out before it counts the rest of the group. It says "not applied",
    // not "the last one added": after an edit the solve can leave out an older constraint
    const bool onshape = Gui::ForkKeymap::isOnshape();
    const auto partialsHold = [this]() {
        const auto* sketch = getSketchObject();
        if (sketch->getLastSolverStatus() != 0) {
            return false;
        }
        const auto errors = sketch->getSolvedSketch().calculateConstraintErrors();
        return std::ranges::all_of(sketch->getLastPartiallyRedundant(), [&](int number) {
            const auto error = errors.find(number);  // by tag, 1-based
            return error != errors.end() && std::abs(error->second) < 1e-7;
        });
    };
    auto conflictText = [&](const std::vector<int>& group) {
        std::vector<int> leftOut;
        if (onshape && solvedAround) {
            for (int index : getSketchObject()->getLastNotApplied()) {
                leftOut.push_back(index + 1);
            }
        }
        if (leftOut.empty()) {
            return QStringLiteral("(%1)").arg(intListHelper(group));
        }
        const int others = static_cast<int>(std::ranges::count_if(group, [&](int number) {
            return std::ranges::find(leftOut, number) == leftOut.end();
        }));
        const QString named = tr("%1 not applied").arg(intListHelper(leftOut));
        return QStringLiteral("(%1)").arg(
            others > 0 ? tr("%1; %2 more in conflict").arg(named).arg(others) : named);
    };

    if (getSketchObject()->Geometry.getSize() == 0 &&
        getSketchObject()->ExternalGeo.getSize() <= 2) { // X- and Y-Axis
        signalSetUp(QStringLiteral("empty"), tr("Empty sketch"), QString(), QString());
    }
    // FreeCAD-CH (ops#644): a missing reference with a closest match, offered as Onshape's repair
    // does (the error colour of an over-constrained sketch)
    else if (std::size_t matches = referencesToMatch(getSketchObject()).size(); matches > 0) {
        signalSetUp(QStringLiteral("conflicting_constraints"),
                    tr("Missing references: %n", "", static_cast<int>(matches))
                        + QLatin1String(" "),
                    QStringLiteral("#closestmatches"),
                    tr("Use the closest match"));
    }
    else if (dofs < 0 || hasConflicts) {// over-constrained sketch
        signalSetUp(
            QStringLiteral("conflicting_constraints"),
            solvedAround || onshape ? couldNotSolve
                                    : tr("Over-constrained:") + QLatin1String(" "),
            QStringLiteral("#conflicting"),
            conflictText(getSketchObject()->getLastConflicting()));
    }
    else if (hasMalformed) {// malformed constraints
        signalSetUp(QStringLiteral("malformed_constraints"),
                    tr("Malformed constraints:") + QLatin1String(" "),
                    QStringLiteral("#malformed"),
                    QStringLiteral("(%1)").arg(
                        intListHelper(getSketchObject()->getLastMalformedConstraints())));
    }
    // FreeCAD-CH (ops#1455 PR 4, 1c): under Onshape's keymap repeats that hold are added silently
    // (Onshape PL1d): the line says the DoF state, and the messages box links the repeats quietly
    else if (hasRedundancies
             && !(Gui::ForkKeymap::isOnshape() && !solvedAround && solverMarks().quietRepeats)) {
        signalSetUp(
            QStringLiteral("redundant_constraints"),
            solvedAround || onshape ? couldNotSolve
                                    : tr("Redundant constraints:") + QLatin1String(" "),
            QStringLiteral("#redundant"),
            conflictText(getSketchObject()->getLastRedundant()));
    }
    // FreeCAD-CH (ops#1455): partially redundant constraints that hold are no fault either
    else if (hasPartiallyRedundant && !(Gui::ForkKeymap::isOnshape() && !solvedAround && partialsHold())) {
        signalSetUp(QStringLiteral("partially_redundant_constraints"),
                    solvedAround ? couldNotSolve
                                 : tr("Partially redundant:") + QLatin1String(" "),
                    QStringLiteral("#partiallyredundant"),
                    conflictText(getSketchObject()->getLastPartiallyRedundant()));
    }
    else if (getSketchObject()->getLastSolverStatus() != 0) {
        signalSetUp(QStringLiteral("solver_failed"),
                    tr("Solver failed to converge"),
                    QStringLiteral(""),
                    QStringLiteral(""));
    }
    // FreeCAD-CH (ops#1455, ops#1486): lines a recompute turned to a side that is a guess: named by
    // their constraints' numbers until they are accepted. All of them, on lines of their own where
    // they are many: the link accepts them all
    else if (!turned.empty()) {
        turnedOffered = true;
        constexpr std::size_t perLine = 5;
        QString numbers = QLatin1String(turned.size() < perLine ? "" : "\n");
        for (std::size_t i = 0; i < turned.size(); ++i) {
            if (i > 0) {
                numbers += QLatin1String(i % perLine == 0 ? ",\n" : ", ");
            }
            numbers += QString::number(turned[i] + 1);
        }
        signalSetUp(QStringLiteral("partially_redundant_constraints"),
                    tr("Lines turned, check constraints (%1):").arg(numbers) + QLatin1String(" "),
                    QStringLiteral("#turnedlines"),
                    tr("Accept"));
    }
    else if (dofs > 0) {
        signalSetUp(QStringLiteral("under_constrained"),
                    tr("Under-constrained:") + QLatin1String(" "),
                    QStringLiteral("#dofs"),
                    tr("%n Degrees of Freedom", "", dofs));
    }
    else {
        signalSetUp(
            QStringLiteral("fully_constrained"), tr("Fully constrained"), QString(), QString());
    }
}

void ViewProviderSketch::unsetEdit(int ModNum)
{
    if (ModNum != ViewProviderSketch::Default) {
        return PartGui::ViewProvider2DObject::unsetEdit(ModNum);
    }
    clearGlyphHover();  // FreeCAD-CH (ops#640 polish P1b)

    // FreeCAD-CH (ops#1392 B0): an edit left without a recompute (Cancel) shows the regions of
    // the saved InternalShape again, not those drawn from the edit's solved geometry
    regionsStale = false;
    regionsTimer.reset();
    if (regionsPreviewed) {
        regionsPreviewed = false;
        previewRegions.Nullify();
        setupCoinGeometry(getSketchObject()->InternalShape.getValue(),
                          pcSketchFaces,
                          Deviation.getValue(),
                          AngularDeflection.getValue());
    }

    if (dragAutoConstraintHandler) {
        dragAutoConstraintHandler->clear();
    }
    forgetAddedConstraint(*this);  // FreeCAD-CH (ops#640, rank 45)

    setGridEnabled(nullptr);
    auto gridnode = getGridNode();
    pcRoot->removeChild(gridnode);

    if (listener) {
        Gui::getMainWindow()->removeEventFilter(listener.get());
        listener.reset();
    }

    // FreeCAD-CH (ops#640, hands-on B5-5): the check taken when the edit started
    std::string cancelCheck;
    if (auto check = cancelChecks().find(this); check != cancelChecks().end()) {
        cancelCheck = std::move(check->second);
        cancelChecks().erase(check);
    }

    if (isInEditMode()) {
        if (sketchHandler) {
            deactivateHandler();
        }

        // FreeCAD-CH (ops#640, hands-on B5-5): Onshape's Cancel of a sketch edit leaves no
        // history entry, and Ctrl+Z then undoes the step before the edit. The edit's own
        // transactions are undone while its session is still open (Gui/Document.cpp), as the
        // sketch's Ctrl+Z steps them, its views still up; the Redo stack loses them. A new
        // sketch's Cancel removes it (TaskDlgEditSketch::removeNewSketch, its own step): the
        // restore below, as before. So is a Cancel the undo can't do exactly, or one the undo
        // didn't bring back to the edit's start (a change outside the transactions).
        bool cancelUndone = false;
        bool cancelChanged = false;
        if (editingCancelled && !cancelCheck.empty()) {
            const TaskDlgEditSketch* dlg = TaskDlgEditSketch::ofSketchView(this);
            if (dlg && !dlg->isNewSketch()) {
                const int undone = Gui::undoOpenSketchSession(getDocument()->getDocument());
                cancelUndone = undone >= 0 && cancelCheckOf(getSketchObject()) == cancelCheck;
                cancelChanged = undone > 0;
                if (cancelUndone && undone == 0) {
                    // nothing changed: touched only by the edit's own solve, as the restore does
                    getSketchObject()->purgeTouched();
                }
            }
        }

        // FreeCAD-CH (ops#1455): the Cancel's undo solved the sketch; its regions can't wait for
        // the pause, which would end after the edit
        redrawRegionsInEdit();
        regionsTimer.reset();

        editCoinManager = nullptr;
        snapManager = nullptr;
        preselection.reset();
        selection.reset();

        if (editingCancelled && !cancelUndone) {
            cancelChanged = cancelChanged
                || (!cancelCheck.empty() && cancelCheckOf(getSketchObject()) != cancelCheck);
            App::AutoTransaction trans(getDocument()->getDocument(), "Cancel sketch editing");
            // Restore the object as it was when edit is set.
            getObject()->restoreFromStream(sketchBackup);
            getSketchObject()->purgeTouched();
        }
        if (editingCancelled && cancelChanged) {
            // Onshape's toast "Sketch 2 has been canceled." (its Restore link: not here). The
            // close is followed by a few recomputes (the undo's, the dependents'), each ending
            // with the progress bar clearing the status message (SequencerBar::resetData), and
            // they land at no fixed time: a single show cleared by one of them was the flake of
            // TestSketchCancelGui. The text is shown again while they run down (2026-11-11).
            const QString text =
                tr("%1 has been canceled").arg(QString::fromUtf8(getObject()->Label.getValue()));
            for (const int delay : {0, 150, 400, 900}) {
                QTimer::singleShot(delay, Gui::getMainWindow(), [text]() {
                    Gui::getMainWindow()->showMessage(text, 5000);
                });
            }
        }
        if (!editingCancelled) {
            App::AutoTransaction trans(getDocument()->getDocument(), "Sketch recompute");
            try {
                // and update the sketch
                // getSketchObject()->getDocument()->recompute();
                Gui::Command::updateActive();
            }
            catch (...) {
            }
        }
    }

    // clear the selection and set the new/edited sketch(convenience)
    Gui::Selection().clearSelection();
    Gui::Selection().addSelection(editDocName.c_str(), editObjName.c_str(), editSubName.c_str());

    connectUndoDocument.disconnect();
    connectRedoDocument.disconnect();
    connectSolverUpdate.disconnect();
    connectConstraintAdded.disconnect();
    connectChangedObject.disconnect();

    unsetupActiveAndInEdit();

    // visibility automation
    try {
        QString cmdstr =
            QStringLiteral("ActiveSketch = App.getDocument('%1').getObject('%2')\n"
                                "tv = ActiveSketch.ViewObject.TempoVis\n"
                                "if tv:\n"
                                "  tv.restore()\n"
                                "ActiveSketch.ViewObject.TempoVis = None\n"
                                "del(tv)\n"
                                "del(ActiveSketch)\n")
                .arg(QString::fromLatin1(getDocument()->getDocument()->getName()),
                     QString::fromLatin1(getSketchObject()->getNameInDocument()));
        QByteArray cmdstr_bytearray = cmdstr.toLatin1();
        Gui::Command::runCommand(Gui::Command::Gui, cmdstr_bytearray);
    }
    catch (Base::PyException& e) {
        Base::Console().developerError(
            "ViewProviderSketch",
            "unsetEdit: visibility automation failed with an error: %s \n",
            e.what());
    }
}

void ViewProviderSketch::setEditViewer(Gui::View3DInventorViewer* viewer, int ModNum)
{
    if (ModNum != ViewProviderSketch::Default) {
        return PartGui::ViewProvider2DObject::setEditViewer(viewer, ModNum);
    }

    Base::PyGILStateLocker lock;
    // visibility automation: save camera
    if (!this->TempoVis.getValue().isNone()) {
        try {
            QString cmdstr =
                QStringLiteral(
                    "ActiveSketch = App.getDocument('%1').getObject('%2')\n"
                    "if ActiveSketch.ViewObject.RestoreCamera:\n"
                    "  ActiveSketch.ViewObject.TempoVis.saveCamera()\n"
                    "  if ActiveSketch.ViewObject.ForceOrtho:\n"
                    "    "
                    "ActiveSketch.ViewObject.Document.ActiveView.setCameraType('Orthographic')\n")
                    .arg(QString::fromLatin1(getDocument()->getDocument()->getName()),
                         QString::fromLatin1(getSketchObject()->getNameInDocument()));
            QByteArray cmdstr_bytearray = cmdstr.toLatin1();
            Gui::Command::runCommand(Gui::Command::Gui, cmdstr_bytearray);
        }
        catch (Base::PyException& e) {
            Base::Console().developerError(
                "ViewProviderSketch",
                "setEdit: visibility automation failed with an error: %s \n",
                e.what());
        }
    }

    auto editDoc = Gui::Application::Instance->editDocument([this](Gui::Document* editdoc) {
        return editdoc->getEditViewProvider() == this;
    });
    editDocName.clear();
    if (editDoc) {
        ViewProviderDocumentObject* parent = nullptr;
        editDoc->getInEdit(&parent, &editSubName);
        if (parent) {
            editDocName = editDoc->getDocument()->getName();
            editObjName = parent->getObject()->getNameInDocument();
        }
    }
    if (editDocName.empty()) {
        editDocName = getObject()->getDocument()->getName();
        editObjName = getObject()->getNameInDocument();
        editSubName.clear();
    }
    const char* dot = strrchr(editSubName.c_str(), '.');
    if (!dot)
        editSubName.clear();
    else
        editSubName.resize(dot - editSubName.c_str() + 1);

    Base::Placement plm = getEditingPlacement();
    Base::Rotation tmp(plm.getRotation());

    SbRotation rot((float)tmp[0], (float)tmp[1], (float)tmp[2], (float)tmp[3]);

    // Turning the view to the sketch is a preference, off by default: the view then doesn't
    // move at all on edit (no turn, no fit). Sketcher_ViewSketch turns it on demand.
    bool orientView = App::GetApplication()
                          .GetParameterGroupByPath(
                              "User parameter:BaseApp/Preferences/Mod/Sketcher/General")
                          ->GetBool("OrientViewOnEdit", false);
    if (orientView) {
        // Will the sketch be visible from the new position (#0000957)?
        //
        SoCamera* camera = viewer->getSoRenderManager()->getCamera();
        SbVec3f curdir;// current view direction
        camera->orientation.getValue().multVec(SbVec3f(0, 0, -1), curdir);
        SbVec3f plnpos = Base::convertTo<SbVec3f>(plm.getPosition());
        camera->position.setValue(plnpos - camera->focalDistance.getValue() * curdir);
        viewer->setCameraOrientation(rot);
        if (getSketchObject()->Geometry.getSize() > 0
            || getSketchObject()->ExternalGeometry.getSize() > 0) {
            std::vector<App::SubObjectT> objs;
            objs.emplace_back(getObject(), "");
            viewer->viewObjects(objs);
        }
    }

    viewer->setEditing(true);
    // FreeCAD-CH (ops#634): model edges and vertices can be picked before a constraint command
    setModelPicking(viewer, true);

    viewer->addGraphicsItem(rubberband.get());
    rubberband->setViewer(viewer);

    viewer->setupEditingRoot();

    auto *camSensorData = new VPRender {this, viewer->getSoRenderManager()};
    cameraSensor.setData(camSensorData);
    cameraSensor.setDeleteCallback(&ViewProviderSketch::camSensDeleteCB, camSensorData);
    cameraSensor.attach(viewer->getCamera());

    // The axes' length, the grid and the viewing side follow the camera. Without
    // OrientViewOnEdit the camera may not change until the user moves the view, so
    // set them for the current camera now (ops#145).
    if (auto* camera = viewer->getSoRenderManager()->getCamera()) {
        onCameraChanged(camera);
    }

    blockContextMenu = false;

    if (auto* window = viewer->window()->windowHandle()) {
        screenChangeConnection = QObject::connect(window, &QWindow::screenChanged, [this](QScreen*) {
            if (isInEditMode() && editCoinManager) {
                editCoinManager->updateElementSizeParameters();
                draw();
            }
        });
    }
}

void ViewProviderSketch::unsetEditViewer(Gui::View3DInventorViewer* viewer)
{
    if (getEditingMode() != ViewProviderSketch::Default) {
        return PartGui::ViewProvider2DObject::unsetEditViewer(viewer);
    }

    auto dataPtr = static_cast<VPRender*>(cameraSensor.getData());
    delete dataPtr;
    cameraSensor.setData(nullptr);
    cameraSensor.setDeleteCallback(nullptr, nullptr);
    cameraSensor.detach();

    viewer->removeGraphicsItem(rubberband.get());
    viewer->setEditing(false);
    setModelPicking(viewer, false);
    viewer->setSelectionEnabled(true);

    blockContextMenu = false;

    QObject::disconnect(screenChangeConnection);
}

void ViewProviderSketch::camSensDeleteCB(void* data, SoSensor *s)
{
    auto *proxyVPrdr = static_cast<VPRender*>(data);
    if (!proxyVPrdr)
        return;

    // The camera object the observer was attached to is gone, try to re-attach the sensor
    // to the new camera.
    // This happens i.e. when the user switches the camera type from orthographic to
    // perspective.
    SoCamera *camera = proxyVPrdr->renderMgr->getCamera();
    if (camera) {
        static_cast<SoNodeSensor *>(s)->attach(camera);
    }
}

void ViewProviderSketch::camSensCB(void* data, SoSensor*)
{
    VPRender* proxyVPrdr = static_cast<VPRender*>(data);
    if (!proxyVPrdr)
        return;

    auto vp = proxyVPrdr->vp;
    auto cam = proxyVPrdr->renderMgr->getCamera();

    if (cam == nullptr)
        Base::Console().developerWarning("ViewProviderSketch", "Camera is nullptr!\n");
    else
        vp->onCameraChanged(cam);
}

void ViewProviderSketch::onCameraChanged(SoCamera* cam)
{
    auto rotSk = Base::Rotation(getDocument()->getEditingTransform());// sketch orientation
    auto rotc = cam->orientation.getValue().getValue();
    auto rotCam =
        Base::Rotation(rotc[0],
                       rotc[1],
                       rotc[2],
                       rotc[3]);// camera orientation (needed because float to double conversion)

    // Is camera in the same hemisphere as positive sketch normal ?
    auto orientation = (rotCam.invert() * rotSk).multVec(Base::Vector3d(0, 0, 1));
    auto tmpFactor = orientation.z < 0 ? -1 : 1;

    if (tmpFactor != viewOrientationFactor) {// redraw only if viewing side changed
        Base::Console().log("Switching side, now %s, redrawing\n",
                            tmpFactor < 0 ? "back" : "front");
        viewOrientationFactor = tmpFactor;
        draw();

        QString cmdStr = QStringLiteral("ActiveSketch.ViewObject.TempoVis.sketchClipPlane("
                                        "ActiveSketch, Gui.ActiveDocument, ActiveSketch.ViewObject.SectionView, %1)\n")
                             .arg(tmpFactor < 0 ? QLatin1String("True") : QLatin1String("False"));
        Base::Interpreter().runStringObject(cmdStr.toLatin1());
    }

    // Stretch the axes to cover the whole viewport.
    Gui::View3DInventor* view = qobject_cast<Gui::View3DInventor*>(this->getActiveView());
    if (view) {
        Base::Placement plc = getEditingPlacement();
        const Base::BoundBox2d vpBBox = view->getViewer()
                ->getViewportOnXYPlaneOfPlacement(plc);
        editCoinManager->updateAxesLength(vpBBox);
    }

    drawGrid(true);
}

int ViewProviderSketch::getPreselectPoint() const
{
    if (isInEditMode())
        return preselection.PreselectPoint;
    return -1;
}

int ViewProviderSketch::getPreselectCurve() const
{
    if (isInEditMode())
        return preselection.PreselectCurve;
    return -1;
}

int ViewProviderSketch::getPreselectCross() const
{
    // TODO: This function spreads over several files. It should be refactored into something less
    // "numeric" at a second stage.
    if (isInEditMode())
        return static_cast<int>(preselection.PreselectCross);
    return -1;
}

Sketcher::SketchObject* ViewProviderSketch::getSketchObject() const
{
    return dynamic_cast<Sketcher::SketchObject*>(pcObject);
}

const Sketcher::Sketch& ViewProviderSketch::getSolvedSketch() const
{
    return const_cast<const Sketcher::SketchObject*>(getSketchObject())->getSolvedSketch();
}

void ViewProviderSketch::deleteSelected()
{
    std::vector<Gui::SelectionObject> selection;
    selection = Gui::Selection().getSelectionEx(nullptr, Sketcher::SketchObject::getClassTypeId());

    // only one sketch with its subelements are allowed to be selected
    if (selection.size() != 1) {
        Base::Console().developerWarning(
            "ViewProviderSketch",
            "Delete: Selection not restricted to one sketch and its subelements\n");
        return;
    }

    // get the needed lists and objects
    const std::vector<std::string>& SubNames = selection[0].getSubNames();

    if (!SubNames.empty()) {
        App::Document* doc = getSketchObject()->getDocument();

        doc->openTransaction("Delete sketch geometry");

        onDelete(SubNames);

        doc->commitTransaction();
    }
}

bool ViewProviderSketch::onDelete(const std::vector<std::string>& subList)
{
    if (isInEditMode()) {
        std::vector<std::string> SubNames = subList;

        Gui::Selection().clearSelection();
        resetPreselectPoint();

        const auto& constraints = getSketchObject()->Constraints.getValues();

        // FreeCAD-CH (ops#1455): the points Trim left that this deletion may leave with nothing on them
        const std::set<long> usedTrimPoints = getSketchObject()->getUsedTrimPointIds();

        std::set<int> delInternalGeometries, delExternalGeometries, delCoincidents, delConstraints;
        // go through the selected subelements
        for (std::vector<std::string>::const_iterator it = SubNames.begin(); it != SubNames.end();
             ++it) {
            if (it->size() > 4 && it->substr(0, 4) == "Edge") {
                int GeoId = std::atoi(it->substr(4, 4000).c_str()) - 1;
                if (GeoId >= 0) {
                    delInternalGeometries.insert(GeoId);

                    // Handle group deletion
                    for (const auto* c : constraints) {
                        if ((c->Type == Sketcher::Text || c->Type == Sketcher::Group)
                            && c->hasElement(0) && c->getGeoId(0) == GeoId) {
                            // This is a group handle. Add all members to the delete list.
                            for (int j = 1; c->hasElement(j); ++j) {
                                delInternalGeometries.insert(c->getGeoId(j));
                            }
                            break; // A geo can only be a handle for one constraint.
                        }
                    }
                }
                else
                    delExternalGeometries.insert(Sketcher::GeoEnum::RefExt - GeoId);
            }
            else if (it->size() > 12 && it->substr(0, 12) == "ExternalEdge") {
                int GeoId = std::atoi(it->substr(12, 4000).c_str()) - 1;
                delExternalGeometries.insert(GeoId);
            }
            else if (it->size() > 6 && it->substr(0, 6) == "Vertex") {
                int VtId = std::atoi(it->substr(6, 4000).c_str()) - 1;
                int GeoId;
                Sketcher::PointPos PosId;
                getSketchObject()->getGeoVertexIndex(VtId, GeoId, PosId);
                if (getSketchObject()->getGeometry(GeoId)->is<Part::GeomPoint>()) {
                    if (GeoId >= 0)
                        delInternalGeometries.insert(GeoId);
                    else
                        delExternalGeometries.insert(Sketcher::GeoEnum::RefExt - GeoId);
                }
                else
                    delCoincidents.insert(VtId);
            }
            else if (*it == "RootPoint") {
                delCoincidents.insert(Sketcher::GeoEnum::RtPnt);
            }
            else if (it->size() > 10 && it->substr(0, 10) == "Constraint") {
                int ConstrId = Sketcher::PropertyConstraintList::getIndexFromConstraintName(*it);
                delConstraints.insert(ConstrId);
            }
        }

        // FreeCAD-CH (ops#640): a constraint on the deleted geometries alone (a line's own length
        // or horizontal distance) goes with them, as in Onshape. delGeometries would move it onto
        // the coincident neighbours' points, a dimension the user believes deleted (blind test F14).
        for (int i = 0; i < static_cast<int>(constraints.size()); ++i) {
            const Sketcher::Constraint* constraint = constraints[i];
            if (constraint->Type == Sketcher::InternalAlignment) {
                continue;
            }
            bool onDeleted = false;
            bool onOthers = false;
            for (std::size_t j = 0; constraint->hasElement(j); ++j) {
                int geoId = constraint->getGeoId(j);
                if (geoId == GeoEnum::GeoUndef) {
                    continue;
                }
                (delInternalGeometries.count(geoId) ? onDeleted : onOthers) = true;
            }
            if (onDeleted && !onOthers) {
                delConstraints.insert(i);
            }
        }

        // We stored the vertices, but is there really a coincident constraint? Check
        const std::vector<Sketcher::Constraint*>& vals = getSketchObject()->Constraints.getValues();

        std::set<int>::const_reverse_iterator rit;

        for (rit = delConstraints.rbegin(); rit != delConstraints.rend(); ++rit) {
            try {
                Gui::cmdAppObjectArgs(getObject(), "delConstraint(%d, True)", *rit);
            }
            catch (const Base::Exception& e) {
                Base::Console().developerError("ViewProviderSketch", "%s\n", e.what());
            }
        }

        for (rit = delCoincidents.rbegin(); rit != delCoincidents.rend(); ++rit) {
            int GeoId;
            PointPos PosId;

            if (*rit == GeoEnum::RtPnt) {// RootPoint
                GeoId = Sketcher::GeoEnum::RtPnt;
                PosId = Sketcher::PointPos::start;
            }
            else {
                getSketchObject()->getGeoVertexIndex(*rit, GeoId, PosId);
            }

            if (GeoId != GeoEnum::GeoUndef) {
                for (std::vector<Sketcher::Constraint*>::const_iterator it = vals.begin();
                     it != vals.end();
                     ++it) {
                    if (((*it)->Type == Sketcher::Coincident)
                        && (((*it)->First == GeoId && (*it)->FirstPos == PosId)
                            || ((*it)->Second == GeoId && (*it)->SecondPos == PosId))) {
                        try {
                            Gui::cmdAppObjectArgs(
                                getObject(), "delConstraintOnPoint(%d,%d)", GeoId, (int)PosId);
                        }
                        catch (const Base::Exception& e) {
                            Base::Console().developerError("ViewProviderSketch", "%s\n", e.what());
                        }
                        break;
                    }
                }
            }
        }

        if (!delInternalGeometries.empty()) {
            std::stringstream stream;

            // NOTE: SketchObject delGeometries will sort the array, so filling it here with a
            // reverse iterator would lead to the worst case scenario for sorting.
            auto endit = std::prev(delInternalGeometries.end());
            for (auto it = delInternalGeometries.begin(); it != endit; ++it) {
                stream << *it << ",";
            }

            stream << *endit;

            try {
                Gui::cmdAppObjectArgs(getObject(), "delGeometries([%s], True)", stream.str().c_str());
            }
            catch (const Base::Exception& e) {
                Base::Console().developerError("ViewProviderSketch", "%s\n", e.what());
            }

            stream.str(std::string());
        }

        if (!delExternalGeometries.empty()) {
            std::stringstream stream;
            auto endit = std::prev(delExternalGeometries.end());
            for (auto it = delExternalGeometries.begin(); it != endit; ++it) {
                stream << *it << ",";
            }
            stream << *endit;

            try {
                Gui::cmdAppObjectArgs(getObject(), "delExternals([%s])", stream.str().c_str());
            }
            catch (const Base::Exception& e) {
                Base::Console().developerError("ViewProviderSketch", "%s\n", e.what());
            }
        }

        // FreeCAD-CH (ops#1455): a point Trim left goes with the last constraint on it
        try {
            SketcherGui::deleteLooseTrimPoints(getSketchObject(), usedTrimPoints);
        }
        catch (const Base::Exception& e) {
            Base::Console().developerError("ViewProviderSketch", "%s\n", e.what());
        }

        // FreeCAD-CH (ops#634): a constraint's helper (a model pick's link) goes with its last
        // constraint, in the deletion's transaction, as in Onshape, where nothing is left
        if (!getSketchObject()->unusedImplicitExternals().empty()) {
            try {
                Gui::cmdAppObjectArgs(getObject(), "delUnusedImplicitExternals()");
            }
            catch (const Base::Exception& e) {
                Base::Console().developerError("ViewProviderSketch", "%s\n", e.what());
            }
        }

        int ret = getSketchObject()->solve();

        if (ret != 0) {
            // if the sketched could not be solved, we first redraw to update the UI geometry as
            // onChanged did not update it.
            UpdateSolverInformation();
            draw(false, true);

            signalConstraintsChanged();
            signalElementsChanged();
        }

        // Notes on solving and recomputing:
        //
        // This function is generally called from StdCmdDelete::activated
        // Since 2015-05-03 that function includes a recompute at the end.

        // Since December 2018, the function is no longer called from StdCmdDelete::activated,
        // as there is an event filter installed that intercepts the del key event. So now we do
        // need to tidy up after ourselves again.

        if (viewProviderParameters.autoRecompute) {
            Gui::Command::updateActive();
        }
        else {
            editCoinManager->drawConstraintIcons();
            this->updateColor();
        }

        // if in edit not delete the object
        return false;
    }
    // if not in edit delete the whole object
    return PartGui::ViewProviderPart::onDelete(subList);
}

bool ViewProviderSketch::hasGeometryFlaggedMissing() const
{
    const auto& externalGeometry = getSketchObject()->ExternalGeo.getValues();
    return std::ranges::any_of(externalGeometry, [](const Part::Geometry* geometry) {
        return ExternalGeometryFacade::getFacade(geometry)->testFlag(
            ExternalGeometryExtension::Missing);
    });
}

bool ViewProviderSketch::hasMissingExternalGeometry() const
{
    return hasGeometryFlaggedMissing() || !brokenExternalLinks().isEmpty();
}

// FreeCAD-CH (ops#144): a sketch whose external reference is gone fails before its external
// geometry is rebuilt (ops#72; in solver documents the recompute check), so no geometry is
// flagged Missing. The link keeps the missing element's name instead ("?Edge2").
QStringList ViewProviderSketch::brokenExternalLinks() const
{
    QStringList broken;
    const auto& link = getSketchObject()->ExternalGeometry;
    const auto& objects = link.getValues();
    const auto subs = link.getSubValues(false);
    for (std::size_t i = 0; i < objects.size() && i < subs.size(); ++i) {
        if (!objects[i] || !Data::hasMissingElement(subs[i].c_str())) {
            continue;
        }
        std::string element = subs[i];
        element.erase(0, element.find_last_of('.') + 1);
        element.erase(0, std::strlen(Data::MISSING_PREFIX));
        broken << QStringLiteral("%1.%2").arg(
            QString::fromUtf8(objects[i]->Label.getValue()),
            QString::fromStdString(element)
        );
    }
    return broken;
}

QString ViewProviderSketch::getToolTip() const
{
    // the links are walked once per hover (ops#161)
    const QStringList broken = brokenExternalLinks();
    if (broken.isEmpty()) {
        return hasGeometryFlaggedMissing() ? tr("Missing external geometry") : QString();
    }
    // The names are the elements' old names: the source may have another Edge7 now (ops#161)
    return tr("Missing external geometry, by old element name: %1")
        .arg(broken.join(QStringLiteral(", ")));
}

QIcon ViewProviderSketch::mergeColorfulOverlayIcons(const QIcon& orig) const
{
    QIcon mergedicon = orig;

    if (hasMissingExternalGeometry()) {
        static QPixmap warning(Gui::BitmapFactory().pixmapFromSvg("Warning", QSize(10, 10)));
        mergedicon = Gui::BitmapFactoryInst::mergePixmap(
            mergedicon, warning, Gui::BitmapFactoryInst::TopRight);
    }

    if (!getSketchObject()->FullyConstrained.getValue()) {
        static QPixmap px(Gui::BitmapFactory().pixmapFromSvg("Sketcher_NotFullyConstrained", QSize(10, 10)));
        mergedicon = Gui::BitmapFactoryInst::mergePixmap(
            mergedicon, px, Gui::BitmapFactoryInst::BottomRight);
    }

    return Gui::ViewProvider::mergeColorfulOverlayIcons(mergedicon);
}

void ViewProviderSketch::slotToolWidgetChanged(QWidget* newwidget)
{
    if (sketchHandler)
        sketchHandler->toolWidgetChanged(newwidget);
}

/*************************** functions ViewProviderSketch offers to friends such as
 * DrawHandlerSketch ************************/

void ViewProviderSketch::setConstraintSelectability(bool enabled /*= true*/)
{
    editCoinManager->setConstraintSelectability(enabled);
}

void ViewProviderSketch::setOriginPointMarker(bool hollow)
{
    editCoinManager->setOriginPointMarker(hollow);
}

void ViewProviderSketch::setPositionText(const Base::Vector2d& Pos, const SbString& text)
{
    editCoinManager->setPositionText(Pos, text);
}

void ViewProviderSketch::setPositionText(const Base::Vector2d& Pos)
{
    editCoinManager->setPositionText(Pos);
}

void ViewProviderSketch::resetPositionText()
{
    editCoinManager->resetPositionText();
}

void ViewProviderSketch::setPreselectPoint(int PreselectPoint)
{
    preselection.PreselectPoint = PreselectPoint;
    preselection.PreselectCurve = Preselection::InvalidCurve;
    preselection.PreselectCross = Preselection::Axes::None;
    ;
    preselection.PreselectConstraintSet.clear();
}

void ViewProviderSketch::setPreselectRootPoint()
{
    preselection.PreselectPoint = Preselection::InvalidPoint;
    preselection.PreselectCurve = Preselection::InvalidCurve;
    preselection.PreselectCross = Preselection::Axes::RootPoint;
    preselection.PreselectConstraintSet.clear();
}


void ViewProviderSketch::resetPreselectPoint()
{
    preselection.PreselectPoint = Preselection::InvalidPoint;
    preselection.PreselectCurve = Preselection::InvalidCurve;
    preselection.PreselectCross = Preselection::Axes::None;
    ;
    preselection.PreselectConstraintSet.clear();
}

void ViewProviderSketch::addSelectPoint(int SelectPoint)
{
    selection.SelPointSet.insert(SelectPoint);
}

void ViewProviderSketch::removeSelectPoint(int SelectPoint)
{
    selection.SelPointSet.erase(SelectPoint);
}

void ViewProviderSketch::clearSelectPoints()
{
    selection.SelPointSet.clear();
}

bool ViewProviderSketch::isSelected(const std::string& subNameSuffix) const
{
    return Gui::Selection().isSelected(
        editDocName.c_str(), editObjName.c_str(), (editSubName + getSketchObject()->convertSubName(subNameSuffix)).c_str());
}

void ViewProviderSketch::rmvSelection(const std::string& subNameSuffix)
{
    Gui::Selection().rmvSelection(
        editDocName.c_str(), editObjName.c_str(), (editSubName + getSketchObject()->convertSubName(subNameSuffix)).c_str());
}

bool ViewProviderSketch::addSelection(const std::string& subNameSuffix, float x, float y, float z)
{
    return Gui::Selection().addSelection(
        editDocName.c_str(), editObjName.c_str(), (editSubName + getSketchObject()->convertSubName(subNameSuffix)).c_str(), x, y, z);
}

bool ViewProviderSketch::addSelection2(const std::string& subNameSuffix, float x, float y, float z)
{
    return Gui::Selection().addSelection2(
        editDocName.c_str(),
        editObjName.c_str(),
        (editSubName + getSketchObject()->convertSubName(subNameSuffix)).c_str(),
        x,
        y,
        z);
}

bool ViewProviderSketch::setPreselect(const std::string& subNameSuffix, float x, float y, float z)
{
    return Gui::Selection().setPreselect(
        editDocName.c_str(), editObjName.c_str(), (editSubName + subNameSuffix).c_str(), x, y, z);
}

/*************************** private functions to decouple Attorneys and Clients
 * ********************************************/

// Establishes a private collaboration interface with EditModeCoinManager to perform
// EditModeCoinManager tasks, while abstracting EditModeCoinManager from the specific
// ViewProviderSketch implementation, while allowing ViewProviderSketch to fully delegate coin
// management.

const std::vector<Sketcher::Constraint*> ViewProviderSketch::getConstraints() const
{
    return getSketchObject()->Constraints.getValues();
}

Sketcher::Constraint* ViewProviderSketch::getConstraint(int constid) const
{
    Sketcher::SketchObject* obj = getSketchObject();
    const std::vector<Sketcher::Constraint*>& constrlist = obj->Constraints.getValues();
    if (constid >= 0 || constid < int(constrlist.size())) {
        return constrlist[constid];
    }

    return nullptr;
}

bool ViewProviderSketch::isConstraintActiveInSketch(const Sketcher::Constraint* cstr) const
{
    return getSketchObject()->isConstraintActiveInSketch(cstr);
}

const GeoList ViewProviderSketch::getGeoList() const
{
    const std::vector<Part::Geometry*> tempGeo =
        getSketchObject()->getCompleteGeometry();// without memory allocation

    int intGeoCount = getSketchObject()->getHighestCurveIndex() + 1;

    auto geolist = GeoList::getGeoListModel(std::move(tempGeo), intGeoCount);

    return geolist;
}

bool ViewProviderSketch::constraintHasExpression(int constrid) const
{
    return getSketchObject()->constraintHasExpression(constrid);
}

std::unique_ptr<SoRayPickAction> ViewProviderSketch::getRayPickAction() const
{
    assert(isInEditMode());
    Gui::MDIView* mdi =
        Gui::Application::Instance->editViewOfNode(editCoinManager->getRootEditNode());
    if (!(mdi && mdi->isDerivedFrom<Gui::View3DInventor>()))
        return nullptr;
    Gui::View3DInventorViewer* viewer = static_cast<Gui::View3DInventor*>(mdi)->getViewer();

    return std::make_unique<SoRayPickAction>(viewer->getSoRenderManager()->getViewportRegion());
}

SbVec2f ViewProviderSketch::getScreenCoordinates(SbVec2f sketchcoordinates) const
{
    return getScreenCoordinates(SbVec3f(sketchcoordinates[0], sketchcoordinates[1], 0.0f));
}

SbVec2f ViewProviderSketch::getScreenCoordinates(SbVec3f sketchcoordinates) const
{
    Base::Placement sketchPlacement = getEditingPlacement();
    Base::Vector3d sketchPos(sketchPlacement.getPosition());
    Base::Rotation sketchRot(sketchPlacement.getRotation());

    // get global coordinates from sketcher coordinates
    Base::Vector3d pos(sketchcoordinates[0], sketchcoordinates[1], sketchcoordinates[2]);
    sketchRot.multVec(pos, pos);
    pos = pos + sketchPos;

    Gui::MDIView* mdi = this->getActiveView();
    Gui::View3DInventor* view = qobject_cast<Gui::View3DInventor*>(mdi);
    if (!view || !isInEditMode())
        return SbVec2f(0, 0);

    Gui::View3DInventorViewer* viewer = view->getViewer();
    if (!viewer || !viewer->getSoRenderManager() || !viewer->getSoRenderManager()->getCamera()) {
        return SbVec2f(0, 0);
    }

    SbVec2s viewportPoint = viewer->getPointOnViewport(Base::convertTo<SbVec3f>(pos));
    return SbVec2f(static_cast<float>(viewportPoint[0]), static_cast<float>(viewportPoint[1]));
}

QFont ViewProviderSketch::getApplicationFont() const
{
    return QApplication::font();
}

int ViewProviderSketch::defaultFontSizePixels() const
{
    QFontMetricsF metrics(QApplication::font());
    return static_cast<int>(metrics.height());
}

qreal ViewProviderSketch::getDevicePixelRatio() const
{
    if (auto activeView = qobject_cast<Gui::View3DInventor*>(this->getActiveView())) {
        auto glWidget = activeView->getViewer()->getGLWidget();
        return glWidget->devicePixelRatio();
    }

    return QApplication::primaryScreen()->devicePixelRatio();
}

int ViewProviderSketch::getApplicationLogicalDPIX() const
{
    return int(QApplication::primaryScreen()->logicalDotsPerInchX());
}

int ViewProviderSketch::getViewOrientationFactor() const
{
    return viewOrientationFactor;
}

double ViewProviderSketch::getRotation(SbVec3f pos0, SbVec3f pos1) const
{
    double x0, y0, x1, y1;

    Gui::MDIView* mdi =
        Gui::Application::Instance->editViewOfNode(editCoinManager->getRootEditNode());
    if (!(mdi && mdi->isDerivedFrom<Gui::View3DInventor>()))
        return 0;
    Gui::View3DInventorViewer* viewer = static_cast<Gui::View3DInventor*>(mdi)->getViewer();
    SoCamera* pCam = viewer->getSoRenderManager()->getCamera();
    if (!pCam)
        return 0;

    SbViewVolume vol = pCam->getViewVolume();
    if (!getCoordsOnSketchPlane(pos0, vol.getProjectionDirection(), x0, y0)
        || !getCoordsOnSketchPlane(pos1, vol.getProjectionDirection(), x1, y1)) {
        return 0;
    }

    return Base::toDegrees(-atan2((y1 - y0), (x1 - x0)));
}


GeoListFacade ViewProviderSketch::getGeoListFacade() const
{
    return getSketchObject()->getGeoListFacade();
}

SolverMarks ViewProviderSketch::solverMarks() const
{
    const Sketcher::SketchObject* sketch = getSketchObject();
    const int count = sketch->Constraints.getSize();
    SolverMarks marks;
    auto add = [count](std::set<int>& to, const std::vector<int>& numbers) {
        for (int number : numbers) {  // 1-based
            if (number >= 1 && number <= count) {
                to.insert(number - 1);
            }
        }
    };
    // the App's own record: the solver's skip set is cleared by a later setUpSketch, and the
    // solver status is 0 after a solve the App then refused (a repeat that does not hold)
    for (int index : sketch->getLastNotApplied()) {
        if (index >= 0 && index < count) {
            marks.notApplied.insert(index);
        }
    }
    std::set<int> redundant;
    add(redundant, sketch->getLastRedundant());
    marks.quietRepeats = sketch->getLastSolveAccepted()
        && std::ranges::none_of(redundant, [&](int index) {
               return marks.notApplied.contains(index);
           });
    add(marks.conflicting, sketch->getLastConflicting());
    marks.red = marks.conflicting;
    add(marks.red, sketch->getLastMalformedConstraints());
    if (!marks.quietRepeats) {
        marks.red.insert(redundant.begin(), redundant.end());
    }
    marks.conflicts = marks.conflicting;
    for (int index : redundant) {
        if (marks.notApplied.contains(index)) {
            marks.conflicts.insert(index);
        }
    }
    return marks;
}

bool ViewProviderSketch::fitViewToConstraints(const std::set<int>& indices)
{
    auto* view = qobject_cast<Gui::View3DInventor*>(getActiveView());
    if (!view) {
        return false;
    }
    Gui::View3DInventorViewer* viewer = view->getViewer();
    const Sketcher::SketchObject* sketch = getSketchObject();
    const auto& constraints = sketch->Constraints.getValues();
    std::set<int> geoIds;
    for (int index : indices) {
        if (index < 0 || index >= static_cast<int>(constraints.size())) {
            continue;
        }
        for (int geoId : {constraints[index]->First, constraints[index]->Second, constraints[index]->Third}) {
            if (geoId >= 0) {
                geoIds.insert(geoId);
            }
        }
    }
    Base::BoundBox3d box;
    for (int geoId : geoIds) {
        if (const Part::Geometry* geometry = sketch->getGeometry(geoId)) {
            box.Add(Part::TopoShape(geometry->toShape()).getBoundBox());
        }
    }
    if (!box.IsValid()) {
        return false;
    }
    const Base::Placement placement = getEditingPlacement();
    SoCamera* camera = viewer->getSoRenderManager()->getCamera();
    if (!camera) {
        return false;
    }
    const float aspect = viewer->getSoRenderManager()->getViewportRegion().getViewportAspectRatio();
    // in float, normalised to the view (the viewer's pixel projection is a short and wraps far
    // off screen); a point behind a perspective camera counts as outside
    SbViewVolume volume = camera->getViewVolume(aspect);
    if (aspect < 1.0F) {  // as drawn: see View3DInventorViewer::getPointOnViewport (ops#1580)
        volume.scale(1.0F / aspect);
    }
    SbVec3f direction;
    camera->orientation.getValue().multVec(SbVec3f(0, 0, -1), direction);
    const SbVec3f eye = camera->position.getValue();
    const bool perspective = volume.getProjectionType() == SbViewVolume::PERSPECTIVE;
    SbBox3f world;
    bool outside = false;
    for (int corner = 0; corner < 8; ++corner) {
        Base::Vector3d point;
        placement.multVec(box.CalcPoint(static_cast<unsigned short>(corner)), point);
        const SbVec3f at(static_cast<float>(point.x), static_cast<float>(point.y), static_cast<float>(point.z));
        world.extendBy(at);
        SbVec3f screen;
        volume.projectToScreen(at, screen);
        const bool behind = perspective && (at - eye).dot(direction) <= 0.0f;
        outside = outside || behind || screen[0] < 0.0f || screen[0] > 1.0f || screen[1] < 0.0f
            || screen[1] > 1.0f;
    }
    if (!outside) {
        return false;
    }
    const SbVec3f centre = world.getCenter();
    if ((world.getMax() - world.getMin()).length() <= 0.0f) {
        // a point: centred, the zoom kept
        camera->position.setValue(centre - direction * camera->focalDistance.getValue());
    }
    else {
        // a margin of 10 % on each side: the box grown about its centre (viewBoundingBox fits
        // the box's bounding sphere; its slack moves only the clipping planes)
        const SbVec3f half = (world.getMax() - world.getMin()) * 0.5f * 1.2f;
        camera->viewBoundingBox(SbBox3f(centre - half, centre + half), aspect, 1.0f);
    }
    viewer->redraw();
    return true;
}

bool ViewProviderSketch::isSketchInvalid() const
{
    // FreeCAD-CH (ops#1455 PR 4, 1c): under Onshape's keymap repeats that hold are no fault
    const bool redundancyCounts = getSketchObject()->getLastHasRedundancies()
        && !(Gui::ForkKeymap::isOnshape() && solverMarks().quietRepeats);
    bool sketchinvalid = redundancyCounts
        || getSketchObject()->getLastHasConflicts()
        || getSketchObject()->getLastHasMalformedConstraints();
    return sketchinvalid;
}

bool ViewProviderSketch::isSketchFullyConstrained() const
{
    return getSketchObject()->FullyConstrained.getValue();
}

bool ViewProviderSketch::haveConstraintsInvalidGeometry() const
{
    return getSketchObject()->Constraints.hasInvalidGeometry();
}

void ViewProviderSketch::addNodeToRoot(SoSeparator* node)
{
    pcRoot->addChild(node);
}

void ViewProviderSketch::removeNodeFromRoot(SoSeparator* node)
{
    pcRoot->removeChild(node);
}

bool ViewProviderSketch::isConstraintPreselected(int constraintId) const
{
    return preselection.PreselectConstraintSet.count(constraintId);
}

bool ViewProviderSketch::isPointSelected(int pointId) const
{
    return selection.SelPointSet.find(pointId) != selection.SelPointSet.end();
}

bool ViewProviderSketch::isCurveSelected(int curveId) const
{
    return selection.SelCurvSet.find(curveId) != selection.SelCurvSet.end();
}

bool ViewProviderSketch::isCurveRegionHovered(int curveId) const
{
    return hoveredRegionCurves.count(curveId) > 0;
}

bool ViewProviderSketch::isConstraintSelected(int constraintId) const
{
    return selection.SelConstraintSet.find(constraintId) != selection.SelConstraintSet.end();
}

void ViewProviderSketch::executeOnSelectionPointSet(
    std::function<void(const int)>&& operation) const
{
    for (const auto v : selection.SelPointSet)
        operation(v);
}

bool ViewProviderSketch::isInEditMode() const
{
    return editCoinManager != nullptr;
}
void ViewProviderSketch::generateContextMenu(const Gui::View3DInventorViewer* viewer)
{
    if (blockContextMenu) return;

    int selectedEdges = 0;
    int selectedLines = 0;
    int selectedConics = 0;
    int selectedPoints = 0;
    int selectedConstraints = 0;
    int selectedBsplines = 0;
    int selectedBsplineKnots = 0;
    int selectedOrigin = 0;
    int selectedEndPoints = 0;
    bool onlyOrigin = false;

    Gui::MenuItem menu;
    menu.setCommand("Sketcher Context");

    std::vector<Gui::SelectionObject> selection =
        Gui::Selection().getSelectionEx(0, Sketcher::SketchObject::getClassTypeId());

    // if something is selected, count different elements in the current selection
    if (selection.size() > 0) {
        const std::vector<std::string> SubNames = selection[0].getSubNames();
        const Sketcher::SketchObject* obj;
        bool shouldAddChangeConstraintValue = false;
        if (selection[0].getObject()->isDerivedFrom<Sketcher::SketchObject>()) {
            obj = static_cast<Sketcher::SketchObject*>(selection[0].getObject());
            for (auto& name : SubNames) {
                int geoId = std::atoi(name.substr(4, 4000).c_str()) - 1;
                const Part::Geometry* geo = getSketchObject()->getGeometry(geoId);
                if (name.substr(0, 4) == "Edge" || name.substr(0, 12) == "ExternalEdge") {
                    ++selectedEdges;

                    if (geoId >= 0) {
                        if (isLineSegment(*geo)) {
                            ++selectedLines;
                        }
                        else if (geo->is<Part::GeomBSplineCurve>()) {
                            ++selectedBsplines;
                        }
                        else {
                            ++selectedConics;
                        }
                    }
                }
                else if (name.substr(0, 4) == "Vert") {
                    ++selectedPoints;
                    Sketcher::PointPos posId;
                    getIdsFromName(name, obj, geoId, posId);
                    if (isBsplineKnotOrEndPoint(obj, geoId, posId)) {
                        ++selectedBsplineKnots;
                    }

                    ++selectedEndPoints;
                }
                else if (name.substr(0, 4) == "Cons") {
                    if (selectedConstraints == 0) {
                        int ConstrId = Sketcher::PropertyConstraintList::getIndexFromConstraintName(name);
                        const Constraint *constraint = obj->Constraints[ConstrId];
                        shouldAddChangeConstraintValue = constraint->isDimensional();
                    }
                    else {
                        shouldAddChangeConstraintValue = false;
                    }
                    ++selectedConstraints;
                }
                else if (name.substr(2, 5) == "Axis") {
                    ++selectedEdges;
                    ++selectedLines;
                    ++selectedOrigin;
                }
                else if (name.substr(0, 4) == "Root") {
                    ++selectedPoints;
                    ++selectedOrigin;
                }
            }
        }
        if (selectedPoints + selectedEdges == selectedOrigin) {
            onlyOrigin = true;
        }
        // build context menu items depending on the selection
        if (selectedBsplines > 0 && selectedBsplines == selectedEdges && selectedPoints == 0
            && !onlyOrigin) {
            menu << "Sketcher_BSplineInsertKnot"
                 << "Sketcher_BSplineIncreaseDegree"
                 << "Sketcher_BSplineDecreaseDegree";
        }
        else if (selectedBsplineKnots > 0 && selectedBsplineKnots == selectedPoints
                 && selectedEdges == 0 && !onlyOrigin) {
            if (selectedBsplineKnots == 1) {
                menu << "Sketcher_BSplineIncreaseKnotMultiplicity"
                     << "Sketcher_BSplineDecreaseKnotMultiplicity";
            }
        }
        if (selectedEdges >= 1 && selectedPoints == 0 && selectedBsplines == 0 && !onlyOrigin) {
            menu << "Sketcher_Dimension";
            if (selectedConics == 0) {
                menu << "Sketcher_ConstrainHorVer"
                     << "Sketcher_ConstrainHorizontal"
                     << "Sketcher_ConstrainVertical";

                if (selectedLines > 1) {
                    menu << "Sketcher_ConstrainParallel";

                    if (selectedLines == 2) {
                        menu << "Sketcher_ConstrainPerpendicular"
                             << "Sketcher_ConstrainTangent";
                    }

                    menu << "Sketcher_ConstrainEqual";
                }
                menu << "Sketcher_ConstrainBlock";
            }
            else if (selectedConics > 1 && selectedLines == 0) {
                menu << "Sketcher_ConstrainCoincidentUnified"
                     << "Sketcher_ConstrainTangent"
                     << "Sketcher_ConstrainEqual";
            }
            else if (selectedConics == 1 && selectedLines == 1) {
                menu << "Sketcher_ConstrainPerpendicular"
                     << "Sketcher_ConstrainTangent";
            }
        }
        else if (selectedEdges == 1 && selectedPoints >= 1 && !onlyOrigin) {
            menu << "Sketcher_Dimension";
            if (selectedConics == 0 && selectedBsplines == 0) {
                menu << "Sketcher_ConstrainCoincidentUnified"
                     << "Sketcher_ConstrainHorVer"
                     << "Sketcher_ConstrainHorizontal"
                     << "Sketcher_ConstrainVertical";
                if (selectedPoints == 2) {
                    menu << "Sketcher_ConstrainSymmetric";
                }
                if (selectedPoints == 1) {
                    menu << "Sketcher_ConstrainPerpendicular"
                         << "Sketcher_ConstrainTangent"
                         << "Sketcher_ConstrainSymmetric";
                    if (selectedLines == 1) {
                        menu << "Sketcher_ConstrainMidpoint";  // FreeCAD-CH (ops#645)
                    }
                }
            }
            else {
                menu << "Sketcher_ConstrainCoincidentUnified"
                     << "Sketcher_ConstrainPerpendicular"
                     << "Sketcher_ConstrainTangent";
                if (selectedConics == 1 && selectedPoints == 1) {
                    menu << "Sketcher_ConstrainMidpoint";  // FreeCAD-CH (ops#656): an arc's middle
                }
            }
        }
        else if (selectedEdges == 0 && selectedPoints >= 1 && !onlyOrigin) {
            menu << "Sketcher_Dimension";

            if (selectedPoints > 1) {
                menu << "Sketcher_ConstrainCoincidentUnified"
                     << "Sketcher_ConstrainHorVer"
                     << "Sketcher_ConstrainHorizontal"
                     << "Sketcher_ConstrainVertical";
            }
            if (selectedPoints == 2) {
                menu << "Sketcher_ConstrainPerpendicular"
                     << "Sketcher_ConstrainTangent";
                if (selectedEndPoints == 2) {
                    menu << "Sketcher_JoinCurves";
                }
            }
            if (selectedPoints == 3) {
                menu << "Sketcher_ConstrainSymmetric"
                     << "Sketcher_ConstrainMidpoint";  // FreeCAD-CH (ops#645)
            }
        }
        else if (selectedLines >= 1 && selectedPoints >= 1 && !onlyOrigin) {
            menu << "Sketcher_Dimension";

            if (selectedPoints == 1) {
                menu << "Sketcher_ConstrainCoincidentUnified";
            }

            menu << "Sketcher_ConstrainHorVer"
                 << "Sketcher_ConstrainHorizontal"
                 << "Sketcher_ConstrainVertical";

            if (selectedLines > 1) {
                menu << "Sketcher_ConstrainParallel";
            }

            if (selectedLines == 2 && selectedPoints == 1) {
                menu << "Sketcher_ConstrainPerpendicular"
                     << "Sketcher_ConstrainTangent";
            }

            if (selectedLines == 1 && selectedPoints == 1) {
                menu << "Sketcher_ConstrainSymmetric"
                     << "Sketcher_ConstrainMidpoint";  // FreeCAD-CH (ops#645)
            }
        }

        // context menu if only constraints are selected
        else if (selectedConstraints >= 1) {
            if (shouldAddChangeConstraintValue) {
                menu << "Sketcher_ChangeDimensionConstraint";
            }
            if (patternOfSelection(getSketchObject()) >= 0) {
                menu << "Sketcher_EditPattern";  // FreeCAD-CH (sketch patterns)
            }
            menu << "Sketcher_ToggleDrivingConstraint"
                 << "Sketcher_ToggleActiveConstraint"
                 << "Sketcher_SelectElementsAssociatedWithConstraints"
                 << "Separator"
                 << "Std_Delete";
        }
        // add the rest of the context menu if geometry is selected
        if (selectedPoints != 0 || selectedEdges != 0) {
            if (patternOfSelection(getSketchObject()) >= 0) {
                menu << "Separator"
                     << "Sketcher_EditPattern";  // FreeCAD-CH (sketch patterns)
            }
            menu << "Separator"
                 << "Sketcher_ToggleConstruction"
                 << "Separator"
                 << "Sketcher_Translate"
                 << "Sketcher_Rotate"
                 << "Sketcher_Scale"
                 << "Sketcher_Offset"
                 << "Sketcher_Symmetry"
                 << "Separator"
                 << "Sketcher_CompDimensionTools"
                 << "Sketcher_CompConstrainTools"
                 << "Separator"
                 << "Sketcher_SelectConstraints"
                 << "Separator"
                 << "Sketcher_CopyClipboard"
                 << "Sketcher_Cut"
                 << "Sketcher_Paste"
                 << "Separator"
                 << "Std_Delete";
        }
    }
    // context menu without a selection
    else {
        menu << "Sketcher_ViewSketch"
             << "Sketcher_ViewSection"
             << "Std_ViewFitAll"
             << "Separator"
             << "Sketcher_CreatePoint"
             << "Sketcher_CreatePolyline"
             << "Sketcher_CreateArc"
             << "Sketcher_CreateCircle"
             << "Sketcher_CreateRectangle"
             << "Sketcher_CreateHexagon"
             << "Sketcher_CreateBSpline"
             << "Separator"
             << "Sketcher_ToggleConstruction"
             << "Separator"
             << "Sketcher_CreateFillet"
             << "Sketcher_CreateChamfer"
             << "Sketcher_Trimming"
             << "Sketcher_Extend"
             << "Separator"
             << "Sketcher_Projection"
             << "Sketcher_Intersection"
             << "Separator"
             << "Sketcher_CompDimensionTools"
             << "Sketcher_CompConstrainTools"
             << "Separator"
             << "Sketcher_DeleteAllGeometry"
             << "Sketcher_DeleteAllConstraints"
             << "Separator"
             << "Sketcher_Paste"
             << "Separator"
             << "Sketcher_LeaveSketch";
    }
    // create context menu
    Gui::Application::Instance->setupContextMenu("Sketch", &menu);
    QMenu contextMenu(viewer->getGLWidget());
    Gui::MenuManager::getInstance()->setupContextMenu(&menu, contextMenu);
    contextMenu.exec(QCursor::pos());
}

int ViewProviderSketch::internalFaceAt(double x, double y)
{
    auto* sketch = getSketchObject();
    if (!sketch->MakeInternals.getValue()) {
        return 0;
    }
    // InternalShape is built on recompute; a sketch edited since (a solve, a Python edit) is
    // recomputed first, so its regions are the ones on screen. Once per change (ops#1455): the
    // recompute leaves the sketch touched, for its dependents, so every mouse move over a blank
    // spot recomputed it again
    if (recomputedStamp != changeStamp && (sketch->isTouched() || sketch->mustExecute())) {
        sketch->recomputeFeature();
        recomputedStamp = changeStamp;
    }
    const TopoDS_Shape& shape = sketch->InternalShape.getValue();
    if (shape.IsNull()) {
        return 0;
    }
    TopTools_IndexedMapOfShape faces;
    TopExp::MapShapes(shape, TopAbs_FACE, faces);
    int found = 0;
    double foundArea = 0.0;
    const gp_Pnt point(x, y, 0.0);
    for (int i = 1; i <= faces.Extent(); ++i) {
        const TopoDS_Face& face = TopoDS::Face(faces(i));
        BRepClass_FaceClassifier classifier(face, point, Precision::Confusion());
        if (classifier.State() != TopAbs_IN) {
            continue;
        }
        GProp_GProps props;
        BRepGProp::SurfaceProperties(face, props);
        if (found == 0 || props.Mass() < foundArea) {
            found = i;
            foundArea = props.Mass();
        }
    }
    return found;
}

void ViewProviderSketch::updateSelectedRegions()
{
    if (!isInEditMode() || !editCoinManager) {
        return;
    }
    // FreeCAD-CH (ops#1455): regions still waiting to be drawn are drawn now if one is selected
    // (its index is the new regions'); any other selection change leaves them to the pause
    if (regionsStale) {
        const auto picked =
            Gui::Selection().getSelection(editDocName.c_str(), Gui::ResolveMode::NoResolve);
        if (std::ranges::any_of(picked, [](const auto& sel) {
                return sel.SubName && std::strstr(sel.SubName, "InternalFace");
            })) {
            redrawRegionsInEdit();
        }
    }
    // In edit after a solve, the regions drawn are redrawRegionsInEdit()'s (ops#1392 B0)
    const TopoDS_Shape& shape =
        regionsPreviewed ? previewRegions : getSketchObject()->InternalShape.getValue();
    TopoDS_Compound selected;
    BRep_Builder builder;
    builder.MakeCompound(selected);
    bool any = false;
    if (!shape.IsNull()) {
        TopTools_IndexedMapOfShape faces;
        TopExp::MapShapes(shape, TopAbs_FACE, faces);
        for (int i = 1; i <= faces.Extent(); ++i) {
            if (isSelected("InternalFace" + std::to_string(i))) {
                builder.Add(selected, faces(i));
                any = true;
            }
        }
    }
    if (any) {
        pcSelectedRegions->color.setValue(DrawingParameters::SelectColor);
        pcSelectedRegions->transparency.setValue(0.5F);
        setupCoinGeometry(selected, pcSelectedRegions, Deviation.getValue(), AngularDeflection.getValue());
    }
    pcSelectedRegionsRoot->whichChild = any ? 0 : SO_SWITCH_NONE;
}

std::set<int> ViewProviderSketch::regionBoundaryCurves(int face) const
{
    std::set<int> curves;
    auto* sketch = getSketchObject();
    const TopoDS_Shape& shape = sketch->InternalShape.getValue();
    if (face <= 0 || shape.IsNull()) {
        return curves;
    }
    TopTools_IndexedMapOfShape faces;
    TopExp::MapShapes(shape, TopAbs_FACE, faces);
    if (face > faces.Extent()) {
        return curves;
    }
    TopTools_IndexedMapOfShape edges;
    TopExp::MapShapes(shape, TopAbs_EDGE, edges);
    TopTools_IndexedMapOfShape faceEdges;
    TopExp::MapShapes(faces(face), TopAbs_EDGE, faceEdges);
    const auto elementMap = sketch->getInternalElementMap();
    for (int i = 1; i <= faceEdges.Extent(); ++i) {
        const int index = edges.FindIndex(faceEdges(i));
        auto it = elementMap.find(SketchObject::internalPrefix() + "Edge" + std::to_string(index));
        int geoId = 0;
        if (index > 0 && it != elementMap.end()
            && sketch->geoIdFromShapeType(it->second.c_str(), geoId)) {
            curves.insert(geoId);
        }
    }
    return curves;
}

void ViewProviderSketch::showRegionHover(int face, const SbColor& color)
{
    auto* sketch = getSketchObject();
    std::vector<SbVec3f> points;
    std::vector<int32_t> counts;
    if (face > 0 && !isInEditMode() && sketch
        && !Gui::Selection().isSelected(sketch, ("InternalFace" + std::to_string(face)).c_str())) {
        for (int geoId : regionBoundaryCurves(face)) {
            const Part::Geometry* geo = geoId >= 0 ? sketch->getGeometry(geoId) : nullptr;
            if (!geo) {
                continue;
            }
            const TopoDS_Shape edge = geo->toShape();
            if (edge.IsNull() || edge.ShapeType() != TopAbs_EDGE) {
                continue;
            }
            BRepAdaptor_Curve curve(TopoDS::Edge(edge));
            GCPnts_TangentialDeflection discretizer(curve, 0.05, 0.01);
            const int count = discretizer.NbPoints();
            if (count < 2) {
                continue;
            }
            for (int i = 1; i <= count; ++i) {
                const gp_Pnt p = discretizer.Value(i);
                points.emplace_back(float(p.X()), float(p.Y()), float(p.Z()));
            }
            counts.push_back(count);
        }
    }
    if (counts.empty()) {
        pcRegionHoverRoot->whichChild = SO_SWITCH_NONE;
        return;
    }
    regionHoverColor->rgb.setValue(color);
    regionHoverStyle->lineWidth = std::max(static_cast<float>(LineWidth.getValue()), 2.0F);
    regionHoverCoords->point.setNum(int(points.size()));
    regionHoverCoords->point.setValues(0, int(points.size()), points.data());
    regionHoverLines->numVertices.setNum(int(counts.size()));
    regionHoverLines->numVertices.setValues(0, int(counts.size()), counts.data());
    pcRegionHoverRoot->whichChild = 0;
}

bool ViewProviderSketch::updateHoveredRegion(int face, double x, double y)
{
    if (face == hoveredRegion || !isInEditMode()) {
        return false;
    }
    const bool hadRegion = hoveredRegion > 0;
    hoveredRegion = 0;
    hoveredRegionCurves.clear();
    TopoDS_Shape region;
    const TopoDS_Shape& shape = getSketchObject()->InternalShape.getValue();
    if (face > 0 && !shape.IsNull()) {
        TopTools_IndexedMapOfShape faces;
        TopExp::MapShapes(shape, TopAbs_FACE, faces);
        if (face <= faces.Extent()) {
            region = faces(face);
        }
    }
    if (region.IsNull()) {
        // The region's preselection goes with it; an element's (the pointer on a side) stays
        const bool element = preselection.isPreselectPointValid()
            || preselection.isPreselectCurveValid() || preselection.isCrossPreselected()
            || !preselection.PreselectConstraintSet.empty();
        if (hadRegion && !element) {
            updatingRegionPreselection = true;
            Gui::Selection().rmvPreselect();
            updatingRegionPreselection = false;
        }
        return hadRegion;
    }
    hoveredRegion = face;
    hoveredRegionCurves = regionBoundaryCurves(face);
    Base::Vector3d onPlane;
    getEditingPlacement().multVec(Base::Vector3d(x, y, 0.0), onPlane);
    updatingRegionPreselection = true;  // its removal of the old preselection keeps this hover
    setPreselect("InternalFace" + std::to_string(face),
                 static_cast<float>(onPlane.x),
                 static_cast<float>(onPlane.y),
                 static_cast<float>(onPlane.z));
    updatingRegionPreselection = false;
    return true;
}

void ViewProviderSketch::preselectToSelection(const std::stringstream& ss,
                                              const Base::Vector3d& pickedPoint,
                                              bool toggle)
{
    // If toggle true and preselection already selected remove from selection
    if (toggle && isSelected(ss.str())) {
        rmvSelection(ss.str());
    }
    // add to selection
    else {
        addSelection2(ss.str(), pickedPoint.x, pickedPoint.y, pickedPoint.z);
        drag.resetIds();
    }
}
// clang-format on
