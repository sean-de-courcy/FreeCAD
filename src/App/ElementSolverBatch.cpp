// SPDX-License-Identifier: LGPL-2.1-or-later

#include "ElementSolverBatch.h"

#include <algorithm>
#include <atomic>
#include <cctype>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <functional>
#include <iomanip>
#include <limits>
#include <locale>
#include <map>
#include <memory>
#include <optional>
#include <mutex>
#include <set>
#include <sstream>
#include <string_view>
#include <thread>
#include <tuple>
#include <unordered_map>

#include <Base/Console.h>
#include <Base/Exception.h>
#include <Base/Parameter.h>
#include <Base/Writer.h>

#include "Application.h"
#include "ComplexGeoData.h"
#include "Datums.h"
#include "Document.h"
#include "DocumentObject.h"
#include "ElementFingerprint.h"
#include "ElementNamingUtils.h"
#include "ElementSolver.h"
#include "ElementSolverEdits.h"
#include "Expression.h"
#include "GeoFeature.h"
#include "NameTable.h"
#include "NamingRevision.h"
#include "MappedElement.h"
#include "PropertyExpressionEngine.h"
#include "PropertyGeo.h"
#include "PropertyPythonObject.h"
#include "RecomputeContinuation.h"
#include "ReferenceReport.h"

FC_LOG_LEVEL_INIT("PropertyLinks", true, true)

namespace App
{

namespace
{
ElementHintsFunction elementHintsFunction = nullptr;
ElementHoldsPointFunction elementHoldsPointFunction = nullptr;
ElementHoldsPointAlongFunction elementHoldsPointAlongFunction = nullptr;
ElementSweepDirectionFunction elementSweepDirectionFunction = nullptr;
ElementUpToFacesFunction elementUpToFacesFunction = nullptr;
ElementUpToPathFunction elementUpToPathFunction = nullptr;
MakerReplacementsFunction makerReplacementsFunction = nullptr;
MakerWitnessFunction makerWitnessFunction = nullptr;
ElementEndFacesFunction elementEndFacesFunction = nullptr;
ElementSoleEdgeFunction elementSoleEdgeFunction = nullptr;
ElementEdgesAtFunction elementEdgesAtFunction = nullptr;

struct MigrationCounts
{
    int kept = 0;
    int moved = 0;
    int broken = 0;
};
// By the owner document's name: a document may be closed before the counts are reported.
std::map<std::string, MigrationCounts> migrationCounts;

// The objects edited since their document was opened (ElementSolverEdits.h), and the depth of
// solveElementReferences() calls, whose writes aren't edits.
std::map<const Document*, std::set<const DocumentObject*>> editsSinceOpen;
// Design Q (ops#1385): the properties whose expressions ran since the open, and the objects whose
// first run moved a restored value (editedSinceOpen() only)
std::map<const Document*, std::set<std::pair<const DocumentObject*, const Property*>>>
    expressionsRunSinceOpen;
std::map<const Document*, std::set<const DocumentObject*>> expressionEditsSinceOpen;
int solving = 0;

// The digests of one recompute (PlacementDigestScope, ElementSolverEdits.h). A digest depends on
// its object's own properties, the keys of the objects they link (IDs and document names, which
// don't change), whether the object's Placement is a source of the target (`source`) and the
// target's document (keys name another document's objects by it).
struct DigestCache
{
    enum Mode
    {
        Off,
        On,
        Verify,
    };
    struct Key
    {
        std::uintptr_t object = 0;
        std::uintptr_t doc = 0;
        bool source = false;
        bool operator<(const Key& other) const
        {
            return std::tie(object, doc, source) < std::tie(other.object, other.doc, other.source);
        }
    };
    std::mutex mutex;
    int depth = 0;
    std::thread::id owner;
    Mode mode = On;
    std::map<Key, std::uint64_t> digests;
    // Bumped by every forget: a digest made while one ran (another thread's edit) isn't kept
    std::uint64_t epoch = 0;
    // For the log at the end of the outermost scope
    std::uint64_t calls = 0;
    std::uint64_t made = 0;
    std::uint64_t reused = 0;
    std::uint64_t differed = 0;
    double seconds = 0.0;
};

DigestCache& digestCache()
{
    static DigestCache cache;
    return cache;
}

// The cache's depth, read without its mutex by forgetPlacementDigestOf()
std::atomic<int> digestDepth {0};

// An environment variable, or empty
std::string environmentValue(const char* name)
{
#ifdef _MSC_VER
    char* value = nullptr;
    std::size_t size = 0;
    if (_dupenv_s(&value, &size, name) != 0 || !value) {
        return {};
    }
    std::string text(value);
    std::free(value);
    return text;
#else
    const char* value = std::getenv(name);
    return value ? std::string(value) : std::string();
#endif
}

// FREECAD_CH_DIGEST_CACHE, or empty
std::string digestCacheMode()
{
    return environmentValue("FREECAD_CH_DIGEST_CACHE");
}

// The solver profile (SolverSiteTimer, ElementSolverEdits.h): on for the outermost scope's thread
// while FREECAD_CH_SOLVER_PROFILE was set at its open
struct SolverProfile
{
    std::atomic<bool> on {false};
    std::thread::id thread;
    double seconds[static_cast<int>(SolverSite::Count)] = {};
    std::uint64_t calls[static_cast<int>(SolverSite::Count)] = {};
};

SolverProfile& solverProfile()
{
    static SolverProfile profile;
    return profile;
}

// A target shape's names of one type by twin key, then by topLinkedDigest(): each element's
// index and the name's own sections (elementTwinCentroid()). A name without a digest is `loose`:
// tested against every name of its twin key.
struct TwinGroup
{
    std::unordered_map<std::size_t, std::vector<std::pair<int, std::string>>> byDigest;
    std::vector<std::pair<int, std::string>> loose;
    bool operator==(const TwinGroup&) const = default;
};
using TwinIndex = std::unordered_map<std::string, TwinGroup>;

// A twin index the running solve keeps for its target (ops#1303), with the element map it was read
// from. A map shared with a copy of the shape and written through the copy changes no property of
// the target, so the batch isn't marked stale: the map's address and size tell.
struct KeptTwinIndex
{
    TwinIndex index;
    const void* map = nullptr;
    std::size_t size = 0;
};

// The running solveElementReferences()' measured fingerprints (batchElementFingerprint(),
// ElementSolverEdits.h) and its target's twin indexes by type (elementTwinCentroid()), innermost
// first
struct BatchFingerprints
{
    const PropertyContainer* target = nullptr;
    std::map<std::string, Data::ElementFingerprint>* measured = nullptr;
    std::map<std::string, KeptTwinIndex> twins;
    // A property of the target changed since they were measured
    bool stale = false;
    // FREECAD_CH_FINGERPRINT_SHORTCUTS=verify: each one used is measured (each index built) again
    // and compared
    bool verify = false;
    BatchFingerprints* previous = nullptr;
};
thread_local BatchFingerprints* runningBatch = nullptr;

struct BatchFingerprintsScope
{
    BatchFingerprints batch;
    BatchFingerprintsScope(const PropertyContainer* target,
                           std::map<std::string, Data::ElementFingerprint>* measured)
    {
        batch.target = target;
        batch.measured = measured;
        // FREECAD_CH_FINGERPRINT_SHORTCUTS=off: none kept
        const std::string mode = environmentValue("FREECAD_CH_FINGERPRINT_SHORTCUTS");
        batch.stale = mode == "off";
        batch.verify = mode == "verify";
        batch.previous = runningBatch;
        runningBatch = &batch;
    }
    ~BatchFingerprintsScope()
    {
        runningBatch = batch.previous;
    }
    BatchFingerprintsScope(const BatchFingerprintsScope&) = delete;
    BatchFingerprintsScope& operator=(const BatchFingerprintsScope&) = delete;
};

BatchFingerprints* batchOf(const PropertyContainer* target)
{
    for (auto batch = runningBatch; batch; batch = batch->previous) {
        if (batch->target == target) {
            return batch->stale ? nullptr : batch;
        }
    }
    return nullptr;
}

const char* solverSiteName(int site)
{
    static const char* names[] = {"updateRefs",
                                  "solve",
                                  "pass1",
                                  "pass2Frames",
                                  "pool",
                                  "measure",
                                  "solveOwner",
                                  "writeBack",
                                  "update",
                                  "updateCompare",
                                  "fingerprint",
                                  "fpResolve",
                                  "fpGet",
                                  "fpTwin",
                                  "fpCodeSiblings",
                                  "fpUpTo",
                                  "fpClosure",
                                  "fpSources",
                                  "fpString",
                                  "held"};
    static_assert(sizeof(names) / sizeof(names[0]) == static_cast<int>(SolverSite::Count));
    return names[site];
}

// Whether this thread's recompute keeps digests now (the cache's mutex held)
bool digestCacheActive(const DigestCache& cache)
{
    return cache.depth > 0 && cache.mode != DigestCache::Off
        && cache.owner == std::this_thread::get_id();
}

// Whether a record with these marks was taken while every object of `failures` (IDs) was passing
// its base through after a failure (ops#814): each has a mark flagged failed, and none that isn't
// (two documents' objects sharing the ID: the record can't tell which was the chain's). False
// for a record without marks.
bool takenUnderFailures(const std::vector<Data::ElementFingerprint::Mark>& marks,
                        const std::vector<long>& failures)
{
    for (const long tag : failures) {
        bool flagged = false;
        bool unflagged = false;
        for (const auto& mark : marks) {
            if (mark.tag == tag) {
                (mark.failed ? flagged : unflagged) = true;
            }
        }
        if (!flagged || unflagged) {
            return false;
        }
    }
    return true;
}
}  // namespace

PlacementDigestScope::PlacementDigestScope()
{
    auto& cache = digestCache();
    std::lock_guard<std::mutex> lock(cache.mutex);
    if (cache.depth == 0) {
        cache.owner = std::this_thread::get_id();
        const std::string text = digestCacheMode();
        cache.mode = text == "off" ? DigestCache::Off
            : text == "verify"     ? DigestCache::Verify
                                   : DigestCache::On;
        cache.digests.clear();
        cache.calls = cache.made = cache.reused = cache.differed = 0;
        cache.seconds = 0.0;
        auto& profile = solverProfile();
        profile.on = false;
        if (!environmentValue("FREECAD_CH_SOLVER_PROFILE").empty()) {
            profile.thread = cache.owner;
            std::fill(std::begin(profile.seconds), std::end(profile.seconds), 0.0);
            std::fill(std::begin(profile.calls), std::end(profile.calls), 0);
            profile.on = true;
        }
    }
    else if (cache.owner != std::this_thread::get_id()) {
        return;
    }
    ++cache.depth;
    ++digestDepth;
    active = true;
}

PlacementDigestScope::~PlacementDigestScope()
{
    if (!active) {
        return;
    }
    auto& cache = digestCache();
    // Logged after the mutex is released: a console observer may change a property (a forget)
    std::uint64_t calls = 0;
    std::uint64_t made = 0;
    std::uint64_t reused = 0;
    std::uint64_t differed = 0;
    double seconds = 0.0;
    {
        std::lock_guard<std::mutex> lock(cache.mutex);
        --digestDepth;
        if (--cache.depth > 0) {
            return;
        }
        cache.digests.clear();
        calls = cache.calls;
        made = cache.made;
        reused = cache.reused;
        differed = cache.differed;
        seconds = cache.seconds;
    }
    if (calls > 0) {
        FC_LOG("placement sources: " << calls << " calls, " << seconds << " s; digests made " << made
                                     << ", reused " << reused);
    }
    auto& profile = solverProfile();
    if (profile.on.exchange(false)) {
        std::ostringstream text;
        for (int site = 0; site < static_cast<int>(SolverSite::Count); ++site) {
            if (profile.calls[site] > 0) {
                text << " " << solverSiteName(site) << " " << profile.calls[site] << "x "
                     << std::fixed << std::setprecision(4) << profile.seconds[site] << ";";
            }
        }
        FC_LOG("solver profile:" << text.str());
    }
    if (differed > 0) {
        FC_ERR("placement digests: " << differed << " kept digests differ from a fresh one");
    }
}

SolverSiteTimer::SolverSiteTimer(SolverSite which)
{
    auto& profile = solverProfile();
    if (profile.on.load(std::memory_order_relaxed) && profile.thread == std::this_thread::get_id()) {
        site = static_cast<int>(which);
        start = std::chrono::steady_clock::now().time_since_epoch().count();
    }
}

SolverSiteTimer::~SolverSiteTimer()
{
    auto& profile = solverProfile();
    if (site < 0 || !profile.on.load(std::memory_order_relaxed)) {
        return;
    }
    const auto ticks = std::chrono::steady_clock::now().time_since_epoch().count() - start;
    profile.seconds[site] += std::chrono::duration<double>(std::chrono::steady_clock::duration(ticks)).count();
    ++profile.calls[site];
}

bool batchElementFingerprint(const GeoFeature* geo,
                             const std::string& element,
                             bool& measured,
                             Data::ElementFingerprint& fingerprint)
{
    auto batch = batchOf(geo);
    if (!batch) {
        return false;
    }
    auto it = batch->measured->find(element);
    if (it == batch->measured->end()) {
        return false;
    }
    // An element getElementFingerprint() gave nothing for is kept as an invalid fingerprint
    measured = it->second.isValid();
    fingerprint = it->second;
    if (batch->verify) {
        Data::ElementFingerprint fresh;
        const bool freshMeasured = geo->getElementFingerprint(element.c_str(), fresh);
        if (freshMeasured != measured
            || (measured && fresh.toString() != fingerprint.toString())) {
            FC_ERR("fingerprint shortcuts: a kept measurement of " << geo->getFullName() << "."
                                                                   << element << " differs");
        }
        measured = freshMeasured;
        fingerprint = fresh;
    }
    return true;
}

void keepBatchElementFingerprint(const GeoFeature* geo,
                                 const std::string& element,
                                 bool measured,
                                 const Data::ElementFingerprint& fingerprint)
{
    if (auto batch = batchOf(geo)) {
        batch->measured->emplace(element,
                                 measured ? fingerprint : Data::ElementFingerprint());
    }
}

void forgetPlacementDigestOf(const PropertyContainer* container)
{
    // The running batches' measurements of the container's shape (batchElementFingerprint())
    for (auto batch = runningBatch; batch; batch = batch->previous) {
        if (container && batch->target == container) {
            batch->stale = true;
        }
    }
    if (container && digestDepth.load(std::memory_order_relaxed) > 0) {
        forgetPlacementDigest(dynamic_cast<const DocumentObject*>(container));
    }
}

void forgetPlacementDigest(const void* obj)
{
    auto& cache = digestCache();
    std::lock_guard<std::mutex> lock(cache.mutex);
    if (cache.depth == 0 || !obj) {
        return;
    }
    ++cache.epoch;
    if (cache.digests.empty()) {
        return;
    }
    const auto key = reinterpret_cast<std::uintptr_t>(obj);
    auto from = cache.digests.lower_bound(DigestCache::Key {key, 0, false});
    auto to = from;
    while (to != cache.digests.end() && to->first.object == key) {
        ++to;
    }
    cache.digests.erase(from, to);
}

void forgetEditsSinceOpen(const Document* doc)
{
    editsSinceOpen.erase(doc);
    expressionsRunSinceOpen.erase(doc);
    expressionEditsSinceOpen.erase(doc);
}

bool expressionRanSinceOpen(const DocumentObject* obj, const Property* prop)
{
    const Document* doc = obj ? obj->getDocument() : nullptr;
    if (!doc) {
        return true;
    }
    auto it = expressionsRunSinceOpen.find(doc);
    return it != expressionsRunSinceOpen.end() && it->second.count({obj, prop}) != 0;
}

void noteExpressionsRan(const DocumentObject* obj, const std::vector<const Property*>& props,
                        bool moved)
{
    const Document* doc = obj ? obj->getDocument() : nullptr;
    if (!doc) {
        return;
    }
    auto& ran = expressionsRunSinceOpen[doc];
    for (const auto* prop : props) {
        ran.emplace(obj, prop);
    }
    if (moved) {
        expressionEditsSinceOpen[doc].insert(obj);
    }
}

void forgetExpressionRunsOf(const DocumentObject* obj)
{
    // Its document may be gone already: every document's record
    for (auto& [doc, ran] : expressionsRunSinceOpen) {
        auto from = ran.lower_bound({obj, nullptr});
        auto to = from;
        while (to != ran.end() && to->first == obj) {
            ++to;
        }
        ran.erase(from, to);
    }
    for (auto& [doc, edited] : expressionEditsSinceOpen) {
        edited.erase(obj);
    }
}

void noteEditSinceOpen(const DocumentObject* obj)
{
    if (obj && obj->getDocument()) {
        editsSinceOpen[obj->getDocument()].insert(obj);
    }
}

void noteChangeSinceOpen(const DocumentObject* obj, const Property* prop)
{
    // Any change, the solver's own and an output's included: a digest skips outputs by the
    // property's status, which a change can set
    forgetPlacementDigest(obj);
    const Document* doc = obj ? obj->getDocument() : nullptr;
    if (!doc || !prop || solving > 0 || doc->testStatus(Document::Restoring)
        || doc->testStatus(Document::Recomputing) || obj->isRecomputing()
        || (prop->getType() & (Prop_Output | Prop_Transient)) != 0
        || prop->testStatus(Property::Output) || prop->testStatus(Property::Transient)) {
        return;
    }
    // The element map version is the migration's own stamp
    const char* name = prop->getName();
    if (name && std::strcmp(name, "_ElementMapVersion") == 0) {
        return;
    }
    editsSinceOpen[doc].insert(obj);
}

std::vector<std::string> editsSinceOpenNames(const Document* doc)
{
    std::vector<std::string> names;
    auto it = editsSinceOpen.find(doc);
    if (it == editsSinceOpen.end()) {
        return names;
    }
    // An object deleted since stays in the record (its pointer is never dereferenced elsewhere):
    // only the document's live objects are named
    for (auto live : doc->getObjects()) {
        if (it->second.count(live) != 0 && live->getNameInDocument()) {
            names.emplace_back(live->getNameInDocument());
        }
    }
    return names;
}

bool editedSinceOpen(const DocumentObject* feature)
{
    if (!feature || !feature->getDocument()) {
        return false;
    }
    auto edited = [](const DocumentObject* obj) {
        for (const auto* record : {&editsSinceOpen, &expressionEditsSinceOpen}) {
            auto it = record->find(obj->getDocument());
            if (it != record->end() && it->second.count(obj) != 0) {
                return true;
            }
        }
        return false;
    };
    if (edited(feature)) {
        return true;
    }
    // Another document's object may have been edited and saved before this one was opened,
    // which no record here shows: an edit (decision 217 (3), review pr475b-r3)
    const auto chain = feature->getOutListRecursive();
    return std::any_of(chain.begin(), chain.end(), [&](const DocumentObject* obj) {
        return obj && (obj->getDocument() != feature->getDocument() || edited(obj));
    });
}

/** Whether one name can only mean one place in \a feature's shape: it and everything it is built
 * from are steps of PartDesign Bodies that take their solid from one step before and name what they
 * add as their own, or make no solid (ops#1497). Any other feature may put a second instance of a
 * solid beside the first without a mark in the names: a Draft array without links, a Clone, a
 * binder, a link group, any Part feature moved by its Placement. When the first instance's crossing
 * goes and the second's comes, it takes the name, and no name shows it. So the types are listed, by
 * their exact names (App can't name them), and a type not listed is one that may.
 */
static bool namesOneInstance(const DocumentObject* feature)
{
    static const std::set<std::string_view> known {
        // New geometry on the step before
        "PartDesign::Pad", "PartDesign::Pocket", "PartDesign::Revolution", "PartDesign::Groove",
        "PartDesign::AdditiveLoft", "PartDesign::SubtractiveLoft", "PartDesign::AdditivePipe",
        "PartDesign::SubtractivePipe", "PartDesign::AdditiveHelix", "PartDesign::SubtractiveHelix",
        "PartDesign::Hole", "PartDesign::AdditiveBox", "PartDesign::SubtractiveBox",
        "PartDesign::AdditiveCylinder", "PartDesign::SubtractiveCylinder",
        "PartDesign::AdditiveWedge", "PartDesign::SubtractiveWedge", "PartDesign::AdditivePrism",
        "PartDesign::SubtractivePrism",
        // The step before, changed
        "PartDesign::Fillet", "PartDesign::Chamfer", "PartDesign::Draft", "PartDesign::Thickness",
        // Copies marked as such, which crossesSourcesWithoutOrder() refuses
        "PartDesign::LinearPattern", "PartDesign::PolarPattern", "PartDesign::Mirrored",
        "PartDesign::MultiTransform",
        // Another feature's tool put on the step before, at the place it has there
        "PartDesign::FeatureApply",
        "PartDesign::Body",
        // No solid
        "Sketcher::SketchObject", "PartDesign::Plane", "PartDesign::Line", "PartDesign::Point",
        "PartDesign::CoordinateSystem", "Part::DatumPlane", "Part::DatumLine", "Part::DatumPoint",
        "Part::LocalCoordinateSystem", "App::Origin", "App::Plane", "App::Line", "App::Point",
        "App::LocalCoordinateSystem", "App::VarSet", "PartDesign::StudioConfig", "Spreadsheet::Sheet"};
    const auto isKnown = [](const DocumentObject* obj) {
        if (!obj || known.count(obj->getTypeId().getName()) == 0) {
            return false;
        }
        // A studio's part mirror: its copy has no mark (FeatureApply::toolOf())
        const auto owner = dynamic_cast<const PropertyLink*>(obj->getPropertyByName("StudioOwner"));
        return !owner || !owner->getValue()
            || !owner->getValue()->getTypeId().isDerivedFrom(
                Base::Type::fromName("PartDesign::Transformed"));
    };
    try {
        const auto chain = feature->getOutListRecursive();
        return isKnown(feature) && std::all_of(chain.begin(), chain.end(), isKnown);
    }
    catch (const Base::Exception&) {
        return false;
    }
}

void setElementHintsFunction(ElementHintsFunction function)
{
    elementHintsFunction = function;
}

void setElementEndFacesFunction(ElementEndFacesFunction function)
{
    elementEndFacesFunction = function;
}

void setElementSoleEdgeFunction(ElementSoleEdgeFunction function)
{
    elementSoleEdgeFunction = function;
}

void setElementEdgesAtFunction(ElementEdgesAtFunction function)
{
    elementEdgesAtFunction = function;
}

void setElementHoldsPointFunction(ElementHoldsPointFunction function)
{
    elementHoldsPointFunction = function;
}

void setElementHoldsPointAlongFunction(ElementHoldsPointAlongFunction function)
{
    elementHoldsPointAlongFunction = function;
}

namespace
{
ElementCacheSizesFunction elementCacheSizesFunction = nullptr;
}

void setElementCacheSizesFunction(ElementCacheSizesFunction function)
{
    elementCacheSizesFunction = function;
}

namespace
{
ElementCacheWithinFunction elementCacheWithinFunction = nullptr;
}

void setElementCacheWithinFunction(ElementCacheWithinFunction function)
{
    elementCacheWithinFunction = function;
}

bool elementCacheWithin(const GeoFeature* geo,
                        const std::string& oldElement,
                        const std::string& newElement)
{
    return elementCacheWithinFunction && elementCacheWithinFunction(geo, oldElement, newElement);
}

bool elementCacheSizes(const GeoFeature* geo,
                       const std::string& oldElement,
                       const std::string& newElement,
                       double& before,
                       double& after)
{
    return elementCacheSizesFunction
        && elementCacheSizesFunction(geo, oldElement, newElement, before, after);
}

namespace
{
ElementCacheContainsFunction elementCacheContainsFunction = nullptr;
}

void setElementCacheContainsFunction(ElementCacheContainsFunction function)
{
    elementCacheContainsFunction = function;
}

std::optional<bool> elementCacheContains(const GeoFeature* geo,
                                         const std::string& oldElement,
                                         const std::string& newElement)
{
    double before = 0.0;
    double after = 0.0;
    if (!elementCacheContainsFunction
        || !elementCacheSizes(geo, oldElement, newElement, before, after)) {
        return std::nullopt;  // no snapshot, or another type: it can't be told
    }
    return elementCacheContainsFunction(geo, oldElement, newElement);
}

void setElementSweepDirectionFunction(ElementSweepDirectionFunction function)
{
    elementSweepDirectionFunction = function;
}

void setElementUpToFacesFunction(ElementUpToFacesFunction function)
{
    elementUpToFacesFunction = function;
}

void setElementUpToPathFunction(ElementUpToPathFunction function)
{
    elementUpToPathFunction = function;
}

void setMakerReplacementsFunction(MakerReplacementsFunction function)
{
    makerReplacementsFunction = function;
}

void setMakerWitnessFunction(MakerWitnessFunction function)
{
    makerWitnessFunction = function;
}

void countReferenceMigration(const DocumentObject* owner, MigrationOutcome outcome)
{
    auto doc = owner ? owner->getDocument() : nullptr;
    if (!doc) {
        return;
    }
    auto& counts = migrationCounts[doc->getName()];
    switch (outcome) {
        case MigrationOutcome::Kept:
            ++counts.kept;
            break;
        case MigrationOutcome::Moved:
            ++counts.moved;
            break;
        case MigrationOutcome::Broken:
            ++counts.broken;
            break;
    }
}

void reportReferenceMigration()
{
    // Every document's: a recompute re-derives the references other documents hold into it
    auto counts = std::move(migrationCounts);
    migrationCounts.clear();
    for (const auto& [name, count] : counts) {
        FC_WARN(
            "Document '" << name << "': " << count.kept + count.moved + count.broken
                         << " element references re-derived from their geometry after a "
                            "naming change: "
                         << count.moved << " moved back to their element, " << count.broken
                         << " broken (their features name them)"
        );
    }
}

std::string bareMappedName(const std::string& newStyleName)
{
    const char* element = Data::findElementName(newStyleName.c_str());
    const char* mapped = element ? Data::isMappedElement(element) : nullptr;
    if (!mapped) {
        return {};
    }
    std::string name(mapped);
    // The index name after the last dot: `<name>.Face3`.
    auto dot = name.rfind('.');
    if (dot != std::string::npos) {
        name.resize(dot);
    }
    return name;
}

// P-beta 2 (decision 247): see the header
bool indexMadeOnly(const std::string& name, int depth)
{
    // (no text test for the flag first: a linked name may be interned, `~<ID>`)
    if (depth <= 0 || name.empty()) {
        return false;
    }
    const auto& sections = Data::MappedName::getDecodedMappedName(name);
    auto real = [](const std::string& value) {
        return !value.empty() && value != Data::EMPTY_VALUE;
    };
    auto allIndexMade = [&](const std::vector<std::string>& names) {
        return std::all_of(names.begin(), names.end(), [&](const std::string& linked) {
            return !real(linked) || indexMadeOnly(linked, depth - 1);
        });
    };
    return !sections.empty()
        && std::all_of(sections.begin(), sections.end(), [&](const auto& section) {
               if (section.opCode == "MLN" || !allIndexMade(section.connectedElements)) {
                   return false;
               }
               if (section.hasMapperFlag(Data::MAPPER_FLAG_INDEX)) {
                   return allIndexMade(section.linkedNames);
               }
               const auto& ids = section.referenceIDs;
               return std::none_of(ids.begin(), ids.end(), real)
                   && std::any_of(section.linkedNames.begin(), section.linkedNames.end(), real)
                   && allIndexMade(section.linkedNames);
           });
}

void placementSources(const GeoFeature* geo, std::vector<Data::ElementFingerprint::Source>& sources)
{
    // The time it takes, for the recompute's log line (PlacementDigestScope)
    struct Timer
    {
        std::chrono::steady_clock::time_point started = std::chrono::steady_clock::now();
        ~Timer()
        {
            const std::chrono::duration<double> spent = std::chrono::steady_clock::now() - started;
            auto& cache = digestCache();
            std::lock_guard<std::mutex> lock(cache.mutex);
            if (cache.depth > 0 && cache.owner == std::this_thread::get_id()) {
                ++cache.calls;
                cache.seconds += spent.count();
            }
        }
    } timer;
    sources.clear();
    if (!geo || !geo->isAttachedToDocument()) {
        return;
    }
    // PartDesign's types by name: App can't name them. Looked up each time: they are bad until
    // PartDesign is loaded, which can be after the first record of a session (a Part shape's)
    const Base::Type bodyType = Base::Type::fromName("PartDesign::Body");
    const Base::Type featureType = Base::Type::fromName("PartDesign::Feature");
    const Base::Type primitiveType = Base::Type::fromName("PartDesign::FeaturePrimitive");
    auto isA = [](const DocumentObject* object, const Base::Type& type) {
        return !type.isBad() && object->getTypeId().isDerivedFrom(type);
    };
    // The chain: the target's out-list (11.9 F4), a Body's from its Tip
    std::vector<DocumentObject*> chain;
    const DocumentObject* top = geo;
    if (isA(geo, bodyType)) {
        auto tip = dynamic_cast<PropertyLink*>(geo->getPropertyByName("Tip"));
        top = tip ? tip->getValue() : nullptr;
        if (top) {
            chain.push_back(const_cast<DocumentObject*>(top));
        }
    }
    if (top) {
        // A link set into a cycle writes its record before the recompute reports the cycle:
        // no sources, so the record never reads rigid (decision 150)
        std::vector<DocumentObject*> out;
        try {
            out = top->getOutListRecursive();
        }
        catch (const Base::BadGraphError&) {
            return;
        }
        chain.insert(chain.end(), out.begin(), out.end());
    }
    const Document* doc = geo->getDocument();
    auto keyOf = [doc](const DocumentObject* object) {
        std::string key = std::to_string(object->getID());
        if (object->getDocument() != doc) {
            key += "@";
            key += object->getDocument()->getName();
        }
        return key;
    };
    // What the chain and the target name: up-to owners and a Split's tool (always sources,
    // 11.9 F6) and geometry (loci, 11.9 F1/F2). Every link but the attachment's names geometry
    // (decision 150: a name left out read rigid, ReviewDraftedBoxFlipped); a locus named only
    // as a mirror plane keeps no sense, the reflection is the same
    std::set<const DocumentObject*> upTo;
    std::map<const DocumentObject*, bool> named;
    std::vector<Data::ElementFingerprint::Source> vectors;
    std::vector<const DocumentObject*> namers(chain.begin(), chain.end());
    namers.push_back(geo);
    for (const DocumentObject* object : namers) {
        if (!object || !object->isAttachedToDocument()) {
            continue;
        }
        std::vector<Property*> properties;
        object->getPropertyList(properties);
        for (Property* property : properties) {
            const char* name = property->getName();
            // A vector input (a pad's custom direction, a pipe's binormal, kept in body
            // coordinates): it must turn with the part (decision 150: a second silent in the
            // closure, ReviewPadCustomDirectionFlipped, takes every input, not a list of names).
            // A vector read-only by its type or an output (a revolve's Base and Axis, made from its
            // reference axis) is made from what the closure holds. isReadOnly() reads the type
            // only, so a pad's own Direction (read-only in the editor alone) is kept, and turns
            // with the part as a direction
            if (auto value = dynamic_cast<PropertyVector*>(property); value && name) {
                if (object->isReadOnly(property)
                    || (object->getPropertyType(property) & Prop_Output) != 0) {
                    continue;
                }
                Data::ElementFingerprint::Source source;
                source.key = keyOf(object) + "." + name;
                source.locus = 'V';
                source.point = value->getValue();
                vectors.push_back(std::move(source));
                continue;
            }
            auto link = dynamic_cast<PropertyLinkBase*>(property);
            if (!link || !name || std::strcmp(name, "AttachmentSupport") == 0) {
                continue;
            }
            std::vector<DocumentObject*> linked;
            link->getLinks(linked, true);
            const std::string_view which(name);
            if (which == "UpToFace" || which == "UpToFace2" || which == "UpToShape"
                || which == "UpToShape2" || which == "Tool") {
                upTo.insert(linked.begin(), linked.end());
            }
            const bool mirror = which == "MirrorPlane";
            for (const DocumentObject* target : linked) {
                auto [at, added] = named.emplace(target, mirror);
                if (!added) {
                    at->second = at->second && mirror;
                }
            }
        }
    }
    std::set<const DocumentObject*> seen;
    std::set<const DocumentObject*> placed;  // the objects whose Placement is a source
    for (const DocumentObject* object : chain) {
        auto feature = dynamic_cast<const GeoFeature*>(object);
        if (!feature || !feature->isAttachedToDocument() || !seen.insert(object).second) {
            continue;
        }
        const std::string typeName(object->getTypeId().getName());
        const bool own = typeName.rfind("App::", 0) != 0 && !isA(object, bodyType)
            && (!isA(object, featureType) || isA(object, primitiveType));
        if (own || upTo.count(object) > 0) {
            Data::ElementFingerprint::Source source;
            source.key = keyOf(object);
            source.placement = feature->Placement.getValue();
            sources.push_back(std::move(source));
            placed.insert(object);
        }
    }
    // A primitive target's Placement is its own, not made from its base (Rv2dPrimTarget): a
    // source as in the chain
    if (isA(geo, primitiveType) && seen.insert(geo).second) {
        Data::ElementFingerprint::Source source;
        source.key = keyOf(geo);
        source.placement = geo->Placement.getValue();
        sources.push_back(std::move(source));
        placed.insert(geo);
    }
    // The origin lines and planes named as geometry: loci
    for (const auto& [object, mirror] : named) {
        auto datum = dynamic_cast<const DatumElement*>(object);
        const bool line = dynamic_cast<const Line*>(object) != nullptr;
        if (!datum || !datum->isAttachedToDocument()
            || (!line && !dynamic_cast<const Plane*>(object))) {
            continue;
        }
        Data::ElementFingerprint::Source source;
        source.key = keyOf(object);
        source.locus = line ? 'L' : (mirror ? 'M' : 'P');
        source.point = datum->getBasePoint();
        source.direction = datum->getDirection();
        source.direction.Normalize();
        sources.push_back(std::move(source));
    }
    sources.insert(sources.end(), vectors.begin(), vectors.end());
    // Nothing else changed (decision 231: input by input didn't converge, five silents): each
    // object of the chain and the target folds its other inputs into a digest. Not its Placement
    // and AttachmentOffset (the sources), its vectors (the inputs above, or made from the
    // closure), its geometry (what the record measures), its outputs and transient properties
    // (made by the recompute). A Placement is left out only where the record has it otherwise: a
    // source's, a PartDesign feature's (made from its sources), the Body's (the frame of every
    // record); an App::Link's is folded. A link folds the objects and the elements it names (its
    // saved form carries the records), the expression engine its expressions, any other property
    // its saved form
    // keepable: no property's saved form can change without a property change (a Python proxy's
    // state can)
    auto digestOf = [&](const DocumentObject* object, bool& keepable) {
        keepable = true;
        const bool source = placed.count(object) > 0;
        const bool derived = source || isA(object, featureType) || isA(object, bodyType);
        std::uint64_t digest = Data::ElementFingerprint::DigestSeed;
        auto fold = [&digest](std::string_view text) {
            Data::ElementFingerprint::foldDigest(digest, text);
            Data::ElementFingerprint::foldDigest(digest, std::string_view("\0", 1));
        };
        std::vector<Property*> properties;
        object->getPropertyList(properties);
        auto nameOf = [](const Property* property) {
            const char* name = property->getName();
            return std::string_view(name ? name : "");
        };
        std::sort(properties.begin(), properties.end(), [&nameOf](const auto* a, const auto* b) {
            return nameOf(a) < nameOf(b);
        });
        for (Property* property : properties) {
            const std::string_view name = nameOf(property);
            if (name.empty() || (derived && name == "Placement")
                || (source && name == "AttachmentOffset")
                || dynamic_cast<PropertyVector*>(property)
                || dynamic_cast<PropertyComplexGeoData*>(property)
                || (object->getPropertyType(property) & (Prop_Output | Prop_Transient)) != 0
                || property->testStatus(Property::Output)
                || property->testStatus(Property::Transient)) {
                continue;
            }
            fold(name);
            if (dynamic_cast<PropertyPythonObject*>(property)) {
                keepable = false;
            }
            if (auto engine = dynamic_cast<PropertyExpressionEngine*>(property)) {
                for (const auto& [path, expression] : engine->getExpressions()) {
                    fold(path.toString());
                    fold(expression ? expression->toString(true) : std::string());
                }
            }
            else if (auto link = dynamic_cast<PropertyLinkBase*>(property)) {
                std::vector<DocumentObject*> linked;
                std::vector<std::string> subs;
                link->getLinks(linked, true, &subs, false);
                for (const DocumentObject* target : linked) {
                    fold(target && target->isAttachedToDocument() ? keyOf(target) : std::string());
                }
                fold("|");
                for (const std::string& sub : subs) {
                    fold(sub);
                }
            }
            else {
                // Inline: a list saved to a file otherwise writes only the file's name (a
                // pattern's Spacings, a polygon's Nodes)
                Base::StringWriter writer;
                writer.setForceXML(true);
                writer.Stream().imbue(std::locale::classic());
                writer.Stream() << std::setprecision(std::numeric_limits<double>::max_digits10);
                try {
                    property->Save(writer);
                    fold(writer.getString());
                }
                catch (const Base::Exception&) {
                    fold("?");
                }
                catch (const std::exception&) {
                    fold("?");
                }
            }
        }
        return digest;
    };
    // Made once per recompute (PlacementDigestScope): kept until a property of the object changes
    auto keptDigestOf = [&](const DocumentObject* object) {
        auto& cache = digestCache();
        const DigestCache::Key key {reinterpret_cast<std::uintptr_t>(object),
                                    reinterpret_cast<std::uintptr_t>(doc),
                                    placed.count(object) > 0};
        bool keep = false;
        bool verify = false;
        std::optional<std::uint64_t> kept;
        std::uint64_t epoch = 0;
        {
            std::lock_guard<std::mutex> lock(cache.mutex);
            if (digestCacheActive(cache)) {
                auto it = cache.digests.find(key);
                if (it != cache.digests.end()) {
                    ++cache.reused;
                    if (cache.mode != DigestCache::Verify) {
                        return it->second;
                    }
                    kept = it->second;
                    verify = true;
                }
                keep = true;
                epoch = cache.epoch;
            }
        }
        bool keepable = true;
        const std::uint64_t digest = digestOf(object, keepable);
        bool differs = false;
        if (keep) {
            std::lock_guard<std::mutex> lock(cache.mutex);
            if (verify && kept && *kept != digest) {
                ++cache.differed;
                differs = true;
            }
            if (!kept) {
                ++cache.made;
            }
            if (keepable && cache.epoch == epoch && digestCacheActive(cache)) {
                cache.digests[key] = digest;
            }
        }
        if (differs) {
            FC_ERR("placement digest of " << object->getFullName() << " kept " << *kept
                                          << ", made " << digest);
        }
        return digest;
    };
    // Only beside sources: a record without them never reads rigid, and keeps its form
    std::set<const DocumentObject*> digested;
    for (const DocumentObject* object : namers) {
        if (sources.empty() || !object || !object->isAttachedToDocument()
            || !digested.insert(object).second) {
            continue;
        }
        Data::ElementFingerprint::Source source;
        source.key = keyOf(object);
        source.locus = 'D';
        source.digest = keptDigestOf(object);
        sources.push_back(std::move(source));
    }
    std::sort(sources.begin(), sources.end(), [](const auto& a, const auto& b) {
        return a.locus != b.locus ? a.locus < b.locus : a.key < b.key;
    });
    if (sources.size() > Data::ElementFingerprint::MaxSources) {
        sources.clear();
    }
}

namespace
{

// The full name of the property for the log, as PropertyLinks.cpp names it: a
// PropertyXLinkSubList's link by its list.
std::string referenceName(const PropertyLinkBase* prop)
{
    if (!prop) {
        return {};
    }
    if (!prop->getContainer() || !prop->hasName()) {
        if (auto xlink = freecad_cast<const PropertyXLink*>(prop)) {
            return referenceName(xlink->parent());
        }
    }
    return prop->getFullName();
}

// The element type of an index name: `Face3` -> `Face`, `InternalEdge2` -> `InternalEdge`.
std::string indexType(const std::string& index)
{
    std::size_t end = index.size();
    while (end > 0 && index[end - 1] >= '0' && index[end - 1] <= '9') {
        --end;
    }
    return index.substr(0, end);
}

const char* const InternalPrefix = "Internal";

// A name expanded to its plain V2 form (ops#6). The solver compares names by their structure
// (sections, prefixes, embedded names), so every name it sees is plain, and it decides as it
// does in a document without InternNames.
std::string plainName(const std::string& name)
{
    if (name.find(Data::NameTable::Marker) == std::string::npos) {
        return name;
    }
    return Data::NameTable::instance().toPlain(name);
}

// The target's named elements of one type, each with all its names, plain. A sketch's
// `Internal*` types come from its InternalShape. `forms` gets the map's form of every name that
// isn't plain there, so that the names the solver picks are written back as the map holds them.
std::vector<Data::SolveInput::Element> poolOf(GeoFeature* geo,
                                              const std::string& type,
                                              std::map<std::string, std::string>& forms)
{
    std::vector<Data::SolveInput::Element> pool;
    const PropertyComplexGeoData* prop = geo->getPropertyOfGeometry();
    std::string elementType = type;
    std::string prefix;
    if (type.rfind(InternalPrefix, 0) == 0) {
        prop = freecad_cast<PropertyComplexGeoData*>(geo->getPropertyByName("InternalShape"));
        prefix = InternalPrefix;
        elementType = type.substr(prefix.size());
    }
    const Data::ComplexGeoData* data = prop ? prop->getComplexData() : nullptr;
    if (!data) {
        return pool;
    }
    std::map<std::string, std::vector<std::string>> names;
    for (const auto& mapped : data->getElementMap()) {
        if (!mapped.index || elementType != mapped.index.getType()) {
            continue;
        }
        std::string name = mapped.name.toString();
        std::string plain = plainName(name);
        if (plain != name) {
            forms[plain] = name;  // the map's form wins over an old name's
        }
        names[prefix + mapped.index.toString()].push_back(std::move(plain));
    }
    for (auto& [index, list] : names) {
        pool.push_back({index, std::move(list)});
    }
    return pool;
}

std::string resolutionName(const std::vector<std::string>& names);
void resolutionFor(const SolverEntry& entry,
                   const std::string& index,
                   const std::string& name,
                   SolverResolution& resolution);
void brokenFor(const SolverEntry& entry, SolverResolution& resolution);

// An element of the target with its second names (Data::ElementMap::addAlias(), ops#1506), plain
struct AliasedElement
{
    std::string index;
    /// The names of sources it is the one image of, and those with a piece's section
    std::vector<std::string> whole;
    std::vector<std::string> pieces;
};

// The target's elements of one type with a second name, none for a sketch's `Internal*` types. A name
// an element holds is no other's second name.
std::vector<AliasedElement> aliasesOf(GeoFeature* geo, const std::string& type)
{
    std::vector<AliasedElement> result;
    const PropertyComplexGeoData* prop = geo->getPropertyOfGeometry();
    const Data::ComplexGeoData* data = prop ? prop->getComplexData() : nullptr;
    if (!data || type.rfind(InternalPrefix, 0) == 0) {
        return result;
    }
    for (const Data::IndexedName& element : data->getAliasedElements()) {
        if (type != element.getType()) {
            continue;
        }
        AliasedElement item;
        item.index = element.toString();
        for (const Data::MappedName& alias : data->getElementAliases(element)) {
            if (data->getIndexedName(alias)) {
                continue;
            }
            std::string plain = plainName(alias.toString());
            (isPieceAlias(plain) ? item.pieces : item.whole).push_back(std::move(plain));
        }
        if (!item.whole.empty() || !item.pieces.empty()) {
            result.push_back(std::move(item));
        }
    }
    return result;
}

// Whether \a name starts from an element without a name (`Face6;...`): it says where the element
// stood in its shape's list, not which one it is
bool isIndexOnlyName(const std::string& name)
{
    const std::string first = name.substr(0, name.find_first_of(";|"));
    const Data::IndexedName indexed(first.c_str());
    return indexed && indexed.getIndex() > 0;
}

/** The one element of \a pool with the name of the source of \a original: that name itself, as another
 * element's second name (OCCT's history went), or else \a recorded, its record's second name
 * (ElementFingerprint::source), as a name (the history is back) or a second name. None without exactly
 * one, for a name that is only an index, and for one told from its twins by an order.
 */
std::optional<std::string> faceBySource(const std::string& original,
                                        const std::string& recorded,
                                        const std::vector<Data::SolveInput::Element>& pool,
                                        const std::vector<AliasedElement>& aliases)
{
    const auto holds = [](const std::vector<std::string>& names, const std::string& name) {
        return std::find(names.begin(), names.end(), name) != names.end();
    };
    for (const std::string* source : {&original, &recorded}) {
        if (source->empty() || isIndexOnlyName(*source)
            || Data::isOrderedName(Data::ownSectionsOf(*source))) {
            continue;
        }
        std::set<std::string> found;
        if (*source != original) {
            for (const auto& element : pool) {
                if (holds(element.names, *source)) {
                    found.insert(element.index);
                }
            }
        }
        for (const AliasedElement& element : aliases) {
            if (holds(element.whole, *source)) {
                found.insert(element.index);
            }
        }
        if (found.size() == 1) {
            return *found.begin();
        }
        if (!found.empty()) {
            return std::nullopt;
        }
    }
    return std::nullopt;
}

/** Whether the flat face \a index of \a geo, \a now, lies on the plane of \a saved and shares a part of
 * it. Each of the three tests proves it: a point of the saved face is strictly inside this one, or one
 * of the two lies within the other's outline and is larger than anything that outline can hide.
 * Boxes that overlap, a centre of mass or a point within an outline prove nothing: two rings of one
 * split face have those too, and the source's name can be the whole face's.
 */
bool onSavedFace(const GeoFeature* geo,
                 const std::string& index,
                 const Data::ElementFingerprint& saved,
                 const Data::ElementFingerprint& now,
                 double diagonal,
                 const Data::GeometryTolerances& tolerances,
                 double distance)
{
    if (!Data::planeAgrees(saved, now, diagonal, tolerances, distance)
        || Data::faceExtentRelation(saved, now, diagonal, distance) == Data::ExtentRelation::Outside) {
        return false;
    }
    const double slack = distance * std::max(1.0, diagonal);
    if (saved.coversPartOf(now, slack) || now.coversPartOf(saved, slack)) {
        return true;
    }
    const auto point = saved.pointSharedWith(now);
    return point && saved.direction && elementHoldsPointAlongFunction
        && elementHoldsPointAlongFunction(geo, index.c_str(), *point, *saved.direction, slack);
}

/** The lookup by the source's name (ops#1545, `notes/second-name-back-1545.md`), after \a outcomes, the
 * solver's of \a input: a flat face's reference it broke is looked for by the name of the source face
 * its own came from (faceBySource()).
 *
 * - Only an entry \a eligible accepts. Whatever the solver resolves or guesses stands.
 * - Exactly one face may have the name, and \a fits must accept it for the entry.
 * - Not one that another reference of the same property holds or gets here.
 *
 * Returns the entries whose outcome it replaced. The names written are the faces' own; the caller
 * keeps the original in the reference's record.
 */
std::set<std::size_t> solveBySource(
    const Data::SolveInput& input,
    const std::vector<const SolverEntry*>& entries,
    std::vector<Data::SolveOutcome>& outcomes,
    const std::function<const std::vector<AliasedElement>&(const std::string&)>& aliases,
    const std::function<bool(const SolverEntry&)>& eligible,
    const std::function<bool(const SolverEntry&, const std::string&)>& fits
)
{
    const auto holds = [](const std::vector<std::string>& names, const std::string& name) {
        return std::find(names.begin(), names.end(), name) != names.end();
    };
    std::map<std::size_t, std::string> hits;  // by entry: its face
    for (std::size_t i = 0; i < outcomes.size() && i < input.entries.size(); ++i) {
        const auto& entry = input.entries[i];
        const auto pool = input.pool.find(entry.type);
        if (outcomes[i].status != Data::SolveStatus::Broken || pool == input.pool.end()
            || !eligible(*entries[i])) {
            continue;
        }
        const auto face =
            faceBySource(entry.oldName, entry.fingerprint.source, pool->second, aliases(entry.type));
        // The last-piece rule (ops#1568) has asked before: the face it turned down stays so
        if (face && *face != outcomes[i].refused && fits(*entries[i], *face)) {
            hits.emplace(i, *face);
        }
    }
    const auto takes = [&](std::size_t k, const std::string& face) {
        if (const auto hit = hits.find(k); hit != hits.end()) {
            return hit->second == face;
        }
        const auto& outcome = outcomes[k];
        if (outcome.status == Data::SolveStatus::Broken) {
            return false;
        }
        return (outcome.element.empty() ? input.entries[k].exactElement : outcome.element) == face
            || holds(outcome.elements, face);
    };
    std::set<std::size_t> taken;
    for (const auto& [i, face] : hits) {
        for (std::size_t k = 0; k < outcomes.size(); ++k) {
            if (k != i && entries[k]->prop == entries[i]->prop
                && entries[k]->obj == entries[i]->obj && entries[k]->prefix == entries[i]->prefix
                && takes(k, face)) {
                taken.insert(i);
                break;
            }
        }
    }
    std::set<std::size_t> replaced;
    for (const auto& [i, face] : hits) {
        const auto& pool = input.pool.at(input.entries[i].type);
        const auto element = std::find_if(pool.begin(), pool.end(), [&face](const auto& e) {
            return e.index == face;
        });
        // The face's own name, never the second one it was found by
        const std::string name = element == pool.end() ? std::string() : resolutionName(element->names);
        if (taken.count(i) || name.empty()) {
            continue;
        }
        Data::SolveOutcome outcome;
        outcome.status = Data::SolveStatus::Resolved;
        outcome.element = face;
        outcome.name = name;
        outcome.tier = 1;
        outcome.evidence = "by its source face's name";
        outcomes[i] = std::move(outcome);
        replaced.insert(i);
    }
    return replaced;
}

/** What every reference found by its source's name before (SolverEntry::heldBySource) gets, once
 * \a entries, its owner's, are solved: the \a resolutions the solve wrote for the original stand; without
 * one it holds the original again if that is exact, and is missing by the original's name if not. The
 * original's fingerprint comes back with either. Nothing is written for one that stays as it is,
 * nor for a piece followed onto the one face left whose original isn't found and which can't be
 * solved as what it holds yet (ops#1606).
 */
void settleHeldBySource(
    const std::vector<const SolverEntry*>& entries,
    std::map<const PropertyLinkBase*, std::vector<SolverResolution>>& resolutions
)
{
    for (const auto* entry : entries) {
        if (!entry->heldBySource) {
            continue;
        }
        auto& list = resolutions[entry->prop];
        auto it = std::find_if(list.begin(), list.end(), [entry](const SolverResolution& resolution) {
            return resolution.index == entry->index
                && resolution.status != SolverResolution::Status::None;
        });
        if (it == list.end() && entry->heldBySource->guess.kind != sourceGuessKind) {
            // Held on the one face left of a split face, split again (ops#1606), and its original isn't
            // found: it stays missing by that face's name, with its record, and has it again when it is
            // whole. The next solve asks for the original again
            continue;
        }
        if (it == list.end()) {
            SolverResolution resolution;
            if (entry->kind == SolverEntry::Kind::Exact) {
                resolutionFor(*entry, entry->oldIndex, entry->exactName, resolution);
            }
            else {
                SolverEntry original = *entry;
                original.exactName = entry->oldName;
                brokenFor(original, resolution);
            }
            list.push_back(std::move(resolution));
            it = std::prev(list.end());
        }
        const auto& held = *entry->heldBySource;
        if (it->status != SolverResolution::Status::Guessed || it->guess.kind != sourceGuessKind) {
            it->fingerprint = entry->oldFingerprint;
        }
        else if (it->sub == held.sub && it->shadow.newName == held.shadow.newName
                 && it->shadow.oldName == held.shadow.oldName && it->guess == held.guess) {
            list.erase(it);
        }
    }
}

ParameterGrp::handle solverParameters()
{
    return App::GetApplication().GetParameterGroupByPath(
        "User parameter:BaseApp/Preferences/Mod/Part/NamingSolver");
}

Data::Tier1Source tier1Source()
{
    std::string value = solverParameters()->GetASCII("Tier1Source", "union");
    if (value == "overlap") {
        return Data::Tier1Source::Overlap;
    }
    if (value == "names") {
        return Data::Tier1Source::Names;
    }
    return Data::Tier1Source::Union;
}

Data::OverlapMeasure overlapMeasure()
{
    std::string value = solverParameters()->GetASCII("Tier1Overlap", "plain");
    if (value == "depth") {
        return Data::OverlapMeasure::DepthWeighted;
    }
    if (value == "refids") {
        return Data::OverlapMeasure::ReferenceIds;
    }
    return Data::OverlapMeasure::Plain;
}

Data::Tier1Check tier1Check()
{
    std::string value = solverParameters()->GetASCII("Tier1Check", "intrinsic");
    if (value == "kind") {
        return Data::Tier1Check::Kind;
    }
    if (value == "none") {
        return Data::Tier1Check::None;
    }
    return Data::Tier1Check::Intrinsic;
}

// What tier 1 makes of a candidate that holds the old name only through a node of another type
// or a GEN section (ops#335, ops#358): `place` (geometry decides, the default) or `ancestry`
// (before ops#335)
Data::Tier1Derived tier1Derived()
{
    std::string value = solverParameters()->GetASCII("Tier1Derived", "place");
    if (value == "ancestry") {
        return Data::Tier1Derived::Ancestry;
    }
    return Data::Tier1Derived::Place;
}

// Tier 1's gap, the tolerances of tiers 2 and 3 and the continuation's distance (fork-only
// parameters for the tuning runs; a value that isn't positive and finite keeps the default).
void readTolerances(double& gap, Data::GeometryTolerances& tolerances, double& continuation)
{
    auto group = solverParameters();
    auto read = [&](const char* name, double& value) {
        double stored = group->GetFloat(name, value);
        if (std::isfinite(stored) && stored > 0.0) {
            value = stored;
        }
    };
    read("Tier1Gap", gap);
    read("Tier2Angle", tolerances.angle);
    read("Tier2Radius", tolerances.radius);
    read("Tier3Distance", tolerances.distance);
    read("Tier3GapFactor", tolerances.gapFactor);
    read("Tier3Size", tolerances.size);
    read("SamePlaceSize", tolerances.placeSize);
    read("ContinuationDistance", continuation);
    read("GuessDistance", tolerances.guessDistance);
    read("GuessGapFactor", tolerances.guessGapFactor);
    read("GuessSize", tolerances.guessSize);
}

Data::SolvePolicy solvePolicy(PropertyLinkBase::ElementPolicy policy)
{
    switch (policy) {
        case PropertyLinkBase::ElementPolicy::Expand:
            return Data::SolvePolicy::Expand;
        case PropertyLinkBase::ElementPolicy::Equivalent:
            return Data::SolvePolicy::Equivalent;
        case PropertyLinkBase::ElementPolicy::One:
        default:
            return Data::SolvePolicy::One;
    }
}

// The new sub and shadow of a reference resolved to element `index` with mapped name `name`
// (as _updateElementReference() writes an exact hit).
void resolutionFor(const SolverEntry& entry,
                   const std::string& index,
                   const std::string& name,
                   SolverResolution& resolution)
{
    resolution.status = SolverResolution::Status::Resolved;
    resolution.prop = entry.prop;
    resolution.index = entry.index;
    resolution.shadow.oldName = entry.prefix + index;
    if (!name.empty()) {
        resolution.shadow.newName =
            entry.prefix + Data::ComplexGeoData::elementMapPrefix() + name + "." + index;
    }
    if (!resolution.shadow.newName.empty() && Data::hasMappedElementName(entry.sub.c_str())) {
        resolution.sub = resolution.shadow.newName;
    }
    else {
        resolution.sub = resolution.shadow.oldName;
    }
}

// The name of an element a resolution writes: the least of its names, as index carry takes it,
// leaving out the IDX aliases P-beta gives beside an MLN name (decision 247): they are dropped at
// the producer's next naming, so a reference holding one would break then
std::string resolutionName(const std::vector<std::string>& names)
{
    if (names.empty()) {
        return {};
    }
    const bool matched = std::any_of(names.begin(), names.end(), [](const std::string& name) {
        return name.find(";MLN;") != std::string::npos;
    });
    std::string least;
    for (const auto& name : names) {
        if ((least.empty() || name < least) && !(matched && indexMadeOnly(name))) {
            least = name;
        }
    }
    return least;
}

// An exact reference that breaks (Task 2 PR 7): its missing form, as _updateElementReference()
// leaves a reference whose element is gone. The shadow keeps the name it held.
void brokenFor(const SolverEntry& entry, SolverResolution& resolution)
{
    resolution.status = SolverResolution::Status::Broken;
    resolution.prop = entry.prop;
    resolution.index = entry.index;
    resolution.shadow.newName = entry.prefix + Data::ComplexGeoData::elementMapPrefix()
        + entry.exactName + "." + entry.oldIndex;
    resolution.shadow.oldName = entry.prefix + Data::MISSING_PREFIX + entry.oldIndex;
    resolution.sub = entry.sub == resolution.shadow.newName ? resolution.shadow.newName
                                                            : resolution.shadow.oldName;
    // A provisional pick keeps its record (ops#127): the original stays known, and it can still
    // snap back
    resolution.guess = entry.guess;
}

// Whether \a entry is an attachment's support (the attachment extension's property, told by its
// name, so the link flags in PropertyLinks.h stay as they are): the one consumer whose pieces of
// a split face can break (SW19 (a)) or come back to the whole face (SW20 (3)).
bool isAttachmentSupport(const SolverEntry& entry)
{
    const char* name = entry.prop ? entry.prop->getName() : nullptr;
    return name && std::strcmp(name, "AttachmentSupport") == 0;
}

// Whether \a entry's old element was made by the reference's own target (SW19 (a), amended by
// SW20, naming-design.md): its old name's last section carries the target's tag and isn't a
// modified one (a sweep's cap, `...;SEW;...;LOW`, generated by the sweep), where a face the target
// only modified (a Pad's top through a Pocket, MOD) was made by an earlier feature.
bool madeByItsTarget(const SolverEntry& entry)
{
    // Its own sections (Data::ownSectionsOf()): the last section's tag and flags are the plain
    // form's, without the whole history the plain form writes out (ops#640)
    const std::string name =
        Data::ownSectionsOf(entry.oldName.empty() ? entry.exactName : entry.oldName);
    DocumentObject* target = entry.obj;
    if (target && !entry.prefix.empty()) {
        target = target->getSubObject(entry.prefix.c_str());
    }
    if (name.empty() || !target) {
        return false;
    }
    const Data::DecodedMappedName& decoded = Data::MappedName::getDecodedMappedName(name);
    if (decoded.empty()) {
        return false;
    }
    const Data::DecodedMappedSection& last = decoded.back();
    return last.iterationTag == std::to_string(target->getID())
        && !last.hasMapperFlag(Data::MAPPER_FLAG_MODIFIED);
}

// A re-pick of a reference that holds a record (ops#1468): the new \a record keeps the element
// the reference held, its fingerprint and its record, so that the probe can return it there once
// the edit is undone (its name gives it again where it was). Not from a missing name, nor for
// records no probe returns (a split or a continuation expanded, an index carry, a rejection).
void keepHeld(GuessRecord& record, const SolverEntry& entry, const std::string& picked)
{
    if (entry.guess.empty() || entry.guessed || record.origName.empty()) {
        return;
    }
    const std::string& kind = entry.guess.kind;
    if (kind == "expanded" || kind == "continued" || kind == "index" || kind == "rejected"
        || kind == sourceGuessKind) {
        return;
    }
    const std::string& name = entry.oldName.empty() ? entry.exactName : entry.oldName;
    // The element held: a missing entry's stored index (an element gone, so any pick differs,
    // even one under the same number); an exact entry's index as stored, the pick moving only
    // if it is another element than the one the name gives now
    const bool exact = entry.kind == SolverEntry::Kind::Exact;
    const std::string& index =
        exact && !entry.storedIndex.empty() ? entry.storedIndex : entry.oldIndex;
    if (name.empty() || Data::hasMissingElement(name.c_str()) || index.empty()
        || Data::hasMissingElement(index.c_str()) || entry.oldFingerprint.empty()
        || (exact && picked == entry.oldIndex) || name == record.origName) {
        return;
    }
    GuessRecord::Held level;
    level.name = name;
    level.index = index;
    level.fingerprint = entry.oldFingerprint;
    level.kind = kind;
    level.alternatives = entry.guess.alternatives;
    record.pushHeld(std::move(level));
}

// Whether \a entry is a piece of a provisional pick that an edit split (ops#1468): its record, an
// expansion's, keeps the element the pick held before, and that is the element the pieces expanded
// from (their `from`), so the pieces merging back give that element again.
bool heldBeforeSplit(const SolverEntry& entry)
{
    const GuessRecord& guess = entry.guess;
    return (guess.kind == "expanded" || guess.kind == "continued") && !guess.held.empty()
        && !entry.from.empty() && plainName(guess.held.front().name) == plainName(entry.from);
}

// The saved fingerprint of the element that \a entry, a piece of a split pick, was expanded from
// (its `from`), as stored (ops#1584): the newest element held before the split, or the original.
// Empty when the record is of another element or another kind, or when the target's frame moved
// since, so that the place saved can't be compared.
std::string fingerprintBeforeSplit(const SolverEntry& entry)
{
    const GuessRecord& guess = entry.guess;
    if ((guess.kind != "expanded" && guess.kind != "continued") || entry.from.empty()
        || entry.frame || entry.turned || entry.rigid) {
        return {};
    }
    if (heldBeforeSplit(entry)) {
        return guess.held.front().fingerprint;
    }
    return plainName(guess.origName) == plainName(entry.from) ? guess.origFingerprint
                                                              : std::string();
}

// The record of a provisional resolution of \a entry (ops#127): the original is the entry's, with
// its saved fingerprint (ops#133), or the record's when the reference holds one already.
GuessRecord guessRecordFor(const SolverEntry& entry, const char* kind)
{
    GuessRecord guess;
    guess.kind = kind;
    if (!entry.guess.empty()) {
        guess.origName = entry.guess.origName;
        guess.origIndex = entry.guess.origIndex;
        guess.origFingerprint = entry.guess.origFingerprint;
        guess.held = entry.guess.held;
    }
    else {
        guess.origName = entry.oldName.empty() ? entry.exactName : entry.oldName;
        guess.origIndex = entry.oldIndex;
        guess.origFingerprint = entry.oldFingerprint;
    }
    return guess;
}

// An exact reference whose element can't be measured: no geometric check runs for it.
void logUnmeasured(const SolverEntry& entry)
{
    FC_LOG(referenceName(entry.prop) << "[" << entry.index << "]: " << entry.oldIndex
                                     << " can't be measured; kept by its name unchecked");
}

// Whether \a name was made from the face's edges alone (ops#1546): a face without history, whose
// last own section is LOW without NDU. It lists the outer edges that have a name, often a single
// one, and the face across that edge can get the same name in the next edit.
bool isEdgeMadeFaceName(const std::string& name)
{
    const auto& decoded = Data::MappedName::getDecodedMappedName(Data::ownSectionsOf(name));
    return !decoded.empty() && decoded.back().hasMapperFlag(Data::MAPPER_FLAG_LOWER)
        && !decoded.back().hasMapperFlag(Data::MAPPER_FLAG_NON_DUPLICATE);
}

// Whether such a name lists several edges: two flat faces share no two edges but pieces of one line,
// so the face across an edge doesn't get it.
bool listsSeveralEdges(const std::string& name)
{
    const auto& decoded = Data::MappedName::getDecodedMappedName(Data::ownSectionsOf(name));
    return !decoded.empty() && decoded.back().linkedNames.size() > 1;
}

// Whether \a now is another surface than \a saved, or the same kind turned (a plane's normal with
// its side, an axis without sense). What either doesn't record says nothing.
bool turnedOrOtherKind(const Data::ElementFingerprint& saved,
                       const Data::ElementFingerprint& now,
                       double angleTolerance)
{
    if (saved.kind.empty() || now.kind.empty()) {
        return false;
    }
    if (saved.kind != now.kind) {
        return true;
    }
    if (!saved.direction || !now.direction || saved.direction->Length() <= 0.0
        || now.direction->Length() <= 0.0) {
        return false;
    }
    double cosine = *saved.direction * *now.direction;
    if (saved.kind != "Plane") {
        cosine = std::abs(cosine);
    }
    return std::atan2((*saved.direction % *now.direction).Length(), cosine) > angleTolerance;
}

// Whether an exact reference must be solved, from \a saved, its saved fingerprint, and \a now,
// its element's current one: it may be split (Task 2 PR 7: a line edge or an arc that it now
// lies strictly within, or a plane it now lies in, smaller), or it moved and \a occupied says
// that another element sits where it was (ops#105). An element that moved alone needs nothing.
bool exactNeedsSolving(const SolverEntry& entry,
                       const Data::ElementFingerprint& saved,
                       const Data::ElementFingerprint& now,
                       double diagonal,
                       const Data::GeometryTolerances& tolerances,
                       double distance,
                       const std::function<bool()>& occupied)
{
    if (!saved.isValid()) {
        return false;
    }
    if (!now.isValid()) {
        logUnmeasured(entry);
        return false;
    }
    // The target's frame moved since the record (ops#557): the local shape and its names can be
    // as they were while the elements traded places globally. solveOwner() judges the hit against
    // the old global place, and a part moved as one piece with another edit at both places
    // (decision 234).
    if (entry.frame || entry.turned) {
        return true;
    }
    const std::string type = indexType(entry.oldIndex);
    if (type == "Edge" && saved.type == 'E' && (saved.kind == "Line" || saved.kind == "Circle")
        && Data::hitWithinOldEdge(saved, now, diagonal, tolerances, distance)) {
        return true;
    }
    if (type == "Face" && saved.type == 'F' && saved.kind == "Plane"
        && Data::faceWithinOldPlane(saved, now, diagonal, tolerances, distance)) {
        return true;
    }
    // A twin (ops#360, PR 340 round 3) that moved may have traded names with another twin that
    // moved too: nothing at its old place, solveOwner() compares the twins' distances. A marked
    // far cap may have taken another's name from a reordered up-to shell (ops#386, PR 366 round
    // 2): solveOwner() checks that it holds its old centre. Any marked piece may have, while the
    // pieces slid onto the next face (round 3): solveOwner() checks that it overlaps its old place.
    // Read in the name's own sections (Data::ownSectionsOf()): the three tests read top-level
    // sections' flags and lists, and a marked cap's one mark through its own sections, so they
    // answer as for the plain form. Every exact reference with a record comes here at every
    // recompute; the plain form of one face of the replica's Case Lid was 4.9e8 characters (ops#640)
    const std::string plain = Data::ownSectionsOf(entry.exactName);
    // An ordered hit saved among two twins or more that holds its old place (PR 390 round 2k,
    // decision 241): a lone crossing may have taken its gone twin's role exactly there.
    // solveOwner() counts its twins
    if (saved.twinCount >= 2 && Data::isOrderedName(plain)
        && Data::atSamePlace(saved, now, diagonal, tolerances, distance)) {
        return true;
    }
    return !Data::atSamePlace(saved, now, diagonal, tolerances, distance)
        && (occupied() || Data::isOrderedName(plain) || Data::isMarkedCapName(plain)
            || Data::isMarkedPieceName(plain));
}

// Whether an exact hit is still the saved element in a naming migration (ops#103, rule 3): at
// its place, or within it (a split, as exactNeedsSolving() allows).
bool hitAgrees(const SolverEntry& entry,
               const Data::ElementFingerprint& saved,
               const Data::ElementFingerprint& now,
               double diagonal,
               const Data::GeometryTolerances& tolerances,
               double distance)
{
    const std::string type = indexType(entry.oldIndex);
    if (type == "Edge" && saved.type == 'E' && (saved.kind == "Line" || saved.kind == "Circle")
        && Data::hitWithinOldEdge(saved, now, diagonal, tolerances, distance)) {
        return true;
    }
    if (type == "Face" && saved.type == 'F' && saved.kind == "Plane"
        && Data::faceWithinOldPlane(saved, now, diagonal, tolerances, distance)) {
        return true;
    }
    return Data::atSamePlace(saved, now, diagonal, tolerances, distance);
}

// A naming migration's broken reference (ops#103): missing at its stored index, without the
// name, which now gives another element and would be followed by the next lookup. It keeps its
// fingerprint.
void migrationBrokenFor(const SolverEntry& entry, SolverResolution& resolution)
{
    resolution.status = SolverResolution::Status::Broken;
    resolution.prop = entry.prop;
    resolution.index = entry.index;
    const std::string& index = entry.storedIndex.empty() ? entry.oldIndex : entry.storedIndex;
    resolution.shadow.oldName = entry.prefix + Data::MISSING_PREFIX + index;
    resolution.sub = resolution.shadow.oldName;
}

// A naming migration's broken reference on a target that failed in this recompute, or is built
// on such a failure, which the reference's record wasn't taken under (ops#1385 (b), notes\
// keep-the-name-1385.md): the shape it was judged on is not its record's model, so the refusal
// says nothing about its name. Missing at its stored index, as migrationBrokenFor(), but the name
// stays, as a failure without a migration leaves it: once the target builds, the forward lookup
// finds it again and its fingerprint (always valid here) judges the hit.
void keptNameBrokenFor(const SolverEntry& entry, SolverResolution& resolution)
{
    resolution.status = SolverResolution::Status::Broken;
    resolution.prop = entry.prop;
    resolution.index = entry.index;
    const std::string& index = entry.storedIndex.empty() ? entry.oldIndex : entry.storedIndex;
    resolution.shadow.newName = entry.prefix + Data::ComplexGeoData::elementMapPrefix()
        + entry.exactName + "." + index;
    resolution.shadow.oldName = entry.prefix + Data::MISSING_PREFIX + index;
    resolution.sub = entry.sub == resolution.shadow.newName ? resolution.shadow.newName
                                                            : resolution.shadow.oldName;
    resolution.guess = entry.guess;
}

// Whether \a motion moves anything (ops#557, decision 218): its position beyond ε (\a distance
// times max(1, \a diagonal)) or its rotation beyond \a angle. A frame or a chain that didn't move
// leaves the record as it is.
bool movesFrame(const Base::Placement& motion, double diagonal, double angle, double distance)
{
    double q0 = 0.0;
    double q1 = 0.0;
    double q2 = 0.0;
    double q3 = 1.0;
    motion.getRotation().getValue(q0, q1, q2, q3);
    const double turn = 2.0 * std::acos(std::min(1.0, std::abs(q3)));
    return motion.getPosition().Length() > distance * std::max(1.0, diagonal) || turn > angle;
}

// Whether \a geo's shape is its old one under a new frame (ops#557): a PartDesign feature's
// Placement set in its execute before the shape is made again (positionByPrevious()), which
// Part::Feature::onChanged() passes on to the old shape with the Shape marked NoRecompute. A frame
// move judged on it would compare the old shape with the old place, and keep and refresh what the
// new shape trades.
bool shapeAwaitsFrame(const GeoFeature* geo)
{
    const PropertyComplexGeoData* prop = geo->getPropertyOfGeometry();
    return geo->placementIsDerived() && geo->isRecomputing() && prop
        && prop->testStatus(Property::NoRecompute);
}

// A reference's record as the solve reads it: mapped to where the element is now when the
// target's chain moved as one piece (decision 218, the entry's rigid motion)
Data::ElementFingerprint recordOf(const SolverEntry& entry,
                                  Data::ElementFingerprint record,
                                  double angle)
{
    if (record.isValid() && entry.rigid) {
        record = record.transformed(*entry.rigid, angle);
    }
    return record;
}

// Two results of an equivalence probe are the same as the attacher compares placements
// (Attacher.cpp: the position within Precision::Confusion(), the rotation within
// Precision::Angular()).
bool samePlacement(const Base::Placement& a, const Base::Placement& b)
{
    constexpr double confusion = 1e-7;
    constexpr double angular = 1e-12;
    return a.getPosition().IsEqual(b.getPosition(), confusion)
        && a.getRotation().isSame(b.getRotation(), angular);
}

// The tag obj's own names carry: a studio step's are its owner's ID (FreeCAD-CH ops#654 S2,
// notes/stored-tags.md 3), read by name so that App knows no PartDesign class
long namingTagOf(const DocumentObject* obj)
{
    auto owner = freecad_cast<PropertyLink*>(obj->getPropertyByName("StudioOwner"));
    if (owner && owner->getValue()) {
        return owner->getValue()->getID();
    }
    return obj->getID();
}

// The equivalence predicate of a reference whose owner has a probe: the probe runs once per
// element (with the reference's sub-object prefix), and two elements are equivalent when both
// give a result and the results are the same. A probe that throws gives no result.
std::function<bool(const std::string&, const std::string&)> equivalenceOf(const SolverEntry& entry)
{
    const auto& probe = entry.prop->getEquivalenceProbe();
    if (!probe) {
        return {};
    }
    auto results = std::make_shared<std::map<std::string, std::optional<Base::Placement>>>();
    return [probe, results, prefix = entry.prefix, index = entry.index](const std::string& a,
                                                                        const std::string& b) {
        auto resultOf = [&](const std::string& element) -> const std::optional<Base::Placement>& {
            auto it = results->find(element);
            if (it == results->end()) {
                std::optional<Base::Placement> result;
                try {
                    result = probe(index, prefix + element);
                }
                catch (...) {
                    result.reset();
                }
                it = results->emplace(element, result).first;
            }
            return it->second;
        };
        const auto& resultA = resultOf(a);
        const auto& resultB = resultOf(b);
        return resultA && resultB && samePlacement(*resultA, *resultB);
    };
}

std::string joinCandidates(const std::vector<std::string>& candidates)
{
    std::string text;
    for (const auto& candidate : candidates) {
        text += (text.empty() ? "" : ", ") + candidate;
    }
    return text;
}

// What two names must share to be twins (Data::isTwinName()), read off the text without
// decoding it: the number of sections and each section's reference IDs, iteration tag and
// element type, which the twin test compares exactly. The fields are read as MappedName's
// decoder reads them (a character after the escape is no delimiter, one escape comes off, an
// empty or `_` last item is none), so names the test calls twins always share the key.
// Decoding every name of the map for each reference made creating references about 8.5 times
// slower on a 372-edge model (PR 379 round 1).
std::string twinKey(std::string_view name)
{
    std::string key;
    std::vector<std::string> items;
    std::string item;
    int field = 0;
    int escapeLevel = 0;
    bool pending = false;
    auto finishField = [&](bool endOfSection) {
        if (!item.empty() && item != Data::EMPTY_VALUE) {
            items.push_back(item);
        }
        switch (field) {
            case Data::SECTION_REFERENCE_ID_INDEX:
                for (const auto& id : items) {
                    key += id;
                    key += *Data::SUB_SECTION_LIST_DELIMINATOR;
                }
                break;
            case Data::SECTION_ITERATION_TAG_INDEX:
                key += items.empty() ? std::string(Data::EMPTY_VALUE) : items.front();
                break;
            case Data::SECTION_ELEMENT_TYPE_INDEX:
                key += items.empty() || items.front().empty() ? *Data::EMPTY_VALUE
                                                              : items.front().front();
                break;
            default:
                break;
        }
        key += *Data::SECTION_SUB_DELIMINATOR;
        items.clear();
        item.clear();
        if (endOfSection) {
            key += *Data::NAME_SECTION_DELIMINATOR;
            field = 0;
        }
        else {
            ++field;
        }
    };
    for (char c : name) {
        if (escapeLevel == 0) {
            if (c == *Data::SECTION_SUB_DELIMINATOR || c == *Data::NAME_SECTION_DELIMINATOR) {
                finishField(c == *Data::NAME_SECTION_DELIMINATOR);
                pending = false;
                continue;
            }
            if (c == *Data::SUB_SECTION_LIST_DELIMINATOR) {
                items.push_back(item);
                item.clear();
                pending = false;
                continue;
            }
        }
        pending = true;
        if (c == *Data::SUB_SECTION_ESCAPE_CHAR) {
            if (++escapeLevel == 1) {
                continue;
            }
        }
        else {
            escapeLevel = 0;
        }
        item += c;
    }
    if (pending) {
        finishField(true);
    }
    return key;
}

// A name with its own sections in full and the names they embed left as the map holds them
// (Data::ownSectionsOf()). twinKey() reads only fields that hold no embedded name (each top-level
// section's reference IDs, iteration tag and element type), so this form has the plain form's
// key, at the cost of the name's own text instead of its whole history's. On the replica's Case
// Lid after its circular pattern, the plain forms of every edge's names, built once per
// referenced edge, took 129 s per edge of a chamfer's link assignment, and one face's name took
// gigabytes (ops#640).
std::string ownSections(const std::string& name)
{
    return Data::ownSectionsOf(name);
}

}  // namespace

bool rebuildSubList(const std::vector<SolverResolution>& resolutions,
                    std::vector<std::string>& subs,
                    std::vector<PropertyLinkBase::ShadowSub>& shadows,
                    std::vector<std::string>& fingerprints,
                    std::vector<std::string>& froms,
                    std::vector<int>& firstNew,
                    std::vector<int>& countNew,
                    std::vector<ElementRecords>* recordsIn)
{
    using Status = SolverResolution::Status;
    const std::size_t count = subs.size();
    shadows.resize(count);
    fingerprints.resize(count);
    froms.resize(count);
    std::vector<ElementRecords> noRecords;
    std::vector<ElementRecords>& records = recordsIn ? *recordsIn : noRecords;
    records.resize(count);
    std::vector<const SolverResolution*> resolutionOf(count, nullptr);
    for (const auto& resolution : resolutions) {
        if (resolution.status != Status::None && resolution.index >= 0
            && resolution.index < static_cast<int>(count)) {
            resolutionOf[resolution.index] = &resolution;
        }
    }
    // The element a reference holds (`Edge3`, or with its sub-object prefix), if it resolves.
    auto elementOf = [](const std::string& sub, const PropertyLinkBase::ShadowSub& shadow) {
        const std::string& name = shadow.oldName.empty() ? sub : shadow.oldName;
        return Data::hasMissingElement(name.c_str()) ? std::string() : name;
    };
    std::set<std::string> untouched;
    for (std::size_t i = 0; i < count; ++i) {
        if (!resolutionOf[i]) {
            untouched.insert(elementOf(subs[i], shadows[i]));
        }
    }
    untouched.erase(std::string());
    std::set<std::string> written;
    // A collapse or a piece names an element another reference may hold already: one sub.
    auto held = [&](const std::string& sub, const PropertyLinkBase::ShadowSub& shadow) {
        std::string element = elementOf(sub, shadow);
        if (element.empty()) {
            return false;
        }
        return untouched.count(element) > 0 || !written.insert(element).second;
    };

    std::vector<std::string> newSubs, newFingerprints, newFroms;
    std::vector<PropertyLinkBase::ShadowSub> newShadows;
    // The reorder's re-target record (ops#127) stays with its reference through every
    // resolution but a repair, and with each piece of an expansion
    std::vector<ElementRecords> newRecords;
    std::size_t current = 0;
    auto add = [&](const std::string& sub,
                   const PropertyLinkBase::ShadowSub& shadow,
                   const std::string& fingerprint,
                   const std::string& from,
                   const GuessRecord& record = GuessRecord()) {
        newSubs.push_back(sub);
        newShadows.push_back(shadow);
        newFingerprints.push_back(fingerprint);
        newFroms.push_back(from);
        ElementRecords entry;
        entry.guess = record;
        if (!resolutionOf[current] || !resolutionOf[current]->clearRetarget) {
            entry.retarget = records[current].retarget;
        }
        newRecords.push_back(std::move(entry));
    };
    firstNew.assign(count, 0);
    countNew.assign(count, 0);
    bool changed = false;
    for (std::size_t i = 0; i < count; ++i) {
        current = i;
        firstNew[i] = static_cast<int>(newSubs.size());
        const SolverResolution* resolution = resolutionOf[i];
        if (!resolution) {
            add(subs[i], shadows[i], fingerprints[i], froms[i], records[i].guess);
        }
        else {
            changed = true;
            switch (resolution->status) {
                case Status::Resolved:
                    if (resolution->clearFrom) {
                        if (!held(resolution->sub, resolution->shadow)) {
                            add(resolution->sub, resolution->shadow, {}, {});
                        }
                    }
                    else {
                        written.insert(elementOf(resolution->sub, resolution->shadow));
                        add(resolution->sub, resolution->shadow, {}, froms[i]);
                    }
                    break;
                case Status::Expanded:
                    for (const auto& [sub, shadow] : resolution->pieces) {
                        if (!held(sub, shadow)) {
                            add(sub, shadow, {}, resolution->from);
                        }
                    }
                    break;
                case Status::Broken:
                    // A broken reference keeps its fingerprint for the next retry, and the record
                    // the resolution carries (ops#127)
                    add(resolution->sub,
                        resolution->shadow,
                        resolution->clearFingerprint ? std::string()
                            : resolution->fingerprint ? *resolution->fingerprint
                                                      : fingerprints[i],
                        froms[i],
                        resolution->guess);
                    break;
                case Status::Guessed:
                    // A provisional pick, with its record (ops#127): one element as Resolved
                    // writes it, or the pieces as Expanded.
                    if (!resolution->pieces.empty()) {
                        for (const auto& [sub, shadow] : resolution->pieces) {
                            if (!held(sub, shadow)) {
                                add(sub, shadow, {}, resolution->from, resolution->guess);
                            }
                        }
                    }
                    else if (!held(resolution->sub, resolution->shadow) || resolution->keepSecond) {
                        // One sub: an element another reference holds isn't written again (the
                        // Opus verification of fork PR 249 round 1, finding 3). Pieces merged
                        // back (ops#1468) leave their `from`.
                        add(resolution->sub,
                            resolution->shadow,
                            {},
                            resolution->clearFrom ? std::string() : froms[i],
                            resolution->guess);
                    }
                    break;
                case Status::Removed:
                case Status::None:
                    break;
            }
        }
        countNew[i] = static_cast<int>(newSubs.size()) - firstNew[i];
    }
    subs.swap(newSubs);
    shadows.swap(newShadows);
    fingerprints.swap(newFingerprints);
    froms.swap(newFroms);
    records.swap(newRecords);
    return changed;
}

std::vector<int> remapSubIndices(const std::vector<int>& mapped,
                                 const std::vector<int>& firstNew,
                                 const std::vector<int>& countNew)
{
    std::vector<int> result;
    const int size = static_cast<int>(std::min(firstNew.size(), countNew.size()));
    for (int m : mapped) {
        if (m < 0 || m >= size) {
            continue;
        }
        for (int k = 0; k < countNew[m]; ++k) {
            result.push_back(firstNew[m] + k);
        }
    }
    return result;
}

bool fingerprintsAgree(const Data::ElementFingerprint& saved,
                       const Data::ElementFingerprint& now,
                       double diagonal)
{
    if (saved.type != now.type || saved.kind != now.kind) {
        return false;
    }
    auto relative = [](double a, double b) {
        return std::abs(a - b) <= 1e-9 * std::max({1.0, std::abs(a), std::abs(b)});
    };
    if (saved.size.has_value() != now.size.has_value()
        || (saved.size && !relative(*saved.size, *now.size))) {
        return false;
    }
    if (saved.center.has_value() != now.center.has_value()
        || (saved.center
            && Base::Distance(*saved.center, *now.center) > 1e-7 * std::max(diagonal, 1.0))) {
        return false;
    }
    if (saved.direction.has_value() != now.direction.has_value()
        || (saved.direction && Base::Distance(*saved.direction, *now.direction) > 1e-9)) {
        return false;
    }
    if (saved.radii.size() != now.radii.size()) {
        return false;
    }
    for (std::size_t i = 0; i < saved.radii.size(); ++i) {
        if (!relative(saved.radii[i], now.radii[i])) {
            return false;
        }
    }
    // A circle's centre (PR 7b), when both have one: a version-1 fingerprint has none.
    if (saved.location && now.location
        && Base::Distance(*saved.location, *now.location) > 1e-7 * std::max(diagonal, 1.0)) {
        return false;
    }
    // A plane's extent (PR 8), when both have one.
    if (saved.extentMin && saved.extentMax && now.extentMin && now.extentMax
        && (Base::Distance(*saved.extentMin, *now.extentMin) > 1e-7 * std::max(diagonal, 1.0)
            || Base::Distance(*saved.extentMax, *now.extentMax)
                > 1e-7 * std::max(diagonal, 1.0))) {
        return false;
    }
    return true;
}

namespace
{
std::vector<std::vector<std::uint64_t>>
measureEndFaces(const GeoFeature* geo, const char* element, bool keepBare);
}

bool solveElementReferences(DocumentObject* feature,
                            const std::vector<PropertyLinkBase*>& props,
                            bool reverse,
                            bool notify)
{
    auto geo = freecad_cast<GeoFeature*>(feature);
    if (!geo || !feature->isAttachedToDocument()) {
        return false;
    }
    // The solver's own writes aren't edits (ElementSolverEdits.h)
    ++solving;
    struct SolvingGuard
    {
        ~SolvingGuard()
        {
            --solving;
        }
    } solvingGuard;
    SolverSiteTimer solveTimer(SolverSite::Solve);

    // Pass 1: the exact lookup, per property.
    SolverBatch batch;
    batch.feature = feature;
    batch.reverse = reverse;
    batch.notify = notify;
    std::optional<SolverSiteTimer> pass1Timer(std::in_place, SolverSite::Pass1);
    for (auto prop : props) {
        try {
            prop->collectElementReferences(feature, batch);
        }
        catch (Base::Exception& e) {
            e.reportException();
            FC_ERR("Failed to update element reference of " << referenceName(prop));
        }
        catch (std::exception& e) {
            FC_ERR("Failed to update element reference of " << referenceName(prop) << ": "
                                                            << e.what());
        }
    }

    pass1Timer.reset();

    // Pass 2. Keep the references to feature's elements, by owner.
    std::optional<SolverSiteTimer> framesTimer(std::in_place, SolverSite::Pass2Frames);
    std::map<std::string, std::vector<const SolverEntry*>> owners;  // by full name
    std::map<const SolverEntry*, const SolverEntry*> standbys;      // by their originals' entries
    // The target's frame now and the solver's tolerances, for the entries' frames (ops#557): read
    // at the first record that has a frame
    bool frameRead = false;
    // The target's bounding box diagonal, for the frames here and the solves below: one measurement
    // of the one shape (ops#1303)
    std::optional<double> targetDiagonal;
    auto diagonalOf = [&targetDiagonal](const Data::ComplexGeoData& data) {
        if (!targetDiagonal) {
            targetDiagonal = data.getBoundBox().CalcDiagonalLength();
        }
        return *targetDiagonal;
    };
    std::optional<Base::Placement> frameNow;
    double frameDiagonal = 0.0;
    Data::GeometryTolerances frameTolerances;
    double frameDistance = Data::SolveInput().continuationDistance;
    // A record with a frame: version 8 or later (9, code siblings, keeps v8's fields: ops#1334
    // review r1, T1)
    auto framedRecord = [](const std::string& record) {
        int version = 0;
        std::size_t k = 0;
        for (; k < record.size() && k < 4 && record[k] >= '0' && record[k] <= '9'; ++k) {
            version = version * 10 + (record[k] - '0');
        }
        return k > 0 && k < record.size() && record[k] == '|'
            && version >= Data::ElementFingerprint::VersionWithFrame;
    };
    const bool targetIsBody = geo->getTypeId().isDerivedFrom(Base::Type::fromName("PartDesign::Body"));
    bool sourcesRead = false;
    std::vector<Data::ElementFingerprint::Source> sourcesNow;
    for (auto& entry : batch.entries) {
        if (!entry.owner || !entry.obj) {
            continue;
        }
        ElementNamePair elementName;
        GeoFeature* target = nullptr;
        if (!GeoFeature::resolveElement(entry.obj,
                                        entry.prefix.c_str(),
                                        elementName,
                                        true,
                                        GeoFeature::ElementNameType::Export,
                                        feature,
                                        nullptr,
                                        &target)
            || target != geo) {
            continue;
        }
        // Whether the target's frame moved since the record, for every entry (a missing one's
        // picks are judged by it too): the reference's record, a snap-back probe's original
        // (a rejected name's too, ops#1503)
        const bool ofOriginal = entry.guessed || entry.nameRejected();
        const std::string& record = ofOriginal ? entry.probeFingerprint() : entry.oldFingerprint;
        if (framedRecord(record)) {
            if (!frameRead) {
                frameRead = true;
                const PropertyComplexGeoData* prop = geo->getPropertyOfGeometry();
                if (const Data::ComplexGeoData* data = prop ? prop->getComplexData() : nullptr) {
                    frameNow = data->getPlacement();
                    frameDiagonal = diagonalOf(*data);
                    double unusedGap = 0.0;
                    readTolerances(unusedGap, frameTolerances, frameDistance);
                }
            }
            if (frameNow) {
                // The chain moved as one piece (decision 218): the record is read mapped to where
                // the element is now, and the frame's check (211) is skipped. A feature-held
                // record maps by its frames, a Body-held one (body coordinates) by the motion
                const auto& saved = ofOriginal ? entry.probeRecord() : entry.oldRecord();
                std::optional<Data::ElementFingerprint::PieceMotion> piece;
                if (saved.isValid() && !saved.sources.empty() && (saved.frame || targetIsBody)) {
                    if (!sourcesRead) {
                        sourcesRead = true;
                        placementSources(geo, sourcesNow);
                    }
                    piece = Data::ElementFingerprint::pieceMotion(
                        saved.sources,
                        sourcesNow,
                        frameDistance * std::max(1.0, frameDiagonal),
                        frameTolerances.angle
                    );
                }
                auto moves = [&](const Base::Placement& placement) {
                    return movesFrame(placement, frameDiagonal, frameTolerances.angle, frameDistance);
                };
                if (piece && moves(piece->motion)) {
                    // The rigid follow is off for the beta (decision 237, after the closure's
                    // eighth silent: a record taken early, its sources from the edited model, read
                    // "nothing else changed"): no record is read mapped by the motion. Where the
                    // frame moved, the frame rule judges it (211 with 236's guard: a twin where it
                    // was breaks). Where it stayed (an AttachmentOffset, a Body-held record),
                    // anything where the element was breaks, and nothing there leaves it to today's
                    // rules
                    const Base::Placement old = saved.frame
                        ? frameNow->inverse() * *saved.frame
                        : Base::Placement();
                    if (saved.frame && moves(old)) {
                        entry.frame = old;
                    }
                    else {
                        entry.turned = old;
                        entry.turnMotion = piece->motion;
                        entry.turnFollowed = false;
                    }
                }
                else if (saved.isValid() && saved.frame) {
                    const Base::Placement turned = frameNow->inverse() * *saved.frame;
                    if (moves(turned)) {
                        if (saved.sources.empty()) {
                            // No sources (a link cycle at the write, a Body without a Tip,
                            // 10.11.7 F5): anything where it was breaks, no keep (decision 150)
                            entry.turned = turned;
                            entry.turnMotion = turned;
                            entry.turnFollowed = false;
                        }
                        else {
                            entry.frame = turned;
                        }
                    }
                }
            }
            // The old shape under the new frame: the update after the shape is made judges the
            // move, with the record as it was (its refresh is skipped too). A rejected name (ops#1503)
            // is refused at both: the lookup has taken its mark off already
            if ((entry.frame || entry.rigid || entry.turned) && !entry.nameRejected()
                && shapeAwaitsFrame(geo)) {
                if (entry.standby) {  // its original waits with it (ops#1606)
                    auto& waiting = owners[entry.owner->getFullName()];
                    if (!waiting.empty() && waiting.back() == &entry - 1) {
                        waiting.pop_back();
                    }
                }
                entry.frame.reset();
                entry.rigid.reset();
                entry.turned.reset();
                continue;
            }
        }
        if (entry.standby) {
            standbys.emplace(&entry - 1, &entry);
            continue;
        }
        owners[entry.owner->getFullName()].push_back(&entry);
    }
    framesTimer.reset();

    std::map<const PropertyLinkBase*, std::vector<SolverResolution>> resolutions;
    std::map<const PropertyLinkBase*, std::vector<ReferenceReport::Entry>> reports;
    std::map<std::string, std::vector<Data::SolveInput::Element>> pools;  // by type
    std::map<std::string, std::string> mapForms;  // plain name -> the map's form (ops#6)
    auto pool = [&](const std::string& type) -> const std::vector<Data::SolveInput::Element>& {
        auto it = pools.find(type);
        if (it == pools.end()) {
            SolverSiteTimer poolTimer(SolverSite::Pool);
            it = pools.emplace(type, poolOf(geo, type, mapForms)).first;
        }
        return it->second;
    };
    std::map<std::string, std::vector<AliasedElement>> aliasPools;  // by type (ops#1506)
    auto aliases = [&](const std::string& type) -> const std::vector<AliasedElement>& {
        auto it = aliasPools.find(type);
        if (it == aliasPools.end()) {
            it = aliasPools.emplace(type, aliasesOf(geo, type)).first;
        }
        return it->second;
    };
    // A name the solver took from the pool, in the target map's form
    auto mapForm = [&mapForms](const std::string& name) {
        auto it = mapForms.find(name);
        return it == mapForms.end() ? name : it->second;
    };
    const std::string targetName = feature->getFullName();
    bool sourceRead = false;
    Data::Tier1Source source = Data::Tier1Source::Union;
    Data::OverlapMeasure measure = Data::OverlapMeasure::Plain;
    Data::Tier1Check check = Data::Tier1Check::Intrinsic;
    Data::Tier1Derived derived = Data::Tier1Derived::Place;
    double gap = Data::SolveInput().gap;
    Data::GeometryTolerances tolerances;
    double continuationDistance = Data::SolveInput().continuationDistance;
    // The guess rules' switches (ops#127, N2 5.1), on by default
    bool guess = true;
    bool guessNoStructure = true;
    bool guessAnySource = false;
    // The exact place (ops#394), on by default
    bool exactPlace = true;
    // T1 and G2' (ops#167), T1' (ops#173), on by default
    bool sameMaker = true;
    bool sameSource = true;
    double diagonal = 0.0;
    std::string maplessTag;
    std::map<std::string, std::vector<std::string>> nameMatches;  // by old name
    // The target's faces that share an edge, built on first use (a face split by a coplanar
    // one): each edge's faces.
    using Adjacency = std::map<std::string, std::set<std::string>>;
    auto adjacency = std::make_shared<std::optional<Adjacency>>();
    auto neighboursOf = [geo, adjacency](const std::string& face) {
        if (!*adjacency) {
            Adjacency map;
            const PropertyComplexGeoData* prop = geo->getPropertyOfGeometry();
            const Data::ComplexGeoData* data = prop ? prop->getComplexData() : nullptr;
            const unsigned long count = data ? data->countSubElements("Edge") : 0;
            for (unsigned long e = 1; e <= count; ++e) {
                std::vector<std::string> faces;
                for (const auto& higher :
                     geo->getHigherElements(("Edge" + std::to_string(e)).c_str(), true)) {
                    if (std::strcmp(higher.getType(), "Face") == 0) {
                        faces.push_back(higher.toString());
                    }
                }
                for (const auto& a : faces) {
                    for (const auto& b : faces) {
                        if (a != b) {
                            map[a].insert(b);
                        }
                    }
                }
            }
            *adjacency = std::move(map);
        }
        auto it = (*adjacency)->find(face);
        return it == (*adjacency)->end()
            ? std::vector<std::string>()
            : std::vector<std::string>(it->second.begin(), it->second.end());
    };

    // The edges that bound a face, each with its plain names (ops#1568), found for all faces on
    // first use
    using FaceEdges = std::map<std::string, std::vector<std::vector<std::string>>>;
    auto faceEdges = std::make_shared<std::optional<FaceEdges>>();
    auto boundingEdgesOf = [geo, faceEdges, &pool](const std::string& face) {
        if (!*faceEdges) {
            FaceEdges map;
            for (const auto& edge : pool("Edge")) {
                for (const auto& higher : geo->getHigherElements(edge.index.c_str(), true)) {
                    if (std::strcmp(higher.getType(), "Face") == 0) {
                        map[higher.toString()].push_back(edge.names);
                    }
                }
            }
            *faceEdges = std::move(map);
        }
        auto it = (*faceEdges)->find(face);
        return it == (*faceEdges)->end() ? std::vector<std::vector<std::string>>() : it->second;
    };

    // The target's elements' current fingerprints, measured once per batch: the shape is the
    // same for every owner (ops#105).
    auto measured = std::make_shared<std::map<std::string, Data::ElementFingerprint>>();
    // And the write-back's records' (batchElementFingerprint())
    BatchFingerprintsScope batchFingerprints(geo, measured.get());
    auto fingerprintOf = [geo, measured](const std::string& index) {
        auto it = measured->find(index);
        if (it == measured->end()) {
            SolverSiteTimer measureTimer(SolverSite::Measure);
            Data::ElementFingerprint fingerprint;
            if (!geo->getElementFingerprint(index.c_str(), fingerprint)) {
                fingerprint = Data::ElementFingerprint();
            }
            it = measured->emplace(index, std::move(fingerprint)).first;
        }
        return it->second;
    };
    // Their cheap descriptions (App::ElementHintsFunction), a type at a time, once per batch.
    auto hints = std::make_shared<std::map<std::string, std::vector<ElementHint>>>();
    std::function<bool(const std::string&, Data::ElementFingerprint&, std::optional<Base::Vector3d>&)>
        hintOf;
    if (elementHintsFunction) {
        hintOf = [geo, hints](const std::string& index,
                              Data::ElementFingerprint& intrinsic,
                              std::optional<Base::Vector3d>& anchor) {
            const std::string type = indexType(index);
            auto it = hints->find(type);
            if (it == hints->end()) {
                std::vector<ElementHint> list;
                if (!elementHintsFunction(geo, type.c_str(), list)) {
                    list.clear();
                }
                it = hints->emplace(type, std::move(list)).first;
            }
            const std::size_t k = std::strtoul(index.c_str() + type.size(), nullptr, 10);
            if (k < 1 || k > it->second.size() || !it->second[k - 1].valid) {
                return false;
            }
            const ElementHint& hint = it->second[k - 1];
            intrinsic = hint.intrinsic;
            anchor.reset();
            if (hint.hasAnchor) {
                anchor = hint.anchor;
            }
            return true;
        };
    }

    // The elements of `except`'s type, other than it, at the place \a saved records (ops#105), up
    // to the first if \a first: the hints rule most out unmeasured. None if they can't be
    // scanned (no shape, a sketch's internal elements).
    auto elementsAt = [&](const Data::ElementFingerprint& saved,
                          const std::string& except,
                          bool first) -> std::optional<std::vector<std::string>> {
        const std::string type = indexType(except);
        const PropertyComplexGeoData* prop = geo->getPropertyOfGeometry();
        const Data::ComplexGeoData* data = prop ? prop->getComplexData() : nullptr;
        if (!data || type.rfind(InternalPrefix, 0) == 0) {
            return std::nullopt;
        }
        std::vector<std::string> places;
        const unsigned long count = data->countSubElements(type.c_str());
        for (unsigned long k = 1; k <= count; ++k) {
            const std::string index = type + std::to_string(k);
            if (index == except) {
                continue;
            }
            Data::ElementFingerprint intrinsic;
            std::optional<Base::Vector3d> anchor;
            if (hintOf && hintOf(index, intrinsic, anchor)
                && !Data::mayBeAtPlace(saved,
                                       intrinsic,
                                       anchor,
                                       diagonal,
                                       tolerances,
                                       continuationDistance)) {
                continue;
            }
            if (Data::atSamePlace(saved,
                                  fingerprintOf(index),
                                  diagonal,
                                  tolerances,
                                  continuationDistance)) {
                places.push_back(index);
                if (first) {
                    break;
                }
            }
        }
        return places;
    };
    // An element's mapped name for a resolution (the least, as index carry takes it)
    auto nameAt = [&](const std::string& index) {
        std::string name;
        for (const auto& element : pool(indexType(index))) {
            if (element.index == index && !element.names.empty()) {
                name = resolutionName(element.names);
            }
        }
        return mapForm(name);
    };
    // A Missing reference's index carry, and the elements at its saved place when the carry
    // fails (ops#475)
    struct MissingPlace
    {
        Data::ElementFingerprint saved;
        Data::ElementFingerprint now;
        bool exists = false;
        bool carried = false;
        std::optional<std::vector<std::string>> places;
        bool indexAtPlace = false;
        // Of several coincident twins at the place, the one that kept the old rank
        // (Data::rankAmongTwins(), ops#1334 fix 3h), else empty
        std::string ranked;
        // The one element at the place, or the ranked one among coincident twins, the index's
        // own not there too
        std::string one() const
        {
            if (!places || indexAtPlace) {
                return {};
            }
            return places->size() == 1 ? places->front() : ranked;
        }
    };
    auto missingPlace = [&](const SolverEntry& entry) {
        MissingPlace place;
        const std::string& index = entry.oldIndex;
        place.exists = geo->getElementFingerprint(index.c_str(), place.now);
        place.saved = recordOf(entry, entry.oldRecord(), tolerances.angle);
        if (place.saved.isValid() && entry.frame) {
            place.saved = place.saved.transformed(*entry.frame, tolerances.angle);  // ops#557
        }
        place.carried = place.exists && place.saved.isValid()
            && fingerprintsAgree(place.saved, place.now, diagonal);
        if (!place.carried && place.saved.isValid()) {
            place.places = elementsAt(place.saved, index, false);
            place.indexAtPlace = place.exists
                && Data::atSamePlace(place.saved, place.now, diagonal, tolerances, continuationDistance);
            if (place.places && place.places->size() > 1 && !place.indexAtPlace) {
                // Coincident twins renamed together (a line in two shells): the member that kept
                // the old rank, as the solver takes it outside a migration (fix 3b)
                const auto& elements = pool(indexType(index));
                std::vector<const std::vector<std::string>*> placeNames;
                std::vector<Data::ElementFingerprint> fingerprints;
                std::vector<const std::vector<std::string>*> otherNames;
                for (const auto& at : *place.places) {
                    for (const auto& element : elements) {
                        if (element.index == at) {
                            placeNames.push_back(&element.names);
                            fingerprints.push_back(fingerprintOf(at));
                        }
                    }
                }
                for (const auto& element : elements) {
                    if (std::find(place.places->begin(), place.places->end(), element.index)
                        == place.places->end()) {
                        otherNames.push_back(&element.names);
                    }
                }
                std::vector<const Data::ElementFingerprint*> placeFingerprints;
                for (const auto& fingerprint : fingerprints) {
                    placeFingerprints.push_back(&fingerprint);
                }
                if (placeNames.size() == place.places->size()) {
                    const int at = Data::rankAmongTwins(plainName(entry.oldName),
                                                        place.saved,
                                                        placeNames,
                                                        placeFingerprints,
                                                        otherNames,
                                                        continuationDistance * std::max(1.0, diagonal),
                                                        tolerances.angle);
                    if (at >= 0) {
                        place.ranked = (*place.places)[at];
                    }
                }
            }
        }
        return place;
    };
    // OCCT's storage order moves no element and keeps their count: where a migration only
    // reorders, every Missing reference to the feature keeps an index that exists and, with a
    // saved fingerprint, keeps its element there or finds its one element at its place, and every
    // exact reference has an element at its saved place. When one doesn't, the migration
    // recompute had an edit, which may have moved another element onto a saved place (the attack
    // set's slides, review pr475b-s-r1's remove-slides): then no Missing reference is kept by its
    // place (ops#475). An edit the references don't show is caught by editedSinceOpen() below.
    // Read once, after the tolerances.
    std::optional<bool> placesHold;
    // editedSinceOpen(feature), read once
    std::optional<bool> edited;
    auto featureEdited = [&]() {
        if (!edited) {
            edited = editedSinceOpen(feature);
        }
        return *edited;
    };
    // R1 (ops#1374): the old name's maker, by its tag either sign, in the target's document; the
    // hook answers only for a fillet with a map valid for its shape now
    const std::function<const Data::MakerReplacements*(const std::string&)> replacementsOf =
        [doc = geo->getDocument()](const std::string& makerTag) -> const Data::MakerReplacements* {
        const char* digits = makerTag.c_str() + (makerTag.rfind('-', 0) == 0 ? 1 : 0);
        if (!makerReplacementsFunction || !doc || *digits == 0 || std::strlen(digits) > 15
            || std::strspn(digits, "0123456789") != std::strlen(digits)) {
            return nullptr;
        }
        const auto* maker = doc->getObjectByID(std::atol(digits));
        return maker ? makerReplacementsFunction(maker) : nullptr;
    };
    // P2b (ops#1385, `notes\mitre-veto-1385.md`): an empty place its maker's mitre accounts for
    // (Data::mitreLost()) is that fillet's own change, recorded in its map, not an edit that may
    // have moved another element onto a saved place. \a held is the entry's old name.
    struct MitreTie
    {
        const Data::MakerReplacements* map = nullptr;
        std::size_t corner = 0;
        bool blend = false;
        std::string why;
    };
    auto mitreTie = [&](const SolverEntry& entry, const std::string& held) -> std::optional<MitreTie> {
        // Plain, as the solver compares names (and the map holds them)
        const std::string oldName = plainName(held);
        MitreTie tie;
        tie.map = replacementsOf(Data::NameAncestry::makerTag(oldName));
        if (!tie.map
            || !Data::mitreLost(recordOf(entry, entry.oldRecord(), tolerances.angle),
                                oldName,
                                *tie.map,
                                &tie.why,
                                &tie.corner,
                                &tie.blend)) {
            return std::nullopt;
        }
        return tie;
    };
    // Whether \a entry has nothing at its place (or no element at its index), and if so the
    // name a mitre may account for it by: an empty place scanned as empty (an element there that
    // isn't the one, or twins, are rule 2's and always vote)
    struct Vote
    {
        bool edit = false;
        const std::string* mitreName = nullptr;
    };
    auto voteOf = [&](const SolverEntry& entry) {
        Vote vote;
        if (entry.guessed) {
            return vote;
        }
        if (entry.kind == SolverEntry::Kind::Exact) {
            // Nothing where it was, neither its element nor another (a reorder empties no place;
            // a name that moved to another element is rule 3's, not an edit)
            const auto& saved = entry.oldRecord();
            Data::ElementFingerprint now;
            if (!saved.isValid() || !geo->getElementFingerprint(entry.oldIndex.c_str(), now)
                || Data::atSamePlace(saved, now, diagonal, tolerances, continuationDistance)) {
                return vote;
            }
            auto others = elementsAt(saved, entry.oldIndex, true);
            vote.edit = others && others->empty();
            vote.mitreName = vote.edit ? &entry.exactName : nullptr;
            return vote;
        }
        MissingPlace place = missingPlace(entry);
        vote.edit = !place.exists || (place.saved.isValid() && !place.carried && place.one().empty());
        // (the index's own element at the place, not the one, is no empty place: it votes;
        // review r1 T1)
        if (vote.edit && place.saved.isValid() && !place.carried && !place.indexAtPlace
            && place.places && place.places->empty()) {
            vote.mitreName = &entry.oldName;
        }
        return vote;
    };
    auto missingPlacesHold = [&]() {
        if (!placesHold) {
            placesHold = true;
            // The corners whose blend an entry's loss shows (L2a, L2b), and the rounds' losses
            // (L2c), which count only at such a corner: a round alone may have moved in a file
            // saved already mitred (skeptic, ops#1385)
            std::set<std::pair<const Data::MakerReplacements*, std::size_t>> blended;
            std::vector<std::pair<const SolverEntry*, MitreTie>> rounds;
            auto accounted = [&](const SolverEntry& entry, const MitreTie& tie) {
                FC_LOG(referenceName(entry.prop) << "[" << entry.index << "]: nothing at its place: "
                                                 << tie.why << ", so no edit (ops#1385)");
            };
            for (const auto& owner : owners) {
                for (const auto* entry : owner.second) {
                    const Vote vote = voteOf(*entry);
                    if (!vote.edit) {
                        continue;
                    }
                    const auto tie = vote.mitreName ? mitreTie(*entry, *vote.mitreName)
                                                    : std::optional<MitreTie>();
                    if (!tie) {
                        placesHold = false;
                        return false;
                    }
                    if (tie->blend) {
                        blended.emplace(tie->map, tie->corner);
                        accounted(*entry, *tie);
                    }
                    else {
                        rounds.emplace_back(entry, *tie);
                    }
                }
            }
            for (const auto& [entry, tie] : rounds) {
                if (!blended.count({tie.map, tie.corner})) {
                    FC_LOG(referenceName(entry->prop)
                           << "[" << entry->index << "]: nothing at its place: " << tie.why
                           << ", but no reference shows that corner's blend: an edit (ops#1385)");
                    placesHold = false;
                    return false;
                }
                accounted(*entry, tie);
            }
            // G-c (ops#1385, `notes\mitre-witness-1385.md`): the ties alone never clear a vote (the
            // ruling on review r3: a voter-free witness first). Only the target fillet's own map,
            // and only if its no-mitre rebuild equals the result the file holds: nothing the
            // place picks read moved between save and open.
            if (!blended.empty() || !rounds.empty()) {
                const auto* own = makerReplacementsFunction ? makerReplacementsFunction(geo) : nullptr;
                bool ownOnly = own != nullptr;
                for (const auto& corner : blended) {
                    ownOnly = ownOnly && corner.first == own;
                }
                for (const auto& round : rounds) {
                    ownOnly = ownOnly && round.second.map == own;
                }
                std::string why;
                if (!ownOnly) {
                    FC_LOG("mitre losses of another maker than the target: the veto stands (ops#1385)");
                    placesHold = false;
                    return false;
                }
                if (!makerWitnessFunction || !makerWitnessFunction(geo, diagonal, tolerances, continuationDistance, &why)) {
                    FC_LOG("no fillet witness (" << why << "): the veto stands (ops#1385)");
                    placesHold = false;
                    return false;
                }
                FC_LOG("fillet witness: " << why << " (ops#1385)");
            }
        }
        return *placesHold;
    };

    // Rule PT (ops#549): the features this target's shape is built on that can pass their base
    // through, read once. A failure among them puts an entry under the veto (PT1: kept only
    // at the saved place or covering it) unless its record was taken while every one of them
    // was already passing its base through (ops#814: the record is of the model as it is, and
    // an edit made below a red feature is judged as any other); a suppression only an entry
    // whose record was taken with another set suppressed (PS, a switch: PT1s, within it too).
    // A record taken in the current world is judged by the ordinary rules.
    enum class PassThrough
    {
        None,
        Failure,
        Switch
    };
    std::optional<std::vector<RecomputeContinuation::ChainFeature>> chain;
    std::vector<std::pair<long, bool>> chainWorld;
    std::vector<long> chainFailures;
    const DocumentObject* chainFailure = nullptr;
    auto readChain = [&]() -> const std::vector<RecomputeContinuation::ChainFeature>& {
        if (!chain) {
            chain.emplace();
            if (auto rule = recomputeContinuation()) {
                rule->shapeInputChain(feature, *chain);
            }
            for (const auto& link : *chain) {
                if (link.failed) {
                    chainFailures.push_back(link.object->getID());
                    if (!chainFailure) {
                        chainFailure = link.object;
                    }
                }
                chainWorld.emplace_back(link.object->getID(), link.suppressed);
            }
        }
        return *chain;
    };
    // Per entry, read once: the record's marks can list thousands of objects
    std::map<const SolverEntry*, PassThrough> passThroughs;
    auto passThroughOf = [&](const SolverEntry& entry) {
        if (readChain().empty()) {
            return PassThrough::None;
        }
        auto [it, added] = passThroughs.emplace(&entry, PassThrough::None);
        if (added) {
            const auto& saved = entry.oldRecord();
            if (chainFailure && !takenUnderFailures(saved.marks, chainFailures)) {
                it->second = PassThrough::Failure;
            }
            else if (Data::passThroughWorldSwitched(saved.marks, chainWorld)) {
                it->second = PassThrough::Switch;
            }
        }
        return it->second;
    };
    // PT1 or PT1s for the pick `index` of `entry`, under `rule`. Any pick at the saved place.
    // Covering or within the saved element only for the saved name's own element (tier 0: the
    // same element as the feature changed it; review saa46-r1, 4); covering it, it holds the
    // saved inside point (r2); within it, no other element of its type lies on the saved surface
    // or curve inside the saved extent (a split or an island is no proof).
    auto passThroughKeeps = [&](const SolverEntry& entry, PassThrough rule, const std::string& index) {
        const auto& saved = entry.oldRecord();
        const auto& now = fingerprintOf(index);
        if (!saved.isValid() || !now.isValid()) {
            return false;
        }
        if (Data::atSamePlace(saved, now, diagonal, tolerances, continuationDistance)) {
            return true;
        }
        if (entry.kind != SolverEntry::Kind::Exact || index != entry.oldIndex) {
            return false;
        }
        const double eps = continuationDistance * std::max(1.0, diagonal);
        if (Data::passThroughKeeps(saved, now, diagonal, tolerances, continuationDistance, false)) {
            const auto point = saved.inside ? saved.inside : saved.center;
            return point && elementHoldsPointFunction
                && elementHoldsPointFunction(geo, index.c_str(), *point, eps);
        }
        if (rule != PassThrough::Switch
            || !Data::passThroughKeeps(saved, now, diagonal, tolerances, continuationDistance, true)) {
            return false;
        }
        const PropertyComplexGeoData* prop = geo->getPropertyOfGeometry();
        const Data::ComplexGeoData* data = prop ? prop->getComplexData() : nullptr;
        if (!data) {
            return false;
        }
        const std::string type = indexType(index);
        const unsigned long count = data->countSubElements(type.c_str());
        for (unsigned long k = 1; k <= count; ++k) {
            const std::string other = type + std::to_string(k);
            if (other != index
                && Data::passThroughKeeps(saved,
                                          fingerprintOf(other),
                                          diagonal,
                                          tolerances,
                                          continuationDistance,
                                          true)) {
                return false;
            }
        }
        return true;
    };
    // The veto's evidence: the nearest feature that failed, or whose suppression changed since
    // the record
    auto passThroughEvidence = [&](const SolverEntry& entry, PassThrough rule) {
        if (rule == PassThrough::Failure) {
            // The nearest failure the record wasn't taken under
            const auto& saved = entry.oldRecord();
            const DocumentObject* failure = chainFailure;
            for (const auto& link : readChain()) {
                if (link.failed && !takenUnderFailures(saved.marks, {link.object->getID()})) {
                    failure = link.object;
                    break;
                }
            }
            return "'" + std::string(failure->Label.getValue())
                + "' failed and passes its base through: kept only where it was";
        }
        const auto& saved = entry.oldRecord();
        for (const auto& link : readChain()) {
            if (Data::passThroughWorldSwitched(saved.marks, {{link.object->getID(), link.suppressed}})) {
                return "'" + std::string(link.object->Label.getValue()) + "' was "
                    + (link.suppressed ? "suppressed" : "unsuppressed")
                    + " since the reference was taken: kept only where it was";
            }
        }
        return std::string("a suppression changed since the reference was taken: kept only where "
                           "it was");
    };

    for (auto& [ownerName, entries] : owners) {
        std::stable_sort(entries.begin(), entries.end(), [](const auto* a, const auto* b) {
            auto na = referenceName(a->prop);
            auto nb = referenceName(b->prop);
            return na != nb ? na < nb : a->index < b->index;
        });
        bool anyMissing = std::any_of(entries.begin(), entries.end(), [](const auto* e) {
            return e->kind == SolverEntry::Kind::Missing;
        });
        // A guessed reference whose original's name gives another element again has a probe,
        // which may snap it back (ops#127, ops#133).
        bool anyGuessed = std::any_of(entries.begin(), entries.end(), [](const auto* e) {
            return e->guessed;
        });
        // An owner with only exact references is solved only if one of them has a saved
        // fingerprint that its element no longer agrees with: moved, or maybe split. A reverse
        // update checks every one with a fingerprint (ops#103), and every one whose name now
        // gives another element than its stored index (ops#116).
        auto exactMayNeedSolving = [&entries, reverse]() {
            return std::any_of(entries.begin(), entries.end(), [reverse](const auto* e) {
                return e->kind == SolverEntry::Kind::Exact && !e->guessed
                    && (!e->oldFingerprint.empty()
                        || (reverse && !e->storedIndex.empty() && e->storedIndex != e->oldIndex));
            });
        };
        // On a pass-through the original isn't asked for: its record is older than that of what the
        // reference holds, and would keep the owner's other references from a guess (ops#1606)
        for (auto& entry : entries) {
            const auto standby = standbys.find(entry);
            if (standby != standbys.end() && passThroughOf(*entry) != PassThrough::None) {
                entry = standby->second;
            }
        }
        // Under rule PT an entry the batch would skip is checked too: a hit held by its name alone
        // (no fingerprint, moved alone, unmeasurable) is what the veto is for (ops#549)
        const bool ownerPassThrough = std::any_of(entries.begin(), entries.end(), [&](const auto* e) {
            return passThroughOf(*e) != PassThrough::None;
        });
        // ops#1503: a reference whose rejected element held the original's own name: the lookup
        // gave it that name's element again, which only counts where the original was
        const auto nameRejected = [](const SolverEntry* e) {
            return e->nameRejected();
        };
        const bool anyNameRejected = std::any_of(entries.begin(), entries.end(), nameRejected);
        if (!anyMissing && !anyGuessed && !anyNameRejected && !exactMayNeedSolving()
            && !ownerPassThrough) {
            continue;
        }

        auto report = [&](const SolverEntry& entry, ReferenceReport::Entry item) {
            item.index = entry.index;
            item.oldName = entry.oldName.empty() ? entry.exactName : entry.oldName;
            item.oldIndex = entry.oldIndex;
            item.target = targetName;
            reports[entry.prop].push_back(std::move(item));
        };

        if (!sourceRead) {
            source = tier1Source();
            measure = overlapMeasure();
            check = tier1Check();
            derived = tier1Derived();
            readTolerances(gap, tolerances, continuationDistance);
            guess = solverParameters()->GetBool("Guess", true);
            guessNoStructure = solverParameters()->GetBool("GuessNoStructure", true);
            // G2 without the same-source test (N3 5.2), for comparison runs
            guessAnySource = solverParameters()->GetBool("GuessAnySource", false);
            // The one element at the saved place, whatever lies within tier 3's gap (ops#394)
            exactPlace = solverParameters()->GetBool("ExactPlace", true);
            // Tier 1 and G2 only from the old element's maker (ops#167), off for comparison runs
            sameMaker = solverParameters()->GetBool("Tier1SameMaker", true);
            // Tier 1 only from elements that kept the old element's sources (ops#173), off for
            // comparison runs
            sameSource = solverParameters()->GetBool("Tier1SameSource", true);
            if (auto prop = geo->getPropertyOfGeometry()) {
                if (auto data = prop->getComplexData()) {
                    diagonal = diagonalOf(*data);
                    if (data->Tag != 0 && data->getElementMapSize() == 0) {
                        maplessTag = std::to_string(data->Tag);
                    }
                }
            }
            sourceRead = true;
        }
        // Per guessed reference, the element its original's name gives, whether or not it snaps
        // back (ops#138)
        std::map<std::pair<const PropertyLinkBase*, int>, std::string> originalNow;
        auto isOriginalNow = [&originalNow](const SolverEntry& entry, const std::string& element) {
            auto it = originalNow.find({entry.prop, entry.index});
            return it != originalNow.end() && it->second == element;
        };
        if (anyNameRejected) {
            for (const auto* entry : entries) {
                if (!nameRejected(entry)) {
                    continue;
                }
                bool back = false;
                if (!reverse && !entry->turned && !entry->frame) {  // judged as a probe is, below
                    const auto original = recordOf(*entry, entry->probeRecord(), tolerances.angle);
                    const auto now = fingerprintOf(entry->oldIndex);
                    back = original.isValid() && now.isValid()
                        && fingerprintsAgree(original, now, diagonal);
                }
                SolverResolution resolution;
                if (back) {
                    // The original as it was saved: held plainly again, the rejection done with
                    resolutionFor(*entry, entry->oldIndex, entry->exactName, resolution);
                }
                else {
                    // Missing as markReferenceBroken() left it, the rejection kept whole
                    brokenFor(*entry, resolution);
                    if (!entry->guess.origIndex.empty()) {
                        resolution.shadow.newName = entry->prefix
                            + Data::ComplexGeoData::elementMapPrefix() + entry->guess.origName + "."
                            + entry->guess.origIndex;
                        resolution.shadow.oldName =
                            entry->prefix + Data::MISSING_PREFIX + entry->guess.origIndex;
                    }
                    resolution.sub = Data::hasMappedElementName(entry->sub.c_str())
                        ? resolution.shadow.newName
                        : resolution.shadow.oldName;
                    resolution.clearFingerprint = true;
                    ReferenceReport::Entry item;
                    item.status = ReferenceReport::Status::Broken;
                    item.evidence = "the original's name gives the rejected element";
                    report(*entry, std::move(item));
                }
                resolutions[entry->prop].push_back(resolution);
                FC_LOG(referenceName(entry->prop)
                       << "[" << entry->index << "]: the original's name gives " << entry->oldIndex
                       << (back ? ", the original as saved: its rejection dropped"
                                : ", rejected: still missing"));
            }
            entries.erase(std::remove_if(entries.begin(), entries.end(), nameRejected),
                          entries.end());
            if (!anyMissing && !anyGuessed && !exactMayNeedSolving() && !ownerPassThrough) {
                continue;
            }
        }
        // Whether the reference's record is one solveOwner()'s last-piece rule may have made
        auto onLastPiece = [](const SolverEntry& entry) {
            return (entry.guess.kind == "equivalent" || entry.guess.kind == "rejoin")
                && !entry.guess.origName.empty() && indexType(entry.oldIndex) == "Face";
        };
        // Whether the entry is the original of a piece held on the one face left of its split face, which
        // was split again (ops#1606)
        auto wasFollowed = [](const SolverEntry& entry) {
            return entry.heldBySource && entry.heldBySource->guess.kind != sourceGuessKind;
        };
        // Whether \a face is surely the original of \a entry, a piece held without a warning on the one
        // face left until that was split again: it shares a part of the place the piece had and is no less
        // than half of it (the piece can be cut in two itself),
        // and the piece's edges are not one cutting profile's alone, which a profile turned over has on
        // its other side
        auto provenPiece = [&](const SolverEntry& entry, const std::string& face) {
            const auto& held = *entry.heldBySource;
            if (held.guess.kind != "equivalent" || entry.frame || entry.turned) {
                return false;
            }
            const auto marks = Data::lastPieceMarks(plainName(held.guess.origName),
                                                    plainName(bareMappedName(held.shadow.newName)),
                                                    {});
            if (!marks || marks->marks == 0 || marks->onlyTool()) {
                return false;
            }
            const auto original = recordOf(entry, entry.oldRecord(), tolerances.angle);
            const auto now = fingerprintOf(face);
            return original.isValid() && now.isValid() && original.size && now.size
                && *now.size > 0.5 * *original.size
                && onSavedFace(geo, face, original, now, diagonal, tolerances, continuationDistance);
        };
        if (anyGuessed) {
            // The probes (ops#133): the original's name gives an element again. The reference
            // snaps back to it only if it is the original as saved, its fingerprint agreeing
            // with the record's. A piece of the original that kept the name (the pick is
            // another piece), the original moved or changed, or an unmeasurable one: the pick
            // and its record stand, and the reference is solved as the element it holds. A
            // record saved before ops#133 has no original fingerprint: a piece's never snaps
            // back by name, the others do as they did. A reverse update leaves it for the next.
            std::set<std::pair<const PropertyLinkBase*, int>> snapped;
            // Per reference, the probe it snaps back to: the original's, else the newest element
            // held before a later re-pick that is back (ops#1468)
            std::map<std::pair<const PropertyLinkBase*, int>, const SolverEntry*> backTo;
            auto better = [](const SolverEntry* a, const SolverEntry* b) {
                // the original's (-1) first, then the newest level
                return a->heldLevel < b->heldLevel;
            };
            // The original is a piece of a split face, held on the one face left of it since, and
            // its name is back (ops#1568): it lists the piece's own edges, one of them the split
            // face's maker's or edges of two makers, so it is that piece at any size. The same for
            // a half of a cut edge, held on the whole edge since (cutPieceRejoin(), ops#1576): its
            // name lists the edge's own corner, or faces of two makers at its ends. A piece known
            // by one cutting profile's walls alone is not: a profile turned over has them on its
            // other side. A flat piece whose name lists no edge (a Part boolean's, an import's) is
            // its original where the whole face is gone and it alone shares a part of the place the
            // piece had: such a name tells the pieces by an order, so it could be another's by now.
            // That the piece shares it must be proven, that another face doesn't as well
            auto aloneOnSavedFace = [&](const std::string& index,
                                        const Data::ElementFingerprint& original) {
                const auto piece = fingerprintOf(index);
                if (!piece.isValid()
                    || !onSavedFace(geo, index, original, piece, diagonal, tolerances, continuationDistance)) {
                    return false;
                }
                auto mayShare = [&](const std::string& face) {
                    const auto now = fingerprintOf(face);
                    return !now.isValid()
                        || (Data::planeAgrees(original, now, diagonal, tolerances, continuationDistance)
                            && Data::faceExtentRelation(original, now, diagonal, continuationDistance)
                                != Data::ExtentRelation::Outside);
                };
                const auto* shape = geo->getPropertyOfGeometry();
                const auto* data = shape ? shape->getComplexData() : nullptr;
                const unsigned long count = data ? data->countSubElements("Face") : 0;
                for (unsigned long i = 1; i <= count; ++i) {
                    const std::string face = "Face" + std::to_string(i);
                    if (face != index && mayShare(face)) {
                        return false;
                    }
                }
                return count > 0;
            };
            auto splitAgain = [&](const SolverEntry& probe,
                                  const Data::ElementFingerprint& original) {
                // (`equivalent`: the guess was accepted while the other half shared the edge)
                const bool halfOfEdge =
                    probe.guess.standsForPiece() && indexType(probe.oldIndex) == "Edge";
                if (!halfOfEdge && !onLastPiece(probe)) {
                    return false;
                }
                const auto holder = std::find_if(entries.begin(), entries.end(), [&](const auto* e) {
                    return !e->guessed && e->prop == probe.prop && e->index == probe.index;
                });
                if (holder == entries.end()) {
                    return false;
                }
                const std::string& name =
                    (*holder)->oldName.empty() ? (*holder)->exactName : (*holder)->oldName;
                const auto marks =
                    Data::lastPieceMarks(plainName(probe.exactName), plainName(name), {});
                if (!marks) {
                    return false;
                }
                if (marks->marks == 0) {
                    return (*holder)->kind == SolverEntry::Kind::Missing
                        && aloneOnSavedFace(probe.oldIndex, original);
                }
                return marks->base > 0 || marks->makers > 1;
            };
            for (const auto* entry : entries) {
                if (!entry->guessed || reverse) {
                    continue;
                }
                const bool held = entry->heldLevel >= 0;
                if (!held && !entry->oldIndex.empty()) {
                    originalNow[{entry->prop, entry->index}] = entry->oldIndex;
                }
                bool back = false;
                // (read mapped when the chain moved as one piece, decision 218)
                const auto original = recordOf(*entry, entry->probeRecord(), tolerances.angle);
                if (!original.isValid()) {
                    // By its name alone: not on a pass-through (ops#549); an element held is
                    // never taken back without its fingerprint
                    back = !held && entry->guess.origFingerprint.empty()
                        && entry->guess.kind != "piece" && entry->guess.kind != "equivalent"
                        && passThroughOf(*entry) == PassThrough::None;
                }
                else if (entry->turned || entry->frame) {
                    // The target's frame moved, or the part moved as one piece with another edit
                    // (ops#557): no snap-back. Where it was, a part turned onto itself has the
                    // original's twin under its name (review pr557o-r2f); the element held is
                    // judged as an entry of its own, with 211's guard or the break
                    back = false;
                }
                else {
                    const auto& now = fingerprintOf(entry->oldIndex);
                    back = now.isValid()
                        && (fingerprintsAgree(original, now, diagonal)
                            || (!held && splitAgain(*entry, original)));
                }
                if (!back) {
                    FC_LOG(
                        referenceName(entry->prop)
                        << "[" << entry->index << "]: the "
                        << (held ? "element held before, " + entry->guess.held[static_cast<std::size_t>(entry->heldLevel)].index
                                 : "original " + entry->guess.origIndex)
                        << "'s name gives " << entry->oldIndex << ", not that element as saved; "
                        << entry->guessedIndex << " is kept"
                    );
                    continue;
                }
                auto& best = backTo[{entry->prop, entry->index}];
                if (!best || better(entry, best)) {
                    best = entry;
                }
            }
            for (const auto& [key, entry] : backTo) {
                SolverResolution resolution;
                resolutionFor(*entry, entry->oldIndex, entry->exactName, resolution);
                // Back on the element a split expanded from (a piece re-picked since, ops#1468):
                // the split's `from` goes, or a later solve would collapse it again, recordless
                resolution.clearFrom = !entry->from.empty()
                    && plainName(entry->from) == plainName(entry->exactName);
                if (entry->heldLevel >= 0) {
                    // An element held before a re-pick is back: the reference returns to it with
                    // the record it had there (its warning, alternatives and older levels)
                    resolution.status = SolverResolution::Status::Guessed;
                    resolution.guess =
                        entry->guess.restoredAt(static_cast<std::size_t>(entry->heldLevel));
                }
                // (The original is back: the reference snaps back to it, its record goes and its
                // fingerprint is measured anew.)
                resolutions[entry->prop].push_back(resolution);
                snapped.insert(key);
                FC_LOG(
                    referenceName(entry->prop)
                    << "[" << entry->index << "]: " << entry->guessedIndex << " -> "
                    << entry->oldIndex
                    << (entry->heldLevel >= 0 ? " (an element held before a re-pick is back)"
                                              : " (the original is back)")
                );
            }
            entries.erase(
                std::remove_if(
                    entries.begin(),
                    entries.end(),
                    [&snapped](const auto* e) {
                        return e->guessed || snapped.count({e->prop, e->index}) > 0;
                    }
                ),
                entries.end()
            );
            anyGuessed = false;
            anyMissing = std::any_of(entries.begin(), entries.end(), [](const auto* e) {
                return e->kind == SolverEntry::Kind::Missing;
            });
            if (!anyMissing && !exactMayNeedSolving() && !ownerPassThrough) {
                continue;
            }
        }
        // A reference held on the one face left of a split face (ops#1568) is found by that face's
        // name, which another piece has when it is the one left: one edit can take the piece held
        // and bring another back alone. The face moved and none of the original's own edges bound
        // it: the original is gone. The reference is missing under the original's name, so that it
        // is found when the piece is back.
        if (!reverse && !feature->isError()) {
            std::set<const SolverEntry*> gone;
            for (const auto* entry : entries) {
                if (entry->kind != SolverEntry::Kind::Exact || entry->guessed || !onLastPiece(*entry)
                    || entry->frame || entry->turned || entry->oldFingerprint.empty()
                    || passThroughOf(*entry) != PassThrough::None) {
                    continue;
                }
                const std::string& hit = entry->oldIndex;
                const auto saved = recordOf(*entry, entry->oldRecord(), tolerances.angle);
                const auto now = fingerprintOf(hit);
                if (!saved.isValid() || !now.isValid()
                    || Data::atSamePlace(saved, now, diagonal, tolerances, continuationDistance)) {
                    continue;
                }
                const std::string piece = plainName(entry->guess.origName);
                const std::string whole = plainName(entry->exactName);
                // (the marks are read before the edges: most records are no piece's)
                const auto listed = Data::lastPieceMarks(piece, whole, {});
                if (!listed || listed->marks == 0) {
                    continue;
                }
                const auto marks = Data::lastPieceMarks(piece, whole, boundingEdgesOf(hit));
                if (!marks || !marks->isOther()) {
                    continue;
                }
                // A piece with the cutting profile's marks only has none once the pieces join: a
                // face that holds the last place stays, where no edge of that profile bounds it
                // (the other piece, grown over the place, has some)
                const double slack = continuationDistance * std::max(1.0, diagonal);
                const auto holdsPlace = [&]() {
                    if (saved.coversPartOf(now, slack) || now.coversPartOf(saved, slack)) {
                        return true;
                    }
                    const auto point = saved.pointSharedWith(now);
                    return point && saved.direction && elementHoldsPointAlongFunction
                        && elementHoldsPointAlongFunction(geo, hit.c_str(), *point, *saved.direction, slack);
                };
                if (marks->onlyTool() && !marks->toolEdge
                    && Data::planeAgrees(saved, now, diagonal, tolerances, continuationDistance)
                    && holdsPlace()) {
                    continue;
                }
                SolverResolution resolution;
                brokenFor(*entry, resolution);
                resolution.shadow.newName = entry->prefix + Data::ComplexGeoData::elementMapPrefix()
                    + entry->guess.origName + "." + entry->guess.origIndex;
                resolution.shadow.oldName =
                    entry->prefix + Data::MISSING_PREFIX + entry->guess.origIndex;
                resolution.sub = Data::hasMappedElementName(entry->sub.c_str())
                    ? resolution.shadow.newName
                    : resolution.shadow.oldName;
                resolution.guess = GuessRecord();
                resolution.clearFingerprint = true;  // the face's held since, not the piece's
                resolutions[entry->prop].push_back(resolution);
                ReferenceReport::Entry item;
                item.status = ReferenceReport::Status::Broken;
                item.evidence = "the old piece is gone: " + hit
                    + ", the one face left of the split face, is another piece";
                item.candidates.emplace_back(hit, entry->exactName);
                item.candidateRoles.emplace_back("structural");
                item.candidateDistances.push_back(std::numeric_limits<double>::quiet_NaN());
                FC_LOG(referenceName(entry->prop) << "[" << entry->index << "]: " << entry->exactName
                                                  << " broken (" << item.evidence << ")");
                report(*entry, std::move(item));
                gone.insert(entry);
            }
            if (!gone.empty()) {
                entries.erase(std::remove_if(entries.begin(),
                                             entries.end(),
                                             [&gone](const auto* e) { return gone.count(e) > 0; }),
                              entries.end());
                if (entries.empty()) {
                    continue;
                }
            }
        }
        // B1's merged class (ops#1334, case 2): in a document's naming migration recompute, an
        // exact hit that left its saved place with nothing there now, which carries another
        // element's name too (a refine that merged faces keeps every piece's name, the
        // design's S) and contains the old element (the same kind, direction and radii, the old
        // box within its box, no smaller), is the merged element. It binds, with a lasting
        // `merged` record and its Warning, holding the old name: never silently. Outside a
        // migration a moved-alone hit keeps its name as before (ops#105).
        auto namesOf = [&](const std::string& index) -> const std::vector<std::string>* {
            for (const auto& element : pool(indexType(index))) {
                if (element.index == index) {
                    return &element.names;
                }
            }
            return nullptr;
        };
        // Whether an exact entry may take the merged class (B1, ops#1334 case 2; ops#1378): an
        // unguessed exact hit with no record that isn't a pass-through reference, and not one of
        // the hits exactNeedsSolving() leaves to solveOwner() (review macrefc7-r1 F1): a turned
        // target (decisions 234, 236), an ordered hit, a marked cap or piece (ops#360, ops#386),
        // a twin of two or more: the solver judges their places against their twins, which the
        // merged class doesn't.
        auto mergeEligible = [&](const SolverEntry& entry) {
            if (entry.kind != SolverEntry::Kind::Exact || entry.guessed || !entry.guess.empty()
                || passThroughOf(entry) != PassThrough::None) {
                return false;
            }
            const std::string plain = Data::ownSectionsOf(entry.exactName);
            if (entry.turned || Data::isOrderedName(plain) || Data::isMarkedCapName(plain)
                || Data::isMarkedPieceName(plain)) {
                return false;
            }
            if (!entry.oldFingerprint.empty()) {
                const auto record = recordOf(entry, entry.oldRecord(), tolerances.angle);
                if (record.isValid() && record.twinCount >= 2) {
                    return false;
                }
            }
            return true;
        };
        // Whether \a hit, which the entry's saved name gives now, is the element the saved one was
        // merged into (B1's merged class): it left the saved place and grew beyond placeSize, of
        // the same kind, direction and radii (intrinsicAgrees), the saved box within its box; it
        // carries another name than the held one, its map form or its twin (a merge keeps every
        // piece's name, the design's S). Nothing at the saved place is the caller's to check.
        // A solver document keeps no snapshot of the old shape (Part::Feature::onBeforeChange),
        // so the fingerprints decide, without the solver-off path's point test (ops#1378).
        auto mergedInto = [&](const SolverEntry& entry,
                              const Data::ElementFingerprint& saved,
                              const std::string& hit) {
            const auto& now = fingerprintOf(hit);
            if (!saved.isValid() || !now.isValid() || !saved.size || !now.size
                || Data::atSamePlace(saved, now, diagonal, tolerances, continuationDistance)
                || *now.size <= *saved.size * (1.0 + tolerances.placeSize)
                || !Data::intrinsicAgrees(saved, now, tolerances)) {
                return false;
            }
            const double eps = continuationDistance * std::max(1.0, diagonal);
            if (!saved.extentMin || !saved.extentMax || !now.extentMin || !now.extentMax) {
                return false;
            }
            const auto& lo = *saved.extentMin;
            const auto& hi = *saved.extentMax;
            const auto& nlo = *now.extentMin;
            const auto& nhi = *now.extentMax;
            if (lo.x < nlo.x - eps || lo.y < nlo.y - eps || lo.z < nlo.z - eps
                || hi.x > nhi.x + eps || hi.y > nhi.y + eps || hi.z > nhi.z + eps) {
                return false;
            }
            const std::vector<std::string>* names = namesOf(hit);
            const std::string& held = entry.exactName;
            // Pool names are plain; the held name is in the map's form (review macrefc7-r1 F2)
            const std::string plainHeld = plainName(held);
            const bool evidenced = names
                && std::any_of(names->begin(), names->end(), [&](const std::string& name) {
                       return !held.empty() && name != held && name != plainHeld
                           && mapForm(name) != held && !Data::isTwinName(name, plainHeld);
                   });
            return evidenced;
        };
        if (!reverse && inNamingMigration(feature->getDocument())) {
            std::set<const SolverEntry*> merged;
            for (const auto* entry : entries) {
                if (!mergeEligible(*entry)) {
                    continue;
                }
                // Fix B's marker (ops#1334, ops#1303): an exact hit on a circle edge this build's
                // refine fused from pieces (an alias whose last section is RFF) binds, with a
                // lasting `fused` record and its Warning: the edge it named may be only a piece
                // of the one it finds now.
                if (const auto* names = namesOf(entry->oldIndex);
                    names && std::any_of(names->begin(), names->end(), [](const std::string& n) {
                        return Data::NameAncestry::isRefineFused(n);
                    })) {
                    const std::string& hit = entry->oldIndex;
                    SolverResolution resolution;
                    resolutionFor(*entry, hit, entry->exactName, resolution);
                    resolution.status = SolverResolution::Status::Guessed;
                    resolution.guess = guessRecordFor(*entry, "fused");
                    const std::string& was = entry->storedIndex.empty() ? hit : entry->storedIndex;
                    resolution.guess.origIndex = was;
                    resolutions[entry->prop].push_back(resolution);
                    ReferenceReport::Entry item;
                    item.status = ReferenceReport::Status::Guessed;
                    item.tier = 0;
                    item.kind = "fused";
                    item.newIndex = hit;
                    item.evidence = "migration: " + hit
                        + " is a circle edge this build's refine fused from pieces; check what"
                          " depends on it";
                    FC_LOG(referenceName(entry->prop)
                           << "[" << entry->index << "]: " << entry->exactName << " -> " << hit
                           << " (" << item.evidence << ")");
                    report(*entry, std::move(item));
                    merged.insert(entry);
                    continue;
                }
                if (entry->oldFingerprint.empty()) {
                    continue;
                }
                auto saved = recordOf(*entry, entry->oldRecord(), tolerances.angle);
                if (saved.isValid() && entry->frame) {
                    saved = saved.transformed(*entry->frame, tolerances.angle);
                }
                const std::string& hit = entry->oldIndex;
                if (!mergedInto(*entry, saved, hit)) {
                    continue;
                }
                const auto places = elementsAt(saved, hit, true);
                if (!places || !places->empty()) {
                    continue;  // something sits where it was, or unscanned: the solver decides
                }
                const auto& now = fingerprintOf(hit);
                const std::string held = entry->exactName;
                SolverResolution resolution;
                resolutionFor(*entry, hit, held, resolution);
                resolution.status = SolverResolution::Status::Guessed;
                resolution.guess = guessRecordFor(*entry, "merged");
                const std::string& was = entry->storedIndex.empty() ? hit : entry->storedIndex;
                resolution.guess.origIndex = was;
                resolutions[entry->prop].push_back(resolution);
                ReferenceReport::Entry item;
                item.status = ReferenceReport::Status::Guessed;
                item.tier = 0;
                item.kind = "merged";
                item.newIndex = hit;
                std::ostringstream text;
                text << std::setprecision(3) << "migration: " << was << " was merged into " << hit
                     << " by this build (size " << *saved.size << " -> " << *now.size
                     << "); check what depends on it";
                item.evidence = text.str();
                FC_LOG(referenceName(entry->prop)
                       << "[" << entry->index << "]: " << held << " -> " << hit << " ("
                       << item.evidence << ")");
                report(*entry, std::move(item));
                merged.insert(entry);
            }
            if (!merged.empty()) {
                entries.erase(std::remove_if(entries.begin(),
                                             entries.end(),
                                             [&merged](const auto* e) { return merged.count(e) > 0; }),
                              entries.end());
                anyMissing = std::any_of(entries.begin(), entries.end(), [](const auto* e) {
                    return e->kind == SolverEntry::Kind::Missing;
                });
                if (entries.empty()) {
                    continue;
                }
            }
        }
        // An exact hit on an edge-made face name that left its place for another kind of surface or
        // another direction (ops#1546): the face across an edge may have got the name. The one flat
        // face on the saved plane that covers the old face is the old one: the reference goes there.
        // Otherwise it stays, a face can turn in an edit. Warned both ways, never broken; but a flat
        // face whose name lists several edges stays without a warning when no face is left at the
        // old place: nothing speaks against it (a pipe's far end at another corner angle). A pass of
        // its own after the solver's: an owner isn't solved for it, so its other references are
        // left as they are, and what they took is known here. Nothing on a target that failed, as
        // for the solver's guesses.
        std::set<const SolverEntry*> keptBySolver;  // moved, and kept for a reason it gives
        auto checkEdgeMade = [&]() {
            if (reverse || feature->isError()) {
                return;
            }
            for (const auto* entry : entries) {
                // A record of another kind has its warning already
                const bool kept = entry->guess.kind == "moved"
                    && entry->guess.origName == entry->exactName;
                if (entry->kind != SolverEntry::Kind::Exact || entry->guessed
                    || (!entry->guess.empty() && !kept) || entry->frame || entry->turned
                    || entry->oldFingerprint.empty() || indexType(entry->oldIndex) != "Face"
                    || passThroughOf(*entry) != PassThrough::None
                    || keptBySolver.count(entry) > 0 || !isEdgeMadeFaceName(entry->exactName)) {
                    continue;
                }
                auto& settled = resolutions[entry->prop];
                if (std::any_of(settled.begin(), settled.end(), [&](const auto& other) {
                        return other.index == entry->index;
                    })) {
                    continue;  // the solver decided it
                }
                const std::string& hit = entry->oldIndex;
                const auto saved = recordOf(*entry, entry->oldRecord(), tolerances.angle);
                const auto now = fingerprintOf(hit);
                if (!saved.isValid() || !now.isValid() || saved.type != 'F') {
                    continue;
                }
                SolverResolution resolution;
                if (kept) {
                    const auto original =
                        recordOf(*entry,
                                 Data::ElementFingerprint::fromString(entry->guess.origFingerprint),
                                 tolerances.angle);
                    if (original.isValid() && fingerprintsAgree(original, now, diagonal)) {
                        // Back as it was saved, in one edit or several: held plainly again
                        resolutionFor(*entry, hit, entry->exactName, resolution);
                        settled.push_back(resolution);
                        FC_LOG(referenceName(entry->prop)
                               << "[" << entry->index << "]: " << hit
                               << " (the original as saved, its record dropped)");
                        continue;
                    }
                }
                if (!turnedOrOtherKind(saved, now, tolerances.angle)) {
                    continue;
                }
                ReferenceReport::Entry item;
                item.status = ReferenceReport::Status::Resolved;
                std::vector<std::string> old;
                // A face on the saved plane, all or a part of it where the old face was
                bool leftThere = false;
                bool searched = false;
                const auto* data = geo->getPropertyOfGeometry()
                    ? geo->getPropertyOfGeometry()->getComplexData()
                    : nullptr;
                const double eps = continuationDistance * std::max(1.0, diagonal);
                if (data && saved.kind == "Plane" && saved.center && elementHoldsPointFunction) {
                    searched = true;
                    const Base::Vector3d point = saved.inside ? *saved.inside : *saved.center;
                    const unsigned long count = data->countSubElements("Face");
                    for (unsigned long k = 1; k <= count; ++k) {
                        const std::string index = "Face" + std::to_string(k);
                        Data::ElementFingerprint intrinsic;
                        std::optional<Base::Vector3d> anchor;
                        if (index == hit
                            || (hintOf && hintOf(index, intrinsic, anchor) && intrinsic.isValid()
                                && !Data::intrinsicAgrees(saved, intrinsic, tolerances))) {
                            continue;
                        }
                        const auto face = fingerprintOf(index);
                        if (!Data::planeAgrees(saved, face, diagonal, tolerances, continuationDistance)) {
                            continue;
                        }
                        leftThere = leftThere
                            || Data::faceExtentRelation(saved, face, diagonal, continuationDistance)
                                != Data::ExtentRelation::Outside;
                        if (Data::coversExtent(saved, face, diagonal, continuationDistance)
                            && elementHoldsPointFunction(geo, index.c_str(), point, eps)) {
                            old.push_back(index);
                        }
                    }
                }
                if (!kept && searched && !leftThere && now.kind == "Plane"
                    && listsSeveralEdges(entry->exactName)) {
                    FC_LOG(referenceName(entry->prop)
                           << "[" << entry->index << "]: " << hit
                           << " turned, kept by its name, made from several edges");
                    continue;
                }
                // Held by another reference of the same list: no second one there
                const bool taken = old.size() == 1
                    && (std::any_of(settled.begin(), settled.end(), [&](const auto& other) {
                            const std::string there = entry->prefix + old.front();
                            return other.shadow.oldName == there
                                || std::any_of(other.pieces.begin(),
                                               other.pieces.end(),
                                               [&](const auto& piece) {
                                                   return piece.second.oldName == there;
                                               });
                        })
                        || std::any_of(entries.begin(), entries.end(), [&](const auto* other) {
                               return other != entry && other->prop == entry->prop
                                   && other->kind == SolverEntry::Kind::Exact && !other->guessed
                                   && other->prefix == entry->prefix
                                   && other->oldIndex == old.front();
                           }));
                const bool moves = old.size() == 1 && !taken;
                const std::string to = moves ? old.front() : hit;
                resolutionFor(*entry, to, moves ? nameAt(to) : entry->exactName, resolution);
                resolution.status = SolverResolution::Status::Guessed;
                resolution.guess = guessRecordFor(*entry, moves ? "tier3" : "moved");
                std::vector<std::string> others = moves ? std::vector<std::string> {hit} : old;
                for (const auto& index : others) {
                    GuessRecord::Alternative alternative;
                    alternative.index = index;
                    alternative.role = moves ? "name" : "place";
                    resolution.guess.alternatives.push_back(std::move(alternative));
                    item.candidates.emplace_back(index, nameAt(index));
                    item.candidateRoles.emplace_back(moves ? "name" : "place");
                    item.candidateDistances.push_back(std::numeric_limits<double>::quiet_NaN());
                }
                item.kind = resolution.guess.kind;
                item.tier = moves ? 3 : 4;
                item.newIndex = to;
                item.evidence = moves
                    ? to + " covers the old face; " + hit + " now has its name, made from an edge"
                    : hit + " has the name, made from an edge, but faces another way or is another "
                            "surface";
                FC_LOG(referenceName(entry->prop)
                       << "[" << entry->index << "]: " << entry->exactName << " -> " << to << " ("
                       << item.evidence << ")");
                settled.push_back(resolution);
                report(*entry, std::move(item));
            }
        };
        if (!anyMissing && !reverse) {
            // Every entry, not up to the first: each unmeasurable one is logged.
            bool needed = false;
            for (const auto* e : entries) {
                if (e->kind != SolverEntry::Kind::Exact) {
                    continue;
                }
                // Rule PT: solved unless its hit stands by PT1 (or PT1s); the veto after
                // solveOwner() judges the outcome (ops#549)
                if (const auto rule = passThroughOf(*e); rule != PassThrough::None) {
                    if (!passThroughKeeps(*e, rule, e->oldIndex)) {
                        needed = true;
                    }
                    continue;
                }
                if (e->oldFingerprint.empty()) {
                    continue;
                }
                const auto saved = recordOf(*e, e->oldRecord(), tolerances.angle);
                // Another element of its type where it was. Solving the owner (its pools) costs
                // more than this scan.
                auto occupied = [&]() {
                    auto places = elementsAt(saved, e->oldIndex, true);
                    return !places || !places->empty();  // unscanned: solveOwner() decides
                };
                if (exactNeedsSolving(*e,
                                      saved,
                                      fingerprintOf(e->oldIndex),
                                      diagonal,
                                      tolerances,
                                      continuationDistance,
                                      occupied)) {
                    needed = true;
                }
            }
            if (!needed) {
                checkEdgeMade();
                continue;
            }
        }

        if (reverse) {
            // An element-map version change (a naming migration, ops#103). An exact hit must
            // agree with its saved fingerprint: if its name moved, the element at its saved place
            // is taken (rule 3).
            for (const auto* entry : entries) {
                if (entry->kind != SolverEntry::Kind::Exact) {
                    continue;
                }
                // The target's frame moved (ops#557): the element is looked for where it was
                // globally, the record mapped into the current frame
                auto saved = recordOf(*entry, entry->oldRecord(), tolerances.angle);
                if (saved.isValid() && entry->frame) {
                    saved = saved.transformed(*entry->frame, tolerances.angle);
                }
                const std::string& hit = entry->oldIndex;
                // Rule PT: kept only by PT1 (or PT1s), never by its name alone (ops#549)
                if (const auto rule = passThroughOf(*entry); rule != PassThrough::None) {
                    if (passThroughKeeps(*entry, rule, hit)) {
                        countReferenceMigration(entry->owner, MigrationOutcome::Kept);
                        continue;
                    }
                    SolverResolution resolution;
                    // A failure keeps the name of a reference with a record (ops#1385 (b));
                    // a suppression switch, or no record to check it by later, drops it
                    const bool keepName = rule == PassThrough::Failure && saved.isValid();
                    if (keepName) {
                        keptNameBrokenFor(*entry, resolution);
                    }
                    else {
                        migrationBrokenFor(*entry, resolution);
                    }
                    resolutions[entry->prop].push_back(resolution);
                    ReferenceReport::Entry item;
                    item.status = ReferenceReport::Status::Broken;
                    item.evidence = passThroughEvidence(*entry, rule)
                        + (keepName ? "; its name is kept for when it builds" : "");
                    item.candidates.emplace_back(hit, nameAt(hit));
                    item.candidateRoles.emplace_back("pass-through");
                    item.candidateDistances.push_back(std::numeric_limits<double>::quiet_NaN());
                    FC_LOG(referenceName(entry->prop) << "[" << entry->index << "]: "
                                                      << entry->exactName << " broken ("
                                                      << item.evidence << ")");
                    countReferenceMigration(entry->owner, MigrationOutcome::Broken);
                    report(*entry, std::move(item));
                    continue;
                }
                if (!saved.isValid()) {
                    if (entry->storedIndex.empty() || hit == entry->storedIndex) {
                        countReferenceMigration(entry->owner, MigrationOutcome::Kept);
                        continue;
                    }
                    // No geometry to re-derive it from, and its name now gives another element:
                    // broken, not moved (rule 1's counterpart, ops#116)
                    SolverResolution resolution;
                    migrationBrokenFor(*entry, resolution);
                    resolutions[entry->prop].push_back(resolution);
                    ReferenceReport::Entry item;
                    item.status = ReferenceReport::Status::Broken;
                    item.evidence = "migration: the name moved; no fingerprint to find its place";
                    item.candidates.emplace_back(hit, nameAt(hit));
                    item.candidateRoles.emplace_back("name");
                    item.candidateDistances.push_back(std::numeric_limits<double>::quiet_NaN());
                    FC_LOG(
                        referenceName(entry->prop)
                        << "[" << entry->index << "]: " << entry->exactName << " broken ("
                        << item.evidence << ", candidates: " << hit << ")"
                    );
                    countReferenceMigration(entry->owner, MigrationOutcome::Broken);
                    report(*entry, std::move(item));
                    continue;
                }
                const auto& now = fingerprintOf(hit);
                if (!now.isValid()) {
                    logUnmeasured(*entry);
                    countReferenceMigration(entry->owner, MigrationOutcome::Kept);
                    continue;
                }
                const bool agrees
                    = hitAgrees(*entry, saved, now, diagonal, tolerances, continuationDistance);
                // A part moved as one piece with another edit breaks (decisions 234 and 236),
                // with what sits where it was; without sources, only where anything sits there
                std::optional<std::vector<std::string>> oldPlaces;
                bool twoPlaces = false;
                if (entry->turned) {
                    const auto old = entry->oldRecord().transformed(*entry->turned, tolerances.angle);
                    oldPlaces = elementsAt(old, hit, false);
                    const bool hitThere
                        = Data::atSamePlace(old, now, diagonal, tolerances, continuationDistance);
                    twoPlaces = entry->turnFollowed || !oldPlaces || !oldPlaces->empty() || hitThere;
                }
                if (agrees && !twoPlaces) {
                    countReferenceMigration(entry->owner, MigrationOutcome::Kept);
                    continue;
                }
                const std::string& stored = entry->storedIndex;
                auto places = twoPlaces ? oldPlaces : elementsAt(saved, hit, false);
                if (!twoPlaces && hit == stored && (!places || places->empty())) {
                    // The name didn't move and nothing sits where its element was: it moved
                    // alone (an edit before the migration), kept as ops#105 and rule 1 keep it
                    countReferenceMigration(entry->owner, MigrationOutcome::Kept);
                    continue;
                }
                std::string pick;
                if (!twoPlaces && places && places->size() == 1) {
                    pick = places->front();
                }
                else if (!twoPlaces && places && places->size() > 1
                         && std::find(places->begin(), places->end(), stored) != places->end()) {
                    pick = stored;  // rule 2: among coincident elements, the stored index
                }
                ReferenceReport::Entry item;
                const std::string& oldName = entry->exactName;
                if (!pick.empty() && entry->guess.empty() && indexMadeOnly(oldName)) {
                    // P-beta 2 (decision 247): a name made only of IDX sections is no name, so it
                    // can't have moved: kept by its place, with no record or warning
                    SolverResolution resolution;
                    resolutionFor(*entry, pick, nameAt(pick), resolution);
                    resolutions[entry->prop].push_back(resolution);
                    FC_LOG(
                        referenceName(entry->prop)
                        << "[" << entry->index << "]: " << oldName << " -> " << pick
                        << " (migration: an index-made name, kept by its place)"
                    );
                    countReferenceMigration(entry->owner, MigrationOutcome::Kept);
                    continue;
                }
                if (!pick.empty()) {
                    SolverResolution resolution;
                    resolutionFor(*entry, pick, nameAt(pick), resolution);
                    // Kept by its place, with a warning (ops#127). A plain reference's record
                    // has no name: the name gives another element now. One that holds a record
                    // keeps its original. An index record never snaps back.
                    resolution.status = SolverResolution::Status::Guessed;
                    if (!entry->guess.empty()) {
                        resolution.guess = guessRecordFor(*entry, "index");
                    }
                    else {
                        resolution.guess.kind = "index";
                        resolution.guess.origIndex = stored.empty() ? hit : stored;
                    }
                    resolutions[entry->prop].push_back(resolution);
                    item.status = ReferenceReport::Status::Index;
                    item.kind = resolution.guess.kind;
                    item.newIndex = pick;
                    item.evidence = "migration: the name moved; " + pick + " sits where it was";
                    item.candidates.emplace_back(pick, nameAt(pick));
                    item.candidateRoles.emplace_back("place");
                    item.candidateDistances.push_back(std::numeric_limits<double>::quiet_NaN());
                    FC_LOG(
                        referenceName(entry->prop)
                        << "[" << entry->index << "]: " << oldName << " -> " << pick << " ("
                        << item.evidence << ", not " << hit << ")"
                    );
                    countReferenceMigration(entry->owner, MigrationOutcome::Moved);
                }
                else if (!twoPlaces && places && places->empty() && hit != stored
                         && mergeEligible(*entry) && mergedInto(*entry, saved, hit)) {
                    // B1's merged class in the re-derive (ops#1378): the old geometry is gone,
                    // and the element its name gives now contains it and carries another
                    // element's name. It binds there, with a lasting `merged` record and its
                    // Warning, as case 2 binds an exact hit (above), instead of breaking.
                    const auto& now = fingerprintOf(hit);
                    const std::string& held = entry->exactName;
                    SolverResolution resolution;
                    resolutionFor(*entry, hit, held, resolution);
                    resolution.status = SolverResolution::Status::Guessed;
                    resolution.guess = guessRecordFor(*entry, "merged");
                    const std::string& was = stored.empty() ? hit : stored;
                    resolution.guess.origIndex = was;
                    resolutions[entry->prop].push_back(resolution);
                    item.status = ReferenceReport::Status::Guessed;
                    item.tier = 0;
                    item.kind = "merged";
                    item.newIndex = hit;
                    std::ostringstream text;
                    text << std::setprecision(3) << "migration: " << was << " was merged into "
                         << hit << " by this build (size " << *saved.size << " -> " << *now.size
                         << "); check what depends on it";
                    item.evidence = text.str();
                    FC_LOG(referenceName(entry->prop) << "[" << entry->index << "]: " << held
                                                      << " -> " << hit << " (" << item.evidence
                                                      << ")");
                    countReferenceMigration(entry->owner, MigrationOutcome::Moved);
                }
                else {
                    // Rules 1 and 2's counterparts: the old geometry is gone, or several
                    // elements sit there and none is the stored one. Broken, never the name's.
                    SolverResolution resolution;
                    migrationBrokenFor(*entry, resolution);
                    resolutions[entry->prop].push_back(resolution);
                    item.status = ReferenceReport::Status::Broken;
                    std::string where;
                    if (places) {
                        for (const auto& place : *places) {
                            item.candidates.emplace_back(place, nameAt(place));
                            item.candidateRoles.emplace_back("place");
                            item.candidateDistances.push_back(
                                std::numeric_limits<double>::quiet_NaN()
                            );
                            where += (where.empty() ? "" : " and ") + place;
                        }
                    }
                    item.candidates.emplace_back(hit, nameAt(hit));
                    item.candidateRoles.emplace_back("name");
                    item.candidateDistances.push_back(std::numeric_limits<double>::quiet_NaN());
                    if (!places) {
                        item.evidence = "migration: the name moved; its place can't be scanned";
                    }
                    else if (where.empty()) {
                        item.evidence = "migration: the name moved; nothing sits where it was";
                    }
                    else {
                        item.evidence = "migration: the name moved; " + where + " sit where it was";
                        std::string type = indexType(hit);
                        std::transform(type.begin(), type.end(), type.begin(), [](unsigned char c) {
                            return static_cast<char>(std::tolower(c));
                        });
                        item.headline = "Ambiguous " + type + " reference: " + hit + " moved and "
                            + where + " sit where it was";
                    }
                    std::vector<std::string> candidates;
                    for (const auto& candidate : item.candidates) {
                        candidates.push_back(candidate.first);
                    }
                    FC_LOG(
                        referenceName(entry->prop)
                        << "[" << entry->index << "]: " << oldName << " broken (" << item.evidence
                        << ", candidates: " << joinCandidates(candidates) << ")"
                    );
                    countReferenceMigration(entry->owner, MigrationOutcome::Broken);
                }
                report(*entry, std::move(item));
            }
            // Missing references: index carry, verified by the saved fingerprint. When it fails,
            // the one element at the saved place (ops#475): OCCT's storage order differs between
            // platforms, so a file saved on one may have the element at another index on the
            // other. The index's own element at the place, or several there, break it, and so
            // does another Missing reference not at its place (missingPlacesHold).
            for (const auto* entry : entries) {
                if (entry->kind != SolverEntry::Kind::Missing) {
                    continue;
                }
                const std::string& index = entry->oldIndex;
                const MissingPlace place = missingPlace(*entry);
                const bool exists = place.exists;
                const auto& saved = place.saved;
                const auto& places = place.places;
                const bool indexAtPlace = place.indexAtPlace;
                std::string name;
                for (const auto& element : pool(indexType(index))) {
                    if (element.index == index && !element.names.empty()) {
                        name = resolutionName(element.names);
                    }
                }
                // A part moved as one piece with another edit breaks (decisions 234 and 236);
                // without sources, only where anything sits where it was
                bool turnedThere = false;
                if (entry->turned && saved.isValid()) {
                    const auto old = entry->oldRecord().transformed(*entry->turned, tolerances.angle);
                    const auto others = elementsAt(old, index, true);
                    turnedThere = entry->turnFollowed || !others || !others->empty()
                        || (exists
                            && Data::atSamePlace(old, place.now, diagonal, tolerances, continuationDistance));
                }
                ReferenceReport::Entry item;
                const bool carried = place.carried && !turnedThere;
                const std::string carryEvidence = !saved.isValid() ? "index carry, no fingerprint"
                    : !exists      ? "index carry, no such element"
                    : turnedThere ? "index carry, the part moved as one piece with another edit"
                                  : "index carry, fingerprint differs";
                std::string pick = place.one();
                // Why the one element at the place isn't taken (decision 217), else empty
                std::string refusal;
                if (!pick.empty()) {
                    if (turnedThere) {
                        refusal = "but the part moved as one piece with another edit";
                    }
                    else if (entry->frame) {
                        // Where it was, a part turned onto itself has a twin (decision 236)
                        refusal = "but the target's frame moved";
                    }
                    else if (entry->owner && entry->owner->getDocument() != feature->getDocument()) {
                        // The consumer pass: the feature's file may have had its own edits
                        refusal = "but it is another document's";
                    }
                    else if (!missingPlacesHold()) {
                        refusal = "but the migration had an edit";
                    }
                    else if (featureEdited()) {
                        // An edit before the migration recompute may have moved another element
                        // there (decision 217, at its literal rule after review pr475b-r2)
                        refusal = "but the feature changed since the file was opened";
                    }
                }
                const bool refused = !refusal.empty();
                if (refused) {
                    pick.clear();
                }
                // A rank among coincident twins is a tie, never proof: never kept silently,
                // index-made or not (review pr1334-r1 C1)
                if ((!pick.empty() || carried) && entry->guess.empty()
                    && (place.ranked.empty() || pick != place.ranked)
                    && indexMadeOnly(entry->oldName)) {
                    // P-beta 2 (decision 247): a name made only of IDX sections is no name, so
                    // the reference isn't missing it: kept by its place, or at its index when its
                    // fingerprint agrees there, with no record or warning
                    SolverResolution resolution;
                    if (!pick.empty()) {
                        resolutionFor(*entry, pick, nameAt(pick), resolution);
                    }
                    else {
                        resolutionFor(*entry, index, mapForm(name), resolution);
                    }
                    resolutions[entry->prop].push_back(resolution);
                    FC_LOG(
                        referenceName(entry->prop)
                        << "[" << entry->index << "]: " << entry->oldName << " -> "
                        << (pick.empty() ? index : pick)
                        << " (migration: an index-made name, kept by its place)"
                    );
                    countReferenceMigration(entry->owner, MigrationOutcome::Kept);
                    continue;
                }
                if (!pick.empty()) {
                    countReferenceMigration(entry->owner, MigrationOutcome::Moved);
                    SolverResolution resolution;
                    resolutionFor(*entry, pick, nameAt(pick), resolution);
                    // Kept by its place, with a warning, as the index carry below
                    resolution.status = SolverResolution::Status::Guessed;
                    if (!entry->guess.empty()) {
                        resolution.guess = guessRecordFor(*entry, "index");
                    }
                    else {
                        resolution.guess.kind = "index";
                        resolution.guess.origIndex = index;
                    }
                    resolutions[entry->prop].push_back(resolution);
                    item.status = ReferenceReport::Status::Index;
                    item.kind = resolution.guess.kind;
                    item.newIndex = pick;
                    item.evidence = carryEvidence + "; " + pick + " sits where it was";
                    item.candidates.emplace_back(pick, nameAt(pick));
                    item.candidateRoles.emplace_back("place");
                    item.candidateDistances.push_back(std::numeric_limits<double>::quiet_NaN());
                    if (pick == place.ranked) {
                        // Its coincident twins sit there too: listed, so the warning names them
                        std::string twins;
                        for (const auto& other : *places) {
                            if (other != pick) {
                                item.candidates.emplace_back(other, nameAt(other));
                                item.candidateRoles.emplace_back("place");
                                item.candidateDistances.push_back(
                                    std::numeric_limits<double>::quiet_NaN()
                                );
                                twins += (twins.empty() ? "" : ", ") + other;
                            }
                        }
                        item.evidence += " with its coincident twin" + std::string(places->size() > 2 ? "s " : " ")
                            + twins + "; " + pick + " kept the old rank";
                    }
                    FC_LOG(
                        referenceName(entry->prop)
                        << "[" << entry->index << "]: " << entry->oldName << " -> " << pick
                        << " (" << item.evidence << ")"
                    );
                }
                else if (carried) {
                    countReferenceMigration(entry->owner, MigrationOutcome::Moved);
                    SolverResolution resolution;
                    resolutionFor(*entry, index, mapForm(name), resolution);
                    // Kept by its place, with a warning and a record without the name, which
                    // isn't found, or the original of the record it holds (ops#127).
                    resolution.status = SolverResolution::Status::Guessed;
                    if (!entry->guess.empty()) {
                        resolution.guess = guessRecordFor(*entry, "index");
                    }
                    else {
                        resolution.guess.kind = "index";
                        resolution.guess.origIndex = index;
                    }
                    resolutions[entry->prop].push_back(resolution);
                    item.status = ReferenceReport::Status::Index;
                    item.kind = resolution.guess.kind;
                    item.newIndex = index;
                    item.evidence = "index carry, fingerprint equal";
                    FC_LOG(
                        referenceName(entry->prop)
                        << "[" << entry->index << "]: " << entry->oldName << " -> " << index
                        << " (tier index, fingerprint equal)"
                    );
                }
                else {
                    countReferenceMigration(entry->owner, MigrationOutcome::Broken);
                    item.status = ReferenceReport::Status::Broken;
                    item.evidence = carryEvidence;
                    std::string where;
                    if (places) {
                        for (const auto& place : *places) {
                            item.candidates.emplace_back(place, nameAt(place));
                            item.candidateRoles.emplace_back("place");
                            item.candidateDistances.push_back(
                                std::numeric_limits<double>::quiet_NaN()
                            );
                            where += (where.empty() ? "" : " and ") + place;
                        }
                    }
                    if (refused) {
                        // The one element at the place, refused
                        item.evidence += "; " + where + " sits where it was, " + refusal;
                    }
                    else if (!where.empty()) {
                        // Several elements at the place, or the index's own one with another
                        // (rule 2's counterpart): never one of them by its index
                        item.evidence += "; " + where + (indexAtPlace ? " and " + index : "")
                            + " sit where it was";
                    }
                    if (exists) {
                        item.candidates.emplace_back(index, mapForm(name));
                        item.candidateRoles.emplace_back("index");
                        item.candidateDistances.push_back(
                            std::numeric_limits<double>::quiet_NaN()
                        );
                    }
                    std::vector<std::string> candidates;
                    for (const auto& candidate : item.candidates) {
                        candidates.push_back(candidate.first);
                    }
                    FC_LOG(
                        referenceName(entry->prop)
                        << "[" << entry->index << "]: " << entry->oldName << " broken ("
                        << item.evidence
                        << (candidates.empty() ? "" : ", candidates: " + joinCandidates(candidates))
                        << ")"
                    );
                }
                report(*entry, std::move(item));
            }
            continue;
        }

        Data::SolveInput input;
        input.source = source;
        input.measure = measure;
        input.check = check;
        input.derived = derived;
        input.gap = gap;
        input.tolerances = tolerances;
        input.diagonal = diagonal;
        input.maplessTag = maplessTag;
        input.continuationDistance = continuationDistance;
        input.guess = guess;
        input.guessNoStructure = guessNoStructure;
        input.guessAnySource = guessAnySource;
        input.exactPlace = exactPlace;
        input.sameMaker = sameMaker;
        input.sameSource = sameSource;
        // Nothing is guessed against a failed feature passing its input through (N2's N10), nor
        // under rule PT's veto (PT3, ops#549: tier 3 and XP picks stand only by PT1)
        input.targetFailed = feature->isError() || ownerPassThrough;
        input.fingerprintOf = fingerprintOf;
        input.hintOf = hintOf;
        // The solver's only topology: the faces an edge bounds, for the continuation.
        input.facesOf = [geo](const std::string& index) {
            std::vector<std::string> faces;
            for (const auto& higher : geo->getHigherElements(index.c_str(), true)) {
                if (std::strcmp(higher.getType(), "Face") == 0) {
                    faces.push_back(higher.toString());
                }
            }
            return faces;
        };
        input.edgesOf = [geo](const std::string& index) {
            std::vector<std::string> edges;
            for (const auto& higher : geo->getHigherElements(index.c_str(), true)) {
                if (std::strcmp(higher.getType(), "Edge") == 0) {
                    edges.push_back(higher.toString());
                }
            }
            return edges;
        };
        input.neighboursOf = neighboursOf;
        input.boundingEdgesOf = boundingEdgesOf;
        // A twin edge's end faces and the target's face names (ops#1472), for a source twin at its
        // place; each edge's ends and the names' digests are read once, on first use (review
        // pr745-r1, 2: the rivals' test measures every edge like the old name per pick)
        input.endFacesOf = [geo,
                            measured = std::make_shared<std::unordered_map<std::string, std::vector<std::vector<std::uint64_t>>>>()](
                               const std::string& index) {
            auto found = measured->find(index);
            if (found == measured->end()) {
                found = measured->emplace(index, measureEndFaces(geo, index.c_str(), true)).first;
            }
            return found->second;
        };
        input.soleEdgeOf = [geo](const std::string& index) {
            return elementSoleEdge(geo, index.c_str());
        };
        input.cornerOf = [geo](const std::string& index) {
            return elementCorner(geo, index.c_str());
        };
        input.holdsFaceDigest = [geo, digests = std::make_shared<std::optional<std::set<std::uint64_t>>>()](
                                    std::uint64_t digest) {
            if (!*digests) {
                *digests = faceNameDigests(geo);
            }
            return (*digests)->count(digest) > 0;
        };
        if (elementHoldsPointFunction) {
            input.holdsPoint =
                [geo](const std::string& index, const Base::Vector3d& point, double distance) {
                    return elementHoldsPointFunction(geo, index.c_str(), point, distance);
                };
        }
        if (elementHoldsPointAlongFunction) {
            input.holdsPointAlong = [geo](const std::string& index,
                                          const Base::Vector3d& point,
                                          const Base::Vector3d& along,
                                          double distance) {
                return elementHoldsPointAlongFunction(geo, index.c_str(), point, along, distance);
            };
        }
        Base::Vector3d sweep;
        if (elementSweepDirectionFunction && elementSweepDirectionFunction(geo, nullptr, sweep)
            && sweep.Length() > 0.0) {
            input.sweep = sweep.Normalize();
        }
        if (elementSweepDirectionFunction) {
            // A far piece's own: the extrusion that made it, maybe before the target (ops#524)
            input.sweepOf = [geo](const std::string& name) -> std::optional<Base::Vector3d> {
                Base::Vector3d direction;
                if (!elementSweepDirectionFunction(geo, name.c_str(), direction)
                    || direction.Length() <= 0.0) {
                    return std::nullopt;
                }
                return direction.Normalize();
            };
        }
        if (elementUpToFacesFunction) {
            input.upToFacesAt = [geo](const std::string& name,
                                      const Base::Vector3d& point,
                                      std::vector<Data::ElementFingerprint::UpToFace>& faces,
                                      std::vector<Data::ElementFingerprint::UpToFace>& all) {
                return elementUpToFacesFunction(geo, name.c_str(), point, faces, &all);
            };
            input.targetTag = namingTagOf(geo);  // FreeCAD-CH ops#654 S2
        }
        if (makerReplacementsFunction) {
            input.replacementsOf = replacementsOf;
        }
        if (elementUpToPathFunction) {
            input.upToPathInside = [geo](const std::string& name,
                                         const Data::ElementFingerprint::UpToFace& saved,
                                         const Base::Vector3d& point) {
                return elementUpToPathFunction(geo, name.c_str(), saved, point);
            };
        }
        auto itemOf = [&](const SolverEntry* entry) {
            Data::SolveInput::Entry item;
            item.type = indexType(entry->oldIndex);
            item.policy = solvePolicy(entry->policy);
            if (item.policy == Data::SolvePolicy::Expand
                && !freecad_cast<PropertyLinkSub*>(entry->prop)) {
                // Only a PropertyLinkSub keeps several subs for one reference, with their
                // `from`; no other property has the Expand policy today.
                FC_LOG(referenceName(entry->prop)
                       << "[" << entry->index << "]: Expand read as One (not a PropertyLinkSub)");
                item.policy = Data::SolvePolicy::One;
                item.listHolder = true;
            }
            item.fingerprint = recordOf(*entry, entry->oldRecord(), tolerances.angle);
            if (!entry->guess.origFingerprint.empty()) {
                item.firstFingerprint = recordOf(
                    *entry,
                    Data::ElementFingerprint::fromString(entry->guess.origFingerprint),
                    tolerances.angle);
            }
            // (a rigid move takes the last record along, not one of before an earlier move)
            item.firstUnknown = !entry->guess.empty()
                && (!item.firstFingerprint.isValid() || entry->rigid.has_value());
            item.frame = entry->frame;
            if (entry->turned) {
                // Where it was: the stored record mapped by T, beside the followed one
                const auto& stored = entry->oldRecord();
                Data::SolveInput::Entry::Turn turn;
                turn.oldPlace = stored.isValid()
                    ? stored.transformed(*entry->turned, tolerances.angle)
                    : Data::ElementFingerprint();
                turn.oldBoxDropped = stored.extentMin && !turn.oldPlace.extentMin;
                turn.followedBoxDropped = stored.extentMin && !item.fingerprint.extentMin;
                turn.motion = entry->turnMotion;
                turn.followed = entry->turnFollowed;
                item.turned = std::move(turn);
            }
            if (item.policy == Data::SolvePolicy::Equivalent) {
                item.equivalent = equivalenceOf(*entry);
                // An attachment's face cut into pieces inside the feature that made it breaks,
                // as in Onshape (SW19 (a), a sweep's end cap); one a later feature cuts keeps a
                // piece (SW20, a box top split by a slot); an up-to face keeps either piece.
                item.piecesBreak = isAttachmentSupport(*entry) && madeByItsTarget(*entry);
            }
            // The old names, plain; their own forms are what `from` is written back in
            auto plainOld = [&mapForms](const std::string& name) {
                std::string plain = plainName(name);
                if (plain != name) {
                    mapForms.emplace(plain, name);
                }
                return plain;
            };
            item.from = plainOld(entry->from);
            item.firstName = plainName(entry->guess.origName);
            if (!reverse) {  // a reverse update leaves the merge to the next one
                if (const std::string first = fingerprintBeforeSplit(*entry); !first.empty()) {
                    item.fromFingerprint = recordOf(
                        *entry, Data::ElementFingerprint::fromString(first), tolerances.angle);
                }
            }
            item.scope = std::to_string(reinterpret_cast<std::uintptr_t>(entry->prop)) + "|"
                + entry->prefix;
            item.position = entry->index;
            if (entry->guess.kind == "rejected") {
                // The elements the user rejected for it (App::markReferenceBroken(), ops#127)
                for (const auto& alternative : entry->guess.alternatives) {
                    if (alternative.role == "rejected") {
                        item.excluded.push_back(alternative.index);
                    }
                }
            }
            if (entry->kind == SolverEntry::Kind::Exact) {
                if (anyMissing && item.fingerprint.isValid()
                    && !fingerprintOf(entry->oldIndex).isValid()) {
                    logUnmeasured(*entry);  // the owner filter, which logs it, didn't run
                }
                item.exact = true;
                item.exactElement = entry->oldIndex;
                item.exactName = plainOld(entry->exactName);
            }
            else {
                item.oldName = plainOld(entry->oldName);
                // A break lists the stored index after the place (ops#1345)
                item.storedIndex = entry->oldIndex;
                // An edge or vertex named after its faces (UPP on its making section, the
                // first): the merged-neighbour test needs the target's faces (ops#446). One
                // generated from such an edge or vertex (GEN, the linked name's making section
                // UPP with two linked names at least): the missing-generator test needs them
                // and the pool of the linked name's type (ops#454). Any generated one: the
                // held-generator test needs the pools of its linked names' types (ops#467).
                if (!item.oldName.empty() && (item.type == "Edge" || item.type == "Vertex")) {
                    // The first (making) or last section of a name, decoded
                    auto sectionOf = [](std::string_view name, bool making) {
                        static const Data::DecodedMappedSection none;
                        const auto sections = Data::NameAncestry::splitSections(name);
                        if (sections.empty()) {
                            return none;
                        }
                        const auto& decoded = Data::MappedName::getDecodedMappedName(
                            std::string(making ? sections.front() : sections.back())
                        );
                        return decoded.empty() ? none : decoded.front();
                    };
                    const auto making = sectionOf(item.oldName, true);
                    if (making.hasMapperFlag(Data::MAPPER_FLAG_UPPER)) {
                        if (input.faces.empty()) {
                            input.faces = pool("Face");
                        }
                    }
                    else if (making.hasMapperFlag(Data::MAPPER_FLAG_GENERATED)) {
                        for (const auto& linked : making.linkedNames) {
                            // The held-generator test (ops#467) reads the pool of every
                            // generator's type
                            const char type = sectionOf(linked, false).elementType;
                            if (type != 'F' && type != 'E' && type != 'V') {
                                continue;
                            }
                            const std::string typeName = type == 'F' ? "Face"
                                : type == 'E'                        ? "Edge"
                                                                     : "Vertex";
                            if (input.pool.find(typeName) == input.pool.end()) {
                                input.pool[typeName] = pool(typeName);
                            }
                            const auto generator = sectionOf(linked, true);
                            const std::set<std::string> faces(generator.linkedNames.begin(),
                                                              generator.linkedNames.end());
                            if (generator.hasMapperFlag(Data::MAPPER_FLAG_UPPER)
                                && faces.size() >= 2 && type != 'F' && input.faces.empty()) {
                                input.faces = pool("Face");
                            }
                        }
                    }
                }
                if (source != Data::Tier1Source::Overlap && !entry->oldName.empty()) {
                    auto it = nameMatches.find(entry->oldName);
                    if (it == nameMatches.end()) {
                        Data::MappedName searchName(entry->oldName);
                        std::vector<std::string> names;
                        for (const auto& match : geo->findSimilarNames(searchName)) {
                            names.push_back(plainName(match.name.toString()));
                        }
                        it = nameMatches.emplace(entry->oldName, std::move(names)).first;
                    }
                    item.nameMatches = it->second;
                }
            }
            if (input.pool.find(item.type) == input.pool.end()) {
                input.pool[item.type] = pool(item.type);
            }
            return item;
        };
        for (const auto* entry : entries) {
            input.entries.push_back(itemOf(entry));
        }

        std::optional<SolverSiteTimer> ownerTimer(std::in_place, SolverSite::SolveOwner);
        auto outcomes = Data::solveOwner(input);
        // A piece followed onto the one face left, whose original isn't found where that face is split
        // again (ops#1606), is solved as what it holds, so that a piece it keeps so isn't lost. The
        // owner is solved again whole, its references being told apart together. An original that a later
        // solve finds on another element than the first did is no better known than one not found
        std::map<std::size_t, std::string> firstFound;
        for (bool again = !standbys.empty(); again;) {
            again = false;
            for (std::size_t i = 0; i < entries.size() && i < outcomes.size(); ++i) {
                const auto standby = standbys.find(entries[i]);
                if (standby == standbys.end()) {
                    continue;
                }
                if (outcomes[i].status != Data::SolveStatus::Broken
                    && firstFound.emplace(i, outcomes[i].element).first->second
                        == outcomes[i].element) {
                    continue;
                }
                FC_LOG(referenceName(entries[i]->prop)
                       << "[" << entries[i]->index << "]: the original " << entries[i]->oldIndex
                       << " isn't found (" << outcomes[i].evidence << "), solved as what it holds");
                entries[i] = standby->second;
                input.entries[i] = itemOf(entries[i]);
                again = true;
            }
            if (again) {
                input.targetFailed = feature->isError()
                    || std::any_of(entries.begin(), entries.end(), [&](const auto* e) {
                           return passThroughOf(*e) != PassThrough::None;
                       });
                outcomes = Data::solveOwner(input);
            }
        }
        // Whether the entry stands in for its original while that of another reference, which held the
        // same face, was found: the other's piece is taken, so this one may have got what was left
        auto besideFound = [&](const SolverEntry& entry) {
            return entry.standby && std::any_of(entries.begin(), entries.end(), [&](const auto* other) {
                       const auto standby = standbys.find(other);
                       return standby != standbys.end() && standby->second->obj == entry.obj
                           && standby->second->prefix == entry.prefix
                           && standby->second->oldName == entry.oldName;
                   });
        };
        // An attachment or an up-to face held without a warning on the face that is split again
        // (ops#1608). By the rule for what it holds, each such reference of the owner solved so: where
        // every piece gives the consumer one result, its original's pick isn't warned of if it is a
        // piece too and gives that result, nothing being there to look at. A pick that is no piece of
        // the face held is not taken: the reference stays with what that rule gives
        std::set<std::size_t> oneResult;
        std::vector<std::size_t> unproven;
        for (std::size_t i = 0; i < entries.size() && i < outcomes.size(); ++i) {
            const auto standby = standbys.find(entries[i]);
            const auto& outcome = outcomes[i];
            if (standby != standbys.end()
                && entries[i]->policy == PropertyLinkBase::ElementPolicy::Equivalent
                && entries[i]->heldBySource->guess.kind == "equivalent" && input.entries[i].equivalent
                && !outcome.element.empty()
                && (outcome.status == Data::SolveStatus::Guessed
                    || (outcome.status == Data::SolveStatus::Resolved
                        && (outcome.tier >= 2 || !provenPiece(*entries[i], outcome.element))))
                && passThroughOf(*standby->second) == PassThrough::None) {
                unproven.push_back(i);
            }
        }
        if (!unproven.empty()) {
            auto asHeld = input;
            for (std::size_t i = 0; i < entries.size(); ++i) {
                if (const auto standby = standbys.find(entries[i]); standby != standbys.end()) {
                    asHeld.entries[i] = itemOf(standby->second);
                    asHeld.targetFailed = asHeld.targetFailed
                        || passThroughOf(*standby->second) != PassThrough::None;
                }
            }
            const auto held = Data::solveOwner(asHeld);
            for (const std::size_t i : unproven) {
                if (held[i].status != Data::SolveStatus::Resolved || held[i].tier >= 2) {
                    continue;
                }
                const auto* standby = standbys.at(entries[i]);
                if (outcomes[i].element == held[i].element
                    || (Data::lastPieceMarks(plainName(outcomes[i].name), plainName(standby->oldName), {})
                        && input.entries[i].equivalent(held[i].element, outcomes[i].element))) {
                    oneResult.insert(i);
                }
                else {
                    entries[i] = standby;
                    input.entries[i] = std::move(asHeld.entries[i]);
                    outcomes[i] = held[i];
                }
            }
        }
        // Flat faces only, and only as a new break: no guess record, no piece of an expansion, on a
        // target that built, stayed where it was and is no pass-through (ops#1545)
        const auto bySource = solveBySource(
            input,
            entries,
            outcomes,
            aliases,
            [&](const SolverEntry& entry) {
                if (reverse || feature->isError() || entry.kind != SolverEntry::Kind::Missing
                    || entry.oldName.empty() || entry.guessed || wasFollowed(entry) || !entry.guess.empty() || !entry.from.empty() || entry.turned
                    || entry.frame || entry.rigid || indexType(entry.oldIndex) != "Face"
                    || passThroughOf(entry) != PassThrough::None) {
                    return false;
                }
                const auto& saved = entry.oldRecord();
                return saved.isValid() && saved.kind == "Plane" && saved.center;
            },
            [&](const SolverEntry& entry, const std::string& face) {
                // Settled before this solve (a snap-back, a merge): no entry of it any more
                const auto& settled = resolutions[entry.prop];
                const std::string held = entry.prefix + face;
                if (std::any_of(settled.begin(), settled.end(), [&](const SolverResolution& other) {
                        return other.index != entry.index
                            && other.status != SolverResolution::Status::None
                            && (other.shadow.oldName == held
                                || std::any_of(other.pieces.begin(),
                                               other.pieces.end(),
                                               [&held](const auto& piece) {
                                                   return piece.second.oldName == held;
                                               }));
                    })) {
                    return false;
                }
                return onSavedFace(geo,
                                   face,
                                   entry.oldRecord(),
                                   fingerprintOf(face),
                                   diagonal,
                                   tolerances,
                                   continuationDistance);
            }
        );
        // FreeCAD-CH (ops#1597): references on pieces of an edge that has joined hold one whole
        // edge, so where it is cut again they were solved as one, by the whole edge's middle, though
        // each record knows its own piece. Such a guess goes to the one piece that lies where the
        // reference's own was; without one, the reference is lost, with its message
        for (std::size_t i = 0; i < entries.size() && i < outcomes.size(); ++i) {
            const auto& entry = *entries[i];
            const auto& item = input.entries[i];
            auto& outcome = outcomes[i];
            if (outcome.status != Data::SolveStatus::Guessed || outcome.guessKind != "piece"
                || outcome.candidates.size() != outcome.candidateNames.size()
                || !entry.guess.standsForPiece() || indexType(entry.oldIndex) != "Edge"
                || !item.firstFingerprint.isValid() || item.firstUnknown || entry.frame
                || entry.turned) {
                continue;
            }
            // The original's own name gives the pick, or the record's place is from before the edge
            // moved: nothing better is known than the pick
            if (isOriginalNow(entry, outcome.element)
                || !Data::holdsCentre(item.firstFingerprint,
                                      item.fingerprint,
                                      diagonal,
                                      continuationDistance)) {
                continue;
            }
            const std::string& held = entry.oldName.empty() ? entry.exactName : entry.oldName;
            if (!Data::lastPieceMarks(plainName(entry.guess.origName), plainName(held), {})) {
                continue;  // its original is no piece of the edge held
            }
            std::vector<std::size_t> there;
            for (std::size_t c = 0; c < outcome.candidates.size(); ++c) {
                if (Data::holdsCentre(item.firstFingerprint,
                                      fingerprintOf(outcome.candidates[c]),
                                      diagonal,
                                      continuationDistance)) {
                    there.push_back(c);
                }
            }
            if (there.size() == 1 && there.front() == 0) {
                continue;
            }
            // (never onto a piece that another reference has just returned to by its own name)
            const auto& settled = resolutions[entry.prop];
            const bool taken = there.size() == 1
                && std::any_of(settled.begin(), settled.end(), [&](const SolverResolution& other) {
                       return other.index != entry.index
                           && other.status != SolverResolution::Status::None
                           && other.shadow.oldName
                           == entry.prefix + outcome.candidates[there.front()];
                   });
            const std::string count = std::to_string(outcome.candidates.size());
            if (there.size() == 1 && !taken) {
                const std::size_t c = there.front();
                std::swap(outcome.candidates[0], outcome.candidates[c]);
                std::swap(outcome.candidateNames[0], outcome.candidateNames[c]);
                if (c < outcome.candidateDistances.size()) {
                    std::swap(outcome.candidateDistances[0], outcome.candidateDistances[c]);
                }
                outcome.element = outcome.candidates[0];
                outcome.name = outcome.candidateNames[0];
                outcome.evidence = "guess: the piece where the original was, of " + count + " pieces";
                continue;
            }
            outcome.status = Data::SolveStatus::Broken;
            outcome.element.clear();
            outcome.name.clear();
            outcome.guessKind.clear();
            if (!outcome.candidateRoles.empty()) {
                outcome.candidateRoles.front() = "piece";
            }
            outcome.evidence = "split into " + count + " pieces, "
                + (there.size() > 1 ? "several" : taken ? "another reference's" : "none")
                + " where the original was";
        }
        ownerTimer.reset();
        for (std::size_t i = 0; i < entries.size(); ++i) {
            const auto& entry = *entries[i];
            const auto& outcome = outcomes[i];
            const std::string& oldName = entry.oldName.empty() ? entry.exactName : entry.oldName;
            // Rule PT (ops#549): on a pass-through, whatever the solver picks (tier 0 included)
            // stands only by PT1 (or PT1s): otherwise the entry breaks, its pick listed, and the
            // reference keeps its record. A collapse and a removal are left alone; an expansion's
            // pieces are judged one by one.
            if (const auto rule = passThroughOf(entry); rule != PassThrough::None) {
                std::vector<std::string> picks;
                if (outcome.status == Data::SolveStatus::Exact) {
                    picks.push_back(outcome.element.empty() ? entry.oldIndex : outcome.element);
                }
                else if (outcome.status == Data::SolveStatus::Resolved && !outcome.elements.empty()) {
                    picks = outcome.elements;
                }
                else if ((outcome.status == Data::SolveStatus::Resolved && !outcome.collapsed)
                         || outcome.status == Data::SolveStatus::Guessed) {
                    picks.push_back(outcome.element);
                }
                std::vector<std::string> vetoed;
                for (const auto& pick : picks) {
                    if (!passThroughKeeps(entry, rule, pick)) {
                        vetoed.push_back(pick);
                    }
                }
                if (!vetoed.empty()) {
                    if (entry.kind == SolverEntry::Kind::Exact) {
                        SolverResolution resolution;
                        brokenFor(entry, resolution);
                        resolutions[entry.prop].push_back(resolution);
                    }
                    ReferenceReport::Entry item;
                    item.status = ReferenceReport::Status::Broken;
                    item.tier = outcome.tier;
                    item.evidence = passThroughEvidence(entry, rule);
                    for (const auto& pick : vetoed) {
                        item.candidates.emplace_back(pick, nameAt(pick));
                        item.candidateRoles.emplace_back("pass-through");
                        item.candidateDistances.push_back(std::numeric_limits<double>::quiet_NaN());
                    }
                    FC_LOG(referenceName(entry.prop)
                           << "[" << entry.index << "]: " << oldName << " broken (" << item.evidence
                           << ", candidates: " << joinCandidates(vetoed) << ")");
                    report(entry, std::move(item));
                    continue;
                }
            }
            if (outcome.status == Data::SolveStatus::Exact) {
                if (!outcome.evidence.empty()) {
                    // Kept by its name, with a reason the solver gives (e.g. its own twin sits
                    // at its old place, ops#168).
                    FC_LOG(referenceName(entry.prop) << "[" << entry.index << "]: "
                                                     << outcome.element << " kept ("
                                                     << outcome.evidence << ")");
                    keptBySolver.insert(&entry);
                }
                continue;
            }
            if (outcome.status == Data::SolveStatus::Removed) {
                SolverResolution resolution;
                resolution.status = SolverResolution::Status::Removed;
                resolution.prop = entry.prop;
                resolution.index = entry.index;
                resolutions[entry.prop].push_back(resolution);
                FC_LOG(
                    referenceName(entry.prop) << "[" << entry.index << "]: " << oldName << " removed ("
                                              << outcome.evidence << " to " << outcome.element << ")"
                );
                continue;
            }
            // A guess whose pick the solver finds again as the element the original's name
            // gives (resolved, guessed, or broken with it as the only candidate) has returned to
            // its original: two findings agree. The probe didn't snap it back because an
            // intervening edit changed the original since its fingerprint (a snapshot) was
            // saved. It holds the original plainly, its record and warning gone (ops#138). The
            // name alone can give the piece of the original that kept it (ops#133), and the
            // search can end there when the pick is gone: the element must also hold the
            // original's saved centre (G3's test) and cover all of its saved extent, or it
            // isn't the original returned (the Opus review of fork PR 249, M1; a piece can hold
            // the centre: its verification, finding 1). So a curved face, a B-spline, a vertex
            // or a record without a saved fingerprint never returns: its guess stays. Nor if
            // another reference of the property holds it.
            if (!entry.guess.empty() && entry.guess.kind != "rejected") {
                std::string returned;
                std::string returnedName;
                if ((outcome.status == Data::SolveStatus::Resolved && outcome.elements.empty())
                    || outcome.status == Data::SolveStatus::Guessed) {
                    if (isOriginalNow(entry, outcome.element)) {
                        returned = outcome.element;
                        returnedName = outcome.name;
                    }
                }
                else if (outcome.status == Data::SolveStatus::Broken
                         && outcome.candidates.size() == 1
                         && outcome.candidateNames.size() == 1
                         && isOriginalNow(entry, outcome.candidates.front())) {
                    returned = outcome.candidates.front();
                    returnedName = outcome.candidateNames.front();
                }
                if (!returned.empty()) {
                    const auto saved =
                        Data::ElementFingerprint::fromString(entry.guess.origFingerprint);
                    const auto now = fingerprintOf(returned);
                    if (!Data::holdsCentre(saved, now, diagonal, continuationDistance)
                        || !Data::coversExtent(saved, now, diagonal, continuationDistance)) {
                        FC_LOG(referenceName(entry.prop)
                               << "[" << entry.index << "]: " << returned
                               << ", which the original " << entry.guess.origIndex
                               << "'s name gives, doesn't hold its saved centre and extent: "
                                  "not the original");
                        returned.clear();
                    }
                }
                if (!returned.empty()
                    && std::any_of(entries.begin(), entries.end(), [&](const auto* other) {
                           return other->prop == entry.prop && other->index != entry.index
                               && other->kind == SolverEntry::Kind::Exact
                               && other->obj == entry.obj && other->prefix == entry.prefix
                               && other->oldIndex == returned;
                       })) {
                    // Held already: not settled here. The outcome below names an element the
                    // other reference holds, and rebuildSubList() writes no second sub for it
                    returned.clear();
                }
                if (!returned.empty()) {
                    SolverResolution resolution;
                    resolutionFor(entry, returned, mapForm(returnedName), resolution);
                    resolution.clearFrom = outcome.status == Data::SolveStatus::Resolved
                        && outcome.collapsed;
                    resolutions[entry.prop].push_back(resolution);
                    ReferenceReport::Entry item;
                    item.status = ReferenceReport::Status::Resolved;
                    item.tier = outcome.tier;
                    item.newIndex = returned;
                    item.evidence = "the original's name gives it again";
                    report(entry, std::move(item));
                    FC_LOG(
                        referenceName(entry.prop)
                        << "[" << entry.index << "]: " << oldName << " -> " << returned
                        << " (the original " << entry.guess.origIndex
                        << " is back, changed since it was saved)"
                    );
                    continue;
                }
            }
            if (oneResult.count(i)) {
                // Its original's pick, and every piece gives it the same (ops#1608): the original
                // stays in the silent record, for the next time
                SolverResolution resolution;
                resolutionFor(entry, outcome.element, mapForm(outcome.name), resolution);
                resolution.status = SolverResolution::Status::Guessed;
                resolution.guess = guessRecordFor(entry, "equivalent");
                resolution.keepSecond = true;
                resolutions[entry.prop].push_back(resolution);
                ReferenceReport::Entry item;
                item.status = ReferenceReport::Status::Resolved;
                item.tier = outcome.tier;
                item.newIndex = outcome.element;
                item.evidence = "every piece gives one result";
                report(entry, std::move(item));
                FC_LOG(referenceName(entry.prop)
                       << "[" << entry.index << "]: " << oldName << " -> " << outcome.element << " ("
                       << outcome.evidence << "; every piece gives one result)");
                continue;
            }
            ReferenceReport::Entry item;
            item.evidence = outcome.evidence;
            if (outcome.status == Data::SolveStatus::Resolved && !outcome.elements.empty()) {
                // A continuation or a split, expanded: warned, with a record on every piece
                // (ops#127).
                SolverResolution resolution;
                resolution.status = SolverResolution::Status::Guessed;
                resolution.prop = entry.prop;
                resolution.index = entry.index;
                resolution.from = mapForm(outcome.from);
                resolution.guess =
                    guessRecordFor(entry, outcome.tier == 4 ? "continued" : "expanded");
                // A provisional pick split: the element it held, with its record, so that the
                // pieces merging back give the reference its record again (ops#1468)
                keepHeld(resolution.guess, entry, std::string());
                for (std::size_t p = 0; p < outcome.elements.size(); ++p) {
                    SolverResolution piece;
                    resolutionFor(entry, outcome.elements[p], mapForm(outcome.names[p]), piece);
                    resolution.pieces.emplace_back(piece.sub, piece.shadow);
                    item.pieces.emplace_back(outcome.elements[p], mapForm(outcome.names[p]));
                }
                resolutions[entry.prop].push_back(resolution);
                FC_LOG(
                    referenceName(entry.prop) << "[" << entry.index << "]: " << oldName << " -> "
                                              << joinCandidates(outcome.elements) << " (tier "
                                              << outcome.tier << ", " << outcome.evidence << ")"
                );
                item.status = ReferenceReport::Status::Expanded;
                item.kind = resolution.guess.kind;
                item.tier = outcome.tier;
                item.newIndex = outcome.element;
            }
            else if (outcome.status == Data::SolveStatus::Resolved) {
                SolverResolution resolution;
                resolutionFor(entry, outcome.element, mapForm(outcome.name), resolution);
                resolution.clearFrom = outcome.collapsed;
                if (bySource.count(i)) {
                    // Found by its source's name (ops#1545): the original stays in a silent record,
                    // and the next solve starts from it
                    resolution.status = SolverResolution::Status::Guessed;
                    resolution.guess = guessRecordFor(entry, sourceGuessKind);
                    resolutions[entry.prop].push_back(resolution);
                    FC_LOG(referenceName(entry.prop)
                           << "[" << entry.index << "]: " << oldName << " -> " << outcome.element
                           << " (" << outcome.evidence << ")");
                    item.status = ReferenceReport::Status::Resolved;
                    item.tier = outcome.tier;
                    item.newIndex = outcome.element;
                    report(entry, std::move(item));
                    continue;
                }
                if (outcome.keptByName && entry.guess.kind == "moved"
                    && entry.guess.origName == entry.exactName && !entry.turned && !entry.frame) {
                    // A lone crossing kept by its name and moved back where it was saved (ops#1497):
                    // the pick refreshed the reference's fingerprint, so the set-back is a move for
                    // the solver, and the original's name gives the element held, so no probe ran
                    // for it. The element agreeing with the original's fingerprint, the reference
                    // holds it plainly: no record, no warning, nothing reported, as if never moved.
                    const auto original =
                        recordOf(entry,
                                 Data::ElementFingerprint::fromString(entry.guess.origFingerprint),
                                 tolerances.angle);
                    const auto now = fingerprintOf(outcome.element);
                    if (original.isValid() && now.isValid()
                        && fingerprintsAgree(original, now, diagonal)) {
                        resolutions[entry.prop].push_back(resolution);
                        FC_LOG(referenceName(entry.prop)
                               << "[" << entry.index << "]: " << oldName << " -> "
                               << outcome.element << " (the original as saved, its record dropped)");
                        continue;
                    }
                }
                // Solved as the original it was held for on the one face left (ops#1606)
                const bool followed = wasFollowed(entry);
                // A pocket's far corner held without a word since the pocket went through (ops#1563):
                // a vertex gets an `equivalent` record nowhere else
                const bool farCorner = entry.guess.kind == "equivalent"
                    && !entry.guess.origName.empty() && indexType(entry.oldIndex) == "Vertex";
                if (outcome.keptByName && outcome.onlyCrossing && (entry.guess.empty() || farCorner)
                    && !entry.storedIndex.empty() && !entry.turned && !entry.frame
                    && namesOneInstance(feature)) {
                    // The only crossing geometry allows (ops#1497): held plainly, as a lone element
                    // that moved is. Not a reference with a record, whose warning is about an earlier
                    // pick, nor one stored missing (no stored index): it doesn't heal without a word.
                    // Nor one where another instance may take the name (namesOneInstance()).
                    // The silent record of a far corner stays, for the way back to the old depth
                    if (farCorner) {
                        resolution.status = SolverResolution::Status::Guessed;
                        resolution.guess = entry.guess;
                    }
                    resolutions[entry.prop].push_back(resolution);
                    FC_LOG(referenceName(entry.prop)
                           << "[" << entry.index << "]: " << oldName << " -> " << outcome.element
                           << " (" << outcome.evidence << "; a straight edge through a plane)");
                    continue;
                }
                if (outcome.keptByName) {
                    // A moved lone crossing kept by its name (ops#1497): warned, with a record of
                    // its own kind, the original's (the first move's) kept
                    resolution.status = SolverResolution::Status::Guessed;
                    resolution.guess = guessRecordFor(entry, "moved");
                    keepHeld(resolution.guess, entry, outcome.element);
                    item.kind = resolution.guess.kind;
                }
                else if (outcome.farEndAlone && !reverse && entry.guess.empty() && entry.lostNow
                         && !entry.turned && !entry.frame) {
                    // A pocket's far corner or edge, the pocket now deeper than its plate
                    // (ops#1563): place and source agree, so there is nothing to look at. The
                    // record is silent and keeps the original, for the way back to the old depth;
                    // the next solve starts from the element held, so it follows later moves. Not a
                    // reference with a record or one stored missing: the user was told of those,
                    // and they don't heal without a word (ops#621).
                    resolution.status = SolverResolution::Status::Guessed;
                    resolution.guess = guessRecordFor(entry, "equivalent");
                    resolutions[entry.prop].push_back(resolution);
                    FC_LOG(referenceName(entry.prop)
                           << "[" << entry.index << "]: " << oldName << " -> " << outcome.element
                           << " (" << outcome.evidence << ", the only one of its source)");
                    continue;
                }
                else if (outcome.tier >= 2) {
                    // Resolved by geometry: warned, with a record and the other candidates
                    // (ops#127).
                    resolution.status = SolverResolution::Status::Guessed;
                    resolution.guess =
                        guessRecordFor(entry, outcome.tier == 2 ? "tier2" : "tier3");
                    keepHeld(resolution.guess, entry, outcome.element);
                    for (std::size_t c = 0; c < outcome.candidates.size(); ++c) {
                        GuessRecord::Alternative alternative;
                        alternative.index = outcome.candidates[c];
                        if (c < outcome.candidateRoles.size()) {
                            alternative.role = outcome.candidateRoles[c];
                        }
                        if (c < outcome.candidateDistances.size()) {
                            alternative.distance = outcome.candidateDistances[c];
                        }
                        resolution.guess.alternatives.push_back(std::move(alternative));
                    }
                    item.kind = resolution.guess.kind;
                }
                else if (outcome.collapsed && heldBeforeSplit(entry)) {
                    // The pieces of a provisional pick merged back into the element it held
                    // (ops#1468): the reference has the record it had there again
                    resolution.status = SolverResolution::Status::Guessed;
                    resolution.guess = entry.guess.restoredAt(0);
                    item.kind = resolution.guess.kind;
                }
                else if (!entry.guess.empty() && !outcome.collapsed
                         && entry.guess.kind != "rejected") {
                    // A provisional pick followed to its element's next form keeps its record
                    // and its warning: structure followed the pick, not the original. (A
                    // rejected one that structure resolves to another element is resolved.)
                    resolution.status = SolverResolution::Status::Guessed;
                    resolution.guess = entry.guess;
                    if (entry.guess.kind == "equivalent" && !outcome.lastPiece
                        && !outcome.equivalentPieces && besideFound(entry)) {
                        resolution.guess.kind = "rejoin";  // no silent record for it (ops#1606)
                    }
                    item.kind = resolution.guess.kind;
                }
                else if (outcome.equivalentPieces && entry.guess.empty()
                         && (!followed || provenPiece(entry, outcome.element))
                         && isAttachmentSupport(entry)) {
                    // A piece standing for pieces that give the consumer one result (an
                    // attachment kept on a face a later feature split, SW20): it holds the
                    // piece, and a silent record of the whole element, so that the probe
                    // returns it there once the split goes and the old name gives the whole
                    // element again, its fingerprint agreeing (Onshape's SW20 (3)). Only an
                    // attachment: an up-to face needs no way back (any piece gives the same
                    // extent, and the whole face does too).
                    resolution.status = SolverResolution::Status::Guessed;
                    resolution.guess = guessRecordFor(entry, "equivalent");
                }
                else if (outcome.lastPiece && entry.guess.empty()) {
                    // The one face left of a split face, which is the old piece or holds it
                    // (ops#1568): a silent record of the piece, for the way back and for asking
                    // again which piece is left. One warned of before stays so (ops#1606)
                    const bool warned = followed && entry.heldBySource->guess.kind != "equivalent";
                    resolution.status = SolverResolution::Status::Guessed;
                    resolution.guess = guessRecordFor(entry, warned ? "rejoin" : "equivalent");
                    if (warned) {
                        item.kind = resolution.guess.kind;
                    }
                }
                else if (followed && !provenPiece(entry, outcome.element)) {
                    // The face held since was split again, and the original's name picked the piece
                    // that shares the most edges with it (ops#1606): warned
                    resolution.status = SolverResolution::Status::Guessed;
                    resolution.guess = guessRecordFor(entry, "tier2");
                    item.kind = resolution.guess.kind;
                }
                resolution.keepSecond = outcome.lastPiece || onLastPiece(entry) || followed;
                resolutions[entry.prop].push_back(resolution);
                FC_LOG(
                    referenceName(entry.prop)
                    << "[" << entry.index << "]: " << oldName << " -> " << outcome.element
                    << " (tier " << outcome.tier << ", " << outcome.evidence << ")"
                );
                item.status = ReferenceReport::Status::Resolved;
                item.tier = outcome.tier;
                item.newIndex = outcome.element;
            }
            else if (outcome.status == Data::SolveStatus::Guessed) {
                // A guess rule's pick (ops#127, N2 section 5): warned, with a record whose
                // alternatives are the other elements the rule chose among
                SolverResolution resolution;
                resolutionFor(entry, outcome.element, mapForm(outcome.name), resolution);
                resolution.status = SolverResolution::Status::Guessed;
                resolution.guess = guessRecordFor(entry, outcome.guessKind.c_str());
                resolution.keepSecond = outcome.lastPiece || wasFollowed(entry);
                keepHeld(resolution.guess, entry, outcome.element);
                for (std::size_t c = 1; c < outcome.candidates.size(); ++c) {
                    GuessRecord::Alternative alternative;
                    alternative.index = outcome.candidates[c];
                    if (c < outcome.candidateRoles.size()) {
                        alternative.role = outcome.candidateRoles[c];
                    }
                    if (c < outcome.candidateDistances.size()) {
                        alternative.distance = outcome.candidateDistances[c];
                    }
                    resolution.guess.alternatives.push_back(std::move(alternative));
                }
                resolutions[entry.prop].push_back(resolution);
                item.status = ReferenceReport::Status::Guessed;
                item.kind = outcome.guessKind;
                item.tier = outcome.tier;
                item.newIndex = outcome.element;
                for (std::size_t c = 0; c < outcome.candidates.size(); ++c) {
                    item.candidates.emplace_back(outcome.candidates[c],
                                                 mapForm(outcome.candidateNames[c]));
                }
                item.candidateRoles = outcome.candidateRoles;
                item.candidateDistances = outcome.candidateDistances;
                FC_LOG(
                    referenceName(entry.prop)
                    << "[" << entry.index << "]: " << oldName << " -> " << outcome.element
                    << " (guessed, " << outcome.evidence << ")"
                );
            }
            else {
                if (entry.kind == SolverEntry::Kind::Exact) {
                    // A continuation under One or Equivalent, or a run-past: the exact
                    // reference becomes missing (the owner fails, the fingerprint stays).
                    SolverResolution resolution;
                    brokenFor(entry, resolution);
                    resolutions[entry.prop].push_back(resolution);
                }
                item.status = ReferenceReport::Status::Broken;
                std::string places;  // the elements where a moved one was (ops#105)
                for (std::size_t c = 0; c < outcome.candidates.size(); ++c) {
                    item.candidates.emplace_back(outcome.candidates[c],
                                                 mapForm(outcome.candidateNames[c]));
                    if (c < outcome.candidateRoles.size()
                        && outcome.candidateRoles[c] == "place") {
                        places += (places.empty() ? "" : " and ") + outcome.candidates[c];
                    }
                }
                item.candidateRoles = outcome.candidateRoles;
                item.candidateDistances = outcome.candidateDistances;
                if (!places.empty()) {
                    std::string type = indexType(entry.oldIndex);
                    std::transform(type.begin(), type.end(), type.begin(), [](unsigned char c) {
                        return static_cast<char>(std::tolower(c));
                    });
                    // The evidence's verb: `moved`, or `changed` in place.
                    const char* verb =
                        outcome.evidence.rfind("changed", 0) == 0 ? " changed and " : " moved and ";
                    // A twin nearer the old place than the hit (ops#360, PR 340 round 3)
                    const bool nearer = outcome.evidence.find(" nearer where it was")
                        != std::string::npos;
                    item.headline = "Ambiguous " + type + " reference: " + entry.oldIndex + verb
                        + places
                        + (places.find(" and ") == std::string::npos ? " sits" : " sit")
                        + (nearer ? " nearer where it was" : " where it was");
                }
                FC_LOG(
                    referenceName(entry.prop)
                    << "[" << entry.index << "]: " << oldName << " broken (" << outcome.evidence
                    << (outcome.candidates.empty()
                            ? std::string()
                            : ", candidates: " + joinCandidates(outcome.candidates))
                    << ")"
                );
            }
            report(entry, std::move(item));
        }
        checkEdgeMade();
    }

    for (const auto& owner : owners) {
        settleHeldBySource(owner.second, resolutions);
    }

    // Write back, once per property visited, and rebuild its report for this target.
    SolverSiteTimer writeTimer(SolverSite::WriteBack);
    bool changed = false;
    for (const auto& [prop, touched] : batch.properties) {
        auto& list = resolutions[prop];
        if (list.empty()) {
            list.emplace_back();
        }
        for (auto& resolution : list) {
            resolution.prop = prop;
            resolution.feature = feature;
            resolution.notify = notify;
            resolution.touched = touched;
            changed = changed || touched || resolution.status != SolverResolution::Status::None;
        }
        try {
            prop->applyResolutions(list);
        }
        catch (Base::Exception& e) {
            e.reportException();
            FC_ERR("Failed to update element reference of " << referenceName(prop));
        }
        catch (std::exception& e) {
            FC_ERR("Failed to update element reference of " << referenceName(prop) << ": "
                                                            << e.what());
        }
        // A rebuilt sub list moved the references: the report follows them.
        ReferenceReport::remapEntries(reports[prop], list.front().firstNew, list.front().countNew);
        ReferenceReport::replace(prop, targetName, std::move(reports[prop]));
    }
    return changed;
}

bool leftOfSplitFace(const GuessRecord& guess, const std::string& held)
{
    // (`tier2`: followed before, then found on a piece of the face split again, with a warning)
    if (guess.origName.empty() || indexType(guess.origIndex) != "Face"
        || !(guess.standsForPiece() || guess.kind == "tier2")) {
        return false;
    }
    const auto marks = Data::lastPieceMarks(plainName(guess.origName), plainName(held), {});
    return marks && marks->marks > 0;
}

bool confirmedBySource(DocumentObject* obj, const std::string& sub, const GuessRecord& guess)
{
    if ((guess.kind != "tier2" && guess.kind != "tier3" && guess.kind != "geometric")
        || guess.origName.empty() || guess.origFingerprint.empty()
        || indexType(guess.origIndex) != "Face" || !obj || !obj->isAttachedToDocument()
        || Data::hasMissingElement(sub.c_str())) {
        return false;
    }
    // Coincident twins, a twin bound by its place (reboundInPlace()): a choice by rank or place
    if (std::any_of(guess.alternatives.begin(), guess.alternatives.end(), [](const auto& alternative) {
            return alternative.role == "place" || alternative.role == "renamed";
        })) {
        return false;
    }
    const auto saved = Data::ElementFingerprint::fromString(guess.origFingerprint);
    if (!saved.isValid() || saved.kind != "Plane" || !saved.center) {
        return false;
    }
    ElementNamePair elementName;
    GeoFeature* geo = nullptr;
    const char* element = nullptr;
    if (!GeoFeature::resolveElement(
            obj,
            sub.c_str(),
            elementName,
            false,
            GeoFeature::Normal,
            nullptr,
            &element,
            &geo
        )
        || !geo || !element || !element[0] || indexType(elementName.oldName) != "Face") {
        return false;
    }
    Data::ElementFingerprint now;
    if (!geo->getElementFingerprint(elementName.oldName.c_str(), now)) {
        return false;
    }
    double diagonal = 0.0;
    if (const auto prop = geo->getPropertyOfGeometry()) {
        if (const auto data = prop->getComplexData()) {
            diagonal = data->getBoundBox().CalcDiagonalLength();
        }
    }
    double gap = Data::SolveInput().gap;
    Data::GeometryTolerances tolerances;
    double continuationDistance = Data::SolveInput().continuationDistance;
    readTolerances(gap, tolerances, continuationDistance);
    // The place first, the names after it: they cost a pass over the map
    if (!onSavedFace(geo, elementName.oldName, saved, now, diagonal, tolerances, continuationDistance)) {
        return false;
    }
    const auto aliases = aliasesOf(geo, "Face");
    if (aliases.empty() && saved.source.empty()) {
        return false;
    }
    std::map<std::string, std::string> forms;
    const auto found =
        faceBySource(plainName(guess.origName), saved.source, poolOf(geo, "Face", forms), aliases);
    return found && *found == elementName.oldName;
}

bool reboundInPlace(DocumentObject* obj, const std::string& sub, const GuessRecord& guess)
{
    if ((guess.kind != "tier2" && guess.kind != "tier3") || guess.origFingerprint.empty() || !obj
        || !obj->isAttachedToDocument() || Data::hasMissingElement(sub.c_str())) {
        return false;
    }
    const Data::ElementFingerprint saved = Data::ElementFingerprint::fromString(guess.origFingerprint);
    if (!saved.isValid()) {
        return false;
    }
    // The element the reference holds, in the feature that owns it (as the solver measured it)
    ElementNamePair elementName;
    GeoFeature* geo = nullptr;
    const char* element = nullptr;
    if (!GeoFeature::resolveElement(
            obj,
            sub.c_str(),
            elementName,
            false,
            GeoFeature::Normal,
            nullptr,
            &element,
            &geo
        )
        || !geo || !element || !element[0] || elementName.oldName.empty()
        || GeoFeature::hasMissingElement(elementName.oldName.c_str())) {
        return false;
    }
    double diagonal = 0.0;
    if (auto prop = geo->getPropertyOfGeometry()) {
        if (auto data = prop->getComplexData()) {
            diagonal = data->getBoundBox().CalcDiagonalLength();
        }
    }
    double gap = Data::SolveInput().gap;
    Data::GeometryTolerances tolerances;
    double continuationDistance = Data::SolveInput().continuationDistance;
    readTolerances(gap, tolerances, continuationDistance);
    auto here = [&](const std::string& index) {
        Data::ElementFingerprint now;
        return geo->getElementFingerprint(index.c_str(), now)
            && Data::atSamePlace(saved, now, diagonal, tolerances, continuationDistance);
    };
    if (!here(elementName.oldName)) {
        return false;
    }
    // An index-only reference has no origin to share: never quiet (ops#550 (1), ops#526 D2)
    if (guess.origName.empty()) {
        return false;
    }
    // Another element sat at the saved place beside the pick (ops#1334 fix 3b: coincident twins
    // renamed together, the rank kept by one), or the pick is a source twin bound by its place
    // and sides after its group was renamed (ops#1464, role `renamed`): never quiet
    if (std::any_of(guess.alternatives.begin(), guess.alternatives.end(), [](const auto& alternative) {
            return alternative.role == "place" || alternative.role == "renamed";
        })) {
        return false;
    }
    // Never quiet for the original's twin, nor for an element of another origin (ops#503 D1:
    // the twin-pick rule, XP's source condition), judged from the names as the solver judged
    // them
    {
        std::vector<std::string> names;
        if (const auto prop = geo->getPropertyOfGeometry()) {
            if (const auto data = prop->getComplexData()) {
                // the map's entries, as poolOf() reads them (F4)
                Data::IndexedName indexed(elementName.oldName.c_str());
                if (indexed) {
                    for (const auto& mapped : data->getElementMap()) {
                        if (mapped.index == indexed) {
                            names.push_back(plainName(mapped.name.toString()));
                        }
                    }
                }
            }
        }
        const std::string oldName = plainName(guess.origName);
        const bool sameMaker = solverParameters()->GetBool("Tier1SameMaker", true);
        if (!Data::mayBeQuietAtPlace(names, oldName, sameMaker)) {
            return false;
        }
        // T1''s test: an element that lost the old name's sources is quiet only when the record
        // says it is the element drawn again there (ops#526 D2, placeVerdict(): its sides the
        // old element's, every source it doesn't share new to a sketch the target was built
        // from); a sibling moved onto the place, a record without the marks, or one taken after
        // an index-made old element's object left the model (SourceGone), is never quiet
        // (PLAN decisions 155 and 165). Judged on the record the solver judged (the guess's
        // snapshot), never on a refreshed one. The solver's own form of the test also exempts
        // tier 1's ancestry and IDX survivors; this one doesn't, which can only warn where the
        // solver would have kept the quieter level.
        if (solverParameters()->GetBool("Tier1SameSource", true)) {
            const bool lost = Data::lostOldSources(names, oldName);
            Data::ElementFingerprint now;
            const Data::PlaceVerdict verdict = geo->getElementFingerprint(elementName.oldName.c_str(), now)
                ? Data::placeVerdict(saved, now, names, oldName, lost, tolerances)
                : Data::PlaceVerdict::Unjudged;
            if (verdict == Data::PlaceVerdict::OtherSide || verdict == Data::PlaceVerdict::SourceGone
                || (lost && verdict != Data::PlaceVerdict::Quiet)) {
                return false;
            }
        }
    }
    // The only element there: an alternative at the same place makes the pick a choice
    return std::none_of(
        guess.alternatives.begin(),
        guess.alternatives.end(),
        [&](const GuessRecord::Alternative& alternative) {
            return !alternative.index.empty() && alternative.index != elementName.oldName
                && here(alternative.index);
        }
    );
}

std::string twinKeyForTesting(const std::string& name, bool plain)
{
    return twinKey(plain ? plainName(name) : ownSections(name));
}

namespace
{
void mixInto(std::size_t& hash, std::string_view text)
{
    hash ^= std::hash<std::string_view> {}(text) + 0x9e3779b97f4a7c15ULL + (hash << 6) + (hash >> 2);
}

// The fields of one section that Data::isTwinName() requires equal in a pair of names below its
// top level (ElementSolver.cpp sameSectionsUpToOrder() with top false: the reference IDs, the
// iteration tag, the element type, the flags besides ORD and CLS in order, the number of linked
// names, and each linked name the same up to order), mixed into \a hash. The op code, the Index
// and the connected elements are left out: the test lets them differ. Nothing for a section that
// doesn't decode as one.
bool mixSection(std::size_t& hash, std::string_view section, int depth);

/* A digest of \a name below the top level of a twin test: two names that are the same up to
 * order (sameUpToOrder() with top false) have the same digest, so a differing digest rules a
 * pair out and an equal one leaves it to the test. Nothing where a part of the name can't be read
 * (a reference the table doesn't know, a section that doesn't decode as one, an empty name):
 * such a name is tested against every name of its twin key. Kept per reference (a table entry
 * never changes or goes), so each entry is read once (ops#640, R1 of notes/names-bounded.md).
 */
std::optional<std::size_t> orderFreeDigest(const std::string& name, int depth)
{
    constexpr std::size_t limit = 1000000;
    thread_local std::unordered_map<std::string, std::size_t> kept;
    if (depth > 256) {
        return std::nullopt;
    }
    const bool reference =
        name.size() == Data::NameTable::RefLength && name.front() == Data::NameTable::Marker;
    if (reference) {
        if (const auto it = kept.find(name); it != kept.end()) {
            return it->second;
        }
    }
    const std::string own = Data::ownSectionsOf(name);
    if (own.empty() || (reference && own == name)) {
        return std::nullopt;
    }
    const auto sections = Data::NameAncestry::splitSections(own);
    if (sections.empty()) {
        return std::nullopt;
    }
    std::size_t hash = sections.size();
    for (const auto section : sections) {
        if (!mixSection(hash, section, depth)) {
            return std::nullopt;
        }
    }
    if (reference) {
        if (kept.size() >= limit) {
            kept.clear();
        }
        kept.emplace(name, hash);
    }
    return hash;
}

bool mixSection(std::size_t& hash, std::string_view section, int depth)
{
    const Data::DecodedMappedName& decoded =
        Data::MappedName::getDecodedMappedName(std::string(section));
    if (decoded.size() != 1) {
        return false;
    }
    const Data::DecodedMappedSection& x = decoded.front();
    for (const auto& id : x.referenceIDs) {
        mixInto(hash, id);
    }
    mixInto(hash, "|");
    mixInto(hash, x.iterationTag);
    mixInto(hash, std::string_view(&x.elementType, 1));
    for (const auto& flag : x.mapperFlags) {
        if (flag != "ORD" && flag != "CLS") {
            mixInto(hash, flag);
        }
    }
    mixInto(hash, std::to_string(x.linkedNames.size()));
    for (const auto& linked : x.linkedNames) {
        const auto digest = orderFreeDigest(linked, depth + 1);
        if (!digest) {
            return false;
        }
        mixInto(hash, std::to_string(*digest));
    }
    return true;
}

// A name in its own sections at the top level of a twin test: the digests of the linked names
// of each of its sections, which the test requires the same up to order at the top level too
// (twinKey() holds the rest of what it reads there). Nothing where orderFreeDigest() gives none.
std::optional<std::size_t> topLinkedDigest(const std::string& own)
{
    std::size_t hash = 0;
    for (const auto section : Data::NameAncestry::splitSections(own)) {
        const Data::DecodedMappedName& decoded =
            Data::MappedName::getDecodedMappedName(std::string(section));
        if (decoded.size() != 1) {
            return std::nullopt;
        }
        mixInto(hash, std::to_string(decoded.front().linkedNames.size()));
        for (const auto& linked : decoded.front().linkedNames) {
            const auto digest = orderFreeDigest(linked, 1);
            if (!digest) {
                return std::nullopt;
            }
            mixInto(hash, std::to_string(*digest));
        }
    }
    return hash;
}

thread_local int twinIndexDepth = 0;
std::atomic<std::size_t> twinIndexBuilds {0};
thread_local std::map<std::pair<const Data::ComplexGeoData*, std::string>, TwinIndex> twinIndexes;

TwinIndex makeTwinIndex(const Data::ComplexGeoData* data, const char* type)
{
    twinIndexBuilds.fetch_add(1, std::memory_order_relaxed);
    TwinIndex index;
    const auto elements = data->countSubElements(type);
    for (unsigned long i = 1; i <= elements; ++i) {
        const Data::IndexedName indexed(type, static_cast<int>(i));
        for (const auto& mapped : data->getElementMappedNames(indexed)) {
            std::string own = ownSections(mapped.first.toString());
            TwinGroup& group = index[twinKey(own)];
            if (const auto digest = topLinkedDigest(own)) {
                group.byDigest[*digest].emplace_back(static_cast<int>(i), std::move(own));
            }
            else {
                group.loose.emplace_back(static_cast<int>(i), std::move(own));
            }
        }
    }
    return index;
}

// The address of \a data's element map: elementMap() is protected, and reached through a derived
// class's member pointer
const void* elementMapAddress(const Data::ComplexGeoData& data)
{
    struct Access: Data::ComplexGeoData
    {
        static const void* of(const Data::ComplexGeoData& data)
        {
            return (data.*(&Access::elementMap))(false).get();
        }
    };
    return Access::of(data);
}

// The target's twin index the running solve keeps, built at its first use. What a property's own
// TwinIndexScope kept was built again for every property into the target (ops#1303).
const TwinIndex& keptTwinIndex(BatchFingerprints& batch,
                               const GeoFeature* geo,
                               const Data::ComplexGeoData* data,
                               const char* type)
{
    const std::size_t size = data->getElementMapSize();
    const void* map = elementMapAddress(*data);
    auto [it, added] = batch.twins.try_emplace(type);
    KeptTwinIndex& kept = it->second;
    if (added || kept.map != map || kept.size != size) {
        kept.index = makeTwinIndex(data, type);
        kept.map = map;
        kept.size = size;
    }
    else if (batch.verify) {
        TwinIndex fresh = makeTwinIndex(data, type);
        if (fresh != kept.index) {
            FC_ERR("fingerprint shortcuts: the kept twin index of " << geo->getFullName() << "'s "
                                                                    << type << "s differs");
            kept.index = std::move(fresh);
        }
    }
    return kept.index;
}
}  // namespace

struct RunningSolveForTesting::Private
{
    std::map<std::string, Data::ElementFingerprint> measured;
    BatchFingerprintsScope scope;
    explicit Private(const GeoFeature* target)
        : scope(target, &measured)
    {}
};

RunningSolveForTesting::RunningSolveForTesting(const GeoFeature* target)
    : d(std::make_unique<Private>(target))
{}

RunningSolveForTesting::~RunningSolveForTesting() = default;

std::optional<std::size_t> twinDigestForTesting(const std::string& name)
{
    return topLinkedDigest(ownSections(name));
}

std::size_t twinIndexBuildCountForTesting()
{
    return twinIndexBuilds.load(std::memory_order_relaxed);
}

TwinIndexScope::TwinIndexScope()
{
    ++twinIndexDepth;
}

TwinIndexScope::~TwinIndexScope()
{
    if (--twinIndexDepth == 0) {
        twinIndexes.clear();
    }
}

bool elementTwinCentroid(const GeoFeature* geo, const char* element, Base::Vector3d& centroid, int& count)
{
    count = 0;
    const PropertyComplexGeoData* prop = geo ? geo->getPropertyOfGeometry() : nullptr;
    const Data::ComplexGeoData* data = prop ? prop->getComplexData() : nullptr;
    if (!data || !element || !element[0]) {
        return false;
    }
    Data::IndexedName indexed(element);
    if (!indexed) {
        return false;
    }
    // The element's names with their own sections in full and the names they embed as the map
    // holds them (ownSections()): Data::isTwinName() and Data::isOrderKeyedName() read a
    // reference as its content and answer as for the plain forms the solver sees (poolOf()),
    // without building them
    std::vector<std::string> names;
    for (const auto& mapped : data->getElementMappedNames(indexed)) {
        names.push_back(ownSections(mapped.first.toString()));
    }
    if (names.empty()) {
        return false;
    }
    // Its twins: the elements of its type with a name that is one of these up to an order key
    // (Data::isTwinName(), ops#503 D1: the bare-rank crossings of an edge too, which carry no
    // ORD flag, and the survivor of a 2 -> 1 change, which lost it)
    std::vector<std::string> keys;
    for (const auto& name : names) {
        keys.push_back(twinKey(name));
    }
    // Only the elements of its type, each name tested only when it shares the twin key: walking
    // the whole map and decoding every name made creating references about 8.5 times slower on a
    // 372-edge model (PR 379 round 1). The names are each index's own (findAll()), where the
    // solver's pool reads the map's entries (getAll(): a child element's first name): they differ
    // for child-mapped elements only. Reading the pool's way here cost 3 times more again (round
    // 3), and no model was found where the difference decides; a count that differs is a trade
    // (loud), the ORD pieces' desync D3's (round 2's cloud review, F4).
    // The names of its type by twin key (makeTwinIndex()), kept by the running solve for its own
    // target (ops#1303), else while a TwinIndexScope lives: each reference of a list tests only
    // the names that share a key with one of its own
    TwinIndex local;
    const TwinIndex* byKey = &local;
    if (auto batch = batchOf(geo)) {
        byKey = &keptTwinIndex(*batch, geo, data, indexed.getType());
    }
    else if (twinIndexDepth > 0) {
        const auto slot = std::make_pair(data, std::string(indexed.getType()));
        auto it = twinIndexes.find(slot);
        if (it == twinIndexes.end()) {
            it = twinIndexes.emplace(slot, makeTwinIndex(data, indexed.getType())).first;
        }
        byKey = &it->second;
    }
    else {
        local = makeTwinIndex(data, indexed.getType());
    }
    std::set<int> found;
    const auto test = [&](const std::vector<std::pair<int, std::string>>& entries, std::size_t k) {
        for (const auto& [i, own] : entries) {
            if (i != indexed.getIndex() && found.count(i) == 0 && Data::isTwinName(own, names[k])) {
                found.insert(i);
            }
        }
    };
    for (std::size_t k = 0; k < names.size(); ++k) {
        const auto it = byKey->find(keys[k]);
        if (it == byKey->end()) {
            continue;
        }
        const TwinGroup& group = it->second;
        test(group.loose, k);
        // Only the names whose digest is this name's: another digest rules the pair out
        // (topLinkedDigest()). A name without one is tested against all.
        if (const auto digest = topLinkedDigest(names[k])) {
            if (const auto same = group.byDigest.find(*digest); same != group.byDigest.end()) {
                test(same->second, k);
            }
        }
        else {
            for (const auto& [digest, entries] : group.byDigest) {
                test(entries, k);
            }
        }
    }
    std::set<std::string> twins;
    for (const int i : found) {
        twins.insert(Data::IndexedName(indexed.getType(), i).toString());
    }
    if (twins.empty()) {
        // Alone, with a name keyed by its order: one twin, so that the solver tells a later pick
        // of it renumbered from a trade (the twin-pick rule's lone member)
        if (std::any_of(names.begin(), names.end(), [](const std::string& name) {
                return Data::isOrderKeyedName(name);
            })) {
            count = 1;
            return true;
        }
        return false;
    }
    Data::ElementFingerprint own;
    if (!geo->getElementFingerprint(element, own) || !own.center) {
        return false;
    }
    Base::Vector3d sum = *own.center;
    int number = 1;
    for (const auto& index : twins) {
        Data::ElementFingerprint twin;
        if (geo->getElementFingerprint(index.c_str(), twin) && twin.center) {
            sum += *twin.center;
            ++number;
        }
    }
    if (number < 2) {
        return false;
    }
    centroid = sum / static_cast<double>(number);
    count = number;
    return true;
}

namespace
{
// The end faces of \a element as elementEndFaces() measures them; with \a keepBare an end with
// no face but the edge's own (a smooth vertex: the seam splitting a circle) is kept as an empty
// end, so only an edge that can't be measured (none, closed, or over MaxEndFaces) has no ends
// (review c2f34 r1, 4: such an edge holds no saved end and is no rival)
std::vector<std::vector<std::uint64_t>>
measureEndFaces(const GeoFeature* geo, const char* element, bool keepBare)
{
    const PropertyComplexGeoData* prop = geo ? geo->getPropertyOfGeometry() : nullptr;
    const Data::ComplexGeoData* data = prop ? prop->getComplexData() : nullptr;
    std::vector<std::vector<std::string>> faces;
    if (!data || !element || !elementEndFacesFunction || !elementEndFacesFunction(geo, element, faces)
        || faces.size() != 2) {
        return {};
    }
    std::vector<std::vector<std::uint64_t>> ends;
    for (const auto& end : faces) {
        std::set<std::uint64_t> digests;
        for (const auto& face : end) {
            const Data::IndexedName indexed(face.c_str());
            for (const auto& mapped : data->getElementMappedNames(indexed)) {
                digests.insert(Data::ElementFingerprint::nameDigest(plainName(mapped.first.toString())));
            }
        }
        if ((digests.empty() && !keepBare) || digests.size() > Data::ElementFingerprint::MaxEndFaces) {
            return {};
        }
        ends.emplace_back(digests.begin(), digests.end());
    }
    return ends;
}
}  // namespace

std::vector<std::vector<std::uint64_t>> elementEndFaces(const GeoFeature* geo, const char* element)
{
    return measureEndFaces(geo, element, false);
}

std::optional<std::vector<std::uint64_t>> elementSoleEdge(const GeoFeature* geo, const char* element)
{
    const PropertyComplexGeoData* prop = geo ? geo->getPropertyOfGeometry() : nullptr;
    const Data::ComplexGeoData* data = prop ? prop->getComplexData() : nullptr;
    if (!data || !element || !elementSoleEdgeFunction) {
        return std::nullopt;
    }
    const auto edgeNames = data->getElementMappedNames(Data::IndexedName(element));
    if (std::none_of(edgeNames.begin(), edgeNames.end(), [](const auto& mapped) {
            return Data::isClosedTwinName(plainName(mapped.first.toString()));
        })) {
        return std::nullopt;
    }
    std::vector<std::string> faces;
    if (!elementSoleEdgeFunction(geo, element, faces) || (!faces.empty() && faces.size() != 2)) {
        return std::nullopt;
    }
    if (faces.empty()) {
        return std::vector<std::uint64_t> {};
    }
    const auto namesOf = [data](int face) {
        std::vector<std::string> names;
        const auto index = Data::IndexedName::fromConst("Face", face);
        for (const auto& mapped : data->getElementMappedNames(index)) {
            names.push_back(plainName(mapped.first.toString()));
        }
        return names;
    };
    // The names of every face, read once, and only for a face with a name that holds an order
    std::vector<std::vector<std::string>> all;
    const auto allNames = [&]() -> const std::vector<std::vector<std::string>>& {
        if (all.empty()) {
            const auto count = data->countSubElements("Face");
            all.resize(count + 1);
            for (std::size_t i = 1; i <= count; ++i) {
                all[i] = namesOf(static_cast<int>(i));
            }
        }
        return all;
    };
    std::vector<std::uint64_t> digests;
    for (const auto& face : faces) {
        const int own = Data::IndexedName(face.c_str()).getIndex();
        if (own < 1) {
            return std::nullopt;
        }
        const auto digest
            = Data::faceDigestWithoutOrder(namesOf(own), allNames, static_cast<std::size_t>(own));
        if (!digest) {
            return std::nullopt;
        }
        digests.push_back(*digest);
    }
    std::sort(digests.begin(), digests.end());
    if (!Data::ElementFingerprint::validSoleEdge(digests)) {
        return std::nullopt;
    }
    return digests;
}

std::optional<Data::ElementFingerprint::Corner> elementCorner(const GeoFeature* geo, const char* element)
{
    std::string vertex = element ? element : "";
    if (!geo || vertex.rfind("Vertex", 0) != 0 || !elementEdgesAtFunction) {
        return std::nullopt;
    }
    // The object that has the vertex's edges, through the objects that only carry it: a binder of a
    // binder too, and no longer than any chain drawn by hand
    constexpr int maxCarriers = 32;
    for (int depth = 0;; ++depth) {
        const PropertyComplexGeoData* prop = geo->getPropertyOfGeometry();
        const Data::ComplexGeoData* data = prop ? prop->getComplexData() : nullptr;
        if (!data || depth > maxCarriers) {
            return std::nullopt;
        }
        const auto names = data->getElementMappedNames(Data::IndexedName(vertex.c_str()));
        if (std::none_of(names.begin(), names.end(), [](const auto& mapped) {
                return Data::isCrossingName(plainName(mapped.first.toString()));
            })) {
            return std::nullopt;
        }
        std::string carried;
        const GeoFeature* from = geo->carriedElement(vertex.c_str(), carried);
        if (!from) {
            break;
        }
        geo = from;
        vertex = carried;
    }
    std::vector<std::pair<std::string, Base::Vector3d>> edges;
    if (!elementEdgesAtFunction(geo, vertex.c_str(), edges) || edges.size() != 3) {
        return std::nullopt;
    }
    const Data::ComplexGeoData* data = geo->getPropertyOfGeometry()->getComplexData();
    std::vector<std::pair<std::uint64_t, Base::Vector3d>> named;
    for (const auto& [edge, direction] : edges) {
        std::optional<std::uint64_t> least;
        for (const auto& mapped : data->getElementMappedNames(Data::IndexedName(edge.c_str()))) {
            const auto digest
                = Data::ElementFingerprint::nameDigest(plainName(mapped.first.toString()));
            least = least ? std::min(*least, digest) : digest;
        }
        if (!least) {
            return std::nullopt;
        }
        named.emplace_back(*least, direction);
    }
    std::sort(named.begin(), named.end(), [](const auto& a, const auto& b) {
        return a.first < b.first;
    });
    // Two alike: a closed edge's two ends, or two edges with one name
    if (named[0].first == named[1].first || named[1].first == named[2].first) {
        return std::nullopt;
    }
    // Flat: a smooth seam's two halves, an edge that touches the face. The sign says nothing there.
    // Computed curves give up to 1e-12 for such a seam, an edge 1e-6 deep in a wall of radius 10 gives
    // 4e-4 (scripts/crossing_seam_noise_1455.py of the ops repository)
    constexpr double flat = 1e-4;
    const double turn = (named[0].second % named[1].second) * named[2].second;
    if (!(std::abs(turn) > flat)) {
        return std::nullopt;
    }
    Data::ElementFingerprint::Corner corner;
    corner.edges = {named[0].first, named[1].first, named[2].first};
    corner.rightHanded = turn > 0.0;
    return corner;
}

std::set<std::uint64_t> faceNameDigests(const GeoFeature* geo)
{
    std::set<std::uint64_t> digests;
    const PropertyComplexGeoData* prop = geo ? geo->getPropertyOfGeometry() : nullptr;
    const Data::ComplexGeoData* data = prop ? prop->getComplexData() : nullptr;
    if (!data) {
        return digests;
    }
    // Each face's own names, as elementEndFaces() reads them
    const auto count = data->countSubElements("Face");
    for (unsigned long i = 1; i <= count; ++i) {
        const Data::IndexedName face("Face", static_cast<int>(i));
        for (const auto& mapped : data->getElementMappedNames(face)) {
            digests.insert(Data::ElementFingerprint::nameDigest(plainName(mapped.first.toString())));
        }
    }
    return digests;
}

bool isPieceAlias(const std::string& alias)
{
    if (alias.find(Data::MAPPER_FLAG_ORPHAN_PIECE) == std::string::npos) {
        return false;
    }
    const Data::DecodedMappedName& sections = Data::MappedName(alias).getDecodedMappedName();
    return std::any_of(sections.begin(), sections.end(), [](const Data::DecodedMappedSection& section) {
        return section.hasMapperFlag(Data::MAPPER_FLAG_ORPHAN_PIECE);
    });
}

std::string elementSourceName(const GeoFeature* geo, const char* element)
{
    const PropertyComplexGeoData* prop = geo ? geo->getPropertyOfGeometry() : nullptr;
    const Data::ComplexGeoData* data = prop ? prop->getComplexData() : nullptr;
    if (!data || !element || !element[0]) {
        return {};
    }
    const Data::IndexedName indexed(element);
    if (!indexed || std::strcmp(indexed.getType(), "Vertex") == 0) {
        return {};
    }
    const std::vector<Data::MappedName> second = data->getElementAliases(indexed);
    if (second.empty()) {
        return {};
    }
    // Two elements with one second name (two copies of a shape in a compound): it says neither
    std::vector<Data::MappedName> others;
    for (const Data::IndexedName& other : data->getAliasedElements()) {
        if (other != indexed) {
            const auto names = data->getElementAliases(other);
            others.insert(others.end(), names.begin(), names.end());
        }
    }
    std::string least;
    for (const Data::MappedName& alias : second) {
        const std::string name = alias.toString();
        if (data->getIndexedName(alias)
            || std::find(others.begin(), others.end(), alias) != others.end()
            || !Data::NameTable::instance().plainWithin(name, Data::ElementFingerprint::MaxSource)) {
            continue;
        }
        const std::string plain = plainName(name);
        if ((!least.empty() && plain >= least) || plain.size() > Data::ElementFingerprint::MaxSource
            || isPieceAlias(plain) || isIndexOnlyName(plain)) {
            continue;
        }
        least = plain;
    }
    return least;
}

int elementCodeSiblings(const GeoFeature* geo, const char* element)
{
    const PropertyComplexGeoData* prop = geo ? geo->getPropertyOfGeometry() : nullptr;
    const Data::ComplexGeoData* data = prop ? prop->getComplexData() : nullptr;
    if (!data || !element || !element[0]) {
        return 0;
    }
    Data::IndexedName indexed(element);
    if (!indexed) {
        return 0;
    }
    // Only a name with an identity code can have code siblings (Data::NameAncestry::isIdentityCode():
    // `FCW`); every other reference costs a substring test of its names
    auto holdsCode = [](const std::string& name) {
        return name.find(";FCW") != std::string::npos;
    };
    std::vector<std::string> names;
    for (const auto& mapped : data->getElementMappedNames(indexed)) {
        std::string plain = plainName(mapped.first.toString());
        if (holdsCode(plain)) {
            names.push_back(std::move(plain));
        }
    }
    if (names.empty()) {
        return 0;
    }
    // The other elements of its type, plain as the solver's pool has them; the first that holds a
    // code sibling of one of its names is enough: the gate asks only whether there is one
    const auto elements = data->countSubElements(indexed.getType());
    for (unsigned long i = 1; i <= elements; ++i) {
        if (static_cast<int>(i) == indexed.getIndex()) {
            continue;
        }
        const Data::IndexedName other(indexed.getType(), static_cast<int>(i));
        for (const auto& mapped : data->getElementMappedNames(other)) {
            const std::string plain = plainName(mapped.first.toString());
            if (holdsCode(plain) && std::any_of(names.begin(), names.end(), [&](const auto& own) {
                    return Data::NameAncestry::isCodeSibling(plain, own);
                })) {
                return 1;
            }
        }
    }
    return 0;
}

bool elementUpToFaces(
    const GeoFeature* geo,
    const char* element,
    const Data::ElementFingerprint& fingerprint,
    std::vector<Data::ElementFingerprint::UpToFace>& faces
)
{
    faces.clear();
    const PropertyComplexGeoData* prop = geo ? geo->getPropertyOfGeometry() : nullptr;
    const Data::ComplexGeoData* data = prop ? prop->getComplexData() : nullptr;
    const auto point = Data::upToPointOf(fingerprint);
    if (!elementUpToFacesFunction || !data || !element || !element[0]
        || (fingerprint.type != 'F' && fingerprint.type != 'E') || !point) {
        return false;
    }
    Data::IndexedName indexed(element);
    if (!indexed) {
        return false;
    }
    // A far piece: a marked projection, as the made-whole rule's old name is (solveOwner()), made
    // by this feature. A later Pad's shape keeps an earlier Pad's pieces under their names, and
    // its own up-to faces aren't theirs (review pr398-r3). The piece's name names the extrusion
    // that made it (ops#524)
    const long tag = namingTagOf(geo);  // FreeCAD-CH ops#654 S2: a step names by its owner
    // Told off the name's own sections (ownSections()): the mark is in a top-level section's
    // fields, and the plain form, the whole history, is built for a marked piece only
    std::string own;
    for (const auto& mapped : data->getElementMappedNames(indexed)) {
        const std::string name = mapped.first.toString();
        if (Data::isMarkedPieceOf(ownSections(name), tag)) {
            own = plainName(name);
            break;
        }
    }
    if (own.empty()) {
        return false;
    }
    // An edge's point must lie on the edge: an arc's centre of mass lies off it, over another
    // plate than the one the arc lies on (review pr398-r3). Can't be told otherwise.
    const double diagonal = std::max(1.0, data->getBoundBox().CalcDiagonalLength());
    if (fingerprint.type == 'E') {
        if (!elementHoldsPointFunction
            || !elementHoldsPointFunction(geo, element, *point, 1e-6 * diagonal)) {
            return false;
        }
    }
    // A face's point, seen along the sweep as the up-to faces are, must lie inside the face: a
    // centre of mass kept for a face with a small hole around it (no inside point) lies in the
    // hole, over another plate (review pr398-r4)
    Base::Vector3d sweep;
    if (fingerprint.type == 'F'
        && (!elementSweepDirectionFunction || !elementHoldsPointAlongFunction
            || !elementSweepDirectionFunction(geo, own.c_str(), sweep) || sweep.Length() <= 0.0
            || !elementHoldsPointAlongFunction(geo, element, *point, sweep.Normalize(), diagonal))) {
        return false;
    }
    return elementUpToFacesFunction(geo, own.c_str(), *point, faces, nullptr);
}

}  // namespace App
