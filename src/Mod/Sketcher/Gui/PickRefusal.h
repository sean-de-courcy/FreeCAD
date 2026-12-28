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

#pragma once

#include <list>
#include <utility>

#include <QString>

#include <Gui/InputHint.h>
#include <Gui/Notifications.h>

namespace SketcherGui
{

/** FreeCAD-CH (ops#1455): what a sketch tool says about a pick it cannot use.
 *
 * Under Onshape's keymap that is one line in the tool's hint area, before the tool's own hint, until
 * the next pick; under FreeCAD's keymap it is the notification it always was. The calls below
 * take what Gui::TranslatedUserWarning takes. A failure or a wrong result is none of them: it goes to
 * Gui::Notify... directly and stays loud (notes/sketcher-quiet-picks-1455.md, the table of sites).
 */
enum class PickRefusal
{
    WrongPick,     // the selection isn't what the tool takes
    Refused,       // the tool takes it, but the constraint can't be added
    AlreadyHolds,  // what was asked for is so already: nothing to say
};

/// Whether a refusal is a line in the hint area: Onshape's keymap, and the area is in view
bool refusesInHintLine();

/// Says it the quiet way. False if it must be a notification: FreeCAD's keymap, or the hint area is
/// hidden (a refusal is never silent). The line shows the text's first sentence.
bool sayQuietly(PickRefusal kind, const QString& text);

/// \a hints with the last refusal's line before them: for a tool's getToolHints()
std::list<Gui::InputHint> withPickRefusal(std::list<Gui::InputHint> hints);

/// The next pick, or the tool's end: the line goes at the next hint update
void clearPickRefusal();

template<typename TNotifier>
void sayPickRefusal(PickRefusal kind, TNotifier* notifier, const QString& caption, const QString& text)
{
    if (!sayQuietly(kind, text)) {
        Gui::TranslatedUserWarning(notifier, caption, text);
    }
}

template<typename TNotifier>
void wrongPick(TNotifier* notifier, const QString& caption, const QString& text)
{
    sayPickRefusal(PickRefusal::WrongPick, notifier, caption, text);
}

template<typename TNotifier>
void refusedPick(TNotifier* notifier, const QString& caption, const QString& text)
{
    sayPickRefusal(PickRefusal::Refused, notifier, caption, text);
}

}  // namespace SketcherGui
