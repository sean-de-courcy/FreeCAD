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


#include <CXX/Extensions.hxx>
#include <CXX/Objects.hxx>

#include <Base/Console.h>
#include <Base/Interpreter.h>
#include <Base/PyObjectBase.h>
#include <Gui/Application.h>
#include <Gui/ForkKeymap.h>
#include <Gui/Language/Translator.h>
#include <Mod/Part/App/Part2DObject.h>
#include <Mod/Part/App/PyException.h>
#include <Mod/PartDesign/App/Body.h>
#include <Mod/PartDesign/App/Feature.h>
#include <functional>
#include <string>
#include <QString>

#include "Workbench.h"
#include "FeatureRows.h"
#include "ViewProviderBase.h"
#include "ViewProviderBody.h"
#include "ViewProviderBoolean.h"
#include "ViewProviderSplit.h"
#include "ViewProviderChamfer.h"
#include "ViewProviderDefeaturing.h"
#include "ViewProviderFacePattern.h"
#include "ViewProviderDatumCS.h"
#include "ViewProviderDatumLine.h"
#include "ViewProviderDatumPlane.h"
#include "ViewProviderDatumPoint.h"
#include "ViewProviderDraft.h"
#include "ViewProviderDressUp.h"
#include "ViewProviderFillet.h"
#include "ViewProviderGroove.h"
#include "ViewProviderHelix.h"
#include "ViewProviderHole.h"
#include "ViewProviderLinearPattern.h"
#include "ViewProviderLoft.h"
#include "ViewProviderMirrored.h"
#include "ViewProviderMultiTransform.h"
#include "ViewProviderPad.h"
#include "ViewProviderPipe.h"
#include "ViewProviderPocket.h"
#include "ViewProviderPolarPattern.h"
#include "ViewProviderCurvePattern.h"
#include "ViewProviderPrimitive.h"
#include "ViewProviderRevolution.h"
#include "ViewProviderScaled.h"
#include "ViewProviderShapeBinder.h"
#include "ViewProviderSketchBased.h"
#include "ViewProviderThickness.h"
#include "ViewProviderTransformed.h"
#include "ViewProviderStudioList.h"
#include "Utils.h"
#include <Gui/ViewProviderCoordinateSystem.h>


// FreeCAD-CH (ops#640 round 8): declared where they are used (no header names them): the edit
// status banner's words (TaskView.cpp), and the plain status words (FeatureRows.cpp)
namespace App
{
class DocumentObject;
}
namespace Gui::TaskView
{
GuiExport void setEditStatusText(
    std::function<QString(const App::DocumentObject*, const QString&)> text
);
}
namespace Gui
{
// FreeCAD-CH (ops#640 polish P8): Onshape's double click in the 3D view (NavigationStyle.cpp)
GuiExport void setDoubleClickElement(
    std::function<void(const std::string&, const std::string&, const std::string&)> handler
);
}
namespace PartDesignGui
{
QString plainStatusText(const App::DocumentObject* obj, const QString& message);
}

// use a different name to CreateCommand()
void CreatePartDesignCommands();
void CreatePartDesignBodyCommands();
void CreatePartDesignPrimitiveCommands();
void CreatePartDesignReferenceCommands();

void loadPartDesignResource()
{
    // add resources and reloads the translators
    Q_INIT_RESOURCE(PartDesign);
    Q_INIT_RESOURCE(PartDesign_translation);
    Gui::Translator::instance()->refresh();
}

namespace PartDesignGui
{
// FreeCAD-CH (ops#1419): FeatureRows.cpp, the lists' rules for the shell package
Py::Object shellFeatureRows(const Py::Tuple& args);
Py::Object shellPartRows(const Py::Tuple& args);
Py::Object shellRollStudio(const Py::Tuple& args);
Py::Object shellMoveRows(const Py::Tuple& args);
Py::Object shellDeleteRows(const Py::Tuple& args);
Py::Object shellSuppressRows(const Py::Tuple& args);
Py::Object shellSketchOf(const Py::Tuple& args);
Py::Object shellToggleRowVisibility(const Py::Tuple& args);
Py::Object shellShowCreator(const Py::Tuple& args);
Py::Object shellClearCreator(const Py::Tuple& args);

class Module: public Py::ExtensionModule<Module>
{
public:
    Module()
        : Py::ExtensionModule<Module>("PartDesignGui")
    {
        add_varargs_method(
            "featureRows",
            &Module::featureRows,
            "featureRows(doc, studio=None, hinted=False, hint=None) -> {rows, bar, defaults, listed, configurations}:\n"
            "the Features list of a part studio (None: the top level)"
        );
        add_varargs_method(
            "partRows",
            &Module::partRows,
            "partRows(doc, studio=None) -> the Parts list of a part studio"
        );
        add_varargs_method(
            "rollStudio",
            &Module::rollStudio,
            "rollStudio(doc, studio, member, toEnd=False): the bar after member (None: the top),\n"
            "one undo step"
        );
        add_varargs_method(
            "moveRows",
            &Module::moveRows,
            "moveRows(doc, studio, rows, after, hinted=False, bar=None): a drag of rows, one undo step"
        );
        add_varargs_method(
            "deleteRows",
            &Module::deleteRows,
            "deleteRows(doc, rows) -> False when no row is a studio feature (Std_Delete does it)"
        );
        add_varargs_method(
            "suppressRows",
            &Module::suppressRows,
            "suppressRows(doc, rows, on=True) -> False when no row is a studio feature"
        );
        add_varargs_method("sketchOf", &Module::sketchOf, "sketchOf(feature) -> its sketch, or None");
        add_varargs_method(
            "toggleRowVisibility",
            &Module::toggleRowVisibility,
            "toggleRowVisibility(obj): a row's eye (a default plane shows with its Origin)"
        );
        add_varargs_method(
            "showCreator",
            &Module::showCreator,
            "showCreator(doc, obj, sub, color=None) -> (feature, its sketch or None), or None:\n"
            "the feature that made an element, its faces tinted in the view until clearCreator()"
        );
        add_varargs_method("clearCreator", &Module::clearCreator, "clearCreator(): showCreator's tint off");
        initialize("This module is the PartDesignGui module.");  // register with Python
    }

    /// A C++ exception must not leave a Python function (it would end the program): it is
    /// raised in Python instead (the bug check's G4)
    Py::Object invoke_method_varargs(void* method_def, const Py::Tuple& args) override
    {
        return Part::pyWrapCppExceptions([&]() {
            return Py::ExtensionModule<Module>::invoke_method_varargs(method_def, args);
        });
    }

private:
    Py::Object featureRows(const Py::Tuple& args)
    {
        return shellFeatureRows(args);
    }
    Py::Object partRows(const Py::Tuple& args)
    {
        return shellPartRows(args);
    }
    Py::Object rollStudio(const Py::Tuple& args)
    {
        return shellRollStudio(args);
    }
    Py::Object moveRows(const Py::Tuple& args)
    {
        return shellMoveRows(args);
    }
    Py::Object deleteRows(const Py::Tuple& args)
    {
        return shellDeleteRows(args);
    }
    Py::Object suppressRows(const Py::Tuple& args)
    {
        return shellSuppressRows(args);
    }
    Py::Object sketchOf(const Py::Tuple& args)
    {
        return shellSketchOf(args);
    }
    Py::Object toggleRowVisibility(const Py::Tuple& args)
    {
        return shellToggleRowVisibility(args);
    }
    Py::Object showCreator(const Py::Tuple& args)
    {
        return shellShowCreator(args);
    }
    Py::Object clearCreator(const Py::Tuple& args)
    {
        return shellClearCreator(args);
    }
};

PyObject* initModule()
{
    return Base::Interpreter().addModule(new Module);
}

}  // namespace PartDesignGui


/* Python entry */
PyMOD_INIT_FUNC(PartDesignGui)
{
    if (!Gui::Application::Instance) {
        PyErr_SetString(PyExc_ImportError, "Cannot load Gui module in console application.");
        PyMOD_Return(nullptr);
    }

    try {
        Base::Interpreter().runString("import PartGui");
        Base::Interpreter().runString("import SketcherGui");
    }
    catch (const Base::Exception& e) {
        PyErr_SetString(PyExc_ImportError, e.what());
        PyMOD_Return(nullptr);
    }

    PyObject* mod = PartDesignGui::initModule();
    Base::Console().log("Loading GUI of Part Design module… done\n");

    // instantiating the commands
    CreatePartDesignCommands();
    CreatePartDesignBodyCommands();
    CreatePartDesignPrimitiveCommands();
    CreatePartDesignReferenceCommands();

    // clang-format off
    PartDesignGui::Workbench                 ::init();
    PartDesignGui::ViewProvider              ::init();
    PartDesignGui::ViewProviderPython        ::init();
    PartDesignGui::ViewProviderBody          ::init();
    PartDesignGui::ViewProviderSketchBased   ::init();
    PartDesignGui::ViewProviderExtrude       ::init();
    PartDesignGui::ViewProviderPocket        ::init();
    PartDesignGui::ViewProviderHole          ::init();
    PartDesignGui::ViewProviderPad           ::init();
    PartDesignGui::ViewProviderRevolution    ::init();
    PartDesignGui::ViewProviderDressUp       ::init();
    PartDesignGui::ViewProviderGroove        ::init();
    PartDesignGui::ViewProviderChamfer       ::init();
    PartDesignGui::ViewProviderFillet        ::init();
    PartDesignGui::ViewProviderDefeaturing   ::init();
    PartDesignGui::ViewProviderFacePattern   ::init();  // FreeCAD-CH (ops#655 T8)
    PartDesignGui::ViewProviderDraft         ::init();
    PartDesignGui::ViewProviderThickness     ::init();
    PartDesignGui::ViewProviderTransformed   ::init();
    PartDesignGui::ViewProviderMirrored      ::init();
    PartDesignGui::ViewProviderLinearPattern ::init();
    PartDesignGui::ViewProviderPolarPattern  ::init();
    PartDesignGui::ViewProviderCurvePattern  ::init();
    PartDesignGui::ViewProviderScaled        ::init();
    PartDesignGui::ViewProviderMultiTransform::init();
    PartDesignGui::ViewProviderDatum         ::init();
    PartDesignGui::ViewProviderDatumPoint    ::init();
    PartDesignGui::ViewProviderDatumLine     ::init();
    PartDesignGui::ViewProviderDatumPlane    ::init();
    PartDesignGui::ViewProviderDatumCoordinateSystem::init();
    PartDesignGui::ViewProviderShapeBinder   ::init();
    PartDesignGui::ViewProviderSubShapeBinder::init();
    PartDesignGui::ViewProviderSubShapeBinderPython::init();
    PartDesignGui::ViewProviderBoolean       ::init();
    PartDesignGui::ViewProviderSplit         ::init();
    PartDesignGui::ViewProviderPrimitive     ::init();
    PartDesignGui::ViewProviderPipe          ::init();
    PartDesignGui::ViewProviderLoft          ::init();
    PartDesignGui::ViewProviderHelix         ::init();
    PartDesignGui::ViewProviderBase          ::init();
    PartDesignGui::ViewProviderStudioList    ::init();  // FreeCAD-CH ops#654
    // clang-format on

    // add resources and reloads the translators
    loadPartDesignResource();

    // FreeCAD-CH (ops#1398, GUI V2; ops#1347): a Body's Origin at its studio's origin is never
    // drawn under the Onshape keymap, in memory only
    Gui::ViewProviderCoordinateSystem::setDrawnRule(PartDesignGui::originMayBeDrawn);

    // Under the Onshape keymap a PartDesign feature's dialog banner, or its sketch's, says what
    // its rows' tooltips say (round 8; review R8-8: other objects keep their words)
    Gui::TaskView::setEditStatusText([](const App::DocumentObject* obj, const QString& text) {
        const bool ours = obj
            && (obj->isDerivedFrom<PartDesign::Feature>() || obj->isDerivedFrom<PartDesign::Body>()
                || PartDesign::Body::findBodyOf(obj));  // datums, binders, sketches in a Body
        return ours && Gui::ForkKeymap::isOnshape() ? PartDesignGui::plainStatusText(obj, text)
                                                    : text;
    });
    // FreeCAD-CH (ops#640 polish P8; ops#1419): under the Onshape keymap a double click on an
    // element goes to the feature that made it: the shell's Features list marks its row and its
    // sketch's, and its faces are tinted in the view (showCreator)
    Gui::setDoubleClickElement(
        [](const std::string& doc, const std::string& obj, const std::string& sub) {
            Base::PyGILStateLocker lock;
            try {
                Py::Module features(PyImport_ImportModule("chshell.features"), true);
                Py::Callable(features.getAttr("element_double_clicked"))
                    .apply(Py::TupleN(Py::String(doc), Py::String(obj), Py::String(sub)));
            }
            catch (Py::Exception&) {
                Base::PyException e;
                e.reportException();
            }
        }
    );

    PyMOD_Return(mod);
}
