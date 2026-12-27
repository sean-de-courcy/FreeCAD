// SPDX-License-Identifier: LGPL-2.1-or-later

/***************************************************************************
 *   Copyright (c) 2010 Juergen Riegel <FreeCAD@juergen-riegel.net>        *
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
#include <cmath>
#include <unordered_map>
#include <vector>

#include <Precision.hxx>

#include <App/Datums.h>
#include <App/Document.h>
#include <App/GeoFeature.h>
#include <App/GroupExtension.h>
#include <App/Link.h>
#include <App/Part.h>

#include "BodyBase.h"
#include "BodyBasePy.h"


namespace Part
{

PROPERTY_SOURCE_WITH_EXTENSIONS(Part::BodyBase, Part::Feature)

BodyBase::BodyBase()
{
    ADD_PROPERTY(Tip, (nullptr));
    Tip.setScope(App::LinkScope::Child);

    ADD_PROPERTY(BaseFeature, (nullptr));

    App::OriginGroupExtension::initExtension(this);
}

namespace
{
BodyBase* firstBodyHaving(const std::vector<App::DocumentObject*>& bodies, const App::DocumentObject* f)
{
    for (auto it : bodies) {
        BodyBase* body = static_cast<BodyBase*>(it);
        if (body->hasObject(f)) {
            return body;
        }
    }
    return nullptr;
}

// LookupScope's state, per thread (ops#1303)
struct BodyLookups
{
    int depth = 0;
    std::unordered_map<const App::Document*, std::vector<App::DocumentObject*>> bodies;
    std::unordered_map<const App::DocumentObject*, BodyBase*> found;
};
thread_local BodyLookups lookups;
}  // namespace

BodyBase::LookupScope::LookupScope()
{
    ++lookups.depth;
}

BodyBase::LookupScope::~LookupScope()
{
    if (--lookups.depth == 0) {
        lookups.bodies.clear();
        lookups.found.clear();
    }
}

BodyBase* BodyBase::findBodyOf(const App::DocumentObject* f)
{
    App::Document* doc = f->getDocument();
    if (!doc) {
        return nullptr;
    }
    if (lookups.depth == 0) {
        return firstBodyHaving(doc->getObjectsOfType(BodyBase::getClassTypeId()), f);
    }
    if (auto known = lookups.found.find(f); known != lookups.found.end()) {
        return known->second;
    }
    // A Body that has f links to it (Group), to it as its Origin, or to the Origin that lists it
    // (OriginGroupExtension::hasObject()): such a Body is in f's in-list, or in the in-list of
    // the coordinate system in it. With one such Body that has f, it is the scan's answer; with
    // none, the scan finds none; with more, the scan picks by document order
    std::vector<BodyBase*> having;
    auto consider = [&](App::DocumentObject* obj) {
        auto body = freecad_cast<BodyBase*>(obj);
        if (body && body->getDocument() == doc && body->isAttachedToDocument()
            && std::ranges::find(having, body) == having.end() && body->hasObject(f)) {
            having.push_back(body);
        }
    };
    for (auto in : f->getInList()) {
        consider(in);
        if (in && in->isDerivedFrom<App::LocalCoordinateSystem>()) {
            for (auto up : in->getInList()) {
                consider(up);
            }
        }
    }
    BodyBase* body = having.empty() ? nullptr : having.front();
    if (having.size() > 1) {
        auto listed = lookups.bodies.find(doc);
        if (listed == lookups.bodies.end()) {
            listed = lookups.bodies.emplace(doc, doc->getObjectsOfType(BodyBase::getClassTypeId())).first;
        }
        body = firstBodyHaving(listed->second, f);
    }
    lookups.found.emplace(f, body);
    return body;
}

namespace
{
// Assembly::AssemblyObject derives from App::Part; looked up by name, as Part doesn't link the
// Assembly module. A bad type isn't kept: the module can load after the first pick (ops#325)
Base::Type assemblyType()
{
    static Base::Type type = Base::Type::BadType;
    if (type.isBad()) {
        type = Base::Type::fromName("Assembly::AssemblyObject");
    }
    return type;
}

// A link of any kind: an App::Link, a link array or its element, an App::LinkGroup, or anything
// else whose linked object is another (ops#325)
bool isLinkType(const App::DocumentObject* obj)
{
    return obj->getLinkedObject(false) != obj
        || obj->hasExtension(App::LinkBaseExtension::getExtensionClassTypeId());
}

// Whether a link shows @p body, a container holding it, its Origin or one of their features: a
// pick through it would ignore the link's placement, and a selection gate sees only the resolved
// object (ops#325). Any link-type user counts, whatever it resolves to: a sub-link (Studio, "B.")
// sits in the Studio's in-list and resolves to B, a LinkGroup holding B resolves to itself.
bool isShownThroughALink(const BodyBase* body)
{
    std::vector<const App::DocumentObject*> shown {body};
    // every group holding it, up to the top: App::Part and plain groups alike
    // (GroupExtension::getGroupOfObject() finds plain groups only)
    for (std::size_t i = 0; i < shown.size(); ++i) {
        for (auto user : shown[i]->getInList()) {
            auto group = user ? user->getExtensionByType<App::GroupExtension>(true) : nullptr;
            if (group && group->hasObject(shown[i])
                && std::find(shown.begin(), shown.end(), user) == shown.end()) {
                shown.push_back(user);
            }
        }
    }
    for (auto member : body->Group.getValues()) {
        shown.push_back(member);
    }
    if (auto origin = freecad_cast<App::LocalCoordinateSystem*>(body->Origin.getValue())) {
        shown.push_back(origin);
        for (auto feature : origin->OriginFeatures.getValues()) {
            shown.push_back(feature);
        }
    }
    for (auto obj : shown) {
        if (!obj) {
            continue;
        }
        for (auto user : obj->getInList()) {
            if (user && user != obj && isLinkType(user)) {
                return true;
            }
        }
    }
    return false;
}

// Whether two objects are placed alike in the document (one origin). The turn is measured as an
// angle, to Precision::Angular (as ShapeBinder::samePlace): Placement::isSame compares quaternions
// to Confusion, which let a turn of 0.01 degrees through, 0.017 mm off at 100 mm (ops#640)
bool samePlace(const App::DocumentObject* one, const App::DocumentObject* other)
{
    try {
        const Base::Placement onePlacement = App::GeoFeature::getGlobalPlacement(one);
        const Base::Placement otherPlacement = App::GeoFeature::getGlobalPlacement(other);
        if (!onePlacement.getPosition().IsEqual(otherPlacement.getPosition(),
                                                Precision::Confusion())) {
            return false;
        }
        double x = 0;
        double y = 0;
        double z = 0;
        double w = 0;
        (onePlacement.getRotation().inverse() * otherPlacement.getRotation()).getValue(x, y, z, w);
        return 2 * std::sqrt(x * x + y * y + z * z) <= Precision::Angular();
    }
    catch (const Base::Exception&) {
        // A container recomputing has no global placement yet: not known to be one origin
        return false;
    }
}

// The App::Part (not an assembly) whose own Origin is @p lcs: a Part Studio's Top, Front, Right
App::Part* partOfOrigin(const App::DocumentObject* lcs)
{
    if (!lcs) {
        return nullptr;
    }
    const Base::Type assembly = assemblyType();
    for (auto user : lcs->getInList()) {
        auto part = freecad_cast<App::Part*>(user);
        if (part && part->Origin.getValue() == lcs
            && !(!assembly.isBad() && part->isDerivedFrom(assembly))) {
            return part;
        }
    }
    return nullptr;
}
}  // namespace

BodyBase* BodyBase::bodyOfObject(const App::DocumentObject* obj)
{
    if (!obj) {
        return nullptr;
    }
    if (obj->isDerivedFrom<BodyBase>()) {
        return const_cast<BodyBase*>(static_cast<const BodyBase*>(obj));
    }
    if (auto body = findBodyOf(obj)) {
        return body;
    }
    // An origin plane or axis: the Body of its origin
    if (auto datum = freecad_cast<const App::DatumElement*>(obj)) {
        if (auto lcs = datum->getLCS()) {
            for (auto parent : lcs->getInList()) {
                auto body = freecad_cast<BodyBase*>(parent);
                if (body && body->Origin.getValue() == lcs) {
                    return body;
                }
            }
        }
    }
    return nullptr;
}

bool BodyBase::studioOf(const BodyBase* body, App::Part*& studio)
{
    studio = nullptr;
    if (!body) {
        return false;
    }
    studio = App::Part::getPartOfObject(body, /*recursive=*/true);
    const Base::Type assembly = assemblyType();
    return !(studio && !assembly.isBad() && studio->isDerivedFrom(assembly));
}

bool BodyBase::isInOneStudio(const App::DocumentObject* owner, const App::DocumentObject* target)
{
    if (!owner || !target || !owner->getDocument()
        || owner->getDocument() != target->getDocument()) {
        return false;
    }
    BodyBase* ownerBody = bodyOfObject(owner);
    BodyBase* targetBody = bodyOfObject(target);
    if (!ownerBody || !targetBody) {
        return false;
    }
    if (ownerBody == targetBody) {
        return true;
    }
    // Another Body itself (picked whole, shown as its Tip): the link would depend on all of it,
    // features that use the owner included, a cycle (ops#325). Its features are linked instead
    if (target == targetBody) {
        return false;
    }
    return areStudioSiblings(ownerBody, targetBody);
}

bool BodyBase::areStudioSiblings(const BodyBase* one, const BodyBase* other)
{
    App::Part* oneStudio = nullptr;
    App::Part* otherStudio = nullptr;
    if (!one || !other || one == other || !one->getDocument()
        || one->getDocument() != other->getDocument() || !studioOf(one, oneStudio)
        || !studioOf(other, otherStudio) || oneStudio != otherStudio) {
        return false;
    }
    // Bodies placed apart don't share an origin: every reader takes the target's geometry in the
    // owner's frame, so the reference would land elsewhere, silently. Until the one-origin check
    // (session 1b), such a pick goes through the copy, which places it right (ops#325)
    return samePlace(one, other) && !isShownThroughALink(other);
}

bool BodyBase::isStudioPick(
    const App::DocumentObject* owner,
    const App::DocumentObject* topParent,
    const char* subname
)
{
    if (!topParent) {
        return false;
    }
    std::vector<App::DocumentObject*> path {const_cast<App::DocumentObject*>(topParent)};
    if (subname && *subname) {
        path = topParent->getSubObjectList(subname);
        if (path.empty()) {
            return false;
        }
    }
    for (auto obj : path) {
        if (!obj || isLinkType(obj)) {
            return false;
        }
    }
    return isInOneStudio(owner, path.back());
}

App::DocumentObject* BodyBase::studioOriginFeature(
    const App::DocumentObject* owner,
    const App::DocumentObject* feature
)
{
    auto datum = freecad_cast<const App::DatumElement*>(feature);
    BodyBase* ownerBody = bodyOfObject(owner);
    if (!datum || !datum->getLCS() || !ownerBody) {
        return nullptr;
    }
    auto origin = freecad_cast<App::LocalCoordinateSystem*>(ownerBody->Origin.getValue());
    if (!origin || datum->getLCS() == origin) {
        return nullptr;
    }
    BodyBase* featureBody = bodyOfObject(feature);
    if (featureBody) {
        if (!areStudioSiblings(ownerBody, featureBody)
            || datum->getLCS() != featureBody->Origin.getValue()) {
            return nullptr;
        }
    }
    else {
        // FreeCAD-CH (ops#640, J1T A): the Part Studio's own origin (the Features list's Top,
        // Front and Right) stands for the Body's own when the Body sits at the studio's origin,
        // as Onshape's Top is a sketch plane of every part of the studio
        App::Part* studio = partOfOrigin(datum->getLCS());
        if (!studio || !studio->hasObject(ownerBody, true) || !samePlace(ownerBody, studio)) {
            return nullptr;
        }
    }
    try {
        return origin->getDatumElement(datum->Role.getValue());
    }
    catch (const Base::Exception&) {
        return nullptr;
    }
}

bool BodyBase::isAfter(const App::DocumentObject* feature, const App::DocumentObject* target) const
{
    assert(feature);

    if (feature == target) {
        return false;
    }

    if (!target || target == BaseFeature.getValue()) {
        return hasObject(feature);
    }

    const std::vector<App::DocumentObject*>& features = Group.getValues();
    const auto featureIt = std::ranges::find(features, feature);
    const auto targetIt = std::ranges::find(features, target);

    return featureIt == features.end() ? false : featureIt > targetIt;
}

void BodyBase::onBeforeChange(const App::Property* prop)
{

    // Tip can't point outside the body, hence no base feature tip
    /*// If we are changing the base feature and tip point to it reset it
    if ( prop == &BaseFeature && BaseFeature.getValue() == Tip.getValue() && BaseFeature.getValue()
    ) { Tip.setValue( nullptr );
    }*/
    Part::Feature::onBeforeChange(prop);
}

void BodyBase::onChanged(const App::Property* prop)
{
    // Tip can't point outside the body, hence no base feature tip
    /*// If the tip is zero and we are adding a base feature to the body set it to be the tip
    if ( prop == &BaseFeature && !Tip.getValue() && BaseFeature.getValue() ) {
        Tip.setValue( BaseFeature.getValue () );
    }*/
    Part::Feature::onChanged(prop);
}

void BodyBase::handleChangedPropertyName(Base::XMLReader& reader, const char* TypeName, const char* PropName)
{
    // The App::PropertyLinkList property was Model in the past (#0002642)
    Base::Type type = Base::Type::fromName(TypeName);
    if (Group.getClassTypeId() == type && strcmp(PropName, "Model") == 0) {
        Group.Restore(reader);
    }
    else {
        Part::Feature::handleChangedPropertyName(reader, TypeName, PropName);
    }
}

PyObject* BodyBase::getPyObject()
{
    if (PythonObject.is(Py::_None())) {
        // ref counter is set to 1
        PythonObject = Py::Object(new BodyBasePy(this), true);
    }
    return Py::new_reference_to(PythonObject);
}

}  // namespace Part
