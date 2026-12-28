// SPDX-License-Identifier: LGPL-2.1-or-later

/***************************************************************************
 *   Copyright (c) 2011 Jürgen Riegel <juergen.riegel@web.de>              *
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

#include <QPointer>
#include <QTimer>

#include <vector>

#include <Gui/TaskView/TaskSolverMessages.h>

namespace Gui
{
class UrlLabel;
}

class QMenu;

namespace SketcherGui
{

class ViewProviderSketch;

class TaskSketcherMessages: public Gui::TaskSolverMessages
{
    Q_OBJECT

public:
    explicit TaskSketcherMessages(ViewProviderSketch* sketchView);
    ~TaskSketcherMessages() override;

    /** FreeCAD-CH (ops#1411, GUI C4): the box whose header is the dialog's title (the first box
     * under the Onshape keymap); it reads red while the sketch could not be solved. This box by
     * default.
     */
    void setTitleBox(QWidget* box);
    /** FreeCAD-CH (ops#1411, GUI C4): the status row's update button and settings drop-down give
     * way to one "..." button, whose menu is `lists` (the dialog's lists) followed by Update and
     * the settings menu. The box takes `lists`.
     */
    void useMoreMenu(QMenu* lists);

private:
    void createSettingsButtonActions() override;
    void onLabelStatusLinkClicked(const QString&) override;

    void updateToolTip(const QString& link) override;
    /// FreeCAD-CH (ops#640): under the Onshape keymap the dialog's title reads red while the
    /// sketch could not be solved (a conflict, malformed constraints: Onshape's PL1d)
    void updateTitleColour(const QString& state);
    /// FreeCAD-CH (ops#1455 PR 4, 1c): under the Onshape keymap, the quiet link to the repeats
    /// that hold, beside the DoF state; hidden otherwise
    void updateRepeatedLink(const QString& state);
    void createRepeatedLink();
    /// FreeCAD-CH (ops#1455): the lines a recompute turned to a guessed side, accepted in one undo
    /// step. Only the link does it, so no command, key or macro accepts what the line doesn't show
    void offerTurnedLines(const std::vector<int>& constraints);
    void acceptTurnedLines();

protected:
    ViewProviderSketch* sketchView;

private:
    Connection connectionTitle;
    QPointer<QWidget> titleBox;
    QString lastState;
    QPointer<Gui::UrlLabel> repeatedLink;
    /// FreeCAD-CH (ops#1455): the constraints whose turned lines the link now offers to accept, and
    /// whether it has shown them for long enough that a click is meant for them
    std::vector<int> offered;
    bool offerShown = false;
    QTimer offerTimer;
};

}  // namespace SketcherGui
