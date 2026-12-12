// SPDX-License-Identifier: LGPL-2.1-or-later

/***************************************************************************
 *                                                                         *
 *   This file is part of FreeCAD.                                         *
 *                                                                         *
 *   FreeCAD is free software: you can redistribute it and/or modify it    *
 *   under the terms of the GNU Lesser General Public License as           *
 *   published by the Free Software Foundation, either version 2.1 of the  *
 *   License, or (at your option) any later version.                       *
 *                                                                         *
 *   FreeCAD is distributed in the hope that it will be useful, but        *
 *   WITHOUT ANY WARRANTY; without even the implied warranty of            *
 *   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU      *
 *   Lesser General Public License for more details.                       *
 *                                                                         *
 *   You should have received a copy of the GNU Lesser General Public      *
 *   License along with FreeCAD. If not, see                               *
 *   <https://www.gnu.org/licenses/>.                                      *
 *                                                                         *
 **************************************************************************/

#pragma once

#include <functional>
#include <vector>

#include <QObject>
#include <QPointer>
#include <QVariant>
#include <QWidget>

class QCheckBox;
class QToolButton;
class QVBoxLayout;

namespace PartDesignGui
{

/// The card's form rules (GUI C2, FreeCAD-CH ops#1408). A form has three kinds of row: always
/// shown; gated, a check box whose controls show while it is ticked (CardGate); and "More", a fold
/// at the bottom for what Onshape's dialog doesn't show (CardMore). Neither writes a property
/// itself: what a tick or an untick changes is the dialog's own code, through the callbacks.

/// A check box that shows its controls while ticked. A tick by the user takes a snapshot of the
/// value the gate stands for; the user's untick hands it back to `restore`, or an invalid QVariant
/// (the gate's off value) when the box opened ticked.
class CardGate: public QObject
{
    Q_OBJECT

public:
    CardGate(QCheckBox* box, std::vector<QWidget*> controls, QObject* parent);

    void setSnapshot(std::function<QVariant()> take, std::function<void(const QVariant&)> restore);
    /// Ticks the box (no snapshot, nothing restored) and shows or hides the controls
    void setTicked(bool on);
    bool isTicked() const;
    QCheckBox* box() const
    {
        return checkBox;
    }
    /// The controls follow the box again (after the dialog's code showed or hid one)
    void sync();

private:
    void onClicked(bool on);

    QPointer<QCheckBox> checkBox;
    std::vector<QPointer<QWidget>> controls;
    std::function<QVariant()> take;
    std::function<void(const QVariant&)> restore;
    QVariant snapshot;
};

/// "More": a flat toggle at the bottom of the form and the rows it folds. Closed when the dialog
/// opens, unless a row in it holds a value other than its default (`setOpen(true)` by the dialog).
class CardMore: public QWidget
{
    Q_OBJECT

public:
    explicit CardMore(QWidget* parent);

    /// Takes `widget` out of its layout into the fold, in the order added
    void add(QWidget* widget);
    /// Takes a label and its field out of their layout into one row of the fold
    void addRow(QWidget* label, QWidget* field);
    void setOpen(bool on);
    bool isOpen() const;
    QToolButton* toggle() const
    {
        return button;
    }

private:
    QToolButton* button;
    QWidget* body;
    QVBoxLayout* bodyLayout;
};

}  // namespace PartDesignGui
