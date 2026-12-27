// SPDX-License-Identifier: LGPL-2.1-or-later

#pragma once

#include <cstddef>
#include <string>
#include <vector>

namespace App
{

class Document;
class DocumentObject;

/** The end of an open (Application::openDocuments(), ops#1463): updates the element references
 * that the open can have made stale, not the whole session's. Those are the pairs of the
 * registry whose producer or owner is in \a opened or in a document still
 * openedWithOlderNaming() (its consumer pass is pending), and the properties registered again
 * during the open or queued for the consumer pass. The other pairs' producer and owner weren't
 * restored, and a shape set outside its own document's restore updates the references into it
 * at once (GeoFeature::onChanged()); a reference whose path didn't resolve then is queued for
 * the next attach and so registered again during the open that brings the path back (review r2
 * F1). Defined in PropertyLinks.cpp
 * (notes/scoped-open-reference-update.md).
 */
void updateElementReferencesAtOpen(const std::vector<Document*>& opened);

/// What the last PropertyLinkBase::updateAllElementReferences() took (ops#1463): the end of an
/// open or of a Revert's Document::restore() (scoped), or a direct call (every pair)
struct OpenReferenceUpdate
{
    std::size_t taken = 0;    ///< (producer, property) pairs updated
    std::size_t skipped = 0;  ///< pairs left out of the open's scope
    std::size_t written = 0;  ///< records whose text the update changed (ops#1303)
    std::size_t twinBuilds = 0;  ///< twinIndexBuildCountForTesting()'s rise during it
    std::vector<std::string> documents;  ///< the documents owning a pair taken, sorted
};

/// The last update's counts, for the tests (FreeCAD.getOpenReferenceUpdate())
const OpenReferenceUpdate& lastOpenReferenceUpdate();

/** Drops \a feature from the element reference registry (ops#119, ops#120).
 *
 * Link properties register their element references under the feature that holds the
 * referenced element, which can be an object of another document reached through an App::Link.
 * When that feature is destroyed (its document closes, or it is deleted outside the undo
 * history), the properties still referencing it stop being registered under it, so no key of
 * the registry outlives its object. Called by ~DocumentObject(); defined in PropertyLinks.cpp.
 */
void forgetElementReferencesTo(const DocumentObject* feature);

/** Resolves the references that an attach registered again while a document was restored
 * outside an open (File > Revert): an open resolves them at its end, a revert has no such step
 * (ops#120). Called by Document::restore(); defined in PropertyLinks.cpp.
 */
void resolveReregisteredReferences();

/** Adds  doc's references into other documents to those resolveReregisteredReferences()
 * resolves: File > Revert of a document with an older naming revision, whose references take
 * the consumer pass then, those through an App::Link too (ops#124). Called by
 * Document::restore(); defined in PropertyLinks.cpp.
 */
void queueReferencesIntoOtherDocuments(const Document* doc);

/** Takes again the records that a refresh held back while their target was still to be
 * recomputed (ops#564), at the end of \a doc's recompute: those whose target the recompute made,
 * of every document but one whose own recompute is still running. With \a doc null, after the
 * recompute of \a recomputed alone, outside a document's (it leaves the feature touched), the
 * held records whose closure holds it. Called by Document::recompute() and
 * Document::recomputeFeature(); defined in PropertyLinks.cpp.
 */
void updateHeldElementFingerprints(const Document* doc,
                                   const DocumentObject* recomputed = nullptr);

/** Holds the records of the references into \a target, an object in error that a recompute left
 * unmade (it failed without running, or ran and failed with no rule claiming it): the next
 * updateHeldElementFingerprints() takes them as a setter's, with the marks of the model as it is
 * then (ops#579, decision 256). Its shape is its last one, so the element resolves by its name;
 * the marks are what changes: a line drawn while the target was down reads as there before, and
 * one slid onto a vacated place later breaks, as without the failure (ops#585). Defined in
 * PropertyLinks.cpp.
 */
void holdElementReferencesInto(DocumentObject* target);

}  // namespace App
