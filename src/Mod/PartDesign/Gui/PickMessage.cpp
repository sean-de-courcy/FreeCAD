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

#include <QLabel>
#include <QMessageBox>
#include <QStatusBar>

#include <Gui/ForkKeymap.h>
#include <Gui/MainWindow.h>

#include "PickMessage.h"

void PartDesignGui::wrongPick(const QString& title, const QString& text)
{
    auto* window = Gui::getMainWindow();
    // the label showMessage() writes to: the status bar's menu can hide it alone
    const auto* line = window ? window->statusBar()->findChild<QLabel*>(QStringLiteral("actionLabel"))
                              : nullptr;
    if (Gui::ForkKeymap::isOnshape() && line && line->isVisibleTo(window)) {
        window->showMessage(text.simplified(), 10000);
        return;
    }
    QMessageBox::warning(window, title, text);
}
