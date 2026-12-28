/***************************************************************************
 *   Copyright (c) 2012 Jürgen Riegel <juergen.riegel@web.de>              *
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

#include "ViewProviderDatum.h"

#include "Selection/Selection.h"
#include "ParamHandler.h"

#include <array>

#include <Inventor/SbVec3f.h>


class SoPickedPoint;
class SoSwitch;
class SoTranslation;
class SoAsciiText;
class SoCoordinate3;
class SoMaterial;

namespace Gui
{

class GuiExport ViewProviderPlane: public ViewProviderDatum, public SelectionObserver
{
    PROPERTY_HEADER_WITH_OVERRIDE(Gui::ViewProviderPlane);

public:
    /// Constructor
    ViewProviderPlane();
    ~ViewProviderPlane() override;

    void attach(App::DocumentObject*) override;

    unsigned long getColor(const std::string& role) const;
    std::string getRole() const;
    std::string getLabelText(const std::string& role) const;
    void setLabelVisibility(bool val);

    void onSelectionChanged(const SelectionChanges&) override;

    /** FreeCAD-CH (ops#1398, GUI V2): under the Onshape keymap an Origin's plane is drawn in one
     * pale neutral colour with its name (Top, Front, Right) at its corner, as Onshape's; under
     * FreeCAD's, or a coordinate system's plane, its role's colour and XY, XZ, YZ. The scene's
     * materials only: ShapeAppearance and every saved property stay as they are. Its Origin calls
     * it once the plane is its element (getLCS())
     */
    void applyLook();

    /** FreeCAD-CH (ops#1454): the corners, in order and in the plane's coordinates, of the square the
     * plane shows at rest. An origin plane hovered or selected is drawn larger, over the others
     */
    std::array<SbVec3f, 4> restingCorners() const;
    /// Whether \a pick, on this plane, is on its name, which stays where it is
    bool isOnLabel(const SoPickedPoint& pick) const;

private:
    void updatePlaneSize();
    bool onshapeLook() const;

    bool isHovered {false};
    bool isSelected {false};

    CoinPtr<SoSwitch> labelSwitch;
    CoinPtr<SoAsciiText> pLabel;
    CoinPtr<SoCoordinate3> pCoords;
    CoinPtr<SoTranslation> pTextTranslation;
    CoinPtr<SoMaterial> pMaterial;
    CoinPtr<SoMaterial> pLabelMaterial;
    /// The label asked for by setLabelVisibility (a dialog's raise); the Onshape look shows it always
    bool labelWanted {false};

    ParamHandlers handlers;
};

}  // namespace Gui
