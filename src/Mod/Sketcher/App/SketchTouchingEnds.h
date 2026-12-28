// SPDX-License-Identifier: LGPL-2.1-or-later

#ifndef SKETCHER_SKETCHTOUCHINGENDS_H
#define SKETCHER_SKETCHTOUCHINGENDS_H

#include <memory>
#include <utility>
#include <vector>

#include <Base/Vector3D.h>
#include <Mod/Part/App/Geometry.h>

#include "GeoEnum.h"

namespace Sketcher
{

class Constraint;

/** FreeCAD-CH (ops#1557, ops#1561; notes/sketcher-touching-corner-1557.md): ends of lines and arcs,
 *  tied together, that the constraints hold on two curves which only touch there. The place is a
 *  double root: moved by s along the curves, an end misses them by s^2 / 2R, so the solver's bar of
 *  1e-10 leaves it anywhere within 4.5e-5 at 10 mm.
 */
struct TouchingEnds
{
    std::vector<std::pair<int, PointPos>> ends;  ///< internal lines' and arcs' ends, never empty
    int round = -1;            ///< the circle or arc, an index into the geometry list
    int other = -1;            ///< the curve it touches, likewise
    Base::Vector3d place;      ///< the touching point
    Base::Vector3d along;      ///< the curves' direction there, of length 1
    double reach = 0.0;        ///< how far off the place the solver's bar can leave an end
    double off = 0.0;          ///< how far off it the farthest of the ends is
};

/// the solver's own bar for one constraint (the DogLeg's DL_tolf, GCS.cpp)
constexpr double solverBar = 1e-10;

/** The touching ends of a figure that lie within reach of their place, their ends listed in \a geometry
 *  (internal, then external geometry from the last to the first, as the solver takes it).
 *  \a bar is what the constraints were met to. Not listed, since the solver places them exactly: an end
 *  at which a Tangent is given; and since nothing can move them: ends tied to outside geometry, to
 *  a blocked curve or to one in a group or a text.
 */
std::vector<TouchingEnds> touchingEnds(
    const std::vector<Part::Geometry*>& geometry,
    int externalCount,
    const std::vector<Constraint*>& constraints,
    double bar = solverBar
);

/// Whether the constraints hold any end so that its two curves can touch there, wherever they are now:
/// most sketches have none, and are done with this one look
bool mayHaveTouchingEnds(
    const std::vector<Part::Geometry*>& geometry,
    int externalCount,
    const std::vector<Constraint*>& constraints
);

/** Those of the touching ends that lie on their place, to the wire builder's 1e-7. There the equations of
 *  such an end repeat to first order: the solver's diagnosis calls it free, or a constraint repeated
 *  or in conflict, though it has no other place. A little beside it the diagnosis is right.
 */
std::vector<TouchingEnds> endsOnTheirPlace(
    const std::vector<Part::Geometry*>& geometry,
    int externalCount,
    const std::vector<Constraint*>& constraints
);

/// A copy of \a geometry with the ends of each group \a shift times its reach beside its place
std::vector<std::unique_ptr<Part::Geometry>> besideTheirPlace(
    const std::vector<Part::Geometry*>& geometry,
    const std::vector<TouchingEnds>& groups,
    double shift
);

}  // namespace Sketcher

#endif  // SKETCHER_SKETCHTOUCHINGENDS_H
