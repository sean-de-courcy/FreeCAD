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

#include <algorithm>

#include <QApplication>
#include <QFontMetrics>
#include <QTimer>

#include <Gui/Application.h>
#include <Gui/Document.h>
#include <Gui/ForkKeymap.h>
#include <Gui/InputHintWidget.h>
#include <Gui/MainWindow.h>
#include <Gui/Selection/Selection.h>
#include <Gui/ViewProviderDocumentObject.h>

#include "PickRefusal.h"
#include "ViewProviderSketch.h"

using namespace SketcherGui;

namespace
{

// A command run on a selection leaves no tool whose next pick could take the line away
constexpr int aloneTimeoutMs = 10000;

/// a tool is running: its hint updates show the line, and its end clears the hint area
bool isToolRunning()
{
    auto* document = Gui::Application::Instance->activeDocument();
    auto* sketch = document ? dynamic_cast<ViewProviderSketch*>(document->getInEdit()) : nullptr;
    return sketch && sketch->getSketchMode() == ViewProviderSketch::STATUS_SKETCH_UseHandler;
}

class RefusalLine: public Gui::SelectionObserver
{
public:
    static RefusalLine& instance()
    {
        // never destroyed: the selection it observes may be gone at the program's end
        static auto* line = new RefusalLine;
        return *line;
    }

    void show(const QString& refusal)
    {
        clear();
        text = refusal;
        Gui::getMainWindow()->showHints(withPickRefusal({}));
        if (!isToolRunning()) {
            alone = true;
            // Once the command is over: one that made nothing of a model pick gives the selection
            // back as picked (ModelPickBooking), and that is not the user's next selection
            QTimer::singleShot(0, Gui::getMainWindow(), [this, shown = serial]() {
                if (shown == serial) {
                    attachSelection();
                }
            });
            startTimer();
        }
    }

    void clear()
    {
        ++serial;
        text.clear();
        if (alone) {
            alone = false;
            detachSelection();
            if (!isToolRunning()) {
                Gui::getMainWindow()->hideHints();
            }
        }
    }

    QString text;

private:
    RefusalLine()
        : SelectionObserver(false)
    {
        // Leaving the sketch: the hint area is then another editor's
        Gui::Application::Instance->signalResetEdit.connect(
            [this](const Gui::ViewProviderDocumentObject&) { clear(); }
        );
    }

    void startTimer()
    {
        QTimer::singleShot(aloneTimeoutMs, Gui::getMainWindow(), [this, shown = serial]() {
            if (shown != serial) {
                return;
            }
            if (QApplication::activeModalWidget()) {
                startTimer();  // the command went on and asks for a value: not read yet
                return;
            }
            clear();
        });
    }

    void onSelectionChanged(const Gui::SelectionChanges& msg) override
    {
        // not a cleared selection: the command that refused may clear it itself
        if (msg.Type == Gui::SelectionChanges::AddSelection) {
            clear();
        }
    }

    bool alone = false;  // no tool shows it: gone at the next selection, or with the time
    unsigned serial = 0;
};

/// The first sentence, on at most half the window: the hint area is never clipped, so a longer line
/// would widen the window
QString shortened(QString text)
{
    text = text.simplified();
    const auto end = text.indexOf(QStringLiteral(". "));
    if (end > 0) {
        text.truncate(end);
    }
    while (text.endsWith(QLatin1Char('.')) || text.endsWith(QLatin1Char('!'))) {
        text.chop(1);
    }
    const int width = std::max(300, Gui::getMainWindow()->width() / 2);
    return QFontMetrics(QApplication::font()).elidedText(text, Qt::ElideRight, width);
}

}  // namespace

bool SketcherGui::refusesInHintLine()
{
    if (!Gui::ForkKeymap::isOnshape()) {
        return false;
    }
    auto* window = Gui::getMainWindow();
    auto* hintArea = window ? window->findChild<Gui::InputHintWidget*>() : nullptr;
    return hintArea && hintArea->isVisibleTo(window);
}

bool SketcherGui::sayQuietly(PickRefusal kind, const QString& text)
{
    if (!Gui::ForkKeymap::isOnshape()) {
        return false;
    }
    // What each kind shows is decided here and nowhere else. Onshape's side is oracle rows 1 (the
    // repeat) and 5 (the wrong pick) of ops#1455; a refusal says something whatever they give.
    if (kind == PickRefusal::AlreadyHolds) {
        return true;
    }
    if (!refusesInHintLine()) {
        return false;
    }
    RefusalLine::instance().show(shortened(text));
    return true;
}

std::list<Gui::InputHint> SketcherGui::withPickRefusal(std::list<Gui::InputHint> hints)
{
    const QString& text = RefusalLine::instance().text;
    if (!text.isEmpty()) {
        Gui::InputHint line;
        line.message = QStringLiteral("<b>%1</b>").arg(text.toHtmlEscaped());
        hints.push_front(line);
    }
    return hints;
}

void SketcherGui::clearPickRefusal()
{
    RefusalLine::instance().clear();
}
