/***************************************************************************
 *   Copyright (c) 2005 Werner Mayer <wmayer[at]users.sourceforge.net>     *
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


#pragma once

#include <string>

#include <QList>
#include <QToolBar>

#include <FCGlobal.h>

namespace Gui
{

/**
 * A tree of command names, as a workbench's setupToolBars() returns it.
 *
 * FreeCAD-CH (ops#1419): no toolbar is built from it any more (the shell package draws the
 * window, and ToolBarManager is gone). The tree is the workbench's list of commands: they get
 * their actions and their keys from it (ChShell::attachCommands). The visibility policy is kept
 * because workbenches outside the fork's own GUI pass it.
 */
class GuiExport ToolBarItem;

/**
 * A plain tool bar a workbench makes for itself by name ("Gui::ToolBar" in the widget factory:
 * Draft's tray and BIM's). Nothing of the old window's tool bar areas comes with it.
 */
class GuiExport ToolBar: public QToolBar
{
    Q_OBJECT

public:
    explicit ToolBar(QWidget* parent = nullptr)
        : QToolBar(parent)
    {}
};

class GuiExport ToolBarItem
{
public:
    enum class DefaultVisibility
    {
        Visible,
        Hidden,
        Unavailable,
    };

    ToolBarItem();
    explicit ToolBarItem(
        ToolBarItem* item,
        DefaultVisibility visibilityPolicy = DefaultVisibility::Visible
    );
    ~ToolBarItem();

    void setCommand(const std::string&);
    const std::string& command() const;

    bool hasItems() const;
    ToolBarItem* findItem(const std::string&);
    ToolBarItem* copy() const;
    uint count() const;

    void appendItem(ToolBarItem* item);
    bool insertItem(ToolBarItem*, ToolBarItem* item);
    void removeItem(ToolBarItem* item);
    void clear();

    ToolBarItem& operator<<(ToolBarItem* item);
    ToolBarItem& operator<<(const std::string& command);
    QList<ToolBarItem*> getItems() const;

    DefaultVisibility visibilityPolicy;

private:
    std::string _name;
    QList<ToolBarItem*> _items;
};

}  // namespace Gui
