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
#include <vector>

#include <QString>

#include <QPointer>
#include <QToolBar>

#include <Base/Parameter.h>
#include <fastsignals/signal.h>
#include <FCGlobal.h>

#include "Shell.h"

namespace Gui
{

class MainWindow;

/** The context bar (FreeCAD-CH, ops#1401, notes/gui-overhaul-design.md row S2 and 1.13): one
 * fork-owned toolbar whose content is a table per shell context. Each group has a caption, its
 * front commands and an overflow menu. Shown only while the shell's context bar switch is on
 * (Shell::contextBarOn); off, the workbenches' own toolbars are as before.
 */
class GuiExport ContextBar: public QToolBar, public ParameterGrp::ObserverType
{
    Q_OBJECT

public:
    struct Group
    {
        const char* caption;  // "" for none
        std::vector<const char*> front;
        std::vector<const char*> more;
    };
    /// What a context's bar holds: the table, before commands that don't exist are dropped
    static const std::vector<Group>& table(Shell::Context context);

    /// One bar for the main window, made by DocumentTabs::setup() after the shell
    static void create(MainWindow* mw);
    static ContextBar* instance();

    /// What the bar shows now: per group its caption, the front and the overflow commands
    struct Shown
    {
        std::string caption;
        std::vector<std::string> front;
        std::vector<std::string> more;
    };
    std::vector<Shown> shown() const
    {
        return built;
    }

    /// Group captions on the bar (Shell/ContextBarCaptions, default on)
    static bool captionsOn();

    /** Row S4 (ops#1407), the bar's own texts: an entry's name (Onshape's word, sentence case;
     * the command's menu text when the table has none) and its tooltip: the name, the shortcut
     * and one short sentence (the first of the command's tooltip). The commands' texts are
     * unchanged: menus and other bars still show theirs.
     */
    static QString entryName(const char* command);
    static QString entryToolTip(const char* command);

    void rebuild();

    void OnChange(Base::Subject<const char*>& caller, const char* reason) override;

protected:
    bool eventFilter(QObject* watched, QEvent* event) override;

private:
    explicit ContextBar(MainWindow* mw);
    ~ContextBar() override;
    void scheduleRebuild();

    static QPointer<ContextBar> self;
    std::vector<Shown> built;
    std::vector<QPointer<QWidget>> widgets;
    fastsignals::scoped_connection workbenchConnection;
    bool pending = false;
    bool wasOn = false;  // Shell::contextBarOn() at the last parameter change
};

}  // namespace Gui
