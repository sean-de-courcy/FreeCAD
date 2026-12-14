// SPDX-License-Identifier: LGPL-2.1-or-later

/***************************************************************************
 *   Copyright (c) 2013 Jan Rheinländer                                    *
 *                                   <jrheinlaender@users.sourceforge.net> *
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

#include <Gui/Selection/Selection.h>
#include "ViewProvider.h"

#include "TaskFeatureParameters.h"
#include "EnumFlags.h"
#include "ReferenceField.h"

class QLineEdit;

namespace App
{
class Property;
class PropertyLinkSub;
class PropertyLinkSubList;
}  // namespace App

namespace PartDesignGui
{


/// Convenience class to collect common methods for all SketchBased features
class TaskSketchBasedParameters: public PartDesignGui::TaskFeatureParameters,
                                 public Gui::SelectionObserver
{
    Q_OBJECT

public:
    TaskSketchBasedParameters(
        PartDesignGui::ViewProvider* vp,
        QWidget* parent,
        const std::string& pixmapname,
        const QString& parname
    );
    ~TaskSketchBasedParameters() override;

    /// The panel's own selection mode ends (ops#127).
    void onReferenceSelectionTaken() override;

protected:
    void onSelectionChanged(const Gui::SelectionChanges& msg) override = 0;
    const QString onAddSelection(const Gui::SelectionChanges& msg, App::PropertyLinkSub& prop);
    virtual void startReferenceSelection(App::DocumentObject* profile, App::DocumentObject* base);
    virtual void finishReferenceSelection(App::DocumentObject* profile, App::DocumentObject* base);
    /*!
     * \brief onSelectReference
     * Start reference selection mode to allow one to select objects of the type defined
     * with \a AllowSelectionFlags.
     * If AllowSelection::NONE is passed the selection mode is finished.
     */
    void onSelectReference(AllowSelectionFlags);
    void exitSelectionMode();
    QVariant setUpToFace(const QString& text);
    /// Try to find the name of a feature with the given label.
    /// For faster access a suggested name can be tested, first.
    QVariant objectNameByLabel(const QString& label, const QVariant& suggest) const;

    QString getFaceReference(const QString& obj, const QString& sub) const;
    void updateReferenceName(
        QLineEdit* lineEdit,
        const App::PropertyLinkSub& reference,
        const QString& emptyPlaceholder
    );
    /// Create a label for the 2D feature: the objects name if it's already 2D,
    /// or the subelement's name if the object is a solid.
    QString make2DLabel(const App::DocumentObject* section, const std::vector<std::string>& subValues);

    /// An up-to-face or start reference field (ops#150 W2, W6): a face, or a datum, origin or
    /// coordinate system's plane (linked through the system). \a target shows while it is armed.
    /// \a refuseWholeSketch for an up-to-face (B20): a start reference takes a sketch whole, as
    /// the plane it lies in (ProfileBased::getStartReferenceOffset, Revolved's start angle).
    static ReferenceField::Options faceFieldOptions(
        const QString& label,
        std::function<App::DocumentObject*()> target,
        bool refuseWholeSketch
    );
    /// While \a field is armed the profile shows, so that its lines can be picked (an axis;
    /// ops#150 W6, B18).
    void showProfileWhileArmed(ReferenceField* field);

public:
    /// The profile a field still waiting for its pick showed (showProfileWhileArmed) hides, for
    /// OK's commit: shown across it, its visibility counted as a change, and an OK that changed
    /// nothing left an empty "Edit ..." undo step (ops#1419, the bug check's X3).
    void hideArmedProfile();
    /// What hideArmedProfile() hid shows again: OK was refused and the dialog stays.
    void showArmedProfileAgain();

private:
    Gui::ViewProvider* previouslyVisibleViewProvider {nullptr};
    /// What each field of showProfileWhileArmed() shows now, and what OK hid of it
    std::vector<std::shared_ptr<App::DocumentObjectT>> armedShown;
    std::vector<std::pair<std::shared_ptr<App::DocumentObjectT>, App::DocumentObjectT>> armedHidden;
};

class TaskDlgSketchBasedParameters: public PartDesignGui::TaskDlgFeatureParameters
{
    Q_OBJECT

public:
    explicit TaskDlgSketchBasedParameters(PartDesignGui::ViewProvider* vp);
    ~TaskDlgSketchBasedParameters() override;

public:
    /// is called by the framework if the dialog is accepted (Ok)
    bool accept() override;
    /// is called by the framework if the dialog is rejected (Cancel)
    bool reject() override;
};

}  // namespace PartDesignGui
