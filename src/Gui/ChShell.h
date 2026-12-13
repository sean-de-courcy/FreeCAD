// SPDX-License-Identifier: LGPL-2.1-or-later

#pragma once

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
 * file gives it the few things Python can't reach, as the module `FreeCADGui.Shell`, and holds the
 * switch that stops workbenches from building toolbars, docks and menus once the shell is up.
 */
namespace ChShell
{

/// `import chshell; chshell.install()`, once, before the main window shows. A failure is reported
/// and leaves the stock window.
GuiExport void install();

/// Whether the shell owns the window's layout (set by the package once it is built).
GuiExport bool installed();

/// The commands of a workbench's menu and toolbar trees get their actions and are attached to a
/// holder widget, so their shortcuts work with no menu or toolbar showing them. Replaces what was
/// attached for the previous workbench.
GuiExport void attachCommands(const MenuItem* menus, const ToolBarItem* toolBars);

/// The one task view. It is taken out of its dock by the dialog card, so nothing may look it up
/// through the dock.
GuiExport void setTaskView(TaskView::TaskView* view);
GuiExport TaskView::TaskView* taskView();

/// A command ran (Command::_invoke): remembered for "Repeat <tool>" when it is a modelling tool.
GuiExport void noteCommand(const char* name);

/// Opens one of the shell's side panels ("variables", "measure").
GuiExport void showPanel(const char* name);

/// The Python module, `FreeCADGui.Shell`.
GuiExport PyObject* pythonModule();

}  // namespace ChShell

}  // namespace Gui
