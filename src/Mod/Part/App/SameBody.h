// SPDX-License-Identifier: LGPL-2.1-or-later

#pragma once

#include <string>
#include <utility>
#include <vector>

#include <Mod/Part/PartGlobal.h>

class TopoDS_Shape;

/** Are two shapes the same body, only divided into other faces, edges or vertices? (FreeCAD-CH,
 * ops#1530; the reasoning is in the ops repo's notes/upgrade-check-quiet-1530.md.)
 *
 * The elements both shapes have alike are left out. Every sample point of a remaining face has to
 * lie on a remaining face of the other shape, both ways, and the face has to look the same way
 * there; the remaining faces have to have the same total area. Edges of no face, the rim of faces
 * outside any solid, and vertices of no edge are compared the same way. That proves it for planes,
 * cylinders, cones, spheres and tori; a free-form face is sampled in each of its knot spans.
 */
namespace Part
{

struct SameBodyResult
{
    enum class State
    {
        Same,      ///< the same body, only divided differently
        Changed,   ///< a point, a side or a total differs
        Unsettled  ///< the time ran out, or the test failed on it: nothing is known
    };
    State state = State::Unsettled;
    std::string why;
    /// Same: the farthest a point lay off the other shape. Changed: how far the point that decided
    /// it lies off the other shape, or -1 where no distance decided it
    double distance = -1.0;
    int before = 0;  ///< faces (or edges) of the first shape that the second has not alike
    int after = 0;   ///< and the other way round
};

/** One result per pair. A point counts as on the other shape within the larger of absolute and
 * relative times the shape's size. The pairs are worked on in parallel, the small ones first, for
 * at most seconds in all.
 */
PartExport std::vector<SameBodyResult> sameBodies(
    const std::vector<std::pair<TopoDS_Shape, TopoDS_Shape>>& pairs,
    double seconds,
    double absolute = 1e-5,
    double relative = 1e-8
);

}  // namespace Part
