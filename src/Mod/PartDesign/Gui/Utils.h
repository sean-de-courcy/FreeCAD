// SPDX-License-Identifier: LGPL-2.1-or-later

/***************************************************************************
 *   Copyright (C) 2015 Alexander Golubev (Fat-Zer) <fatzer2@gmail.com>    *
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

#include <vector>

/** \file PartDesign/Gui/Utils.h
 *  This file contains some utility function used over PartDesignGui module
 */
namespace PartDesign
{
class Body;
class Feature;
}  // namespace PartDesign

namespace App
{
class Document;
class DocumentObject;
class LocalCoordinateSystem;
class Origin;
class Part;
}  // namespace App

namespace Sketcher
{
class SketchObject;
}

namespace Gui
{
class ViewProviderCoordinateSystem;
}

class QObject;

namespace PartDesignGui
{

/// Activate edit mode of the given object
bool setEdit(App::DocumentObject* obj, PartDesign::Body* body = nullptr);

/// Return active body or show a warning message
PartDesign::Body* getBody(
    bool messageIfNot,
    bool autoActivate = true,
    bool assertModern = true,
    App::DocumentObject** topParent = nullptr,
    std::string* subname = nullptr
);

/// Display a dialog to select or create a Body object when none is active
PartDesign::Body* needActiveBodyMessage(App::Document* doc, const QString& infoText = QString());

/**
 * Set given body active, and return pointer to it.
 * \param body the pointer to the body
 * \param doc the pointer to the document in question
 * \param topParent and
 * \param subname to be passed under certain circumstances
 *        (currently only subshapebinder)
 */
PartDesign::Body* makeBodyActive(
    App::DocumentObject* body,
    App::Document* doc,
    App::DocumentObject** topParent = nullptr,
    std::string* subname = nullptr
);

/// Display error when there are existing Body objects, but none are active
void needActiveBodyError();

/// Create a Body object in doc, set it active, and return pointer to it
PartDesign::Body* makeBody(App::Document* doc);

/**
 * Finds a body for the given feature. And shows a message if not found
 * Also unlike Body::findBodyFor it checks if the active body has the feature first.
 */
PartDesign::Body* getBodyFor(
    const App::DocumentObject*,
    bool messageIfNot,
    bool autoActivate = true,
    bool assertModern = true,
    App::DocumentObject** topParent = nullptr,
    std::string* subname = nullptr
);

App::Part* getPartFor(const App::DocumentObject*, bool messageIfNot);

/** Whether @p owner may link @p obj, a selected object, directly (ops#325): one Body, or two
 * Bodies of one studio. Every selection of @p obj whose path goes through an App::Link is
 * refused; with no such selection, the objects alone decide.
 */
bool isStudioSelection(const App::DocumentObject* owner, const App::DocumentObject* obj);
App::Part* getActivePart();

/** FreeCAD-CH (ops#1396, GUI V1): the coordinate system a dialog raises for @p body, one per
 * studio. Under the Onshape keymap, the studio's Origin when @p body sits at the studio's origin
 * (the condition of Part::BodyBase::studioOriginFeature, so a pick on it writes the Body's own
 * plane or axis: stored references don't change); the Body's own otherwise (a moved Body, no
 * studio, FreeCAD's keymap). Null for a null @p body; throws, as Body::getOrigin(), for a Body
 * without its Origin.
 */
App::Origin* raisedOrigin(const PartDesign::Body* body);
/// The same for @p origin, a Body's own Origin; @p origin itself when it is no Body's
App::Origin* raisedOrigin(App::Origin* origin);
/** FreeCAD-CH (ops#1396 review, finding 2): remember on @p owner (a dialog) the Origin raised
 * for it, by document and object name, so the reset meets the Origin the raise met even when
 * the Body is gone, the keymap changed or the Body moved in between. A null @p origin forgets.
 */
void rememberRaised(QObject* owner, const App::Origin* origin);
/// The view provider of the Origin remembered on @p owner; null if none or it is gone
Gui::ViewProviderCoordinateSystem* raisedView(const QObject* owner);
/** FreeCAD-CH (ops#1398, GUI V2; ops#1347): whether @p lcs may be drawn. A Body's Origin that
 * coincides with its studio's (raisedOrigin() gives the studio's) is never drawn under the Onshape
 * keymap: the studio's stands for it. The scene only; its Visibility stays as saved
 */
bool originMayBeDrawn(const App::LocalCoordinateSystem* lcs);
/// The scene of @p body's own Origin again after the rule's answer may have changed (it moved)
void refreshOriginDrawn(const PartDesign::Body* body);

/// Fix sketch support after moving a free sketch into a body
void fixSketchSupport(Sketcher::SketchObject* sketch);

/**
 * Returns true if document has any non-PartDesign objects that links to the given object.
 * If respectGroups is true don't count links from App::GeoFeatureGroup-derived objects (default is
 * false)
 */
bool isAnyNonPartDesignLinksTo(PartDesign::Feature* feature, bool respectGroups = false);

/// An App::Link with LinkTransform off that relinkToBody moved from a feature to its body
/// (FreeCAD-CH ops#367): Migrate warns about it once the body is computed, if what it shows moved
struct RelinkedLink
{
    App::DocumentObject* link;
    App::DocumentObject* feature;
    App::DocumentObject* body;
};

/// Relink all nonPartDesign features to the body instead of the given partDesign Feature. An
/// element of the feature is relinked only when it is the chain's last (\a last): the body's
/// shape is the last feature's, so another feature's Face3 would be another face of the body.
/// The App::Links with LinkTransform off it relinks are added to offLinks.
void relinkToBody(PartDesign::Feature* feature, bool last, std::vector<RelinkedLink>& offLinks);

/// Check if feature is dependent on anything except movable sketches and datums
bool isFeatureMovable(App::DocumentObject* feature);
/// Collect dependencies of the features during the move. Dependencies should only be dependent on origin
std::vector<App::DocumentObject*> collectMovableDependencies(
    std::vector<App::DocumentObject*>& features
);
/// Relink sketches and datums to target body's origin
void relinkToOrigin(App::DocumentObject* feature, PartDesign::Body* body);

}  // namespace PartDesignGui
