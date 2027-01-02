// SPDX-License-Identifier: LGPL-2.1-or-later

#pragma once

#include <FCConfig.h>

#include <cstdint>
#include <memory>
#include <optional>
#include <set>
#include <string>
#include <utility>
#include <vector>

#include <Base/Vector3D.h>

#include "ElementFingerprint.h"
#include "ElementRecords.h"
#include "PropertyLinks.h"

namespace Data
{
struct MakerReplacements;
struct GeometryTolerances;
}

namespace App
{

class DocumentObject;
class GeoFeature;

/** One sub-element reference seen by pass 1 of the reference solver (ops#7, Task 2 PR 3).
 *
 * Pass 1 (PropertyLinkBase::collectElementReferences()) runs the exact lookup on every
 * reference of a property and records the outcome here: a reference whose element is missing
 * (just now, or already before), or one that resolved exactly. Pass 2 keeps only those whose
 * target is the feature being updated.
 */
struct AppExport SolverEntry
{
    enum class Kind
    {
        /// The reference's element doesn't exist: the sub is `?<index>`.
        Missing,
        /// The reference resolved exactly (tier 0).
        Exact,
    };

    Kind kind = Kind::Missing;
    /// The property holding the reference (a PropertyXLinkSubList's child for its references).
    PropertyLinkBase* prop = nullptr;
    /// The reference's position in the property's sub list.
    int index = 0;
    /// The linked object the sub is relative to, and the property's owner.
    DocumentObject* obj = nullptr;
    DocumentObject* owner = nullptr;
    /// The sub as pass 1 left it, and the sub-object path before the element, e.g.
    /// `Body.Pad.` (often empty).
    std::string sub;
    std::string prefix;
    /// Missing: the old bare mapped name (empty for an index-only reference).
    std::string oldName;
    /// Missing: the stored index name (`Face3` for `?Face3`). Exact: the resolved element.
    std::string oldIndex;
    /// The reference's saved fingerprint text; empty if none.
    std::string oldFingerprint;
    PropertyLinkBase::ElementPolicy policy = PropertyLinkBase::ElementPolicy::One;
    /// Exact: the bare mapped name the reference holds.
    std::string exactName;
    /// Exact: the index the reference was stored at before pass 1's lookup (which writes the
    /// resolved element's): a naming migration's choice among elements at its place (ops#103).
    std::string storedIndex;
    /// Missing: the reference held an element until pass 1's lookup, so it is lost by this very
    /// edit; false for one stored missing, which the user was told of (ops#621, ops#1563).
    bool lostNow = false;
    /// The bare mapped name the reference was expanded from (Task 2 PR 7); empty if none, and
    /// always in a property that keeps no `from` (only PropertyLinkSub does).
    std::string from;
    /// The reference's guess record (ops#127), if it holds one: the entry is the element the
    /// reference holds, and a resolution keeps the record. \a guessed: the original's name gives
    /// another element again, and this entry is a probe, exact on that one, beside the entry of
    /// the element held (if the reference has one); \a guessedIndex is the element the sub holds
    /// (empty if that is gone). The probe is never solved: the reference snaps back to its
    /// element only if that agrees with the record's original fingerprint (ops#133); otherwise
    /// the probe is dropped and the reference is solved as the element it holds.
    bool guessed = false;
    std::string guessedIndex;
    GuessRecord guess;
    /// A probe for an element the reference held before a later re-pick (ops#1468): the index
    /// of `guess.held`; -1: the original's probe. It snaps back if its element agrees with that
    /// level's fingerprint, and the original's probe wins over it.
    int heldLevel = -1;
    /// Set for a reference found by its source's name (ops#1545, kind sourceGuessKind): the entry is
    /// its original, with no guess record, and this is what the reference holds now. Every solve
    /// writes such a reference a result, the original's missing form if it finds none.
    /// Also for a piece of a split face that was held on the one face left of it, when that face is
    /// split again (ops#1606, leftOfSplitFace()); where its original isn't found, \a standby counts.
    struct HeldBySource
    {
        GuessRecord guess;
        std::string sub;
        PropertyLinkBase::ShadowSub shadow;
    };
    std::optional<HeldBySource> heldBySource;
    /// The reference as what it holds now, right after the entry of its original in the batch: solved
    /// in that one's place where the original isn't found (ops#1606).
    bool standby = false;
    /// The fingerprint a probe's element must agree with.
    const std::string& probeFingerprint() const
    {
        return heldLevel >= 0 && static_cast<std::size_t>(heldLevel) < guess.held.size()
            ? guess.held[static_cast<std::size_t>(heldLevel)].fingerprint
            : guess.origFingerprint;
    }
    /// The lookup has just given a missing reference, whose rejected element held the original's own
    /// name, that name's element again (ops#1503): it only counts where the original was as saved.
    /// A pick made since the rejection carries no such record (pairRewrite()).
    bool nameRejected() const
    {
        return kind == Kind::Exact && !guessed && guess.rejectsOriginalName()
            && exactName == guess.origName;
    }
    /// \a oldFingerprint parsed, at the first call: pass 1 writes the text, the solve only reads it
    /// (ops#1303: the solve parsed each record three times).
    const Data::ElementFingerprint& oldRecord() const
    {
        if (!oldParsed) {
            oldParsed = Data::ElementFingerprint::fromString(oldFingerprint);
        }
        return *oldParsed;
    }
    /// probeFingerprint() parsed, once for the level it was read for
    const Data::ElementFingerprint& probeRecord() const
    {
        if (!probeParsed || probeParsed->first != heldLevel) {
            probeParsed.emplace(heldLevel, Data::ElementFingerprint::fromString(probeFingerprint()));
        }
        return probeParsed->second;
    }
    /// The target's frame moved since the reference's record was taken (ops#557): the motion
    /// that takes the record to the element's old global place in the target's current frame,
    /// P_now.inverse() * P_saved. Empty when the record has no frame or the frame is the same.
    /// Set by pass 2 for every entry of the target.
    std::optional<Base::Placement> frame;
    /// The target's chain moved as one piece since the record (decision 218,
    /// `notes\naming-class-D.md` 11.2): the motion that takes the record to where the element is
    /// now in the target's frame, P_now.inverse() * M * P_saved. The record is read mapped by it,
    /// and \a frame stays empty. Empty when the chain didn't move as one piece, or the mapping is
    /// the identity.
    std::optional<Base::Placement> rigid;
    /// The chain moved as one piece with another edit (decision 234, `notes\naming-class-D.md`
    /// 10.11.2): T = P_now.inverse() * P_saved, the identity where the frame stayed, which takes
    /// the record to the element's old global place, while \a rigid reads it where the element is
    /// if it went with the part. solveOwner() reads both; \a frame stays empty. Also set where the
    /// frame moved for a record without sources, with no followed reading (\a turnFollowed false).
    std::optional<Base::Placement> turned;
    /// The turn's motion M in body coordinates (T without sources), for the evidence.
    Base::Placement turnMotion;
    bool turnFollowed = true;

    /// oldRecord()'s and probeRecord()'s parses
    mutable std::optional<Data::ElementFingerprint> oldParsed;
    mutable std::optional<std::pair<int, Data::ElementFingerprint>> probeParsed;
};

/// What pass 1 gathers for one update of one feature.
struct AppExport SolverBatch
{
    DocumentObject* feature = nullptr;
    bool reverse = false;
    bool notify = false;
    std::vector<SolverEntry> entries;
    /// The properties pass 1 visited, in order, and whether it changed them already (the exact
    /// lookup rewrote a sub, after aboutToSetValue() when notifying).
    std::vector<std::pair<PropertyLinkBase*, bool>> properties;
};

/** A resolution written back by PropertyLinkBase::applyResolutions().
 *
 * Every call gets at least one item, so that a property changed in pass 1 completes its
 * notification; an item with status None carries only the context.
 */
struct AppExport SolverResolution
{
    enum class Status
    {
        None,
        /// The reference names one element: sub and shadow.
        Resolved,
        /// The reference becomes one per element (Expand, Task 2 PR 7): pieces, each with
        /// `from`. Only PropertyLinkSub receives it.
        Expanded,
        /// An exact reference breaks (a continuation under One or Equivalent, or a run-past):
        /// sub and shadow are its missing form, and it keeps its fingerprint.
        Broken,
        /// The reference goes (a collapsing group's other members). Only PropertyLinkSub
        /// receives it.
        Removed,
        /// The reference names one element provisionally (ops#127): sub and shadow as for
        /// Resolved, with \a guess, the record of the original. With \a pieces it becomes one
        /// per element, as for Expanded, each with the record.
        Guessed,
    };

    Status status = Status::None;
    PropertyLinkBase* prop = nullptr;
    int index = -1;
    /// Resolved and Broken: the new sub and its shadow.
    std::string sub;
    PropertyLinkBase::ShadowSub shadow;
    /// Expanded: the sub and shadow of each element, in order, and their `from`.
    std::vector<std::pair<std::string, PropertyLinkBase::ShadowSub>> pieces;
    std::string from;
    /// Resolved by a collapse: the reference's `from` is cleared.
    bool clearFrom = false;
    /// Guessed: written also where another reference of the list holds the element: two pieces of a
    /// split face, joined (ops#1568), each with its record, so that both come back.
    bool keepSecond = false;
    /// Broken: the reference's fingerprint is cleared too (a pick the user rejected: its
    /// fingerprint is the rejected element's, ops#127).
    bool clearFingerprint = false;
    /// The fingerprint the reference takes, if set (ops#1545: its original's). A refresh after the
    /// write renews it where the reference resolves.
    std::optional<std::string> fingerprint;
    /// Guessed: the record. Resolved and Broken always clear a reference's record (ops#127).
    GuessRecord guess;
    /// Resolved by a repair (the user picked the element): the reorder's re-target record ends
    /// too (ops#127). Every other resolution keeps it.
    bool clearRetarget = false;

    /// The update's context.
    DocumentObject* feature = nullptr;
    bool notify = false;
    /// Pass 1 changed the property already.
    bool touched = false;

    /// Set on the first item by a property that rebuilt its sub list (rebuildSubList()): per
    /// old index, the first new index and the count (0: removed). Empty otherwise.
    mutable std::vector<int> firstNew;
    mutable std::vector<int> countNew;
};

/** Rebuilds the parallel lists of a PropertyLinkSub from \a resolutions (Task 2 PR 7):
 * Resolved and Broken replace a reference, Expanded replaces it by its pieces (a piece whose
 * element another reference of the new list or an untouched one already holds is skipped),
 * Removed drops it. Fingerprints of written references are emptied (the caller refreshes them),
 * except a Broken one's, which it keeps unless clearFingerprint is set. \a records, if given, are
 * the references' records (ops#127). Their guess record: Guessed (ops#127) replaces a reference as
 * Resolved does, or by its pieces as Expanded does, and sets it (skipped, as a piece is, when
 * another reference holds its element: ops#138); Broken sets the resolution's
 * (empty, or the one it carries); every other written reference loses it. Their re-target record:
 * every resolution keeps it (each piece of an expanded reference carries it), unless
 * clearRetarget is set. Sets \a firstNew and \a countNew per old index. Returns true if anything
 * was written.
 */
AppExport bool rebuildSubList(const std::vector<SolverResolution>& resolutions,
                              std::vector<std::string>& subs,
                              std::vector<PropertyLinkBase::ShadowSub>& shadows,
                              std::vector<std::string>& fingerprints,
                              std::vector<std::string>& froms,
                              std::vector<int>& firstNew,
                              std::vector<int>& countNew,
                              std::vector<ElementRecords>* records = nullptr);

/// The indices \a mapped (of the old list) in a rebuilt list: each old index m becomes
/// firstNew[m] .. firstNew[m] + countNew[m] - 1, a removed one disappears.
AppExport std::vector<int> remapSubIndices(const std::vector<int>& mapped,
                                           const std::vector<int>& firstNew,
                                           const std::vector<int>& countNew);

/** The reference solver for \a props' references to \a feature's elements: pass 1 (collect, the
 * exact lookup), pass 2 (tiers 0-1 and forced matching per owner, Data::solveOwner()), the
 * write-back, the log and the ReferenceReport. For properties in solver documents only.
 *
 * Returns true if a property changed.
 */
AppExport bool solveElementReferences(DocumentObject* feature,
                                      const std::vector<PropertyLinkBase*>& props,
                                      bool reverse,
                                      bool notify);

/** The reverse update's check (an element-map version change): the element now at a
 * reference's old index is its old element if the fingerprints have the same type and kind, the
 * sizes and radii agree within 1e-9 relative, the directions within 1e-9, and the centres within
 * 1e-7 times \a diagonal (the target's bounding box diagonal), and so do circles' centres and
 * planes' extents when both have one.
 */
AppExport bool fingerprintsAgree(const Data::ElementFingerprint& saved,
                                 const Data::ElementFingerprint& now,
                                 double diagonal);

/** A cheap description of an element (ops#105), for the moved-element check's scan: its type,
 * kind, direction and radii (and a circle's centre) as its fingerprint has them, without the
 * size, centre or extent, and a point of a plane face's plane, a line edge's line or a vertex.
 */
struct AppExport ElementHint
{
    bool valid = false;
    Data::ElementFingerprint intrinsic;
    Base::Vector3d anchor;
    bool hasAnchor = false;
};

/** Fills \a hints with every element of \a type (`Face`, `Edge`, `Vertex`) of \a geo's shape:
 * hints[k - 1] for `<type>k`. Returns false when it gives none (another kind of feature, a
 * sketch's internal elements). Part sets it; without it every element is fingerprinted.
 */
using ElementHintsFunction = bool (*)(const GeoFeature* geo,
                                      const char* type,
                                      std::vector<ElementHint>& hints);
AppExport void setElementHintsFunction(ElementHintsFunction function);

/** Whether \a point lies over the face \a element (`Face7`) of \a geo's shape, within
 * \a distance: its nearest point on the face is inside the face, not on its boundary (ops#360,
 * PR 340 round 4). False for another element type, or when it can't be told. Part sets it;
 * without it no point lies over any face.
 */
using ElementHoldsPointFunction
    = bool (*)(const GeoFeature* geo, const char* element, const Base::Vector3d& point, double distance);
AppExport void setElementHoldsPointFunction(ElementHoldsPointFunction function);

/** Whether the line through \a point along the unit \a along meets the face \a element of
 * \a geo's shape inside it, not on its boundary, within \a distance of the point (PR 366 round 8):
 * the point seen along a Pad's sweep lies over the face. False for another element type, or when
 * it can't be told. Part sets it; without it ElementHoldsPointFunction stands for it.
 */
/** The size (length or area) of the element \a oldElement in \a geo's snapshot taken before its
 * shape changed (GeoFeature::searchElementCache()'s), and of \a newElement of the shape now
 * (ops#1334 B2, the solver-off name guess). False where either is unknown. Part sets it.
 */
using ElementCacheSizesFunction = bool (*)(const GeoFeature* geo,
                                           const std::string& oldElement,
                                           const std::string& newElement,
                                           double& before,
                                           double& after);
AppExport void setElementCacheSizesFunction(ElementCacheSizesFunction function);
/** Whether the element \a newElement of \a geo's shape now lies within the box of \a oldElement in
 * \a geo's snapshot taken before its shape changed, within a small slack (ops#1334 B2's split
 * exemption: a split's piece does; a face that absorbed the old element reaches beyond it). False
 * where it can't be told. Part sets it.
 */
using ElementCacheWithinFunction = bool (*)(const GeoFeature* geo,
                                            const std::string& oldElement,
                                            const std::string& newElement);
AppExport void setElementCacheWithinFunction(ElementCacheWithinFunction function);
AppExport bool elementCacheWithin(const GeoFeature* geo,
                                  const std::string& oldElement,
                                  const std::string& newElement);
AppExport bool elementCacheSizes(const GeoFeature* geo,
                                 const std::string& oldElement,
                                 const std::string& newElement,
                                 double& before,
                                 double& after);

/** Whether the element \a oldElement in \a geo's snapshot taken before its shape changed lies
 * within \a newElement of the shape now (ops#1378, a naming migration's merged class): the same
 * type, no smaller, every sample point of the old element on the new one. False where it can't
 * be told. Part sets it.
 */
using ElementCacheContainsFunction = bool (*)(const GeoFeature* geo,
                                              const std::string& oldElement,
                                              const std::string& newElement);
AppExport void setElementCacheContainsFunction(ElementCacheContainsFunction function);
/// Whether the function is set and could answer (a snapshot exists), and its answer
AppExport std::optional<bool> elementCacheContains(const GeoFeature* geo,
                                                   const std::string& oldElement,
                                                   const std::string& newElement);

using ElementHoldsPointAlongFunction = bool (*)(const GeoFeature* geo,
                                                const char* element,
                                                const Base::Vector3d& point,
                                                const Base::Vector3d& along,
                                                double distance);
AppExport void setElementHoldsPointAlongFunction(ElementHoldsPointAlongFunction function);

/** Whether a PlacementDigestScope (ElementSolverEdits.h) is open on this thread: a document's
 * recompute, a feature's own, or an update of references. What Part measures meanwhile may be kept
 * until the outermost one ends, which calls the function set below on the same thread (ops#1564).
 */
AppExport bool referenceScopeOpen();
using ReferenceScopeEndFunction = void (*)();
AppExport void setReferenceScopeEndFunction(ReferenceScopeEndFunction function);

/** The direction the element named \a name (a mapped name; null: \a geo itself) was swept along,
 * in the frame \a geo's fingerprints are measured in, either sense (PR 366 round 6): a Pad's or
 * Pocket's. ops#524 (PLAN decision 182, N2): a far piece's name names the extrusion that made it
 * (its projection's tag), which may be an earlier feature of \a geo's BaseFeature chain; its
 * direction is turned into \a geo's frame. False for another feature. PartDesign sets it; without
 * it no feature has one.
 */
using ElementSweepDirectionFunction
    = bool (*)(const GeoFeature* geo, const char* name, Base::Vector3d& direction);
AppExport void setElementSweepDirectionFunction(ElementSweepDirectionFunction function);

/** The up-to faces that the line through \a point along the sweep of the far piece named \a name
 * meets, inside them or on their boundary (ops#522, PLAN decision 168), each as
 * Data::ElementFingerprint::UpToFace has it: its owner, and its box, area and normal at the point,
 * its outer wire's centre and the foot (where the line meets it) in the owner's own frame. The up-to
 * faces are those of the extrusion that made the piece (ElementSweepDirectionFunction), on \a geo
 * or before it (ops#524, N2). \a point is in the frame \a geo's fingerprints are measured in,
 * carried by \a geo's current placement, so a point saved before a profile moved by placement
 * moves with it. With \a all, every up-to face too, under the point or not. False when it can't
 * be told: no such extrusion, not a one-sided extrusion up to a face or a shape, an up-to face that
 * is unbounded (a datum plane), or \a geo's shape not made under its current placement. True with
 * no face when the line meets none. PartDesign sets it; without it no point has an up-to face.
 */
using ElementUpToFacesFunction
    = bool (*)(const GeoFeature* geo,
               const char* name,
               const Base::Vector3d& point,
               std::vector<Data::ElementFingerprint::UpToFace>& faces,
               std::vector<Data::ElementFingerprint::UpToFace>* all);
AppExport void setElementUpToFacesFunction(ElementUpToFacesFunction function);

/** Whether a lone far piece named \a name moved within its up-to face (ops#524, PLAN decisions 182
 * and 199 (3)): the line through \a point (as ElementUpToFacesFunction's) meets one face of
 * \a saved's owner inside it, not on its boundary, and so does the line through \a saved's foot;
 * then true when no boundary edge of that face meets the strip the segment between the two
 * meetings spans along the sweep, seen in the owner's own frame, and false when one does. Empty
 * when it can't be told: no foot, no such meeting or two, an end on the boundary, only a seam
 * edge met, a failed section. PartDesign sets it; without it nothing can be told.
 */
using ElementUpToPathFunction
    = std::optional<bool> (*)(const GeoFeature* geo,
                              const char* name,
                              const Data::ElementFingerprint::UpToFace& saved,
                              const Base::Vector3d& point);
AppExport void setElementUpToPathFunction(ElementUpToPathFunction function);

/** The map of what \a maker replaced in its last build (ops#1374, Data::MakerReplacements), or
 * null: \a maker isn't a fillet (Part::Fillet, PartDesign::Fillet), or holds no map valid for the
 * shape it holds now. Part sets it; without it no reference takes PR 646's migration.
 */
using MakerReplacementsFunction
    = const Data::MakerReplacements* (*)(const DocumentObject* maker);
AppExport void setMakerReplacementsFunction(MakerReplacementsFunction function);

/** The fillet witness (ops#1385 P2b, rule G-c, `notes\mitre-witness-1385.md`): true only when
 * \a maker is a fillet holding the result loaded from the file (an old naming stamp) and the
 * fillet built again from its present input, edges and radius with the vertex mitre off equals
 * that result element by element (atSamePlace() at \a diagonal, \a tolerances and \a distance,
 * the place picks' own) and in volume. Any other answer, an exception or no hook: false, and the
 * veto's votes stand. \a why says which. Part sets it.
 */
using MakerWitnessFunction = bool (*)(
    const DocumentObject* maker,
    double diagonal,
    const Data::GeometryTolerances& tolerances,
    double distance,
    std::string* why
);
AppExport void setMakerWitnessFunction(MakerWitnessFunction function);

/** ElementUpToFacesFunction's answer for the far piece \a element (`Face7`) of \a geo's shape,
 * whose fingerprint is \a fingerprint, at its inside point or else its centre: false when the
 * element isn't a far piece (none of its names is a marked projection, PRJ and MOD), has no
 * such point, or no function is set.
 */
AppExport bool elementUpToFaces(
    const GeoFeature* geo,
    const char* element,
    const Data::ElementFingerprint& fingerprint,
    std::vector<Data::ElementFingerprint::UpToFace>& faces
);

/** The mean of the centres of \a element (`Face7`) of \a geo's shape and of its twins, and their
 * number (ops#360, PR 340 round 5): the elements of its type with a name that is one of its
 * names up to an order key (Data::isTwinName(), ops#503 D1). Each centre as the element's
 * fingerprint measures it. Without twins, \a count 1 and \a centroid untouched if one of its
 * names is keyed by its order (Data::isOrderKeyedName()): a lone member. False otherwise, and
 * when the twins can't be measured.
 */
/// For tests: the key elementTwinCentroid() gives \a name before it tests a twin, from its plain
/// form (\a plain) or from its own sections (Data::ownSectionsOf()), which the walk reads. The two
/// are equal for every name the encoder writes (not for a content ending in the escape character,
/// which is outside the grammar: Data::ownSectionsOf()).
AppExport std::string twinKeyForTesting(const std::string& name, bool plain);

/// For tests: the digest of \a name's linked names that elementTwinCentroid() files it under within
/// its twin key; two twins (Data::isTwinName()) have the same one, or one of them has none.
AppExport std::optional<std::size_t> twinDigestForTesting(const std::string& name);

/// For tests: how many times this process read a shape's names of a type into a twin index
/// (elementTwinCentroid(), ops#1303)
AppExport std::size_t twinIndexBuildCountForTesting();

/** While one lives on this thread, elementTwinCentroid() keeps each target shape's names of a type
 * indexed by their twin key, made at its first call, so that N references assigned at once read
 * the target's names once instead of once per reference (ops#640: TestScaling's edge picks grew
 * as N^2). The shapes must not change while one lives; the outermost one's end drops the indexes.
 */
class AppExport TwinIndexScope
{
public:
    TwinIndexScope();
    ~TwinIndexScope();
    TwinIndexScope(const TwinIndexScope&) = delete;
    TwinIndexScope& operator=(const TwinIndexScope&) = delete;
};

/** For tests: while one lives, \a target is the target of a running solve on this thread, as
 * solveElementReferences() makes it: elementTwinCentroid() keeps the target's twin indexes on it
 * until a property of the target changes (ops#1303).
 */
class AppExport RunningSolveForTesting
{
public:
    explicit RunningSolveForTesting(const GeoFeature* target);
    ~RunningSolveForTesting();
    RunningSolveForTesting(const RunningSolveForTesting&) = delete;
    RunningSolveForTesting& operator=(const RunningSolveForTesting&) = delete;

private:
    struct Private;
    std::unique_ptr<Private> d;
};

AppExport bool elementTwinCentroid(
    const GeoFeature* geo,
    const char* element,
    Base::Vector3d& centroid,
    int& count
);

/** Whether \a element of \a geo has a code sibling in it (ops#1334): another element of its type
 * holding a name that is a code sibling (Data::NameAncestry::isCodeSibling()) of one of its names,
 * plain. 1 if so, else 0; only a name with an identity code (`;FCW`) is scanned for, so every
 * other element costs one substring test per name. The record's count (ElementFingerprint's
 * codeSiblings), the solver's gate for dropping code siblings from tier 1.
 */
AppExport int elementCodeSiblings(const GeoFeature* geo, const char* element);

/** The second name of \a element of \a geo's shape (Data::ElementMap::addAlias(), ops#1506), plain, as
 * the record keeps it (ElementFingerprint's source): the name of the source element it is the one
 * image of. Empty for a vertex, without one, for a name that is only an index (`Face6;...`, a source
 * shape without names, ops#1545), when it is one of several pieces (MAPPER_FLAG_ORPHAN_PIECE) and
 * when another element holds the name, or has it as its second name too. Of several, the least.
 */
AppExport std::string elementSourceName(const GeoFeature* geo, const char* element);

/// Whether the second name \a alias says its element is one of several pieces of its source.
AppExport bool isPieceAlias(const std::string& alias);

/** The faces of \a geo's shape at each end of the edge \a element (`Edge7`), from its
 * outline's start (`pointsAlong()`) to its end: per end, the faces holding that vertex and not the edge (index names, ops#1472). False for
 * another element type, an edge without two distinct ends, or when it can't be told. Part sets it;
 * without it no edge has end faces.
 */
using ElementEndFacesFunction
    = bool (*)(const GeoFeature* geo, const char* element, std::vector<std::vector<std::string>>& ends);
AppExport void setElementEndFacesFunction(ElementEndFacesFunction function);

/** Whether the edge \a element (`Edge7`) of \a geo's shape is the one edge that two faces share, with
 * \a faces those two (index names), or the only edge of the shape, with \a faces empty (ops#1560). An
 * arc or a whole closed edge. False otherwise, for another element type, or when it can't be told.
 * Part sets it; without it no edge is.
 */
using ElementSoleEdgeFunction
    = bool (*)(const GeoFeature* geo, const char* element, std::vector<std::string>& faces);
AppExport void setElementSoleEdgeFunction(ElementSoleEdgeFunction function);

/** What shows the edge \a element of \a geo, a piece of a closed edge by its name
 * (Data::isClosedTwinName()), without its order among the pieces, as the record keeps it
 * (ElementFingerprint's soleEdge, ops#1560). None for another edge, for one that shares its two
 * faces with a second one, or where the names of one of them that hold no order don't tell it apart
 * (Data::faceDigestWithoutOrder()).
 */
AppExport std::optional<std::vector<std::uint64_t>> elementSoleEdge(const GeoFeature* geo, const char* element);

/** The end faces of the edge \a element of \a geo as the record keeps them (ElementFingerprint's
 * ends, ops#1472, `notes/rim-twin-ends-1472.md` D1): per end, the sorted digests of every name,
 * plain, of every face there. Empty when the edge has none, an end has no named face, or an end has
 * more than ElementFingerprint::MaxEndFaces digests.
 */
AppExport std::vector<std::vector<std::uint64_t>> elementEndFaces(const GeoFeature* geo, const char* element);

/** The edges of \a geo's shape that end at the vertex \a element (`Vertex7`): each one's index name
 * and its unit direction away from the vertex, a closed edge's both (ops#1455). False for another
 * element type or when it can't be told. Part sets it; without it no vertex has a corner.
 */
using ElementEdgesAtFunction = bool (*)(const GeoFeature* geo,
                                        const char* element,
                                        std::vector<std::pair<std::string, Base::Vector3d>>& edges);
AppExport void setElementEdgesAtFunction(ElementEdgesAtFunction function);

/** The corner of the vertex \a element of \a geo as the record keeps it (ElementFingerprint's
 * corner, ops#1455, `notes/lone-crossing-corner-1455.md` R1): only of a vertex named by the side its
 * edge goes to (Data::isCrossingName()), where three edges meet, each with a name of its own and once,
 * whose directions don't lie in one plane. A vertex \a geo carries from another object, without
 * its edges, has that object's corner (GeoFeature::carriedElement(), R3).
 */
AppExport std::optional<Data::ElementFingerprint::Corner> elementCorner(const GeoFeature* geo,
                                                                       const char* element);

/// The digests of every face name of \a geo's shape, plain (ops#1472): the end faces that survive.
AppExport std::set<std::uint64_t> faceNameDigests(const GeoFeature* geo);

/** The placement sources and loci of \a geo's chain (decision 218, `notes\naming-class-D.md` 11.3
 * and 11.9), sorted as the record keeps them. The chain is \a geo's out-list (a Body's: its Tip and
 * the Tip's out-list). A source is an object whose placement is its own: a sketch, a datum, a
 * primitive, a Part feature, a binder; not an `App::` object, a Body or another PartDesign
 * feature, whose placement is its chain's. An up-to face's or shape's owner is always one. A
 * locus is an origin line or plane that an object of the chain or \a geo names as geometry (a
 * revolve's or pattern's axis, a mirror plane, a sketch's external geometry). Placements and
 * loci are in body coordinates.
 */
AppExport void placementSources(
    const GeoFeature* geo,
    std::vector<Data::ElementFingerprint::Source>& sources
);

/// The bare mapped name in a shadow's new-style name (`Body.;<name>.Face3` -> `<name>`), or an
/// empty string.
AppExport std::string bareMappedName(const std::string& newStyleName);

/** Whether the bare mapped name \a name is index-made all the way down (FreeCAD-CH, ops#502, PLAN
 * decision 247's P-beta 2): every section has the IDX flag, or is an op section made from linked
 * names that all are, recursively, with no other source (no reference ID such as a sketch's
 * geometry, no MLN id). Such a name says nothing of its element's identity beyond indices: a
 * naming migration takes it for no name. False past \a depth levels (a malformed name), and for
 * an empty one.
 */
AppExport bool indexMadeOnly(const std::string& name, int depth = 8);

/// What a reverse update (an element map version change, e.g. a naming migration: ops#103) did
/// to one reference: kept on its name's element, moved to the element its old geometry gives,
/// or broken.
enum class MigrationOutcome
{
    Kept,
    Moved,
    Broken,
};

/// Counts \a outcome for \a owner's document, for reportReferenceMigration().
AppExport void countReferenceMigration(const DocumentObject* owner, MigrationOutcome outcome);

/// One warning per document with its counts since the last call, if any; clears them. Called at
/// the end of each recompute.
AppExport void reportReferenceMigration();

/** Whether a reference resolved by geometry was found again in the same place (ops#391,
 * decision 97 D): \a guess is a `tier2` or `tier3` record with the original's fingerprint, the
 * element \a sub gives in \a obj sits where the original was (Data::atSamePlace(), with the
 * solver's tolerances and the target's diagonal) and none of the record's alternatives sits
 * there too. From the saved record and the current shape alone, so it reads the same after a
 * reopen. False for any other record, and when anything can't be measured.
 */
AppExport bool reboundInPlace(DocumentObject* obj, const std::string& sub, const GuessRecord& guess);

/** Whether the flat face a guess holds is also the one face with its original's source's name
 * (ops#1545), on the original's plane and not away from where it was: the guess is right, and needs no
 * warning. \a guess is a `tier2`, `tier3` or `geometric` record with the original's fingerprint. From
 * the saved record and the current shape alone, as reboundInPlace(): the record stays a guess, a later
 * solve reads it as before, and the warning is back once the names no longer agree.
 */
AppExport bool confirmedBySource(DocumentObject* obj, const std::string& sub, const GuessRecord& guess);

/** Whether \a guess is the record of a piece of a split face, held on the one face left of it, whose
 * name \a held is (ops#1568), and the piece's name lists edges that tell it from the others. */
AppExport bool leftOfSplitFace(const GuessRecord& guess, const std::string& held);

}  // namespace App
