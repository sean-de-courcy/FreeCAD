// SPDX-License-Identifier: LGPL-2.1-or-later

#pragma once

#include <functional>
#include <map>
#include <string>
#include <utility>
#include <vector>

#include <TopoDS_Vertex.hxx>

#include <ShapeBuild_ReShape.hxx>
#include <TopoDS_Shape.hxx>
#include <TopTools_DataMapOfShapeListOfShape.hxx>

#include <Mod/Part/PartGlobal.h>


class BRepBuilderAPI_MakeShape;

namespace Part
{

class TopoShape;

/** TopoShape::fix(), keeping the names of the elements the repair didn't change (FreeCAD-CH,
 * ops#168).
 *
 * fix() names its result through ShapeFix's history, which has no record of an element the repair
 * rebuilt as a new shape, so the generic passes name it anew from its neighbours (`MAK`), even
 * where nothing about it changed: a dress-up repaired at a tangency renamed every face of the
 * solid, and a reference to one went missing once the tangency went away. Here an element of the
 * result takes the names of the element of the shape before the repair that it is, one to one
 * (checked from both sides: an element two others match is neither's):
 * - the same type, geometry and vertices (TopoShape::findSubShapesWithSharedVertex()); or
 * - for a zero-length edge (a pole of a sphere), which has no curve: such an edge at the same
 *   vertex; for a face that has one: the same edges and surface (ops#1552); or
 * - for the faces left over: the same kind of surface, area and centre (the repair split one of
 *   its edges at a new vertex), within tolerances relative to the face's size.
 * A matched element keeps the repair's names where the names it would take are already another,
 * unmatched element's, and so does every element if renaming fails (with a warning).
 *
 * Elements the repair changed keep their new names. V2 element maps only, as
 * TopoShape::appendElementSection(). For a feature that repairs its own result (PartDesign's
 * Fillet and Chamfer) and for the boolean maker's invalid inputs (ops#1552);
 * TopoShape::makeElementWires() calls fix() as it is.
 *
 * \a before is the shape as it was before the repair, names included. It must share no
 * sub-shapes with \a shape (make it with TopoShape::makeElementCopy()), since fix() changes them
 * in place; passing a shape that does, or \a shape itself, is undefined (the same object
 * asserts).
 *
 * @return fix()'s result: true if the shape was repaired.
 */
PartExport bool fixKeepingNames(TopoShape& shape, const TopoShape& before);

/** Gives a dress-up's result one topology where two boundary edges of a planar face touch
 * within Precision::Confusion() (FreeCAD-CH, ops#1471).
 *
 * A fillet's band whose edge is tangent to a hole's circle on the same wall gave two topologies
 * for one geometry, on last-bit noise of the input: where they overlap by a hair, OCCT's result
 * (or the repair of an invalid one) splits both edges at the touch with a shared vertex; clear of
 * each other by less than the tolerance, OCCT's valid result leaves them apart. This makes the
 * second form the first: in the planar faces of \a shape, each pair of edges that come within
 * Precision::Confusion() of each other at one isolated point inside both (not at a shared or end
 * vertex, not along a stretch; seams and degenerate edges skipped) is split there, both edges at
 * one new vertex, in the whole shape; an edge with several touches is cut at each. The split
 * stands only if the result is valid with the same faces and one vertex and two edges more per
 * touch; the pieces are named from the edges they split in their order along the edge, the rest
 * keeps its names as fixKeepingNames() does (a failure to rename keeps the split). A result that
 * already has the vertex finds no touch.
 * A touch \a base already has, unsplit at the same point (its edges within 10 times
 * Precision::Confusion()), is left alone: the dress-ups run on a copy of the base, so it is told by
 * where it is. So a base touch on a face the dress-up rebuilds keeps the form OCCT gives it there,
 * split or not; only the dress-up's own touches are made one form. Checks the feature's limit
 * first (KernelBudget::stopIfPastDeadline()).
 *
 * @return the number of touches split (0: \a shape unchanged)
 */
PartExport int splitTouches(TopoShape& shape, const TopoShape& base);

/** The touches of splitTouches() cut in a shape, without its names (FreeCAD-CH, ops#1471): the
 * same touches, the same rules and the same check of the result. \a count is 0 where there is no
 * touch to cut or the cut doesn't stand, and \a shape then is null.
 */
struct PartExport TouchCut
{
    TopoDS_Shape shape;
    int count = 0;
    Handle(ShapeBuild_ReShape) reshape;
    /// Each edge cut, with its pieces in their order along it
    std::vector<std::pair<TopoDS_Shape, std::vector<TopoDS_Shape>>> cut;
    /// What a sub-shape of the shape cut is in \a shape: a cut edge's pieces, a rebuilt face, wire
    /// or shell, or itself
    std::vector<TopoDS_Shape> image(const TopoDS_Shape& s) const;
};

/// The touches of \a shape cut (splitTouches() below, as a reshape). With \a checkValid false the
/// caller checks the cut result's validity itself (buildDressUp(): only the faces it changed)
PartExport TouchCut
cutTouches(const TopoDS_Shape& shape, const TopoDS_Shape& base, bool checkValid = true);

/// What checkDressUp() does with the base's faces, wires, edges and vertices outside its shells
enum class LooseParts
{
    keep,
    drop
};

/** Checks a fillet's or chamfer's result, which OCCT sometimes returns invalid without an error
 * (FreeCAD-CH, ops#297).
 *
 * A valid result passes as it is. An invalid one fails if it doesn't have the base's number of
 * solids (an overlong full round splits the solid in two, with 75 % more volume), and is otherwise
 * repaired on a copy with fixKeepingNames(). The repair is kept only if it has the base's number of
 * solids and, if the base is valid, the same number of faces with the same areas, face by face: a
 * repair may reorient faces and fix wires and tolerances, but one that changes the surface
 * (ShapeFix splitting the self-intersecting face of two overlapping fillets into more faces) would
 * be a valid, wrong solid. An invalid base passes its defects on to the result, and their repair
 * may remove faces and area (a fin), but not add any. A repair that moves faces out of the solids
 * of a solids-only result (ShapeFix putting a fin into an open shell beside the solid, whose
 * compound has the wrong volume) is cut down to its solids if the base is invalid and the faces
 * dropped don't enclose a volume, and fails otherwise. A result with faces outside its solids may
 * not have more of them after the repair. A failure is logged with its reason.
 *
 * OCCT also drops parts of the base it leaves alone (ops#303). A result that lost a closed shell of
 * the base's solids fails if the shell bounds material (a second outer shell, an invalid base), or
 * if it is a void whose space now holds material of the result (a chamfer cutting into it); a void
 * removed with its material stays removed. With LooseParts::keep, the base's faces, wires, edges
 * and vertices outside its shells are put back into the result, which then is a compound; a result
 * that has such parts of its own fails.
 *
 * @param shape The result; replaced by the repaired shape if the repair is kept, and holding the
 * base's loose parts if they are kept
 * @param base The shape that was dressed up
 * @param looseParts Whether the result keeps the base's loose parts: Part's features do,
 * PartDesign's keep solids and shells only, as OCCT returns them
 * @return false if the result is invalid and wasn't repaired: the feature must fail
 */
PartExport bool checkDressUp(
    TopoShape& shape,
    const TopoShape& base,
    LooseParts looseParts = LooseParts::keep
);

/** Whether faces outside the shape's solids enclose a volume, which checkDressUp() never drops: a
 * closed shell, or faces that close up among themselves (a sphere's face), each judged on its own,
 * so that an open face beside them doesn't hide them (FreeCAD-CH, ops#297).
 */
PartExport bool enclosesOutsideSolids(const TopoDS_Shape& shape);

/** Why a fillet's or chamfer's result is wrong where its band crosses a recess of the base, or
 * an empty string (FreeCAD-CH, ops#393).
 *
 * OCCT's fillet and chamfer cover the opening of a recess in a face next to the edge (a blind
 * pocket, a notch, a hole) with their new face, and fill the recess under it: a valid solid with
 * the volume of the plain dress-up. The result must have no material the base didn't, but for
 * what a concave edge adds in its corner. The check:
 * - runs only if a face of the base that holds no vertex of the dressed edges changed: the result
 *   has no face on its surface with its vertices. The dressed edges are the given ones and those
 *   continuing them tangentially, which OCCT dresses too; only the solids holding them are
 *   compared. An ordinary dress-up stops there;
 * - then takes the material the result has that the base didn't (a Boolean cut, of both cut down
 *   to a box around the changed faces). With convex edges only, any of it is wrong; with a
 *   concave edge, a piece of it is wrong where it lies on a base face other than those at the
 *   concave edges and those joining them across smooth edges (a recess's wall or floor).
 * A Boolean that fails fails the check too. A base that isn't valid there isn't checked, nor is a
 * result whose analysis before the Boolean fails (with a warning).
 *
 * @param shape The dress-up's result (its solids are checked)
 * @param base The shape that was dressed up
 * @param edges The edges of \a base that were dressed up
 * @param size The dress-up's size (the largest radius or distance), or 0 if unknown. A concave
 * dress-up whose strip runs off its face is clipped by the face beyond (Onshape's rule, ops#640
 * Case Base #46): the material it adds may lie on a face that meets a face at a concave edge
 * across a concave edge, within the size's reach of the concave edges (as lostMaterial()
 * measures it). Without a size, no such face is allowed
 * @return what the result fills, naming the edge nearest to it (e.g. "fills a recess of the base
 * next to Edge3: ..."), or an empty string if the result is right
 */
PartExport std::string filledPocket(
    const TopoShape& shape,
    const TopoShape& base,
    const std::vector<TopoShape>& edges,
    double size = 0.0
);

/** Why a fillet's or chamfer's result has lost a part of the base its band can't reach, or an
 * empty string (FreeCAD-CH, ops#603).
 *
 * OCCT's fillet and chamfer stopping a hair (1e-9 to 5e-7 mm) short of a step return a valid
 * solid without the step's upper part: a boss on a plate is gone, and nothing else is wrong. A
 * dress-up changes the base only near its edges: the material it removes or adds lies within
 * reach of them. The check:
 * - runs only if a face of the base that holds no vertex of the dressed edges changed, as
 *   filledPocket() does (the same gate and the same chain of edges);
 * - takes the reach: the size times 1 + 1 / cos(a / 2), where a is the largest angle between the
 *   two faces' normals along the chain's edges. The band's far side lies within size * tan(a / 2)
 *   of its edge, a rolling ball's centre within size / cos(a / 2); the margin covers curved faces.
 *   A chain edge without two faces, or nearly a knife's edge, leaves the reach unknown, and the
 *   check passes;
 * - samples each changed face of the base (a grid inside it): a point farther than the reach from
 *   every chain edge must lie on a face of the result.
 *
 * @param shape The dress-up's result (its solids are checked)
 * @param base The shape that was dressed up
 * @param edges The edges of \a base that were dressed up
 * @param size The dress-up's largest size: a fillet's largest radius, a chamfer's largest
 * distance along a face
 * @return what the result lost, naming the base's face and the edge nearest to it (e.g. "drops a
 * part of the base: Face12 is gone far from Edge3, beyond the band's reach"), or an empty string
 * if the result is right
 */
PartExport std::string lostMaterial(
    const TopoShape& shape,
    const TopoShape& base,
    const std::vector<TopoShape>& edges,
    double size
);

/** The largest distance along a face of a distance-angle chamfer, for lostMaterial()'s size, or a
 * negative value if it can't be bounded (FreeCAD-CH, ops#622).
 *
 * The chamfer cuts the distance \a size on one face and meets it at \a angle; on the other face
 * it cuts size sin(angle) / sin(opening + angle), where the opening is pi - a at a convex edge and
 * pi + a at a concave one, a the angle between the faces' normals (sampled along the chain of
 * \a edges, as lostMaterial() takes it). That grows without bound as opening + angle nears pi:
 * below a sine of 0.01 the reach is unknown.
 *
 * @param base The shape that is chamfered
 * @param edges The edges of \a base that are chamfered
 * @param size The distance on the first face
 * @param angle The chamfer's angle to the first face, in radians
 */
PartExport double distanceAngleReach(
    const TopoShape& base,
    const std::vector<TopoShape>& edges,
    double size,
    double angle
);

/** Why a fillet's result bridges a hole or pocket its band crosses, or an empty string
 * (FreeCAD-CH, ops#604 gap 3a, decision 283).
 *
 * Where a round's band crosses a hole, a slot or a round boss in a face next to its edge, OCCT
 * builds a B-spline bridge over the gap instead of the round cut by it: a valid solid, slightly
 * wrong (0.75 mm3 on a 2 mm round over a hole's 4.5 mm chord). A round of constant radius along
 * lines and circles between planes and cylinders, with no corner, is a cylinder or a torus, ending
 * on the faces at its ends: any other new face is the bridge. The check runs only when:
 * - every edge of the chain (the selected edges and their tangent continuations, as filledPocket()
 *   takes them) is a line or a circle between two faces, each a plane or a cylinder, not both
 *   cylinders (OCCT's analytic cases);
 * - the chain's edges meet only tangentially (no two- or three-edge corner, whose corner patches
 *   OCCT may build as B-splines);
 * - the radius is constant (\a radius > 0);
 * - no face at the chain joins another across a smooth edge (the band would run on onto it), and
 *   no face of the base within the round's reach of the chain (lostMaterial()'s reach) is other
 *   than analytic: after a repair, which copies the geometry, it couldn't be told from a bridge.
 * Then a face of the result within that reach, whose surface is no base face's, and not a plane,
 * cylinder, cone, sphere or torus, fails the check.
 *
 * @param shape The fillet's result (its solids are checked)
 * @param base The shape that was filleted
 * @param edges The edges of \a base that were filleted
 * @param radius The fillet's radius, or 0 if the edges don't all have one radius along them; with
 * several radii, the largest (it bounds the round's reach)
 * @param leastRadius With several radii, the smallest: a chain arc below it has no torus and its
 * round is no bridge (ops#968); negative for one radius
 * @param edgeRadii Each of \a edges' own radius when they differ (a Part::Fillet of several
 * radii), else empty: the round over a small arc is bounded by its own radius (review pr516-r4)
 * @return what the result bridges, naming the base face with the hole (e.g. "'s band crosses a
 * hole or pocket on Face3; a round that rolls through it is not built yet"), or an empty string
 */
PartExport std::string bridgedRecess(
    const TopoShape& shape,
    const TopoShape& base,
    const std::vector<TopoShape>& edges,
    double radius,
    double leastRadius = -1.0,
    const std::vector<double>& edgeRadii = {}
);

/// What healSliverCorners() changed
struct SliverHeal
{
    int edges = 0;        ///< edges moved onto their two faces' intersection
    int vertices = 0;     ///< vertices moved to where their edges cross
    bool undone = false;  ///< the changed faces failed the check, and everything was put back
};

/** Closes the corners a Boolean leaves open beside a sliver (FreeCAD-CH, ops#640, FSLC rb50/51;
 * notes/boolean-sliver-corner-heal.md).
 *
 * A fuzzy Boolean that merges a sliver's two corners into one vertex leaves a valid shape whose
 * curves don't meet: an arc ends at the vertex, the next one a hair (1e-6) beside it, and the
 * straight edge between them is the sliver's line, off the face it bounds. OCCT measures along the
 * edges, so each such corner drops area and volume. On the Boolean's result, in place:
 * - a straight edge between two faces, each a plane or a cylinder along it, whose line stands off
 *   one of them by more than 1e-7 and within the edge's tolerance, is moved onto the two surfaces'
 *   intersection (its line in space and on each face), if that lies within its vertices'
 *   tolerances;
 * - each end vertex of a moved edge is moved to where its edges' curves cross (a common point
 *   within 1e-7 and within the vertex's tolerance, else it stays), every edge there ends at it,
 *   and its tolerance goes down to what its edges need, never up;
 * - nothing else is read: an edge within 1e-7 of its faces, a gap wider than the tolerance (the
 *   shape was invalid before), an edge or vertex that is also in one of \a inputs (the Boolean
 *   reuses the inputs' untouched sub-shapes, which are the inputs' own);
 * - everything changed is recorded; if the faces of the changed edges then fail the check
 *   (KernelBudget::checkValid(), or \a check for tests), all of it is put back.
 * The sub-shapes keep their identity, so the maker's history still names them.
 *
 * @param result The Boolean maker's result, changed in place
 * @param inputs The Boolean's inputs
 * @param check Stands in for the validity check of the changed faces (tests)
 */
PartExport SliverHeal healSliverCorners(
    const TopoDS_Shape& result,
    const std::vector<TopoShape>& inputs,
    const std::function<bool(const TopoDS_Shape&)>& check = {}
);

/** Whether Booleans heal their sliver corners: on by default. The parameter
 * "User parameter:BaseApp/Preferences/Mod/Part/Boolean", "HealSliverCorners", unless the
 * environment says otherwise: FREECAD_CH_HEAL_SLIVER_CORNERS "1" or "on", "0" or "off". Read at
 * each Boolean. */
PartExport bool healSliverCornersEnabled();

/// The largest leg of a corner triangle a fuse may leave that is removed: Onshape removes the
/// triangle at legs up to 2.5e-5 mm and keeps it from 3e-5 mm (RB185, ops#1223 E1)
constexpr double spotFaceSize = 2.5e-5;

/// What removeSpotFaces() did
struct SpotFaces
{
    int removed = 0;      ///< spot faces removed
    int kept = 0;         ///< tiny faces read and left as they were
    bool undone = false;  ///< a removal failed its check and was put back
    /// Each input's vertex a spot was merged into, and the new vertex that stands in for it: the
    /// same point, with the tolerance that reaches the merged edges' ends. withSpotCorners() puts
    /// them in once the result is named; the input keeps its own
    std::vector<std::pair<TopoDS_Vertex, TopoDS_Vertex>> corners;
};

/** Removes the corner triangles a fuse leaves where its inputs miss each other by a hair
 * (FreeCAD-CH, ops#1223 E1; notes/fuzzy-fuse-e1-1223.md): Onshape gives one vertex there.
 *
 * A face of the result is removed when it is a plane triangle (one wire of three edges, three
 * vertices, no seam or degenerated edge, each edge between it and a different face), new (its
 * TShape is in no input), with at most one vertex of an input, and small: with an old vertex,
 * the two edges at it at most spotFaceSize and the third at most spotFaceSize * sqrt(2); with
 * none, every edge at most spotFaceSize. A tiny face that shares a vertex with another is kept.
 *
 * In place, on the result's new sub-shapes only, so the maker's history still names what stays:
 * the face leaves its shell, its edges leave the neighbours' wires, and the two other vertices
 * are replaced by the kept one (the old vertex, unmoved, else the corner across the longest
 * edge) in every other edge. No edge's tolerance changes: the kept vertex's covers the edges'
 * ends, as OCCT's booleans need. A new kept vertex grows in place; an input's is left as it is,
 * and SpotFaces::corners names the new vertex that takes its place (withSpotCorners(), after
 * naming). A spot is kept when another vertex lies within that tolerance. Kept only if the
 * touched faces, with the grown vertex, check (KernelBudget::checkValid(), or \a check for
 * tests) and each one's area moves by at most spotFaceSize times its perimeter; else that spot
 * is put back as it was.
 *
 * With an entry in SpotFaces::corners, \a result is whole only once withSpotCorners() has
 * put the stand-in in: until then the input's vertex doesn't reach the merged edges' ends.
 *
 * @param result The fuse maker's result, changed in place
 * @param inputs The fuse's inputs
 * @param logOnly Only log what would be removed
 * @param check Stands in for the validity check of the touched faces (tests)
 */
PartExport SpotFaces removeSpotFaces(
    const TopoDS_Shape& result,
    const std::vector<TopoShape>& inputs,
    bool logOnly = false,
    const std::function<bool(const TopoDS_Shape&)>& check = {}
);

/** The shape with each input's vertex in \a spots.corners replaced by its stand-in. The rebuilt
 * sub-shapes keep their order, so a TopoShape keeps its element map (setShape(shape, false)).
 * The shape itself when there is none. */
PartExport TopoDS_Shape withSpotCorners(const TopoDS_Shape& shape, const SpotFaces& spots);

enum class SpotFaceMode
{
    Off,
    Remove,
    LogOnly,
};

/** Whether fuses remove their spot faces: on by default. The parameter
 * "User parameter:BaseApp/Preferences/Mod/Part/Boolean", "RemoveSpotFaces", unless the
 * environment says otherwise: FREECAD_CH_REMOVE_SPOT_FACES "1" or "on", "0" or "off", "log".
 * Read at each fuse. */
PartExport SpotFaceMode spotFacesMode();

/// What mergeTolerantSlivers() did
struct SliverMerge
{
    /// The Boolean's result with the slivers merged away; null when nothing was merged (or the
    /// merge was undone), and the Boolean's own result stands
    TopoDS_Shape shape;
    /// Each sub-shape of the Boolean's result that the merge replaced, with what replaced it in
    /// \a shape; an empty list for one it removed. The rest of the result is in \a shape as it was
    TopTools_DataMapOfShapeListOfShape images;
    int merged = 0;       ///< faces merged away
    bool undone = false;  ///< the changed faces failed the check, and the Boolean's result stands
    /// Narrow faces left as they are, counted by the condition that held each back
    std::map<std::string, int> left;
};

/** Merges away the faces a Boolean leaves between two sides that cross each other within a few
 * micrometres, as Onshape's Boolean does (FreeCAD-CH, ops#1082, the crossing class of
 * notes/sliver-merge-1082.md: RB111/RB112's caps, RB205's bulge, the gaskets' lenses).
 *
 * A face of \a result is merged away when all of these hold:
 * - it is planar, an image of one input face, with one wire, and narrow (area at most 0.0064 x half
 *   the perimeter);
 * - its wire is two sides, each pieces of one curve, meeting at two vertices: an old side, whose
 *   edges are images of edges of its own operand only, and an imprinted side, whose edges are
 *   images of another operand's edges only. A section edge (an image of no input edge) or an edge
 *   of both operands makes it no candidate;
 * - no vertex inside a side carries a third face, and one face lies across each side;
 * - the largest distance between the sides (the bulge) is at most c(R): for a cap of radius R,
 *   RB215's table of the largest bulge Onshape drops (the lower neighbour off a banked radius; a
 *   radius under 0.05 is left alone), else the floor 0.00626, safe at every radius, which a lens
 *   always takes. The floor is the parameter "MergeSliverCrossingWidth" (or the environment's
 *   FREECAD_CH_SLIVER_CROSSING_WIDTH), and "MergeSliverCrossingTable" false switches the table off;
 * - the faces across the two sides are walls of the face (a plane parallel to its normal, a
 *   cylinder about it, an extrusion along it), each rising at least max(0.02, 2.5 x the width)
 *   less 1e-7 from its side at the middle, on its surface (RB208), with outward normals within
 *   0.01 rad at the middle of the shorter side (RB205), and each side lies within the width of the
 *   other side's wall;
 * - its two crossing vertices are the Boolean's own (no input's), and no other candidate shares
 *   one (both are left: "shared end").
 * The merge (RB112's form): the face is removed; the imprinted side becomes the edge between the
 * two walls (RB112, RB205, RB212), a new edge with the same curve, with a curve on the other wall
 * by projection and its tolerance raised to 1.05 x its distance from that wall (its vertices at
 * least the edge's). The old side's edges go.
 * The two walls are rebuilt with the same surfaces. Nothing is changed in place: \a result and the
 * inputs stay as they were (a crossing vertex's tolerance may rise, and is put back on an undo).
 * The changed faces must pass the check (KernelBudget::checkValid(), or \a check for tests), the
 * solid count must stay, and the area must fall by the removed faces' less or more than the joints'
 * width times length; else nothing is merged and \a undone is set.
 *
 * @param result The Boolean maker's result
 * @param inputs The Boolean's inputs, each an operand
 * @param maker The Boolean maker, for its history
 * @param check Stands in for the validity check of the changed faces (tests)
 */
PartExport SliverMerge mergeTolerantSlivers(
    const TopoDS_Shape& result,
    const std::vector<TopoShape>& inputs,
    BRepBuilderAPI_MakeShape& maker,
    const std::function<bool(const TopoDS_Shape&)>& check = {}
);

/** Whether a Boolean whose caller asks for it merges its tolerant slivers: off by default. The
 * parameter "User parameter:BaseApp/Preferences/Mod/Part/Boolean", "MergeTolerantSlivers", unless
 * the environment says otherwise: FREECAD_CH_MERGE_SLIVERS "1" or "on", "0" or "off". Read at each
 * Boolean. */
PartExport bool mergeTolerantSliversEnabled();

/** What one merge changed, for a volume check (ops#1082 T2, notes/sliver-merge-1082.md sections
 * 26-27): the faces of the Boolean's final result the merge made, and the Boolean's own faces they
 * replace (those merged away included), each as it lies in its solid. OCCT integrates a merged
 * face short by about the joint's width times its distance from the face's UV bound (its pcurve
 * wire is open by that width); the originals with the result's other faces close up into the
 * unmerged Boolean's surface, which integrates exactly about any reference point. */
struct SliverMergeEvent
{
    std::vector<TopoDS_Shape> merged;
    std::vector<TopoDS_Shape> originals;
};

/** Records a merge's event, for any thread, among the last few dozen. Called by the Boolean on its
 * final result: no event where a face the merge made is not in it as made (rebuilt after the merge,
 * by the spot corners), so that a check reading the events finds them all or none. */
PartExport void recordSliverMerge(
    const SliverMerge& merge,
    const TopoDS_Shape& booleanResult,
    const TopoDS_Shape& finalResult
);

/// The last merges' events, newest last
PartExport std::vector<SliverMergeEvent> recentSliverMerges();

}  // namespace Part
