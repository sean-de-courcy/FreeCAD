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

#pragma once

#include <string>

#include <QObject>
#include <QString>

#include <Base/Parameter.h>
#include <FCGlobal.h>

namespace Gui
{

/** The shell (FreeCAD-CH, ops#1399, notes/gui-overhaul-design.md row S1): what the window shows
 * follows the tab, not the workbench.
 *
 * **Context.** One object holds the context, derived from the active tab's kind and whether a
 * sketch is in edit, and signals each change. Only the tab controller (DocumentTabBar.cpp) sets it;
 * a selection or a tree click cannot.
 *
 * **Context bar switch.** Under the Onshape keymap and with `Shell/ContextBar` on (default on
 * since the context bar has every tab kind's rows, ops#1405), a workbench hands back no toolbars
 * (Workbench::activate), so nothing per workbench is built or saved.
 *
 * **Layout version.** A number in user.cfg (`Shell/LayoutVersion`). When the build's is higher, or
 * View > Reset layout asked for it (`Shell/LayoutResetPending`), the next start copies user.cfg to a
 * dated backup, removes the retired layout keys and re-applies the first-start pack's layout groups,
 * before the main window exists. Shortcuts, units, recent files and the team folder are never
 * touched.
 */
class MenuItem;

class GuiExport Shell: public QObject
{
    Q_OBJECT

public:
    enum class Context
    {
        None,  // no document, or the tabs are off (FreeCAD's keymap)
        PartStudio,
        Sketch,
        Assembly,
        Drawing,
        VariableStudio
    };

    /// The shell, made by DocumentTabs::setup() (nullptr before)
    static Shell* instance();
    static void create(QObject* parent);

    Context context() const
    {
        return current;
    }
    static QString name(Context context);

    /// The tab controller only: the context now; signals when it changed
    void setContext(Context context);

    /// Whether a workbench hands back no toolbars: the Onshape keymap and `Shell/ContextBar`
    static bool contextBarOn();

    /// The title of the menu that holds a context's commands ("Part Studio", "Sketch", ...)
    static const char* menuTitle(Context context);

    /** Row S4 (ops#1407): the menu bar under the context bar. File, Edit, View, the context's
     * menu, Tools, Help. File holds New, Open, Recent, Save, Save As, Save a Copy, Save All,
     * Revert, Import, Export, Print, Exit; Macro goes under Tools and Windows under View. Every
     * other top-level menu of the workbench (its own and the manipulators') goes into the one
     * menu named after the context, in order, with separators between them. Called by
     * Workbench::activate() while contextBarOn().
     */
    static void trimMenuBar(MenuItem* root);
    /// Names the context's menu after the context now, hidden while there is none
    static void nameContextMenu();

    /// The build's layout version: raise it when the layout a build expects changes
    static constexpr long layoutVersion = 1;
    static constexpr const char* paramPath = "User parameter:BaseApp/Preferences/Shell";

    /** The layout reset on @p userRoot (the user parameter root, saved to @p cfgFile), when its
     * `LayoutVersion` is below the build's or a reset is pending. @p packFile is the first-start
     * pack, whose layout groups are re-applied. Without a backup of @p cfgFile nothing changes.
     * @p backup gets the backup's path. Returns whether it reset.
     */
    static bool resetLayoutIfStale(
        ParameterGrp& userRoot,
        const std::string& cfgFile,
        const std::string& packFile,
        std::string* backup = nullptr
    );

    /// A new settings folder starts with the pack's layout: it is at the build's version
    static void markLayoutCurrent(ParameterGrp& userRoot);

    /// View > Reset layout: the reset runs at the next start
    static void requestLayoutReset();

Q_SIGNALS:
    void contextChanged(const QString& name);

private:
    explicit Shell(QObject* parent);
    static Shell* self;
    Context current = Context::None;
};

}  // namespace Gui
