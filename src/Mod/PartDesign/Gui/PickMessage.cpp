// SPDX-License-Identifier: LGPL-2.1-or-later

/***************************************************************************
 *   Copyright (c) 2026 FreeCAD-CH contributors                            *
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

#include <QMessageBox>
#include <QStatusBar>

#include <App/Application.h>
#include <Gui/ForkKeymap.h>
#include <Gui/MainWindow.h>

#include "PickMessage.h"

void PartDesignGui::wrongPick(const QString& title, const QString& text)
{
    auto* window = Gui::getMainWindow();
    // The line showMessage() writes to can be hidden alone, by the status bar's menu. Asked of
    // that choice, not of the label: Qt hides the label while a temporary message (a button's
    // tip, under the mouse at the click) is up
    const bool shown = window && window->statusBar()->isVisibleTo(window)
        && App::GetApplication()
               .GetParameterGroupByPath("User parameter:BaseApp/Preferences/StatusBar")
               ->GetBool("actionLabel", true);
    if (Gui::ForkKeymap::isOnshape() && shown) {
        window->statusBar()->clearMessage();
        window->showMessage(text.simplified(), 10000);
        return;
    }
    QMessageBox::warning(window, title, text);
}
