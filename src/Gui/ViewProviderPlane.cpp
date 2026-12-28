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

#include <Inventor/nodes/SoAsciiText.h>
#include <Inventor/nodes/SoCoordinate3.h>
#include <Inventor/nodes/SoFaceSet.h>
#include <Inventor/nodes/SoIndexedLineSet.h>
#include <Inventor/nodes/SoMaterial.h>
#include <Inventor/nodes/SoPickStyle.h>
#include <Inventor/nodes/SoSeparator.h>
#include <Inventor/nodes/SoShapeHints.h>
#include <Inventor/nodes/SoTranslation.h>
#include <Inventor/nodes/SoSwitch.h>
#include <Inventor/SbColor.h>

#include <App/Datums.h>
#include <App/Document.h>
#include <App/Origin.h>
#include <Gui/ViewParams.h>
#include <Gui/ForkKeymap.h>

#include <QCoreApplication>

#include "ViewProviderPlane.h"
#include "ViewProviderCoordinateSystem.h"

#include <Utilities.h>
#include <Base/Tools.h>
#include <Inventor/SoFullPath.h>
#include <Inventor/SoPickedPoint.h>
#include <Inventor/events/SoEvent.h>
#include <Inventor/nodes/SoFontStyle.h>


using namespace Gui;

PROPERTY_SOURCE(Gui::ViewProviderPlane, Gui::ViewProviderDatum)


ViewProviderPlane::ViewProviderPlane()
    : SelectionObserver(true)
{
    sPixmap = "Std_Plane";
    lineThickness = 1.0;

    pLabel = new SoAsciiText();
}

ViewProviderPlane::~ViewProviderPlane() = default;

void ViewProviderPlane::attach(App::DocumentObject* obj)
{
    ViewProviderDatum::attach(obj);

    std::string role = getRole();

    SoSeparator* sep = getDatumRoot();

    // Setup colors
    // Can't use transparency because of https://github.com/FreeCAD/FreeCAD/issues/18395
    // When this issue is fixed then we can use the below and remove the material here
    // and faceSeparator...
    // ShapeAppearance.setTransparency(0.8);
    auto material = new SoMaterial();
    material->transparency.setValue(0.85f);
    pMaterial = material;

    if (!role.empty()) {
        ShapeAppearance.setDiffuseColor(getColor(role));
    }

    SbColor color = ShapeAppearance.getDiffuseColor().asValue<SbColor>();
    material->ambientColor.setValue(color);
    material->diffuseColor.setValue(color);

    auto ps = new SoPickStyle();
    ps->style.setValue(SoPickStyle::SHAPE_ON_TOP);

    pCoords = new SoCoordinate3();
    sep->addChild(pCoords);
    sep->addChild(material);
    sep->addChild(ps);

    auto lineSeparator = new SoSeparator();
    auto pLines = new SoIndexedLineSet();
    static const int32_t lines[6] = {0, 1, 2, 3, 0, -1};
    pLines->coordIndex.setNum(6);
    pLines->coordIndex.setValues(0, 6, lines);

    lineSeparator->addChild(pLines);
    sep->addChild(lineSeparator);

    // add semi transparent face
    auto faceSeparator = new SoSeparator();
    sep->addChild(faceSeparator);

    // disable backface culling and render with two-sided lighting
    auto shapeHints = new SoShapeHints();
    shapeHints->vertexOrdering = SoShapeHints::COUNTERCLOCKWISE;
    shapeHints->shapeType = SoShapeHints::UNKNOWN_SHAPE_TYPE;
    faceSeparator->addChild(shapeHints);

    auto faceSet = new SoFaceSet();
    auto vertexProperty = new SoVertexProperty();
    vertexProperty->vertex.connectFrom(&pCoords->point);
    faceSet->vertexProperty.setValue(vertexProperty);
    faceSeparator->addChild(faceSet);

    pTextTranslation = new SoTranslation();
    sep->addChild(pTextTranslation);

    pLabel->string.setValue(getLabelText(role).c_str());
    pLabel->justification = SoAsciiText::RIGHT;
    labelSwitch = new SoSwitch();
    setLabelVisibility(false);

    auto font = new SoFontStyle();
    font->size = 10.0;
    font->style = SoFontStyle::BOLD;
    font->family = SoFontStyle::SANS;

    auto labelMaterial = static_cast<SoMaterial*>(material->copy());
    labelMaterial->transparency = 0.0;
    pLabelMaterial = labelMaterial;

    labelSwitch->addChild(font);
    labelSwitch->addChild(labelMaterial);
    labelSwitch->addChild(pTextTranslation);
    labelSwitch->addChild(pLabel);

    updatePlaneSize();

    sep->addChild(labelSwitch);

    handlers.addDelayedHandler(
        ViewParams::instance()->getHandle(),
        {"DatumLineSize", "DatumScale"},
        [this](ParameterGrp::handle) { updatePlaneSize(); }
    );
    // The keymap decides the look (ops#1398)
    handlers.addDelayedHandler(ForkKeymap::preferenceGroup(), std::vector<const char*> {"Keymap"}, [this](ParameterGrp::handle) {
        applyLook();
    });

    applyLook();
}

bool ViewProviderPlane::onshapeLook() const
{
    if (!ForkKeymap::isOnshape() || getRole().empty()) {
        return false;
    }
    // An Origin's default plane, not a coordinate system's
    auto element = getObject<App::DatumElement>();
    auto lcs = element ? element->getLCS() : nullptr;
    return lcs && lcs->isDerivedFrom<App::Origin>();
}

void ViewProviderPlane::applyLook()
{
    if (!pMaterial || !pLabelMaterial) {
        return;
    }
    const std::string role = getRole();
    SbColor color;
    std::string text;
    if (onshapeLook()) {
        // One pale neutral colour for the three, the outline drawn in it (ops#1398)
        color.setValue(0.80F, 0.82F, 0.86F);  // NOLINT
        auto planesRoles = App::LocalCoordinateSystem::PlaneRoles;
        const char* name = role == planesRoles[0] ? QT_TRANSLATE_NOOP("Gui::ViewProviderPlane", "Top")
            : role == planesRoles[1]              ? QT_TRANSLATE_NOOP("Gui::ViewProviderPlane", "Front")
                                                  : QT_TRANSLATE_NOOP("Gui::ViewProviderPlane", "Right");
        text = QCoreApplication::translate("Gui::ViewProviderPlane", name).toStdString();
    }
    else {
        // Stock: attach() gave ShapeAppearance the role's colour
        color = ShapeAppearance.getDiffuseColor().asValue<SbColor>();
        text = getLabelText(role);
    }
    pMaterial->ambientColor.setValue(color);
    pMaterial->diffuseColor.setValue(color);
    // Under the Onshape look the name is darker, readable; stock, the face's colour (a copy of it)
    const SbColor labelColor = onshapeLook() ? color * 0.55F : color;  // NOLINT
    pLabelMaterial->ambientColor.setValue(labelColor);
    pLabelMaterial->diffuseColor.setValue(labelColor);
    pLabel->string.setValue(text.c_str());
    setLabelVisibility(labelWanted);
    updatePlaneSize();
}

void ViewProviderPlane::setLabelVisibility(bool val)
{
    labelWanted = val;
    // Under the Onshape keymap a default plane's name is always at its corner (ops#1398)
    labelSwitch->whichChild = val || onshapeLook() ? SO_SWITCH_ALL : SO_SWITCH_NONE;
}

void ViewProviderPlane::onSelectionChanged(const SelectionChanges& msg)
{
    bool isSelectedOrHoveredBefore = isSelected || isHovered;

    if (msg.Type == Gui::SelectionChanges::ClrSelection) {
        isSelected = false;
    }

    auto obj = getObject();
    if (!obj) {
        return;
    }
    auto doc = obj->getDocument();
    if (!doc) {
        return;
    }
    const char* nameInDoc = getObject()->getNameInDocument();

    if (nameInDoc && strcmp(msg.pDocName, doc->getName()) == 0
        && strcmp(msg.pObjectName, nameInDoc) == 0) {
        isSelected = Gui::Selection().isSelected(getObject());
        isHovered = Gui::Selection().getPreselection().Object.getSubObject() == getObject()
            || Gui::Selection().getPreselection().Object.getObject() == getObject();
    }

    bool isSelectedOrHovered = isSelected || isHovered;

    if (isSelectedOrHoveredBefore != isSelectedOrHovered) {
        updatePlaneSize();
    }
}

namespace
{
/// Where an origin plane at rest begins, on both of its axes
constexpr float restingOffset = 8.0F;
}  // namespace

std::array<SbVec3f, 4> ViewProviderPlane::restingCorners() const
{
    const auto params = ViewParams::instance();
    const float size = params->getDatumPlaneSize() * Base::fromPercent(params->getDatumScale());
    const float start = getRole().empty() ? -size : restingOffset;
    return {
        SbVec3f(size, size, 0),
        SbVec3f(size, start, 0),
        SbVec3f(start, start, 0),
        SbVec3f(start, size, 0)
    };
}

bool ViewProviderPlane::isOnLabel(const SoPickedPoint& pick) const
{
    return static_cast<SoFullPath*>(pick.getPath())->containsNode(labelSwitch.get());
}

void ViewProviderPlane::updatePlaneSize()
{
    if (!pcObject->isAttachedToDocument()) {
        return;
    }

    const auto params = ViewParams::instance();

    const float size = params->getDatumPlaneSize() * Base::fromPercent(params->getDatumScale());

    std::array<SbVec3f, 4> verts;

    bool isSelectedOrHovered = isSelected || isHovered;

    if (!getRole().empty() && !isSelectedOrHovered) {
        verts = restingCorners();
    }
    else {
        verts[0] = SbVec3f(size, size, 0);
        verts[1] = SbVec3f(size, -size, 0);
        verts[2] = SbVec3f(-size, -size, 0);
        verts[3] = SbVec3f(-size, size, 0);
    }

    if (onshapeLook()) {
        // The name in the plane's far corner, inside it (ops#1398)
        pTextTranslation->translation.setValue(verts[0] - SbVec3f(1, 4, 0));  // NOLINT
    }
    else {
        pTextTranslation->translation.setValue(verts[0] / 2 - SbVec3f(2, 6, 0));  // NOLINT
    }
    pCoords->point.setNum(4);
    pCoords->point.setValues(0, 4, verts.data());
}

unsigned long ViewProviderPlane::getColor(const std::string& role) const
{
    auto planesRoles = App::LocalCoordinateSystem::PlaneRoles;
    if (role == planesRoles[0]) {
        return ViewParams::instance()->getAxisZColor();  // XY-plane
    }
    else if (role == planesRoles[1]) {
        return ViewParams::instance()->getAxisYColor();  // XZ-plane
    }
    else if (role == planesRoles[2]) {
        return ViewParams::instance()->getAxisXColor();  // YZ-plane
    }
    return 0;
}

std::string ViewProviderPlane::getLabelText(const std::string& role) const
{
    auto planesRoles = App::LocalCoordinateSystem::PlaneRoles;
    if (role == planesRoles[0]) {
        return "XY";
    }
    else if (role == planesRoles[1]) {
        return "XZ";
    }
    else if (role == planesRoles[2]) {
        return "YZ";
    }
    return getObject()->getNameInDocument();
}

std::string ViewProviderPlane::getRole() const
{
    // Note: Role property of App::Plane is not set yet when attaching.
    const char* name = pcObject->getNameInDocument();
    if (!name) {
        return "";
    }

    auto planesRoles = App::LocalCoordinateSystem::PlaneRoles;
    if (strncmp(name, planesRoles[0], strlen(planesRoles[0])) == 0) {
        return planesRoles[0];
    }
    else if (strncmp(name, planesRoles[1], strlen(planesRoles[1])) == 0) {
        return planesRoles[1];
    }
    else if (strncmp(name, planesRoles[2], strlen(planesRoles[2])) == 0) {
        return planesRoles[2];
    }

    return "";
}
