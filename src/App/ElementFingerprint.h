// SPDX-License-Identifier: LGPL-2.1-or-later

#pragma once

#include <FCConfig.h>

#include <array>
#include <cstdint>
#include <optional>
#include <string>
#include <string_view>
#include <vector>

#include <Base/Placement.h>
#include <Base/Vector3D.h>

namespace Data
{

/** The geometry of one element, saved next to a reference's shadow (ops#7, the solver's tiers 2
 * and 3).
 *
 * It is taken in the target shape's coordinates without the shape's own placement, so moving a
 * feature changes no fingerprint. It is the only source of geometric evidence: the old shape is
 * gone when a reference is retried.
 *
 * Text form, version 1 (the `fp` attribute of a link's `<Sub>`):
 *
 *     1|<type>|<kind>|<size>|<cx>,<cy>,<cz>|<dx>,<dy>,<dz>|<r1>[,<r2>]
 *
 * with `_` for an empty field.
 * - type: `F`, `E` or `V`.
 * - kind: faces `Plane Cylinder Cone Sphere Torus Revolution Extrusion Bezier BSpline Offset
 *   Other`; edges `Line Circle Ellipse Hyperbola Parabola Bezier BSpline Offset Other`; vertices
 *   `Point`.
 * - size: area of a face, length of an edge; empty for a vertex.
 * - c: the centre of mass, or the point of a vertex.
 * - d: a plane's normal (with the face's orientation), the axis of a cylinder, cone, torus or
 *   revolution, a line's direction, the axis of a circle or ellipse. Axes and line directions are
 *   sign-normalized by the producer; empty for anything else.
 * - r: a cylinder's, sphere's or circle's radius; a cone's semi-angle; a torus's or ellipse's
 *   major and minor radii; empty otherwise.
 *
 * Version 2 (Task 2 PR 7b), written only for a circle edge, which has a location:
 *
 *     2|E|Circle|<size>|<cx>,<cy>,<cz>|<dx>,<dy>,<dz>|<r>|<ox>,<oy>,<oz>
 *
 * - o: the circle's centre. Without it an arc can't be placed on its circle (the centre of mass
 *   lies anywhere on a circle around it), which the solver's continuation needs.
 *
 * Version 3 (Task 2 PR 8), written only for a planar face, which has an extent:
 *
 *     3|F|Plane|<size>|<cx>,<cy>,<cz>|<dx>,<dy>,<dz>|_|<x0>,<y0>,<z0>,<x1>,<y1>,<z1>
 *
 * - x0..z1: the face's bounding box (lower and upper corners), in the frame of c. Without it a
 *   face's region can't be bounded, so a coplanar face beside a shrunk one can't be told from
 *   the rest of it; with it, a face outside the old box can't hold a point of the old face.
 *
 * Version 4 (ops#360, PR 340 round 5), written only for an element told apart from its twins
 * only by its place among them (the ORD flag: a piece of a far cap; since ops#503 D1, any twins
 * by the solver's twin test, Data::isTwinName()):
 *
 *     4|<type>|<kind>|<size>|<c>|<d>|<r>|<o or x0..z1 or _>|<tx>,<ty>,<tz>,<n>
 *     4|<type>|<kind>|<size>|<c>|<d>|<r>|<o or x0..z1 or _>|_,1
 *
 * - the eighth field: what versions 2 and 3 have there, or `_`.
 * - t: the mean of the centres of the n twins, the element's included (n >= 2), in the frame of
 *   c. An edit can trade twins' names; the element's offset from it tells the solver which twin
 *   went where, under a move or a turn of them all. `_` with n = 1: a lone element whose name
 *   is keyed by its order (Data::isOrderKeyedName()), so that a later pick of its renumbered
 *   self is told from a trade (ops#503 D1, the twin-pick rule).
 *
 * Version 5 (ops#386, PR 366 round 4), written for every face and edge with an extent, which
 * every one but a degenerated edge has:
 *
 *     5|<type>|<kind>|<size>|<c>|<d>|<r>|<o or _>|<x0>,<y0>,<z0>,<x1>,<y1>,<z1>|<t,n or _>|<p or _>
 *
 * and, for a face with a point inside it (round 6), a twelfth field: `|<i>`.
 *
 * - o: a circle's centre, as in version 2; `_` for anything else.
 * - x0..z1: the element's bounding box, as in version 3, for any kind of face or edge. Without it
 *   a curved or thin piece's place can't be bounded: whether a piece that moved still overlaps
 *   its old place was guessed from its size.
 * - t, n: the twins' centroid and number, as in version 4, or `_`.
 * - p: the element's outline (round 5), the points' coordinates one after another: an edge's
 *   points along it, a face's convex outer boundary in its plane. A box is bounded along the
 *   world's axes only: a turned piece's box is wider than the piece, and an arc's corners seen
 *   along a slanted direction reach past the arc. At most 256 points: a longer outline keeps
 *   every k-th point (round 6), still convex.
 * - i: a point inside the face (round 6), only for a face whose area falls short of its outline's
 *   (an L, a ring): its centre may lie outside it.
 * Versions 3 and 4 are still read; an element with an extent is written as version 5.
 *
 * Version 6 (ops#522, PLAN decision 168), written for a far piece of a Pad up to a face or a
 * shape (a marked projection) whose point lies over an up-to face:
 *
 *     6|<type>|<kind>|<size>|<c>|<d>|<r>|<o or _>|<x0..z1>|<t,n or _>|<p or _>|<i or _>|<u>
 *
 * - i: the inside point, as in version 5, or `_`.
 * - u: the up-to faces that the line along the sweep through the piece's point (its inside
 *   point, else its centre) meets, one or two (a seam), separated by `;`. Each is
 *   `<owner>,<x0>,<y0>,<z0>,<x1>,<y1>,<z1>,<a>,<nx>,<ny>,<nz>,<wx>,<wy>,<wz>`: the name of the
 *   object that owns the face, the face's bounding box and area in that object's own frame (its
 *   placement removed), the face's unit normal there at the point, and the centre of mass of its
 *   outer wire (holes left out). The solver lets a far cap or edge made whole again take the
 *   piece only when the same faces lie under the point now, each the only up-to face like it.
 *
 * Version 7 (ops#526 D2, PLAN decisions 207 and 208), written for any element with sides or marks,
 * a vertex included:
 *
 *     7|<type>|<kind>|<size>|<c>|<d>|<r>|<o or _>|<x0..z1 or _>|<t,n or _>|<p or _>|<i or _>|<u or _>|<s or _>|<m or _>
 *
 * - the fields up to u: version 6's, each of them `_` where the element has none (a vertex's box
 *   and outline; the up-to faces of anything but a far piece).
 * - s: the element's sides, separated by `/`, in no order: an edge's planar faces' and straight
 *   edge's analytic curved faces' outward normals at its middle (`x,y,z`), a curved edge's curved
 *   faces by the side of its principal normal they lie on (`c+`: the face's normal points along
 *   it, a hole's cylinder at its rim; `c-`, a boss's; `c0` within the angle tolerance, a tangent
 *   face), a vertex's edges' directions away from it (both of a closed edge's), a cylinder's,
 *   cone's, sphere's or torus's own side (`c+` when its normal at its middle points away from the
 *   axis or centre, `c-` toward it). The solver tells another element of the same size at the same
 *   place by them (another edge of a member drawn again beside itself, a hole's other crossing).
 * - m: the marks of the objects the target is built from, separated by `/`: `<tag>:<mark>`, the
 *   object's ID as the names carry it and its highest geometry ID when the record was taken (a
 *   sketch's), or `_` for an object without geometry IDs. Only a reference's record has them. The
 *   solver tells an element drawn again at a vacated place (its sources new) from a sibling moved
 *   there (its sources were in the model before) by them. `<tag>:<mark>:s` (ops#549 PS): the
 *   object's output was its base, passed through while suppressed. A closure of more than MaxMarks
 *   objects writes `+`, then `/` and only the `:s` entries: the record's world without the rest
 *   (ops#549, PLAN decision 216).
 *
 * Version 8 (ops#557, PLAN decision 211), written for a reference's record whose target's
 * placement is its chain's frame (App::GeoFeature::placementIsDerived(): a PartDesign feature):
 *
 *     8|<version 7's fields, each of them `_` where empty>|<p or _>|<q or _>
 *
 * - p: the frame the fingerprint was measured in, the placement it was stripped of:
 *   `<x>,<y>,<z>,<q0>,<q1>,<q2>,<q3>`, its position and its rotation's quaternion (q3 the real
 *   part, made not negative). A turn of the frame under a tool fixed in the body can leave the
 *   local shape and its names as they were while the elements trade places globally; with the
 *   frame, the solver finds where the element was.
 * - q: the target's placement sources and loci (decision 218), separated by `/`, sorted:
 *   `<key>:<x>,<y>,<z>,<q0>,<q1>,<q2>,<q3>` for an object of the target's chain whose placement is
 *   its own (a sketch, a datum, a primitive, a Part feature, an up-to shape's owner), its Placement
 *   in body coordinates; `L<key>:<x>,<y>,<z>,<dx>,<dy>,<dz>` and `P<key>:...` for an origin line or
 *   plane the chain names as geometry (a revolve's axis, a mirror plane, a sketch's external
 *   geometry), a point and its direction or normal (`M<key>:...` a plane named only as a mirror
 *   plane, whose normal has no sense); `V<key>.<property>:<x>,<y>,<z>` for a vector input of the
 *   chain or the target (a vector property neither read-only nor an output: a pad's custom
 *   direction, a pipe's binormal), its value; `D<key>:<16 hex digits>` for every object of the
 *   chain and the target, a digest of its other inputs (decision 231: every property but its
 *   Placement, its AttachmentOffset, its vectors, its geometry, its outputs and transient ones).
 *   The key is the object's ID, with `@<document>` for another document's. The part moved as one
 *   piece when nothing else changed (every digest as it was), one motion takes every source to
 *   its place now, leaves every locus where it is, and turns every vector input with it as a
 *   direction.
 *
 * Version 12 (ops#1455), written for a reference's record of a vertex where an edge goes through a
 * face, with its corner (Corner):
 *
 *     12|<version 9's fields, each of them `_` where empty>|_|_|k<hex>,<hex>,<hex>,<+ or ->
 *
 * Version 13 (ops#1560), written for a reference's record of a piece of a closed edge that is the
 * sole edge its two faces share (soleEdge), its ends as in version 10 or `_`; `so` for the only edge
 * of its shape:
 *
 *     13|<version 9's fields, each of them `_` where empty>|<ends or _>|<version 11's s<name> or _>|_|s<hex>,<hex>
 *
 * Numbers have 12 significant digits, in the classic locale, so the text is the same on every
 * platform and in every locale. A reader takes a version it doesn't know as no fingerprint.
 */
struct AppExport ElementFingerprint
{
    static constexpr int Version = 1;
    /// The text form of a fingerprint with a location (Task 2 PR 7b): an eighth field. Only
    /// circle edges have one, so every other fingerprint's text is version 1, as before.
    static constexpr int VersionWithLocation = 2;
    /// The text form of a fingerprint with an extent (Task 2 PR 8): an eighth field. Only planar
    /// faces have one.
    static constexpr int VersionWithExtent = 3;
    /// The text form of a fingerprint with its twins' centroid (ops#360, PR 340 round 5): a
    /// ninth field. Only ordered twins have one.
    static constexpr int VersionWithTwins = 4;
    /// The text form of a fingerprint with an extent of any kind (ops#386, PR 366 round 4): the
    /// location, the extent and the twins in fields eight to ten. Every face and edge has one.
    static constexpr int VersionWithBox = 5;
    /// The text form of a far piece's fingerprint with the up-to faces under it (ops#522, PLAN
    /// decision 168): version 5's fields, the inside point or `_`, and the up-to faces.
    static constexpr int VersionWithUpTo = 6;
    /// The text form of a fingerprint with the element's sides and its sources' marks (ops#526
    /// D2): version 6's fields, each of them `_` where empty, then the sides and the marks.
    static constexpr int VersionWithSides = 7;
    /// The text form of a reference's record with its target's frame (ops#557): version 7's
    /// fields, then the frame.
    static constexpr int VersionWithFrame = 8;
    /// The text form of a reference's record with its element's code siblings (ops#1334): version
    /// 8's fields, each of them `_` where empty, then `c<count>`. Only a record whose count is 1 or
    /// more is written so; every other record keeps its version. An older build reads it as no
    /// fingerprint.
    static constexpr int VersionWithCodeSiblings = 9;
    /// The text form of a twin edge's record with its end faces (ops#1472): version 9's fields,
    /// the count `_` where there is none, then the ends. Only an edge whose record has two ends is
    /// written so; an older build reads it as no fingerprint.
    static constexpr int VersionWithEnds = 10;
    /// The text form of a record of a face or an edge with a second name (ops#1545): version 10's
    /// fields, the ends `_` where there are none, then `s<name>`. Only such a record is written so; an
    /// older build reads it as no fingerprint.
    static constexpr int VersionWithSource = 11;
    /// The text form of a crossing's record with its corner (ops#1455): version 10's fields, the ends
    /// `_`, one more `_` (version 11's second name), then
    /// `k<digest>,<digest>,<digest>,<sign>`. Only a vertex with a corner is written so; an older
    /// build reads it as no fingerprint.
    static constexpr int VersionWithCorner = 12;
    /// The text form of a closed edge's piece's record with its soleEdge (ops#1560): version 12's
    /// fields, the corner `_`, then `s<digest>,<digest>` or `so`. An older build reads it as no
    /// fingerprint.
    static constexpr int VersionWithSoleEdge = 13;

    /// An up-to face a far piece lies on (version 6): the object that owns it, by its name in its
    /// document, the face's bounding box and area in that object's own frame (its placement
    /// removed), its unit normal there at the piece's point, and the centre of mass of its outer
    /// wire there (the two halves of a square split along a diagonal have the same box, area and
    /// normal; a plate whose hole moved keeps its outer wire). ops#524 (PLAN decision 182): the
    /// foot, where the line along the sweep through the piece's point meets the face, in the
    /// owner's frame too; empty in a record before it.
    struct UpToFace
    {
        std::string owner;
        Base::Vector3d boxMin;
        Base::Vector3d boxMax;
        double area = 0.0;
        Base::Vector3d normal;
        Base::Vector3d wireCentre;
        std::optional<Base::Vector3d> foot;

        friend bool operator==(const UpToFace& a, const UpToFace& b)
        {
            return a.owner == b.owner && a.boxMin == b.boxMin && a.boxMax == b.boxMax
                && a.area == b.area && a.normal == b.normal && a.wireCentre == b.wireCentre
                && a.foot == b.foot;
        }
    };

    /// `F`, `E` or `V`; 0 for no fingerprint.
    char type = 0;
    std::string kind;
    std::optional<double> size;
    std::optional<Base::Vector3d> center;
    std::optional<Base::Vector3d> direction;
    std::vector<double> radii;
    /// The centre of a circle edge (in the frame of `center`); empty otherwise.
    std::optional<Base::Vector3d> location;
    /// The bounding box of a face or an edge, its lower and upper corners (in the frame of
    /// `center`); both empty for a vertex and in an older fingerprint of anything but a planar
    /// face (versions 1, 2 and 4).
    std::optional<Base::Vector3d> extentMin;
    std::optional<Base::Vector3d> extentMax;
    /// The mean of the centres of the element's twins, its own included (in the frame of
    /// `center`), and their number; 1 without a centroid for a lone order-keyed element (ops#503
    /// D1); empty and 0 otherwise.
    std::optional<Base::Vector3d> twinCentroid;
    int twinCount = 0;
    /// How many code siblings the element had in its target when the record was taken
    /// (NameAncestry::isCodeSibling(), ops#1334), counted only up to 1: the solver's gate for
    /// dropping them from tier 1. 0 for every element without an identity code in its name, and in
    /// an older record (version 8 or lower).
    int codeSiblings = 0;
    /// A twin edge's end faces (version 10, ops#1472, `notes/rim-twin-ends-1472.md` D1): for each of
    /// its two ends, from its outline's start to its end, the sorted digests (nameDigest()) of every name of
    /// every face of the target that holds that end and not the edge: what cut the edge there.
    /// Taken only for an edge with two or more twins and two distinct ends, each with 1 to
    /// MaxEndFaces digests; empty otherwise and in an older record.
    std::vector<std::vector<std::uint64_t>> ends;
    /// At most this many digests at one end: the writer takes none past it, the reader takes more as
    /// a malformed field.
    static constexpr std::size_t MaxEndFaces = 32;
    /** The corner of a vertex where an edge goes through a face (version 12, ops#1455,
     * `notes/lone-crossing-corner-1455.md`): its three edges by name, and which way round they
     * stand. The corner slid, turned or bent by a round wall keeps both; the edge's other crossing
     * of the face, which takes the same name when the edge is drawn the other way, is the mirror
     * image, and its sign is the other one.
     */
    struct Corner
    {
        /// The digests (nameDigest()) of the three edges, each edge's least one, sorted, no two
        /// equal
        std::array<std::uint64_t, 3> edges {};
        /// Whether the edges' directions away from the vertex, in that order, are right-handed
        bool rightHanded = false;

        friend bool operator==(const Corner& a, const Corner& b)
        {
            return a.edges == b.edges && a.rightHanded == b.rightHanded;
        }
    };
    /// Empty for anything but such a vertex, where another number of edges meet, where they lie in
    /// one plane, and in an older record.
    std::optional<Corner> corner;
    /// For a piece of a closed edge, told apart from its twins by its order from the edge's seam
    /// alone: what shows it without that order (version 13, ops#1560,
    /// `notes/closed-rim-ends-1560.md`). Two digests, sorted: it is the one edge that its two faces
    /// share, and no name of theirs holds an order; each digest is of all names of one face
    /// (namesDigest()). Empty: it is the only edge of its shape. None where neither is so, and in
    /// an older record.
    std::optional<std::vector<std::uint64_t>> soleEdge;
    /// The element's second name (ElementMap::addAlias(), ops#1506) when the record was taken, plain:
    /// the name of the source element it is the one image of, which its own names don't hold. Empty
    /// for an element without one, for one of several pieces, for a name longer than MaxSource, for a
    /// name that is only an index (ops#1545) and
    /// in an older record. In the text, `%` and the field delimiter are `%25` and `%7C`.
    std::string source;
    static constexpr std::size_t MaxSource = 16384;
    /// The digest of an element name for `ends`: 64-bit FNV-1a over its bytes.
    static std::uint64_t nameDigest(std::string_view name);
    /// The digest of all \a names of one element, whatever their order
    static std::uint64_t namesDigest(std::vector<std::string> names);
    /// Whether \a faces is as version 13 writes it: none, or two digests, sorted and different
    static bool validSoleEdge(const std::vector<std::uint64_t>& faces);
    /// Whether \a ends is as version 10 writes it: two ends, each sorted, unique, 1 to MaxEndFaces.
    static bool validEnds(const std::vector<std::vector<std::uint64_t>>& ends);
    /// The element's outline (version 5, PR 366 round 5; in the frame of `center`): a line's two
    /// ends, a curve's points along it from end to end, a face's outer boundary convex about its
    /// plane, in order round it. Empty for a vertex and in an older fingerprint.
    std::vector<Base::Vector3d> outline;
    /// A point inside the face (version 5's twelfth field, PR 366 round 6; in the frame of
    /// `center`), for a face its outline doesn't bound closely (an L, a ring), whose centre may
    /// lie outside it. Empty otherwise.
    std::optional<Base::Vector3d> inside;
    /// The up-to faces under a far piece's point (version 6, ops#522): one, or two on a seam.
    /// Empty otherwise, and for an element without an extent.
    std::vector<UpToFace> upToFaces;

    /// One side of an element (version 7, ops#526 D2), in the frame of `center`.
    struct Side
    {
        /// 0 for a direction; `+`, `-` or `0` for a curved side (`c+`, `c-`, `c0`).
        char curve = 0;
        /// A unit direction when `curve` is 0.
        Base::Vector3d direction;

        friend bool operator==(const Side& a, const Side& b)
        {
            return a.curve == b.curve && a.direction == b.direction;
        }
    };
    /// The element's sides (version 7): empty for an element whose sides tell nothing (a plane, a
    /// free wire's edge) and in an older fingerprint.
    std::vector<Side> sides;

    /// An object the target is built from and its highest geometry ID when the record was taken
    /// (version 7, ops#526 D2).
    struct Mark
    {
        /// The object's ID, as a name's sections carry it.
        long tag = 0;
        /// Its highest geometry ID (App::DocumentObject::elementIdMark()); -1 for an object
        /// without geometry IDs.
        long mark = -1;
        /// The object's output was its base, passed through while suppressed, when the record was
        /// taken (App::DocumentObject::passesBaseThrough()): the record's world (ops#549 PS).
        /// Written `<tag>:<mark>:s`.
        bool suppressed = false;
        /// The object's output was its base, passed through after it failed, when the record was
        /// taken (App::RecomputeContinuation::passesFailureThrough()): the record's world too
        /// (ops#814). Written `<tag>:<mark>:f`, or `:sf` with `suppressed`.
        bool failed = false;

        /// The flags as one number, 0 for an object that made its own output
        int world() const
        {
            return (suppressed ? 1 : 0) | (failed ? 2 : 0);
        }

        friend bool operator==(const Mark& a, const Mark& b)
        {
            return a.tag == b.tag && a.mark == b.mark && a.suppressed == b.suppressed
                && a.failed == b.failed;
        }
    };
    /// The marks of the target's closure (version 7): only a reference's record has them; empty
    /// otherwise and in an older fingerprint.
    std::vector<Mark> marks;
    /// The closure had more than MaxMarks objects: `marks` holds only the suppressed ones, the
    /// record's world (ops#549, PLAN decision 216). The marks then say nothing of the others, and
    /// D2 judges by none.
    bool marksPartial = false;

    /// The frame the record was measured in (version 8, ops#557): the target's placement, which
    /// the fingerprint is taken without. Only a reference's record into a target whose placement
    /// is its chain's frame has one; empty otherwise and in an older fingerprint.
    std::optional<Base::Placement> frame;

    /// A placement source or a locus of the target's chain (version 8, decision 218).
    struct Source
    {
        /// The object's ID, with `@<document>` for an object of another document.
        std::string key;
        /// 0 for a placement source; `L` for a line locus, `P` for a plane locus, `M` for a mirror
        /// plane's; `V` for a vector input (its key `<ID>.<property>`, its value in `point`); `D`
        /// for an object's other inputs (decision 231), their digest in `digest`.
        char locus = 0;
        /// A placement source's Placement, in body coordinates.
        Base::Placement placement;
        /// A locus's point, and its direction (a line) or normal (a plane), in body coordinates.
        Base::Vector3d point;
        Base::Vector3d direction;
        /// An object's other inputs, folded by foldDigest().
        std::uint64_t digest = 0;

        friend bool operator==(const Source& a, const Source& b)
        {
            return a.key == b.key && a.locus == b.locus && a.placement == b.placement
                && a.point == b.point && a.direction == b.direction && a.digest == b.digest;
        }
    };
    /// The target's placement sources and loci (version 8), sorted by locus and key: only a
    /// reference's record has them; empty otherwise and in an older fingerprint.
    std::vector<Source> sources;
    /// At most this many sources: the reader takes more as a malformed field.
    static constexpr std::size_t MaxSources = 4096;

    /// A digest before anything is folded into it: 64-bit FNV-1a's offset basis.
    static constexpr std::uint64_t DigestSeed = 14695981039346656037ULL;

    /** Folds \a text, the saved form of an input, into \a digest (64-bit FNV-1a; decision 231).
     * A number with a fraction or an exponent is folded as formatNumber() writes it, so the last
     * digits a solve leaves and the platform's formatting change nothing; a digit inside a name
     * (`Edge12`) is text.
     */
    static void foldDigest(std::uint64_t& digest, std::string_view text);

    /** The one rigid motion that took the chain from \a saved to \a now (decision 218,
     * `notes\naming-class-D.md` 11.2), in body coordinates: the same keys, every digest as it was
     * (decision 231: nothing else changed), one motion M taking every saved placement to its
     * current one (positions within \a distance, rotations within \a angle), and every locus as it
     * was and mapped onto itself by M. The identity when nothing moved; none when the keys or a
     * digest differ, a source moved otherwise, or a locus doesn't stay.
     */
    static std::optional<Base::Placement> rigidMotion(
        const std::vector<Source>& saved,
        const std::vector<Source>& now,
        double distance,
        double angle
    );

    /// The chain's motion read in two parts (decision 234, `notes\naming-class-D.md` 10.11.2).
    struct PieceMotion
    {
        /// The one motion M of the sources, loci and vectors both lists have (the identity when
        /// nothing moved).
        Base::Placement motion;
        /// Something else changed: a digest, or a key in one list only.
        bool changed = false;
    };
    /** One piece (decision 234): the shared keys (both lists' sources by key and locus, the `D`
     * entries aside) agree on one motion as rigidMotion() tests them, and \a changed says whether
     * anything else changed. None when a shared source moved otherwise or a shared locus or
     * vector doesn't go with the motion. rigidMotion() is this with nothing else changed.
     */
    static std::optional<PieceMotion> pieceMotion(
        const std::vector<Source>& saved,
        const std::vector<Source>& now,
        double distance,
        double angle
    );

    /** This fingerprint moved by \a motion (ops#557): the old global place in the current frame
     * when \a motion is P_now.inverse() * P_saved. Points, directions and the sides' directions are
     * moved; axes and line directions are sign-normalized again as the producer does, a plane's
     * normal and the sides keep their sense. The box is moved when the rotation is a signed axis
     * permutation (within \a angle), else dropped: a turned box is wider than the element. The
     * up-to faces (another object's frame), the frame and the sources go; the marks (no place)
     * stay.
     */
    ElementFingerprint transformed(const Base::Placement& motion, double angle) const;

    /// At most this many points in an outline: the reader takes more as a malformed field.
    static constexpr std::size_t MaxOutline = 256;
    /// At most this many up-to faces: the reader takes more as a malformed field.
    static constexpr std::size_t MaxUpToFaces = 2;
    /// At most this many sides and marks (version 7): the reader takes more as a malformed field.
    static constexpr std::size_t MaxSides = 64;
    static constexpr std::size_t MaxMarks = 4096;

    /** \a points with every k-th kept, k the least that leaves at most MaxOutline (PR 366 round 6):
     * a convex outline stays convex, in its order. At most MaxOutline points are returned as
     * they are.
     */
    static std::vector<Base::Vector3d> thinOutline(const std::vector<Base::Vector3d>& points);

    /** The largest area the outline of this flat face may hold that the face does not: its holes and
     * notches, with what the points of a round side cut off. So a face within the outline that is
     * larger shares a part with this one. Infinite without a size or an outline.
     */
    double hiddenArea() const;
    /** A point such that the flat face \a other, on the same plane, shares a part with this one if the
     * point is inside it: the inside point, or the centre of a face that nearly fills its outline.
     * That one can have a small hole at its centre, so it counts only for an \a other too large for
     * one. The test must be a strict one (ElementHoldsPointAlongFunction): a ring's centre is no
     * point of it.
     */
    std::optional<Base::Vector3d> pointSharedWith(const ElementFingerprint& other) const;
    /// Whether the flat face \a other, on the same plane, lies within this one's outline, with
    /// \a slack, and is too large for what the outline may hide: both share a part
    bool coversPartOf(const ElementFingerprint& other, double slack) const;

    bool isValid() const
    {
        return type != 0;
    }

    /// The text form; empty for an invalid fingerprint.
    std::string toString() const;

    /** Parses the text form. An empty text, an unknown version or a malformed field gives an
     * invalid fingerprint (no fingerprint), never an exception.
     */
    static ElementFingerprint fromString(std::string_view text);

    /// Formats one number as the text form does: 12 significant digits, classic locale, and 0
    /// for magnitudes below 1e-12 (numerical noise) and for -0.
    static std::string formatNumber(double value);

    /** The convex hull of \a points seen along \a normal (PR 366 round 5): the points on it, in
     * order round it, without those on a straight run between two others. Fewer than three points,
     * or all in a row, give the two ends of the row.
     */
    static std::vector<Base::Vector3d> convexOutline(
        const std::vector<Base::Vector3d>& points,
        const Base::Vector3d& normal
    );

    friend bool operator==(const ElementFingerprint& a, const ElementFingerprint& b)
    {
        return a.type == b.type && a.kind == b.kind && a.size == b.size && a.center == b.center
            && a.direction == b.direction && a.radii == b.radii && a.location == b.location
            && a.extentMin == b.extentMin && a.extentMax == b.extentMax
            && a.twinCentroid == b.twinCentroid && a.twinCount == b.twinCount
            && a.outline == b.outline && a.inside == b.inside && a.upToFaces == b.upToFaces
            && a.sides == b.sides && a.marks == b.marks && a.marksPartial == b.marksPartial
            && a.frame == b.frame && a.sources == b.sources && a.codeSiblings == b.codeSiblings
            && a.ends == b.ends && a.corner == b.corner && a.soleEdge == b.soleEdge
            && a.source == b.source;
    }
    friend bool operator!=(const ElementFingerprint& a, const ElementFingerprint& b)
    {
        return !(a == b);
    }
};

}  // namespace Data
