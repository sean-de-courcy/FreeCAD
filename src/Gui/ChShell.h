// SPDX-License-Identifier: LGPL-2.1-or-later

#pragma once

#include <vector>

#include <FCGlobal.h>

struct _object;
using PyObject = _object;

class QWidget;

namespace Gui
{

class MenuItem;
class ToolBarItem;

namespace TaskView
{
class TaskView;
}

/** FreeCAD-CH (ops#1419): what the shell package (`src/Mod/CHShell`, Python) needs from C++.
 *
 * The shell is everything around the 3D view: the strips, the context bar, the menus, the lists,
 * the dialog card, the Documents page. It is built in Python from the main window's parts; this
 * file gives it the few things Python can't reach, as the module `FreeCADGui.Shell`.
 */
namespace ChShell
{

/// `import chshell; chshell.install()`, once, before the main window shows.
GuiExport void install();

/// Whether the shell owns the window's layout (set by the package once it is built).
GuiExport bool installed();

/// The commands of a workbench's menu and toolbar trees get their actions and are attached to a
/// holder widget, so their shortcuts work with no menu or toolbar showing them. Replaces what was
/// attached for the previous workbench; the shell adds its context's (Shell.setContextCommands).
GuiExport void attachCommands(const MenuItem* menus, const ToolBarItem* toolBars);

/// The one task view, which the dialog card hosts.
GuiExport void setTaskView(TaskView::TaskView* view);
GuiExport TaskView::TaskView* taskView();

/// The one variables view, which the rail hosts.
GuiExport void setVariablesView(QWidget* view);
GuiExport QWidget* variablesView();

/// A command ran (Command::_invoke): remembered for "Repeat <tool>" when it is a modelling tool.
GuiExport void noteCommand(const char* name);

/// Opens one of the shell's side panels ("variables", "measure").
GuiExport void showPanel(const char* name);

/// A dialog's boxes (TaskDialog::getDialogContent()) and, after them, the card's form of the
/// dialog when it has one (chshell/forms.py: the widget "CardForm", beside the boxes in their
/// column). The form holds the fields the card laid out, which are no longer inside the boxes:
/// code that looks for a field of the open dialog, or asks whether a widget is one of its
/// inputs, goes through these.
GuiExport std::vector<QWidget*> dialogWidgets(const std::vector<QWidget*>& content);

/// The Python module, `FreeCADGui.Shell`.
GuiExport PyObject* pythonModule();

}  // namespace ChShell

}  // namespace Gui
