// SPDX-License-Identifier: LGPL-2.1-or-later

#pragma once

#include <FCConfig.h>

#include "ElementFingerprint.h"

#include <cstddef>
#include <cstdint>
#include <deque>
#include <functional>
#include <map>
#include <string>
#include <string_view>
#include <unordered_map>
#include <vector>

namespace Data
{

/** The ancestry of V2 mapped names: the structural evidence of the reference solver (ops#7).
 *
 * A node is a V2 name: a whole name, a prefix of one before a top-level `|`, or a Linked or
 * Connected Name embedded in a section, recursively. A node's ancestor set A*(n) is
 *
 *     {n} + A*(prefix of n) + A*(e) for every name e embedded in n's last section,
 *
 * so it holds n itself, every prefix of n, and every name embedded at any depth in any of n's
 * sections: the closure over the provenance DAG. A split piece `X|...;MOD;...` therefore has X in
 * its set.
 *
 * A pattern instance's copy `X|<tag>;TRF;<k>...` is the exception (ops#91): its prefix X stands for
 * the support's element, and the copy's history is X's history in instance k. So the prefix is
 * the node X in the context of instance k, and so is every node of A*(X) below it: the support's
 * elements and their copies share no ancestor, nor do two instances' copies, also where a name
 * embeds copies (a fusion's face bounded by an edge of each of two overlapping instances).
 *
 * Names are bare mapped names, as an element map stores them: no `;` prefix and no `.Edge1`
 * suffix. Each distinct node string gets a dense key on first sight, valid for the life of the
 * object (one solve), and each node's set is computed once, on its first query, as a sorted
 * vector of keys. Shared subtrees are computed once. The keys depend on the order of the queries,
 * the results never do: every function below answers the same whatever was asked before.
 */
/// How NameAncestry::overlap() measures shared ancestry (tier 1's variants, Task 2 PR 8).
enum class OverlapMeasure
{
    /// The share of the old name's ancestors that the candidate has.
    Plain,
    /// The same, each ancestor weighted by 2^-d, d its shortest depth below the old name (the
    /// name itself 0, its prefix and embedded names 1, ...).
    DepthWeighted,
    /// Plain, with every first section's Reference IDs as leaves of their own, qualified by the
    /// section's tag (`g2v1@<sketch tag>`): a vertex named by `g1v2,g2v1` and one renamed to
    /// `g12v2,g2v1` share `g2v1` (ops#76).
    ReferenceIds,
};

class AppExport NameAncestry
{
public:
    using Key = std::uint32_t;
    /// Sorted, unique keys.
    using KeySet = std::vector<Key>;

    explicit NameAncestry(OverlapMeasure measure = OverlapMeasure::Plain)
        : _measure(measure)
    {}

    /// The key of \a name, interned on first sight.
    Key intern(std::string_view name);
    /// The node string of a key returned by intern() or ancestors().
    const std::string& name(Key key) const;
    /// The number of distinct nodes seen so far.
    std::size_t nodeCount() const
    {
        return _names.size();
    }
    /// The number of nodes whose ancestor set has been computed.
    std::size_t computedCount() const
    {
        return _computed;
    }

    /// A*(name). Empty only for an empty name.
    const KeySet& ancestors(std::string_view name);
    /// A*(name) as node strings, sorted by bytes.
    std::vector<std::string> ancestorNames(std::string_view name);
    /// True if \a ancestor is in A*(name), \a name itself included.
    bool contains(std::string_view name, std::string_view ancestor);
    /// |A*(oldName) ∩ A*(candidate)| / |A*(oldName)|, in [0, 1]; 0 for an empty old name.
    double overlap(std::string_view oldName, std::string_view candidate);

    /// True if the last sections of both names have the same opcode and the same mapper flags
    /// (as sets). False if either name is empty.
    static bool topAgrees(std::string_view oldName, std::string_view candidate);

    /** True if \a name is a split piece of \a oldName: \a oldName followed by one or more
     * sections, each carrying the MOD flag and the element type of \a oldName's last section.
     * A name is not a piece of itself.
     */
    static bool isPieceOf(std::string_view name, std::string_view oldName);

    /** True if \a name is \a oldName made again from pieces of its sources (ops#808): the same
     * sections, but in the first one, which says how the element was made, at least one linked
     * name is a split piece of \a oldName's (isPieceOf()), or is itself made from pieces of it;
     * the other linked names and every other field are equal (the flags and the linked names
     * compared as sets). One exception: where \a oldName was the only element its sources made
     * (no duplicate counter, no connected elements), \a name may carry them: a piece that makes
     * two elements in its place tells them apart so. E.g. a boss's junction edge with a plate's top face,
     * `_;{<top>, <cylinder>};<boss>;FUS;0;E;0;GEN;_`, once a wall inserted before the boss has cut
     * the top in two: `_;{<top>|<split>, <cylinder>};<boss>;FUS;0;E;0;GEN;_`. The same feature
     * made the element in the same way from what is left of the same sources; an edge that runs
     * over two pieces gives one such name per piece. A source that is a profile's face
     * (`_;{<edges>};<sketch>;FAC;0;F;0;LOW;_`, a pad's bottom cap, and inside its top cap's name)
     * may also be the same face of an edited profile (ops#849): the same section, its edges (those
     * of its outer wire that are its own alone) all among the old ones or the old ones all among
     * its own, as after a sketch edge was split in two or two were joined; a profile with an edge
     * replaced by a new one is another face. Faces of one profile share no edge name, so only one
     * can hold all of the old one's edges; a face cut in two by a new line gives two that each
     * hold some, both pieces of it. So
     * an edge a pocket cuts in a pad's top, named after the top and the pocket's side, is still
     * that edge once the pad's sketch has an edge more. Sections after the first must be equal,
     * or \a name's further ones its own split's. A name is not made from pieces of itself, and
     * a plain piece of \a oldName isn't either.
     *
     * With \a keptVertices (ops#852) a sketch's vertex (`{g1v2, g2v1};_;<sketch>;SKT;0;V;0;SRC;_`,
     * named after the edge ends that meet there, its reference IDs) also stands for the old one when it keeps at
     * least one of its edge ends: Sketcher's split leaves the edge's id on the first piece, so
     * the vertex at the old end becomes `{g2v1, g5v2}` without moving. The names alone can't
     * tell that vertex from the split point (`{g1v2, g5v1}`, which keeps the other end), and a
     * corner cut off by a new line leaves the same two names. So each such vertex accepted is
     * added to \a keptVertices (its section), and the caller takes the answer only when every
     * element it finds this way names the same vertices: the usual case, since a pad joins the
     * faces beside a collinear split point and no edge is made there. On false \a keptVertices
     * may hold entries of the failed comparison.
     */
    static bool isMadeFromPiecesOf(
        std::string_view name,
        std::string_view oldName,
        std::vector<std::string>* keptVertices = nullptr
    );

    /** True if \a opCode is an identity code (ops#1334): an op code that carries the identity of
     * one of several elements a maker generates from the same sources, so that two of them differ
     * only in it. Today `FCW<n>_<line>`, a first-contact wall (FirstContactConstruction.cpp): `FCW`
     * followed by a digit. A maker that keys its elements by code later adds its family here.
     */
    static bool isIdentityCode(std::string_view opCode);

    /** True if \a name is a code sibling of \a oldName (ops#1334, notes\solver-code-siblings-1334.md):
     * another element the same maker made from the same sources under another identity code, e.g.
     * the inner wall of a revolution up to a folded face beside the outer wall, or an edge of it.
     * The making sections (the first) are walked down together: the same iteration tag and element
     * type at each level; where the op codes are the same, the same flags, connected elements and
     * reference IDs, and exactly one linked name of each unmatched by the other's (as multisets),
     * the pair walked down; where they differ, both generated (`GEN`) from the same linked names
     * and reference IDs, under two identity codes of one family (isIdentityCode()). Index and
     * duplicate count may differ at every level. \a codes (if given) gets the differing pair of
     * codes, \a name's first. False for equal names and past a depth of 16.
     */
    static bool isCodeSibling(
        std::string_view name,
        std::string_view oldName,
        std::pair<std::string, std::string>* codes = nullptr
    );

    /// The op code of a profile join's section (ops#1149; PartDesign's FeatureExtrude.cpp)
    static constexpr const char* profileJoinOpCode = "PJN";

    /// The op code of the marker a refine appends to one alias of a circle edge it fused from
    /// pieces (ops#1303, Part's OpCodes::RefineFuse; notes\refine-split-pieces-1303-design.md)
    static constexpr const char* refineFuseOpCode = "RFF";

    /** True if \a name is a refine-fused marker alias (ops#1334 fix B): a name of two or more
     * sections whose LAST section has the op code refineFuseOpCode. A later cut appends its own
     * section to every alias, so an RFF section followed by another counts not; nor does a lone
     * RFF section, which no refine writes.
     */
    static bool isRefineFused(std::string_view name);

    /** True if \a name is a piece of a profile join that its pieces left again (ops#1149).
     * \a oldName must be one section (a split of the joined element is isSplitUnjoinedPieceOf()'s).
     * Where it is a join (`_;<piece names>;<tag>;PJN;0;<type>;0;GEN;_`, two or more linked names,
     * each of an element of the join's type, no reference IDs), \a name is one of those piece
     * names, or a join of two or more of them (fewer than all), in every other field the same;
     * otherwise \a name has \a oldName's section with one linked name replaced by such a piece of
     * it (recursively: a pad's rim `_;<join>;<pad>;XTR;0;E;0;PRJ;_` becomes `_;<g1>;<pad>;...`),
     * every other field equal. A name is not an unjoined piece of itself.
     */
    static bool isUnjoinedPieceOf(std::string_view name, std::string_view oldName);

    /** True if \a oldName has further sections (a split of the joined element) and \a name's
     * first section is an unjoined piece of \a oldName's (isUnjoinedPieceOf()), whatever follows:
     * the split's pieces were numbered along the join, \a name's along one piece.
     */
    static bool isSplitUnjoinedPieceOf(std::string_view name, std::string_view oldName);

    /** True if \a name is what \a oldName became when it was joined with others on one curve
     * (ops#1165): \a oldName is an unjoined piece of \a name (isUnjoinedPieceOf() the other way
     * round), so \a name is one section, a profile join holding \a oldName (or a join of some of
     * its pieces), or made from one. A Sketcher split of a rim's line, or a corner straightened.
     */
    static bool isRejoinOf(std::string_view name, std::string_view oldName);

    /** True if \a a and \a b are single sections naming the same element of a source shape by
     * its index (the IDX flag, e.g. `Face6;_;<tag>;MKR;0;F;0;IDX,SRC;_`): equal in every field
     * but the op code, the flags compared as sets. A shape without an element map gives its
     * elements such names, and their op code follows what last touched them (MKR whole, FUS or
     * CUT as a modified face's prefix), so the op code isn't part of the element's identity.
     * A duplicate counter written over the op code (`_2`) is: such a section relates to no
     * other. False for a name that isn't one IDX section.
     */
    static bool sameIndexSource(std::string_view a, std::string_view b);

    /** The IDX section \a name stands for: \a name itself if it is a single IDX section, or its
     * first section if that is an IDX section and \a name is a split piece of it (isPieceOf());
     * otherwise empty. A view into \a name.
     */
    static std::string_view indexSource(std::string_view name);

    /** True if \a name is a split piece of an IDX section of the same source as \a oldName
     * (sameIndexSource()), but under another op code: isPieceOf() up to the op code of the
     * first section. \a oldName must be a single IDX section.
     */
    static bool isIndexPieceOf(std::string_view name, std::string_view oldName);

    /** True if \a name is \a oldName told apart from its twins by connected elements it gained
     * (ops#1471 B2): the same sections, the last one equal but for its connected elements, which
     * \a oldName lacks (and its duplicate counter, which is empty or `0`) and \a name has, its
     * counter unranked. The only element a maker made from its sources (a cut's floor round a
     * boss) that an edit makes two of (the floor now crosses a notch): each piece is named after
     * its own ends. One such name alone is not a piece (a helix's turn 1 against its lone turn,
     * sweeps 16): callers take them as pieces only through areToldApartPieces.
     * Only a split in the last section is seen: a later section added over every element moves
     * the difference into an earlier one, and this is false.
     */
    static bool isToldApartPieceOf(std::string_view name, std::string_view oldName);

    /** True if \a name is a twin of \a oldName: the same sections, the last one equal but for its
     * connected elements and its duplicate counter, \a oldName's own unranked and with none.
     * Every name isToldApartPieceOf is a twin; a ranked twin (counter 1, 2...) is not told apart.
     */
    static bool isTwinOf(std::string_view name, std::string_view oldName);

    /** Of elements' names (one list per element), which elements are \a oldName's pieces told
     * apart (ops#1471 B2, the review's point 7): those whose names are isToldApartPieceOf, only
     * when there are two or more and every element with a twin's name is one of them (a twin
     * left ranked means the maker could not tell them all apart: none is taken). Empty otherwise.
     * Names alone also take twins that are separate elements (two parallel lines a moved notch
     * makes, review pr390-r2gs): the solver takes the pieces only when they lie on one curve of
     * the saved edge's kind.
     */
    static std::vector<std::size_t>
    toldApartPieces(const std::vector<const std::vector<std::string>*>& elementNames, std::string_view oldName);

    /// The top-level sections of \a name, split at every `|` that no `^` escapes. Views into
    /// \a name. An empty name has none.
    static std::vector<std::string_view> splitSections(std::string_view name);

    /** The innermost sources of \a name (ops#127, design note N3 5.1): following the first
     * section's linked names down, the iteration tags of the sections made from no name (reference
     * IDs are geometry IDs, not names), e.g. the tag of the sketch whose geometry (`SKT`, `SRC`,
     * reference ID `g1`) a pad's face comes from. Later sections (a split's MOD, a fusion's) and
     * connected elements (neighbours) are no sources. A line redrawn in its sketch gives the
     * same tag under a new ID; an element of another sketch or feature another tag. Sorted and
     * unique; empty for an empty name.
     */
    static std::vector<std::string> sourceTags(std::string_view name);

    /** The innermost source sections of \a name (ops#168), as sourceTags() finds them, each as
     * its tag, element type and reference IDs: e.g. a pad's top edge (`XTR`, `PRJ`) and its
     * bottom edge (the sketch line verbatim) both give the sketch's line `g2`. Two elements with
     * the same sources are copies of one source geometry (own twins). Sorted and unique; empty
     * for an empty name, or if a source has no tag or no reference ID (unknown).
     */
    static std::vector<std::string> sourceSections(std::string_view name);

    /// How a name's ancestry reaches a node (ops#335).
    enum class Reach
    {
        /// Not at all, or only through the connected elements.
        None,
        /// On a path that passes no projection's embedded names, no `GEN` section and only
        /// nodes of the name's element type: the element itself, an earlier state, a piece.
        SameType,
        /// Outside projections, but every such path passes a node of another type, e.g. an edge
        /// on a face generated from the old edge (`E<F<E`), or a `GEN` section, e.g. a
        /// Thickness's or an offset's copy of a vertex (`V<V (THK)`, ops#358): related, not the
        /// same element.
        Derived,
        /// Only through a projection section's (`PRJ`) embedded names: a far-end partner.
        Projected,
    };

    /** How \a name reaches \a ancestor (ops#335), walking the name's prefixes (in a copy
     * section's context) and embedded names as tier 1 does. SameType wins over Derived, Derived
     * over Projected. A section without an element type leaves a path's type as it is.
     * \a type: the element type of \a name's element ('V', 'E', 'F'), or 0 to take it from the
     * first section with a type, which can mistake a path for SameType when the top section has
     * none (ops#359; solveOwner() passes the pool's type).
     */
    static Reach reaches(std::string_view name, std::string_view ancestor, char type = 0);

    /** The element types of a Derived path from \a name to \a ancestor, e.g. `E<F<E` or
     * `V<V (THK)` (a same-type step through a `GEN` section names its op), for the evidence text;
     * empty if \a name doesn't reach it that way. \a type as for reaches().
     */
    static std::string
    derivedPath(std::string_view name, std::string_view ancestor, char type = 0);

    /** The maker of \a name (ops#167): the iteration tag of its first section, the feature or
     * sketch that made the element. Later sections are what later features did to it. Empty for
     * an empty name or a first section without a tag.
     */
    static std::string makerTag(std::string_view name);

    /** True if \a tag is in \a name's lineage (ops#167): the tag of its first section and,
     * recursively, the tag of every section of every name that section links, i.e. how the
     * element was made. Later sections and connected elements (neighbours) are not followed, as
     * in sourceTags(). False for an empty tag.
     */
    static bool hasLineageTag(std::string_view name, std::string_view tag);

    /** Tier 1's survivors among \a candidates, as indices into it, in increasing order.
     *
     * A candidate survives if its overlap with \a oldName is at least best - \a gap, where best is
     * the highest overlap and is above 0. If some survivors agree with \a oldName on the top
     * section (topAgrees()), those that don't are dropped. No survivors when best is 0.
     *
     * With \a bandTop, the band is measured from the higher of best and \a bandTop (the best of
     * another set the candidates compete with, ops#174). \a best, if given, receives best.
     */
    std::vector<int> structuralSurvivors(
        std::string_view oldName,
        const std::vector<std::string>& candidates,
        double gap,
        double bandTop = 0.0,
        double* best = nullptr
    );

private:
    const KeySet& ancestorsOf(Key key);
    // A Reference ID leaf (OverlapMeasure::ReferenceIds): a node that no name can be, whose set
    // is itself.
    Key internReferenceId(const std::string& id, const std::string& tag);
    // The depth-weighted share (OverlapMeasure::DepthWeighted).
    double weightedOverlap(Key oldKey, const KeySet& candidateSet);

    OverlapMeasure _measure;
    // By key. Deques, so that interning a node keeps the views in _keys and the references to
    // computed sets valid.
    std::deque<std::string> _names;
    std::deque<KeySet> _sets;
    std::deque<std::vector<Key>> _children;  // the prefix and embedded names, once computed
    std::deque<char> _done;  // _sets[key] is computed
    std::unordered_map<std::string_view, Key> _keys;
    std::size_t _computed = 0;
    // Per old name: its ancestors' weights (DepthWeighted), sorted by key, and their sum.
    std::unordered_map<Key, std::pair<std::vector<std::pair<Key, double>>, double>> _weights;
};

/** One owner's references and their surviving candidates, for forcedMatching().
 *
 * Entries are the owner's unresolved references, 0 to entryCount - 1. A candidate is what an
 * entry would resolve to: one element, a piece set (all pieces of a split element, for an
 * expanding reference) or an equivalence group's representative. Its elements are the element
 * IDs it takes, chosen by the caller; two candidates that share an element are never both used.
 *
 * An edge says that a candidate survived for an entry. inAncestry says that the entry's old
 * name is in the candidate's ancestry (NameAncestry::contains()): the evidence that the entry's
 * element became that candidate. A candidate that is in the ancestry of two or more entries
 * (a proven merge) may take any number of those entries together; otherwise it takes at most
 * one entry.
 */
struct AppExport MatchGraph
{
    struct Candidate
    {
        std::vector<int> elements;
    };
    struct Edge
    {
        int entry = 0;
        int candidate = 0;
        bool inAncestry = false;
    };

    int entryCount = 0;
    std::vector<Candidate> candidates;
    std::vector<Edge> edges;

    /// Adds a candidate taking \a elements, and returns its index.
    int addCandidate(std::vector<int> elements);
    void addEdge(int entry, int candidate, bool inAncestry = false);
};

enum class MatchStatus
{
    /// The entry has the same partner in every maximum matching.
    Resolved,
    /// The entry has no candidate.
    NoCandidate,
    /// Maximum matchings disagree on the entry: a different partner, or none.
    Ambiguous,
    /// The entry's component was too large to solve exactly; nothing in it resolves.
    TooLarge,
};

struct AppExport MatchResult
{
    /// Per entry: the candidate it resolves to, or -1.
    std::vector<int> partner;
    std::vector<MatchStatus> status;
};

/** Forced matching: an entry resolves only to the partner it has in every maximum matching.
 *
 * A matching gives each entry at most one candidate, and uses each candidate either for one
 * entry or, for a proven merge, for any number of the entries whose old names are in its
 * ancestry (MatchGraph). Two candidates that share an element are never both used.
 *
 * The graph is split into components (connected through edges and shared elements). A component
 * whose candidates share no elements is solved as a b-matching by augmenting paths: for each edge
 * of one maximum matching, the edge is forced when removing it lowers the maximum. A proven merge
 * is either used as a merge or as a single candidate, and every combination of these modes is
 * tried (at most maxMerges merge candidates per component). A component with shared elements is
 * searched exhaustively, within maxSteps steps. A component over either limit is TooLarge.
 *
 * The result depends only on the graph as a set: not on the order of entries, candidates, edges
 * or elements (the gtests check this under permutations). Bad indices throw Base::ValueError.
 */
AppExport MatchResult forcedMatching(
    const MatchGraph& graph,
    int maxMerges = 10,
    long maxSteps = 1000000
);

/** Groups items that are equivalent under \a equivalent, a symmetric predicate called once per
 * pair (i, j) with i < j.
 *
 * The groups are the connected components of the equivalence graph (a union-find in index
 * order). A tolerance predicate need not be transitive, so a component in which some pair is
 * not equivalent is not a group: its items stay apart, one group each, which keeps them as
 * separate candidates (broken rather than wrong).
 *
 * Each group lists its items' indices sorted by \a names (by bytes, then by index), so its
 * representative, the first, is the item whose name sorts first. Groups are sorted by their
 * representative. For distinct names, the result doesn't depend on the order of the items.
 */
AppExport std::vector<std::vector<int>> groupEquivalent(
    const std::vector<std::string>& names,
    const std::function<bool(int, int)>& equivalent
);

/// What a reference's owner wants when its element became several candidates. Mirrors
/// App::PropertyLinkBase::ElementPolicy, which this file doesn't include.
enum class SolvePolicy
{
    One,
    Expand,
    Equivalent,
};

/// The candidate sources of tier 1 (the NamingSolver/Tier1Source parameter, for PR 8's
/// comparison): ancestry overlap, findSimilarNames, or both.
enum class Tier1Source
{
    Union,
    Overlap,
    Names,
};

/// The geometric check of a partner that tier 1 alone found (Task 2 PR 8, ops#87), for a
/// reference with a saved fingerprint: none, the same element type and kind, or intrinsicAgrees().
enum class Tier1Check
{
    None,
    Kind,
    Intrinsic,
};

/// What tier 1 makes of a candidate that holds the old name only through a node of another
/// element type or a `GEN` section (ops#335, ops#358, the NamingSolver/Tier1Derived parameter):
/// `Place`, geometric evidence
/// (the default; a set of such survivors alone goes to the no-candidate branch, where the place
/// decides); `Ancestry`, in the old name's ancestry, as before ops#335 (for comparison runs).
enum class Tier1Derived
{
    Place,
    Ancestry,
};

/** The tolerances of tiers 2 and 3 (the NamingSolver parameters; conservative starts, changed
 * only on the scorecard's evidence).
 */
struct AppExport GeometryTolerances
{
    /// Tier 2: the largest angle between directions, in radians.
    double angle = 1e-6;
    /// Tier 2: the largest relative difference of radii (and a cone's semi-angle).
    double radius = 1e-6;
    /// Tier 3: d_max, the largest distance of the nearest centre, as a share of the target's
    /// bounding-box diagonal.
    double distance = 0.01;
    /// Tier 3: the second nearest centre must be at least this many times the nearest's
    /// distance away, and at least d_max.
    double gapFactor = 3.0;
    /// Tier 3: the largest relative difference of sizes (area or length).
    double size = 0.01;
    /// atSamePlace(): the largest relative difference of sizes (ops#105).
    double placeSize = 1e-6;
    /// The guess rules' wider tier 3 (ops#127, design note N2 section 5): d_max as a share of
    /// the diagonal, the gap factor and the relative size difference.
    double guessDistance = 0.05;
    double guessGapFactor = 2.0;
    double guessSize = 0.5;
};

/** Tier 2, intrinsic geometry: the same element type and surface or curve kind, directions
 * within \a tolerances.angle (a plane's normal with its sense, an axis or a line's direction
 * either way), and the same number of radii, each within \a tolerances.radius relative.
 * False if either fingerprint is invalid.
 */
AppExport bool intrinsicAgrees(
    const ElementFingerprint& saved,
    const ElementFingerprint& candidate,
    const GeometryTolerances& tolerances
);

/** Tier 3, extrinsic geometry: the one of \a candidates whose centre is nearest \a saved's,
 * within d_max (tolerances.distance times \a diagonal), with every other candidate at least
 * gapFactor times as far and at least d_max away, and with a size within tolerances.size
 * relative. Returns its index in \a candidates, or -1. A candidate without a centre is never
 * chosen; it doesn't count as a competitor either (callers pass tier 2's survivors, which have
 * centres when \a saved has one).
 */
AppExport int extrinsicNearest(
    const ElementFingerprint& saved,
    const std::vector<ElementFingerprint>& candidates,
    double diagonal,
    const GeometryTolerances& tolerances
);

/** The geometric continuation's trigger (Task 2 PR 7): true if \a saved, the fingerprint saved
 * with a reference, is a line edge, or (PR 7b) an arc with its circle's centre, and \a now, its
 * exact element's current fingerprint, lies within it and is shorter by more than ε. A line
 * within a line: the same line within \a tolerances.angle and ε, both ends within the old ends'
 * ε. An arc within an arc: the same circle (axis within the angle; radius, centre and plane
 * within ε), its arc-length extent within the old arc's. ε is \a distance times
 * max(1, \a diagonal). A version-1 circle (no centre) and a nearly full arc aren't located.
 */
AppExport bool hitWithinOldEdge(
    const ElementFingerprint& saved,
    const ElementFingerprint& now,
    double diagonal,
    const GeometryTolerances& tolerances,
    double distance
);

/** The split face's trigger (Task 2 PR 7, Q3 (b)): true if \a saved, the fingerprint saved with
 * a reference, is a plane, and \a now, its exact element's current fingerprint, is a plane in
 * the same plane (planeAgrees()) with an area smaller by more than \a distance relative.
 */
AppExport bool faceWithinOldPlane(
    const ElementFingerprint& saved,
    const ElementFingerprint& now,
    double diagonal,
    const GeometryTolerances& tolerances,
    double distance
);

/** True if \a face is a plane in the plane of \a saved (a plane): its normal within
 * \a tolerances.angle with its sense, its centre within ε of that plane (ε is \a distance times
 * max(1, \a diagonal)).
 */
AppExport bool planeAgrees(
    const ElementFingerprint& saved,
    const ElementFingerprint& face,
    double diagonal,
    const GeometryTolerances& tolerances,
    double distance
);

/** "Sits where it was" (ops#105): true if \a now coincides with \a saved, the fingerprint saved
 * with a reference. The same element type and kind; size, centre, direction and radii present in
 * both or in neither; the direction within \a tolerances.angle (a plane's normal with its sense,
 * an axis or a line's direction either way, as intrinsicAgrees()); radii within
 * \a tolerances.radius relative; the size within \a tolerances.placeSize relative; the centre,
 * and a circle's centre and a plane's extent corners when both have them, within ε (\a distance
 * times max(1, \a diagonal)). These are coincidence tolerances, far tighter than tier 3's: an
 * element 0.1 mm away isn't at the place. False if either fingerprint is invalid.
 */
AppExport bool atSamePlace(
    const ElementFingerprint& saved,
    const ElementFingerprint& now,
    double diagonal,
    const GeometryTolerances& tolerances,
    double distance
);

/** What the edges of the one face left of a split face say of \a piece, a piece of that face's name
 * \a whole (ops#1568). A piece's name lists, in the sections its splits added, the edges that bound
 * it and no other piece: its marks. An edge that stays keeps its name, so the face left says by its
 * edges whether it is that piece.
 */
struct AppExport LastPieceMarks
{
    /// The piece's marks (edges only), and how many of them bound the face now: by name, or as the
    /// edge a dress-up's face was made from (a chamfered rim)
    int marks = 0;
    int held = 0;
    /// Whether a piece of a marked edge bounds the face (a later cut's, `<mark>|...;MOD`)
    bool pieceHeld = false;
    /// Those made by the split face's own maker, which no cutting profile can bring along
    int base = 0;
    int baseHeld = 0;
    /// Of the others of those, how many have a piece that bounds the face
    int basePieces = 0;
    /// How many makers the marks have: two bound the piece on two sides
    int makers = 0;
    /// Whether an edge of the split face's own maker bounds the face now
    bool baseEdge = false;
    /// Whether another edge by a cutting profile that made marks bounds the face now
    bool toolEdge = false;

    /// The face carries all the marks, and they are no single cutting profile's
    bool isPiece() const
    {
        return marks > 0 && held == marks && (base > 0 || makers > 1);
    }
    /// The piece has marks, and the face carries none, whole or in part: it is another piece
    bool isOther() const
    {
        return marks > 0 && held == 0 && !pieceHeld;
    }
    /// All marks are one cutting profile's: a face without them may be the pieces joined
    bool onlyTool() const
    {
        return marks > 0 && base == 0 && makers < 2;
    }
};

/** \a edges: the bounding edges of the face named \a whole now, each with its plain names. Empty
 * if \a piece is no such piece of \a whole: another element type, no split, or a far cap's piece
 * (PRJ), whose marks are the up-to shape's.
 *
 * Of a split edge's piece (ops#1576) only `marks`, `base` and `makers` are told, without \a edges:
 * its marks are the split edge's own corner (`base`) and a face at each end.
 */
AppExport std::optional<LastPieceMarks> lastPieceMarks(
    std::string_view piece,
    std::string_view whole,
    const std::vector<std::vector<std::string>>& edges
);

/** True if a section of \a name carries the ORD flag (ops#360, PR 340): a far cap told apart
 * from its twins only by its place among them, which an edit that moves them all can trade. An
 * exact reference to it that moved goes to solveOwner()'s moved check even with nothing at its
 * old place.
 */
AppExport bool isOrderedName(std::string_view name);

/** True if a section of \a name is a far cap's piece told apart from the other pieces by one face
 * of the up-to shape alone (PRJ and MOD with that mark, a face's section), and none is ordered
 * (ops#386, PR 366 round 2). The marks of an up-to shape without names are its faces' indexes,
 * which a rebuild in another order trades: an exact reference to it that moved goes to
 * solveOwner()'s moved check even with nothing at its old place, which breaks it when it moved
 * off its old centre and another such piece of its projection holds that centre.
 */
AppExport bool isMarkedCapName(std::string_view name);

/** True if a section of \a name is a marked piece of a far edge or far cap (PRJ and MOD with
 * marks), ordered or not (ops#386, PR 366 round 3). An up-to shell without names, rebuilt in
 * another order while the pieces slid onto the next face, gives the name to another piece that
 * no longer overlaps the old one: an exact reference to it that moved goes to solveOwner()'s
 * moved check, which breaks it then.
 *
 * isOrderedName(), isMarkedCapName() and isMarkedPieceName() read top-level sections only (a
 * marked cap's one mark through its own sections): a plain name and its own sections
 * (ownSectionsOf()) give the same answer (ops#640, R1 of notes/names-bounded.md).
 */
AppExport bool isMarkedPieceName(std::string_view name);

/** True if a section of \a name is a marked piece (isMarkedPieceName()) made by the feature
 * whose tag is \a tag (the section's tag, either sign). A later feature's shape keeps an earlier
 * one's far pieces under their names, and only their maker's up-to faces are theirs (ops#522,
 * review pr398-r3). False for tag 0.
 */
AppExport bool isMarkedPieceOf(std::string_view name, long tag);

/** The tag of the feature that made \a name's far piece or far element (ops#524, PLAN decision
 * 182, N2): its first projection's section's (PRJ), marked or not; 0 for none. A later feature of
 * a body passes the piece's name on, so the tag names the extrusion up to the faces. 0 too for a
 * copy of the piece, a copy section (a pattern's or a mirror's instance, a boundary, a second
 * side) after the projection's: the copy's place isn't the one the extrusion made, so no up-to
 * face of the extrusion tells anything about it (review prA1c-r1, PLAN decision 199 (2)).
 */
AppExport long projectionTag(std::string_view name);

/** The point of \a fingerprint whose up-to faces a far piece's fingerprint saves (ops#522, ops#524):
 * a face's inside point, else its centre; an edge's point on it, the middle of its outline (a
 * line's two ends: their middle; a curve's points: the middle one), else its centre. Empty without
 * one. An arc's centre of mass lies off the arc.
 */
AppExport std::optional<Base::Vector3d> upToPointOf(const ElementFingerprint& fingerprint);

/** True if \a name is \a other up to the duplicate counter and not \a other itself: for ordered
 * names (isOrderedName()), twins (ops#360, PR 340 round 5, the fingerprint's twin centroid).
 * With \a copySiblings, also another copy of it by a copy maker of the same kind, or its
 * original (ops#523, decision 157); the twin centroid passes false, as another copy's twins are
 * no twins of this one.
 */
AppExport bool
isCounterSiblingName(std::string_view name, std::string_view other, bool copySiblings = true);

/** The twin test (ops#503 class D, D1): true if \a name is \a other up to an order key and not
 * \a other itself, so that their elements are twins, told apart only by their order among
 * elements made alike, which an edit can change. Up to: the duplicate counter (as
 * isCounterSiblingName(), but a pattern instance's number only inside linked and connected
 * names), the ORD flag at every level, two roles (Data::isRoleValue()) in the Index of the last
 * section or of any section below it, and, until A2 names the ranks, the Index of a counter
 * section: GEN or MOD among its flags, no connected elements, no copy maker's section (TRF, CPY,
 * EXT, MIR), none of UPP, LOW, PRJ and SRC. A hole's two crossings of an edge, `CUT;0;V` and
 * `CUT;1;V`, are twins.
 */
AppExport bool isTwinName(std::string_view name, std::string_view other);

/** True if the last section of \a name says which side of a face an edge goes to (`in` or `out`,
 * Data::isRoleValue()): the name of the vertex where an edge goes through a face.
 */
AppExport bool isCrossingName(std::string_view name);

/** A name as the map holds it (interned) with its own sections in full and the names they embed
 * left as references: its leading reference, the whole name or the prefix of a split piece, is
 * replaced by its content, and a list's reference to the empty name is emptied, as
 * NameTable::toPlain() does at the top level. A plain name is itself. Each section's fields
 * besides its name lists are the plain form's, at the cost of the name's own text instead of its
 * whole history's (ops#640). isTwinName() takes plain names, these, or names as the map holds
 * them, and answers as for their plain forms, reading a reference as its content. That holds
 * for the names the encoder writes: a content ending in the escape character `^` is outside the
 * grammar (no field ends in one), and its plain form would swallow the delimiter after it.
 */
AppExport std::string ownSectionsOf(std::string_view name);

/** True if \a name is keyed by its order (ops#503 class D, D1): a section carries the ORD flag,
 * a duplicate counter or a role, or is a counter section (isTwinName()) with a non-zero Index.
 * An element with such a name and no twin (isTwinName()) is saved as a lone twin (twinCount 1).
 */
AppExport bool isOrderKeyedName(std::string_view name);

/** True if no part of \a name (plain), at any depth, holds an order, a number of its own (a copy's,
 * an Index) or a place in a shape without names (ops#1497's test of a crossing's sources): an edit
 * that trades twins leaves such a name on its element. False for a name that can't be read.
 */
AppExport bool isNameWithoutOrder(std::string_view name);

/** The digest (ElementFingerprint::namesDigest()) of the \a names (plain) of a face that hold no
 * order (isNameWithoutOrder()), or none when they don't tell the face apart. A face merged from
 * several has a name after each of them, and the ones that say which edges bound it can hold an
 * order: those are left out, whichever twin they name (ops#1560). None when every name holds an
 * order. Where a name was left out, \a others gives the names of the shape's faces, those of this
 * face's own index \a own left aside, and it is none too when one of those names is a name kept,
 * goes on from it by anything but a copy, or is its sibling, a piece of the same source told apart
 * by marks where the name kept has none: the face was split, and the name alone doesn't say into
 * which piece. None too when any of these names can't be read (a reference to the name table).
 * \a others isn't asked where no name holds an order.
 */
AppExport std::optional<std::uint64_t> faceDigestWithoutOrder(
    const std::vector<std::string>& names,
    const std::function<const std::vector<std::vector<std::string>>&()>& others,
    std::size_t own
);

/** True if \a name has a section told apart from its twins by its place on a closed edge, counted
 * from the edge's seam (the CLS flag).
 */
AppExport bool isClosedTwinName(std::string_view name);

/** What an element with \a names lacks to come from \a oldName's origin, or nullptr: `source`
 * when none of them shares an innermost source with \a oldName (NameAncestry::sourceTags()),
 * `maker` when, with \a sameMaker, none has \a oldName's maker (NameAncestry::makerTag()) in
 * its lineage. Policy D's test for G2's pick (ops#127, ops#167) and XP's source condition
 * (ops#503 D1).
 */
AppExport const char*
otherOriginOf(const std::vector<std::string>& names, std::string_view oldName, bool sameMaker);

/** Whether a reference to \a oldName that geometry resolved to an element named \a names may be
 * warned at the quieter same-place level when that element sits where the old one was
 * (decision 97 D; App::reboundInPlace() asks it): not when one of \a names is \a oldName's twin
 * (isTwinName(): the twin-pick rule's picks are never quiet, ops#503 D1), nor when the element
 * lacks \a oldName's origin (otherOriginOf(): XP's source condition, I-S6). False for an empty
 * \a oldName: an index-only reference has no origin to share (ops#550 (1), ops#526 D2).
 * App::reboundInPlace() adds T1''s test (lostOldSources()) and placeVerdict().
 */
AppExport bool
mayBeQuietAtPlace(const std::vector<std::string>& names, std::string_view oldName, bool sameMaker);

/** True if \a name is \a oldName with only the size of A2's `<k>of<n>` duplicate counter changed
 * (ops#536, ops#526 D2): the same rank `<k>` among twins whose number changed, e.g. a helix's
 * crossings after a turn more. False when no section carries the counter.
 */
AppExport bool sameRankName(std::string_view name, std::string_view oldName);

/** Coincident twins renamed together (ops#1334 fix 3b): the old element \a oldName, with the
 * record \a saved, was one of a coincident group of `isTwinName` twins (a line in two shells); the
 * build renamed a source in every member alike, so the old name is gone, and the group is whole
 * at the saved place now (\a placeNames, \a placeFingerprints; \a otherNames are the type's other
 * elements). Returns the position in \a placeNames of the one member that kept the old bare
 * duplicate counter, if its sides are the old element's, else -1. The group's size must equal the
 * record's `twinCount` (>= 2) and the saved group must have been coincident (`twinCentroid` within
 * \a eps of the centre). Not for `<k>of<n>`, ORD or CLS twins, nor a role. A bare counter is a
 * collision rank, a tie, so a pick is always warned, never quiet.
 */
AppExport int rankAmongTwins(std::string_view oldName,
                             const ElementFingerprint& saved,
                             const std::vector<const std::vector<std::string>*>& placeNames,
                             const std::vector<const ElementFingerprint*>& placeFingerprints,
                             const std::vector<const std::vector<std::string>*>& otherNames,
                             double eps,
                             double angle);

/// What the record says of a pick at the saved place (placeVerdict(), ops#526 D2).
enum class PlaceVerdict
{
    /// The record can't tell: no marks (saved before D2), or a lost source's object it has no
    /// mark of. The caller does what it did before D2.
    Unjudged,
    /// The element drawn again there: its sides are the record's and every source it doesn't
    /// share with the old name is new, in an object the target was built from (decision 97 Q3).
    Quiet,
    /// None of its unshared sources was there, but one is in an object the target wasn't built
    /// from (policy D's replaced source, I-S6): warned, never quiet.
    Normal,
    /// Its sides aren't the record's: another element of the same size at the same place (the
    /// other edge of a member drawn again beside itself, a hole's other crossing).
    OtherSide,
    /// One of its unshared sources was in the model when the record was taken: a sibling moved
    /// onto the vacated place.
    WasThere,
    /// The old name was made from an index and the record has no mark of its object, the old
    /// element's only source: the record was taken after that object had left the model, so
    /// nothing of the old element survives (policy D): never quiet.
    SourceGone,
    /// FreeCAD-CH ops#1374 (fork PR 646's migration): a vertex whose sides aren't the record's
    /// only because the fillet that made it now mitres a corner the record saw blended. The
    /// corner blend its old name links is gone and at most a picked edge's round took its
    /// place (placeVerdict() given the maker's MakerReplacements: R1-R4 of
    /// `notes\sides-guard-3e-1374.md` section 10.4). Bound with a Warning, never quiet; the
    /// caller checks R5 (alone at the place, no twin).
    MitreReplaced,
};

/** What a fillet replaced in its last build (ops#1374, `notes\sides-guard-3e-1374.md` 10.5): for
 * each base vertex the build mitred, every plain mapped name it has in the fillet's input, and
 * the plain mapped names of the picked edges that meet at it. Transient: rebuilt on every
 * execute, never saved, and valid only for the shape the fillet holds (the hook returns none
 * otherwise).
 */
struct MakerReplacements
{
    struct Vertex
    {
        std::vector<std::string> names;
        std::vector<std::string> edges;
    };
    std::vector<Vertex> vertices;
};

/** The record's verdict on \a pick, an element at \a saved's place named \a names, for a
 * reference to \a oldName (ops#526 D2, `notes\naming-class-D.md` 9.2). First the sides: when
 * both fingerprints have them, they must agree as unordered sets (directions within
 * \a tolerances.angle, `c+`, `c-`, `c0` exactly), or OtherSide. Then, when \a lostSource (T1''s
 * test: the pick lost a source of the old name's maker), the marks: every source section of
 * \a names that \a oldName doesn't share is judged, an ID against its object's mark (above it:
 * new), an object without IDs by whether the record lists it; WasThere if any was there, Normal
 * if none was but one's object isn't listed, Quiet otherwise. Unjudged without marks, without
 * an unshared source to judge, or when a source of the old name's maker has no mark; SourceGone
 * there when \a oldName was made from an index. Without \a lostSource: Unjudged unless the sides
 * disagree. \a why, if given, gets the evidence. Given \a replacements (the old name's maker's
 * MakerReplacements, ops#1374), sides that disagree give MitreReplaced instead of OtherSide when
 * the pick is the old vertex with the corner blend its maker no longer builds swapped out
 * (mitreReplaced(), R1-R4); the caller checks R5.
 */
AppExport PlaceVerdict placeVerdict(
    const ElementFingerprint& saved,
    const ElementFingerprint& pick,
    const std::vector<std::string>& names,
    std::string_view oldName,
    bool lostSource,
    const GeometryTolerances& tolerances,
    std::string* why = nullptr,
    const MakerReplacements* replacements = nullptr
);

/** FreeCAD-CH ops#1385 (`notes\mitre-veto-1385.md`): true if the element a reference to
 * \a oldName (record \a saved) held is one its maker's last build changed or dropped by mitring a
 * corner, as \a map (the maker's MakerReplacements, valid for its shape now: the caller's R1
 * object test) records it. L1: the maker's tag is in the record's marks. L2: the old element was
 * made by the maker from a mitred vertex alone (the corner blend), names such an element in its
 * own section (an edge or vertex of that blend), or was made from one of the picked edges that
 * meet there alone (that edge's round). Never for a name in a copy context. A name test only:
 * the caller asks it only of a reference with nothing at its saved place, and counts a round's
 * (L2c) only where another reference shows that corner's blend (L2a, L2b): a round alone may have
 * moved in a file saved already mitred. \a why, if given, gets the evidence, \a corner the
 * map's vertex, \a blend whether L2a or L2b held.
 */
AppExport bool mitreLost(
    const ElementFingerprint& saved,
    std::string_view oldName,
    const MakerReplacements& map,
    std::string* why = nullptr,
    std::size_t* corner = nullptr,
    bool* blend = nullptr
);

/** T1''s test (ops#173) for an element named \a names: true if it lost one of the sources of
 * what \a oldName's maker made itself (a hole circle's own circle of its sketch, at the
 * reference-ID level), as another circle of the hole's sketch, cut by the same pocket, did. False
 * for a piece of the old element, and when \a oldName has no known sources.
 */
AppExport bool lostOldSources(const std::vector<std::string>& names, std::string_view oldName);

/** A cheap necessary condition for atSamePlace(\a saved, the element's fingerprint), from the
 * element's \a intrinsic part (type, kind, direction, radii and a circle's centre, measured as
 * its fingerprint measures them) and \a anchor, a point of its plane (a plane face), its line (a
 * line edge) or the vertex itself. False only if atSamePlace() would be false: the intrinsic parts
 * disagree (intrinsicAgrees()), the circles' centres are apart by more than ε, or the saved centre
 * lies farther than 2ε from the plane, the line or the vertex (ε as in atSamePlace()).
 */
AppExport bool mayBeAtPlace(
    const ElementFingerprint& saved,
    const ElementFingerprint& intrinsic,
    const std::optional<Base::Vector3d>& anchor,
    double diagonal,
    const GeometryTolerances& tolerances,
    double distance
);

/** Whether the element whose fingerprint is \a piece holds \a saved's centre (G3, N2 5.2): a
 * line on its line within half its length, an arc within its angular half-width, a planar face
 * in its box, each grown by ε = \a continuation × max(1, \a diagonal). False for other kinds, a
 * missing centre or extent, or another type or kind.
 */
AppExport bool holdsCentre(
    const ElementFingerprint& saved,
    const ElementFingerprint& piece,
    double diagonal,
    double continuation
);

/** Whether the element whose fingerprint is \a element covers all of \a saved's extent (ops#138,
 * the Opus verification of fork PR 249 round 1): a line holds both ends of the saved segment on
 * its line, within its length; an arc on the saved arc's circle holds its whole angular range;
 * a planar face's box contains the saved box, and its area is no smaller. Each grown by ε as
 * holdsCentre(). False for other kinds (curved faces, B-splines, vertices), a missing centre or
 * extent, or another type or kind: such an element is never taken as the original returned.
 */
AppExport bool coversExtent(
    const ElementFingerprint& saved,
    const ElementFingerprint& element,
    double diagonal,
    double continuation
);

/** Rule PT's keep (ops#549, PT1 and PT1s): whether a pick \a now, on a target built on a
 * pass-through, may stand for a reference whose record is \a saved. At the saved place
 * (atSamePlace()); or a plane, a line or an arc agreeing with the saved surface or curve
 * (intrinsicAgrees(), and planeAgrees() for a plane) that covers the saved element's extent
 * (coversExtent()) or, if \a within (a suppression switch, PT1s), lies within it. Vertices and
 * other surfaces and curves only at the place. False if either fingerprint is invalid.
 */
AppExport bool passThroughKeeps(
    const ElementFingerprint& saved,
    const ElementFingerprint& now,
    double diagonal,
    const GeometryTolerances& tolerances,
    double continuation,
    bool within
);

/** Rule PS's switch (ops#549): whether the world \a marks were taken in (each object's suppressed
 * flag) differs from \a chain's now, the (ID, suppressed now) of the features a target's shape is
 * built on. A chain feature without a mark counts as not flagged; a flagged object out of the
 * chain doesn't count; an ID marked both flagged and not (two documents' objects) is a switch.
 */
AppExport bool passThroughWorldSwitched(
    const std::vector<ElementFingerprint::Mark>& marks,
    const std::vector<std::pair<long, bool>>& chain
);

/// Where a face lies against an old face's extent (fingerprint version 3, Task 2 PR 8).
enum class ExtentRelation
{
    /// A fingerprint has no extent: nothing is known.
    Unknown,
    /// Within the old face's bounding box (ε): it may be a piece of the old face.
    Inside,
    /// Partly within and partly outside it: a piece of the old face that runs past it, or not.
    Overlapping,
    /// Apart from it, or touching it only: it holds no point of the old face.
    Outside,
};

/** \a face's bounding box against \a saved's, both from version-3 fingerprints, with ε
 * (\a distance times max(1, \a diagonal)). On an axis the boxes are apart when their intervals
 * overlap by less than -ε, or touch (overlap within ε) while both are longer than ε there; a
 * degenerate interval (the normal's axis of an axis-aligned plane) never separates. The line
 * rule's within-the-old-ends test (hitWithinOldEdge()), for faces.
 */
AppExport ExtentRelation faceExtentRelation(
    const ElementFingerprint& saved,
    const ElementFingerprint& face,
    double diagonal,
    double distance
);

/** One owner's references to one target, for solveOwner(): plain data, no document.
 *
 * Names are bare mapped names. Element types are those of the stored index names: `Face`,
 * `Edge`, `Vertex`, or a sketch's `InternalEdge`.
 */
struct AppExport SolveInput
{
    struct Entry
    {
        /// The old mapped name; unused for an exact entry.
        std::string oldName;
        /// The element type of the reference.
        std::string type;
        SolvePolicy policy = SolvePolicy::One;
        /// A list holder's reference whose Expand policy is read as One (ops#525, ops#526 D2):
        /// the person asked for the whole element, so a split breaks with the pieces listed,
        /// never G3's one piece.
        bool listHolder = false;
        /// Under Equivalent, two or more pieces of the old element break the entry even when
        /// they give the consumer one result (an attachment: Onshape's SW19 (a), a sketch and
        /// a mate connector on a face cut in two fail and come back once it is whole again).
        bool piecesBreak = false;
        /// Resolved exactly (tier 0) to exactElement, e.g. `Face3`, whose mapped name is
        /// exactName (the name the reference holds).
        bool exact = false;
        std::string exactElement;
        std::string exactName;
        /// A missing reference's stored index (`Face1` for `?Face1`; empty for an exact
        /// entry): a frame or turn break lists it after the place candidates, role `index`, as
        /// the migration's Missing branch does (ops#1345). An index-only reference has no name
        /// to solve from, and one whose name gives nothing keeps only its index.
        std::string storedIndex;
        /// The target's findSimilarNames() result for oldName, of any type.
        std::vector<std::string> nameMatches;
        /// The fingerprint saved with the reference, before this update; invalid if none (tiers
        /// 2 and 3 then don't run for it, and an exact entry doesn't continue).
        ElementFingerprint fingerprint;
        /// Of a reference that holds a guess, the fingerprint of the element first referenced
        /// (its record's), before the picks since; invalid if none. A border moved in steps is
        /// tested against it as one move is (ops#1455, design C).
        ElementFingerprint firstFingerprint;
        /// The reference holds a guess, but the element first referenced can't be told: its record
        /// has no usable fingerprint, or one taken in another frame. No such border is guessed.
        bool firstUnknown = false;
        /// Equivalent: whether the consumer would get the same result from either of two
        /// elements of the target (index names, e.g. `Face7`). Unset: no two are equivalent.
        std::function<bool(const std::string&, const std::string&)> equivalent;
        /// The bare mapped name the reference named before it was expanded (Task 2 PR 7), or
        /// empty. References with the same scope and `from` are one group.
        std::string from;
        /// Of a piece of an expanded reference, the saved fingerprint of the element named `from`
        /// (its record's); invalid when that can't be told, or its place can't be compared. A piece
        /// another maker made can be longer than that element: missing, it is merged back when
        /// `from` gives the element as it was saved (ops#1584).
        ElementFingerprint fromFingerprint;
        /// An opaque key of the reference's property and sub-object prefix.
        std::string scope;
        /// The reference's position in its property; a collapsing group keeps its lowest.
        int position = 0;
        /// The plain name the reference's record says it was first set on; empty without a record
        std::string firstName;
        /// Elements the user rejected for this reference (ops#127, App::markReferenceBroken()):
        /// never its candidates, at any tier.
        std::vector<std::string> excluded;
        /// The target's frame moved since the record (ops#557, `notes\naming-class-D.md` 10):
        /// the motion that takes the record to the element's old global place in the current
        /// frame (ElementFingerprint::transformed()). Empty: the frame is the same, or unknown.
        std::optional<Base::Placement> frame;
        /// The target's chain moved as one piece with another edit (decision 234,
        /// `notes\naming-class-D.md` 10.11.2): \a fingerprint is the record where the element is
        /// if it went with the part (FOLLOWED), \a oldPlace the record at its old global place
        /// (OLD). solveOwner() reads both.
        struct Turn
        {
            ElementFingerprint oldPlace;
            /// The mapping dropped the record's box (ElementFingerprint::transformed())
            bool oldBoxDropped = false;
            bool followedBoxDropped = false;
            /// The motion, for the evidence
            Base::Placement motion;
            /// False for a record without sources: no followed reading, anything at OLD breaks
            bool followed = true;
        };
        std::optional<Turn> turned;
    };
    /// An element of the target with all its mapped names.
    struct Element
    {
        std::string index;
        std::vector<std::string> names;
    };

    std::vector<Entry> entries;
    /// The target's named elements, by type. The held-generator test (ops#467) reads the pools
    /// of the old name's generators' types, and is off for a generator whose type has none.
    std::map<std::string, std::vector<Element>> pool;
    /// Tier 1's overlap gap (NameAncestry::structuralSurvivors()).
    double gap = 0.25;
    Tier1Source source = Tier1Source::Union;
    OverlapMeasure measure = OverlapMeasure::Plain;
    Tier1Check check = Tier1Check::Intrinsic;
    /// A candidate whose names reach the old name only through a node of another element type
    /// (an edge on a face generated from the old edge: `E<F<E`, ops#335). Under Place it is not
    /// in the old name's ancestry: an element another reference holds exactly isn't admitted
    /// through it, it merges with no other entry, and it gets no T1/T1' exemption. When every
    /// survivor of tier 1's filters is such a candidate (no piece among them), the entry runs
    /// the no-candidate branch (tiers 2 and 3 over the pool, G2 under policy D), and a break
    /// lists them first with the role `derived`. Among other survivors, one is evidence only
    /// when tier 3 (strict or G1) chose it. Ancestry restores the earlier rule.
    Tier1Derived derived = Tier1Derived::Place;
    /// Tiers 2 and 3.
    GeometryTolerances tolerances;
    /// The target's bounding-box diagonal, the scale of tier 3's d_max.
    double diagonal = 0.0;
    /// The target's tag as names write it (decimal), if the target has no element map; empty
    /// otherwise. An entry whose IDX source (NameAncestry::indexSource()) carries this tag
    /// names the target's element by that index, which needs no pool entry (Q5).
    std::string maplessTag;
    /// The current fingerprint of the target's element \a index (e.g. `Face7`); invalid if it
    /// can't be measured. Called at most once per element, only when tiers 2 and 3 run. Unset:
    /// no element has a fingerprint.
    std::function<ElementFingerprint(const std::string& index)> fingerprintOf;
    /// The element \a index's cheap description for mayBeAtPlace(): false if there is none.
    /// Unset: none. The moved-element check fingerprints only the elements it doesn't rule out.
    std::function<bool(const std::string& index,
                       ElementFingerprint& intrinsic,
                       std::optional<Base::Vector3d>& anchor)>
        hintOf;
    /// The faces of the target that the edge or vertex \a index lies on (index names). Unset:
    /// none, so no edge continues and the merged-neighbour test is off.
    std::function<std::vector<std::string>(const std::string& index)> facesOf;
    /// The edges of the target that end at the vertex \a index (index names). Unset: none, so no
    /// moved lone crossing is known to be the only one (SolveOutcome::onlyCrossing).
    std::function<std::vector<std::string>(const std::string& index)> edgesOf;
    /// The end faces of the target's edge \a index now, as a record keeps them
    /// (ElementFingerprint's ends, ops#1472), with an empty end where no other face meets it; empty
    /// when it can't be measured (none, closed, or too many faces). Unset: no edge has any, so no
    /// source twin binds at its place.
    std::function<std::vector<std::vector<std::uint64_t>>(const std::string& index)> endFacesOf;
    /// The target's edge \a index now as a record of a closed edge's piece keeps it
    /// (ElementFingerprint's soleEdge, ops#1560); none when it shares its two faces with another
    /// edge, or the names of one of them don't tell it apart without an order. Unset: no edge has
    /// one, so every moved piece of a closed edge breaks.
    std::function<std::optional<std::vector<std::uint64_t>>(const std::string& index)> soleEdgeOf;
    /// The corner of the target's vertex \a index now, as a record keeps it (ElementFingerprint's
    /// corner, ops#1455); empty when it has none. Unset: no vertex has one.
    std::function<std::optional<ElementFingerprint::Corner>(const std::string& index)> cornerOf;
    /// Whether a face of the target has a name with the digest (ElementFingerprint::nameDigest(),
    /// ops#1472): the record's end faces that survive. Unset: none does.
    std::function<bool(std::uint64_t digest)> holdsFaceDigest;
    /// The target's named faces, for the merged-neighbour and missing-generator tests (ops#446,
    /// ops#454); empty: the tests are off. The missing-generator test also needs the pool of its
    /// generator's type (an edge's for a hole vertex), and is off without it.
    std::vector<Element> faces;
    /// The faces of the target that share an edge with the face \a index (index names). Unset:
    /// none, so no face is split by a coplanar one.
    std::function<std::vector<std::string>(const std::string& index)> neighboursOf;
    /// The edges that bound the face \a index, each with its plain names (ops#1568). Unset: the one
    /// face left of a split face is judged as any other candidate.
    std::function<std::vector<std::vector<std::string>>(const std::string& index)> boundingEdgesOf;
    /// The continuation's distance ε, as a share of max(1, diagonal) (hitWithinOldEdge()).
    double continuationDistance = 1e-7;
    /// The guess rules (ops#127, design note N2 section 5): G1 (a wider tier 3 among structural
    /// survivors) and G3 (the split piece at the saved centre) with \a guess, G2 (a wider tier 3
    /// without structure) with both. Off by default here; the batch sets them from the
    /// NamingSolver parameters.
    bool guess = false;
    bool guessNoStructure = false;
    /// G2 without the same-source test (ops#127, design note N3 5.2): by default the wide pick
    /// is taken only if one of its names shares an innermost source with the old name
    /// (sourceTags(), a line redrawn in the same sketch); with this, any pick is. For comparison
    /// runs.
    bool guessAnySource = false;
    /// The exact place (XP, ops#394): wherever geometry decides (no structural candidate, a tie
    /// among tier 1's survivors, the survivors the merged-neighbour test dropped), the one
    /// element of those tier 2 keeps that lies at the saved place (atSamePlace(): kind,
    /// direction and radii, the size within GeometryTolerances::placeSize, the centre within
    /// the continuation's ε) is the element, however near the second nearest is; two or more
    /// there break the entry as ambiguous (role `place`). Without it, tier 3's gap test decides
    /// alone, and a long board's other edge within d_max breaks a reference found in its place.
    /// The batch sets it from the NamingSolver parameter ExactPlace (default on).
    bool exactPlace = true;
    /// Tier 1 keeps only candidates made by the old element's maker (ops#167): a candidate that
    /// isn't in the old name's ancestry needs the old name's maker (NameAncestry::makerTag())
    /// in the lineage of one of its names (NameAncestry::hasLineageTag()), and so does G2's
    /// pick. Without it, another feature's element that embeds the same face (another hole's
    /// edge on the face both cut) survives tier 1. A continuation's piece (tier 4) needs the
    /// maker as its own, the first section's tag of one of its names (ops#284): there the
    /// lineage isn't enough, since a fillet's end on the old edge's line embeds the face the old
    /// edge bounds. Off for comparison runs only.
    bool sameMaker = true;
    /// Tier 1 keeps only candidates that kept the old element's sources (ops#173): a candidate
    /// that isn't in the old name's ancestry, a piece of it or from its IDX source, and lost one
    /// of the old name's source geometries (for a tag and type of its innermost sources, no
    /// source sharing one of their reference IDs) is no structural candidate. Only known sources
    /// count, and only those of the inputs the old element's maker made itself when it has such
    /// inputs (a hole circle's cylinder, not the block face it cut). A top face keeps
    /// its profile while one line of it remains; another hole cut from the same sketch keeps
    /// the maker but has another circle, and so does a circle redrawn with a new geometry ID;
    /// only geometry tells them apart (tier 3, G2). Off for comparison runs only.
    bool sameSource = true;
    /// The target is in error (a failed feature passing its input through, ops#126): nothing is
    /// guessed against it (N2's never list, N10).
    bool targetFailed = false;
    /// Whether the point lies over the face \a index within the distance: its nearest point on
    /// the face is inside it, not on its boundary (ops#360, PR 340 round 4); or within the
    /// distance of the edge \a index, its ends included (ops#386). Unset: no point lies over any
    /// face or on any edge.
    std::function<bool(const std::string& index, const Base::Vector3d& point, double distance)> holdsPoint;
    /// Whether the line through the point along the unit direction meets the face \a index inside
    /// it, not on its boundary, within the distance of the point (PR 366 round 8): the point seen
    /// along a Pad's sweep lies over the face. A tilted face's nearest point to a point beside it
    /// may still lie inside it. Unset: holdsPoint stands for it.
    std::function<bool(const std::string& index,
                       const Base::Vector3d& point,
                       const Base::Vector3d& along,
                       double distance)>
        holdsPointAlong;
    /// The unit direction the target swept its profile along, either sense (PR 366 round 6): a
    /// Pad's or Pocket's, whose far pieces are seen along it to tell whether one left its old
    /// place. Empty: the old piece's own normal stands for it, and a straight far edge's piece
    /// is seen along its line only.
    std::optional<Base::Vector3d> sweep;
    /// The unit direction the far piece named \a name was swept along, either sense (ops#524, PLAN
    /// decision 182, N2): the extrusion's that made it, which may come before the target (a later
    /// feature passes its pieces on). Empty when there is none. Unset: \a sweep stands for it.
    std::function<std::optional<Base::Vector3d>(const std::string& name)> sweepOf;
    /// The up-to faces that the line along the sweep through the point meets now, as a far
    /// piece's fingerprint saves them, and every up-to face in \a all (ops#522, PLAN decision
    /// 168), for the far piece named \a name (ops#524: its extrusion's up-to faces): false when it
    /// can't be told. Unset: none, so no far cap or edge made whole again takes a piece.
    std::function<bool(const std::string& name,
                       const Base::Vector3d& point,
                       std::vector<ElementFingerprint::UpToFace>& faces,
                       std::vector<ElementFingerprint::UpToFace>& all)>
        upToFacesAt;
    /// The target's own tag (its object's ID), as the sections it makes carry it. The made-whole
    /// rule takes a far piece only when its marked section is the target's (isMarkedPieceOf()):
    /// a later Pad's shape keeps an earlier Pad's far pieces, and upToFacesAt measures the later
    /// Pad's up-to faces (ops#522, review pr398-r3). 0: no piece is the target's.
    long targetTag = 0;

    /// Whether the far piece named \a name, whose point is \a point now, moved within the up-to
    /// face \a saved from the foot saved with it (ops#524, PLAN decisions 182 and 199 (3)): true
    /// when the straight path between them, seen along the sweep, stays inside that one face,
    /// false when it leaves it, empty when that can't be told (App::ElementUpToPathFunction).
    /// Unset: a lone piece that moved alone stands as before.
    std::function<std::optional<bool>(const std::string& name,
                                      const ElementFingerprint::UpToFace& saved,
                                      const Base::Vector3d& point)>
        upToPathInside;
    /// The map of what the object tagged \a makerTag (an old name's maker, either sign)
    /// replaced in its last build, if it is a fillet holding one valid for its shape now
    /// (ops#1374, MakerReplacements); null otherwise. Unset: no map, so no
    /// PlaceVerdict::MitreReplaced.
    std::function<const MakerReplacements*(const std::string& makerTag)> replacementsOf;
};

enum class SolveStatus
{
    /// Resolved by the exact lookup (tier 0), before the solver.
    Exact,
    /// Resolved by the solver.
    Resolved,
    /// Not resolved: the reference stays missing (an exact one becomes missing).
    Broken,
    /// A member of a collapsing group other than the one that stays: the reference goes.
    Removed,
    /// Resolved provisionally by a guess rule (ops#127, design note N2 section 5): the reference
    /// takes the element with a warning and a record of the original (SolveOutcome::guessKind).
    Guessed,
};

struct AppExport SolveOutcome
{
    SolveStatus status = SolveStatus::Broken;
    /// Exact and Resolved: the element, e.g. `Face7`, and its mapped name (the first of its
    /// names by bytes; empty if it has none). Resolved by tier 1: of its names the one that shares
    /// most with the old name (ops#1605).
    std::string element;
    std::string name;
    /// 0 for Exact; for Resolved the tier that decided: 0 (a collapse, the `from` name found
    /// exactly), 1 (structure; an expansion to the pieces), 2 (intrinsic geometry narrowed tier
    /// 1's survivors to one), 3 (extrinsic geometry did, or found the element when tier 1 found
    /// nothing), 4 (the geometric continuation of a tier-0 hit); -1 for Broken.
    int tier = -1;
    /// An expansion (Expand): every element, in index order, with its mapped name; element
    /// and name are the first. Empty otherwise.
    std::vector<std::string> elements;
    std::vector<std::string> names;
    /// The expansion's `from`: the entry's own, or the name it expands.
    std::string from;
    /// Resolved by a collapse: the group's `from` is cleared.
    bool collapsed = false;
    /// Resolved to the representative of pieces of the old element that give the consumer one
    /// result (the Equivalent policy): the batch keeps the way back to the whole element.
    bool equivalentPieces = false;
    /// Resolved to the one face left of a split face, which is the old piece or holds it whole
    /// (ops#1568): the batch keeps the way back to the piece, without a warning. Guessed: that
    /// face may be another piece. Two pieces of one list, joined, both stay in it.
    bool lastPiece = false;
    /// Broken by the last-piece rule (ops#1568): the one face left, which is another piece or can't be
    /// told. No later lookup may take it (ops#1545)
    std::string refused;
    /// Broken: the candidates the user may choose from, pieces first, each part in index order,
    /// with their mapped names (parallel). Resolved by tier 2 or 3 (ops#127): the other
    /// candidates tier 1 found, which the user may prefer to the one geometry chose.
    std::vector<std::string> candidates;
    std::vector<std::string> candidateNames;
    /// Parallel to candidates: why each is one (ops#105): `place` (it sits where the element
    /// was), `name` (the element the reference's name holds), `piece` (a piece of the old
    /// element), `structural` (tier 1's survivor), `geometric` (tiers 2-3 found it), `other
    /// faces` (a survivor the merged-neighbour test dropped, ops#446), `other generator` (one the
    /// missing-generator test dropped, ops#454), `other code` (a code sibling CS dropped,
    /// ops#1334); and its centre's distance from the saved centre,
    /// NaN where unknown.
    std::vector<std::string> candidateRoles;
    std::vector<double> candidateDistances;
    /// The evidence, for the log and the report: overlap and sources, or why it broke.
    std::string evidence;
    /// Guessed: the rule, `nearest` (G1), `geometric` (G2) or `piece` (G3); the candidates
    /// then list the pick first (role `guess`) and the alternatives after it.
    std::string guessKind;
    /// Resolved (tier 4): a moved lone crossing kept by its name, its sides kept (ops#1497). The
    /// batch writes a record of kind `moved`, or none when the element is the original again.
    bool keptByName = false;
    /// With keptByName: geometry allows this crossing alone, a straight edge through a plane, moved
    /// by less than the edges at it are long (ops#1497). The batch holds a reference without a
    /// record plainly then, as Onshape does.
    bool onlyCrossing = false;
    /// Resolved (tier 3): a tool's far end that the cut makes now, at its old place, from its old
    /// source, and no other element comes from that source (ops#1563). Place and source agree, so
    /// the batch holds a reference without a record there without a word, the original in a silent
    /// record.
    bool farEndAlone = false;
};

/** Tiers 0-4 and forced matching for one owner's references to one target (Task 2 PRs 3-7).
 *
 * - Exact entries keep their element, and it leaves the other entries' pools unless one of its
 *   names has the entry's old name in its ancestry (a proven merge, an inAncestry edge). Exact
 *   entries never enter the graph.
 * - Moved (ops#105): an exact entry whose element no longer sits where its saved fingerprint was
 *   (atSamePlace()), while other elements of its type do, is ambiguous: its name says one
 *   element, geometry the others. It breaks under One and Expand, with those elements first
 *   (role `place`) and the named one last (`name`); under Equivalent the hit stands if each of
 *   them gives the consumer the hit's result. Those elements leave the other entries' pools, as
 *   tier-0 elements do. An element that moved with nothing at its old place keeps its reference,
 *   and so does one whose old place only its own twins hold (ops#168): elements with the same
 *   source sections (NameAncestry::sourceSections(), for the name the entry holds and a name of
 *   the other), made in the same copies (pattern instances and boundaries, anywhere in the
 *   lineage), not told apart only by the duplicate counter, and not two pieces of one split
 *   element (NameAncestry::isPieceOf() of their common sections), e.g. a pad's bottom edge where
 *   its top edge was after a lift by the pad's own length. The exact outcome's evidence says so.
 *   Moved with nothing at its old place, an element whose name carries the ORD flag (a far cap
 *   told apart from its twins only by its place among them, ops#360) is ambiguous all the same
 *   when a counter sibling of its name lies as near the saved centre as it or nearer (a tie
 *   within 2 %), and about as far from the twins' centroid as the saved centre (within 20 %): the
 *   twins turned and traded names. Those siblings take role `place`. A move of the
 *   pair or a twin's growth leaves the name standing.
 * - Collapse (PR 7): the entries with the same scope and `from` are a group. When `from` names
 *   an element of the target exactly and every member is exact on that element or missing and
 *   merged back into it (a structural piece of `from`, or saved geometry lying on the element
 *   as it is now), the member with the lowest position resolves to it (tier 0, `collapsed`)
 *   and the others are Removed. Otherwise the members are solved one by one.
 * - Candidates include every element with a structural piece of the old name, whatever tier 1's
 *   filters keep.
 * - Continuation (PR 7, tier 4): an exact `Edge` entry whose saved fingerprint is a line or an
 *   arc that its element now lies strictly within (hitWithinOldEdge()). The other edges of the
 *   type, not held exactly by the owner, that lie on the old edge within its ends and bound a
 *   face the hit bounds (facesOf) are its continuations. Expand takes them (Resolved, every
 *   element); One breaks the entry with the hit and them as candidates; Equivalent keeps the
 *   hit if every continuation is equivalent to it, and breaks otherwise. Such an edge that runs
 *   past the old end, or pieces that overlap, break the entry under every policy. The
 *   continuations taken leave the other entries' pools, as tier-0 elements do.
 * - A split face (PR 7, detected, never taken): an exact planar `Face` entry whose element
 *   still lies in the plane of its saved fingerprint (the normal with its sense, the centre
 *   within ε of the plane) but is smaller. Another planar face of that plane, not held exactly
 *   by the owner, that shares an edge or a neighbouring face with it may be the rest of the old
 *   face: the entry breaks, with both, under One and Expand, and under Equivalent unless every
 *   such face gives the consumer the hit's result. With the old face's extent (PR 8,
 *   faceExtentRelation()), a face outside it is no piece and doesn't count, and one that runs
 *   past it breaks the entry under every policy; without, every such face counts.
 * - Expand (PR 7), with pieces among the candidates: the pieces resolve together, as one graph
 *   node (tier 1, every element); the other survivors don't count.
 * - Missing entries with the same old name, type and policy are solved once and get the same
 *   outcome. Geometry runs for them only if they all hold the same valid fingerprint.
 * - Candidates: the overlap survivors (NameAncestry::structuralSurvivors() over every name of
 *   every pool element of the entry's type) and the name matches of that type, by \a source.
 * - Merged neighbours (ops#446): an edge or vertex named after the faces it lies on (the UPP
 *   flag on its making section, the first, so a trimmed joint too, ops#454; two linked names at
 *   least), when two of those are one face of the target (SolveInput::faces: a face holding
 *   each of the two linked names, or a same-type
 *   descendant of it, NameAncestry::reaches()) or one is held by no face. A candidate fits if it
 *   is in the old name's ancestry, a piece of it or from its IDX source, or lies on two faces at
 *   least, each a holder of a linked name (facesOf): another bend's joint shares one face with
 *   the old one, and its sources, but lies on a third face. When no candidate fits, none counts:
 *   tier 3 at the same place runs among them first, then geometry and the guess rules decide as
 *   for no candidate, and a break lists them last (role `other faces`). When one fits, all stay:
 *   the test never narrows the candidates to a pick.
 * - A renamed neighbour (ops#1540): where that test would drop every candidate of a straight edge
 *   between two faces because no face holds one of them, while one face alone holds the other by its
 *   very name. The lost name was made from the face's edges (LOW) by the operation that named the
 *   edge, and exactly one other face has such a name of that operation with a part of those edges, or
 *   with all of them and more. The one candidate on both faces that lies on the saved line and holds
 *   all of the saved edge (Entry::fingerprint), its faces on the same sides, is the only one that
 *   counts, if its last section agrees with the old name's (NameAncestry::topAgrees()). Only for two
 *   planes at an angle, or two kinds of surface tangent along the edge, which share no second
 *   straight edge (two pieces of one plane can). Not for an ordered twin, a pattern's instance, a
 *   record in another frame or one without both faces' sides.
 * - A missing generator (ops#454): an edge or vertex whose making section carries GEN and links
 *   an edge or vertex L named after its faces (UPP, two linked names at least), e.g. a hole's
 *   vertex where a refined pipe's joint edge enters the hole. When L's faces are armed as for
 *   merged neighbours (two held by one face of the target, or one held by none) and no element
 *   of L's type in SolveInput::pool holds L or a same-type descendant of it, L is gone, and
 *   every candidate but those in the old name's ancestry, its pieces and its IDX source's is
 *   dropped: geometry and the guess rules decide as for no candidate, and a break lists them
 *   last (role `other generator`). Not for names in pattern instances.
 * - A held generator (ops#467): an edge or vertex whose making section carries GEN, for each
 *   name L it links (a face, an edge or a vertex) that an element of L's type in
 *   SolveInput::pool holds, or a same-type descendant of it (a trimmed piece): a candidate fits
 *   L if one of its names has a making section with GEN that links L, a same-type descendant of
 *   L, or another name of an element holding L (a merged face's other leg). The candidates that
 *   don't fit every held L are dropped, except those in the old name's ancestry, its pieces and
 *   its IDX source's: a hole's vertex where a pipe's joint edge entered the hole, the joint
 *   moved off it, isn't the seam vertex on the same hole, which the joint didn't generate.
 *   Geometry and the guess rules decide as for no candidate, and a break lists them last (role
 *   `other generator`). Not for names in pattern instances, nor when a missing generator
 *   dropped them already. A face generator that no face of SolveInput::pool holds (neither its
 *   name nor a same-type descendant of it: a Pad's taper renamed its cap) drops every candidate
 *   that isn't exempt, as a missing generator does (ops#503 D1, the face-generator net).
 * - The twin clause (ops#503 D1): when one candidate is left and one of its names is the old
 *   name's twin (isTwinName()), it is no structural evidence: the entry runs the no-candidate
 *   branch over the whole pool, and the evidence starts `tier 1's one survivor is the old
 *   element's twin (<index>); geometry decides; `. A break lists it (role `structural`).
 * - A merged far-cap piece (ops#360): when exactly one candidate's name is the old name with,
 *   in one marked section (PRJ and MOD), more marks (connected elements) holding all of the old
 *   ones, an edge among them, it is the only candidate, as if the old name were in its
 *   ancestry: the pieces either side of a hole that became the ring around it resolve to the
 *   ring, together. Without such a candidate, the one marked by the old marks' face alone (the
 *   only far cap on it) counts the same if the saved centre lies over it (\a holdsPoint). The
 *   same for a far edge's pieces (ops#386). The far edge or cap made whole again (its section
 *   unmarked: PRJ alone) counts the same, if it is the only one, the saved centre lies on it, and
 *   the up-to faces under the saved point (\a upToFacesAt) are the ones the saved fingerprint
 *   lists, each matched by exactly one, and by no other up-to face anywhere (ops#522, PLAN
 *   decision 168: the same owner, box and area in the owner's frame, normal at the point, and
 *   outer wire's centre). A fingerprint without up-to faces, an up-to
 *   face gone from under the point, or one that can't be told never counts (PR 366 round 9,
 *   decision 152).
 * - The IDX source (Task 2 PR 6): when the old name stands for an IDX section
 *   (NameAncestry::indexSource()), the elements named by a section of the same source under any
 *   op code (NameAncestry::sameIndexSource()), and, for a target without an element map whose
 *   tag the section carries, the target's element of that index (Q5). Those whose intrinsic
 *   geometry agrees with the saved fingerprint (tier 2) replace the other candidates; without
 *   a fingerprint, or if none agrees, they don't count. Split pieces of the old IDX element
 *   under another op code (NameAncestry::isIndexPieceOf()) are pieces like any other.
 * - One: a candidate that is a piece of the old element breaks the entry at once, with the
 *   pieces as candidates.
 * - Equivalent, with pieces among the candidates: when every piece gives the consumer the same
 *   result (Entry::equivalent, for every member), the pieces are one candidate, represented by
 *   the one whose first name sorts first by bytes, and geometry doesn't run; other survivors
 *   don't count. Otherwise the entry breaks, with the pieces as candidates. Without pieces,
 *   Equivalent is One: a gone element's coplanar neighbour gives an attachment the same
 *   placement too (ops#68), so equivalence among unrelated survivors is no evidence.
 * - Several candidates: tier 2 keeps those whose intrinsic geometry agrees with the saved
 *   fingerprint (intrinsicAgrees()), if any do; among several of those, tier 3 keeps the one
 *   extrinsicNearest() chooses, if it chooses one. Geometry only narrows tier 1's survivors,
 *   never replaces them.
 * - No candidates: tiers 2 and 3 run on every pool element of the type (tier-0 elements
 *   excluded), and both must pass: the element extrinsicNearest() chooses among those tier 2
 *   keeps, or nothing ("no candidate").
 * - The exact place (ops#394, SolveInput::exactPlace): before tier 3 decides among several
 *   candidates, among those the merged-neighbour test dropped, or without a candidate, the one
 *   that lies at the saved place (atSamePlace()) is the element (tier 3, evidence `... at the
 *   same place: ...`), whatever lies within the gap; two or more there break the entry
 *   (`ambiguous: N elements at the saved place`, role `place`). One that lacks the old name's
 *   origin (otherOriginOf()) says `at the same place, another source: ...` (ops#503 D1).
 * - The twin-pick rule (ops#503 D1): a single pick of geometry (XP, tier 3, G1, G2, tier 2
 *   among the candidates) one of whose names is the old name's twin (isTwinName()) is judged by
 *   the saved fingerprint's twin count n and the pick's order group now (it and the elements of
 *   the type with a name that is one of its names' twins): n = 1 and the pick alone resolves as
 *   before; n >= 2, as many now, and the pick's offset from their centroid the saved one (within
 *   2 % or 12 degrees, as the moved check's twins) resolves with the clause `; twin renumbered:
 *   <index> at its place among <n>`; anything else, no count saved included, breaks:
 *   `ambiguous: <index> is the old element's twin (<n> twins saved, <m> now)`, the pick first
 *   (role `place` at the saved place, else `geometric`), the twin clause's survivor
 *   (`structural`), then the others nearest first.
 * - The entry then goes into one MatchGraph per owner, one candidate per element, and
 *   forcedMatching() decides.
 * - A partner one of whose names equals the old name up to the duplicate counter of any section
 *   (a pattern sibling) never resolves the entry: broken, with its candidates ("pattern
 *   sibling").
 * - A partner from tier 1 resolves the entry only if one of its names agrees with the old name
 *   on the top section (NameAncestry::topAgrees()), has the old name in its ancestry, comes
 *   from the IDX source, or stands for equivalent pieces; otherwise the entry is broken, with
 *   its candidates ("no top agreement"). A partner that only tiers 2 and 3 found needs both to
 *   have passed.
 * - The guess rules (ops#127, design note N2 section 5), with SolveInput::guess, on an entry
 *   that would otherwise break; the outcome is Guessed (the pick first among the candidates,
 *   role `guess`, the others after it nearest first; evidence `guess: ...`):
 *   - G1 (`nearest`, tier 3): several structural candidates that tier 2 keeps, and tier 3's
 *     strict rule chooses none: the one findNearest() chooses with the wider tolerances
 *     (GeometryTolerances::guessDistance, guessGapFactor, guessSize). The partner's checks
 *     above still apply after the graph.
 *   - G2 (`geometric`, tier 3), also with SolveInput::guessNoStructure: no structural candidate,
 *     and tier 3's strict rule chooses none among those tier 2 keeps: the wider rule's choice.
 *   - G3 (`piece`, tier 1): a split under One (a candidate that is a piece of the old element,
 *     an exact edge's continuation, or a split face): the one piece whose extent holds the
 *     saved centre (holdsCentre(): a line's or an arc's extent, a planar face's box); none or
 *     several break the entry. Never under Equivalent; under Expand only for a split face,
 *     which Expand doesn't take.
 *   - Never: ops#105's moved check, a pattern sibling, no top agreement, tier 2 disagreeing,
 *     pieces that give different results, a run-past or overlapping continuation, no
 *     candidate, a tie or no saved fingerprint, too large to solve, and a target in error
 *     (SolveInput::targetFailed).
 *
 * The result depends only on the input as a set (pool order, name order, entry order).
 */
AppExport std::vector<SolveOutcome> solveOwner(const SolveInput& input);

}  // namespace Data
