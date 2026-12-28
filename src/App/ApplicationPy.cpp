// SPDX-License-Identifier: LGPL-2.1-or-later

/***************************************************************************
 *   Copyright (c) 2002 Jürgen Riegel <juergen.riegel@web.de>              *
 *                                                                         *
 *   This file is part of the FreeCAD CAx development system.              *
 *                                                                         *
 *   This program is free software; you can redistribute it and/or modify  *
 *   it under the terms of the GNU Library General Public License (LGPL)   *
 *   as published by the Free Software Foundation; either version 2 of     *
 *   the License, or (at your option) any later version.                   *
 *   for detail see the LICENCE text file.                                 *
 *                                                                         *
 *   FreeCAD is distributed in the hope that it will be useful,            *
 *   but WITHOUT ANY WARRANTY; without even the implied warranty of        *
 *   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the         *
 *   GNU Library General Public License for more details.                  *
 *                                                                         *
 *   You should have received a copy of the GNU Library General Public     *
 *   License along with FreeCAD; if not, write to the Free Software        *
 *   Foundation, Inc., 59 Temple Place, Suite 330, Boston, MA  02111-1307  *
 *   USA                                                                   *
 *                                                                         *
 ***************************************************************************/

#include <FCConfig.h>

#include <algorithm>
#include <array>
#include <cmath>
#include <limits>

#include <Base/Console.h>
#include <Base/Exception.h>
#include <Base/FileInfo.h>
#include <Base/Interpreter.h>
#include <Base/Parameter.h>
#include <Base/PyWrapParseTupleAndKeywords.h>
#include <Base/Sequencer.h>
#include <App/ComplexGeoData.h>
#include <App/ElementSolver.h>
#include <App/ElementSolverBatch.h>
#include <App/ForkRelease.h>
#include "ElementSolverEdits.h"
#include <App/MappedName.h>
#include <App/NameTable.h>
#include <App/ReferenceReport.h>
#include <App/ReferenceRepair.h>
#include <App/VariableLookup.h>

#include "Application.h"
#include "ApplicationPy.h"
#include "DocumentPy.h"
#include "DocumentObserverPython.h"
#include "DocumentObjectPy.h"
#include "ElementNamingUtils.h"
#include "ElementReferences.h"
#include "PropertyLinks.h"
#include "RecoverySnapshot.h"
#include "StringHasher.h"
#include "TeamFolder.h"
#include "DocumentPresence.h"


// using Base::GetConsole;
using namespace Base;
using namespace App;


// NOLINTBEGIN(cppcoreguidelines-pro-type-*)
PyObject* ApplicationPy::sLoadFile(PyObject* /*self*/, PyObject* args)
{
    const char* path = "";
    const char* doc = "";
    const char* mod = "";
    if (!PyArg_ParseTuple(args, "s|ss", &path, &doc, &mod)) {
        return nullptr;
    }
    try {
        Base::FileInfo fi(path);
        if (!fi.isFile() || !fi.exists()) {
            PyErr_Format(PyExc_IOError, "File %s doesn't exist.", path);
            return nullptr;
        }

        std::string module = mod;
        if (module.empty()) {
            std::string ext = fi.extension();
            std::vector<std::string> modules = GetApplication().getImportModules(ext.c_str());
            if (modules.empty()) {
                PyErr_Format(PyExc_IOError, "Filetype %s is not supported.", ext.c_str());
                return nullptr;
            }

            module = modules.front();
        }

        // path and doc could contain characters that need escaping, such as quote signs
        // therefore use their repr() in the Python code string
        auto pathRepr = static_cast<std::string>(Py::String(path).repr());
        auto docRepr = static_cast<std::string>(Py::String(doc).repr());

        std::stringstream str;
        str << "import " << module << std::endl;
        if (fi.hasExtension("FCStd")) {
            str << module << ".openDocument(" << pathRepr << ")" << std::endl;
        }
        else {
            str << module << ".insert(" << pathRepr << "," << docRepr << ")" << std::endl;
        }

        Base::Interpreter().runString(str.str().c_str());
        Py_Return;
    }
    catch (const Base::Exception& e) {
        e.setPyException();
        return nullptr;
    }
    catch (const std::exception& e) {
        // might be subclass from zipios
        PyErr_Format(PyExc_IOError, "Invalid project file %s: %s", path, e.what());
        return nullptr;
    }
}

PyObject* ApplicationPy::sIsRestoring(PyObject* /*self*/, PyObject* args)
{
    if (!PyArg_ParseTuple(args, "")) {
        return nullptr;
    }
    return Py::new_reference_to(Py::Boolean(GetApplication().isRestoring()));
}

PyObject* ApplicationPy::sOpen(PyObject* self, PyObject* args, PyObject* kwd)
{
    return sOpenDocument(self, args, kwd);
}

PyObject* ApplicationPy::sOpenDocument(PyObject* /*self*/, PyObject* args, PyObject* kwd)
{
    char* Name {};
    PyObject* hidden = Py_False;
    PyObject* temporary = Py_False;
    static const std::array<const char*, 4> kwlist {"name", "hidden", "temporary", nullptr};
    if (!Base::Wrapped_ParseTupleAndKeywords(args,
                                             kwd,
                                             "et|O!O!",
                                             kwlist,
                                             "utf-8",
                                             &Name,
                                             &PyBool_Type,
                                             &hidden,
                                             &PyBool_Type,
                                             &temporary)) {
        return nullptr;
    }
    std::string EncodedName = std::string(Name);
    PyMem_Free(Name);
    try {
        DocumentInitFlags initFlags {
            .createView = !Base::asBoolean(hidden),
            .temporary = Base::asBoolean(temporary)
        };

        // return new document
        return (GetApplication()
                    .openDocument(EncodedName.c_str(), initFlags)
                    ->getPyObject());
    }
    catch (const Base::Exception& e) {
        PyErr_SetString(PyExc_IOError, e.what());
        return nullptr;
    }
    catch (const std::exception& e) {
        // might be subclass from zipios
        PyErr_Format(PyExc_IOError, "Invalid project file %s: %s\n", EncodedName.c_str(), e.what());
        return nullptr;
    }
}

PyObject* ApplicationPy::sNewDocument(PyObject* /*self*/, PyObject* args, PyObject* kwd)
{
    char* docName = nullptr;
    char* usrName = nullptr;
    PyObject* hidden = Py_False;
    PyObject* temp = Py_False;
    static const std::array<const char*, 5> kwlist {"name", "label", "hidden", "temp", nullptr};
    if (!Base::Wrapped_ParseTupleAndKeywords(args,
                                             kwd,
                                             "|etetO!O!",
                                             kwlist,
                                             "utf-8",
                                             &docName,
                                             "utf-8",
                                             &usrName,
                                             &PyBool_Type,
                                             &hidden,
                                             &PyBool_Type,
                                             &temp)) {
        return nullptr;
    }

    PY_TRY
    {
        DocumentInitFlags initFlags {
            .createView = !Base::asBoolean(hidden),
            .temporary = Base::asBoolean(temp)
        };
        App::Document* doc = GetApplication().newDocument(docName,
                                                          usrName,
                                                          initFlags);
        PyMem_Free(docName);
        PyMem_Free(usrName);
        return doc->getPyObject();
    }
    PY_CATCH;
}

PyObject* ApplicationPy::sSetActiveDocument(PyObject* /*self*/, PyObject* args)
{
    char* pstr = nullptr;
    if (!PyArg_ParseTuple(args, "s", &pstr)) {
        return nullptr;
    }

    try {
        GetApplication().setActiveDocument(pstr);
    }
    catch (const Base::Exception& e) {
        e.setPyException();
        return nullptr;
    }

    Py_Return;
}

PyObject* ApplicationPy::sCloseDocument(PyObject* /*self*/, PyObject* args)
{
    char* pstr = nullptr;
    if (PyArg_ParseTuple(args, "s", &pstr)) {
        Document* doc = GetApplication().getDocument(pstr);
        if (!doc) {
            PyErr_Format(PyExc_NameError, "Unknown document '%s'", pstr);
            return nullptr;
        }
        if (!doc->isClosable()) {
            PyErr_Format(PyExc_RuntimeError, "The document '%s' is not closable for the moment", pstr);
            return nullptr;
        }

        // The close can throw (it refuses inside the recompute worker's own hop, ops#365): a C++
        // exception mustn't unwind through the interpreter's frames
        bool closed = false;
        PY_TRY
        {
            closed = GetApplication().closeDocument(pstr);
        }
        PY_CATCH;
        if (!closed) {
            PyErr_Format(PyExc_RuntimeError, "Closing the document '%s' failed", pstr);
            return nullptr;
        }

        Py_Return;
    }

    PyErr_Clear();
    PyObject* docpy {};
    if (PyArg_ParseTuple(args, "O!", &App::DocumentPy::Type, &docpy)) {
        Document* doc = static_cast<App::DocumentPy*>(docpy)->getDocumentPtr();
        if (!doc) {
            PyErr_Format(PyExc_RuntimeError, "Invalid document");
            return nullptr;
        }

        if (!doc->isClosable()) {
            PyErr_Format(PyExc_RuntimeError, "The document '%s' is not closable for the moment", doc->getName());
            return nullptr;
        }

        bool closed = false;
        PY_TRY
        {
            closed = GetApplication().closeDocument(doc);
        }
        PY_CATCH;
        if (!closed) {
            PyErr_Format(PyExc_RuntimeError, "Closing the document '%s' failed", doc->getName());
            return nullptr;
        }

        Py_Return;
    }

    PyErr_SetString(PyExc_TypeError, "Expect str or Document");
    return nullptr;
}

PyObject* ApplicationPy::sSaveDocument(PyObject* /*self*/, PyObject* args)
{
    char* pDoc {};
    if (!PyArg_ParseTuple(args, "s", &pDoc)) {
        return nullptr;
    }

    Document* doc = GetApplication().getDocument(pDoc);
    if (doc) {
        if (!doc->save()) {
            PyErr_Format(Base::PyExc_FC_GeneralError, "Cannot save document '%s'", pDoc);
            return nullptr;
        }
    }
    else {
        PyErr_Format(PyExc_NameError, "Unknown document '%s'", pDoc);
        return nullptr;
    }

    Py_Return;
}

PyObject* ApplicationPy::sWriteRecoverySnapshotToTransientDir(PyObject* /*self*/,
                                                              PyObject* args,
                                                              PyObject* kwd)
{
    PyObject* document {};
    PyObject* compressed = Py_True;
    PyObject* saveBinaryBrep = Py_True;
    PyObject* saveThumbnail = Py_False;
    static constexpr std::array<const char*, 5> kwlist {
        "document",
        "compressed",
        "save_binary_brep",
        "save_thumbnail",
        nullptr
    };
    if (!Base::Wrapped_ParseTupleAndKeywords(args,
                                             kwd,
                                             "O!|O!O!O!",
                                             kwlist,
                                             &App::DocumentPy::Type,
                                             &document,
                                             &PyBool_Type,
                                             &compressed,
                                             &PyBool_Type,
                                             &saveBinaryBrep,
                                             &PyBool_Type,
                                             &saveThumbnail)) {
        return nullptr;
    }

    auto* doc = static_cast<App::DocumentPy*>(document)->getDocumentPtr();
    if (!doc) {
        PyErr_SetString(PyExc_RuntimeError, "Invalid document");
        return nullptr;
    }

    PY_TRY
    {
        App::RecoverySnapshotSaveOptions options;
        options.compressed = Base::asBoolean(compressed);
        options.saveBinaryBrep = Base::asBoolean(saveBinaryBrep);
        options.saveThumbnail = Base::asBoolean(saveThumbnail);

        return Py::new_reference_to(
            Py::Boolean(App::writeRecoverySnapshotToTransientDir(*doc, options))
        );
    }
    PY_CATCH
}

PyObject* ApplicationPy::sActiveDocument(PyObject* /*self*/, PyObject* args)
{
    if (!PyArg_ParseTuple(args, "")) {
        return nullptr;
    }

    Document* doc = GetApplication().getActiveDocument();
    if (doc) {
        return doc->getPyObject();
    }

    Py_INCREF(Py_None);
    return Py_None;
}

// FreeCAD-CH (ops#640, folder sync item 6): who else has a team-folder document open
namespace
{
std::string takeUtf8(char* text)
{
    std::string result(text);
    PyMem_Free(text);
    return result;
}
}  // namespace

PyObject* ApplicationPy::sPresence(PyObject* /*self*/, PyObject* args)
{
    char* path = nullptr;
    if (!PyArg_ParseTuple(args, "et", "utf-8", &path)) {
        return nullptr;
    }
    const std::string file = takeUtf8(path);
    PY_TRY
    {
        Py::List list;
        for (const auto& marker : DocumentPresence::others(file)) {
            Py::Dict dict;
            dict.setItem("file", Py::String(marker.file));
            dict.setItem("user", Py::String(marker.user));
            dict.setItem("host", Py::String(marker.host));
            dict.setItem("pid", Py::Long(marker.pid));
            dict.setItem("time", Py::Long(marker.time));
            dict.setItem("path", Py::String(marker.path));
            list.append(dict);
        }
        return Py::new_reference_to(list);
    }
    PY_CATCH;
}

PyObject* ApplicationPy::sPresenceMessage(PyObject* /*self*/, PyObject* args)
{
    char* path = nullptr;
    if (!PyArg_ParseTuple(args, "et", "utf-8", &path)) {
        return nullptr;
    }
    const std::string file = takeUtf8(path);
    PY_TRY
    {
        return Py::new_reference_to(
            Py::String(DocumentPresence::describe(DocumentPresence::others(file))));
    }
    PY_CATCH;
}

PyObject* ApplicationPy::sRefreshPresence(PyObject* /*self*/, PyObject* args)
{
    if (!PyArg_ParseTuple(args, "")) {
        return nullptr;
    }
    PY_TRY
    {
        DocumentPresence::refresh();
        Py_Return;
    }
    PY_CATCH;
}

// FreeCAD-CH (ops#640, folder sync item 2)
PyObject* ApplicationPy::sTeamFolderProblem(PyObject* /*self*/, PyObject* args)
{
    if (!PyArg_ParseTuple(args, "")) {
        return nullptr;
    }
    PY_TRY
    {
        return Py::new_reference_to(Py::String(TeamFolder::problem()));
    }
    PY_CATCH;
}

// FreeCAD-CH (ops#640, folder sync item 3)
PyObject* ApplicationPy::sTeamFolderOutside(PyObject* /*self*/, PyObject* args)
{
    char* name = nullptr;
    char* target = nullptr;
    if (!PyArg_ParseTuple(args, "s|s", &name, &target)) {
        return nullptr;
    }
    PY_TRY
    {
        Document* doc = GetApplication().getDocument(name);
        if (!doc) {
            PyErr_Format(PyExc_NameError, "Unknown document '%s'", name);
            return nullptr;
        }
        Py::List result;
        for (const auto& file : TeamFolder::outsideFiles(*doc, target ? target : doc->FileName.getValue())) {
            result.append(Py::String(file));
        }
        return Py::new_reference_to(result);
    }
    PY_CATCH;
}

PyObject* ApplicationPy::sGetDocument(PyObject* /*self*/, PyObject* args)
{
    char* pstr = nullptr;
    if (!PyArg_ParseTuple(args, "s", &pstr)) {
        return nullptr;
    }

    Document* doc = GetApplication().getDocument(pstr);
    if (!doc) {
        PyErr_Format(PyExc_NameError, "Unknown document '%s'", pstr);
        return nullptr;
    }

    return doc->getPyObject();
}

PyObject* ApplicationPy::sParamGet(PyObject* /*self*/, PyObject* args)
{
    char* pstr = nullptr;
    if (!PyArg_ParseTuple(args, "s", &pstr)) {
        return nullptr;
    }

    PY_TRY
    {
        return GetPyObject(GetApplication().GetParameterGroupByPath(pstr));
    }
    PY_CATCH;
}

PyObject* ApplicationPy::sSaveParameter(PyObject* /*self*/, PyObject* args)
{
    const char* pstr = "User parameter";
    if (!PyArg_ParseTuple(args, "|s", &pstr)) {
        return nullptr;
    }

    PY_TRY
    {
        ParameterManager* param = App::GetApplication().GetParameterSet(pstr);
        if (!param) {
            std::stringstream str;
            str << "No parameter set found with name: " << pstr;
            PyErr_SetString(PyExc_ValueError, str.str().c_str());
            return nullptr;
        }
        if (!param->HasSerializer()) {
            std::stringstream str;
            str << "Parameter set cannot be serialized: " << pstr;
            PyErr_SetString(PyExc_RuntimeError, str.str().c_str());
            return nullptr;
        }

        param->SaveDocument();
        Py_INCREF(Py_None);
        return Py_None;
    }
    PY_CATCH;
}


PyObject* ApplicationPy::sConfigGet(PyObject* /*self*/, PyObject* args)
{
    char* pstr {};

    if (!PyArg_ParseTuple(args, "s", &pstr)) {
        return nullptr;
    }

    const std::map<std::string, std::string>& Map = Application::Config();

    auto it = Map.find(pstr);
    if (it != Map.end()) {
        return Py_BuildValue("s", it->second.c_str());
    }

    // do not set an error because this may break existing python code
    return PyUnicode_FromString("");
}

PyObject* ApplicationPy::sConfigDump(PyObject* /*self*/, PyObject* args)
{
    if (!PyArg_ParseTuple(args, "")) {
        return nullptr;
    }

    PyObject* dict = PyDict_New();
    for (const auto& It : Application::Config()) {
        PyDict_SetItemString(dict, It.first.c_str(), PyUnicode_FromString(It.second.c_str()));
    }
    return dict;
}

PyObject* ApplicationPy::sConfigSet(PyObject* /*self*/, PyObject* args)
{
    char *pstr {};
    char *pstr2 {};

    if (!PyArg_ParseTuple(args, "ss", &pstr, &pstr2)) {
        return nullptr;
    }

    Application::Config()[pstr] = pstr2;

    Py_INCREF(Py_None);
    return Py_None;
}

PyObject* ApplicationPy::sVersion(PyObject* /*self*/, PyObject* args)
{
    if (!PyArg_ParseTuple(args, "")) {
        return nullptr;
    }

    Py::List list;
    const std::map<std::string, std::string>& cfg = Application::Config();
    std::map<std::string, std::string>::const_iterator it;

    it = cfg.find("BuildVersionMajor");
    list.append(Py::String(it != cfg.end() ? it->second : ""));

    it = cfg.find("BuildVersionMinor");
    list.append(Py::String(it != cfg.end() ? it->second : ""));

    it = cfg.find("BuildVersionPoint");
    list.append(Py::String(it != cfg.end() ? it->second : ""));

    it = cfg.find("BuildRevision");
    list.append(Py::String(it != cfg.end() ? it->second : ""));

    it = cfg.find("BuildRepositoryURL");
    list.append(Py::String(it != cfg.end() ? it->second : ""));

    it = cfg.find("BuildRevisionDate");
    list.append(Py::String(it != cfg.end() ? it->second : ""));

    it = cfg.find("BuildRevisionBranch");
    if (it != cfg.end()) {
        list.append(Py::String(it->second));
    }

    it = cfg.find("BuildRevisionHash");
    if (it != cfg.end()) {
        list.append(Py::String(it->second));
    }

    return Py::new_reference_to(list);
}

PyObject* ApplicationPy::sAddImportType(PyObject* /*self*/, PyObject* args)
{
    char *psKey {};
    char *psMod {};

    if (!PyArg_ParseTuple(args, "ss", &psKey, &psMod)) {
        return nullptr;
    }

    GetApplication().addImportType(psKey, psMod);

    Py_Return;
}

PyObject* ApplicationPy::sChangeImportModule(PyObject* /*self*/, PyObject* args)
{
    char *key {};
    char *oldMod {};
    char *newMod {};

    if (!PyArg_ParseTuple(args, "sss", &key, &oldMod, &newMod)) {
        return nullptr;
    }

    GetApplication().changeImportModule(key, oldMod, newMod);

    Py_Return;
}

PyObject* ApplicationPy::sGetImportType(PyObject* /*self*/, PyObject* args)
{
    char* psKey = nullptr;

    if (!PyArg_ParseTuple(args, "|s", &psKey)) {
        return nullptr;
    }

    if (psKey) {
        Py::List list;
        std::vector<std::string> modules = GetApplication().getImportModules(psKey);
        for (const auto& it : modules) {
            list.append(Py::String(it));
        }

        return Py::new_reference_to(list);
    }

    Py::Dict dict;
    std::vector<std::string> types = GetApplication().getImportTypes();
    for (const auto& it : types) {
        std::vector<std::string> modules = GetApplication().getImportModules(it.c_str());
        if (modules.empty()) {
            dict.setItem(it.c_str(), Py::None());
        }
        else if (modules.size() == 1) {
            dict.setItem(it.c_str(), Py::String(modules.front()));
        }
        else {
            Py::List list;
            for (const auto& jt : modules) {
                list.append(Py::String(jt));
            }
            dict.setItem(it.c_str(), list);
        }
    }

    return Py::new_reference_to(dict);
}

PyObject* ApplicationPy::sAddExportType(PyObject* /*self*/, PyObject* args)
{
    char *psKey {};
    char *psMod {};

    if (!PyArg_ParseTuple(args, "ss", &psKey, &psMod)) {
        return nullptr;
    }

    GetApplication().addExportType(psKey, psMod);

    Py_Return;
}

PyObject* ApplicationPy::sAddTranslatableExportType(PyObject* /*self*/, PyObject* args)
{
    char *description {};
    PyObject *pyExtensions {};
    char *moduleName {};

    if (!PyArg_ParseTuple(args, "sOs", &description, &pyExtensions, &moduleName)) {
        return nullptr;
    }

    if (!PyList_Check(pyExtensions)) {
        PyErr_SetString(PyExc_TypeError,
                        "Expected a list of strings as second argument");
        return nullptr;
    }

    Py_ssize_t n = PyList_Size(pyExtensions);

    std::vector<std::string> extensions;
    for (Py_ssize_t i = 0; i < n; ++i) {
        PyObject *item = PyList_GetItem(pyExtensions, i);

        if (!PyUnicode_Check(item)) {
            PyErr_SetString(PyExc_TypeError,
                            "Extensions list elements must be strings");
            return nullptr;
        }

        const char *value = PyUnicode_AsUTF8(item);
        if (!value) {
            return nullptr;
        }

        extensions.emplace_back(value);
    }

    GetApplication().addTranslatableExportType(description, extensions, moduleName);

    Py_Return;
}

PyObject* ApplicationPy::sChangeExportModule(PyObject* /*self*/, PyObject* args)
{
    char *key {};
    char *oldMod {};
    char *newMod {};

    if (!PyArg_ParseTuple(args, "sss", &key, &oldMod, &newMod)) {
        return nullptr;
    }

    GetApplication().changeExportModule(key, oldMod, newMod);

    Py_Return;
}

PyObject* ApplicationPy::sGetExportType(PyObject* /*self*/, PyObject* args)
{
    char* psKey = nullptr;

    if (!PyArg_ParseTuple(args, "|s", &psKey)) {
        return nullptr;
    }

    if (psKey) {
        Py::List list;
        std::vector<std::string> modules = GetApplication().getExportModules(psKey);
        for (const auto& it : modules) {
            list.append(Py::String(it));
        }

        return Py::new_reference_to(list);
    }

    Py::Dict dict;
    std::vector<std::string> types = GetApplication().getExportTypes();
    for (const auto& it : types) {
        std::vector<std::string> modules = GetApplication().getExportModules(it.c_str());
        if (modules.empty()) {
            dict.setItem(it.c_str(), Py::None());
        }
        else if (modules.size() == 1) {
            dict.setItem(it.c_str(), Py::String(modules.front()));
        }
        else {
            Py::List list;
            for (const auto& jt : modules) {
                list.append(Py::String(jt));
            }
            dict.setItem(it.c_str(), list);
        }
    }

    return Py::new_reference_to(dict);
}

PyObject* ApplicationPy::sGetResourceDir(PyObject* /*self*/, PyObject* args)
{
    if (!PyArg_ParseTuple(args, "")) {
        return nullptr;
    }

    Py::String datadir(Application::getResourceDir(), "utf-8");
    return Py::new_reference_to(datadir);
}

PyObject* ApplicationPy::sGetLibraryDir(PyObject* /*self*/, PyObject* args)
{
    if (!PyArg_ParseTuple(args, "")) {
        return nullptr;
    }

    Py::String datadir(Application::getLibraryDir(), "utf-8");
    return Py::new_reference_to(datadir);
}

PyObject* ApplicationPy::sGetTempPath(PyObject* /*self*/, PyObject* args)
{
    if (!PyArg_ParseTuple(args, "")) {
        return nullptr;
    }

    Py::String datadir(Application::getTempPath(), "utf-8");
    return Py::new_reference_to(datadir);
}

PyObject* ApplicationPy::sGetUserCachePath(PyObject* /*self*/, PyObject* args)
{
    if (!PyArg_ParseTuple(args, "")) {
        return nullptr;
    }

    Py::String datadir(Application::getUserCachePath(), "utf-8");
    return Py::new_reference_to(datadir);
}

PyObject* ApplicationPy::sGetUserConfigDir(PyObject* /*self*/, PyObject* args)
{
    if (!PyArg_ParseTuple(args, "")) {
        return nullptr;
    }

    Py::String datadir(Application::getUserConfigPath(), "utf-8");
    return Py::new_reference_to(datadir);
}

PyObject* ApplicationPy::sGetUserAppDataDir(PyObject* /*self*/, PyObject* args)
{
    if (!PyArg_ParseTuple(args, "")) {
        return nullptr;
    }

    Py::String user_data_dir(Application::getUserAppDataDir(), "utf-8");
    return Py::new_reference_to(user_data_dir);
}

PyObject* ApplicationPy::sGetUserMacroDir(PyObject* /*self*/, PyObject* args)
{
    PyObject* actual = Py_False;
    if (!PyArg_ParseTuple(args, "|O!", &PyBool_Type, &actual)) {
        return nullptr;
    }

    std::string macroDir = Application::getUserMacroDir();
    if (Base::asBoolean(actual)) {
        macroDir = App::GetApplication()
                       .GetParameterGroupByPath("User parameter:BaseApp/Preferences/Macro")
                       ->GetASCII("MacroPath", macroDir.c_str());
        std::replace(macroDir.begin(), macroDir.end(), '/', PATHSEP);
    }

    Py::String user_macro_dir(macroDir, "utf-8");
    return Py::new_reference_to(user_macro_dir);
}

PyObject* ApplicationPy::sGetHelpDir(PyObject* /*self*/, PyObject* args)
{
    if (!PyArg_ParseTuple(args, "")) {
        return nullptr;
    }

    Py::String user_macro_dir(Application::getHelpDir(), "utf-8");
    return Py::new_reference_to(user_macro_dir);
}

PyObject* ApplicationPy::sGetHomePath(PyObject* /*self*/, PyObject* args)
{
    if (!PyArg_ParseTuple(args, "")) {
        return nullptr;
    }

    Py::String homedir(Application::getHomePath(), "utf-8");
    return Py::new_reference_to(homedir);
}

PyObject* ApplicationPy::sListDocuments(PyObject* /*self*/, PyObject* args)
{
    PyObject* sort = Py_False;
    if (!PyArg_ParseTuple(args, "|O!", &PyBool_Type, &sort)) {
        return nullptr;
    }
    PY_TRY
    {
        PyObject* pDict = PyDict_New();
        PyObject* pKey {};
        Base::PyObjectBase* pValue {};

        std::vector<Document*> docs = GetApplication().getDocuments();
        ;
        if (Base::asBoolean(sort)) {
            docs = Document::getDependentDocuments(docs, true);
        }

        for (auto doc : docs) {
            pKey = PyUnicode_FromString(doc->getName());
            // GetPyObject() increments
            pValue = static_cast<Base::PyObjectBase*>(doc->getPyObject());
            PyDict_SetItem(pDict, pKey, pValue);
            // now we can decrement again as PyDict_SetItem also has incremented
            pValue->DecRef();
        }

        return pDict;
    }
    PY_CATCH;
}

PyObject* ApplicationPy::sAddDocumentObserver(PyObject* /*self*/, PyObject* args)
{
    PyObject* o {};
    if (!PyArg_ParseTuple(args, "O", &o)) {
        return nullptr;
    }
    PY_TRY
    {
        DocumentObserverPython::addObserver(Py::Object(o));
        Py_Return;
    }
    PY_CATCH;
}

PyObject* ApplicationPy::sRemoveDocumentObserver(PyObject* /*self*/, PyObject* args)
{
    PyObject* o {};
    if (!PyArg_ParseTuple(args, "O", &o)) {
        return nullptr;
    }
    PY_TRY
    {
        DocumentObserverPython::removeObserver(Py::Object(o));
        Py_Return;
    }
    PY_CATCH;
}

PyObject* ApplicationPy::sSetLogLevel(PyObject* /*self*/, PyObject* args)
{
    char* tag {};
    PyObject* pcObj {};
    if (!PyArg_ParseTuple(args, "sO", &tag, &pcObj)) {
        return nullptr;
    }
    PY_TRY
    {
        int l {};
        if (PyUnicode_Check(pcObj)) {
            const char* pstr = PyUnicode_AsUTF8(pcObj);
            if (strcmp(pstr, "Log") == 0) {
                l = FC_LOGLEVEL_LOG;
            }
            else if (strcmp(pstr, "Warning") == 0) {
                l = FC_LOGLEVEL_WARN;
            }
            else if (strcmp(pstr, "Message") == 0) {
                l = FC_LOGLEVEL_MSG;
            }
            else if (strcmp(pstr, "Error") == 0) {
                l = FC_LOGLEVEL_ERR;
            }
            else if (strcmp(pstr, "Trace") == 0) {
                l = FC_LOGLEVEL_TRACE;
            }
            else if (strcmp(pstr, "Default") == 0) {
                l = FC_LOGLEVEL_DEFAULT;
            }
            else {
                Py_Error(PyExc_ValueError,
                         "Unknown Log Level (use 'Default', 'Error', 'Warning', 'Message', 'Log', "
                         "'Trace' or an integer)");
                return nullptr;
            }
        }
        else {
            l = static_cast<int>(PyLong_AsLong(pcObj));
        }
        GetApplication()
            .GetParameterGroupByPath("User parameter:BaseApp/LogLevels")
            ->SetInt(tag, l);
        if (strcmp(tag, "Default") == 0) {
#ifndef FC_DEBUG
            if (l >= 0) {
                Base::Console().setDefaultLogLevel(l);
            }
#endif
        }
        else if (strcmp(tag, "DebugDefault") == 0) {
#ifdef FC_DEBUG
            if (l >= 0) {
                Base::Console().setDefaultLogLevel(l);
            }
#endif
        }
        else {
            *Base::Console().getLogLevel(tag) = l;
        }
        Py_INCREF(Py_None);
        return Py_None;
    }
    PY_CATCH;
}

PyObject* ApplicationPy::sGetLogLevel(PyObject* /*self*/, PyObject* args)
{
    char* tag {};
    if (!PyArg_ParseTuple(args, "s", &tag)) {
        return nullptr;
    }

    PY_TRY
    {
        int l = -1;
        if (strcmp(tag, "Default") == 0) {
#ifdef FC_DEBUG
            l = static_cast<int>(GetApplication().GetUserParameter().GetGroup("BaseApp/LogLevels")->GetInt(tag, -1));
#endif
        }
        else if (strcmp(tag, "DebugDefault") == 0) {
#ifndef FC_DEBUG
            l = GetApplication().GetUserParameter().GetGroup("BaseApp/LogLevels")->GetInt(tag, -1);
#endif
        }
        else {
            int* pl = Base::Console().getLogLevel(tag, false);
            l = pl ? *pl : -1;
        }
        // For performance reason, we only output integer value
        return Py_BuildValue("i", Base::Console().logLevel(l));
    }
    PY_CATCH;
}

PyObject* ApplicationPy::sCheckLinkDepth(PyObject* /*self*/, PyObject* args)
{
    short depth = 0;
    if (!PyArg_ParseTuple(args, "h", &depth)) {
        return nullptr;
    }

    PY_TRY
    {
        return Py::new_reference_to(
            Py::Long(GetApplication().checkLinkDepth(depth, MessageOption::Throw)));
    }
    PY_CATCH;
}

PyObject* ApplicationPy::sGetLinksTo(PyObject* /*self*/, PyObject* args)
{
    PyObject* pyobj = Py_None;
    int options = 0;
    short count = 0;
    if (!PyArg_ParseTuple(args, "|Oih", &pyobj, &options, &count)) {
        return nullptr;
    }

    PY_TRY
    {
        Base::PyTypeCheck(&pyobj,
                          &DocumentObjectPy::Type,
                          "Expect the first argument of type App.DocumentObject or None");
        DocumentObject* obj = nullptr;
        if (pyobj) {
            obj = static_cast<DocumentObjectPy*>(pyobj)->getDocumentObjectPtr();
        }

        auto links = GetApplication().getLinksTo(obj, options, count);
        Py::Tuple ret(static_cast<int>(links.size()));
        int i = 0;
        for (auto o : links) {
            ret.setItem(i++, Py::Object(o->getPyObject(), true));
        }

        return Py::new_reference_to(ret);
    }
    PY_CATCH;
}

PyObject* ApplicationPy::sGetDependentObjects(PyObject* /*self*/, PyObject* args)
{
    PyObject* obj {};
    int options = 0;
    if (!PyArg_ParseTuple(args, "O|i", &obj, &options)) {
        return nullptr;
    }

    std::vector<App::DocumentObject*> objs;
    if (PySequence_Check(obj)) {
        Py::Sequence seq(obj);
        for (const auto& py : seq) {
            if (!PyObject_TypeCheck(py.ptr(), &DocumentObjectPy::Type)) {
                PyErr_SetString(PyExc_TypeError,
                                "Expect element in sequence to be of type document object");
                return nullptr;
            }
            objs.push_back(static_cast<DocumentObjectPy*>(py.ptr())->getDocumentObjectPtr());
        }
    }
    else if (!PyObject_TypeCheck(obj, &DocumentObjectPy::Type)) {
        PyErr_SetString(
            PyExc_TypeError,
            "Expect first argument to be either a document object or sequence of document objects");
        return nullptr;
    }
    else {
        objs.push_back(static_cast<DocumentObjectPy*>(obj)->getDocumentObjectPtr());
    }

    PY_TRY
    {
        auto ret = App::Document::getDependencyList(objs, options);

        Py::Tuple tuple(static_cast<int>(ret.size()));
        for (size_t i = 0; i < ret.size(); ++i) {
            tuple.setItem(static_cast<int>(i), Py::Object(ret[i]->getPyObject(), true));
        }
        return Py::new_reference_to(tuple);
    }
    PY_CATCH;
}


PyObject* ApplicationPy::sSetActiveTransaction(PyObject* /*self*/, PyObject* args)
{
    char* name {};
    PyObject* persist = Py_False; // Not used
    if (!PyArg_ParseTuple(args, "s|O!", &name, &PyBool_Type, &persist)) {
        return nullptr;
    }

    PY_TRY
    {
        Py::Long ret(GetApplication().setActiveTransaction(TransactionName {.name=name, .temporary=false}));
        return Py::new_reference_to(ret);
    }
    PY_CATCH;
}

PyObject* ApplicationPy::sGetActiveTransaction(PyObject* /*self*/, PyObject* args)
{
    if (!PyArg_ParseTuple(args, "")) {
        return nullptr;
    }

    PY_TRY
    {
        int id = 0;
        std::string name = "";
        if (Document* doc = GetApplication().getActiveDocument()) {
            id = doc->getBookedTransactionID();
            name = GetApplication().getTransactionName(id);
        }
        if (name.empty() || id <= 0) {
            Py_Return;
        }
        Py::Tuple ret(2);
        ret.setItem(0, Py::String(name));
        ret.setItem(1, Py::Long(id));
        return Py::new_reference_to(ret);
    }
    PY_CATCH;
}

PyObject* ApplicationPy::sCloseActiveTransaction(PyObject* /*self*/, PyObject* args)
{
    PyObject* abort = Py_False;
    int id = 0;
    if (!PyArg_ParseTuple(args, "|O!i", &PyBool_Type, &abort, &id)) {
        return nullptr;
    }

    PY_TRY
    {
        TransactionCloseMode mode = Base::asBoolean(abort)
            ? TransactionCloseMode::Abort
            : TransactionCloseMode::Commit;
        GetApplication().closeActiveTransaction(mode, id);
        Py_Return;
    }
    PY_CATCH;
}

PyObject* ApplicationPy::sCheckAbort(PyObject* /*self*/, PyObject* args)
{
    if (!PyArg_ParseTuple(args, "")) {
        return nullptr;
    }

    PY_TRY
    {
        Base::Sequencer().checkAbort();
        Py_Return;
    }
    PY_CATCH
}

PyObject* ApplicationPy::sGetDecodedMappedName(PyObject* /*self*/, PyObject* args)
{
    const char* inputName;

    if (!PyArg_ParseTuple(args, "s", &inputName)) {
        return nullptr;
    }

    Data::MappedName inputMappedName {inputName};
    const Data::DecodedMappedName& decodedName = inputMappedName.getDecodedMappedName();

    PyObject* returnList = PyList_New(0);

    auto stringVectorToPyList = [](const std::vector<std::string>& vector) -> PyObject* {
        PyObject* pyList = PyList_New(0);

        for (const std::string& vectorString : vector) {
            PyList_Append(pyList, PyUnicode_DecodeUTF8(vectorString.c_str(), vectorString.size(), nullptr));
        }

        return pyList;
    };

    for (const Data::DecodedMappedSection& loopSection : decodedName) {
        PyObject* sectionDict = PyDict_New();

        PyDict_SetItemString(sectionDict, "referenceIDs", stringVectorToPyList(loopSection.referenceIDs));
        PyDict_SetItemString(sectionDict, "linkedNames", stringVectorToPyList(loopSection.linkedNames));
        PyDict_SetItemString(sectionDict, "iterationTag", PyUnicode_DecodeUTF8(loopSection.iterationTag.c_str(), loopSection.iterationTag.size(), nullptr));
        PyDict_SetItemString(sectionDict, "opCode", PyUnicode_DecodeUTF8(loopSection.opCode.c_str(), loopSection.opCode.size(), nullptr));
        PyDict_SetItemString(sectionDict, "index", PyUnicode_DecodeUTF8(loopSection.index.c_str(), loopSection.index.size(), nullptr));
        PyDict_SetItemString(sectionDict, "elementType", PyUnicode_DecodeUTF8(&loopSection.elementType, 1, nullptr));
        PyDict_SetItemString(sectionDict, "duplicateCount", PyUnicode_DecodeUTF8(loopSection.duplicateCount.c_str(), loopSection.duplicateCount.size(), nullptr));
        PyDict_SetItemString(sectionDict, "mapperFlags", stringVectorToPyList(loopSection.mapperFlags));
        PyDict_SetItemString(sectionDict, "connectedElements", stringVectorToPyList(loopSection.connectedElements));
    
        PyList_Append(returnList, sectionDict);
    }

    return returnList;
}

PyObject* ApplicationPy::sMakeEncodedSection(PyObject* /*self*/, PyObject* args, PyObject* keywds)
{
    static const std::array<const char*, 10> encodedNameArgs {
        "referenceIDs",
        "linkedNames",
        "iterationTag",
        "opCode",
        "index",
        "elementType",
        "duplicateCount",
        "mapperFlags",
        "connectedElements",
        nullptr
    };

    PyObject* referenceIDs = nullptr;
    PyObject* linkedNames = nullptr;
    const char* iterationTag = nullptr;
    const char* opCode = nullptr;
    const char* index = nullptr;
    const char* elementType = nullptr;
    const char* duplicateCount = nullptr;
    PyObject* mapperFlags = nullptr;
    PyObject* connectedElements = nullptr;

    if (!Base::Wrapped_ParseTupleAndKeywords(
            args,
            keywds,
            "|OOsssssOO",
            encodedNameArgs,
            &referenceIDs,
            &linkedNames,
            &iterationTag,
            &opCode,
            &index,
            &elementType,
            &duplicateCount,
            &mapperFlags,
            &connectedElements
        ))
    {
        return nullptr;
    }

    if (iterationTag == nullptr) {
        iterationTag = "0";
    }

    if (opCode == nullptr) {
        opCode = "MKR";
    }

    if (index == nullptr) {
        index = "0";
    }

    if (elementType == nullptr) {
        elementType = "E";
    }

    if (duplicateCount == nullptr) {
        duplicateCount = "0";
    }

    auto PyListToStringVector = [](PyObject* pyList) -> std::vector<std::string> {
        std::vector<std::string> returnVector;

        if (pyList != nullptr) {
            if (PyList_Check(pyList)) {
                Py_ssize_t pyListSize = PyList_Size(pyList);

                for (Py_ssize_t i = 0; i < pyListSize; i++) {
                    PyObject *item = PyList_GetItem(pyList, i);
                        
                    if (item != nullptr) {
                        if (PyUnicode_Check(item)) {
                            returnVector.emplace_back(PyUnicode_AsUTF8(item));
                        }
                    }
                }
            }
        }

        return returnVector;
    };

    std::string mappedSection = Data::MappedName::makeEncodedSection(
        PyListToStringVector(referenceIDs),
        PyListToStringVector(linkedNames),
        {iterationTag},
        opCode,
        {index},
        elementType[0],
        {duplicateCount},
        PyListToStringVector(mapperFlags),
        PyListToStringVector(connectedElements)
    );

    return PyUnicode_DecodeUTF8(mappedSection.c_str(), mappedSection.size(), nullptr);
}

PyObject* ApplicationPy::sGetNameAncestors(PyObject* /*self*/, PyObject* args)
{
    const char* name {};
    if (!PyArg_ParseTuple(args, "s", &name)) {
        return nullptr;
    }

    PY_TRY
    {
        Data::NameAncestry ancestry;
        Py::List list;
        // The solver's view: interned names expanded (ops#6)
        const std::string plain = Data::NameTable::instance().toPlain(name);
        for (const auto& ancestor : ancestry.ancestorNames(plain)) {
            list.append(Py::String(ancestor));
        }
        return Py::new_reference_to(list);
    }
    PY_CATCH;
}

PyObject* ApplicationPy::sIsPieceOf(PyObject* /*self*/, PyObject* args)
{
    const char* name {};
    const char* oldName {};
    if (!PyArg_ParseTuple(args, "ss", &name, &oldName)) {
        return nullptr;
    }

    PY_TRY
    {
        const auto& table = Data::NameTable::instance();
        return Py::new_reference_to(Py::Boolean(
            Data::NameAncestry::isPieceOf(table.toPlain(name), table.toPlain(oldName))
        ));
    }
    PY_CATCH;
}

PyObject* ApplicationPy::sExpandMappedName(PyObject* /*self*/, PyObject* args)
{
    const char* name {};
    if (!PyArg_ParseTuple(args, "s", &name)) {
        return nullptr;
    }

    PY_TRY
    {
        return Py::new_reference_to(Py::String(Data::NameTable::instance().toPlain(name)));
    }
    PY_CATCH;
}

PyObject* ApplicationPy::sInternMappedName(PyObject* /*self*/, PyObject* args)
{
    const char* name {};
    if (!PyArg_ParseTuple(args, "s", &name)) {
        return nullptr;
    }

    PY_TRY
    {
        return Py::new_reference_to(Py::String(Data::NameTable::instance().toInterned(name)));
    }
    PY_CATCH;
}

PyObject* ApplicationPy::sGetMappedNameId(PyObject* /*self*/, PyObject* args)
{
    const char* name {};
    if (!PyArg_ParseTuple(args, "s", &name)) {
        return nullptr;
    }

    PY_TRY
    {
        auto id = Data::NameTable::instance().internName(name);
        if (!id) {
            Py_Return;
        }
        return Py::new_reference_to(Py::String(id->toBase32()));
    }
    PY_CATCH;
}

PyObject* ApplicationPy::sGetNameTableContentId(PyObject* /*self*/, PyObject* args)
{
    const char* content {};
    if (!PyArg_ParseTuple(args, "s", &content)) {
        return nullptr;
    }

    PY_TRY
    {
        // As a file's entry is read (ops#6 T2): the content as it is, not interned
        auto id = Data::NameTable::instance().idOf(content);
        return Py::new_reference_to(Py::String(id.toBase32()));
    }
    PY_CATCH;
}

PyObject* ApplicationPy::sGetNameTableEntry(PyObject* /*self*/, PyObject* args)
{
    const char* text {};
    if (!PyArg_ParseTuple(args, "s", &text)) {
        return nullptr;
    }

    PY_TRY
    {
        std::string_view idText(text);
        if (!idText.empty() && idText.front() == Data::NameTable::Marker) {
            idText.remove_prefix(1);
        }
        auto id = Data::NameId::fromBase32(idText);
        if (!id) {
            throw Py::ValueError(std::string("Not a name ID: ") + text);
        }
        auto& table = Data::NameTable::instance();
        auto content = table.lookup(*id);
        if (!content) {
            Py_Return;
        }
        Py::Tuple entry(2);
        entry.setItem(0, Py::String(*content));
        entry.setItem(1, Py::Long(table.depth(*id)));
        return Py::new_reference_to(entry);
    }
    PY_CATCH;
}

PyObject* ApplicationPy::sInsertNameTableEntryForTesting(PyObject* /*self*/, PyObject* args)
{
    const char* text {};
    const char* content {};
    if (!PyArg_ParseTuple(args, "ss", &text, &content)) {
        return nullptr;
    }

    PY_TRY
    {
        std::string_view idText(text);
        if (!idText.empty() && idText.front() == Data::NameTable::Marker) {
            idText.remove_prefix(1);
        }
        auto id = Data::NameId::fromBase32(idText);
        if (!id) {
            throw Py::ValueError(std::string("Not a name ID: ") + text);
        }
        return Py::new_reference_to(
            Py::Boolean(Data::NameTable::instance().insertForTesting(*id, content))
        );
    }
    PY_CATCH;
}

PyObject* ApplicationPy::sGetReferenceReport(PyObject* /*self*/, PyObject* args)
{
    PyObject* pyObj {};
    if (!PyArg_ParseTuple(args, "O!", &DocumentObjectPy::Type, &pyObj)) {
        return nullptr;
    }

    PY_TRY
    {
        auto obj = static_cast<DocumentObjectPy*>(pyObj)->getDocumentObjectPtr();
        Py::List list;
        const char* warning = obj->getWarningDescription();
        auto distanceOf = [](double distance) -> Py::Object {
            if (std::isnan(distance)) {
                return Py::None();
            }
            return Py::Float(distance);
        };
        for (const auto& row : referenceRows(obj)) {
            Py::Dict dict;
            Py::List candidates;
            Py::List candidateNames;
            Py::List candidateRoles;
            Py::List candidateDistances;
            Py::List pieces;
            dict.setItem("property", Py::String(row.property));
            dict.setItem("index", Py::Long(row.index));
            dict.setItem("sub", Py::String(row.sub));
            for (const auto& candidate : row.candidates) {
                candidates.append(Py::String(candidate.index));
                candidateNames.append(Py::String(candidate.name));
                candidateRoles.append(Py::String(candidate.role));
                candidateDistances.append(distanceOf(candidate.distance));
            }
            for (const auto& piece : row.pieces) {
                pieces.append(Py::String(piece));
            }
            dict.setItem("old", Py::String(row.oldName));
            dict.setItem("status", Py::String(row.status));
            dict.setItem("tier", Py::Long(row.tier));
            dict.setItem("new", Py::String(row.newIndex));
            dict.setItem("evidence", Py::String(row.evidence));
            dict.setItem("target", Py::String(row.target));
            dict.setItem("candidates", candidates);
            dict.setItem("candidate_names", candidateNames);
            dict.setItem("candidate_roles", candidateRoles);
            dict.setItem("candidate_distances", candidateDistances);
            dict.setItem("pieces", pieces);
            // The guess record (ops#127): its kind, the original and the alternatives.
            Py::Dict original;
            if (row.hasOriginal) {
                original.setItem("index", Py::String(row.originalIndex));
                original.setItem("name", Py::String(row.originalName));
            }
            Py::List alternatives;
            for (const auto& alternative : row.alternatives) {
                Py::Dict item;
                item.setItem("index", Py::String(alternative.index));
                item.setItem("role", Py::String(alternative.role));
                item.setItem("distance", distanceOf(alternative.distance));
                alternatives.append(item);
            }
            dict.setItem("guess_kind", Py::String(row.guessKind));
            dict.setItem("original", original);
            dict.setItem("alternatives", alternatives);
            dict.setItem("headline", Py::String(row.headline));
            dict.setItem("warning", Py::String(warning ? warning : ""));
            // The warning's level (ops#391): the quieter one names only references found again
            // in the same place
            dict.setItem(
                "warning_level",
                Py::String(
                    !warning || !obj->isWarning()                  ? ""
                        : ReferenceReport::isSamePlaceWarning(obj) ? "same-place"
                                                                   : "normal"
                )
            );
            list.append(dict);
        }
        return Py::new_reference_to(list);
    }
    PY_CATCH;
}

namespace
{
// The property holding reference \a index of \a obj's link property \a property, and the
// reference's position there (a PropertyXLinkSubList's link for its references).
std::pair<PropertyLinkBase*, int>
referenceSlot(DocumentObject* obj, const char* property, int index)
{
    for (const auto& slot : ReferenceReport::slotsOf(obj)) {
        if (slot.property == property && slot.index == index) {
            return {const_cast<PropertyLinkBase*>(slot.prop), slot.localIndex};
        }
    }
    throw Base::ValueError("No element reference " + std::string(property) + "["
                           + std::to_string(index) + "]");
}
}  // namespace

PyObject* ApplicationPy::sRepairReference(PyObject* /*self*/, PyObject* args)
{
    PyObject* pyObj {};
    const char* property {};
    int index {};
    const char* candidate {};
    PyObject* force = Py_False;
    if (!PyArg_ParseTuple(args,
                          "O!sis|O!",
                          &DocumentObjectPy::Type,
                          &pyObj,
                          &property,
                          &index,
                          &candidate,
                          &PyBool_Type,
                          &force)) {
        return nullptr;
    }

    PY_TRY
    {
        // The repair is written as the solver writes a resolution (applyResolutions()): the sub
        // keeps its sub-object path and gets the candidate's shadow, and the owner is told
        // through onUpdateElementReference(), so whatever it keeps per reference follows (a
        // sketch's external geometry, ops#72). The other references keep theirs. The repaired
        // reference loses its `from` and its guess record (ops#127).
        auto obj = static_cast<DocumentObjectPy*>(pyObj)->getDocumentObjectPtr();
        auto [prop, localIndex] = referenceSlot(obj, property, index);
        App::repairReference(prop, localIndex, candidate, PyObject_IsTrue(force) != 0);
        Py_Return;
    }
    PY_CATCH;
}

PyObject* ApplicationPy::sAcceptReference(PyObject* /*self*/, PyObject* args)
{
    PyObject* pyObj {};
    const char* property {};
    int index {};
    if (!PyArg_ParseTuple(args, "O!si", &DocumentObjectPy::Type, &pyObj, &property, &index)) {
        return nullptr;
    }

    PY_TRY
    {
        auto obj = static_cast<DocumentObjectPy*>(pyObj)->getDocumentObjectPtr();
        auto [prop, localIndex] = referenceSlot(obj, property, index);
        App::acceptReference(prop, localIndex);
        Py_Return;
    }
    PY_CATCH;
}

PyObject* ApplicationPy::sMarkReferenceBroken(PyObject* /*self*/, PyObject* args)
{
    PyObject* pyObj {};
    const char* property {};
    int index {};
    if (!PyArg_ParseTuple(args, "O!si", &DocumentObjectPy::Type, &pyObj, &property, &index)) {
        return nullptr;
    }

    PY_TRY
    {
        auto obj = static_cast<DocumentObjectPy*>(pyObj)->getDocumentObjectPtr();
        auto [prop, localIndex] = referenceSlot(obj, property, index);
        App::markReferenceBroken(prop, localIndex);
        Py_Return;
    }
    PY_CATCH;
}

PyObject* ApplicationPy::sGetForkRelease(PyObject* /*self*/, PyObject* args)
{
    PyObject* pyDoc = nullptr;
    if (!PyArg_ParseTuple(args, "|O!", &DocumentPy::Type, &pyDoc)) {
        return nullptr;
    }

    PY_TRY
    {
        if (!pyDoc) {
            return Py::new_reference_to(Py::Long(ForkRelease));
        }
        auto doc = static_cast<DocumentPy*>(pyDoc)->getDocumentPtr();
        if (!doc) {
            PyErr_SetString(PyExc_RuntimeError, "Invalid document");
            return nullptr;
        }
        return Py::new_reference_to(Py::Long(forkReleaseOf(doc)));
    }
    PY_CATCH;
}

PyObject* ApplicationPy::sGetNewerFormat(PyObject* /*self*/, PyObject* args)
{
    PyObject* pyDoc = nullptr;
    if (!PyArg_ParseTuple(args, "O!", &DocumentPy::Type, &pyDoc)) {
        return nullptr;
    }

    PY_TRY
    {
        auto doc = static_cast<DocumentPy*>(pyDoc)->getDocumentPtr();
        if (!doc) {
            PyErr_SetString(PyExc_RuntimeError, "Invalid document");
            return nullptr;
        }
        return Py::new_reference_to(Py::String(newerFormatMessage(doc)));
    }
    PY_CATCH;
}

// FreeCAD-CH ops#323 PR E1: what the difference check at an open leaves out (ForkRelease.h)
PyObject* ApplicationPy::sGetRestoreTouches(PyObject* /*self*/, PyObject* args)
{
    PyObject* pyDoc = nullptr;
    if (!PyArg_ParseTuple(args, "O!", &DocumentPy::Type, &pyDoc)) {
        return nullptr;
    }

    PY_TRY
    {
        auto doc = static_cast<DocumentPy*>(pyDoc)->getDocumentPtr();
        if (!doc) {
            PyErr_SetString(PyExc_RuntimeError, "Invalid document");
            return nullptr;
        }
        Py::Dict out;
        for (const auto& [name, reason] : restoreTouchesOf(doc)) {
            out.setItem(Py::String(name), Py::String(reason));
        }
        return Py::new_reference_to(out);
    }
    PY_CATCH;
}

PyObject* ApplicationPy::sSetCompatFlag(PyObject* /*self*/, PyObject* args)
{
    PyObject* pyDoc = nullptr;
    const char* name = nullptr;
    const char* message = nullptr;
    int bound = 0;
    if (!PyArg_ParseTuple(args, "O!ss|p", &DocumentPy::Type, &pyDoc, &name, &message, &bound)) {
        return nullptr;
    }

    PY_TRY
    {
        auto doc = static_cast<DocumentPy*>(pyDoc)->getDocumentPtr();
        if (!doc) {
            PyErr_SetString(PyExc_RuntimeError, "Invalid document");
            return nullptr;
        }
        const std::string flag(name);
        // ResultsCurrent: the check's cache vouches for every result the file holds (ops#1491)
        // OlderResults: opened as saved, for a Revert (ops#1556)
        // CheckErrors, CheckWarnings: what got worse in the check's recompute, cleared by the message
        // that tells it (ops#1599)
        if (flag != "LegacyCopy" && flag != "NoLegacyCopy" && flag != "ResultsCurrent"
            && flag != "OlderResults" && flag != "CheckErrors" && flag != "CheckWarnings") {
            PyErr_Format(PyExc_ValueError,
                         "Unknown flag '%s' (LegacyCopy, NoLegacyCopy, ResultsCurrent, OlderResults, "
                         "CheckErrors, CheckWarnings)",
                         name);
            return nullptr;
        }
        setCompatFlag(doc, flag, message, bound != 0);
        Py_Return;
    }
    PY_CATCH;
}

PyObject* ApplicationPy::sGetCompatFlag(PyObject* /*self*/, PyObject* args)
{
    PyObject* pyDoc = nullptr;
    const char* name = nullptr;
    if (!PyArg_ParseTuple(args, "O!s", &DocumentPy::Type, &pyDoc, &name)) {
        return nullptr;
    }

    PY_TRY
    {
        auto doc = static_cast<DocumentPy*>(pyDoc)->getDocumentPtr();
        if (!doc) {
            PyErr_SetString(PyExc_RuntimeError, "Invalid document");
            return nullptr;
        }
        return Py::new_reference_to(Py::String(compatFlag(doc, name)));
    }
    PY_CATCH;
}

// FreeCAD-CH ops#1556: the release whose results a document holds (ForkRelease.h)
PyObject* ApplicationPy::sSetOlderResults(PyObject* /*self*/, PyObject* args)
{
    PyObject* pyDoc = nullptr;
    int release = 0;
    const char* file = "";
    if (!PyArg_ParseTuple(args, "O!i|s", &DocumentPy::Type, &pyDoc, &release, &file)) {
        return nullptr;
    }

    PY_TRY
    {
        auto doc = static_cast<DocumentPy*>(pyDoc)->getDocumentPtr();
        if (!doc) {
            PyErr_SetString(PyExc_RuntimeError, "Invalid document");
            return nullptr;
        }
        setOlderResults(doc, {release, file});
        Py_Return;
    }
    PY_CATCH;
}

PyObject* ApplicationPy::sGetOlderResults(PyObject* /*self*/, PyObject* args)
{
    PyObject* pyDoc = nullptr;
    if (!PyArg_ParseTuple(args, "O!", &DocumentPy::Type, &pyDoc)) {
        return nullptr;
    }

    PY_TRY
    {
        auto doc = static_cast<DocumentPy*>(pyDoc)->getDocumentPtr();
        if (!doc) {
            PyErr_SetString(PyExc_RuntimeError, "Invalid document");
            return nullptr;
        }
        const OlderResults results = olderResultsOf(doc);
        if (results.release <= 0) {
            Py_Return;
        }
        return Py::new_reference_to(
            Py::TupleN(Py::Long(results.release), Py::String(results.file)));
    }
    PY_CATCH;
}

PyObject* ApplicationPy::sGetEditsSinceOpen(PyObject* /*self*/, PyObject* args)
{
    PyObject* pyDoc = nullptr;
    if (!PyArg_ParseTuple(args, "O!", &DocumentPy::Type, &pyDoc)) {
        return nullptr;
    }

    PY_TRY
    {
        auto doc = static_cast<DocumentPy*>(pyDoc)->getDocumentPtr();
        if (!doc) {
            PyErr_SetString(PyExc_RuntimeError, "Invalid document");
            return nullptr;
        }
        Py::List out;
        for (const auto& name : editsSinceOpenNames(doc)) {
            out.append(Py::String(name));
        }
        return Py::new_reference_to(out);
    }
    PY_CATCH;
}

// FreeCAD-CH ops#1463: what the last end-of-open reference update took (ElementReferences.h)
PyObject* ApplicationPy::sGetOpenReferenceUpdate(PyObject* /*self*/, PyObject* args)
{
    if (!PyArg_ParseTuple(args, "")) {
        return nullptr;
    }
    PY_TRY
    {
        const auto& last = lastOpenReferenceUpdate();
        Py::Dict out;
        out.setItem("taken", Py::Long(static_cast<long>(last.taken)));
        out.setItem("skipped", Py::Long(static_cast<long>(last.skipped)));
        out.setItem("written", Py::Long(static_cast<long>(last.written)));
        out.setItem("twinBuilds", Py::Long(static_cast<long>(last.twinBuilds)));
        // The process's, for a test that counts them over a recompute
        out.setItem("twinBuildsInAll", Py::Long(static_cast<long>(twinIndexBuildCountForTesting())));
        Py::List documents;
        for (const auto& name : last.documents) {
            documents.append(Py::String(name));
        }
        out.setItem("documents", documents);
        return Py::new_reference_to(out);
    }
    PY_CATCH;
}

// FreeCAD-CH ops#317 PR E1: the variable name rules (notes/variables-studio.md section 1.3) for
// Python, as the import checks the names it gives.
PyObject* ApplicationPy::sCheckVariableName(PyObject* /*self*/, PyObject* args)
{
    char* name = nullptr;
    PyObject* pyHolder = Py_None;
    if (!PyArg_ParseTuple(args, "s|O", &name, &pyHolder)) {
        return nullptr;
    }

    PY_TRY
    {
        if (pyHolder == Py_None) {
            return Py::new_reference_to(Py::String(VariableLookup::checkVariableName(nullptr, name)));
        }
        if (PyObject_TypeCheck(pyHolder, &DocumentObjectPy::Type)) {
            auto holder = static_cast<DocumentObjectPy*>(pyHolder)->getDocumentObjectPtr();
            if (!holder) {  // a deleted object: its checks can't be made
                PyErr_SetString(PyExc_ReferenceError, "the holder object was deleted");
                return nullptr;
            }
            return Py::new_reference_to(Py::String(VariableLookup::checkVariableName(holder, name)));
        }
        if (PyUnicode_Check(pyHolder)) {
            // A type name: an object not made yet, checked against that type's own properties.
            const char* typeName = PyUnicode_AsUTF8(pyHolder);
            if (!typeName) {  // not encodable (a lone surrogate): the error is set
                return nullptr;
            }
            Base::Type type = Base::Type::fromName(typeName);
            if (type.isBad() || !type.isDerivedFrom(DocumentObject::getClassTypeId())
                || !type.canInstantiate()) {
                PyErr_Format(PyExc_ValueError, "'%s' isn't a document object type", typeName);
                return nullptr;
            }
            std::unique_ptr<DocumentObject> holder(
                static_cast<DocumentObject*>(type.createInstance())
            );
            return Py::new_reference_to(
                Py::String(VariableLookup::checkVariableName(holder.get(), name))
            );
        }
        PyErr_SetString(PyExc_TypeError, "holder must be a document object, a type name or None");
        return nullptr;
    }
    PY_CATCH;
}

// NOLINTEND(cppcoreguidelines-pro-type-*)
