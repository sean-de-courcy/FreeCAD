// SPDX-License-Identifier: LGPL-2.1-or-later
/****************************************************************************
 *                                                                          *
 *   Copyright (c) 2024 Ondsel (PL Boyer) <development@ondsel.com>         *
 *                                                                          *
 *   This file is part of FreeCAD.                                          *
 *                                                                          *
 *   FreeCAD is free software: you can redistribute it and/or modify it     *
 *   under the terms of the GNU Lesser General Public License as            *
 *   published by the Free Software Foundation, either version 2.1 of the   *
 *   License, or (at your option) any later version.                        *
 *                                                                          *
 *   FreeCAD is distributed in the hope that it will be useful, but         *
 *   WITHOUT ANY WARRANTY; without even the implied warranty of             *
 *   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU       *
 *   Lesser General Public License for more details.                        *
 *                                                                          *
 *   You should have received a copy of the GNU Lesser General Public       *
 *   License along with FreeCAD. If not, see                                *
 *   <https://www.gnu.org/licenses/>.                                       *
 *                                                                          *
 ***************************************************************************/


#include <algorithm>

#include <App/Application.h>
#include <Inventor/nodes/SoSphere.h>
#include <Inventor/nodes/SoCoordinate3.h>
#include <Inventor/nodes/SoIndexedLineSet.h>
#include <Inventor/nodes/SoPickStyle.h>
#include <Inventor/nodes/SoSeparator.h>
#include <Inventor/nodes/SoTranslation.h>


#include <App/Datums.h>
#include <App/Origin.h>
#include <Gui/ForkKeymap.h>

#include "ViewProviderPoint.h"
#include "ViewProviderCoordinateSystem.h"

using namespace Gui;

PROPERTY_SOURCE(Gui::ViewProviderPoint, Gui::ViewProviderDatum)

ViewProviderPoint::ViewProviderPoint()
{
    sPixmap = "Std_Point";  // Set the icon for the point
}

ViewProviderPoint::~ViewProviderPoint() = default;

void ViewProviderPoint::attach(App::DocumentObject* obj)
{
    ViewProviderDatum::attach(obj);

    // The coordinates for the point (single vertex at the origin)
    static const SbVec3f point = SbVec3f(0, 0, 0);

    SoSeparator* sep = getDatumRoot();

    auto pCoords = new SoCoordinate3();
    pCoords->point.setNum(1);
    pCoords->point.setValue(point);
    sep->addChild(pCoords);

    pSphere = new SoSphere();
    sep->addChild(pSphere);
    updatePointSize();
    handlers.addDelayedHandler(ForkKeymap::preferenceGroup(), std::vector<const char*> {"Keymap"}, [this](ParameterGrp::handle) {
        updatePointSize();
    });

    // Add pick style to define how the point can be selected
    auto ps = new SoPickStyle();
    ps->style.setValue(SoPickStyle::BOUNDING_BOX);
    sep->addChild(ps);
}

void ViewProviderPoint::updateData(const App::Property* prop)
{
    ViewProviderDatum::updateData(prop);
    // The point's Origin is known once it is restored (getLCS())
    updatePointSize();
}

void ViewProviderPoint::updatePointSize()
{
    if (!pSphere) {
        return;
    }
    static const float size = App::GetApplication()
                                  .GetParameterGroupByPath("User parameter:BaseApp/Preferences/View")
                                  ->GetFloat("DatumPointSize", 2.5);
    auto element = getObject<App::DatumElement>();
    const bool ofOrigin = element && element->getLCS()
        && element->getLCS()->isDerivedFrom<App::Origin>();
    // Onshape's origin: a small dot (ops#1398)
    const float radius = ofOrigin && ForkKeymap::isOnshape() ? std::min(size, 0.8F) : size;  // NOLINT
    if (pSphere->radius.getValue() != radius) {
        pSphere->radius.setValue(radius);
    }
}
