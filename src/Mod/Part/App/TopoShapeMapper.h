// SPDX-License-Identifier: LGPL-2.1-or-later
/****************************************************************************
 *                                                                          *
 *   Copyright (c) 2002 Jürgen Riegel <juergen.riegel@web.de>               *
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

#include <functional>
#include <limits>
#include <map>
#include <optional>
#include <unordered_set>
#include <vector>

#include <Standard_Version.hxx>
#include <gp_Dir.hxx>
#include <TopoDS.hxx>
#include <TopExp_Explorer.hxx>
#include <TopTools_DataMapOfShapeListOfShape.hxx>
#include <TopTools_DataMapOfShapeInteger.hxx>
#include <TopTools_DataMapOfShapeShape.hxx>
#include <TopTools_IndexedMapOfShape.hxx>
#include <TopTools_MapOfShape.hxx>
#include "TopoShape.h"

#include <Base/Tools.h>

#include <Mod/Part/PartGlobal.h>

class BRepAlgoAPI_BooleanOperation;
class BRepAlgoAPI_Splitter;
class BRepBuilderAPI_MakeShape;
class BRepTools_History;
class BRepTools_ReShape;
class ShapeFix_Root;

namespace Part
{

/** A boolean's history, and the sources of the faces OCCT left without one (ops#1303, ops#1506)
 *
 * OCCT's boolean can return a result face that is a trimmed piece of one input face while reporting
 * that input face neither modified nor deleted (HNY Duo F016 after an edit): the face then has a
 * name from its edges only, and references to it break, where Onshape keeps them. The names stay
 * as they are: modified(), generated() and projected() are the inner mapper's. What this mapper adds is
 * imagesOf(), from which makeShapeWithElementMap() gives such faces a second name, their source's
 * (Data::ElementMap::addAlias(), `notes/orphan-alias-1506.md`).
 *
 * For an input face with no image in the inner mapper, not deleted, not in the result as it is, the
 * images are the result faces on the same surface handle and location that no input face's history
 * or presence claims, whose interior point lies inside the source face, with the source's
 * orientation (a cut's tools reversed). A result face two such sources could take goes to the lowest
 * input; two of the same input leave it alone.
 *
 * Edges likewise (ops#1460, notes/orphan-edges-1460.md), for the edges of those faces: an input edge
 * with no image, not deleted, not in the result as it is and not degenerate takes the one unclaimed
 * result edge on its curve handle and location whose range lies inside its own, when no other result
 * edge (claimed, or on another curve) lies on it.
 *
 * A source whose name in its input is a bare match name (one `MLN` section, TopoShapeMatch.h) owns
 * its image as any other, but the image gets no second name (ops#1460): the name would break as
 * retired when the producer gives the source a fresh id.
 */
struct PartExport MapperOrphanFaces: TopoShape::Mapper
{
    /// \a toolsReversed: inputs after the first are a cut's tools, their faces turned in the result;
    /// \a unjoined: the boolean's own result when \a result is it after a join of its edges (whose
    /// rebuilt edges are no orphan's image), else null
    MapperOrphanFaces(
        const TopoShape::Mapper& inner,
        const std::vector<TopoShape>& inputs,
        const TopoDS_Shape& result,
        const std::function<bool(const TopoDS_Shape&)>& isDeleted,
        bool toolsReversed,
        const TopoDS_Shape& unjoined = TopoDS_Shape()
    );
    const std::vector<TopoDS_Shape>& modified(const TopoDS_Shape& s) const override;
    const std::vector<TopoDS_Shape>& generated(const TopoDS_Shape& s) const override;
    const std::vector<TopoDS_Shape>& projected(const TopoDS_Shape& s) const override;
    /// The result's faces or edges matched to the input face or edge \a s, in the result's order
    std::vector<TopoDS_Shape> imagesOf(const TopoDS_Shape& s) const;
    bool hasImages() const
    {
        return !images.IsEmpty();
    }
    /// How many result faces were matched to a source without history
    int named() const
    {
        return count;
    }
    /// How many result edges were matched to a source edge without history (ops#1460)
    int namedEdges() const
    {
        return edgeCount;
    }

private:
    void matchOrphanFaces(
        const std::vector<TopoShape>& inputs,
        const TopoDS_Shape& result,
        const std::function<bool(const TopoDS_Shape&)>& isDeleted,
        bool toolsReversed
    );
    void matchOrphanEdges(
        const std::vector<TopoShape>& inputs,
        const TopoDS_Shape& result,
        const std::function<bool(const TopoDS_Shape&)>& isDeleted,
        const TopoDS_Shape& unjoined
    );

    const TopoShape::Mapper& inner;
    TopTools_DataMapOfShapeListOfShape images;
    int count = 0;
    int edgeCount = 0;
};

/** Names a boolean's result as `makeElementShape(maker, ...)` does, after joining the pieces of one
 * iso curve that the boolean split at a vertex of its own (FreeCAD-CH ops#1223 E2: a plane square
 * to an extruded ellipse whose range is centred on the ellipse's parameter origin). The join is
 * checked; when it fails its check the boolean's result is named as it is. */
PartExport TopoShape& makeElementBooleanResult(
    TopoShape& result,
    BRepAlgoAPI_BooleanOperation& maker,
    const std::vector<TopoShape>& inputs,
    const char* op,
    ElementMapPolicy elementMapPolicy = ElementMapPolicy::Propagate
);

/// Shape hasher that ignore orientation
struct ShapeHasher
{
    inline size_t operator()(const TopoShape& s) const
    {
#if OCC_VERSION_HEX >= 0x070800
        return std::hash<TopoDS_Shape> {}(s.getShape());
#else
        return s.getShape().HashCode(std::numeric_limits<int>::max());
#endif
    }
    inline size_t operator()(const TopoDS_Shape& s) const
    {
#if OCC_VERSION_HEX >= 0x070800
        return std::hash<TopoDS_Shape> {}(s);
#else
        return s.HashCode(std::numeric_limits<int>::max());
#endif
    }
    inline bool operator()(const TopoShape& a, const TopoShape& b) const
    {
        return a.getShape().IsSame(b.getShape());
    }
    inline bool operator()(const TopoDS_Shape& a, const TopoDS_Shape& b) const
    {
        return a.IsSame(b);
    }
    inline size_t operator()(const std::pair<TopoShape, TopoShape>& s) const
    {
#if OCC_VERSION_HEX >= 0x070800
        size_t res = std::hash<TopoDS_Shape> {}(s.first.getShape());
        Base::hash_combine(res, std::hash<TopoDS_Shape> {}(s.second.getShape()));
#else
        size_t res = s.first.getShape().HashCode(std::numeric_limits<int>::max());
        Base::hash_combine(res, s.second.getShape().HashCode(std::numeric_limits<int>::max()));
#endif
        return res;
    }
    inline size_t operator()(const std::pair<TopoDS_Shape, TopoDS_Shape>& s) const
    {
#if OCC_VERSION_HEX >= 0x070800
        size_t res = std::hash<TopoDS_Shape> {}(s.first);
        Base::hash_combine(res, std::hash<TopoDS_Shape> {}(s.second));
#else
        size_t res = s.first.HashCode(std::numeric_limits<int>::max());
        Base::hash_combine(res, s.second.HashCode(std::numeric_limits<int>::max()));
#endif
        return res;
    }
    inline bool operator()(
        const std::pair<TopoShape, TopoShape>& a,
        const std::pair<TopoShape, TopoShape>& b
    ) const
    {
        return a.first.getShape().IsSame(b.first.getShape())
            && a.second.getShape().IsSame(b.second.getShape());
    }
    inline bool operator()(
        const std::pair<TopoDS_Shape, TopoDS_Shape>& a,
        const std::pair<TopoDS_Shape, TopoDS_Shape>& b
    ) const
    {
        return a.first.IsSame(b.first) && a.second.IsSame(b.second);
    }
};

enum class MappingStatus
{
    Generated,
    Modified,
    Projected
};

/** Shape mapper for user defined shape mapping
 */
struct PartExport ShapeMapper: TopoShape::Mapper
{
    virtual ~ShapeMapper() noexcept = default;

    /** Populate mapping from a source shape to a list of shape
     *
     * @param status: whether the shape is generated
     * @param src: source shape
     * @param dst: a list of sub shapes in the new shape
     *
     * The source will be expanded into sub shapes of faces, edges and vertices
     * before being inserted into the map.
     */
    void populate(MappingStatus status, const TopoShape& src, const TopTools_ListOfShape& dst);
    /** Populate mapping from a source sub shape to a list of shape
     *
     * @param status: whether the shape is generated
     * @param src: a list of sub shapes in the source shape
     * @param dst: a list of sub shapes in the new shape
     *
     * The source will be expanded into sub shapes of faces, edges and vertices
     * before being inserted into the map.
     */
    void populate(MappingStatus status, const TopTools_ListOfShape& src, const TopTools_ListOfShape& dst);

    /** Populate mapping from a source sub shape to a list of shape
     *
     * @param status: whether the shape is generated
     * @param src: a list of sub shapes in the source shape
     * @param dst: a list of sub shapes in the new shape
     *
     * The source will be expanded into sub shapes of faces, edges and vertices
     * before being inserted into the map.
     */
    void populate(
        MappingStatus status,
        const std::vector<TopoShape>& src,
        const std::vector<TopoShape>& dst
    )
    {
        for (auto& s : src) {
            populate(status, s, dst);
        }
    }

    /** Populate mapping from a source sub shape to a list of shape
     *
     * @param status: whether the shape is generated
     * @param src: a sub shape of the source shape
     * @param dst: a list of sub shapes in the new shape
     *
     * The source will be expanded into sub shapes of faces, edges and vertices
     * before being inserted into the map.
     */
    void populate(MappingStatus status, const TopoShape& src, const std::vector<TopoShape>& dst)
    {
        if (src.isNull()) {
            return;
        }
        std::vector<TopoDS_Shape> dstShapes;
        for (auto& d : dst) {
            expand(d.getShape(), dstShapes);
        }
        insert(status, src.getShape(), dstShapes);
        if (shapeSet.insert(src.getShape()).second) {
            shapes.push_back(src);
        }
    }

    /** Expand a shape into faces, edges and vertices
     * @params d: shape to expand
     * @param shapes: output sub shapes of faces, edges and vertices
     */
    void expand(const TopoDS_Shape& d, std::vector<TopoDS_Shape>& shapes);

    /** Insert a map entry from a sub shape in the source to a list of sub shapes in the new shape
     *
     * @params status: whether the sub shapes are generated or modified
     * @param s: a sub shape in the source
     * @param d: a list of sub shapes in the new shape
     */
    void insert(MappingStatus status, const TopoDS_Shape& s, const std::vector<TopoDS_Shape>& d);

    /** Insert a map entry from a sub shape in the source to a sub shape in the new shape
     *
     * @params status: whether the sub shapes are generated or modified
     * @param s: a sub shape in the source
     * @param d: a list of sub shapes in the new shape
     */
    void insert(MappingStatus status, const TopoDS_Shape& s, const TopoDS_Shape& d);

    const std::vector<TopoDS_Shape>& generated(const TopoDS_Shape& s) const override
    {
        auto iter = _generated.find(s);
        if (iter != _generated.end()) {
            return iter->second.shapes;
        }
        return _res;
    }

    const std::vector<TopoDS_Shape>& modified(const TopoDS_Shape& s) const override
    {
        auto iter = _modified.find(s);
        if (iter != _modified.end()) {
            return iter->second.shapes;
        }
        return _res;
    }

    const std::vector<TopoDS_Shape>& projected(const TopoDS_Shape& s) const override
    {
        auto iter = _projected.find(s);
        if (iter != _projected.end()) {
            return iter->second.shapes;
        }
        return _res;
    }

    std::vector<TopoShape> shapes;
    std::unordered_set<TopoDS_Shape, ShapeHasher, ShapeHasher> shapeSet;

    struct ShapeValue
    {
        std::vector<TopoDS_Shape> shapes;
        std::unordered_set<TopoDS_Shape, ShapeHasher, ShapeHasher> shapeSet;
    };
    typedef std::unordered_map<TopoDS_Shape, ShapeValue, ShapeHasher, ShapeHasher> ShapeMap;
    ShapeMap _generated;
    std::unordered_set<TopoDS_Shape, ShapeHasher, ShapeHasher> _generatedShapes;
    ShapeMap _modified;
    std::unordered_set<TopoDS_Shape, ShapeHasher, ShapeHasher> _modifiedShapes;
    ShapeMap _projected;
    std::unordered_set<TopoDS_Shape, ShapeHasher, ShapeHasher> _projectedShapes;
};

/** Generic shape mapper from a given source to an output shape
 */
struct PartExport GenericShapeMapper: ShapeMapper
{
    /// Populate the map with a given source shape to an output shape
    void init(const TopoShape& src, const TopoDS_Shape& dst);
};

/** History of a sweep up to a shape built without BRepFeat: the profile swept past the up-to
 *  shape, split by it, and the solids that start at the profile kept (a prism up to a freeform
 *  face, ops#353; a PartDesign Revolution up to a face, ops#293).
 *
 *  Pieces in the solids left out don't count, so a side face that keeps one piece keeps its name.
 *  The far end's edges and vertices, where the faces and edges that the profile's edges and
 *  vertices generate meet the up-to shape, are those profile elements' projections (PRJ), as
 *  BRepFeat named them. Generated from the side faces instead, a far edge had the profile edge in
 *  its ancestry, and the solver took it for the profile's own edge silently (ops#334).
 *
 *  Given the up-to shape, the far caps, its pieces in the solids that start at a profile face,
 *  are that face's projections too, as BRepFeat names the top (the prism, ops#360). Named only
 *  as pieces of the up-to shape (MOD), they were told apart by a counter in the result's face
 *  order, which follows the profile's faces, sorted by area: a sketch edit that reordered them
 *  moved a reference to another cap silently.
 *
 *  A profile face whose cap the up-to shape cuts into several pieces (a shell's faces, a hole in
 *  the up-to face) has one projection per piece. Each such piece carries marks, the elements of
 *  the inputs that bound it (marksOf()), since a counter in the pieces' order shifts when an edit
 *  adds or removes a piece (ops#360, PR 340 round 1). The marks are only what tells it apart
 *  from the other caps (round 2): a piece alone on its face of the up-to shape is marked by that
 *  face, others by the edges that bound it too, and pieces with the same marks still by the
 *  duplicate counter (counterOf()).
 *
 *  A profile edge whose far edge the up-to shape cuts into several pieces (a shell's faces meet
 *  under it, it crosses a hole) has its pieces marked the same way (ops#386): by the face of the
 *  up-to shape each lies on, the up-to shape's edges through its ends, and the start cap's
 *  vertices whose projections end it. Told apart by a counter in the splitter's order, which
 *  follows the up-to shape's faces, a reference followed another piece silently when one went
 *  or the shell's faces were reordered. And each such piece has the duplicate counter of its
 *  place along the edge among how many there are (PR 366 round 2): an up-to shape without
 *  names marks a piece by its face's index, which a rebuild in another order gives to another
 *  face, so the marks alone named another piece then; with the place and the count, such a name
 *  is no piece's, or the same place's.
 */
class PartExport UpToSplitMapper: public MapperMaker
{
public:
    /// `firstShape` gives the sweep's copy of an element of the profile, as the sweep's
    /// FirstShape(S) does (BRepPrimAPI_MakePrism, BRepPrimAPI_MakeRevol); `result` is the kept
    /// solids. Without `upTo`, the far caps are left to the caller's sources (the Revolution's
    /// up-to face isn't one, so its caps take their edges' names). `along` is the prism's
    /// direction, which orders a far edge's pieces along it
    UpToSplitMapper(
        BRepAlgoAPI_Splitter& splitter,
        BRepBuilderAPI_MakeShape& sweep,
        const std::function<TopoDS_Shape(const TopoDS_Shape&)>& firstShape,
        const TopoDS_Shape& profile,
        const TopoDS_Shape& result,
        const TopoDS_Shape& upTo = TopoDS_Shape(),
        const std::optional<gp_Dir>& along = std::nullopt
    );
    const std::vector<TopoDS_Shape>& modified(const TopoDS_Shape& s) const override;
    const std::vector<TopoDS_Shape>& generated(const TopoDS_Shape& s) const override;
    const std::vector<TopoDS_Shape>& projected(const TopoDS_Shape& s) const override;
    /// The elements of the inputs that tell a far cap apart from the other pieces of its profile
    /// face's cap: the up-to shape's face it is a piece of and the edges it is bounded by, as the
    /// start cap's edges whose projections they are and the up-to shape's edges they are pieces
    /// of. For a piece of a far edge, the up-to shape's faces it lies on, its edges through the
    /// piece's ends and the start cap's vertices whose projections they are. Empty for a cap or
    /// a far edge in one piece, and for any other element
    std::vector<TopoDS_Shape> marksOf(const TopoDS_Shape& piece) const;
    /// For a far cap whose marks other pieces of its cap share, the duplicate counter of its
    /// name: how many share them and its place among them, by their centres. For a piece of a
    /// far edge in several pieces, how many there are and its place along the edge. 0 otherwise
    int counterOf(const TopoDS_Shape& piece) const;
    /// True if `shape` is a far cap, bound as a projection; a face of the up-to shape the split
    /// leaves whole is one too
    bool isFarCap(const TopoDS_Shape& shape) const;

    /// The pieces the split leaves of the faces of `shape`; a face it doesn't cut is its own
    static TopTools_IndexedMapOfShape piecesOf(
        BRepAlgoAPI_Splitter& splitter,
        const TopoDS_Shape& shape
    );
    /// The kept solids as one shape: the solid, or a compound of them
    static TopoDS_Shape keptShape(const std::vector<TopoDS_Shape>& solids);

private:
    /// Binds the far caps; returns the caps in several pieces that need marks
    std::vector<TopTools_ListOfShape> bindFarCaps(
        BRepAlgoAPI_Splitter& splitter,
        const std::function<TopoDS_Shape(const TopoDS_Shape&)>& firstShape,
        const TopoDS_Shape& profile,
        const TopoDS_Shape& result,
        const TopoDS_Shape& upTo,
        const TopTools_MapOfShape& seams
    );
    void markCaps(
        const std::vector<TopTools_ListOfShape>& severalPieces,
        const TopTools_DataMapOfShapeListOfShape& sources
    );
    void markFarEdges(
        BRepAlgoAPI_Splitter& splitter,
        const TopoDS_Shape& upTo,
        const std::vector<TopTools_ListOfShape>& severalPieces,
        const TopTools_DataMapOfShapeListOfShape& sources
    );

    TopTools_IndexedMapOfShape kept;
    TopTools_MapOfShape farEnd;
    TopTools_MapOfShape farCaps;
    TopTools_DataMapOfShapeListOfShape projections;
    /// A far edge's or far vertex's source: the start cap's element it is the projection of
    TopTools_DataMapOfShapeShape farSources;
    /// The marks and duplicate counters of far caps and far edge pieces
    TopTools_DataMapOfShapeListOfShape pieceMarks;
    TopTools_DataMapOfShapeInteger pieceCounters;
    std::optional<gp_Dir> along;
};

/// Parameters for TopoShape::makeElementFilledFace()
struct PartExport TopoShape::BRepFillingParams
{
    /** Optional initial surface to begin the construction of the surface for the filled face.
     *
     *  It is useful if the surface resulting from construction for the
     *  algorithm is likely to be complex. The support surface of the face
     *  under construction is computed by a deformation of Surf which satisfies
     *  the given constraints. The set of bounding edges defines the wire of
     *  the face. If no initial surface is given, the algorithm computes it
     *  automatically. If the set of edges is not connected (Free constraint),
     *  missing edges are automatically computed. Important: the initial
     *  surface must have orthogonal local coordinates, i.e. partial
     *  derivatives dS/du and dS/dv must be orthogonal at each point of
     *  surface. If this condition breaks, distortions of resulting surface are
     *  possible
     */
    TopoShape surface;
    /** Optional map from input edge to continutity order. The default
     *  continuity order is TopoShape::Continuity::C0.
     */
    std::unordered_map<TopoDS_Shape, TopoShape::Continuity, ShapeHasher, ShapeHasher> orders;
    /// Optional map from input shape to face used as support
    std::unordered_map<TopoDS_Shape, TopoDS_Shape, ShapeHasher, ShapeHasher> supports;
    /// Optional begin index to the input shapes to be used as the boundary of the filled face.
    int boundary_begin = -1;
    /// Optional end index (last index + 1) to the input shapes to be used as the boundary of the
    /// filled face.
    int boundary_end = -1;
    /// The energe minimizing criterion degree;
    unsigned int degree = 3;
    /// The number of points on the curve NbPntsOnCur
    unsigned int ptsoncurve = 15;
    /// The number of iterations NbIter
    unsigned int numiter = 2;
    /// The Boolean Anisotropie
    bool anisotropy = false;
    /// The 2D tolerance Tol2d
    double tol2d = 1e-5;
    /// The 3D tolerance Tol3d
    double tol3d = 1e-4;
    /// The angular tolerance TolAng
    double tolG1 = 0.01;
    /// The tolerance for curvature TolCur
    double tolG2 = 0.1;
    /// The highest polynomial degree MaxDeg
    unsigned int maxdeg = 8;
    /** The greatest number of segments MaxSeg.
     *
     * If the Boolean Anistropie is true, the algorithm's performance is better
     * in cases where the ratio of the length U and the length V indicate a
     * great difference between the two. In other words, when the surface is,
     * for example, extremely long.
     */
    unsigned int maxseg = 9;
};


}  // namespace Part
