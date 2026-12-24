// SPDX-License-Identifier: LGPL-2.1-or-later

/** A fillet's walked blend cut at a wall's seam, joined into one surface (ops#1223, class R).
 *
 * OCCT's fillet walks a blend along a contour and cuts it into faces where a wall's seam edge ends
 * on the contour. Pieces of a circle's blend are torus halves on one surface, which the refine
 * merges; pieces of a curve's blend are separately approximated B-spline surfaces, which it doesn't.
 * Onshape's fillet makes one face there. Each group of such pieces (a chain, or a ring round a
 * closed contour) whose surfaces meet exactly and with matching derivatives is put on one joined
 * surface, C1 across the joints, through a shape modification: the topology and the subshape order
 * stay, so the element map does too, and the refine then merges the group as it merges the torus
 * halves (`notes/r-blend-seam-join-1223.md`).
 */

#ifndef PART_BLENDSEAMJOIN_H
#define PART_BLENDSEAMJOIN_H

#include <string>
#include <vector>

#include <Geom_BSplineSurface.hxx>
#include <TopoDS_Face.hxx>
#include <TopoDS_Shape.hxx>

#include <Mod/Part/PartGlobal.h>

namespace Part::BlendSeamJoin
{

struct Report
{
    int groups = 0;    ///< groups joined
    int faces = 0;     ///< faces put on joined surfaces
    int rings = 0;     ///< of the groups, rings
    int declined = 0;  ///< joints that met the topological test and failed a geometric one
    double deviation = 0.0;  ///< the joined surfaces' largest distance from OCCT's faces
    std::string reason;      ///< why the last declined joint or group was declined
    TopoDS_Shape shape;      ///< the result; null where nothing was joined
    /// The blend faces as they are in `shape` (the input's where not modified), in the input's order
    std::vector<TopoDS_Face> blendFaces;
    /// The joined surfaces, one per group (each piece's face holds a copy)
    std::vector<Handle(Geom_BSplineSurface)> surfaces;
};

/** Join the fillet's blend faces cut at wall seams. `blendFaces` are the faces the fillet generated,
 * subshapes of `shape`. Nothing is changed (`shape` null) unless a group passes every test and the
 * modified shape is valid
 */
PartExport Report join(const TopoDS_Shape& shape, const std::vector<TopoDS_Face>& blendFaces);

/** The join runs only while a scope is open on this thread (ops#1223, ruling (i)): a PartDesign
 * Fillet opens one when its own refine will run, which merges each joined group into one face and
 * names it. Anywhere else (Part's fillet, a Fillet with Refine off) OCCT's pieces stay as they
 * are: a shared surface left in an unrefined result would be merged by a later refine with no join
 * name (review pr615-r3 T1). The scope keeps the surfaces its joins made, so the Fillet renames
 * only the faces a join made (r3 T3) and can tell when a group was left unmerged (from the names
 * of the pieces on each joined surface)
 */
class PartExport Scope
{
public:
    Scope();
    ~Scope();
    Scope(const Scope&) = delete;
    Scope& operator=(const Scope&) = delete;

    /// The innermost open scope on this thread, or null
    static Scope* current();
    /// Keep the surfaces a join made
    void record(const Report& report);
    /// The index of the joined surface `face` lies on, or -1
    int surfaceOf(const TopoDS_Face& face) const;
    bool empty() const
    {
        return surfaces.empty();
    }

private:
    std::vector<Handle(Geom_BSplineSurface)> surfaces;
    Scope* previous;
};

/// No scope open on this thread while it lives, the outer ones back after it (ops#1385 review: the
/// fillet witness, built inside its fillet's write, joins only where it opens its own scope)
class PartExport Closed
{
public:
    Closed();
    ~Closed();
    Closed(const Closed&) = delete;
    Closed& operator=(const Closed&) = delete;

private:
    Scope* kept;
};

}  // namespace Part::BlendSeamJoin

#endif  // PART_BLENDSEAMJOIN_H
