/***************************************************************************
 *   Copyright (c) 2015 Stefan Tröger <stefantroeger@gmx.net>              *
 *   Copyright (c) 2015 Alexander Golubev (Fat-Zer) <fatzer2@gmail.com>    *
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

#include <functional>
#include <Base/Bitmask.h>
#include <App/PropertyGeo.h>

#include "ViewProviderGeoFeatureGroup.h"
#include "ParamHandler.h"

#include <functional>


namespace App
{
class LocalCoordinateSystem;
}

namespace Gui
{

class Document;
class ViewProviderDatum;

enum class DatumElement
{
    // clang-format off
    Origin = 1 << 0,
    Axes   = 1 << 1,
    Planes = 1 << 2
    // clang-format on
};

using DatumElements = Base::Flags<DatumElement>;

class GuiExport ViewProviderCoordinateSystem: public ViewProviderGeoFeatureGroup
{
    PROPERTY_HEADER_WITH_OVERRIDE(Gui::ViewProviderCoordinateSystem);

public:
    /// constructor.
    ViewProviderCoordinateSystem();
    /// destructor.
    ~ViewProviderCoordinateSystem() override;

    /// @name Override methods
    ///@{
    std::vector<App::DocumentObject*> claimChildren() const override;
    std::vector<App::DocumentObject*> claimChildren3D() const override;

    SoGroup* getChildRoot() const override
    {
        return pcGroupChildren;
    }

    void attach(App::DocumentObject* pcObject) override;
    void updateData(const App::Property* prop) override;
    std::vector<std::string> getDisplayModes() const override;
    void setDisplayMode(const char* ModeName) override;
    ///@}

    /** @name Temporary visibility mode
     * Control the visibility of origin and associated objects when needed
     */
    ///@{
    /** Set temporary visibility of some of origin's objects e.g. while rotating or mirroring.
     * FreeCAD-CH (ops#1396): under the Onshape keymap the scene only, no Visibility written; the
     * reset returns each object's scene to its Visibility
     */
    void setTemporaryVisibility(DatumElements elements);
    /// Returns true if the origin in temporary visibility mode
    bool isTemporaryVisibility();
    /// Reset the visibility
    void resetTemporaryVisibility();
    /// FreeCAD-CH (ops#1398): a raise in memory shows the axes (ViewProviderLine draws an Origin's
    /// axis under the Onshape keymap only then)
    bool isAxesRaised() const
    {
        return inMemory && axesRaised;
    }
    ///@}

    void setTemporaryScale(double factor);
    void resetTemporarySize();

    void setPlaneLabelVisibility(bool val);

    /** FreeCAD-CH (ops#1398, GUI V2): whether a coordinate system may be drawn at all. A module
     * sets the rule (PartDesign: a Body's Origin that coincides with its studio's is never drawn
     * under the Onshape keymap, ops#1347); the scene only, Visibility stays as saved
     */
    using DrawnRule = std::function<bool(const App::LocalCoordinateSystem*)>;
    static void setDrawnRule(DrawnRule rule);
    /// Whether the rule lets this one be drawn (true without a rule)
    bool mayBeDrawn() const;
    /// The scene again after the rule's answer may have changed (a Body moved, the keymap)
    void refreshDrawn();

    bool canDragObjects() const override
    {
        return false;
    }

    bool canDropObjects() const override
    {
        return false;
    }

    /// Returns default size. Use this if it is not possible to determine appropriate size by other means
    static double defaultSize();

    // the factor by which the axes are longer than the planes
    static constexpr float axesScaling = 1.5f;

    // default color for origini: light-blue (50, 150, 250, 255 stored as 0xRRGGBBAA)
    static const uint32_t defaultColor = 0x3296faff;

protected:
    bool onDelete(const std::vector<std::string>&) override;
    void setModeSwitch() override;

private:
    using DatumObjectFunc = std::function<void(ViewProviderDatum*)>;
    void applyDatumObjects(const DatumObjectFunc& func);

private:
    SoGroup* pcGroupChildren;

    std::map<Gui::ViewProvider*, bool> tempVisMap;
    /// The raise held in memory, not through Visibility (ops#1396)
    bool inMemory = false;
    bool axesRaised = false;
    ParamHandlers handlers;
};

}  // namespace Gui

ENABLE_BITMASK_OPERATORS(Gui::DatumElement)
