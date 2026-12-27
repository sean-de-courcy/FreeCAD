// SPDX-License-Identifier: LGPL-2.1-or-later

/****************************************************************************
 *   FreeCAD-CH (ops#1419): the C++ side of the shell package               *
 ****************************************************************************/

#include <algorithm>
#include <cstring>
#include <map>
#include <set>
#include <string>
#include <vector>

#include <QAction>
#include <QApplication>
#include <QLayout>
#include <QPointer>
#include <QScrollArea>
#include <QTimer>
#include <QWidget>

#include <CXX/Extensions.hxx>
#include <fastsignals/signal.h>

#include <App/Application.h>
#include <App/Document.h>
#include <App/DocumentObject.h>
#include <App/PropertyLinks.h>
#include <Base/Console.h>
#include <Base/Exception.h>
#include <Base/Interpreter.h>
#include <Base/PyException.h>

#include "ChShell.h"
#include "Action.h"
#include "Application.h"
#include "Command.h"
#include "Document.h"
#include "DockWindowManager.h"
#include "MainWindow.h"
#include "MenuManager.h"
#include "PythonWrapper.h"
#include "TaskView/TaskView.h"
#include "ToolBarManager.h"
#include "ViewProviderDocumentObject.h"
#include "Workbench.h"
#include "WorkbenchManager.h"

namespace Gui::ChShell
{

namespace
{

bool shellInstalled = false;
std::string lastTool;

QPointer<TaskView::TaskView>& taskViewPointer()
{
    static QPointer<TaskView::TaskView> pointer;
    return pointer;
}

QPointer<QWidget>& variablesViewPointer()
{
    static QPointer<QWidget> pointer;
    return pointer;
}

QPointer<QWidget>& holder()
{
    static QPointer<QWidget> widget;
    return widget;
}

/// The commands the holder carries: the active workbench's and the shell's for its context
std::vector<std::string>& workbenchCommands()
{
    static std::vector<std::string> names;
    return names;
}

std::vector<std::string>& contextCommands()
{
    static std::vector<std::string> names;
    return names;
}

/** The commands that no menu or toolbar lists and whose only other place is a widget the shell
 * hides, where their keys are dead: Std_Recompute's action is on the classic tree (ops#1518) */
std::vector<std::string>& unlistedCommands()
{
    static std::vector<std::string> names {"Std_Recompute"};
    return names;
}

/// The holder's actions by the command that added them
std::map<std::string, std::vector<QPointer<QAction>>>& heldActions()
{
    static std::map<std::string, std::vector<QPointer<QAction>>> actions;
    return actions;
}

/** Makes the holder carry the lists' commands. Only the difference is touched: taking
 * every action off and adding some four hundred again cost about 35 ms at each change of
 * context or workbench (a tab switch, entering and leaving a sketch). */
void fillHolder()
{
    MainWindow* mw = getMainWindow();
    if (!mw) {
        return;
    }
    auto& widget = holder();
    auto& held = heldActions();
    if (!widget) {
        // zero size and out of the way, but shown: a hidden widget's shortcuts are dead
        widget = new QWidget(mw);
        widget->setObjectName(QStringLiteral("_fc_ch_shell_actions_"));
        widget->resize(0, 0);
        widget->move(QPoint(-100, -100));
        widget->show();
        held.clear();
    }
    auto& manager = Application::Instance->commandManager();
    std::set<std::string> wanted;
    for (const auto* names : {&workbenchCommands(), &contextCommands(), &unlistedCommands()}) {
        for (const auto& name : *names) {
            if (manager.getCommandByName(name.c_str())) {
                wanted.insert(name);
            }
        }
    }
    for (auto it = held.begin(); it != held.end();) {
        // a command whose action is gone was made anew since (a macro, a reloaded module)
        const bool stale = std::ranges::any_of(it->second, [](const QPointer<QAction>& action) {
            return action.isNull();
        });
        if (!stale && wanted.contains(it->first)) {
            ++it;
            continue;
        }
        for (const auto& action : it->second) {
            if (action) {
                widget->removeAction(action);
            }
        }
        it = held.erase(it);
    }
    for (const auto& name : wanted) {
        if (held.contains(name)) {
            continue;
        }
        const auto count = widget->actions().size();
        manager.addTo(name.c_str(), widget);
        std::vector<QPointer<QAction>> added;
        const auto now = widget->actions();
        for (auto i = count; i < now.size(); ++i) {
            added.emplace_back(now[i]);
        }
        held.emplace(name, std::move(added));
    }
}

void collect(const MenuItem* item, std::vector<std::string>& names)
{
    if (!item) {
        return;
    }
    for (const MenuItem* child : item->getItems()) {
        if (child->hasItems()) {
            collect(child, names);
        }
        else if (const std::string cmd = child->command(); !cmd.empty() && cmd != "Separator") {
            names.push_back(cmd);
        }
    }
}

void collect(const ToolBarItem* item, std::vector<std::string>& names)
{
    if (!item) {
        return;
    }
    for (const ToolBarItem* bar : item->getItems()) {
        for (const ToolBarItem* child : bar->getItems()) {
            if (const std::string& cmd = child->command(); !cmd.empty() && cmd != "Separator") {
                names.push_back(cmd);
            }
        }
    }
}

/** Tells the package which documents' lists are out of date: one call per event-loop turn and
 * document, however many properties a recompute wrote. */
class DirtyWatch: public QObject
{
public:
    DirtyWatch()
    {
        timer.setSingleShot(true);
        timer.setInterval(0);
        QObject::connect(&timer, &QTimer::timeout, this, [this] { flush(); });
        auto& app = App::GetApplication();
        connections.emplace_back(app.signalNewObject.connect([this](const App::DocumentObject& obj) {
            mark(obj.getDocument());
        }));
        connections.emplace_back(
            app.signalDeletedObject.connect([this](const App::DocumentObject& obj) {
                mark(obj.getDocument());
            })
        );
        connections.emplace_back(app.signalChangedObject.connect(
            [this](const App::DocumentObject& obj, const App::Property& prop) {
                // What a list row shows: the order (links, ranks, the bar), the name, the held
                // look (Tip), the status (Suppressed), the eye (Visibility)
                const char* name = prop.getName();
                static const char* const shown[] = {"Group",      "Tip",         "Label",
                                                    "Suppressed", "Visibility",  "HistoryRank",
                                                    "Bar",        "Inputs",      "Active",
                                                    "Views",      "Entries"};
                bool listed = prop.isDerivedFrom<App::PropertyLinkBase>();
                for (std::size_t i = 0; name && !listed && i < std::size(shown); ++i) {
                    listed = std::strcmp(name, shown[i]) == 0;
                }
                if (listed) {
                    mark(obj.getDocument());
                }
            }
        ));
        auto whole = [this](const App::Document& doc) { mark(&doc); };
        connections.emplace_back(app.signalRecomputed.connect(whole));
        connections.emplace_back(app.signalUndoDocument.connect(whole));
        connections.emplace_back(app.signalRedoDocument.connect(whole));
        if (Application::Instance) {
            connections.emplace_back(Application::Instance->signalInEdit.connect(
                [this](const ViewProviderDocumentObject& vp) {
                    mark(vp.getObject() ? vp.getObject()->getDocument() : nullptr);
                }
            ));
            connections.emplace_back(Application::Instance->signalResetEdit.connect(
                [this](const ViewProviderDocumentObject& vp) {
                    mark(vp.getObject() ? vp.getObject()->getDocument() : nullptr);
                }
            ));
        }
    }

    void setCallback(const Py::Object& fn)
    {
        callback = fn;
    }

    void release()
    {
        connections.clear();
        timer.stop();
        callback = Py::None();
    }

private:
    void mark(const App::Document* doc)
    {
        if (!doc || callback.isNone()) {
            return;
        }
        pending.insert(doc->getName());
        if (!timer.isActive()) {
            timer.start();
        }
    }

    void flush()
    {
        std::set<std::string> names;
        names.swap(pending);
        if (callback.isNone()) {
            return;
        }
        Base::PyGILStateLocker lock;
        // the callback may take itself off (setDirtyCallback(None)): a copy is called, and the
        // rest is dropped once it is gone (the watch itself is deleted later, not under us)
        const Py::Object held = callback;
        for (const auto& name : names) {
            if (callback.isNone()) {
                break;
            }
            try {
                Py::Callable fn(held);
                Py::Tuple args(1);
                args.setItem(0, Py::String(name));
                fn.apply(args);
            }
            catch (Py::Exception&) {
                Base::PyException e;
                e.reportException();
            }
        }
    }

    QTimer timer;
    std::set<std::string> pending;
    std::vector<fastsignals::scoped_connection> connections;
    Py::Object callback {Py::None()};
};

DirtyWatch*& dirtyWatch()
{
    static DirtyWatch* watch = nullptr;
    return watch;
}

QWidget* widgetArg(PyObject* object)
{
    PythonWrapper wrap;
    wrap.loadWidgetsModule();
    return qobject_cast<QWidget*>(wrap.toQObject(Py::Object(object)));
}

Py::Object widgetResult(QWidget* widget)
{
    if (!widget) {
        return Py::None();
    }
    PythonWrapper wrap;
    wrap.loadWidgetsModule();
    return wrap.fromQWidget(widget);
}

class Module: public Py::ExtensionModule<Module>  // NOLINT
{
public:
    Module()
        : Py::ExtensionModule<Module>("Shell")
    {
        add_varargs_method(
            "addCommandTo",
            &Module::pyAddCommandTo,
            "addCommandTo(name, widget) -> bool: the command's own action (a group's drop-down)\n"
            "added to a menu, a toolbar or any widget; the action is made if it wasn't yet"
        );
        add_varargs_method(
            "setInstalled",
            &Module::pySetInstalled,
            "setInstalled(on): the shell owns the layout; workbenches build no toolbars, docks\n"
            "or menus from now on"
        );
        add_varargs_method("installed", &Module::pyInstalled, "installed() -> bool");
        add_varargs_method(
            "reattach",
            &Module::pyReattach,
            "reattach(): the active workbench's commands attached again (after setInstalled)"
        );
        add_varargs_method(
            "setContextCommands",
            &Module::pySetContextCommands,
            "setContextCommands(names): the commands of the shell's context, attached to the\n"
            "window beside the active workbench's so that their shortcuts work"
        );
        add_varargs_method("taskView", &Module::pyTaskView, "taskView() -> the task view widget");
        add_varargs_method(
            "variablesView",
            &Module::pyVariablesView,
            "variablesView() -> the variables view widget, or None"
        );
        add_varargs_method(
            "taskHeight",
            &Module::pyTaskHeight,
            "taskHeight() -> the height the open dialog needs in the task view, or 0"
        );
        add_varargs_method(
            "closeDocument",
            &Module::pyCloseDocument,
            "closeDocument(name) -> bool: asks about unsaved changes as File > Close does"
        );
        add_varargs_method(
            "openFile",
            &Module::pyOpenFile,
            "openFile(path): as File > Open once the file is chosen"
        );
        add_varargs_method(
            "setDirtyCallback",
            &Module::pySetDirtyCallback,
            "setDirtyCallback(fn or None): fn(document name) once per event-loop turn and\n"
            "document when something a list shows changed"
        );
        add_varargs_method(
            "lastCommand",
            &Module::pyLastCommand,
            "lastCommand() -> the name of the modelling tool run last, or ''"
        );
        initialize("FreeCAD-CH: what the shell package needs from C++");
    }

    /// A C++ exception must not leave a Python function (it would end the program): it is
    /// raised in Python instead (the bug check's G4)
    Py::Object invoke_method_varargs(void* method_def, const Py::Tuple& args) override
    {
        return Base::pyWrapCppExceptions([&]() {
            return Py::ExtensionModule<Module>::invoke_method_varargs(method_def, args);
        });
    }

private:
    Py::Object pyAddCommandTo(const Py::Tuple& args)
    {
        const char* name = nullptr;
        PyObject* pyWidget = nullptr;
        if (!PyArg_ParseTuple(args.ptr(), "sO", &name, &pyWidget)) {
            throw Py::Exception();
        }
        QWidget* widget = widgetArg(pyWidget);
        if (!widget) {
            throw Py::TypeError("addCommandTo: a widget is needed");
        }
        auto& manager = Application::Instance->commandManager();
        if (!manager.getCommandByName(name)) {
            return Py::False();
        }
        return Py::Boolean(manager.addTo(name, widget));
    }

    Py::Object pySetInstalled(const Py::Tuple& args)
    {
        PyObject* on = nullptr;
        if (!PyArg_ParseTuple(args.ptr(), "O", &on)) {
            throw Py::Exception();
        }
        shellInstalled = PyObject_IsTrue(on) != 0;
        return Py::None();
    }

    Py::Object pyInstalled(const Py::Tuple& args)
    {
        if (!PyArg_ParseTuple(args.ptr(), "")) {
            throw Py::Exception();
        }
        return Py::Boolean(shellInstalled);
    }

    Py::Object pyReattach(const Py::Tuple& args)
    {
        if (!PyArg_ParseTuple(args.ptr(), "")) {
            throw Py::Exception();
        }
        if (Workbench* active = WorkbenchManager::instance()->active()) {
            active->activate();
        }
        return Py::None();
    }

    Py::Object pySetContextCommands(const Py::Tuple& args)
    {
        PyObject* list = nullptr;
        if (!PyArg_ParseTuple(args.ptr(), "O", &list)) {
            throw Py::Exception();
        }
        std::vector<std::string> names;
        for (const auto& item : Py::Sequence(list)) {
            names.push_back(Py::String(item).as_std_string("utf-8"));
        }
        if (names != contextCommands()) {
            contextCommands() = std::move(names);
            fillHolder();
        }
        return Py::None();
    }

    Py::Object pyTaskView(const Py::Tuple& args)
    {
        if (!PyArg_ParseTuple(args.ptr(), "")) {
            throw Py::Exception();
        }
        return widgetResult(taskView());
    }

    Py::Object pyVariablesView(const Py::Tuple& args)
    {
        if (!PyArg_ParseTuple(args.ptr(), "")) {
            throw Py::Exception();
        }
        return widgetResult(variablesView());
    }

    Py::Object pyTaskHeight(const Py::Tuple& args)
    {
        if (!PyArg_ParseTuple(args.ptr(), "")) {
            throw Py::Exception();
        }
        auto view = taskView();
        auto panel = view ? qobject_cast<TaskView::TaskPanel*>(view->currentWidget()) : nullptr;
        auto boxes = panel && panel->scrollArea ? panel->scrollArea->widget() : nullptr;
        if (!boxes || !panel->mainLayout) {
            return Py::Long(0);
        }
        // The panel's own height hint with the scroll area's part replaced by its boxes' height
        int width = panel->scrollArea->viewport()->width();
        int boxesHeight = width > 0 && boxes->hasHeightForWidth() ? boxes->heightForWidth(width)
                                                                  : boxes->sizeHint().height();
        int content = panel->mainLayout->sizeHint().height() - panel->scrollArea->sizeHint().height()
            + boxesHeight + 2 * panel->scrollArea->frameWidth();
        return Py::Long(content > 0 ? content : 0);
    }

    Py::Object pyCloseDocument(const Py::Tuple& args)
    {
        const char* name = nullptr;
        if (!PyArg_ParseTuple(args.ptr(), "s", &name)) {
            throw Py::Exception();
        }
        App::Document* doc = App::GetApplication().getDocument(name);
        auto gdoc = doc ? Application::Instance->getDocument(doc) : nullptr;
        if (gdoc && gdoc->canClose()) {
            return Py::Boolean(App::GetApplication().closeDocument(name));
        }
        return Py::False();
    }

    Py::Object pyOpenFile(const Py::Tuple& args)
    {
        char* path = nullptr;
        if (!PyArg_ParseTuple(args.ptr(), "et", "utf-8", &path)) {
            throw Py::Exception();
        }
        const std::string file(path);
        PyMem_Free(path);
        try {
            Application::Instance->open(file.c_str(), "FreeCAD");
        }
        catch (const Base::Exception& e) {
            throw Py::RuntimeError(e.what());
        }
        return Py::None();
    }

    Py::Object pySetDirtyCallback(const Py::Tuple& args)
    {
        PyObject* fn = nullptr;
        if (!PyArg_ParseTuple(args.ptr(), "O", &fn)) {
            throw Py::Exception();
        }
        auto& watch = dirtyWatch();
        if (fn == Py_None) {
            if (watch) {
                // (later: the call may come from the watch's own flush)
                watch->release();
                watch->deleteLater();
                watch = nullptr;
            }
            return Py::None();
        }
        if (!PyCallable_Check(fn)) {
            throw Py::TypeError("setDirtyCallback: a callable or None is needed");
        }
        if (!watch) {
            watch = new DirtyWatch;
        }
        watch->setCallback(Py::Object(fn));
        return Py::None();
    }

    Py::Object pyLastCommand(const Py::Tuple& args)
    {
        if (!PyArg_ParseTuple(args.ptr(), "")) {
            throw Py::Exception();
        }
        return Py::String(lastTool);
    }
};

}  // namespace

void install()
{
    if (shellInstalled || !getMainWindow()) {
        return;
    }
    try {
        Base::Interpreter().runString("import chshell\nchshell.install()\n");
    }
    catch (const Base::Exception& e) {
        e.reportException();
        Base::Console().error("The shell could not be installed\n");
    }
    catch (...) {
        Base::Console().error("The shell could not be installed\n");
    }
}

bool installed()
{
    return shellInstalled;
}

void attachCommands(const MenuItem* menus, const ToolBarItem* toolBars)
{
    std::vector<std::string> names;
    collect(menus, names);
    collect(toolBars, names);
    workbenchCommands() = std::move(names);
    fillHolder();
}

void setTaskView(TaskView::TaskView* view)
{
    taskViewPointer() = view;
}

void setVariablesView(QWidget* view)
{
    variablesViewPointer() = view;
}

QWidget* variablesView()
{
    return variablesViewPointer().data();
}

TaskView::TaskView* taskView()
{
    return taskViewPointer().data();
}

void noteCommand(const char* name)
{
    if (!name || !shellInstalled) {
        return;
    }
    // Modelling tools only: not the view, file, edit and shell commands, nor the ones the
    // shell runs itself on entering a sketch
    static const std::set<std::string> skipped = {
        "Sketcher_ViewSketchNormal",
        "Sketcher_ViewSection",
        "Sketcher_LeaveSketch",
        "PartDesign_TogglePlanes",
        "PartDesign_HideAllPlanes",
        "PartDesign_ShowAllPlanes",
    };
    if (std::strncmp(name, "Std_", 4) == 0 || std::strncmp(name, "CHShell_", 8) == 0
        || skipped.contains(name)) {
        return;
    }
    lastTool = name;
    auto& manager = Application::Instance->commandManager();
    Command* tool = manager.getCommandByName(name);
    Command* repeat = manager.getCommandByName("CHShell_Repeat");
    if (tool && repeat && repeat->getAction()) {
        QString text = QString::fromUtf8(tool->getMenuText() ? tool->getMenuText() : name);
        text.remove(QLatin1Char('&'));
        repeat->getAction()->setText(QApplication::translate("CHShell", "Repeat %1").arg(text));
    }
}

std::vector<QWidget*> dialogWidgets(const std::vector<QWidget*>& content)
{
    std::vector<QWidget*> widgets;
    QWidget* form = nullptr;
    for (QWidget* box : content) {
        if (!box) {
            continue;
        }
        widgets.push_back(box);
        if (QWidget* column = form ? nullptr : box->parentWidget()) {
            form = column->findChild<QWidget*>(QStringLiteral("CardForm"), Qt::FindDirectChildrenOnly);
        }
    }
    if (form) {
        widgets.push_back(form);
    }
    return widgets;
}

void showPanel(const char* name)
{
    if (!shellInstalled || !name) {
        return;
    }
    try {
        Base::PyGILStateLocker lock;
        Py::Module package(PyImport_ImportModule("chshell"), true);
        Py::Callable open(package.getAttr("open_panel"));
        Py::TupleN args {Py::String(name)};
        open.apply(args);
    }
    catch (Py::Exception&) {
        Base::PyException e;
        e.reportException();
    }
}

PyObject* pythonModule()
{
    return Base::Interpreter().addModule(new Module);
}

}  // namespace Gui::ChShell
