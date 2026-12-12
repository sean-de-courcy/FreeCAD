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

#include <QCheckBox>
#include <QHBoxLayout>
#include <QLayout>
#include <QSignalBlocker>
#include <QToolButton>
#include <QVBoxLayout>

#include "CardForm.h"

using namespace PartDesignGui;

CardGate::CardGate(QCheckBox* box, std::vector<QWidget*> widgets, QObject* parent)
    : QObject(parent)
    , checkBox(box)
{
    for (QWidget* widget : widgets) {
        controls.emplace_back(widget);
    }
    connect(box, &QCheckBox::toggled, this, [this](bool) { sync(); });
    connect(box, &QCheckBox::clicked, this, &CardGate::onClicked);
    sync();
}

void CardGate::setSnapshot(std::function<QVariant()> takeValue, std::function<void(const QVariant&)> restoreValue)
{
    take = std::move(takeValue);
    restore = std::move(restoreValue);
}

void CardGate::setTicked(bool on)
{
    if (!checkBox) {
        return;
    }
    {
        QSignalBlocker block(checkBox);
        checkBox->setChecked(on);
    }
    snapshot = QVariant();
    sync();
}

bool CardGate::isTicked() const
{
    return checkBox && checkBox->isChecked();
}

void CardGate::sync()
{
    // a hidden gate (an option the current mode doesn't offer) hides its controls too
    const bool on = isTicked() && !checkBox->isHidden();
    for (const QPointer<QWidget>& widget : controls) {
        if (widget) {
            widget->setVisible(on);
        }
    }
}

void CardGate::onClicked(bool on)
{
    // The user's tick or untick (`clicked` is not emitted by setChecked)
    if (on) {
        snapshot = take ? take() : QVariant();
    }
    else {
        const QVariant value = snapshot;
        snapshot = QVariant();
        if (restore) {
            restore(value);
        }
    }
    sync();
}

CardMore::CardMore(QWidget* parent)
    : QWidget(parent)
    , button(new QToolButton(this))
    , body(new QWidget(this))
    , bodyLayout(new QVBoxLayout(body))
{
    setObjectName(QStringLiteral("cardMore"));
    button->setObjectName(QStringLiteral("cardMoreToggle"));
    button->setText(tr("More"));
    button->setCheckable(true);
    button->setAutoRaise(true);
    button->setToolButtonStyle(Qt::ToolButtonTextBesideIcon);
    button->setArrowType(Qt::RightArrow);
    body->setObjectName(QStringLiteral("cardMoreBody"));
    bodyLayout->setContentsMargins(0, 0, 0, 0);
    auto layout = new QVBoxLayout(this);
    layout->setContentsMargins(0, 0, 0, 0);
    layout->addWidget(button, 0, Qt::AlignLeft);
    layout->addWidget(body);
    connect(button, &QToolButton::toggled, this, [this](bool on) {
        button->setArrowType(on ? Qt::DownArrow : Qt::RightArrow);
        body->setVisible(on);
    });
    body->setVisible(false);
}

void CardMore::add(QWidget* widget)
{
    if (!widget) {
        return;
    }
    if (QWidget* parent = widget->parentWidget()) {
        if (QLayout* layout = parent->layout()) {
            // removeWidget searches nested layouts too
            layout->removeWidget(widget);
        }
    }
    bodyLayout->addWidget(widget);
}

void CardMore::addRow(QWidget* label, QWidget* field)
{
    if (!label || !field) {
        return;
    }
    for (QWidget* widget : {label, field}) {
        if (QWidget* parent = widget->parentWidget()) {
            if (QLayout* layout = parent->layout()) {
                layout->removeWidget(widget);
            }
        }
    }
    auto row = new QWidget(body);
    auto layout = new QHBoxLayout(row);
    layout->setContentsMargins(0, 0, 0, 0);
    layout->addWidget(label);
    layout->addWidget(field, 1);
    bodyLayout->addWidget(row);
}

void CardMore::setOpen(bool on)
{
    button->setChecked(on);
    body->setVisible(on);
}

bool CardMore::isOpen() const
{
    return button->isChecked();
}

#include "moc_CardForm.cpp"
