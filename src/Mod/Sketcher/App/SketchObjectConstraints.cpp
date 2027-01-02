// SPDX-License-Identifier: LGPL-2.1-or-later

/****************************************************************************
 *                                                                          *
 *   Copyright (c) 2008 Jürgen Riegel <juergen.riegel@web.de>               *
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

#include <algorithm>
#include <cmath>
#include <functional>
#include <limits>

#include <BRepAdaptor_Curve.hxx>
#include <TopoDS.hxx>
#include <gp_Lin.hxx>

#include <QCoreApplication>
#include <Standard_Failure.hxx>

#include <App/Application.h>
#include <App/Document.h>
#include <App/Expression.h>
#include <App/ExpressionParser.h>
#include <App/MappedName.h>
#include <App/ObjectIdentifier.h>
#include <Base/Console.h>
#include <Base/Tools.h>
#include <Base/Vector3D.h>
#include <Mod/Part/App/BodyBase.h>
#include <Mod/Part/App/Geometry.h>
#include <Mod/Part/App/KernelBudget.h>
#include <Mod/Part/App/TopoShapeOpCode.h>

#include <map>
#include <memory>
#include <numbers>
#include <optional>
#include <set>
#include <string>
#include <tuple>
#include <utility>

#include "ExternalGeometryFacade.h"
#include "GeoEnum.h"
#include "SketchObject.h"
#include "SketchTouchingEnds.h"
#include "SolverGeometryExtension.h"


#undef DEBUG
// #define DEBUG

// clang-format off
using namespace Sketcher;
using namespace Base;

FC_LOG_LEVEL_INIT("Sketch", true, true)

int SketchObject::hasConflicts() const
{
    // FreeCAD-CH (ops#640): a conflict solved around blocks nothing (Onshape lets a dimension of
    // a sketch that could not be solved be edited, which is how a conflict is fixed)
    if (lastSolvedAroundConflict)
        return 0;
    if (lastDoF < 0)// over-constrained sketch
        return -2;
    if (solvedSketch.hasConflicts())// conflicting constraints
        return -1;

    return 0;
}

void SketchObject::retrieveSolverDiagnostics()
{
    lastHasConflict = solvedSketch.hasConflicts();
    lastHasRedundancies = solvedSketch.hasRedundancies();
    lastHasPartialRedundancies = solvedSketch.hasPartialRedundancies();
    lastHasMalformedConstraints = solvedSketch.hasMalformedConstraints();
    lastConflicting = solvedSketch.getConflicting();
    lastRedundant = solvedSketch.getRedundant();
    lastPartiallyRedundant = solvedSketch.getPartiallyRedundant();
    lastMalformedConstraints = solvedSketch.getMalformedConstraints();
}

// FreeCAD-CH (ops#656): whether a Midpoint's point is off the middle of its arc as written
// (counterclockwise from the start to the end angle)
static bool midpointsOffTheirArcs(const SketchObject& sketch)
{
    for (const Constraint* c : sketch.Constraints.getValues()) {
        if (c->Type != Midpoint) {
            continue;
        }
        const Part::Geometry* geo = sketch.getGeometry(c->Second);
        if (!geo || !geo->is<Part::GeomArcOfCircle>()) {
            continue;
        }
        const auto* arc = static_cast<const Part::GeomArcOfCircle*>(geo);
        double first = 0.0;
        double last = 0.0;
        arc->getRange(first, last, /*emulateCCWXY=*/true);
        const double angle = (first + last) / 2.0;
        const Base::Vector3d middle = arc->getCenter()
            + Base::Vector3d(std::cos(angle), std::sin(angle), 0.0) * arc->getRadius();
        if ((sketch.getPoint(c->First, c->FirstPos) - middle).Length() > 1e-6) {
            return true;
        }
    }
    return false;
}

// FreeCAD-CH (ops#640): whether the solver's solution shrinks a curve the sketch has with a size
// to a point (a line with no length, an arc with no radius or whose ends meet). The solver can
// meet constraints that conflict that way: a Perpendicular between two horizontal lines holds when
// one has no length, and the rank test at the drawn parameters sees no conflict. Onshape keeps
// the lines and names the conflict (PL1d), so such a solution counts as a failed one. The size is
// the GUI's refusal's (ConflictRefusal.cpp).
static bool collapsesACurve(const SketchObject& sketch, const Sketch& solved)
{
    constexpr double size = 1e-3;
    const int count = std::min(sketch.getHighestCurveIndex() + 1, solved.getGeometrySize());
    try {
        for (int geoId = 0; geoId < count; ++geoId) {
            const Part::Geometry* drawn = sketch.getGeometry(geoId);
            if (!drawn) {
                continue;
            }
            auto at = [&](PointPos pos) { return solved.getPoint(geoId, pos); };
            if (const auto* line = dynamic_cast<const Part::GeomLineSegment*>(drawn)) {
                if ((line->getEndPoint() - line->getStartPoint()).Length() >= size
                    && (at(PointPos::end) - at(PointPos::start)).Length() < size) {
                    return true;
                }
            }
            else if (const auto* arc = dynamic_cast<const Part::GeomArcOfCircle*>(drawn)) {
                const bool sized = arc->getRadius() >= size
                    && (arc->getEndPoint() - arc->getStartPoint()).Length() >= size;
                if (sized
                    && ((at(PointPos::start) - at(PointPos::mid)).Length() < size
                        || (at(PointPos::end) - at(PointPos::start)).Length() < size)) {
                    return true;
                }
            }
        }
    }
    catch (const Base::Exception&) {
        return false;  // the solver's geometry is not the sketch's: nothing to compare
    }
    return false;
}

static std::vector<std::unique_ptr<Part::Geometry>> geometryOf(const Sketch& solved)
{
    std::vector<std::unique_ptr<Part::Geometry>> now;
    for (Part::Geometry* geo : solved.extractGeometry()) {
        now.emplace_back(geo);
    }
    return now;
}

// FreeCAD-CH (ops#1455): whether the blocked curves are where they are in @p from. A Block has no error
// to read, and a curve the constraints decide fully is not held by the solver
static bool blockedCurvesStay(
    const SketchObject& sketch,
    const Sketch& solved,
    const std::function<const Part::Geometry*(int geoId)>& from
)
{
    const std::vector<Constraint*>& constraints = sketch.Constraints.getValues();
    const auto isBlock = [](const Constraint* c) {
        return c->Type == Block && c->isActive && c->isDriving && c->First >= 0;
    };
    if (std::none_of(constraints.begin(), constraints.end(), isBlock)) {
        return true;
    }
    const auto now = geometryOf(solved);
    return std::all_of(constraints.begin(), constraints.end(), [&](const Constraint* c) {
        const Part::Geometry* was = isBlock(c) ? from(c->First) : nullptr;
        return !isBlock(c)
            || (was && c->First < static_cast<int>(now.size())
                && now[c->First]->isSame(*was, 1e-7, 1e-7));
    });
}

// FreeCAD-CH (ops#1586, notes/split-outline-1586.md): the arcs drawn in pieces, as Split leaves them: one
// starts where another ends, about one centre. By where they lie, not by the constraint that ties them,
// which can be a Coincident, a Tangent, or both ends on a third curve's. The pieces in order; not a full turn,
// nor an arc with an end where two others end
static std::vector<std::vector<int>> arcsInPieces(const SketchObject& sketch)
{
    struct Piece
    {
        int geoId;
        Base::Vector3d centre;
        Base::Vector3d start;
        Base::Vector3d end;
    };
    std::vector<Piece> arcs;
    for (int geoId = 0; geoId <= sketch.getHighestCurveIndex(); ++geoId) {
        if (const auto* arc = dynamic_cast<const Part::GeomArcOfCircle*>(sketch.getGeometry(geoId))) {
            arcs.push_back({geoId, arc->getCenter(), arc->getStartPoint(true), arc->getEndPoint(true)});
        }
    }
    std::map<int, int> next;
    std::map<int, int> previous;
    std::set<int> branching;
    for (const Piece& one : arcs) {
        for (const Piece& other : arcs) {
            const int a = one.geoId;
            const int b = other.geoId;
            if (a == b || (one.centre - other.centre).Length() > 1e-6
                || (one.end - other.start).Length() > 1e-6) {
                continue;
            }
            const auto [after, isFirst] = next.emplace(a, b);
            const auto [before, isOnly] = previous.emplace(b, a);
            if (!isFirst || !isOnly) {
                branching.insert({a, b, after->second, before->second});
            }
        }
    }
    std::vector<std::vector<int>> chains;
    for (const auto& [arc, following] : next) {
        if (previous.contains(arc)) {
            continue;
        }
        std::vector<int> chain {arc};
        for (auto it = next.find(arc); it != next.end() && chain.size() <= next.size();
             it = next.find(chain.back())) {
            chain.push_back(it->second);
        }
        if (std::ranges::none_of(chain, [&](int geoId) { return branching.contains(geoId); })) {
            chains.push_back(std::move(chain));
        }
    }
    return chains;
}

// FreeCAD-CH (ops#1586): which of the arcs in pieces lie over themselves as solved and not as drawn: an
// outer end went past a split point, and the piece there, its end now before its start, goes the long
// way round. The sweeps then add up to more than a full turn; the constraints do not tell. \a chains:
// arcsInPieces(), which stay while the drawing does
static std::vector<std::vector<int>>
arcsOverThemselves(const SketchObject& sketch, const Sketch& solved, std::vector<std::vector<int>> chains)
{
    if (chains.empty()) {
        return chains;
    }
    const auto now = geometryOf(solved);
    const auto isOver = [](const std::vector<int>& chain, const auto& at) {
        double sum = 0.0;
        const Part::GeomArcOfCircle* last = nullptr;
        for (int geoId : chain) {
            const auto* arc = dynamic_cast<const Part::GeomArcOfCircle*>(at(geoId));
            if (!arc
                || (last
                    && ((arc->getCenter() - last->getCenter()).Length() > 1e-5
                        || (arc->getStartPoint(true) - last->getEndPoint(true)).Length() > 1e-5))) {
                return false;  // no longer one circle, or nothing tied them
            }
            last = arc;
            double start = 0.0;
            double end = 0.0;
            arc->getRange(start, end, /*emulateCCW*/ true);
            sum += end - start;
        }
        return sum > 2.0 * std::numbers::pi + 1e-6;
    };
    std::erase_if(chains, [&](const std::vector<int>& chain) {
        return isOver(chain, [&](int geoId) { return sketch.getGeometry(geoId); })
            || !isOver(chain, [&](int geoId) -> const Part::Geometry* {
                   return geoId < static_cast<int>(now.size()) ? now[geoId].get() : nullptr;
               });
    });
    return chains;
}

// FreeCAD-CH (ops#1455): whether two points that a constraint holds apart lie the other way round than
// drawn, a right angle or more off: a Distance between points, a point on a round curve (from its
// centre), two round curves that touch or keep a distance (their centres). The constraint holds on
// both sides, so it does not tell. A used curve counts from its place before the edit (@p before).
static bool turnsATiedPoint(const SketchObject& sketch,
                            const Sketch& solved,
                            const std::vector<std::unique_ptr<Part::Geometry>>& before)
{
    std::map<long, const Part::Geometry*> old;
    for (const auto& geo : before) {
        old.emplace(GeometryFacade::getId(geo.get()), geo.get());
    }
    // the point the constraint reads, a round curve's centre for the curve; none for another curve
    const auto anchor = [&](int geoId, PointPos pos) {
        const Part::Geometry* geo = geoId == GeoEnum::GeoUndef ? nullptr : sketch.getGeometry(geoId);
        if (!geo || pos != PointPos::none) {
            return geo ? pos : PointPos::none;
        }
        return geo->isDerivedFrom<Part::GeomConic>() || geo->isDerivedFrom<Part::GeomArcOfConic>()
            ? PointPos::mid
            : PointPos::none;
    };
    const auto drawnAt = [&](int geoId, PointPos pos) {
        const Part::Geometry* geo = sketch.getGeometry(geoId);
        if (geoId < 0) {
            const auto found = old.find(GeometryFacade::getId(geo));
            if (found != old.end() && found->second->getTypeId() == geo->getTypeId()) {
                geo = found->second;
            }
        }
        return SketchObject::getPoint(geo, pos);
    };
    for (const Constraint* c : sketch.Constraints.getValues()) {
        if (!c->isActive || !c->isDriving
            || !(c->Type == Sketcher::Distance || c->Type == PointOnObject
                 || (c->Type == Tangent && c->FirstPos == PointPos::none))) {
            continue;
        }
        const PointPos first = anchor(c->First, c->FirstPos);
        const PointPos second = anchor(c->Second, c->SecondPos);
        if (first == PointPos::none || second == PointPos::none) {
            continue;
        }
        const Base::Vector3d drawn = drawnAt(c->Second, second) - drawnAt(c->First, first);
        const Base::Vector3d there =
            solved.getPoint(c->Second, second) - solved.getPoint(c->First, first);
        if (drawn.Length() > 1e-7 && drawn * there <= 1e-6 * drawn.Length() * there.Length()) {
            return true;
        }
    }
    return false;
}

// FreeCAD-CH (ops#1455): whether the solution lies on another side than the drawn figure: a point of
// a curve crossed a line that a constraint ties to its curve, or the square to that line at one of
// its ends, or an arc went from the short way round to the long way (or back) with no Angle of its
// own. Unsigned distances hold on both sides, so the constraints do not tell. Cautious: it also
// says so of an edit that rightly takes a point across. Internal lines, arcs, circles and points.
// `onIt`: drawn or solved this near the divide is on no side (mm). `sweeps`: whether arcs are asked.
// `namedOnly`: for an edit that takes a corner along its line past other points: only across a line, and
// only the points the constraint names (a round curve's centre for the curve), but of two curves that
// meet end to end every point
// `left` (ops#1604): filled with every side left, to compare two solutions: (line, other curve, its point,
// which divide), an arc's sweep as (arc, arc, none, 0). Then a failure is thrown, not told as a side left
using DrawnSide = std::tuple<int, int, PointPos, int>;
static bool leavesTheDrawnSide(const SketchObject& sketch,
                               const Sketch& solved,
                               double onIt = 1e-5,
                               bool sweeps = true,
                               bool namedOnly = false,
                               std::set<DrawnSide>* left = nullptr)
{
    const int count = std::min(sketch.getHighestCurveIndex() + 1, solved.getGeometrySize());
    const auto pointsOf = [&](int geoId) -> std::vector<PointPos> {
        const Part::Geometry* geo = sketch.getGeometry(geoId);
        if (dynamic_cast<const Part::GeomLineSegment*>(geo)) {
            return {PointPos::start, PointPos::end};
        }
        if (dynamic_cast<const Part::GeomArcOfCircle*>(geo)) {
            return {PointPos::start, PointPos::end, PointPos::mid};
        }
        if (dynamic_cast<const Part::GeomCircle*>(geo)) {
            return {PointPos::mid};
        }
        if (dynamic_cast<const Part::GeomPoint*>(geo)) {
            return {PointPos::start};
        }
        return {};
    };
    const auto changesSign = [&](double drawn, double now) {
        return std::abs(drawn) > onIt && std::abs(now) > onIt && (drawn < 0) != (now < 0);
    };
    // (across the line, along it from its start, along it from its end)
    const auto sides = [onIt](const Base::Vector3d& start, const Base::Vector3d& end,
                          const Base::Vector3d& point) -> std::array<double, 3> {
        Base::Vector3d dir = end - start;
        if (dir.Length() < onIt) {
            return {0.0, 0.0, 0.0};
        }
        dir.Normalize();
        const Base::Vector3d fromStart = point - start;
        return {dir.x * fromStart.y - dir.y * fromStart.x, dir * fromStart, dir * (point - end)};
    };
    try {
        std::set<int> sweepAsked;
        std::set<std::tuple<int, int, PointPos>> tied;  // a line, another curve and its point
        const auto isEnd = [](PointPos pos) {
            return pos == PointPos::start || pos == PointPos::end;
        };
        for (const Constraint* c : sketch.Constraints.getValues()) {
            if (!c->isActive || !c->isDriving) {
                continue;
            }
            if (c->Type == Angle && c->Second == GeoEnum::GeoUndef) {
                sweepAsked.insert(c->First);
            }
            const bool endToEnd =
                (c->Type == Coincident || c->Type == Tangent || c->Type == Perpendicular)
                && isEnd(c->FirstPos) && isEnd(c->SecondPos);
            const std::array<std::pair<int, PointPos>, 3> named {
                {{c->First, c->FirstPos}, {c->Second, c->SecondPos}, {c->Third, c->ThirdPos}}};
            for (const auto& [line, linePos] : named) {
                for (const auto& [other, otherPos] : named) {
                    if (line == other || line < 0 || line >= count || other < 0 || other >= count
                        || !dynamic_cast<const Part::GeomLineSegment*>(sketch.getGeometry(line))) {
                        continue;
                    }
                    for (PointPos pos : pointsOf(other)) {
                        if (!namedOnly || endToEnd || pos == otherPos
                            || (otherPos == PointPos::none && pos == PointPos::mid)) {
                            tied.emplace(line, other, pos);
                        }
                    }
                }
            }
        }
        for (const auto& [line, other, pos] : tied) {
            const auto drawn = sides(sketch.getPoint(line, PointPos::start),
                                     sketch.getPoint(line, PointPos::end),
                                     sketch.getPoint(other, pos));
            const auto now = sides(solved.getPoint(line, PointPos::start),
                                   solved.getPoint(line, PointPos::end),
                                   solved.getPoint(other, pos));
            for (std::size_t i = 0; i < (namedOnly ? 1 : drawn.size()); ++i) {
                if (changesSign(drawn[i], now[i])) {
                    if (!left) {
                        return true;
                    }
                    left->emplace(line, other, pos, static_cast<int>(i));
                }
            }
        }
        for (int geoId = 0; sweeps && geoId < count; ++geoId) {
            if (sweepAsked.count(geoId)
                || !dynamic_cast<const Part::GeomArcOfCircle*>(sketch.getGeometry(geoId))) {
                continue;
            }
            // the end's side of the line from the centre through the start: under a half turn or over
            const double drawn = sides(sketch.getPoint(geoId, PointPos::mid),
                                       sketch.getPoint(geoId, PointPos::start),
                                       sketch.getPoint(geoId, PointPos::end))[0];
            const double now = sides(solved.getPoint(geoId, PointPos::mid),
                                     solved.getPoint(geoId, PointPos::start),
                                     solved.getPoint(geoId, PointPos::end))[0];
            if (changesSign(drawn, now)) {
                if (!left) {
                    return true;
                }
                left->emplace(geoId, geoId, PointPos::none, 0);
            }
        }
    }
    catch (const Base::Exception&) {
        if (left) {
            throw;
        }
        return true;  // nothing to compare: not taken
    }
    return left && !left->empty();
}

// FreeCAD-CH (ops#1455): whether a line of the sketch turns by a right angle or more
static bool turnsALine(const SketchObject& sketch, const Sketch& solved)
{
    for (int geoId = 0; geoId <= sketch.getHighestCurveIndex(); ++geoId) {
        if (!dynamic_cast<const Part::GeomLineSegment*>(sketch.getGeometry(geoId))) {
            continue;
        }
        const Base::Vector3d drawn =
            sketch.getPoint(geoId, PointPos::end) - sketch.getPoint(geoId, PointPos::start);
        const Base::Vector3d there =
            solved.getPoint(geoId, PointPos::end) - solved.getPoint(geoId, PointPos::start);
        if (drawn * there <= 1e-6 * drawn.Length() * there.Length()) {
            return true;
        }
    }
    return false;
}

// FreeCAD-CH (ops#1590): the lines with a driving plain length that a Horizontal or Vertical of their own
// holds, and that are level or upright as drawn
static std::set<int> levelSidesWithALength(const SketchObject& sketch)
{
    std::set<int> withLength;
    std::set<int> held;
    for (const Constraint* c : sketch.Constraints.getValues()) {
        if (!c->isDriving || !c->isActive || c->First < 0 || c->Second != GeoEnum::GeoUndef
            || c->FirstPos != PointPos::none) {
            continue;
        }
        if (c->Type == Sketcher::Distance) {
            withLength.insert(c->First);
        }
        else if (c->Type == Horizontal || c->Type == Vertical) {
            held.insert(c->First);
        }
    }
    std::set<int> sides;
    for (int geoId : withLength) {
        if (!held.contains(geoId)
            || !dynamic_cast<const Part::GeomLineSegment*>(sketch.getGeometry(geoId))) {
            continue;
        }
        const Base::Vector3d along =
            sketch.getPoint(geoId, PointPos::end) - sketch.getPoint(geoId, PointPos::start);
        if (along.Length() > 1e-7
            && std::min(std::abs(along.x), std::abs(along.y)) <= 1e-6 * along.Length()) {
            sides.insert(geoId);
        }
    }
    return sides;
}

// FreeCAD-CH (ops#1590): the sketch's lines that run the other way than drawn
static std::set<int> reversedLines(const SketchObject& sketch, const Sketch& solved)
{
    std::set<int> reversed;
    for (int geoId = 0; geoId <= sketch.getHighestCurveIndex(); ++geoId) {
        if (!dynamic_cast<const Part::GeomLineSegment*>(sketch.getGeometry(geoId))) {
            continue;
        }
        const Base::Vector3d drawn =
            sketch.getPoint(geoId, PointPos::end) - sketch.getPoint(geoId, PointPos::start);
        const Base::Vector3d there =
            solved.getPoint(geoId, PointPos::end) - solved.getPoint(geoId, PointPos::start);
        if (drawn * there < 0.0) {
            reversed.insert(geoId);
        }
    }
    return reversed;
}

// FreeCAD-CH (ops#658): what a datum constrains, to tell it from another constraint at its index
static std::array<int, 7> datumIdentity(const Constraint& c)
{
    return {static_cast<int>(c.Type),
            c.First,
            static_cast<int>(c.FirstPos),
            c.Second,
            static_cast<int>(c.SecondPos),
            c.Third,
            static_cast<int>(c.ThirdPos)};
}

// what lastSolvedDatums holds: each constraint, with its value if it is a driving dimension
static std::vector<std::pair<std::array<int, 7>, double>> datumsOf(const std::vector<Constraint*>& constraints)
{
    std::vector<std::pair<std::array<int, 7>, double>> datums;
    datums.reserve(constraints.size());
    for (const Constraint* c : constraints) {
        const bool datum = c->isDriving && c->isActive && c->isDimensional();
        datums.emplace_back(datumIdentity(*c), datum ? c->getValue() : std::numeric_limits<double>::quiet_NaN());
    }
    return datums;
}

void SketchObject::noteSavedDatums()
{
    savedDatums = datumsOf(Constraints.getValues());
}

void SketchObject::noteWalkStart()
{
    if (walkStart.met.empty()) {
        walkStart.met = savedDatums;  // ops#1554: the first solve after opening: the file's values
    }
    auto now = datumsOf(Constraints.getValues());
    walkStart.asked = now;
    if (lastSolverStatus != 0) {
        return;  // it stays as drawn, and meets what it met
    }
    if (lastSolvedAroundConflict) {
        for (int index : lastNotApplied) {
            const auto i = static_cast<std::size_t>(index);
            if (i < now.size()) {
                const bool known = i < walkStart.met.size() && walkStart.met[i].first == now[i].first;
                now[i].second = known ? walkStart.met[i].second
                                      : std::numeric_limits<double>::quiet_NaN();
            }
        }
    }
    walkStart.met = std::move(now);
}

// FreeCAD-CH (ops#656 D4 row 4): a Perpendicular or a Parallel between two lines that the solver met
// by shrinking them rather than by their angle. planegcs writes both as a product of the lines'
// directions scaled by their drawn lengths (Constraints.cpp, rescale), so a cycle of angle
// constraints that disagrees by a hair (H, Angle 30, Angle 60.00001, Perpendicular) "converges"
// with a line shrunk from 10 to 0.005 mm, or less: valid and silent or a conflict, at random with
// the solver's path, the shrunk line often over collapsesACurve's 1e-3 mm. The solver shrinks for
// any disagreement over its own 1e-10.
// - OverTheBar: the angle misses by 1e-7 rad or more on the solved lines (the bar a repeat must
//   meet, SketchObject::solve): a conflict, as a collapsed curve is (Onshape names a conflict and
//   keeps the lines, PL1d).
// - UnderTheBar: it misses by less: the cycle agrees at the bar, and the constraint is left out of
//   the solve as an agreeing repeat is (it must hold within 1e-7 at the solution).
// A legitimate solve can shrink lines too (a 100 x 100 rectangle's side set to 0.1) and then miss by
// 1e-10 over the shrink, the solver's scaled bar: told apart by solving again from the solution,
// rescaled at its lengths (shrinksAgain), where a consistent sketch stays and a cycle shrinks again.
enum class Shrunk
{
    No,
    UnderTheBar,
    OverTheBar,
};

struct ShrinkFind
{
    Shrunk level = Shrunk::No;
    int index = -1;  // the constraint, 0-based
};

namespace
{
// the two lines of a line-line Perpendicular or Parallel the solve holds, drawn at least 1e-3 long
// (collapsesACurve's size)
bool linePair(const SketchObject& sketch,
              const Sketch& solved,
              int index,
              const Constraint* c,
              double& drawnProduct)
{
    if ((c->Type != Perpendicular && c->Type != Parallel) || !c->isActive || !c->isDriving
        || c->FirstPos != PointPos::none || c->SecondPos != PointPos::none
        || c->Third != GeoEnum::GeoUndef || (c->First < 0 && c->Second < 0)
        || c->First == GeoEnum::GeoUndef || c->Second == GeoEnum::GeoUndef
        || c->First == c->Second || solved.getSkippedConstraints().count(index)) {
        return false;
    }
    const auto* drawn1 = dynamic_cast<const Part::GeomLineSegment*>(sketch.getGeometry(c->First));
    const auto* drawn2 = dynamic_cast<const Part::GeomLineSegment*>(sketch.getGeometry(c->Second));
    if (!drawn1 || !drawn2) {
        return false;
    }
    const double length1 = (drawn1->getEndPoint() - drawn1->getStartPoint()).Length();
    const double length2 = (drawn2->getEndPoint() - drawn2->getStartPoint()).Length();
    if (!(length1 >= 1e-3 && length2 >= 1e-3)) {
        return false;
    }
    drawnProduct = length1 * length2;
    return true;
}

// FreeCAD-CH (ops#1455): how far a line-line pair is drawn from the other right angle (a Parallel
// drawn perpendicular, a Perpendicular drawn parallel), as |sin| or |cos| of the drawn angle. Step 0
// (sk14, 12-22): the diagnosis names the conflict up to about 1e-12 rad off and solves from 1e-11;
// the band is checked with margin
constexpr double saddleBand = 1e-9;
double saddleOff(const SketchObject& sketch, const Constraint* c, double drawnProduct)
{
    const auto* line1 = static_cast<const Part::GeomLineSegment*>(sketch.getGeometry(c->First));
    const auto* line2 = static_cast<const Part::GeomLineSegment*>(sketch.getGeometry(c->Second));
    const Base::Vector3d a = line1->getEndPoint() - line1->getStartPoint();
    const Base::Vector3d b = line2->getEndPoint() - line2->getStartPoint();
    return c->Type == Parallel ? std::abs(a.x * b.x + a.y * b.y) / drawnProduct
                               : std::abs(a.x * b.y - a.y * b.x) / drawnProduct;
}

// FreeCAD-CH (ops#1486): whether constraint \a index holds a sketch line to a used edge and the two
// are drawn on the saddle, as after the edge's source turned a right angle. Not one left out
bool isEdgeSaddle(const SketchObject& sketch, const Sketch& solved, int index)
{
    const Constraint* c = sketch.Constraints.getValues()[index];
    double drawnProduct = 0.0;
    return (c->First <= GeoEnum::RefExt || c->Second <= GeoEnum::RefExt)
        && linePair(sketch, solved, index, c, drawnProduct)
        && saddleOff(sketch, c, drawnProduct) < saddleBand;
}

// whether a pair's solved lines end against its side: Onshape has dot(First, Second) > 0 for a
// Parallel, cross(First, Second) > 0 for a Perpendicular. \a sense: how Onshape's edge runs against
// the pair's external line as stored (SketchObject::externalEdgeSense), 1 for two sketch lines
bool endsAgainst(const Sketch& solved, const Constraint* pair, int sense)
{
    const Base::Vector3d a =
        solved.getPoint(pair->First, PointPos::end) - solved.getPoint(pair->First, PointPos::start);
    const Base::Vector3d b =
        solved.getPoint(pair->Second, PointPos::end) - solved.getPoint(pair->Second, PointPos::start);
    return !(sense * (pair->Type == Parallel ? a * b : a.x * b.y - a.y * b.x) > 0.0);
}

// The point an end of a sketch line is tied to by Coincidents, one after another, when that point can't
// move: one of an external geometry or the origin
std::optional<Base::Vector3d> fixedPointOf(const SketchObject& sketch, int geoId, PointPos pos)
{
    std::vector<std::pair<int, PointPos>> tied {{geoId, pos}};
    for (std::size_t i = 0; i < tied.size(); ++i) {
        const auto at = tied[i];
        for (const Constraint* c : sketch.Constraints.getValues()) {
            if (c->Type != Coincident || !c->isActive) {
                continue;
            }
            const std::pair first {c->First, c->FirstPos};
            const std::pair second {c->Second, c->SecondPos};
            if (first != at && second != at) {
                continue;
            }
            const auto& other = first == at ? second : first;
            if (other.first == GeoEnum::GeoUndef || other.second == PointPos::none) {
                continue;
            }
            if (other.first < 0) {
                return sketch.getPoint(other.first, other.second);
            }
            if (std::find(tied.begin(), tied.end(), other) == tied.end()) {
                tied.push_back(other);
            }
        }
    }
    return std::nullopt;
}

// Whether a constraint joins two curves so that one goes where the other does: point on point, end to end
// at an angle, or a curve and its poles or axes
bool joinsCurves(const Constraint* c)
{
    const bool points = c->FirstPos != PointPos::none && c->SecondPos != PointPos::none;
    return c->isActive
        && (c->Type == InternalAlignment
            || ((c->Type == Coincident || c->Type == Tangent || c->Type == Perpendicular) && points));
}

// FreeCAD-CH (ops#1486): the line of each of \a pairs (edge saddles) moved, not turned, so that its
// tied end is on its point again, with what hangs on it (joinsCurves). By geometry index; a line tied at
// both ends, or at none, has no such place
std::map<int, std::unique_ptr<Part::Geometry>> carriedToTheirTies(const SketchObject& sketch,
                                                                  const std::set<int>& pairs)
{
    std::map<int, std::unique_ptr<Part::Geometry>> moved;
    const std::vector<Constraint*>& constraints = sketch.Constraints.getValues();
    auto isBlocked = [&](int geoId) {
        return GeometryFacade::getBlocked(sketch.getGeometry(geoId));
    };
    for (int index : pairs) {
        const int geoId = std::max(constraints[index]->First, constraints[index]->Second);
        const auto* line = static_cast<const Part::GeomLineSegment*>(sketch.getGeometry(geoId));
        const auto start = fixedPointOf(sketch, geoId, PointPos::start);
        const auto end = fixedPointOf(sketch, geoId, PointPos::end);
        if (moved.contains(geoId) || isBlocked(geoId) || start.has_value() == end.has_value()) {
            continue;
        }
        const Base::Vector3d shift =
            start ? *start - line->getStartPoint() : *end - line->getEndPoint();
        if (shift.Length() < 1e-7) {
            continue;
        }
        std::vector<int> hung {geoId};
        for (std::size_t i = 0; i < hung.size(); ++i) {
            for (const Constraint* c : constraints) {
                if (!joinsCurves(c) || (c->First != hung[i] && c->Second != hung[i])) {
                    continue;
                }
                const int other = c->First == hung[i] ? c->Second : c->First;
                if (other >= 0 && !isBlocked(other) && !moved.contains(other)
                    && std::find(hung.begin(), hung.end(), other) == hung.end()) {
                    hung.push_back(other);
                }
            }
        }
        for (int id : hung) {
            std::unique_ptr<Part::Geometry> copy(sketch.getGeometry(id)->clone());
            copy->translate(shift);
            moved.emplace(id, std::move(copy));
        }
        // the tied end on its point to the last digit
        static_cast<Part::GeomLineSegment*>(moved.at(geoId).get())
            ->setPoints(start ? *start : line->getStartPoint() + shift,
                        end ? *end : line->getEndPoint() + shift);
    }
    return moved;
}

// the solved lines' length product and how far their angle misses the constraint's (rad)
void solvedPair(const Sketch& solved, const Constraint* c, double& product, double& miss)
{
    const Base::Vector3d a =
        solved.getPoint(c->First, PointPos::end) - solved.getPoint(c->First, PointPos::start);
    const Base::Vector3d b =
        solved.getPoint(c->Second, PointPos::end) - solved.getPoint(c->Second, PointPos::start);
    product = a.Length() * b.Length();
    if (!(product > 0.0)) {
        miss = std::numeric_limits<double>::infinity();
        return;
    }
    const double cross = std::abs(a.x * b.y - a.y * b.x) / product;
    const double dot = std::abs(a.x * b.x + a.y * b.y) / product;
    miss = c->Type == Perpendicular ? std::atan2(dot, cross) : std::atan2(cross, dot);
}

// solved again from \a solved's solution: whether the pair of constraint \a index shrinks again
// (or the solve fails), as a cycle that disagrees does; a consistent sketch stays where it is
bool shrinksAgain(const SketchObject& sketch, const Sketch& solved, int index)
{
    const Constraint* c = sketch.Constraints.getValues()[index];
    std::vector<Part::Geometry*> internal = solved.extractGeometry(true, false);
    bool again = false;
    try {
        const std::vector<Part::Geometry*> complete = sketch.getCompleteGeometry();
        const std::size_t internalCount = sketch.getInternalGeometry().size();
        if (internal.size() == internalCount && complete.size() >= internalCount) {
            std::vector<Part::Geometry*> geometry = internal;
            geometry.insert(geometry.end(), complete.begin() + internalCount, complete.end());
            Sketch probe;
            probe.setSkippedConstraints(solved.getSkippedConstraints());
            // the Tangents in the form \a solved has them in (ops#1471)
            probe.setTangentsAtHeldPoints(
                solved.hasTangentAtHeldPoint() ? Sketch::HeldTangents::Always
                                               : Sketch::HeldTangents::Never);
            // lines turned round that the constraints don't say yet (ops#1523)
            probe.setTurnedLines(solved.getTurnedLines());
            probe.setUpSketch(geometry, sketch.Constraints.getValues(), sketch.getExternalGeometryCount());
            double before = 0.0;
            double after = 0.0;
            double miss = 0.0;
            solvedPair(probe, c, before, miss);
            if (probe.solve() != 0) {
                again = true;
            }
            else {
                solvedPair(probe, c, after, miss);
                again = after < 0.5 * before;
            }
        }
    }
    catch (const Base::Exception&) {
        again = false;  // nothing to compare: the solver's measure stands
    }
    for (Part::Geometry* geo : internal) {
        delete geo;
    }
    return again;
}
}  // namespace

static ShrinkFind meetsAnAngleByShrinking(const SketchObject& sketch, const Sketch& solved)
{
    ShrinkFind found;
    double worst = -1.0;
    try {
        const std::vector<Constraint*>& constraints = sketch.Constraints.getValues();
        for (int index = 0; index < static_cast<int>(constraints.size()); ++index) {
            const Constraint* c = constraints[index];
            double drawn = 0.0;
            if (!linePair(sketch, solved, index, c, drawn)) {
                continue;
            }
            double product = 0.0;
            double miss = 0.0;
            solvedPair(solved, c, product, miss);
            if (!(product < 0.5 * drawn) || !(miss > worst)) {
                continue;  // not shrunk (the solver's own measure stands), or a smaller miss
            }
            worst = miss;
            found.index = index;
        }
        if (found.index < 0 || !shrinksAgain(sketch, solved, found.index)) {
            return {};
        }
    }
    catch (const Base::Exception&) {
        return {};  // the solver's geometry is not the sketch's: nothing to compare
    }
    found.level = worst < 1e-7 ? Shrunk::UnderTheBar : Shrunk::OverTheBar;  // NaN: over
    return found;
}

// FreeCAD-CH (ops#1455 round 2, R2; Onshape O1f): the tags of the line-line pairs drawn on the
// saddle (within the band of the other right angle) that \a solved met by shrinking their lines to
// under half the drawn length product. With the lengths free the solve has no conflict to name and
// shrinks a line instead of turning it; Onshape turns it and keeps its length.
static std::vector<int> shrunkSaddlePairs(const SketchObject& sketch, const Sketch& solved)
{
    std::vector<int> tags;
    try {
        const std::vector<Constraint*>& constraints = sketch.Constraints.getValues();
        for (int index = 0; index < static_cast<int>(constraints.size()); ++index) {
            const Constraint* c = constraints[index];
            double drawn = 0.0;
            if (!linePair(sketch, solved, index, c, drawn) || !(saddleOff(sketch, c, drawn) < saddleBand)) {
                continue;
            }
            double product = 0.0;
            double miss = 0.0;
            solvedPair(solved, c, product, miss);
            if (product < 0.5 * drawn) {
                tags.push_back(index + 1);
            }
        }
    }
    catch (const Base::Exception&) {
        return {};  // the solver's geometry is not the sketch's: nothing to compare
    }
    return tags;
}

// FreeCAD-CH (ops#656 D4 row 4): whether constraint \a index, a line-line Perpendicular or Parallel,
// holds within 1e-7 rad on \a solved's lines without them shrinking to under half the drawn ones
static bool holdsAsAnAngle(const SketchObject& sketch, const Sketch& solved, int index)
{
    try {
        const Constraint* c = sketch.Constraints.getValues()[index];
        const auto* drawn1 = dynamic_cast<const Part::GeomLineSegment*>(sketch.getGeometry(c->First));
        const auto* drawn2 = dynamic_cast<const Part::GeomLineSegment*>(sketch.getGeometry(c->Second));
        if (!drawn1 || !drawn2) {
            return false;
        }
        const double drawn = (drawn1->getEndPoint() - drawn1->getStartPoint()).Length()
            * (drawn2->getEndPoint() - drawn2->getStartPoint()).Length();
        double product = 0.0;
        double miss = 0.0;
        solvedPair(solved, c, product, miss);
        return miss < 1e-7 && !(product < 0.5 * drawn);
    }
    catch (const Base::Exception&) {
        return false;
    }
}

// FreeCAD-CH (ops#640): leaves the constraints of a conflict out of the solve and solves the rest.
// The solver's conflicting set is a superset of the conflict (it can hold the corners'
// coincidences and dimensions the conflict does not involve), so:
// 0. where a line is held to a used edge that turned a right angle, that Parallel or Perpendicular
//    alone is left out, if the line then keeps its direction (ops#1486);
// 1. every constraint of the set (conflicting, redundant, partially redundant) that the drawn
//    geometry does not satisfy is left out at once and the satisfied ones are kept: the conflict's
//    entities stay as drawn (Onshape SK7b, SK8b, PL1d; oracle 10b q-a: Horizontal + Angle 30 leaves
//    the line as drawn), kept only when that alone resolves the conflict;
// 2. otherwise the same rule over the whole sketch, for a conflict the diagnosis misses: what does
//    not hold as drawn is left out and put back one at a time (below); also called with no tags
//    for a solve that does not converge with no diagnosis;
// 3. otherwise the newest constraint still in conflict is left out, one per diagnosis (at most 10
//    such steps, then all that is still in conflict).
// \a keepsArcsApart (ops#1586): nor is a solution taken whose arcs in pieces lie over themselves.
// A redundant constraint that does not hold is left out the same way. Returns false, with nothing
// left out, when the rest still fails (malformed, no convergence).
bool SketchObject::solveAroundConflict(const std::vector<int>& tags,
                                       bool keepsArcsApart,
                                       bool wholeFails)
{
    const std::vector<Constraint*>& constraints = Constraints.getValues();
    const int count = static_cast<int>(constraints.size());
    auto indicesOf = [&](const std::vector<int>& list, const std::set<int>& skipped) {
        std::vector<int> indices;  // 0-based, not yet left out
        for (int tag : list) {
            const int index = tag - 1;
            if (index >= 0 && index < count && !skipped.count(index)) {
                indices.push_back(index);
            }
        }
        return indices;
    };
    std::vector<int> pending;  // tags still in conflict (or failing repeats) after an attempt
    const auto arcs = keepsArcsApart ? arcsInPieces(*this) : std::vector<std::vector<int>>();
    auto attemptFrom = [&](const std::vector<Part::Geometry*>& start, const std::set<int>& skipped) {
        solvedSketch.setSkippedConstraints(skipped);
        solvedSketch.setUpSketch(start, constraints, getExternalGeometryCount());
        pending.clear();
        if (solvedSketch.hasMalformedConstraints()) {
            return false;
        }
        if (solvedSketch.hasConflicts()) {
            pending = solvedSketch.getConflicting();
            return false;
        }
        if (wholeFails && skipped.empty() && !solvedSketch.hasRedundancies()) {
            return false;  // ops#1603: the same solve again, four methods that all fail
        }
        const int status = solvedSketch.solve();
        if (status == 0 && !collapsesACurve(*this, solvedSketch)
            && arcsOverThemselves(*this, solvedSketch, arcs).empty()
            && meetsAnAngleByShrinking(*this, solvedSketch).level != Shrunk::OverTheBar) {
            const std::vector<int>& redundant = solvedSketch.getRedundant();
            const bool allHold = std::all_of(redundant.begin(), redundant.end(), [&](int tag) {
                return std::abs(solvedSketch.calculateConstraintError(tag)) < 1e-7;
            });
            if (allHold) {
                lastSolverStatus = status;
                lastSolvedAroundConflict = true;
                lastNotApplied = skipped;  // ops#1455 PR 4: what the marks call not applied
                return true;
            }
        }
        if (solvedSketch.hasRedundancies()) {
            pending = solvedSketch.getRedundant();
        }
        return false;
    };
    auto attempt = [&](const std::set<int>& skipped) {
        return attemptFrom(getCompleteGeometry(), skipped);
    };

    // 0. (ops#1486) The passes below leave out all that the drawing misses, the line's length with the
    //    pair, and pull the line's end over to the edge's: the line tilts off the saddle, and the next
    //    recompute, with no conflict left to name, turns it to the nearer side, silently. So first the
    //    pair alone is left out, from the drawn geometry, then from the line moved along with its tie.
    //    Taken only where the solution set up anew names the pair again: the warning stays until the
    //    user settles it. Otherwise nothing is kept of it.
    std::set<int> edgePairs;
    if (lastHasConflict && !lastSolveHeld) {  // held as saved (ops#1557): left out as before
        solvedSketch.setSkippedConstraints({});
        for (int index : indicesOf(tags, {})) {
            if (isEdgeSaddle(*this, solvedSketch, index)) {
                edgePairs.insert(index);
            }
        }
    }
    if (!edgePairs.empty()) {
        auto isNamedAgain = [&]() {
            std::vector<std::unique_ptr<Part::Geometry>> placed;
            for (Part::Geometry* geo : solvedSketch.extractGeometry()) {
                placed.emplace_back(geo);
            }
            std::vector<Part::Geometry*> start = getCompleteGeometry();
            for (std::size_t i = 0; i < placed.size() && i < start.size(); ++i) {
                start[i] = placed[i].get();
            }
            Sketch probe;
            probe.setUpSketch(start, constraints, getExternalGeometryCount());
            const std::vector<int>& named = probe.getConflicting();
            return std::all_of(edgePairs.begin(), edgePairs.end(), [&](int index) {
                return std::find(named.begin(), named.end(), index + 1) != named.end();
            });
        };
        const int statusBefore = lastSolverStatus;
        if (attempt(edgePairs) && isNamedAgain()) {
            return true;
        }
        const auto moved = carriedToTheirTies(*this, edgePairs);
        if (!moved.empty()) {
            std::vector<Part::Geometry*> start = getCompleteGeometry();
            for (const auto& [geoId, geo] : moved) {
                start[geoId] = geo.get();
            }
            if (attemptFrom(start, edgePairs) && isNamedAgain()) {
                return true;
            }
        }
        lastSolverStatus = statusBefore;
        lastSolvedAroundConflict = false;
        lastNotApplied.clear();
    }

    // 1. As drawn: every driving constraint of the failing group that the drawn geometry does not
    //    satisfy is left out, the ones it satisfies are kept, so the conflict's entities stay as drawn.
    std::set<int> unsatisfied;
    solvedSketch.setSkippedConstraints({});
    solvedSketch.setUpSketch(getCompleteGeometry(), constraints, getExternalGeometryCount());
    std::vector<int> group = tags;
    for (const std::vector<int>* list : {&solvedSketch.getConflicting(),
                                         &solvedSketch.getRedundant(),
                                         &solvedSketch.getPartiallyRedundant()}) {
        group.insert(group.end(), list->begin(), list->end());
    }
    for (int index : indicesOf(group, {})) {
        // parameters are still the drawn ones (set up, not solved); NaN counts as not satisfied
        const double error = solvedSketch.calculateConstraintError(index + 1);
        if (constraints[index]->isDriving && !(std::abs(error) < 1e-7)) {
            unsatisfied.insert(index);
        }
    }
    if (!unsatisfied.empty() && attempt(unsatisfied)) {
        return true;
    }

    // 2. As drawn, by putting back: planegcs finds a conflict by rank at the drawn parameters
    //    only, so its lists can name none of the constraints that fail as drawn (Horizontal +
    //    Angle 30 on a line drawn horizontal names only the Horizontal) or nothing at all (the
    //    same pair on a line drawn at 10 degrees: the solve does not converge). Every driving
    //    constraint the drawn geometry does not satisfy is left out, then each is put back,
    //    oldest first, and kept when the rest still solves. One that does not is left out with
    //    the ones put back before it whose removal lets it solve: the conflict's members that do
    //    not hold as drawn, as pass 1 leaves out (oracle 10b q-a).
    {
        solvedSketch.setSkippedConstraints({});
        solvedSketch.setUpSketch(getCompleteGeometry(), constraints, getExternalGeometryCount());
        std::vector<int> drawnFails;  // ascending, so oldest first
        for (int index = 0; index < count; ++index) {
            // a constraint the solver does not hold (NaN: on fixed geometry only) changes nothing
            const double error = solvedSketch.calculateConstraintError(index + 1);
            if (constraints[index]->isDriving && !std::isnan(error) && !(std::abs(error) < 1e-7)) {
                drawnFails.push_back(index);
            }
        }
        // bounded: each put-back is a solve of the whole sketch
        std::set<int> out(drawnFails.begin(), drawnFails.end());
        if (!drawnFails.empty() && drawnFails.size() <= 64 && attempt(out)) {
            std::vector<int> back;
            std::set<int> leftOut;
            for (int index : drawnFails) {
                out.erase(index);
                if (attempt(out)) {
                    back.push_back(index);
                    continue;
                }
                std::vector<int> members {index};
                for (int earlier : back) {
                    std::set<int> trial = out;
                    trial.insert(earlier);
                    if (attempt(trial)) {
                        members.push_back(earlier);
                    }
                }
                for (int member : members) {
                    out.insert(member);
                    leftOut.insert(member);
                    back.erase(std::remove(back.begin(), back.end(), member), back.end());
                }
            }
            lastSolvedAroundConflict = false;
            if (keepsArcsApart && leftOut.empty() && attempt(out)) {
                lastSolvedAroundConflict = false;  // with every constraint after all
                return true;
            }
            if (!leftOut.empty() && attempt(out)) {
                // the marks and messages name what was left out, with the diagnosis
                std::set<int> named(lastConflicting.begin(), lastConflicting.end());
                for (int index : leftOut) {
                    named.insert(index + 1);
                }
                lastConflicting.assign(named.begin(), named.end());
                lastHasConflict = true;
                return true;
            }
        }
        lastSolvedAroundConflict = false;
    }

    std::set<int> skipped;
    pending = tags;
    for (int step = 0; step < 32; ++step) {
        const std::vector<int> candidates = indicesOf(pending, skipped);
        if (candidates.empty()) {
            break;
        }
        if (step < 10) {
            skipped.insert(*std::max_element(candidates.begin(), candidates.end()));
        }
        else {
            skipped.insert(candidates.begin(), candidates.end());
        }
        if (attempt(skipped)) {
            return true;
        }
    }
    // the rest fails too: the sketch stays in error, set up as the diagnosis found it
    lastNotApplied.clear();
    solvedSketch.setSkippedConstraints({});
    solvedSketch.setUpSketch(getCompleteGeometry(), constraints, getExternalGeometryCount());
    return false;
}

namespace
{

// The Pad or Pocket with this ID when it is a plain prism, the only extrudes whose edges' directions
// were read in both programs: by length or through all, no taper, along the sketch's normal; nullptr
// otherwise. A symmetric Pocket is out: Onshape's runs by a switch FreeCAD does not have. Sketcher
// does not link PartDesign, so the properties are read by name; the type is looked up each time, since
// it is bad until PartDesign is loaded, which can be after the first call (ops#1486).
const App::DocumentObject* plainPrism(const App::DocumentObject* feature)
{
    const Base::Type extrudeType = Base::Type::fromName("PartDesign::FeatureExtrude");
    if (!feature || extrudeType.isBad() || !feature->isDerivedFrom(extrudeType)) {
        return nullptr;
    }
    auto choice = [&](const char* name) -> std::string {
        const auto* property =
            freecad_cast<const App::PropertyEnumeration*>(feature->getPropertyByName(name));
        const char* value = property && property->hasEnums() ? property->getValueAsString() : nullptr;
        return value ? value : "";
    };
    auto straight = [&](const char* type, const char* taper) {
        const auto* angle = freecad_cast<const App::PropertyFloat*>(feature->getPropertyByName(taper));
        const std::string end = choice(type);
        return (end == "Length" || end == "ThroughAll") && angle && std::abs(angle->getValue()) < 1e-9;
    };
    const auto* custom =
        freecad_cast<const App::PropertyBool*>(feature->getPropertyByName("UseCustomVector"));
    const auto* axis = freecad_cast<const App::PropertyLinkSub*>(feature->getPropertyByName("ReferenceAxis"));
    const std::string sides = choice("SideType");
    if (!straight("Type", "TaperAngle") || !custom || custom->getValue() || !axis || axis->getValue()
        || (sides != "One side" && sides != "Two sides" && sides != "Symmetric")
        || (sides == "Two sides" && !straight("Type2", "TaperAngle2"))
        || (sides == "Symmetric"
            && feature->isDerivedFrom(Base::Type::fromName("PartDesign::Pocket")))) {
        return nullptr;
    }
    return feature;
}

// the object a name's section was made by; sections carry the ID as text
const App::DocumentObject* madeBy(const App::DocumentObject* source,
                                  const Data::DecodedMappedSection& section)
{
    const std::string& tag = section.iterationTag;
    if (tag.empty() || tag.size() > 18 || !std::all_of(tag.begin(), tag.end(), [](unsigned char c) {
            return std::isdigit(c) != 0;
        })) {
        return nullptr;
    }
    return source->getDocument()->getObjectByID(std::stol(tag));
}

bool isSection(const Data::DecodedMappedSection& section, const char* op, char type, const char* flag)
{
    return section.opCode == op && section.elementType == type && section.mapperFlags.size() == 1
        && section.mapperFlags.front() == flag;
}

// a name that is one section: an own line of a sketch ('E'; its reference is g<id>, an external
// line's is not) or a point of it ('V')
bool isSketchElement(const Data::DecodedMappedName& name, char type)
{
    if (name.size() != 1 || !isSection(name.front(), Part::OpCodes::Sketch, type, Data::MAPPER_FLAG_SOURCE)) {
        return false;
    }
    if (type == 'V') {
        return true;
    }
    const std::vector<std::string>& ids = name.front().referenceIDs;
    return ids.size() == 1 && ids.front().size() > 1 && ids.front()[0] == 'g'
        && std::isdigit(static_cast<unsigned char>(ids.front()[1])) != 0;
}

// Whether the line is a side of a rectangle drawn head to tail, as FreeCAD's rectangle tools draw it,
// its corners sharp or rounded. Onshape's corner and centre rectangles are no loop: opposite sides run
// the same way, from the first click towards the opposite one (O3i). So two of the four sides run
// against Onshape's, and which two depends on clicks that FreeCAD does not keep
bool sideOfLoopedRectangle(const SketchObject& sketch, const Part::GeomLineSegment* side)
{
    auto meet = [](const Base::Vector3d& a, const Base::Vector3d& b) {
        return (a - b).Length() < 1e-6;
    };
    const std::vector<Part::Geometry*>& geometry = sketch.getInternalGeometry();
    // whether that many more sides, each square to the one before, lead back to the side
    std::function<bool(const Part::GeomLineSegment*, int)> closes =
        [&](const Part::GeomLineSegment* line, int more) {
            std::vector<Base::Vector3d> corners {line->getEndPoint()};
            for (const Part::Geometry* geo : geometry) {
                if (const auto* arc = freecad_cast<const Part::GeomArcOfCircle*>(geo)) {
                    if (meet(arc->getStartPoint(), line->getEndPoint())) {
                        corners.push_back(arc->getEndPoint());
                    }
                    else if (meet(arc->getEndPoint(), line->getEndPoint())) {
                        corners.push_back(arc->getStartPoint());
                    }
                }
            }
            const Base::Vector3d along = line->getEndPoint() - line->getStartPoint();
            return std::any_of(geometry.begin(), geometry.end(), [&](const Part::Geometry* geo) {
                const auto* next = freecad_cast<const Part::GeomLineSegment*>(geo);
                if (!next || (next == side) != (more == 1)
                    || std::none_of(corners.begin(), corners.end(), [&](const Base::Vector3d& corner) {
                           return meet(next->getStartPoint(), corner);
                       })) {
                    return false;
                }
                const Base::Vector3d turned = next->getEndPoint() - next->getStartPoint();
                return std::abs(along * turned) < 1e-6 * along.Length() * turned.Length()
                    && (more == 1 || closes(next, more - 1));
            });
        };
    return closes(side, 4);
}

// Whether an edge with this direction, in its feature's space, runs as the sketch line it is named
// after, in both programs. The name alone does not tell: a refine that merges the line's edge with its
// mirror image keeps the name on an edge that can run the other way, and a rectangle's sides are
// drawn another way in Onshape
bool runsAsSketchLine(const App::DocumentObject* object,
                      const Data::DecodedMappedSection& section,
                      const Base::Vector3d& direction)
{
    const auto* sketch = freecad_cast<const SketchObject*>(object);
    if (!sketch) {
        return false;
    }
    const std::string id = section.referenceIDs.front().substr(1);
    for (const Part::Geometry* geo : sketch->getInternalGeometry()) {
        const auto* line = freecad_cast<const Part::GeomLineSegment*>(geo);
        if (!line || std::to_string(GeometryFacade::getId(geo)) != id) {
            continue;
        }
        Base::Vector3d drawn;
        sketch->Placement.getValue().getRotation().multVec(line->getEndPoint() - line->getStartPoint(),
                                                           drawn);
        return drawn * direction > (1.0 - 1e-6) * drawn.Length() * direction.Length()
            && !sideOfLoopedRectangle(*sketch, line);
    }
    return false;
}

}  // namespace

// The rules are measured (notes/sketcher-saddle-start-2-1455.md, O3e to O3g): an edge that is a
// sketch line, or its copy on the far cap of an extrude, runs as the line does in both programs; an
// edge an extrude sweeps from a sketch corner runs along the extrude here and against it in Onshape. A
// side of a rectangle drawn head to tail is not known (O3i).
// The edge's name tells which it is. Whatever was not read in both programs is 0.
int SketchObject::externalEdgeSense(int geoId) const
{
    const auto* line = dynamic_cast<const Part::GeomLineSegment*>(getGeometry(geoId));
    if (geoId > GeoEnum::RefExt || !line) {
        return 0;
    }
    const auto facade = ExternalGeometryFacade::getFacade(line);
    const std::string& ref = facade->getRef();
    if (ref.empty() || facade->testFlag(ExternalGeometryExtension::Frozen)
        || facade->testFlag(ExternalGeometryExtension::Missing)
        || std::count(externalGeoRef.begin(), externalGeoRef.end(), ref) != 1) {
        return 0;
    }
    const std::size_t entry =
        std::find(externalGeoRef.begin(), externalGeoRef.end(), ref) - externalGeoRef.begin();
    const std::vector<App::DocumentObject*>& objects = ExternalGeometry.getValues();
    const std::vector<std::string>& subs = ExternalGeometry.getSubValues();
    if (entry >= objects.size() || entry >= subs.size() || !objects[entry]
        || objects[entry]->getDocument() != getDocument()) {
        return 0;
    }
    const App::DocumentObject* source = objects[entry];
    const auto* feature = freecad_cast<const Part::Feature*>(source);
    const Data::IndexedName element(subs[entry].c_str());
    if (!feature || !element || std::strcmp(element.getType(), "Edge") != 0) {
        return 0;
    }
    // other objects (a Part::Mirroring) can keep a Pad's names on edges no rule was read on. Looked up
    // each time, as in plainPrism()
    const Base::Type partDesignFeature = Base::Type::fromName("PartDesign::Feature");
    if (!source->isDerivedFrom<SketchObject>() && !source->isDerivedFrom<Part::BodyBase>()
        && (partDesignFeature.isBad() || !source->isDerivedFrom(partDesignFeature))) {
        return 0;
    }

    try {
        const Part::TopoShape& shape = feature->Shape.getShape();
        const TopoDS_Shape edge = shape.getSubShape(subs[entry].c_str(), true);
        if (edge.IsNull() || edge.ShapeType() != TopAbs_EDGE) {
            return 0;
        }
        // a curve seen edge-on is a line here too, stored by its bounds
        const BRepAdaptor_Curve curve(TopoDS::Edge(edge));
        if (curve.GetType() != GeomAbs_Line) {
            return 0;
        }
        const gp_Dir along = curve.Line().Direction();
        const Base::Vector3d edgeDirection(along.X(), along.Y(), along.Z());

        // whether the stored line runs as the edge does; it should, a view across is not a line of it
        Base::Vector3d seen;  // moved from the source's container into this sketch's, as the rebuild does
        externalFrame(source, subs[entry]).getRotation().multVec(edgeDirection, seen);
        Placement.getValue().getRotation().inverse().multVec(seen, seen);
        seen.z = 0.0;
        const Base::Vector3d stored = line->getEndPoint() - line->getStartPoint();
        const double cosine = seen * stored / (seen.Length() * stored.Length());
        if (!(std::abs(cosine) > 1.0 - 1e-6)) {
            return 0;
        }
        const int storedAsEdge = cosine > 0.0 ? 1 : -1;

        Base::Vector3d own = edgeDirection;  // in the feature's space: a Body adds its placement
        if (source->isDerivedFrom<Part::BodyBase>()) {
            feature->Placement.getValue().getRotation().inverse().multVec(edgeDirection, own);
        }

        const Data::MappedName mapped = shape.getMappedName(element);
        if (!mapped) {
            return 0;
        }
        const Data::DecodedMappedName name = mapped.getDecodedMappedName();
        if (name.empty()) {
            return 0;
        }
        const Data::DecodedMappedSection& first = name.front();
        // a boolean that only shortened the edge keeps its direction
        if (!std::all_of(name.begin() + 1, name.end(), [](const Data::DecodedMappedSection& later) {
                return isSection(later, Part::OpCodes::Fuse, 'E', Data::MAPPER_FLAG_MODIFIED)
                    || isSection(later, Part::OpCodes::Cut, 'E', Data::MAPPER_FLAG_MODIFIED)
                    || isSection(later, Part::OpCodes::Common, 'E', Data::MAPPER_FLAG_MODIFIED);
            })) {
            return 0;
        }

        if (isSketchElement({first}, 'E')) {
            const App::DocumentObject* sketch = madeBy(source, first);
            if (!sketch || !sketch->isDerivedFrom<SketchObject>()) {
                return 0;
            }
            if (sketch == source) {
                return runsAsSketchLine(sketch, first, own) ? storedAsEdge : 0;
            }
            // the near cap of a loft, a sweep or a revolve has the same name: every feature built on
            // the sketch must be a plain prism
            bool found = false;
            for (const App::DocumentObject* user : sketch->getInList()) {
                if (!user->isDerivedFrom<Part::Feature>() || user->isDerivedFrom<Part::BodyBase>()
                    || user->isDerivedFrom<SketchObject>()) {
                    continue;
                }
                if (!plainPrism(user)) {
                    return 0;
                }
                found = true;
            }
            return found && runsAsSketchLine(sketch, first, own) ? storedAsEdge : 0;
        }

        const bool copied = isSection(first, Part::OpCodes::Extrude, 'E', Data::MAPPER_FLAG_PROJECTION);
        const bool swept = isSection(first, Part::OpCodes::Extrude, 'E', Data::MAPPER_FLAG_GENERATED);
        const App::DocumentObject* prism = plainPrism(madeBy(source, first));
        if ((!copied && !swept) || !prism || first.linkedNames.size() != 1
            || !isSketchElement(Data::MappedName::getDecodedMappedName(first.linkedNames.front()),
                                copied ? 'E' : 'V')) {
            return 0;
        }
        if (copied) {
            const Data::DecodedMappedSection& line =
                Data::MappedName::getDecodedMappedName(first.linkedNames.front()).front();
            return runsAsSketchLine(madeBy(source, line), line, own) ? storedAsEdge : 0;
        }
        // swept: along the feature's own direction, or it is not the edge the rule was read on
        const auto* direction =
            freecad_cast<const App::PropertyVector*>(prism->getPropertyByName("Direction"));
        const auto* reversed =
            freecad_cast<const App::PropertyBool*>(prism->getPropertyByName("Reversed"));
        if (!direction || !reversed) {
            return 0;
        }
        const Base::Vector3d sweep = direction->getValue() * (reversed->getValue() ? -1.0 : 1.0);
        return own * sweep > (1.0 - 1e-6) * sweep.Length() && sweep.Length() > 0.0 ? -storedAsEdge : 0;
    }
    catch (const Base::Exception&) {
        return 0;
    }
    catch (const Standard_Failure&) {
        return 0;
    }
}

// FreeCAD-CH (ops#1455, saddle start; notes/sketcher-saddle-start-plan-1455.md): a line-line
// Parallel between lines drawn exactly perpendicular (or a Perpendicular between lines drawn
// exactly parallel) starts on the saddle of its error, where only the lines' lengths can change
// it: the diagnosis calls the group conflicting (with the lengths held) and the sketch would be
// solved around it with the line as drawn. Onshape turns the line. So, before solving around, each
// candidate start turns one line of such a pair a right angle (so the pair starts met) about one
// of its ends, either way, and solves the whole sketch from there. A candidate counts only when it
// solves with no conflict, nothing shrunk or collapsed, every repeat holding, and the turned line
// still running the way it was turned. Among those, in order (notes/sketcher-saddle-start-2-1455.md):
// - againstSide: the solved lines as stored must satisfy dot(First, Second) > 0 for a Parallel and
//   cross(First, Second) > 0 for a Perpendicular (Onshape's rule, O2b, O2e to O2h; the GUI stores a
//   pair in pick order). An external line counts the way Onshape's edge runs (externalEdgeSense);
//   a candidate that ends against one is refused, not only ranked: it would be silent.
// - lengthLost: the other line unmoved and the turned line's length kept (O1f, O2d);
// - notFurther: of two free lines drawn along one axis the one further along it turns (O2d);
// - the least summed squared motion of the points from the drawn geometry; ties go to the later
//   constraint, its second line, the start as pivot, counter-clockwise.
// \a tags are the candidate constraints (1-based): the conflict's on a -3, the shrunk pairs with
// \a keepLengths (R2), where a pair pivots at the point its lines share. On no candidate the solver
// is left set up from a candidate and nothing last* is changed: the caller sets up again.
bool SketchObject::retryFromTurnedStart(std::vector<int> tags, bool keepLengths)
{
    const std::vector<Constraint*>& constraints = Constraints.getValues();
    const int count = static_cast<int>(constraints.size());
    auto lineAt = [&](int geoId) {
        return dynamic_cast<const Part::GeomLineSegment*>(getGeometry(geoId));
    };
    auto direction = [](const Part::GeomLineSegment* line) {
        return line->getEndPoint() - line->getStartPoint();
    };

    // The pairs drawn at the other right angle that hold a line to an external edge, with the way
    // Onshape's edge runs against the stored line. Where that is not known (0) no line is turned: the
    // sketch is solved around with its warning, as in 2.4.0, since about half would land on the other
    // branch silently. Every constraint is read, not only the conflict's: turning a sketch pair's line
    // could settle the edge's pair.
    std::vector<std::pair<const Constraint*, int>> externalPairs;
    for (int index = 0; index < count; ++index) {
        const Constraint* c = constraints[index];
        if (isEdgeSaddle(*this, solvedSketch, index)) {
            const int sense = externalEdgeSense(std::min(c->First, c->Second));
            if (sense == 0) {
                return false;
            }
            externalPairs.emplace_back(c, sense);
        }
    }

    // A line can be held to an edge by other means too: a Tangent, or both its ends on the edge. Those
    // have no side to read, and turning a sketch pair's line would settle them on either one, silently.
    // So the pairs on the saddle must be the only conflict that reaches an external edge (T27, T28).
    if (!keepLengths) {
        std::set<int> saddles;
        for (int index = 0; index < count; ++index) {
            double drawnProduct = 0.0;
            if (linePair(*this, solvedSketch, index, constraints[index], drawnProduct)
                && saddleOff(*this, constraints[index], drawnProduct) < saddleBand) {
                saddles.insert(index);
            }
        }
        if (saddles.empty()) {
            return false;
        }
        solvedSketch.setSkippedConstraints(saddles);
        solvedSketch.setUpSketch(getCompleteGeometry(), constraints, getExternalGeometryCount());
        const std::vector<int>& left = solvedSketch.getConflicting();
        const bool onAnEdge = std::any_of(left.begin(), left.end(), [&](int tag) {
            if (tag < 1 || tag > count) {
                return false;
            }
            const Constraint* c = constraints[tag - 1];
            const std::array<int, 3> elements {c->First, c->Second, c->Third};
            return std::any_of(elements.begin(), elements.end(), [](int geoId) {
                return geoId <= GeoEnum::RefExt && geoId != GeoEnum::GeoUndef;
            });
        });
        solvedSketch.setSkippedConstraints({});
        if (onAnEdge) {
            return false;
        }
    }

    struct Candidate
    {
        int index;  // the constraint, 0-based
        int geoId;
        PointPos pivot;
        int sign;  // +1 counter-clockwise
    };
    std::vector<Candidate> candidates;
    std::vector<int> indices;
    for (int tag : tags) {
        if (tag - 1 >= 0 && tag - 1 < count) {
            indices.push_back(tag - 1);
        }
    }
    std::sort(indices.begin(), indices.end(), std::greater<int>());  // the later constraint first
    indices.erase(std::unique(indices.begin(), indices.end()), indices.end());
    for (int index : indices) {
        const Constraint* c = constraints[index];
        double drawnProduct = 0.0;
        if (!linePair(*this, solvedSketch, index, c, drawnProduct)) {
            continue;
        }
        if (!(saddleOff(*this, c, drawnProduct) < saddleBand)) {
            continue;
        }
        for (int geoId : {c->Second, c->First}) {
            if (geoId < 0 || GeometryFacade::getBlocked(getGeometry(geoId))) {
                continue;
            }
            // R2: the ends shared with the other line, else those that touch it, else both: turning
            // about the far end can win on motion with the other line shortened
            std::vector<PointPos> pivots {PointPos::start, PointPos::end};
            if (keepLengths) {
                const auto* own = lineAt(geoId);
                const auto* other = lineAt(geoId == c->First ? c->Second : c->First);
                const Base::Vector3d s = other->getStartPoint();
                const Base::Vector3d d = other->getEndPoint() - s;
                auto shared = [&](const Base::Vector3d& p) {
                    return std::min((p - s).Length(), (p - other->getEndPoint()).Length()) < 1e-7;
                };
                auto touches = [&](const Base::Vector3d& p) {
                    return (p - (s + d * std::clamp((p - s) * d / d.Sqr(), 0.0, 1.0))).Length() < 1e-7;
                };
                auto keep = [&](const auto& joined) {
                    const bool atStart = joined(own->getStartPoint());
                    const bool atEnd = joined(own->getEndPoint());
                    if (atStart != atEnd) {
                        pivots = {atStart ? PointPos::start : PointPos::end};
                    }
                    return atStart || atEnd;
                };
                if (!keep(shared)) {
                    keep(touches);
                }
            }
            for (PointPos pivot : pivots) {
                for (int sign : {1, -1}) {
                    if (candidates.size() < 8) {
                        candidates.push_back({index, geoId, pivot, sign});
                    }
                }
            }
        }
    }
    if (candidates.empty()) {
        return false;
    }

    // sets the solver up from the candidate's start and solves; the turned line's direction out
    auto setUpTurned = [&](const Candidate& cand, Base::Vector3d& turnedDirection, int& dof) {
        const auto* drawn = lineAt(cand.geoId);
        std::unique_ptr<Part::GeomLineSegment> turned(
            static_cast<Part::GeomLineSegment*>(drawn->clone()));
        const Base::Vector3d pivot =
            cand.pivot == PointPos::start ? drawn->getStartPoint() : drawn->getEndPoint();
        // ops#1486: held to a used edge, a line starts from where its tied end belongs. From the drawn
        // place the end's way there, not the turn, would decide the side a shorter line falls to
        const Constraint* pair = constraints[cand.index];
        const auto tie = !keepLengths && std::min(pair->First, pair->Second) <= GeoEnum::RefExt
            ? fixedPointOf(*this, cand.geoId, cand.pivot)
            : std::nullopt;
        const Base::Vector3d to = tie.value_or(pivot);
        auto rotate = [&](const Base::Vector3d& p) {
            const Base::Vector3d v = p - pivot;
            return to + Base::Vector3d(-cand.sign * v.y, cand.sign * v.x, v.z);
        };
        turned->setPoints(rotate(drawn->getStartPoint()), rotate(drawn->getEndPoint()));
        turnedDirection = turned->getEndPoint() - turned->getStartPoint();
        std::vector<Part::Geometry*> geometry = getCompleteGeometry();
        geometry[cand.geoId] = turned.get();
        solvedSketch.setSkippedConstraints({});
        dof = solvedSketch.setUpSketch(geometry, constraints, getExternalGeometryCount());
        if (dof < 0 || solvedSketch.hasMalformedConstraints() || solvedSketch.hasConflicts()) {
            return false;
        }
        return solvedSketch.solve() == 0;
    };

    // R2c (O2d): of a Perpendicular's two lines drawn along one sketch axis, one after the other,
    // the one further along +x (+y) is the one Onshape turns; GeoUndef for any other pair. Read off
    // Onshape's results; its cause is not known.
    auto furtherLine = [&](const Constraint* c) -> int {
        const auto* line1 = lineAt(c->First);
        const auto* line2 = lineAt(c->Second);
        if (c->Type != Perpendicular || !line1 || !line2) {
            return GeoEnum::GeoUndef;
        }
        auto along = [&](const Part::GeomLineSegment* line, bool x) {
            const Base::Vector3d d = direction(line);
            return std::abs(x ? d.y : d.x) < saddleBand * d.Length();
        };
        for (const bool x : {true, false}) {
            if (!along(line1, x) || !along(line2, x)) {
                continue;
            }
            auto extent = [x](const Part::GeomLineSegment* line) {
                const Base::Vector3d a = line->getStartPoint();
                const Base::Vector3d b = line->getEndPoint();
                return x ? std::minmax({a.x, b.x}) : std::minmax({a.y, b.y});
            };
            const auto [low1, high1] = extent(line1);
            const auto [low2, high2] = extent(line2);
            if (low1 > high2 - 1e-7) {
                return c->First;
            }
            if (low2 > high1 - 1e-7) {
                return c->Second;
            }
        }
        return GeoEnum::GeoUndef;
    };

    struct Score
    {
        bool againstSide;
        bool lengthLost;
        bool notFurther;
        double motion;
    };
    int best = -1;
    Score bestScore {};
    for (int i = 0; i < static_cast<int>(candidates.size()); ++i) {
        const Candidate& cand = candidates[i];
        Base::Vector3d turnedDirection;
        int dof = 0;
        try {
            if (!setUpTurned(cand, turnedDirection, dof) || collapsesACurve(*this, solvedSketch)
                || meetsAnAngleByShrinking(*this, solvedSketch).level != Shrunk::No) {
                continue;
            }
            const std::vector<int>& redundant = solvedSketch.getRedundant();
            if (!std::all_of(redundant.begin(), redundant.end(), [&](int tag) {
                    return std::abs(solvedSketch.calculateConstraintError(tag)) < 1e-7;
                })) {
                continue;
            }
            const Base::Vector3d solvedDirection = solvedSketch.getPoint(cand.geoId, PointPos::end)
                - solvedSketch.getPoint(cand.geoId, PointPos::start);
            // within 60 degrees of the turn (a full right angle off is a line pulled back, as a
            // Horizontal-held line is; reversed is the other branch): else not the start tried
            if (!(solvedDirection * turnedDirection
                  > 0.5 * solvedDirection.Length() * turnedDirection.Length())) {
                continue;
            }
            const Constraint* c = constraints[cand.index];
            if (std::any_of(externalPairs.begin(), externalPairs.end(), [&](const auto& pair) {
                    return endsAgainst(solvedSketch, pair.first, pair.second);
                })) {
                continue;
            }
            // R2: a second pair may still be met by shrinking its lines
            if (keepLengths && !shrunkSaddlePairs(*this, solvedSketch).empty()) {
                continue;
            }
            const bool againstSide =
                std::min(c->First, c->Second) > GeoEnum::RefExt
                && endsAgainst(solvedSketch, c, 1);
            auto unmoved = [&](int geoId, PointPos pos) {
                return (solvedSketch.getPoint(geoId, pos) - getPoint(geoId, pos)).Length() < 1e-7;
            };
            const int other = cand.geoId == c->First ? c->Second : c->First;
            const bool lengthLost =
                !(std::abs(solvedDirection.Length() - direction(lineAt(cand.geoId)).Length()) < 1e-7)
                || !unmoved(other, PointPos::start) || !unmoved(other, PointPos::end);
            // the points' motion from the drawn geometry
            double motion = 0.0;
            bool othersUnmoved = true;
            for (int geoId = 0; geoId <= getHighestCurveIndex(); ++geoId) {
                const Part::Geometry* geo = getGeometry(geoId);
                const bool ends = geo->is<Part::GeomLineSegment>()
                    || dynamic_cast<const Part::GeomBoundedCurve*>(geo) != nullptr;
                const bool centred = !geo->is<Part::GeomLineSegment>() && !geo->is<Part::GeomPoint>()
                    && !geo->is<Part::GeomBSplineCurve>();
                std::vector<PointPos> points;
                if (ends) {
                    points = {PointPos::start, PointPos::end};
                }
                if (centred || geo->is<Part::GeomPoint>()) {
                    points.push_back(geo->is<Part::GeomPoint>() ? PointPos::start : PointPos::mid);
                }
                for (PointPos pos : points) {
                    motion += (solvedSketch.getPoint(geoId, pos) - getPoint(geoId, pos)).Sqr();
                    othersUnmoved = othersUnmoved && (geoId == cand.geoId || unmoved(geoId, pos));
                }
            }
            const bool notFurther = !(othersUnmoved && cand.geoId == furtherLine(c));
            // what hangs on a line that follows an edge is carried along in Onshape; a single turned
            // line can't do that and could mirror it, silently: solved around with the warning
            if (!externalPairs.empty() && !othersUnmoved) {
                continue;
            }
            const Score score {againstSide, lengthLost, notFurther, motion};
            auto better = [](const Score& x, const Score& y) {
                if (x.againstSide != y.againstSide) {
                    return !x.againstSide;
                }
                if (x.lengthLost != y.lengthLost) {
                    return !x.lengthLost;
                }
                if (x.notFurther != y.notFurther) {
                    return !x.notFurther;
                }
                return x.motion < y.motion - 1e-9 * (1.0 + y.motion);
            };
            if (best < 0 || better(score, bestScore)) {
                best = i;
                bestScore = score;
            }
        }
        catch (const Base::Exception&) {
            continue;  // a candidate the solver can't take: not a start
        }
    }
    if (best < 0) {
        return false;  // nothing last* was touched: the solve around sets up from the drawn geometry
    }
    Base::Vector3d turnedDirection;
    int dof = 0;
    if (!setUpTurned(candidates[best], turnedDirection, dof)) {
        return false;  // not expected: the same start solved above
    }
    lastDoF = dof;
    retrieveSolverDiagnostics();
    lastSolverStatus = 0;
    lastSolvedAroundConflict = false;
    lastNotApplied.clear();
    return true;
}

std::vector<int> SketchObject::pairsAgainstTheirEdge() const
{
    std::vector<int> tags;
    const std::vector<Constraint*>& constraints = Constraints.getValues();
    for (int index = 0; index < static_cast<int>(constraints.size()); ++index) {
        const Constraint* c = constraints[index];
        if (!isEdgeSaddle(*this, solvedSketch, index)) {
            continue;
        }
        double drawn = 0.0;
        double product = 0.0;
        double miss = 0.0;
        linePair(*this, solvedSketch, index, c, drawn);
        solvedPair(solvedSketch, c, product, miss);
        if (product < 0.5 * drawn) {
            continue;  // met by shrinking a line, not on a side: solve()'s own branches
        }
        const int sense = externalEdgeSense(std::min(c->First, c->Second));
        if (sense != 0 && endsAgainst(solvedSketch, c, sense)) {
            tags.push_back(index + 1);
        }
    }
    return tags;
}

void SketchObject::noteEdgeSides(const std::vector<std::unique_ptr<Part::Geometry>>& externalsBefore)
{
    const auto before = [&](int geoId) -> std::optional<Base::Vector3d> {
        const Part::Geometry* geo = getGeometry(geoId);
        if (geoId < 0) {
            const auto index = static_cast<std::size_t>(-geoId - 1);
            if (index >= externalsBefore.size()
                || GeometryFacade::getId(externalsBefore[index].get()) != GeometryFacade::getId(geo)) {
                return std::nullopt;
            }
            geo = externalsBefore[index].get();
        }
        const auto* line = dynamic_cast<const Part::GeomLineSegment*>(geo);
        return line ? std::optional(line->getEndPoint() - line->getStartPoint()) : std::nullopt;
    };
    const std::vector<Constraint*>& constraints = Constraints.getValues();
    for (int index = 0; index < static_cast<int>(constraints.size()); ++index) {
        const Constraint* c = constraints[index];
        if (!isEdgeSaddle(*this, solvedSketch, index)) {
            continue;
        }
        const int edge = std::min(c->First, c->Second);
        const int sense = externalEdgeSense(edge);
        if (sense != 0 && !endsAgainst(solvedSketch, c, sense)) {
            continue;
        }
        TurnedMark mark;
        mark.isSet = true;
        const auto first = before(c->First);
        const auto second = before(c->Second);
        if (first && second) {
            mark.from = TurnedMark::Before {*first, *second};
        }
        turnedNow.emplace(index, mark);  // the first solve's: it starts from the drawn sketch
    }
}

namespace
{
// Whether a line runs within 60 degrees of how it ran before: as it would without the turn, whose
// right angle or more is well past that. So the mark goes with a source put back and with another
// edge picked for the external line, which need not be exactly as the old one was
bool runsAsBefore(const Base::Vector3d& now, const Base::Vector3d& before)
{
    return now * before > 0.5 * now.Length() * before.Length();
}
}  // namespace

std::vector<int> SketchObject::getTurnedConstraints() const
{
    std::vector<int> marked;
    const std::vector<Constraint*>& constraints = Constraints.getValues();
    for (int index = 0; index < static_cast<int>(constraints.size()); ++index) {
        if (constraints[index]->turned.isSet) {
            marked.push_back(index);
        }
    }
    return marked;
}

int SketchObject::acceptTurnedConstraints(const std::vector<int>& constrIds)
{
    Base::StateLocker lock(managedoperation, true);
    const std::vector<Constraint*>& constraints = Constraints.getValues();
    std::set<const Constraint*> accepted;
    for (int index : constrIds) {
        if (index < 0 || index >= static_cast<int>(constraints.size())) {
            return -1;
        }
        accepted.insert(constraints[index]);
    }
    Constraints.changeTurned([&accepted](const Constraint& c) {
        return accepted.contains(&c) ? TurnedMark() : c.turned;
    });
    return 0;
}

std::string SketchObject::settleTurnedMarks()
{
    const std::map<int, TurnedMark> found = std::exchange(turnedNow, {});
    const std::vector<Constraint*>& constraints = Constraints.getValues();
    std::map<const Constraint*, TurnedMark> settled;
    std::string notes;
    for (int index = 0; index < static_cast<int>(constraints.size()); ++index) {
        const Constraint* c = constraints[index];
        if (c->turned.isSet && isSideBack(*c)) {
            settled.emplace(c, TurnedMark());
            continue;
        }
        const auto now = found.find(index);
        if ((c->Type != Parallel && c->Type != Perpendicular)
            || (!c->turned.isSet && now == found.end())) {
            continue;
        }
        // one marked before keeps the directions from before its first turn, or none after a reopen
        const TurnedMark mark = c->turned.isSet ? c->turned : now->second;
        double product = 0.0;
        const int edge = std::min(c->First, c->Second);
        if (edge > GeoEnum::RefExt || !linePair(*this, solvedSketch, index, c, product)) {
            settled.emplace(c, mark);  // switched off or left out: marked, with nothing to say
            continue;
        }
        const auto direction = [this](int geoId) {
            const auto* line = static_cast<const Part::GeomLineSegment*>(getGeometry(geoId));
            return line->getEndPoint() - line->getStartPoint();
        };
        // an external line stands for its edge here, whose own direction is not known: either way round
        const auto lineAsBefore = [](int geoId, const Base::Vector3d& now, const Base::Vector3d& before) {
            return runsAsBefore(now, before) || (geoId < 0 && runsAsBefore(-now, before));
        };
        const Base::Vector3d first = direction(c->First);
        const Base::Vector3d second = direction(c->Second);
        const int sense = externalEdgeSense(edge);
        const double side = c->Type == Parallel ? first * second : first.x * second.y - first.y * second.x;
        const bool settledItself = sense != 0
            ? sense * side > 0.0
            : mark.from && lineAsBefore(c->First, first, mark.from->first)
                && lineAsBefore(c->Second, second, mark.from->second);
        if (settledItself) {
            settled.emplace(c, TurnedMark());
            continue;
        }
        settled.emplace(c, mark);
        notes += "Edge" + std::to_string(std::max(c->First, c->Second) + 1)
            + " turned a right angle to be " + (c->Type == Parallel ? "parallel" : "perpendicular")
            + " to ExternalEdge" + std::to_string(-edge - 2)
            + (sense == 0 ? ". It could have turned either way: check its direction\n"
                          : ", but runs against that edge: check its direction\n");
    }
    notes += turnedSideNotes();
    if (!settled.empty()) {
        Base::StateLocker lock(managedoperation, true);
        Constraints.changeTurned([&settled](const Constraint& c) {
            const auto it = settled.find(&c);
            return it != settled.end() ? it->second : c.turned;
        });
    }
    return notes;
}

void SketchObject::forgetTurned(const std::vector<GeoElementId>& edited)
{
    Base::StateLocker lock(managedoperation, true);
    Constraints.changeTurned([&edited](const Constraint& c) {
        const bool isEdited = std::ranges::any_of(edited, [&c](const GeoElementId& element) {
            return element.GeoId >= 0 && c.involvesGeoId(element.GeoId);
        });
        return isEdited ? TurnedMark() : c.turned;
    });
}

namespace
{
// An entity as Onshape leaves it once a constraint is added: the value of each parameter it is put
// at, as Sketch::placeHolding() takes them
using Pose = std::map<std::tuple<int, PointPos, int>, double>;

Pose posedPoint(int geoId, PointPos pos, const Base::Vector3d& at)
{
    return {{{geoId, pos, 0}, at.x}, {{geoId, pos, 1}, at.y}};
}

Pose posedLine(int geoId, const Base::Vector3d& start, const Base::Vector3d& end)
{
    Pose pose = posedPoint(geoId, PointPos::start, start);
    pose.merge(posedPoint(geoId, PointPos::end, end));
    return pose;
}

// whether a driving dimension gives the line \a geoId its length
bool hasALengthDimension(const std::vector<Constraint*>& constraints, int geoId)
{
    return std::ranges::any_of(constraints, [geoId](const Constraint* c) {
        return c->isDriving && c->isActive && c->First == geoId
            && (c->Type == Sketcher::Distance || c->Type == DistanceX || c->Type == DistanceY)
            && (c->Second == geoId || (c->Second == GeoEnum::GeoUndef && c->FirstPos == PointPos::none));
    });
}

// whether a driving dimension gives the circle \a geoId its size
bool hasASizeDimension(const std::vector<Constraint*>& constraints, int geoId)
{
    return std::ranges::any_of(constraints, [geoId](const Constraint* c) {
        return c->isDriving && c->isActive && c->First == geoId
            && (c->Type == Sketcher::Radius || c->Type == Sketcher::Diameter);
    });
}

// newcomerPoses() for a constraint on a free point or a circle; none for any other
std::vector<Pose> pointAndCirclePoses(
    const SketchObject& sketch,
    const Sketch& solver,
    const std::vector<Constraint*>& constraints,
    const Constraint& c
)
{
    constexpr double shortest = 1e-7;

    if (c.Third != GeoEnum::GeoUndef || c.First < 0 || c.Second < 0 || c.First == c.Second) {
        return {};
    }
    const Part::Geometry* first = sketch.getGeometry(c.First);
    const Part::Geometry* second = sketch.getGeometry(c.Second);
    if (!first || !second) {
        return {};
    }
    // as drawn, which is where the solver was set up
    auto radius = [&](int circle) {
        return static_cast<const Part::GeomCircle*>(sketch.getGeometry(circle))->getRadius();
    };
    // how far a point is from the line, produced both ways
    struct Square
    {
        Base::Vector3d normal;
        double distance;  // signed, along the normal, from the line to the point
    };
    auto squareTo = [&](int line, const Base::Vector3d& point) -> std::optional<Square> {
        const Base::Vector3d start = solver.getPoint(line, PointPos::start);
        const Base::Vector3d run = solver.getPoint(line, PointPos::end) - start;
        const double length = run.Length();
        if (!(length > shortest)) {
            return std::nullopt;
        }
        const Base::Vector3d normal(-run.y / length, run.x / length, 0.0);
        return Square {normal, (point - start) * normal};
    };

    if (c.Type == Coincident) {
        // of two free points the right-hand one goes to the other, in either pick order (GS9)
        if (!first->is<Part::GeomPoint>() || !second->is<Part::GeomPoint>()) {
            return {};
        }
        const Base::Vector3d one = solver.getPoint(c.First, c.FirstPos);
        const Base::Vector3d two = solver.getPoint(c.Second, c.SecondPos);
        if (!(std::abs(one.x - two.x) > shortest)) {
            return {};
        }
        return {one.x > two.x ? posedPoint(c.First, c.FirstPos, two)
                              : posedPoint(c.Second, c.SecondPos, one)};
    }
    if (c.Type == PointOnObject) {
        // a free point drops square onto the line (SF-B4)
        if (!first->is<Part::GeomPoint>() || !second->is<Part::GeomLineSegment>()) {
            return {};
        }
        const Base::Vector3d point = solver.getPoint(c.First, c.FirstPos);
        const auto square = squareTo(c.Second, point);
        if (!square) {
            return {};
        }
        return {posedPoint(c.First, c.FirstPos, point - square->normal * square->distance)};
    }
    if (c.FirstPos != PointPos::none || c.SecondPos != PointPos::none) {
        return {};
    }
    if (c.Type == Equal) {
        // the later circle takes the other's radius, its centre stays (GS9)
        if (!first->is<Part::GeomCircle>() || !second->is<Part::GeomCircle>()) {
            return {};
        }
        return {{{{std::max(c.First, c.Second), PointPos::none, 0},
                  radius(std::min(c.First, c.Second))}}};
    }
    if (c.Type == Tangent) {
        // A later circle shifts square to the line until it touches, its radius kept (GS9). Where a
        // dimension gives the circle its size and its centre is held, the line shifts instead, its
        // direction and length kept (SF-B5). No fact covers a line made after the circle
        const int circle = std::max(c.First, c.Second);
        const int line = std::min(c.First, c.Second);
        if (!sketch.getGeometry(circle)->is<Part::GeomCircle>()
            || !sketch.getGeometry(line)->is<Part::GeomLineSegment>()) {
            return {};
        }
        const Base::Vector3d centre = solver.getPoint(circle, PointPos::mid);
        const auto square = squareTo(line, centre);
        // with the centre on the line, the side to go to is not known
        if (!square || !(std::abs(square->distance) > shortest)) {
            return {};
        }
        const Base::Vector3d shift = square->normal
            * (std::copysign(radius(circle), square->distance) - square->distance);
        std::vector<Pose> poses {posedPoint(circle, PointPos::mid, centre + shift)};
        if (hasASizeDimension(constraints, circle)) {
            poses.push_back(posedLine(line,
                                      solver.getPoint(line, PointPos::start) - shift,
                                      solver.getPoint(line, PointPos::end) - shift));
        }
        return poses;
    }
    return {};
}

// Where Onshape puts the entity that constraint \a c, just added, moves (onshape-facts; the table is
// in notes/sketcher-constraint-ladder-1455.md, section 5). The first pose that solves the sketch is
// taken. None for a constraint no fact covers, and where the pose is not defined: today's solve.
std::vector<Pose> newcomerPoses(
    const SketchObject& sketch,
    const Sketch& solver,
    const std::vector<Constraint*>& constraints,
    const Constraint& c
)
{
    // The sine under which two lines are parallel (or, for the cosine, square) as drawn. A pair an
    // earlier solve made so is off by the solver's own bar at the most: its crossing is a rounding
    // away from anywhere, and the side to turn to is not known
    constexpr double angular = 1e-5;
    constexpr double shortest = 1e-7;

    const bool one = c.Type == Horizontal || c.Type == Vertical;
    const bool two = c.Type == Parallel || c.Type == Perpendicular || c.Type == Equal;
    const bool angle = c.Type == Angle;
    if (c.Type == Coincident || c.Type == PointOnObject || c.Type == Tangent) {
        return pointAndCirclePoses(sketch, solver, constraints, c);
    }
    if (!(one || two || angle)
        || (!angle && (c.FirstPos != PointPos::none || c.SecondPos != PointPos::none))
        || c.Third != GeoEnum::GeoUndef || c.First < 0
        || (one ? c.Second != GeoEnum::GeoUndef : c.Second < 0 || c.Second == c.First)) {
        return {};
    }
    struct Drawn
    {
        int geoId;
        Base::Vector3d start;
        Base::Vector3d direction;
        double length;
    };
    auto drawn = [&](int geoId) {
        Drawn d {geoId, solver.getPoint(geoId, PointPos::start), Base::Vector3d(), 0.0};
        d.direction = solver.getPoint(geoId, PointPos::end) - d.start;
        d.length = d.direction.Length();
        if (d.length > shortest) {
            d.direction /= d.length;
        }
        return d;
    };
    auto isLine = [&](int geoId) {
        const Part::Geometry* geo = sketch.getGeometry(geoId);
        return geo && geo->is<Part::GeomLineSegment>();
    };
    if (!isLine(c.First) || (!one && !isLine(c.Second))) {
        return pointAndCirclePoses(sketch, solver, constraints, c);
    }

    if (one) {
        // the start stays, the length is kept, the nearer of the two senses (SF-B1)
        const Drawn mover = drawn(c.First);
        const double along = c.Type == Horizontal ? mover.direction.x : mover.direction.y;
        if (!(mover.length > shortest) || !(std::abs(along) > angular)) {
            return {};
        }
        const double reach = std::copysign(mover.length, along);
        const Base::Vector3d run = c.Type == Horizontal ? Base::Vector3d(reach, 0.0, 0.0)
                                                        : Base::Vector3d(0.0, reach, 0.0);
        return {posedLine(c.First, mover.start, mover.start + run)};
    }

    const Drawn older = drawn(std::min(c.First, c.Second));
    const Drawn later = drawn(std::max(c.First, c.Second));
    if (!(older.length > shortest) || !(later.length > shortest)) {
        return {};
    }
    if (c.Type == Equal) {
        // the longer takes the other's length, its start and direction stay (GS9); where a
        // dimension gives the longer its length, the shorter grows instead (SF-B3)
        const Drawn& longer = older.length >= later.length ? older : later;
        const Drawn& shorter = older.length >= later.length ? later : older;
        auto resized = [](const Drawn& mover, double length) {
            return posedLine(mover.geoId, mover.start, mover.start + mover.direction * length);
        };
        std::vector<Pose> poses {resized(longer, shorter.length)};
        if (hasALengthDimension(constraints, longer.geoId)) {
            poses.push_back(resized(shorter, longer.length));
        }
        return poses;
    }

    // the later line turns, by the smaller angle, its length kept (SF-B2, GS9)
    const double sine = older.direction.x * later.direction.y - older.direction.y * later.direction.x;
    const double cosine = older.direction.x * later.direction.x + older.direction.y * later.direction.y;
    if (c.Type == Parallel) {
        // about its start
        if (!(std::abs(cosine) > angular)) {
            return {};
        }
        return {posedLine(later.geoId,
                          later.start,
                          later.start + older.direction * std::copysign(later.length, cosine))};
    }
    // Perpendicular and Angle: rigidly about the crossing of the two lines' extensions
    if (!(std::abs(sine) > angular)) {
        return {};
    }
    Base::Vector3d turned;
    if (angle) {
        // The value is counted counter-clockwise from First to Second, each line seen from the end
        // the dimension names (SF-B9). Which of the two lines is First says only which way that is:
        // the tool swaps them so that the value is positive. So the later line turns here as well
        const double value = c.Second == later.geoId ? c.getValue() : -c.getValue();
        if (!(std::abs(std::sin(value)) > angular)) {
            return {};  // no fact says how lines are turned parallel by an angle
        }
        const double sense = (c.FirstPos == PointPos::end) == (c.SecondPos == PointPos::end) ? 1.0
                                                                                              : -1.0;
        turned = Base::Vector3d(
                     older.direction.x * std::cos(value) - older.direction.y * std::sin(value),
                     older.direction.x * std::sin(value) + older.direction.y * std::cos(value),
                     0.0
                 )
            * sense;
    }
    else {
        const double side = std::copysign(1.0, sine);
        turned = Base::Vector3d(-older.direction.y * side, older.direction.x * side, 0.0);
    }
    // where the crossing is on the later line, measured along it from its start
    const Base::Vector3d apart = later.start - older.start;
    const double toCrossing =
        -(older.direction.x * apart.y - older.direction.y * apart.x) / sine;
    // Lines drawn nearly parallel cross far off, and turning about there carries the line off the
    // screen. Onshape's facts have only crossings close by: further out, today's solve
    if (std::abs(toCrossing) > 2.0 * (older.length + later.length + apart.Length())) {
        return {};
    }
    const Base::Vector3d crossing = later.start + later.direction * toCrossing;
    const Base::Vector3d start = crossing - turned * toCrossing;
    return {posedLine(later.geoId, start, start + turned * later.length)};
}
}  // namespace

// FreeCAD-CH (ops#1455; notes/sketcher-constraint-ladder-1455.md): the constraint the user has just
// added moves one entity, in Onshape's way for its type, where the plain solve shares the motion
// among all that is free. The pose is worked out in closed form and kept only when the solver, run
// from it, moves nothing; anything else is today's solve, from the geometry as drawn.
bool SketchObject::placeNewcomer(const std::vector<Constraint*>& constraints, int newcomer)
{
    if (newcomer < 0 || newcomer >= static_cast<int>(constraints.size())) {
        return false;
    }
    const Constraint* added = constraints[newcomer];
    if (!added->isDriving || !added->isActive) {
        return false;
    }
    const std::vector<Pose> poses = newcomerPoses(*this, solvedSketch, constraints, *added);
    if (poses.empty()) {
        return false;
    }

    // the bars are solveLadder()'s
    const double changedBar = 1e-5;
    const double holdBar = 1e-7;
    const int newcomerTag = newcomer + 1;
    for (const auto* named : {&solvedSketch.getRedundant(), &solvedSketch.getPartiallyRedundant()}) {
        if (std::ranges::find(*named, newcomerTag) != named->end()) {
            return false;
        }
    }
    const std::map<int, double> errors = solvedSketch.calculateConstraintErrors();
    std::map<int, double> allowedErrors;
    for (std::size_t i = 0; i < constraints.size(); ++i) {
        const int tag = static_cast<int>(i) + 1;
        const auto found = errors.find(tag);
        if (!constraints[i]->isDriving || !constraints[i]->isActive || found == errors.end()) {
            continue;
        }
        const double error = std::abs(found->second);
        const bool met = error <= changedBar;  // false for NaN
        if (met == (tag == newcomerTag)) {
            return false;  // the newcomer is met already, or it is not the only one missed
        }
        allowedErrors[tag] = met ? std::max(holdBar, error) : holdBar;
    }
    if (!allowedErrors.contains(newcomerTag)) {
        return false;
    }

    return std::ranges::any_of(poses, [&](const Pose& pose) {
        return solvedSketch.placeHolding(pose, allowedErrors) == GCS::Success;
    });
}

// FreeCAD-CH (ops#640, ops#656 D4 row 1, decision 428): the ladder. A dimension whose value changed
// (a #variable through an expression, or a typed value) moves its own entity, by least motion, and
// everything else stays exactly, as Onshape does (onshape-facts SF-E4, SF-B6..B10;
// sketcher-feel-design 3.1, 3.2). Rungs, the first that converges with every constraint met wins:
// 1. only the movers' parameters are unknowns;
// 2. everything but the references (the dimensions' other entities);
// 3. only the references: the movers are held, so the other entities move instead (SF-B7, SF-E4);
// otherwise today's solve. Not "everything by least motion": least squares shares the change among
// all that is free (an ellipse whose arc a cutter ends grows and turns where today's solve slides
// the arc's end along it), and today's solve is what the ladder falls back to. A dimension "changed" when the drawn geometry misses it by more than the
// solver's own bar (1e-5). The ladder stands aside when anything else is missed (a constraint just
// added), when a missed dimension is on external geometry (the model moved under it: today's solve,
// as before), and when the diagnosis names a missed dimension as redundant. A fully defined sketch
// has one solution, wherever the rungs look for it.
//
// The movers read the roles the Dimension tool stores: a distance's First (the point of a point
// to a line, the second-picked of two lines, the circle of a circle and a line), the end of a
// length (start to end, or the line alone), an angle's Second, a radius's curve without its centre.
// A circle or an arc moved by a distance keeps its radius (it translates, as in Onshape).
// `constraints` is the list the solver was set up with: the sketch's own, or with ties after them.
bool SketchObject::ladderRungs(
    const std::vector<Constraint*>& constraints,
    std::vector<std::function<bool(int geoId, PointPos pos, int index)>>& rungs,
    std::map<int, double>& allowedErrors) const
{
    using Test = std::function<bool(int geoId, PointPos pos, int index)>;
    const std::map<int, double> errors = solvedSketch.calculateConstraintErrors();
    std::vector<Test> movers;
    std::vector<Test> references;
    const double changedBar = 1e-5;  // the solver's convergence: err^2 < 1e-10
    const double holdBar = 1e-7;     // as the repeats' check in solve()

    const std::vector<int>& redundant = solvedSketch.getRedundant();
    const std::vector<int>& partly = solvedSketch.getPartiallyRedundant();
    auto named = [&](int tag) {
        return std::find(redundant.begin(), redundant.end(), tag) != redundant.end()
            || std::find(partly.begin(), partly.end(), tag) != partly.end();
    };
    auto whole = [](int geo) -> Test {
        return [geo](int geoId, PointPos, int) { return geoId == geo; };
    };
    auto point = [](int geo, PointPos at) -> Test {
        return [geo, at](int geoId, PointPos pos, int) { return geoId == geo && pos == at; };
    };
    auto isType = [this](int geo, Base::Type type) {
        const Part::Geometry* g = getGeometry(geo);
        return g && g->getTypeId() == type;
    };
    auto isLine = [&](int geo) { return isType(geo, Part::GeomLineSegment::getClassTypeId()); };
    auto isArc = [&](int geo) { return isType(geo, Part::GeomArcOfCircle::getClassTypeId()); };
    auto isRound = [&](int geo) {
        return isArc(geo) || isType(geo, Part::GeomCircle::getClassTypeId());
    };
    // a whole entity moved by a distance or an angle: a circle or an arc keeps its radius
    auto translated = [&](int geo) -> Test {
        if (!isRound(geo)) {
            return whole(geo);
        }
        return [geo](int geoId, PointPos pos, int index) {
            return geoId == geo && !(pos == PointPos::none && index == 0);
        };
    };

    for (std::size_t i = 0; i < constraints.size(); ++i) {
        const Constraint* c = constraints[i];
        const int tag = static_cast<int>(i) + 1;
        if (!c->isDriving || !c->isActive) {
            continue;
        }
        const auto found = errors.find(tag);
        if (found == errors.end() || std::isnan(found->second)) {
            continue;  // not in the solve (on fixed geometry only)
        }
        const double error = std::abs(found->second);
        if (!(error > changedBar)) {
            // met as drawn, to the solver's bar: it must stay as well met as it is
            allowedErrors[tag] = std::max(holdBar, error);
            continue;
        }
        allowedErrors[tag] = holdBar;
        if (!c->isDimensional() || named(tag)) {
            return false;
        }
        int moving = c->First;
        PointPos movingPos = c->FirstPos;
        int other = c->Second;
        PointPos otherPos = c->SecondPos;
        auto external = [](int geo) {
            return geo != GeoEnum::GeoUndef && geo <= GeoEnum::RefExt;
        };
        if (external(moving) || external(other) || external(c->Third)) {
            return false;
        }
        switch (c->Type) {
            case Distance:
            case DistanceX:
            case DistanceY:
                if (other == GeoEnum::GeoUndef) {
                    if (moving < 0) {
                        return false;
                    }
                    if (movingPos == PointPos::none && isLine(moving)) {
                        // a length: the start stays, the end moves along the line (SF-B8, SF-E4)
                        movers.push_back(point(moving, PointPos::end));
                        references.push_back(point(moving, PointPos::start));
                    }
                    else if (movingPos == PointPos::none) {
                        movers.push_back(whole(moving));
                    }
                    else {
                        movers.push_back(point(moving, movingPos));
                    }
                    continue;
                }
                if (moving == other) {
                    // a length stored start to end: the second point moves
                    movers.push_back(point(other, otherPos));
                    references.push_back(point(moving, movingPos));
                    continue;
                }
                break;
            case Angle:
                if (other == GeoEnum::GeoUndef) {
                    if (moving < 0) {
                        return false;
                    }
                    if (isLine(moving)) {
                        movers.push_back(point(moving, PointPos::end));
                        references.push_back(point(moving, PointPos::start));
                    }
                    else if (isArc(moving)) {
                        // an arc's sweep: its end and its end angle; centre and radius stay
                        const int arc = moving;
                        movers.push_back([arc](int geoId, PointPos pos, int index) {
                            return geoId == arc
                                && (pos == PointPos::end || (pos == PointPos::none && index == 2));
                        });
                    }
                    else {
                        movers.push_back(whole(moving));
                    }
                    continue;
                }
                // the second line turns
                std::swap(moving, other);
                std::swap(movingPos, otherPos);
                break;
            case Radius:
            case Diameter: {
                if (moving < 0) {
                    return false;
                }
                // the centre stays, the rest grows (SF-B10, GA3-20)
                const int curve = moving;
                movers.push_back([curve](int geoId, PointPos pos, int) {
                    return geoId == curve && pos != PointPos::mid;
                });
                references.push_back(point(curve, PointPos::mid));
                continue;
            }
            default:
                return false;
        }
        // two entities: the axes cannot move, so the other one does
        if (moving < 0 && other >= 0) {
            std::swap(moving, other);
        }
        if (moving < 0) {
            return false;
        }
        movers.push_back(translated(moving));
        if (other >= 0) {
            references.push_back(whole(other));
        }
    }
    if (movers.empty()) {
        return false;
    }

    auto any = [](const std::vector<Test>& tests, int geoId, PointPos pos, int index) {
        return std::any_of(tests.begin(), tests.end(), [&](const Test& test) {
            return test(geoId, pos, index);
        });
    };
    rungs.emplace_back([any, movers](int geoId, PointPos pos, int index) {
        return any(movers, geoId, pos, index);
    });
    if (!references.empty()) {
        rungs.emplace_back([any, references](int geoId, PointPos pos, int index) {
            return !any(references, geoId, pos, index);
        });
        rungs.emplace_back([any, references](int geoId, PointPos pos, int index) {
            return any(references, geoId, pos, index);
        });
    }
    return true;
}

int SketchObject::solveLadder(const std::vector<Constraint*>& constraints, int newcomer, bool fullTrial)
{
    if (newcomer >= 0 && placeNewcomer(constraints, newcomer)) {
        return 0;
    }
    std::vector<std::function<bool(int geoId, PointPos pos, int index)>> rungs;
    std::map<int, double> allowedErrors;
    if (!ladderRungs(constraints, rungs, allowedErrors)) {
        return -1;
    }
    const auto served = std::find_if(rungs.begin(), rungs.end(), [&](const auto& isFree) {
        return solvedSketch.solveHolding(isFree, allowedErrors, fullTrial) == 0;
    });
    if (solvedSketch.endHolding(served != rungs.end()) != 0) {
        return -1;
    }
    lastSolvedByMovers = served == rungs.begin();  // ops#1604
    return 0;
}

// FreeCAD-CH (ops#1455): a rung's diagnosis makes no trial solve when its dimensions contradict
// each other to first order and one Newton step does not close the gap. The trial could still have
// held it at a pose a finite move away (a triangle's mirror image); a later rung or the plain solve
// answers then, and another entity may move. When those fail too, the retry makes sure that no edit fails
// that the trials would solve.
int SketchObject::solveLadderOrPlain(const std::vector<Constraint*>& constraints, int newcomer)
{
    const int refusedBefore = solvedSketch.trialsRefused();
    lastSolvedByMovers = false;  // ops#1604
    int status = solveLadder(constraints, newcomer, false);
    if (status != 0) {
        status = solvedSketch.solve();
    }
    if (status != 0 && solvedSketch.trialsRefused() != refusedBefore) {
        const int retried = solveLadder(constraints, -1, true);
        if (retried == 0) {
            status = 0;
        }
    }
    return status;
}

// FreeCAD-CH (ops#1455, B2 and group D): whether every driving constraint of the sketch in the solve
// holds to 1e-7 at the solution, the ones the diagnosis left out as repeats included (NaN fails)
static bool everyConstraintHolds(const std::vector<Constraint*>& constraints, const Sketch& solved)
{
    const std::map<int, double> errors = solved.calculateConstraintErrors();
    for (std::size_t i = 0; i < constraints.size(); ++i) {
        const auto found = errors.find(static_cast<int>(i) + 1);
        if (constraints[i]->isDriving && constraints[i]->isActive && found != errors.end()
            && !(std::abs(found->second) < 1e-7)) {
            return false;
        }
    }
    return true;
}

// FreeCAD-CH (ops#1539): a circle that touches a line, drawn on one side of it, shrinks to a point when
// the line moves past its centre: no change is smaller than radius 0, every constraint holds there, and
// it used to end so without a word. It keeps its size and its side of the line instead, where the sketch
// allows that: solved from the circle put there, its radius held, and then once more without that. Used
// lines count from their place before the edit (\a before). False, with the solution as it was, where no
// circle has shrunk or that is no solution. Moved a little along the line too, the circle ends small
// rather than as a point, so what counts is a tenth of its size and a line past its centre as drawn. A
// radius that its own dimension decides is no shrinking, and one that something else decides conflicts
// when held: the solution stands. Other circles that got small are not looked at. Only a solution that
// the plain solve found.
static bool keepsShrunkCircles(const SketchObject& sketch,
                               Sketch& solver,
                               const std::vector<std::unique_ptr<Part::Geometry>>& before,
                               int& dofs)
{
    struct Side
    {
        int circle;
        int line;
        Base::Vector3d normal;  // of the line as drawn, towards the circle's centre
    };
    const std::vector<Constraint*>& constraints = sketch.Constraints.getValues();
    const auto lineAt = [&](int geoId) {
        return dynamic_cast<const Part::GeomLineSegment*>(sketch.getGeometry(geoId));
    };
    const auto drawnLine = [&](int geoId) {
        const Part::GeomLineSegment* line = lineAt(geoId);
        if (geoId <= GeoEnum::RefExt) {
            for (const auto& geo : before) {
                const auto* was = dynamic_cast<const Part::GeomLineSegment*>(geo.get());
                if (was && GeometryFacade::getId(was) == GeometryFacade::getId(line)) {
                    return was;
                }
            }
        }
        return line;
    };
    const auto normalOf = [](const Base::Vector3d& start, const Base::Vector3d& end) {
        Base::Vector3d along = end - start;
        along.Normalize();
        return Base::Vector3d(-along.y, along.x, 0.0);
    };

    std::vector<Side> sides;
    for (const Constraint* c : constraints) {
        if (c->Type != Tangent || !c->isActive || !c->isDriving || c->FirstPos != PointPos::none
            || c->SecondPos != PointPos::none || c->Third != GeoEnum::GeoUndef) {
            continue;
        }
        for (const auto& [id, line] : {std::pair(c->First, c->Second), std::pair(c->Second, c->First)}) {
            if (id < 0 || line == GeoEnum::GeoUndef || !lineAt(line)) {
                continue;
            }
            const auto* circle = dynamic_cast<const Part::GeomCircle*>(sketch.getGeometry(id));
            if (!circle) {
                continue;
            }
            const Part::GeomLineSegment* drawn = drawnLine(line);
            Base::Vector3d normal = normalOf(drawn->getStartPoint(), drawn->getEndPoint());
            const double off = normal * (circle->getCenter() - drawn->getStartPoint());
            if (std::abs(off) > 1e-5) {  // nearer, it is drawn on no side
                sides.push_back({id, line, off < 0.0 ? normal * -1.0 : normal});
            }
        }
    }
    if (sides.empty()) {
        return false;
    }

    const auto solution = [&solver]() {
        std::vector<std::unique_ptr<Part::Geometry>> now;
        for (Part::Geometry* geo : solver.extractGeometry(true, true)) {
            now.emplace_back(geo);
        }
        return now;
    };
    const auto pointersTo = [](const std::vector<std::unique_ptr<Part::Geometry>>& geometry) {
        std::vector<Part::Geometry*> list;
        for (const auto& geo : geometry) {
            list.push_back(geo.get());
        }
        return list;
    };
    const auto kept = solution();
    // the circles that have shrunk, with the size they are drawn with
    const auto shrunkIn = [&](const std::vector<std::unique_ptr<Part::Geometry>>& solved) {
        std::map<int, double> found;
        const int count = std::min(sketch.getHighestCurveIndex() + 1, static_cast<int>(solved.size()));
        for (int id = 0; id < count; ++id) {
            const auto* drawn = dynamic_cast<const Part::GeomCircle*>(sketch.getGeometry(id));
            const auto* now = dynamic_cast<const Part::GeomCircle*>(solved[id].get());
            if (drawn && now && drawn->getRadius() >= 1e-3
                && now->getRadius() < 0.1 * drawn->getRadius()) {
                found.emplace(id, drawn->getRadius());
            }
        }
        return found;
    };
    const std::map<int, double> tiny = shrunkIn(kept);
    // how far each circle as drawn has to go to touch the line where that is now, from its side
    struct Way
    {
        Base::Vector3d normal;
        double length;
    };
    std::map<int, Way> ways;  // the longest one where a circle touches several lines
    std::map<int, double> shrunk;  // those whose line is past their centre
    for (const Side& side : sides) {
        const auto size = tiny.find(side.circle);
        if (size == tiny.end()) {
            continue;
        }
        const Base::Vector3d from = solver.getPoint(side.line, PointPos::start);
        Base::Vector3d normal = normalOf(from, solver.getPoint(side.line, PointPos::end));
        if (normal * side.normal < 0.0) {
            normal = normal * -1.0;
        }
        const auto* circle = static_cast<const Part::GeomCircle*>(sketch.getGeometry(side.circle));
        const double off = normal * (circle->getCenter() - from);
        if (!hasASizeDimension(constraints, side.circle)
            && (off < 1e-5
                || static_cast<const Part::GeomCircle*>(kept[side.circle].get())->getRadius() < 1e-7)) {
            shrunk.insert(*size);
        }
        const Way way {normal, size->second - off};
        const auto [known, isNew] = ways.emplace(side.circle, way);
        if (!isNew && known->second.length < way.length) {
            known->second = way;
        }
    }
    if (shrunk.empty()) {
        return false;
    }
    // the normal of a side's line where the solver has it now, turned to that side
    const auto normalNow = [&](const Side& side) {
        const Base::Vector3d normal = normalOf(solver.getPoint(side.line, PointPos::start),
                                               solver.getPoint(side.line, PointPos::end));
        return normal * side.normal < 0.0 ? normal * -1.0 : normal;
    };
    const auto isOnItsSide = [&](const Side& side) {
        return normalNow(side)
            * (solver.getPoint(side.circle, PointPos::mid)
               - solver.getPoint(side.line, PointPos::start))
            > 0.0;
    };
    // any other circle stays on its side only where the solution has it there: one that a shrunk circle
    // took across the line may come back with it
    std::erase_if(sides, [&](const Side& side) {
        return !shrunk.contains(side.circle) && !isOnItsSide(side);
    });
    // where the trial starts such a circle: from where it is drawn, now across the line, the solver takes
    // the nearer side, the wrong one
    std::map<int, Way> beside;
    for (const Side& side : sides) {
        if (shrunk.contains(side.circle)) {
            continue;
        }
        const auto* circle = static_cast<const Part::GeomCircle*>(sketch.getGeometry(side.circle));
        const auto* solved = static_cast<const Part::GeomCircle*>(kept[side.circle].get());
        const Base::Vector3d normal = normalNow(side);
        const double off = normal * (circle->getCenter() - solver.getPoint(side.line, PointPos::start));
        const auto drawn = tiny.find(side.circle);  // it gets its size back too, unless that is its dimension
        const double radius = drawn != tiny.end() && !hasASizeDimension(constraints, side.circle)
            ? drawn->second
            : solved->getRadius();
        const Way way {normal, radius - off};
        const auto [known, isNew] = beside.emplace(side.circle, way);
        if (!isNew && known->second.length < way.length) {
            known->second = way;
        }
    }

    std::vector<std::pair<Constraint*, double>> references;  // every solve writes them
    for (Constraint* c : constraints) {
        if (!c->isDriving) {
            references.emplace_back(c, c->getValue());
        }
    }
    const int externals = sketch.getExternalGeometryCount();
    const auto goBack = [&]() {
        for (const auto& [constraint, value] : references) {
            constraint->setValue(value);
        }
        solver.setUpSketch(pointersTo(kept), constraints, externals);
    };

    // the start: as drawn, each circle put where it touches its line from its side
    std::vector<Part::Geometry*> start = sketch.getCompleteGeometry();
    std::vector<std::unique_ptr<Part::GeomCircle>> placed;  // outlive the solver's use of them
    const auto put = [&](int id, const Way& way) {
        const auto* drawn = static_cast<const Part::GeomCircle*>(start[id]);
        placed.emplace_back(static_cast<Part::GeomCircle*>(drawn->clone()));
        placed.back()->setCenter(drawn->getCenter() + way.normal * way.length);
        start[id] = placed.back().get();
    };
    for (const auto& [id, radius] : shrunk) {
        put(id, ways.at(id));
    }
    for (const auto& [id, way] : beside) {
        put(id, way);
    }
    // the sizes, after the sketch's own constraints so that the indices stay
    std::vector<std::unique_ptr<Constraint>> sizes;
    std::vector<Constraint*> withSizes = constraints;
    for (const auto& [id, radius] : shrunk) {
        auto size = std::make_unique<Constraint>();
        size->Type = Radius;
        size->First = id;
        size->setValue(radius);
        withSizes.push_back(size.get());
        sizes.push_back(std::move(size));
    }

    const auto solves = [&](const std::vector<Part::Geometry*>& from,
                            const std::vector<Constraint*>& imposed) {
        dofs = solver.setUpSketch(from, imposed, externals);
        return dofs >= 0 && !solver.hasMalformedConstraints() && !solver.hasConflicts()
            && solver.solve() == GCS::Success && everyConstraintHolds(constraints, solver);
    };
    const auto isSound = [&]() {
        // none of them is small still, and none got small only here
        const auto now = solution();
        for (const auto& [id, size] : shrunkIn(now)) {
            if (shrunk.contains(id) || !tiny.contains(id)) {
                return false;
            }
        }
        if (collapsesACurve(sketch, solver)
            || meetsAnAngleByShrinking(sketch, solver).level != Shrunk::No) {
            return false;
        }
        // a Block has no error to read: the other blocked curves are where they were found. One that got
        // its size back with them (Equal) and touches no line has its centre there still
        const auto staysAt = [&](int id) -> const Part::Geometry* {
            if (!tiny.contains(id)) {
                return kept[id].get();
            }
            const auto centreIn = [id](const std::vector<std::unique_ptr<Part::Geometry>>& solved) {
                return static_cast<const Part::GeomCircle*>(solved[id].get())->getCenter();
            };
            const bool moved = !ways.contains(id) && (centreIn(now) - centreIn(kept)).Length() > 1e-7;
            return moved ? nullptr : now[id].get();
        };
        return blockedCurvesStay(sketch, solver, staysAt)
            && std::all_of(sides.begin(), sides.end(), isOnItsSide);
    };
    try {
        if (solves(start, withSizes)) {
            const auto found = solution();
            if (solves(pointersTo(found), constraints) && isSound()) {
                return true;
            }
        }
    }
    catch (const Base::Exception&) {  // refused: the solution stands
    }
    catch (const Standard_Failure&) {
    }
    catch (...) {
        goBack();  // the solver points at the sizes above, which end here
        throw;
    }
    goBack();
    return false;
}

using CurveEnd = std::pair<int, PointPos>;

// The wire builder joins ends no farther apart than this (SketchObject::buildShape)
constexpr double cornerBar = 1e-7;

// FreeCAD-CH (ops#1455 group D): the profile corners that meet only by the numbers and whose twin is
// tied. Two ends of internal, non-construction curves lie together as drawn, no constraint joins
// them, and each curve is the Equal or Symmetric partner of one of two other curves whose ends of
// the same roles are joined: a mirrored profile with one corner tied. Onshape keeps such a corner
// (notes/corner-ties-r-1303, profile-corner-retry-1455). An end joined to a further curve is not
// one: its loop closes without the corner (two loops touching at a point may part). Not covered: a
// mirrored arc whose start and end swap, and a Symmetric on only one of the corner's two curves.
static std::vector<std::pair<CurveEnd, CurveEnd>> untiedTwinCorners(const SketchObject& sketch)
{
    auto isEnd = [](PointPos pos) { return pos == PointPos::start || pos == PointPos::end; };

    std::map<int, std::set<int>> equal;
    std::map<CurveEnd, std::set<int>> mirrored;
    std::map<CurveEnd, CurveEnd> parent;
    auto root = [&](CurveEnd end) {
        for (auto up = parent.find(end); up != parent.end(); up = parent.find(end)) {
            end = up->second;
        }
        return end;
    };
    for (const Constraint* c : sketch.Constraints.getValues()) {
        if (!c->isActive || !c->isDriving) {
            continue;
        }
        const bool endToEnd = isEnd(c->FirstPos) && isEnd(c->SecondPos);
        if (c->Type == Sketcher::Equal && c->First >= 0 && c->Second >= 0
            && c->First != c->Second) {
            equal[c->First].insert(c->Second);
            equal[c->Second].insert(c->First);
        }
        else if (c->Type == Symmetric && endToEnd && c->FirstPos == c->SecondPos && c->First >= 0
                 && c->Second >= 0 && c->First != c->Second) {
            mirrored[{c->First, c->FirstPos}].insert(c->Second);
            mirrored[{c->Second, c->SecondPos}].insert(c->First);
        }
        else if (c->Type == Coincident
                 || ((c->Type == Tangent || c->Type == Perpendicular) && endToEnd)) {
            const CurveEnd first = root({c->First, c->FirstPos});
            const CurveEnd second = root({c->Second, c->SecondPos});
            if (first != second) {
                parent[first] = second;
            }
        }
    }
    if (equal.empty() && mirrored.empty()) {
        return {};
    }

    // the ends of the profile's curves, by x: those together are neighbours
    std::vector<std::pair<Base::Vector3d, CurveEnd>> ends;
    for (int geoId = 0; geoId <= sketch.getHighestCurveIndex(); ++geoId) {
        const Part::Geometry* geo = sketch.getGeometry(geoId);
        const auto* spline = dynamic_cast<const Part::GeomBSplineCurve*>(geo);
        if (!geo || GeometryFacade::getConstruction(geo)
            || !(geo->isDerivedFrom<Part::GeomLineSegment>()
                 || geo->isDerivedFrom<Part::GeomArcOfConic>() || (spline && !spline->isPeriodic()))) {
            continue;
        }
        for (PointPos pos : {PointPos::start, PointPos::end}) {
            ends.emplace_back(sketch.getPoint(geoId, pos), CurveEnd {geoId, pos});
        }
    }
    std::sort(ends.begin(), ends.end(), [](const auto& a, const auto& b) {
        return a.first.x < b.first.x;
    });
    std::map<CurveEnd, std::vector<CurveEnd>> together;
    for (std::size_t i = 0; i < ends.size(); ++i) {
        for (std::size_t j = i + 1;
             j < ends.size() && ends[j].first.x - ends[i].first.x <= cornerBar; ++j) {
            if ((ends[j].first - ends[i].first).Length() <= cornerBar) {
                together[ends[i].second].push_back(ends[j].second);
                together[ends[j].second].push_back(ends[i].second);
            }
        }
    }

    auto partners = [&](const CurveEnd& end) {
        std::set<int> found;
        if (const auto it = equal.find(end.first); it != equal.end()) {
            found = it->second;
        }
        if (const auto it = mirrored.find(end); it != mirrored.end()) {
            found.insert(it->second.begin(), it->second.end());
        }
        return found;
    };
    std::vector<std::pair<CurveEnd, CurveEnd>> corners;
    for (const auto& [a, others] : together) {
        if (others.size() != 1) {
            continue;
        }
        const CurveEnd& b = others.front();
        if (!(a < b) || a.first == b.first || together[b].size() != 1 || root(a) == root(b)) {
            continue;
        }
        const std::set<int> ofA = partners(a);
        const std::set<int> ofB = partners(b);
        const bool twin = std::any_of(ofA.begin(), ofA.end(), [&](int twinA) {
            return twinA != b.first && std::any_of(ofB.begin(), ofB.end(), [&](int twinB) {
                return twinB != a.first && twinB != twinA
                    && root({twinA, a.second}) == root({twinB, b.second});
            });
        });
        if (twin) {
            corners.emplace_back(a, b);
        }
    }
    return corners;
}

bool SketchObject::closeTwinCorners(
    std::vector<std::unique_ptr<Part::Geometry>>& kept,
    int newcomer
)
{
    const auto corners = untiedTwinCorners(*this);  // as drawn, before this solve is written
    auto isOpen = [this](const std::pair<CurveEnd, CurveEnd>& corner) {
        const auto& [a, b] = corner;
        return !((solvedSketch.getPoint(a.first, a.second)
                  - solvedSketch.getPoint(b.first, b.second)).Length() <= cornerBar);
    };
    const std::vector<Constraint*>& constraints = Constraints.getValues();
    std::vector<std::unique_ptr<Constraint>> ties;  // outlive the solver's use of them, see `restore`
    if (std::none_of(corners.begin(), corners.end(), isOpen)
        || collapsesACurve(*this, solvedSketch)) {
        return false;
    }
    // the corners open at the solver's solution and not tied yet; false when there are none
    std::vector<bool> isTied(corners.size(), false);
    auto tieOpened = [&](bool all) {
        const std::size_t before = ties.size();
        for (std::size_t i = 0; i < corners.size(); ++i) {
            if (isTied[i] || !(all || isOpen(corners[i]))) {
                continue;
            }
            isTied[i] = true;
            auto tie = std::make_unique<Constraint>();
            tie->Type = Coincident;
            tie->First = corners[i].first.first;
            tie->FirstPos = corners[i].first.second;
            tie->Second = corners[i].second.first;
            tie->SecondPos = corners[i].second.second;
            ties.push_back(std::move(tie));
        }
        return ties.size() > before;
    };
    tieOpened(false);

    auto extract = [this]() {
        std::vector<std::unique_ptr<Part::Geometry>> geometry;
        for (Part::Geometry* geo : solvedSketch.extractGeometry(true, true)) {
            geometry.emplace_back(geo);
        }
        return geometry;
    };
    auto setUpAt = [this](const std::vector<std::unique_ptr<Part::Geometry>>& geometry) {
        std::vector<Part::Geometry*> list;
        for (const auto& geo : geometry) {
            list.push_back(geo.get());
        }
        return solvedSketch.setUpSketch(list, Constraints.getValues(), getExternalGeometryCount());
    };

    // What a refusal, or an exception, goes back to: the solution as it is now. A solve writes the
    // reference dimensions' values into the sketch's constraints, so those are kept too.
    kept = extract();
    std::vector<std::pair<Constraint*, double>> driven;
    for (Constraint* c : constraints) {
        if (!c->isDriving) {
            driven.emplace_back(c, c->getValue());
        }
    }
    struct Restore
    {
        std::function<void()> undo;
        ~Restore()
        {
            if (undo) {
                undo();
            }
        }
    } restore;
    restore.undo = [&]() {
        for (const auto& [constraint, value] : driven) {
            constraint->setValue(value);
        }
        try {
            setUpAt(kept);
        }
        catch (...) {  // from a destructor: the next solve sets up again
            solverNeedsUpdate = true;
        }
    };

    // A Block has no error to read, and a tie can move a blocked curve: each must be where the
    // first solution has it
    auto blockedStay = [&]() {
        const auto now = extract();
        return std::all_of(constraints.begin(), constraints.end(), [&](const Constraint* c) {
            return c->Type != Block || !c->isActive || !c->isDriving || c->First < 0
                || (c->First < static_cast<int>(now.size())
                    && now[c->First]->isSame(*kept[c->First], cornerBar, cornerBar));
        });
    };

    // the solve sequence without the continuation, at the bar
    auto solves = [&](const std::vector<Constraint*>& list, int dof) {
        return dof >= 0 && !solvedSketch.hasConflicts() && !solvedSketch.hasMalformedConstraints()
            && solveLadderOrPlain(list, newcomer) == 0
            && everyConstraintHolds(constraints, solvedSketch);
    };
    auto isSound = [&]() {
        return std::none_of(corners.begin(), corners.end(), isOpen) && blockedStay()
            && !collapsesACurve(*this, solvedSketch)
            && meetsAnAngleByShrinking(*this, solvedSketch).level == Shrunk::No;
    };

    // 1. from the geometry as drawn, the opened corners tied. The opening may pass to another
    // corner: that one is tied too, from the third time on all of them. Not all at once: a tie the
    // constraints already imply is a repeat, with which the solve may leave the nearest solution.
    for (int round = 1;; ++round) {
        std::vector<Constraint*> tied = constraints;
        for (const auto& tie : ties) {
            tied.push_back(tie.get());
        }
        if (!solves(tied,
                    solvedSketch.setUpSketch(
                        getCompleteGeometry(), tied, getExternalGeometryCount()))) {
            return false;
        }
        const bool opened = std::any_of(corners.begin(), corners.end(), isOpen);
        if (!opened || !tieOpened(round >= 3)) {
            break;
        }
    }
    if (!isSound()) {
        return false;
    }
    // 2. the closed solution must stand under the sketch's own constraints alone
    const int dof = setUpAt(extract());
    if (!solves(constraints, dof) || !isSound()) {
        return false;
    }
    restore.undo = nullptr;
    kept.clear();
    lastDoF = dof;
    retrieveSolverDiagnostics();
    return true;
}

static std::vector<Part::Geometry*> pointersTo(const std::vector<std::unique_ptr<Part::Geometry>>& geometry)
{
    std::vector<Part::Geometry*> list;
    list.reserve(geometry.size());
    for (const auto& geo : geometry) {
        list.push_back(geo.get());
    }
    return list;
}

// FreeCAD-CH (ops#1557): \a solver answers what is free as \a figure has it noted, not as it finds it
// where it is set up: with ends on their touching point that is not reliable
static void tellWhatIsFree(const Sketch& solver, const std::vector<Part::Geometry*>& figure)
{
    const auto type = SolverGeometryExtension::getClassTypeId();
    for (std::size_t i = 0; i < figure.size(); ++i) {
        const auto told = solver.getSolverExtension(static_cast<int>(i));
        if (told && figure[i]->hasExtension(type)) {
            *told = *std::static_pointer_cast<const SolverGeometryExtension>(
                figure[i]->getExtension(type).lock());
        }
    }
}

// FreeCAD-CH (ops#1557 case 1, ops#1561; notes/sketcher-touching-corner-1557.md): ends that lie where
// two curves only touch are found by the solver to sqrt(8 r * 1e-10) along them, some 1e-5: two of
// them that met part, and tied ones slide. Those this solve moved are put on the touching point, the
// exact solution, if the sketch's own constraints then hold as well as they did. Nothing is
// placed where the end is free: the place is the user's. Asked beside it, since on it
// the equations repeat to first order and call an end free that has no other place.
bool SketchObject::placeTouchingEnds(
    std::vector<std::unique_ptr<Part::Geometry>>& kept,
    bool byEquation
)
{
    const std::vector<Constraint*>& constraints = Constraints.getValues();
    const int externals = getExternalGeometryCount();
    const auto solution = [this]() {
        std::vector<std::unique_ptr<Part::Geometry>> geometry;
        for (Part::Geometry* geo : solvedSketch.extractGeometry(true, true)) {
            geometry.emplace_back(geo);
        }
        return geometry;
    };
    std::vector<std::unique_ptr<Part::Geometry>> found;  // the solution, when not in `kept` already
    if (kept.empty()) {
        found = solution();
    }
    const auto& solved = kept.empty() ? found : kept;
    const std::vector<Part::Geometry*> list = pointersTo(solved);
    // how far the worst of the constraints is off
    const auto worst = [&]() {
        double most = 0.0;
        const std::map<int, double> errors = solvedSketch.calculateConstraintErrors();
        for (std::size_t i = 0; i < constraints.size(); ++i) {
            const auto error = errors.find(static_cast<int>(i) + 1);
            if (constraints[i]->isDriving && constraints[i]->isActive && error != errors.end()) {
                most = std::isnan(error->second) ? std::numeric_limits<double>::infinity()
                                                 : std::max(most, std::abs(error->second));
            }
            if (std::isinf(most)) {
                break;
            }
        }
        return most;
    };
    // What the solution was met to: a solve all together is accepted to 1e-7, which leaves an end some
    // 5e-4 off. The repeats that the B2 retry left out are held to no more
    const double allowed = byEquation ? 1e-7 : std::clamp(worst(), solverBar, 1e-7);
    std::vector<TouchingEnds> groups = touchingEnds(list, externals, constraints, allowed);
    const std::vector<Part::Geometry*> drawn = getCompleteGeometry();
    if (drawn.size() != list.size()) {
        return false;
    }
    std::erase_if(groups, [&](const TouchingEnds& group) {
        const auto stays = [&](int curve) { return list[curve]->isSame(*drawn[curve], 1e-9, 1e-9); };
        return group.off <= 1e-9
            || (stays(group.round) && stays(group.other)
                && std::all_of(group.ends.begin(), group.ends.end(), [&](const auto& end) {
                       // isSame() takes an arc's ends by their angles, which say little at 1 m
                       return stays(end.first)
                           && (getPoint(list[end.first], end.second)
                               - getPoint(drawn[end.first], end.second)).Length() <= 1e-9;
                   }));
    });
    // An end that nothing ties to a group, and that lies with it, would be left behind: the profile
    // would open where it is closed. Dropped until none is left, since a group can be the other's end
    const auto leavesAnEndBehind = [&](const TouchingEnds& group) {
        const Base::Vector3d at = getPoint(list[group.ends.front().first], group.ends.front().second);
        for (int geoId = 0; geoId <= getHighestCurveIndex(); ++geoId) {
            const Part::Geometry* geo = list[geoId];
            if (GeometryFacade::getConstruction(geo)
                || !(geo->is<Part::GeomLineSegment>() || geo->is<Part::GeomArcOfCircle>())) {
                continue;
            }
            for (const PointPos pos : {PointPos::start, PointPos::end}) {
                const auto isIt = [&](const TouchingEnds& other) {
                    return (other.place - group.place).Length() <= cornerBar
                        && std::ranges::find(other.ends, std::pair(geoId, pos)) != other.ends.end();
                };
                if ((getPoint(geo, pos) - at).Length() <= cornerBar
                    && std::none_of(groups.begin(), groups.end(), isIt)) {
                    return true;
                }
            }
        }
        return false;
    };
    for (auto left = groups.begin(); left != groups.end();) {
        left = std::find_if(groups.begin(), groups.end(), leavesAnEndBehind);
        if (left != groups.end()) {
            groups.erase(left);
            left = groups.begin();
        }
    }
    if (groups.empty() || collapsesACurve(*this, solvedSketch)) {
        return false;
    }

    // held along the curves for one solve, or the solver slides an end back to where something that
    // follows it (an Equal line, a mirrored point) still is; these outlive the solver's use of them
    std::vector<std::unique_ptr<Constraint>> holds;
    const auto withHolds = [&](const std::vector<TouchingEnds>& at) {
        std::vector<Constraint*> imposed = constraints;
        for (const TouchingEnds& group : at) {
            const bool up = std::abs(group.along.y) > std::abs(group.along.x);
            auto hold = std::make_unique<Constraint>();
            hold->Type = up ? DistanceY : DistanceX;
            hold->First = GeoEnum::RtPnt;
            hold->FirstPos = PointPos::start;
            hold->Second = group.ends.front().first;
            hold->SecondPos = group.ends.front().second;
            hold->setValue(up ? group.place.y : group.place.x);
            imposed.push_back(hold.get());
            holds.push_back(std::move(hold));
        }
        return imposed;
    };

    // What a refusal, or an exception, goes back to, as in closeTwinCorners(): the solution, and the
    // values that a solve writes into the reference dimensions
    std::vector<std::pair<Constraint*, double>> driven;
    for (Constraint* c : constraints) {
        if (!c->isDriving) {
            driven.emplace_back(c, c->getValue());
        }
    }
    if (kept.empty()) {
        kept = std::move(found);
    }
    struct Restore
    {
        std::function<void()> undo;
        std::function<void()> always;
        ~Restore()
        {
            if (undo) {
                undo();
            }
            always();
        }
    } restore;
    restore.always = [this]() { solvedSketch.setRedundancyByEquation(false); };
    restore.undo = [&]() {
        for (const auto& [constraint, value] : driven) {
            constraint->setValue(value);
        }
        try {
            solvedSketch.setUpSketch(list, constraints, externals);
            tellWhatIsFree(solvedSketch, list);
        }
        catch (...) {  // from a destructor: the next solve sets up again
            solverNeedsUpdate = true;
        }
    };
    solvedSketch.setRedundancyByEquation(byEquation);  // as the solve that found it
    const auto setsUp = [&](const std::vector<std::unique_ptr<Part::Geometry>>& at,
                            const std::vector<Constraint*>& imposed) {
        return solvedSketch.setUpSketch(pointersTo(at), imposed, externals) >= 0
            && !solvedSketch.hasConflicts() && !solvedSketch.hasMalformedConstraints();
    };

    // nothing free, a little to either side of the place
    for (const double shift : {1.0, -1.0}) {
        if (!setsUp(besideTheirPlace(list, groups, shift), constraints)) {
            return false;
        }
        const auto there = solution();
        for (const TouchingEnds& group : groups) {
            for (const auto& [curve, pos] : group.ends) {
                const auto state = std::static_pointer_cast<const SolverGeometryExtension>(
                    there[curve]->getExtension(SolverGeometryExtension::getClassTypeId()).lock());
                if (!state || state->getPoint(pos).getStatus() == SolverGeometryExtension::Dependent) {
                    return false;
                }
            }
        }
    }

    // The place is that of the curves as found. A long lever, or a centre that follows the end, takes
    // it along when the solver settles them, so it is asked of the placed figure again
    auto placed = besideTheirPlace(list, groups, 0.0);
    for (int round = 0;; ++round) {
        if (setsUp(placed, withHolds(groups)) && solvedSketch.solve() == GCS::Success) {
            placed = solution();
        }
        if (!setsUp(placed, constraints) || solvedSketch.solve() != GCS::Success
            || !(worst() <= allowed) || collapsesACurve(*this, solvedSketch)
            || !blockedCurvesStay(*this, solvedSketch, [&](int geoId) { return list[geoId]; })) {
            return false;
        }
        placed = solution();
        const std::vector<TouchingEnds> now =
            touchingEnds(pointersTo(placed), externals, constraints, allowed);
        bool there = true;
        for (TouchingEnds& group : groups) {
            const auto same = std::ranges::find(now, group.ends, &TouchingEnds::ends);
            if (same == now.end()) {
                return false;
            }
            there = there && same->off <= 1e-9;
            group.place = same->place;
            group.along = same->along;
        }
        if (there) {
            break;
        }
        if (round == 2) {
            return false;
        }
        placed = besideTheirPlace(pointersTo(placed), groups, 0.0);
    }
    // and nothing went farther than the ends had to, or than a joint is wide
    double most = 1e-7;
    for (const TouchingEnds& group : groups) {
        most = std::max(most, 2.0 * group.off);
    }
    for (int geoId = 0; geoId <= getHighestCurveIndex(); ++geoId) {
        const Part::Geometry* was = list[geoId];
        if (!was->is<Part::GeomLineSegment>() && !was->is<Part::GeomArcOfCircle>()
            && !was->is<Part::GeomCircle>() && !was->is<Part::GeomPoint>()) {
            continue;
        }
        for (const PointPos pos : {PointPos::start, PointPos::end, PointPos::mid}) {
            const bool isThere = pos == PointPos::mid
                ? was->is<Part::GeomArcOfCircle>() || was->is<Part::GeomCircle>()
                : !was->is<Part::GeomCircle>()
                    && (pos == PointPos::start || !was->is<Part::GeomPoint>());
            if (isThere
                && !((getPoint(placed[geoId].get(), pos) - getPoint(was, pos)).Length()
                     <= most)) {
                return false;
            }
        }
    }

    // nor does another corner open that was closed: the solves above can slide an end that isn't placed
    std::vector<std::pair<Base::Vector3d, Base::Vector3d>> joints;  // each end as found and as placed
    for (std::size_t i = 0; i < list.size(); ++i) {
        // lines, arcs of any kind and splines: whatever has ends
        if (list[i]->isDerivedFrom<Part::GeomTrimmedCurve>() || list[i]->is<Part::GeomBSplineCurve>()) {
            for (const PointPos pos : {PointPos::start, PointPos::end}) {
                joints.emplace_back(getPoint(list[i], pos), getPoint(placed[i].get(), pos));
            }
        }
    }
    std::ranges::sort(joints, {}, [](const auto& joint) { return joint.first.x; });
    for (auto one = joints.begin(); one != joints.end(); ++one) {
        for (auto two = std::next(one);
             two != joints.end() && two->first.x - one->first.x <= cornerBar;
             ++two) {
            if ((two->first - one->first).Length() <= cornerBar
                && !((two->second - one->second).Length() <= cornerBar)) {
                return false;
            }
        }
    }

    // what was found free, and the diagnosis, stay as reported: on the place they are not reliable
    const auto type = SolverGeometryExtension::getClassTypeId();
    for (std::size_t i = 0; i < placed.size(); ++i) {
        if (list[i]->hasExtension(type)) {
            placed[i]->setExtension(list[i]->getExtension(type).lock()->copy());
        }
    }
    tellWhatIsFree(solvedSketch, list);
    restore.undo = nullptr;
    kept = std::move(placed);
    return true;
}

// FreeCAD-CH (ops#1557 case 1): sets the solver up with \a groups a little beside their place, where the diagnosis is right. The
// degrees of freedom there; none if that figure can't tell. The caller sets the solver up again.
static std::optional<int> setUpBeside(const SketchObject& sketch,
                                      Sketch& solver,
                                      const std::vector<Part::Geometry*>& geometry,
                                      const std::vector<TouchingEnds>& groups)
{
    const auto beside = besideTheirPlace(geometry, groups, 1.0);
    const int dof = solver.setUpSketch(pointersTo(beside),
                                       sketch.Constraints.getValues(),
                                       sketch.getExternalGeometryCount());
    if (dof < 0 || solver.hasConflicts() || solver.hasMalformedConstraints()) {
        return std::nullopt;
    }
    return dof;
}

// On its place a touching end is called free, or a constraint repeated. With neither the diagnosis is
// right, and a corner that is no double root (its centre level with it) costs nothing
static bool anyIsFree(const Sketch& solver, const std::vector<TouchingEnds>& groups)
{
    return std::any_of(groups.begin(), groups.end(), [&](const TouchingEnds& group) {
        return std::any_of(group.ends.begin(), group.ends.end(), [&](const auto& end) {
            const auto state = solver.getSolverExtension(end.first);
            return state
                && state->getPoint(end.second).getStatus() == SolverGeometryExtension::Dependent;
        });
    });
}

void SketchObject::diagnoseBesideTouchingEnds(std::vector<std::unique_ptr<Part::Geometry>>& kept)
{
    std::vector<std::unique_ptr<Part::Geometry>> solution;
    if (kept.empty()) {
        for (Part::Geometry* geo : solvedSketch.extractGeometry(true, true)) {
            solution.emplace_back(geo);
        }
    }
    const std::vector<Part::Geometry*> list = pointersTo(kept.empty() ? solution : kept);
    const auto groups = endsOnTheirPlace(
        list, getExternalGeometryCount(), Constraints.getValues());
    if (groups.empty()
        || !(lastHasRedundancies || lastHasPartialRedundancies
             || anyIsFree(solvedSketch, groups))) {
        return;
    }
    if (kept.empty()) {
        kept = std::move(solution);
    }
    if (const std::optional<int> dof = setUpBeside(*this, solvedSketch, list, groups)) {
        lastDoF = *dof;
        retrieveSolverDiagnostics();
        // what is free, for the geometry that is written
        for (std::size_t i = 0; i < list.size(); ++i) {
            if (const auto there = solvedSketch.getSolverExtension(static_cast<int>(i))) {
                list[i]->setExtension(there->copy());
            }
        }
    }
    solvedSketch.setUpSketch(list, Constraints.getValues(), getExternalGeometryCount());
    tellWhatIsFree(solvedSketch, list);
}

// FreeCAD-CH (ops#1455): a point that Trim left for a dimension of a cut-away end can stop a solve that
// works without it: a corner's edge that a wider step takes through zero length, with a point on its
// line, has no way round in the least squares nor in the ramp, though a solution is there. So, only after
// all else failed, or met the constraints by shrinking a curve to a point, the sketch is solved without
// those points (as it was before Trim kept them) and then, from there, with them. Without them the edge
// can still end up reversed on its own line, where the angle is at its jump from pi to -pi: rounding
// decides whether it turns back or is met by an edge of nearly no length, so the same edit was refused
// on one machine and not on another. The first try therefore holds the lines under those points at
// their drawn length: they move and never pass through zero. Where a length has to change, the try
// without that follows. True when every constraint is met to 1e-7, those the second diagnosis calls
// repeats included, and no angle is met by shrinking lines (the code after a solve would take the plain
// solve again, which failed), nor does \a accept, the caller's own bar, refuse it. Otherwise the
// solver is set up from the drawn geometry again, and the reference dimensions, which every solve
// writes, have their values back. The degrees of freedom of the setup that solved it, for the caller
// to keep with that setup's diagnosis: the one from the drawn geometry can differ. None when refused.
static std::optional<int> solveTrimPointsLast(const SketchObject& sketch,
                                              Sketch& solver,
                                              const std::function<bool()>& accept = {})
{
    const std::set<long> points = sketch.getUsedTrimPointIds();
    if (points.empty()) {
        return std::nullopt;
    }
    int solvedDoF = 0;
    const std::vector<Constraint*>& constraints = sketch.Constraints.getValues();
    std::set<int> skipped;
    std::set<int> cutLines;
    for (int i = 0; i < static_cast<int>(constraints.size()); ++i) {
        const Constraint* c = constraints[i];
        for (int k = 0; c->hasElement(k); ++k) {
            long id = 0;
            const int geoId = c->getGeoId(k);
            if (geoId >= 0 && sketch.getGeometryId(geoId, id) == 0 && points.contains(id)) {
                skipped.insert(i);
                if (c->Type == PointOnObject && k == 0 && c->Second >= 0) {
                    cutLines.insert(c->Second);
                }
            }
        }
    }
    // the drawn lengths, after the sketch's own constraints so that the indices stay
    std::vector<std::unique_ptr<Constraint>> lengths;
    std::vector<Constraint*> withLengths = constraints;
    for (int geoId : cutLines) {
        if (const auto* line = dynamic_cast<const Part::GeomLineSegment*>(sketch.getGeometry(geoId))) {
            auto length = std::make_unique<Constraint>();
            length->Type = Sketcher::Distance;
            length->First = geoId;
            length->setValue((line->getEndPoint() - line->getStartPoint()).Length());
            withLengths.push_back(length.get());
            lengths.push_back(std::move(length));
        }
    }
    std::vector<std::pair<Constraint*, double>> references;
    for (Constraint* c : constraints) {
        if (!c->isDriving) {
            references.emplace_back(c, c->getValue());
        }
    }
    auto everyConstraintIsMet = [&]() {
        const std::map<int, double> errors = solver.calculateConstraintErrors();
        for (std::size_t i = 0; i < constraints.size(); ++i) {
            const auto found = errors.find(static_cast<int>(i) + 1);
            if (constraints[i]->isDriving && constraints[i]->isActive && found != errors.end()
                && !(std::abs(found->second) < 1e-7)) {  // NaN fails
                return false;
            }
        }
        return true;
    };
    auto solves = [&](const std::vector<Part::Geometry*>& geometry,
                      const std::vector<Constraint*>& imposed,
                      const std::set<int>& without) {
        solver.setSkippedConstraints(without);
        solvedDoF = solver.setUpSketch(geometry, imposed, sketch.getExternalGeometryCount());
        return solvedDoF >= 0 && !solver.hasMalformedConstraints() && !solver.hasConflicts()
            && solver.solve() == GCS::Success && !collapsesACurve(sketch, solver);
    };
    auto solvesInTurn = [&](const std::vector<Constraint*>& first) {
        if (!solves(sketch.getCompleteGeometry(), first, skipped)) {
            return false;
        }
        std::vector<std::unique_ptr<Part::Geometry>> placed;
        for (Part::Geometry* geo : solver.extractGeometry()) {
            placed.emplace_back(geo);
        }
        std::vector<Part::Geometry*> start = sketch.getCompleteGeometry();
        for (std::size_t i = 0; i < placed.size() && i < start.size(); ++i) {
            start[i] = placed[i].get();
        }
        return solves(start, constraints, {}) && everyConstraintIsMet()
            && meetsAnAngleByShrinking(sketch, solver).level == Shrunk::No;
    };
    auto setUpAsDrawn = [&]() {
        for (const auto& [constraint, value] : references) {
            constraint->setValue(value);
        }
        solver.setSkippedConstraints({});
        solver.setUpSketch(
            sketch.getCompleteGeometry(), constraints, sketch.getExternalGeometryCount());
    };
    try {
        if (((!lengths.empty() && solvesInTurn(withLengths)) || solvesInTurn(constraints))
            && (!accept || accept())) {
            return solvedDoF;
        }
    }
    catch (...) {
        setUpAsDrawn();  // the solver points at the lengths above, which end here
        throw;
    }
    setUpAsDrawn();
    return std::nullopt;
}

// FreeCAD-CH (ops#1523): whether a dimension has another value than the one remembered. The same figure
// written another way (20.502 for 20.1 * 1.02, typed or by an expression) is a double next to it: no
// edit. The bound is the one of nearlyEqual() in App/PropertyExpressionEngine.cpp.
static bool isAnotherValue(double remembered, double now)
{
    return std::abs(remembered - now)
        > 1e-9 * std::max({1e-3, std::abs(remembered), std::abs(now)});
}

bool SketchObject::missesOnlyChangedDimensions() const
{
    const std::vector<Constraint*>& constraints = Constraints.getValues();
    bool changed = false;
    const auto& known = lastAskedDatums();
    const std::map<int, double> errors = solvedSketch.calculateConstraintErrors();
    for (std::size_t i = 0; i < constraints.size(); ++i) {
        const Constraint* c = constraints[i];
        const auto found = errors.find(static_cast<int>(i) + 1);
        if (!c->isDriving || !c->isActive || found == errors.end()
            || std::abs(found->second) <= 1e-5) {  // the ladder's bar for a changed dimension
            continue;
        }
        const auto external = [](int geo) {
            return geo != GeoEnum::GeoUndef && geo <= GeoEnum::RefExt;
        };
        // a dimension whose value changed, not one just added to a rough drawing
        if (!c->isDimensional() || external(c->First) || external(c->Second) || external(c->Third)
            || i >= known.size() || known[i].first != datumIdentity(*c)
            || !std::isfinite(known[i].second) || !isAnotherValue(known[i].second, c->getValue())) {
            return false;
        }
        changed = true;
    }
    return changed;
}

// FreeCAD-CH (ops#1455): the lines that Split cut into pieces: a driving Tangent ties the ends of two
// pieces that run on in one direction. Each piece with its end that comes first, in order along the line.
// Not a line with an end tied to two others: which piece runs on is not told
using LinePieces = std::vector<std::pair<int, PointPos>>;
static PointPos otherEnd(PointPos pos)
{
    return pos == PointPos::start ? PointPos::end : PointPos::start;
}
static std::vector<LinePieces> linesInPieces(const SketchObject& sketch)
{
    using End = std::pair<int, PointPos>;
    const auto isEndOfALine = [&](const End& end) {
        return end.first >= 0 && (end.second == PointPos::start || end.second == PointPos::end)
            && dynamic_cast<const Part::GeomLineSegment*>(sketch.getGeometry(end.first));
    };
    std::map<End, End> tiedTo;
    std::set<int> branching;  // the pieces at such an end
    for (const Constraint* c : sketch.Constraints.getValues()) {
        const End a(c->First, c->FirstPos);
        const End b(c->Second, c->SecondPos);
        if (c->Type != Tangent || !c->isDriving || !c->isActive || c->Third != GeoEnum::GeoUndef
            || a.first == b.first || !isEndOfALine(a) || !isEndOfALine(b)) {
            continue;
        }
        const Base::Vector3d in =
            sketch.getPoint(a.first, a.second) - sketch.getPoint(a.first, otherEnd(a.second));
        const Base::Vector3d out =
            sketch.getPoint(b.first, otherEnd(b.second)) - sketch.getPoint(b.first, b.second);
        if (in * out <= 0.0) {
            continue;  // folded back
        }
        for (const End& end : {a, b}) {
            if (const auto found = tiedTo.find(end); found != tiedTo.end()) {
                branching.insert({a.first, b.first, found->second.first});
            }
        }
        tiedTo.emplace(a, b);
        tiedTo.emplace(b, a);
    }
    std::vector<LinePieces> lines;
    std::set<int> seen;
    for (const auto& [end, other] : tiedTo) {
        End first(end.first, otherEnd(end.second));
        if (tiedTo.contains(first) || !seen.insert(first.first).second) {
            continue;  // not the first or last piece, or the line from its other side
        }
        LinePieces line {first};
        for (auto next = tiedTo.find(end); next != tiedTo.end();
             next = tiedTo.find({line.back().first, otherEnd(line.back().second)})) {
            if (!seen.insert(next->second.first).second) {
                break;
            }
            line.push_back(next->second);
        }
        if (std::ranges::none_of(line, [&](const End& piece) { return branching.contains(piece.first); })) {
            lines.push_back(std::move(line));
        }
    }
    return lines;
}

// FreeCAD-CH (ops#1455): whether the end of a line goes past the centre of the round curve it lies on, or
// past the point it has a distance from, along the line: from one crossing of line and circle to the
// other. The constraint holds at both, and no line turns nor does the centre change its side.
// \a found (ops#1586), for a solve that succeeded: asked only of the points held on a round curve, and
// filled with every such line's end and the centre it went past.
// \a distanceTurned (ops#1604): a Distance is asked only of the lines that don't keep their direction
static bool leavesItsCrossing(
    const SketchObject& sketch,
    const Sketch& solved,
    std::vector<std::pair<std::pair<int, PointPos>, std::pair<int, PointPos>>>* found = nullptr,
    bool distanceTurned = false)
{
    using End = std::pair<int, PointPos>;
    const auto isRound = [&](int geoId) {
        const Part::Geometry* geo =
            geoId == GeoEnum::GeoUndef ? nullptr : sketch.getGeometry(geoId);
        return dynamic_cast<const Part::GeomCircle*>(geo)
            || dynamic_cast<const Part::GeomArcOfCircle*>(geo);
    };
    const auto same = [](const auto& figure, const End& a, const End& b) {
        return (figure.getPoint(a.first, a.second) - figure.getPoint(b.first, b.second)).Length()
            < 1e-6;
    };
    // asked of every line that ends at the point: at a corner the constraint can name either line's end
    const auto passes = [&](const End& point, const End& other, bool turnedOnly) {
        if (point.first == GeoEnum::GeoUndef || point.second == PointPos::none
            || other.first == GeoEnum::GeoUndef || other.first == point.first) {
            return false;
        }
        const bool onCurve = isRound(other.first) && other.second != PointPos::mid;
        if (!onCurve && other.second == PointPos::none) {
            return false;
        }
        const End centre(other.first, onCurve ? PointPos::mid : other.second);
        for (int geoId = 0; geoId <= sketch.getHighestCurveIndex(); ++geoId) {
            if (!dynamic_cast<const Part::GeomLineSegment*>(sketch.getGeometry(geoId))) {
                continue;
            }
            if (turnedOnly) {
                const auto way = [&](const auto& figure) {
                    Base::Vector3d along =
                        figure.getPoint(geoId, PointPos::end) - figure.getPoint(geoId, PointPos::start);
                    return along.Normalize();
                };
                if ((way(sketch) - way(solved)).Length() < 1e-6) {
                    continue;
                }
            }
            for (const PointPos pos : {PointPos::start, PointPos::end}) {
                const End end(geoId, pos);
                if (end != point && !(same(sketch, end, point) && same(solved, end, point))) {
                    continue;
                }
                // how much further than the centre the end lies, the way the line runs
                const auto past = [&](const auto& figure) {
                    Base::Vector3d way =
                        figure.getPoint(geoId, PointPos::end) - figure.getPoint(geoId, PointPos::start);
                    way.Normalize();
                    return (figure.getPoint(geoId, pos) - figure.getPoint(centre.first, centre.second))
                        * way;
                };
                const double drawn = past(sketch);
                const double there = past(solved);
                if (std::abs(drawn) > 1e-5 && std::abs(there) > 1e-5 && (drawn < 0) != (there < 0)) {
                    if (!found) {
                        return true;
                    }
                    found->emplace_back(end, centre);
                }
            }
        }
        return false;
    };
    const bool any = std::ranges::any_of(sketch.Constraints.getValues(), [&](const Constraint* c) {
        if (!c->isActive || !c->isDriving
            || !(c->Type == PointOnObject
                 || (!found
                     && (c->Type == Coincident || c->Type == Sketcher::Distance || c->Type == Tangent
                         || c->Type == Perpendicular)))) {
            return false;
        }
        const End first(c->First, c->FirstPos);
        const End second(c->Second, c->SecondPos);
        const bool turnedOnly = distanceTurned && c->Type == Sketcher::Distance;
        return passes(first, second, turnedOnly) || passes(second, first, turnedOnly);
    });
    return any || (found && !found->empty());
}

// FreeCAD-CH (ops#1455): what a trial with held shares leaves behind is put back unless it is accepted: every
// solve writes the reference dimensions
struct PutBack
{
    Sketch& solver;
    std::vector<std::pair<Constraint*, double>> references;
    PutBack(Sketch& solver, const std::vector<Constraint*>& constraints)
        : solver(solver)
    {
        for (Constraint* c : constraints) {
            if (!c->isDriving) {
                references.emplace_back(c, c->getValue());
            }
        }
    }
    PutBack(const PutBack&) = delete;
    PutBack& operator=(const PutBack&) = delete;
    ~PutBack()
    {
        solver.setHeldShares({});
        for (const auto& [constraint, value] : references) {
            constraint->setValue(value);
        }
    }
};

// FreeCAD-CH (ops#1586): from a solution with arcs that lie over themselves (\a chains), their split points put
// at their drawn shares of the arc between the solved outer ends, and solved from there. Where the solver
// takes them back, something hangs on them: then held there first, so that it follows. The outline is the one
// the solver found. @return the degrees of freedom, with the solver at the solution; none when refused
static std::optional<int> solveSlidingJoints(const SketchObject& sketch,
                                             Sketch& solver,
                                             const std::vector<std::vector<int>>& chains,
                                             const std::vector<std::unique_ptr<Part::Geometry>>& before)
{
    const std::vector<Constraint*>& constraints = sketch.Constraints.getValues();
    PutBack restore(solver, constraints);
    const auto pieces = arcsInPieces(sketch);
    // the first solution may rightly have crossed a side: only what the slide adds is refused
    const auto flips = [&]() {
        return std::array<bool, 4> {
            turnsALine(sketch, solver),
            leavesTheDrawnSide(sketch, solver, 1e-5, /*sweeps*/ false, /*namedOnly*/ true),
            leavesItsCrossing(sketch, solver),
            turnsATiedPoint(sketch, solver, before)};
    };
    const auto first = flips();
    const auto startFrom = [&](const std::vector<std::unique_ptr<Part::Geometry>>& placed) {
        std::vector<Part::Geometry*> start = sketch.getCompleteGeometry();
        for (std::size_t i = 0; i < placed.size() && i < start.size(); ++i) {
            start[i] = placed[i].get();
        }
        return start;
    };
    const auto range = [](const Part::Geometry* geo) {
        std::pair<double, double> ends;
        static_cast<const Part::GeomArcOfCircle*>(geo)->getRange(ends.first, ends.second, true);
        return ends;
    };
    auto placed = geometryOf(solver);
    std::vector<Sketch::HeldShare> shares;
    for (const std::vector<int>& chain : chains) {
        std::vector<double> until;
        double drawn = 0.0;
        for (int geoId : chain) {
            const auto [start, end] = range(sketch.getGeometry(geoId));
            drawn += end - start;
            until.push_back(drawn);
        }
        const double start = range(placed[chain.front()].get()).first;
        double sweep = std::fmod(range(placed[chain.back()].get()).second - start,
                                 2.0 * std::numbers::pi);
        if (sweep < 0.0) {
            sweep += 2.0 * std::numbers::pi;
        }
        double at = start;
        for (std::size_t i = 0; i < chain.size(); ++i) {
            const double end = start + sweep * until[i] / drawn;
            static_cast<Part::GeomArcOfCircle*>(placed[chain[i]].get())->setRange(at, end, true);
            at = end;
            if (i + 1 < chain.size()) {
                shares.push_back({.point = {chain[i], PointPos::end},
                                  .from = {chain.front(), PointPos::start},
                                  .to = {chain.back(), PointPos::end},
                                  .share = until[i] / drawn,
                                  .onArcs = true});
            }
        }
    }
    int dof = -1;
    const auto solves = [&](const std::vector<Part::Geometry*>& from,
                            std::vector<Sketch::HeldShare> held) {
        solver.setHeldShares(std::move(held));
        dof = solver.setUpSketch(from, constraints, sketch.getExternalGeometryCount());
        return dof >= 0 && !solver.hasMalformedConstraints() && !solver.hasConflicts()
            && solver.solve() == GCS::Success && !collapsesACurve(sketch, solver)
            && arcsOverThemselves(sketch, solver, pieces).empty();
    };
    const auto accepts = [&](const std::vector<std::unique_ptr<Part::Geometry>>& from) {
        if (!solves(startFrom(from), {}) || !everyConstraintHolds(constraints, solver)
            || meetsAnAngleByShrinking(sketch, solver).level != Shrunk::No
            || !blockedCurvesStay(sketch, solver, [&](int geoId) { return sketch.getGeometry(geoId); })) {
            return false;
        }
        const auto now = flips();
        for (std::size_t i = 0; i < now.size(); ++i) {
            if (now[i] && !first[i]) {
                return false;
            }
        }
        return true;
    };
    if (!accepts(placed)
        && !(solves(startFrom(placed), std::move(shares)) && accepts(geometryOf(solver)))) {
        return std::nullopt;
    }
    restore.references.clear();
    return dof;
}

// FreeCAD-CH (ops#1586): from a solution (\a first) with lines' ends at the other crossing of the round curve
// they lie on (\a crossed: the end and the centre it went past), each put at the crossing across the centre,
// the points where Split cut the line at their drawn shares, and solved from there. Taken only as the drawn
// figure, with every end on its side. @return as solveSlidingPoints()
static std::optional<int> solveAtTheirCrossings(
    const SketchObject& sketch,
    Sketch& solver,
    std::vector<std::unique_ptr<Part::Geometry>> first,
    const std::vector<std::pair<std::pair<int, PointPos>, std::pair<int, PointPos>>>& crossed,
    const std::vector<std::unique_ptr<Part::Geometry>>& before)
{
    using End = std::pair<int, PointPos>;
    const std::vector<Constraint*>& constraints = sketch.Constraints.getValues();
    PutBack restore(solver, constraints);
    const auto lineAt = [&](int geoId) {
        return geoId < 0 || geoId >= static_cast<int>(first.size())
            ? nullptr
            : dynamic_cast<Part::GeomLineSegment*>(first[geoId].get());
    };
    const auto pointAt = [&](const End& end) {
        const auto* line = lineAt(end.first);
        return end.second == PointPos::start ? line->getStartPoint() : line->getEndPoint();
    };
    const auto put = [&](const End& end, const Base::Vector3d& point) {
        auto* line = lineAt(end.first);
        end.second == PointPos::start ? line->setPoints(point, line->getEndPoint())
                                      : line->setPoints(line->getStartPoint(), point);
    };
    std::map<End, Base::Vector3d> moved;
    for (const auto& [end, centre] : crossed) {
        const auto* line = lineAt(end.first);
        const Part::Geometry* round = centre.first >= 0 && centre.first < static_cast<int>(first.size())
            ? first[centre.first].get()
            : sketch.getGeometry(centre.first);
        const auto* circle = dynamic_cast<const Part::GeomCircle*>(round);
        const auto* arc = dynamic_cast<const Part::GeomArcOfCircle*>(round);
        if (!line || (!circle && !arc)) {
            return std::nullopt;
        }
        const Base::Vector3d middle = circle ? circle->getCenter() : arc->getCenter();
        Base::Vector3d way = line->getEndPoint() - line->getStartPoint();
        if (way.Length() < Precision::Confusion()) {
            return std::nullopt;
        }
        way.Normalize();
        const Base::Vector3d there = pointAt(end);
        const Base::Vector3d across = there - way * (2.0 * ((there - middle) * way));
        // with the other lines that end there
        for (int geoId = 0; geoId <= sketch.getHighestCurveIndex(); ++geoId) {
            if (!lineAt(geoId)) {
                continue;
            }
            for (const PointPos pos : {PointPos::start, PointPos::end}) {
                const End other(geoId, pos);
                if (other != end
                    && ((pointAt(other) - there).Length() > 1e-6
                        || (sketch.getPoint(geoId, pos) - sketch.getPoint(end.first, end.second)).Length()
                            > 1e-6)) {
                    continue;
                }
                const auto [at, isNew] = moved.emplace(other, across);
                if (!isNew && (at->second - across).Length() > 1e-6) {
                    return std::nullopt;  // a corner with two lines that say different places
                }
            }
        }
    }
    for (const auto& [end, point] : moved) {
        put(end, point);
    }
    for (const LinePieces& line : linesInPieces(sketch)) {
        const End from = line.front();
        const End to(line.back().first, otherEnd(line.back().second));
        if (!moved.contains(from) && !moved.contains(to)) {
            continue;
        }
        double drawn = 0.0;
        std::vector<double> until;
        for (const auto& [geoId, pos] : line) {
            drawn += (sketch.getPoint(geoId, otherEnd(pos)) - sketch.getPoint(geoId, pos)).Length();
            until.push_back(drawn);
        }
        const Base::Vector3d start = pointAt(from);
        const Base::Vector3d run = pointAt(to) - start;
        for (std::size_t i = 0; i + 1 < line.size(); ++i) {
            const Base::Vector3d joint = start + run * (until[i] / drawn);
            put({line[i].first, otherEnd(line[i].second)}, joint);
            put(line[i + 1], joint);
        }
    }
    std::vector<Part::Geometry*> start = sketch.getCompleteGeometry();
    for (std::size_t i = 0; i < first.size() && i < start.size(); ++i) {
        start[i] = first[i].get();
    }
    const int dof = solver.setUpSketch(start, constraints, sketch.getExternalGeometryCount());
    if (dof < 0 || solver.hasMalformedConstraints() || solver.hasConflicts()
        || solver.solve() != GCS::Success || collapsesACurve(sketch, solver)
        || !everyConstraintHolds(constraints, solver)
        || meetsAnAngleByShrinking(sketch, solver).level != Shrunk::No
        || !blockedCurvesStay(sketch, solver, [&](int geoId) { return sketch.getGeometry(geoId); })
        || turnsALine(sketch, solver)
        || leavesTheDrawnSide(sketch, solver, 1e-5, /*sweeps*/ true, /*namedOnly*/ true)
        || !arcsOverThemselves(sketch, solver, arcsInPieces(sketch)).empty()
        || leavesItsCrossing(sketch, solver)
        || turnsATiedPoint(sketch, solver, before)) {
        return std::nullopt;
    }
    restore.references.clear();
    return dof;
}

// FreeCAD-CH (ops#1455, notes/loose-point-slides-1455.md): an edit that takes a corner along its line past
// a point where Split cut that line. Nothing holds that point, but no equation moves it either, and the
// pieces' angle jumps by pi where one has no length: the solver stops there, or shrinks the piece to a
// point, though a figure is there once the point slides. So the points slide with their line: solved from
// the drawing with each held at its drawn share of the line, then from there without that. A line
// with a dimension on one of its pieces may have no room for that share: then the other pieces take less
// of it, down to a sixteenth. Every constraint must hold and the figure be the drawn one: no line turned,
// no point across a line it is tied to, no end at the other crossing of its circle, no curve collapsed. @return the degrees of freedom, with the solver
// at the solution; none when refused, with the reference dimensions as they were.  before as for
// turnsATiedPoint()
static std::optional<int> solveSlidingPoints(const SketchObject& sketch,
                                             Sketch& solver,
                                             const std::vector<LinePieces>& lines,
                                             const std::vector<std::unique_ptr<Part::Geometry>>& before)
{
    const std::vector<Constraint*>& constraints = sketch.Constraints.getValues();
    // put back unless accepted: every solve writes the reference dimensions
    struct Restore
    {
        Sketch& solver;
        std::vector<std::pair<Constraint*, double>> references;
        ~Restore()
        {
            solver.setHeldShares({});
            for (const auto& [constraint, value] : references) {
                constraint->setValue(value);
            }
        }
    } restore {solver, {}};
    std::set<int> dimensioned;  // the pieces with a length of their own
    for (Constraint* c : constraints) {
        if (!c->isDriving) {
            restore.references.emplace_back(c, c->getValue());
        }
        else if (c->isActive
                 && ((c->Type == Sketcher::Distance && c->Second == GeoEnum::GeoUndef)
                     || ((c->Type == Sketcher::Distance || c->Type == DistanceX || c->Type == DistanceY)
                         && c->Second == c->First))) {
            dimensioned.insert(c->First);
        }
    }
    const auto isDimensioned = [&](const std::pair<int, PointPos>& piece) {
        return dimensioned.contains(piece.first);
    };
    const auto isMixed = [&](const LinePieces& line) {
        return std::ranges::any_of(line, isDimensioned) && !std::ranges::all_of(line, isDimensioned);
    };
    const auto sharesWith = [&](double rest) {
        std::vector<Sketch::HeldShare> shares;
        for (const LinePieces& line : lines) {
            const bool mixed = isMixed(line);
            std::vector<double> until;  // the length up to each piece's end
            double length = 0.0;
            for (const auto& piece : line) {
                const double drawn = (sketch.getPoint(piece.first, PointPos::end)
                                      - sketch.getPoint(piece.first, PointPos::start)).Length();
                length += mixed && !isDimensioned(piece) ? rest * drawn : drawn;
                until.push_back(length);
            }
            for (std::size_t i = 0; i + 1 < line.size() && length > 0.0; ++i) {
                shares.push_back({.point = {line[i].first, otherEnd(line[i].second)},
                                  .from = line.front(),
                                  .to = {line.back().first, otherEnd(line.back().second)},
                                  .share = until[i] / length});
            }
        }
        return shares;
    };
    int dof = -1;
    const auto solves = [&](const std::vector<Part::Geometry*>& from,
                            std::vector<Sketch::HeldShare> shares) {
        solver.setHeldShares(std::move(shares));
        dof = solver.setUpSketch(from, constraints, sketch.getExternalGeometryCount());
        return dof >= 0 && !solver.hasMalformedConstraints() && !solver.hasConflicts()
            && solver.solve() == GCS::Success && !collapsesACurve(sketch, solver);
    };
    const bool anyMixed = std::ranges::any_of(lines, isMixed);
    for (const double rest : {1.0, 1.0 / 4, 1.0 / 16}) {
        if (rest < 1.0 && !anyMixed) {
            break;
        }
        if (!solves(sketch.getCompleteGeometry(), sharesWith(rest))) {
            continue;
        }
        const auto placed = geometryOf(solver);
        std::vector<Part::Geometry*> start = sketch.getCompleteGeometry();
        for (std::size_t i = 0; i < placed.size() && i < start.size(); ++i) {
            start[i] = placed[i].get();
        }
        if (solves(start, {}) && everyConstraintHolds(constraints, solver)
            && meetsAnAngleByShrinking(sketch, solver).level == Shrunk::No
            && blockedCurvesStay(sketch, solver, [&](int geoId) { return sketch.getGeometry(geoId); })
            && !turnsALine(sketch, solver)
            && !leavesTheDrawnSide(sketch, solver, 1e-5, /*sweeps*/ true, /*namedOnly*/ true)
            && !leavesItsCrossing(sketch, solver) && !turnsATiedPoint(sketch, solver, before)) {
            restore.references.clear();
            return dof;
        }
    }
    return std::nullopt;
}

// FreeCAD-CH (ops#1590): whether a corner that was closed as drawn, though nothing ties it, is open now.
// \a corners as untiedTwinCorners() tells them
static bool opensACorner(const Sketch& solved,
                         const std::vector<std::pair<CurveEnd, CurveEnd>>& corners)
{
    return std::ranges::any_of(corners, [&](const auto& corner) {
        const auto& [a, b] = corner;
        return !((solved.getPoint(a.first, a.second) - solved.getPoint(b.first, b.second)).Length()
                 <= cornerBar);
    });
}

// FreeCAD-CH (ops#1590): whether a circle shrank to less than a tenth of its size
static bool shrinksACircle(const SketchObject& sketch, const Sketch& solved)
{
    const auto now = geometryOf(solved);
    for (std::size_t i = 0; i < now.size(); ++i) {
        const auto* there = dynamic_cast<const Part::GeomCircle*>(now[i].get());
        const auto* drawn =
            dynamic_cast<const Part::GeomCircle*>(sketch.getGeometry(static_cast<int>(i)));
        if (there && drawn && there->getRadius() < 0.1 * drawn->getRadius()) {
            return true;
        }
    }
    return false;
}

// FreeCAD-CH (ops#1601, notes/following-constraint-1601.md): an edited dimension in a sketch where a
// constraint already follows from the others, as after Trim and Split. The diagnosis reads the new
// value on the old figure and tells "follows" from "contradicts" by one trial solve: where that one does
// not arrive, the whole group is called a conflict, though the figure is there. At the old values, which
// the drawing meets, the same diagnosis tells which constraints follow. So the new value is solved
// without them, and then from there with every constraint. Each must hold, and the figure be the drawn
// one. \a from: the edited dimensions with the values the drawing was solved with. \a solveFirst: the
// solve without the followers where something is free. \a before as for turnsATiedPoint(). @return the degrees of freedom, with
// the solver at the solution; none when refused, with the reference dimensions as they were
static std::optional<int> solveWithoutFollowers(
    const SketchObject& sketch,
    Sketch& solver,
    const std::map<const Constraint*, double>& from,
    const std::function<int(const std::vector<Constraint*>&)>& solveFirst,
    const std::vector<std::unique_ptr<Part::Geometry>>& before)
{
    const std::vector<Constraint*>& constraints = sketch.Constraints.getValues();
    // put back unless accepted: every solve writes the reference dimensions
    struct Restore
    {
        Sketch& solver;
        std::vector<std::pair<Constraint*, double>> references;
        ~Restore()
        {
            solver.setSkippedConstraints({});
            for (const auto& [constraint, value] : references) {
                constraint->setValue(value);
            }
        }
    } restore {solver, {}};
    for (Constraint* c : constraints) {
        if (!c->isDriving) {
            restore.references.emplace_back(c, c->getValue());
        }
    }
    int dof = -1;
    const auto setsUp = [&](const std::vector<Part::Geometry*>& start, const std::set<int>& without) {
        solver.setSkippedConstraints(without);
        dof = solver.setUpSketch(start, constraints, sketch.getExternalGeometryCount());
        return dof >= 0 && !solver.hasMalformedConstraints() && !solver.hasConflicts();
    };

    std::set<int> followers;  // 0-based
    {
        struct NewValues
        {
            std::vector<std::pair<Constraint*, double>> values;
            ~NewValues()
            {
                for (const auto& [constraint, value] : values) {
                    constraint->setValue(value);
                }
            }
        } newValues;
        for (Constraint* c : constraints) {
            if (const auto old = from.find(c); old != from.end()) {
                newValues.values.emplace_back(c, c->getValue());
                c->setValue(old->second);
            }
        }
        // one can be named for two dependencies, so until nothing more is
        constexpr int rounds = 10;
        for (int i = 0;; ++i) {
            if (i == rounds || !setsUp(sketch.getCompleteGeometry(), followers)
                || (followers.empty() && !everyConstraintHolds(constraints, solver))) {
                return std::nullopt;
            }
            if (!solver.hasRedundancies()) {
                break;
            }
            const std::size_t known = followers.size();
            for (const int tag : solver.getRedundant()) {
                if (tag < 1 || tag > static_cast<int>(constraints.size())
                    || from.contains(constraints[tag - 1])) {
                    return std::nullopt;  // the edited dimension only repeats the others: a conflict
                }
                followers.insert(tag - 1);
            }
            if (followers.size() == known) {
                return std::nullopt;
            }
        }
    }
    // (with nothing free the ladder has no choice to make; twice, before and after the plain solve, it
    // was over half the time of an edit that no figure fits)
    if (followers.empty() || !setsUp(sketch.getCompleteGeometry(), followers)
        || (dof == 0 ? solver.solve() : solveFirst(constraints)) != 0) {
        return std::nullopt;
    }
    const auto placed = geometryOf(solver);
    std::vector<Part::Geometry*> start = sketch.getCompleteGeometry();
    for (std::size_t i = 0; i < placed.size() && i < start.size(); ++i) {
        start[i] = placed[i].get();
    }
    if (!setsUp(start, {}) || solver.solve() != GCS::Success
        || !everyConstraintHolds(constraints, solver) || collapsesACurve(sketch, solver)
        || meetsAnAngleByShrinking(sketch, solver).level != Shrunk::No
        || !blockedCurvesStay(sketch, solver, [&](int geoId) { return sketch.getGeometry(geoId); })
        || turnsALine(sketch, solver)
        // a point on a line that gets shorter may end past the line's end: the edit asks for it
        || leavesTheDrawnSide(sketch, solver, 1e-5, /*sweeps*/ true, /*namedOnly*/ true)
        || !arcsOverThemselves(sketch, solver, arcsInPieces(sketch)).empty()
        || leavesItsCrossing(sketch, solver) || turnsATiedPoint(sketch, solver, before)
        || shrinksACircle(sketch, solver) || opensACorner(solver, untiedTwinCorners(sketch))) {
        return std::nullopt;
    }
    restore.references.clear();
    return dof;
}

// FreeCAD-CH (ops#1523, notes/sketcher-turned-edge-1523.md): a line whose ends a changed dimension moves
// past each other. Onshape turns it round and keeps the rest (the height of a rectangle whose corner
// it cuts); an Angle measured from start to end does not allow that, and the solver would stop
// wherever its steps end on the way to zero length. So the line is taken as turned: its Angles get
// the HalfTurn flag, and the sides read against it are exchanged. Only where a changed dimension is
// all that is missed as drawn: after an added constraint or a moved model the drawing says nothing
// about the way there.
// ops#1625 (notes/sketcher-tangent-line-turns-1625.md): a line tied to a circle or an arc by a Tangent at a
// point turns too, and the round stays as it is. The Tangent has the sense of the two stored in its value,
// which is exchanged as the sides are.
bool SketchObject::solveTurningLines(const std::vector<Part::Geometry*>& from, bool sided)
{
    const std::vector<Constraint*>& constraints = Constraints.getValues();
    const auto isLine = [this](int geoId) {
        return geoId != GeoEnum::GeoUndef
            && dynamic_cast<const Part::GeomLineSegment*>(getGeometry(geoId));
    };
    const auto isLineAngle = [&](const Constraint* c) {
        return c->Type == Angle && c->isDriving && c->isActive && c->Third == GeoEnum::GeoUndef
            && isLine(c->First) && (c->Second == GeoEnum::GeoUndef || isLine(c->Second));
    };
    const auto isRound = [this](int geoId) {
        const Part::Geometry* geo = geoId == GeoEnum::GeoUndef ? nullptr : getGeometry(geoId);
        return dynamic_cast<const Part::GeomCircle*>(geo)
            || dynamic_cast<const Part::GeomArcOfCircle*>(geo);
    };
    const auto isBesideARound = [&](const Constraint* c) {
        return c->Type == Tangent && c->isDriving && c->isActive
            && (c->FirstPos != PointPos::none || c->Third != GeoEnum::GeoUndef)
            && ((isLine(c->First) && isRound(c->Second)) || (isRound(c->First) && isLine(c->Second)));
    };
    const bool byAngle = sided || std::ranges::any_of(constraints, isLineAngle);
    const bool byRound = std::ranges::any_of(constraints, isBesideARound);
    if ((!byAngle && !byRound) || !missesOnlyChangedDimensions()) {
        return false;
    }
    // first without the lines beside a round: what turns by an Angle or by its side doesn't depend on a
    // Tangent somewhere in the sketch (ops#1625)
    return (byAngle && solveLinesTurned(from, sided, /*besideRounds*/ false))
        || (byRound && solveLinesTurned(from, sided, /*besideRounds*/ true));
}

bool SketchObject::solveLinesTurned(
    const std::vector<Part::Geometry*>& from, bool sided, bool besideRounds)
{
    const std::vector<Constraint*>& constraints = Constraints.getValues();
    // The solve tries the ladder's rungs in order: the first one that can meet the constraints says
    // whether a line turns. Only if none can, the sketch as a whole does.
    std::optional<Sketch::TurnedLines> turned;
    std::vector<std::function<bool(int geoId, PointPos pos, int index)>> rungs;
    std::map<int, double> allowedErrors;
    if (ladderRungs(constraints, rungs, allowedErrors)) {
        for (const auto& isFree : rungs) {
            turned = solvedSketch.linesTurnedByLeastMotion(isFree, sided, besideRounds);
            if (turned) {
                break;
            }
        }
    }
    if (!turned) {
        turned = solvedSketch.linesTurnedByLeastMotion({}, sided, besideRounds);
    }
    if (!turned || turned->geoIds.empty()) {
        return false;
    }

    // every solve writes the reference dimensions
    std::vector<std::pair<Constraint*, double>> references;
    for (Constraint* c : constraints) {
        if (!c->isDriving) {
            references.emplace_back(c, c->getValue());
        }
    }
    auto setUpAsDrawn = [&]() {
        for (const auto& [constraint, value] : references) {
            constraint->setValue(value);
        }
        solvedSketch.setTurnedLines({});
        solvedSketch.setUpSketch(from, constraints, getExternalGeometryCount());
    };
    // from where the test's path ends, so that the solve does not look for another way there
    auto solvesTurned = [&]() {
        std::vector<Part::Geometry*> start = from;
        for (std::size_t i = 0; i < turned->geometry.size() && i < start.size(); ++i) {
            start[i] = turned->geometry[i].get();
        }
        solvedSketch.setTurnedLines(turned->geoIds);
        const int dof = solvedSketch.setUpSketch(start, constraints, getExternalGeometryCount());
        if (dof < 0 || solvedSketch.hasMalformedConstraints() || solvedSketch.hasConflicts()
            || solvedSketch.hasRedundancies() || solvedSketch.solve() != 0
            || !everyConstraintHolds(constraints, solvedSketch)
            || collapsesACurve(*this, solvedSketch)
            || meetsAnAngleByShrinking(*this, solvedSketch).level != Shrunk::No
            || !blockedCurvesStay(*this, solvedSketch, [this](int geoId) {
                   return getGeometry(geoId);
               })) {
            return false;
        }
        // (ops#1625) a line beside a round has no direction that is known, and with freedom left it may
        // swing: so the figure is the test's own, and no line turns that the test doesn't name
        if (turned->besideARound) {
            std::vector<Part::Geometry*> there;
            for (const auto& geo : turned->geometry) {
                there.push_back(geo.get());
            }
            std::vector<std::unique_ptr<Part::Geometry>> solved;
            std::vector<Part::Geometry*> curves;
            for (Part::Geometry* geo : solvedSketch.extractGeometry()) {
                solved.emplace_back(geo);
                curves.push_back(geo);
            }
            if (!liesTheSame(there, curves, 1e-6)) {
                return false;
            }
            for (int geoId = 0; geoId <= getHighestCurveIndex(); ++geoId) {
                if (!dynamic_cast<const Part::GeomLineSegment*>(getGeometry(geoId))
                    || turned->geoIds.count(geoId)) {
                    continue;
                }
                const Base::Vector3d drawn =
                    getPoint(geoId, PointPos::end) - getPoint(geoId, PointPos::start);
                if (drawn * (solvedSketch.getPoint(geoId, PointPos::end)
                             - solvedSketch.getPoint(geoId, PointPos::start)) < 0.0) {
                    return false;
                }
            }
        }
        // the sides are exchanged for lines that run the other way: one that does not is a figure
        // on the other side of it
        if (sided && !std::ranges::all_of(turned->geoIds, [this](int geoId) {
                const Base::Vector3d drawn =
                    getPoint(geoId, PointPos::end) - getPoint(geoId, PointPos::start);
                return drawn * (solvedSketch.getPoint(geoId, PointPos::end)
                                - solvedSketch.getPoint(geoId, PointPos::start)) < 0.0;
            })) {
            return false;
        }
        lastDoF = dof;
        retrieveSolverDiagnostics();
        return true;
    };
    try {
        if (solvesTurned()) {
            return true;
        }
    }
    catch (...) {
        setUpAsDrawn();
        throw;
    }
    setUpAsDrawn();
    return false;
}

void SketchObject::writeTurnedLines()
{
    // in place: solve() and the solver hold pointers to the constraints
    Constraints.changeOrientations([this](const Constraint& constraint) {
        return solvedSketch.orientationAfterTurn(constraint);
    }, [this](const Constraint& constraint) {
        return solvedSketch.valueAfterTurn(constraint);
    });
    solvedSketch.setTurnedLines({});
}

int SketchObject::solve(bool updateGeoAfterSolving /*=true*/)
{
    // FreeCAD-CH (ops#1551): the solves inside a solve come here too, and ask for no figure
    figureReturned = false;
    if (!updateGeoAfterSolving || figuresPaused || isRestoring() || Constraints.isWithheld()) {
        return solveAsDrawn(updateGeoAfterSolving);
    }
    Base::StateLocker pausing(figuresPaused, true);
    FigureState now;
    if (standing) {
        readDrawing(now);
    }
    if (!executing) {
        forgetFiguresIfEdited(now);  // execute() asked before it rebuilt the used geometry
    }
    if (returnToFigure(std::move(now))) {
        figureReturned = true;
        noteSolvedFigure();
        return 0;
    }
    // FreeCAD-CH (ops#1555, notes/left-out-then-freed-1555.md): a dimension left out as conflicting, then what
    // was in its way taken away: solved as one typed now, from the length drawn. It is no changed value, so a
    // line whose ends it moves past each other was not turned but shrunk to almost nothing. The values given
    // are for this solve: it writes its own or clears them, one that ends otherwise must not leave them.
    // A deletion can't be refused as a value can: where that solve fails, the plain one decides, as before
    struct DrawnStart
    {
        SketchObject& sketch;
        bool given {false};
        ~DrawnStart()
        {
            if (given) {
                sketch.lastSolvedDatums.clear();
            }
        }
    } drawnStart {*this};
    std::vector<std::unique_ptr<Part::Geometry>> externals;  // lent to one solve: kept for the plain one
    if (const auto freed = pendingNewcomer < 0 ? freedDimension() : std::nullopt) {
        for (const auto& geo : externalsBeforeRebuild) {
            externals.emplace_back(geo->clone());
        }
        lastSolvedDatums = datumsOf(Constraints.getValues());
        lastSolvedDatums[freed->first].second = freed->second;
        drawnStart.given = true;
    }
    int err = solveAsDrawn(true);
    if (err != 0 && drawnStart.given) {
        lastSolvedDatums.clear();
        externalsBeforeRebuild = std::move(externals);
        err = solveAsDrawn(true);
        // tried once, not at every recompute. None asked for yet says that nothing was solved since opening
        if (err != 0 && walkStart.asked.empty()) {
            noteSavedDatums();
        }
        else if (err != 0) {
            walkStart.asked = datumsOf(Constraints.getValues());
        }
    }
    drawnStart.given = false;
    noteSolvedFigure();
    return err;
}

int SketchObject::solveAsDrawn(bool updateGeoAfterSolving)
{
    Part::KernelBudget::PhaseTimer phase(Part::KernelBudget::Phase::Solve);
    // lent by execute() for this solve alone (ops#1455, turnsATiedPoint)
    auto externalsBefore = std::exchange(externalsBeforeRebuild, {});
    // no need to check input data validity as this is an sketchobject managed operation.
    Base::StateLocker lock(managedoperation, true);

    // FreeCAD-CH (ops#1455): the constraint the user has just added; for this solve only
    const int newcomer = std::exchange(pendingNewcomer, -1);

    // Reset the initial movement in case of a dragging operation was ongoing on the solver.
    solvedSketch.resetInitMove();
    solverSetUpIsCurrent = false;  // FreeCAD-CH (ops#1303)
    // FreeCAD-CH (ops#1557): whether the solve before left constraints out because nothing was changed
    const bool leftOutBefore = std::exchange(lastSolveHeld, false) && lastSolvedAroundConflict;
    lastSolvedAroundConflict = false;
    lastNotApplied.clear();
    lastSolveAccepted = false;
    solvedSketch.setSkippedConstraints({});
    solvedSketch.setTurnedLines({});              // ops#1523: a trial never outlives its solve
    solvedSketch.setDirectedLengths({});          // ops#1590: nor does this
    solvedSketch.setRedundancyByEquation(false);  // FreeCAD-CH (ops#1455, B2)
    // ops#1471: how a Tangent at a third held point is given (below, pointFails)
    const Sketch::HeldTangents heldTangents =
        std::exchange(pendingHeldTangents, Sketch::HeldTangents::UnlessMet);
    const auto pastHalfTurn = std::exchange(pendingPastHalfTurn, std::nullopt);
    const bool sweepsMayPass = std::exchange(pendingSweepsMayPass, false);
    solvedSketch.setTangentsAtHeldPoints(heldTangents);

    // if updateGeoAfterSolving=false, the solver information is updated, but the Sketch is nothing
    // updated. It is useful to avoid triggering an OnChange when the goeometry did not change but
    // the solver needs to be updated.

    // We should have an updated Sketcher (sketchobject) geometry or this solve() should not have
    // happened therefore we update our sketch solver geometry with the SketchObject one.
    //
    // set up a sketch (including dofs counting and diagnosing of conflicts)
    lastDoF = solvedSketch.setUpSketch(
        getCompleteGeometry(), Constraints.getValues(), getExternalGeometryCount());

    // At this point we have the solver information about conflicting/redundant/over-constrained,
    // but the sketch is NOT solved. Some examples: Redundant: a vertical line, a horizontal line
    // and an angle constraint of 90 degrees between the two lines Conflicting: a 80 degrees angle
    // between a vertical line and another line, then adding a horizontal constraint to that other
    // line OverConstrained: a conflicting constraint when all other DoF are already constrained (it
    // has more constraints than parameters and the extra constraints are not redundant)

    solverNeedsUpdate = false;

    retrieveSolverDiagnostics();

    // FreeCAD-CH (ops#1557, notes/sketcher-held-as-saved-1557.md): the drawing came like this, from the
    // file or by an undo, it misses some of its constraints, and nothing it depends on was changed. It
    // is solved as fork-2.4.1 did, which left them out: none of the ways found since to meet them all,
    // which would move the figure though nobody edited it. Asked here, while the solver holds the
    // drawing, and only in the first pass of a solve. A way added later has to ask `held` too.
    const bool held = inputsAreSettled() && heldTangents == Sketch::HeldTangents::UnlessMet
        && !sweepsMayPass && !everyConstraintHolds(Constraints.getValues(), solvedSketch);
    if (held) {
        lastSolveHeld = true;
        // no dimension was changed: nothing to ramp, and no line to keep or to turn (ops#658, ops#1523)
        lastSolvedDatums.clear();
        walkStart = {};
        noteSavedDatums();
        if (solvedSketch.hasTangentAtHeldPoint()) {
            solvedSketch.setTangentsAtHeldPoints(Sketch::HeldTangents::Never);
            lastDoF = solvedSketch.setUpSketch(
                getCompleteGeometry(), Constraints.getValues(), getExternalGeometryCount());
            retrieveSolverDiagnostics();
        }
    }
    else if (leftOutBefore && !settledInputs) {
        Base::Console().log(this->getFullLabel(),
                            "Changed: the constraints left out so far are solved with the rest\n");
    }

    // ops#1471: a solve writes the reference dimensions' values, so an attempt given up restores them
    const bool tangentAtHeldPoint = solvedSketch.hasTangentAtHeldPoint();
    const bool heldTangentMetAsDrawn = solvedSketch.hasHeldTangentMetAsDrawn();
    std::vector<std::pair<Constraint*, double>> referencesBefore;
    if (tangentAtHeldPoint || heldTangentMetAsDrawn) {
        for (Constraint* c : Constraints.getValues()) {
            if (!c->isDriving) {
                referencesBefore.emplace_back(c, c->getValue());
            }
        }
    }

    lastSolveTime = 0.0;

    // Failure is default for notifying the user unless otherwise proven
    lastSolverStatus = GCS::Failed;

    int err = 0;
    bool byContinuation = false;  // the main solve was reached only by ramping a datum (ops#658)
    bool byEquation = false;      // accepted by the B2 retry, with its own diagnosis (ops#1455)

    // FreeCAD-CH (ops#1455): the reference dimensions as they are, for a solve that is refused in the
    // end: every solve writes them, also one whose geometry is not kept
    std::vector<std::pair<Constraint*, double>> references;
    for (Constraint* c : Constraints.getValues()) {
        if (!c->isDriving) {
            references.emplace_back(c, c->getValue());
        }
    }

    // redundancy is a lower priority problem than conflict/over-constraint/solver error
    // we set it here because we are indeed going to solve, as we can. However, we still want to
    // provide the right error code.
    if (lastHasRedundancies) {// redundant constraints
        err = -2;
    }

    // FreeCAD-CH (ops#1554): whether the drawing meets every constraint at the values \a from. A file saved
    // with a value left out has values that its figure doesn't meet. Asked of a sketch of its own, with
    // copies of the constraints: solvedSketch may hold a solution that is still to be written
    // FreeCAD-CH (ops#1616): with the external geometry it was drawn with, which may have moved in this recompute
    const auto isDrawnWith = [&](const std::map<const Constraint*, double>& from) {
        std::vector<std::unique_ptr<Constraint>> copies;
        std::vector<Constraint*> constraints;
        for (const Constraint* c : Constraints.getValues()) {
            copies.emplace_back(c->clone());
            constraints.push_back(copies.back().get());
            if (const auto found = from.find(c); found != from.end()) {
                copies.back()->setValue(found->second);
            }
        }
        std::vector<Part::Geometry*> geometry = getCompleteGeometry();  // the external one last, in reverse
        const auto externals = static_cast<std::size_t>(getExternalGeometryCount());
        for (std::size_t i = 0; i < std::min(externalsBefore.size(), externals); ++i) {
            Part::Geometry*& now = geometry[geometry.size() - 1 - i];
            Part::Geometry* before = externalsBefore[i].get();
            if (before->getTypeId() == now->getTypeId()
                && GeometryFacade::getId(before) == GeometryFacade::getId(now)) {
                now = before;
            }
        }
        Sketch probe;
        return probe.setUpSketch(geometry, constraints, getExternalGeometryCount()) >= 0
            && everyConstraintHolds(constraints, probe);
    };
    // the driving dimensions whose value is not the one of theirs in datums, and that one
    const auto changedFrom = [&](const auto& datums, bool readFromFile = false) {
        std::map<const Constraint*, double> from;
        const std::vector<Constraint*>& constraints = Constraints.getValues();
        const std::size_t count = std::min(constraints.size(), datums.size());
        for (std::size_t i = 0; i < count; ++i) {
            const Constraint* c = constraints[i];
            const auto& [identity, solvedWith] = datums[i];
            if (c->isDriving && c->isActive && c->isDimensional() && identity == datumIdentity(*c)
                && std::isfinite(solvedWith)
                && (readFromFile ? isAnotherValue(solvedWith, c->getValue())
                                 : solvedWith != c->getValue())) {
                from.emplace(c, solvedWith);
            }
        }
        return from;
    };
    // the same against the values the drawn geometry was solved with.
    // FreeCAD-CH (ops#1554): before the first solve after opening, the file's values, if the drawing meets
    // them: the first edit is solved as the same one in the session that saved the file
    std::optional<bool> drawnAsSaved;  // asked once in a solve
    const auto changedValues = [&]() {
        if (!lastSolvedDatums.empty()) {
            return changedFrom(lastSolvedDatums);
        }
        std::map<const Constraint*, double> from;
        if (!walkStart.asked.empty()) {
            return from;  // a solve since left a constraint out: none known, as in the session (ops#1602)
        }
        from = changedFrom(savedDatums, true);
        if (!from.empty()) {
            if (!drawnAsSaved) {
                drawnAsSaved = isDrawnWith(from);
            }
            if (!*drawnAsSaved) {
                from.clear();
            }
        }
        return from;
    };
    // FreeCAD-CH (ops#1617): whether a dimension was edited, for the checks that look at the figure an edit
    // gave: see lastAskedDatums(). A recompute that only follows other geometry is no edit. A way that starts
    // from an old value asks changedValues(), since the drawing must meet that one
    const auto isEdited = [&]() {
        return std::ranges::any_of(changedFrom(lastAskedDatums()), [](const auto& change) {
            return isAnotherValue(change.second, change.first->getValue());
        });
    };
    if (lastDoF < 0) {// over-constrained sketch
        err = -4;
    }
    else if (lastHasConflict) {// conflicting constraints
        // The situation is exactly the same as in the over-constrained situation.
        err = -3;
    }
    else if (lastHasMalformedConstraints) {
        err = -5;
    }
    else {
        // the solve sequence, run again by the B2 retry below
        std::optional<int> trimDoF;  // solved by solveTrimPointsLast, whose setup the solver holds
        auto runSolve = [&]() {
            byContinuation = false;
            trimDoF.reset();
            // FreeCAD-CH (ops#656 D4 row 1): a changed dimension moves its own entity first
            lastSolverStatus = solveLadderOrPlain(Constraints.getValues(), newcomer);
            if (lastSolverStatus != 0) {
                // FreeCAD-CH (ops#658): a changed datum the solver can't reach at once (an arc Angle
                // 270 -> 72 degrees at r 4 m) is ramped from the value the drawn geometry was solved
                // with. Only after the solve failed: every sketch that solves today solves the same.
                const std::map<const Constraint*, double> from = changedValues();
                if (!from.empty()) {
                    lastSolverStatus = solvedSketch.solveByContinuation(from);
                    byContinuation = lastSolverStatus == 0;
                }
            }
            if (lastSolverStatus != 0 && !held) {
                trimDoF = solveTrimPointsLast(*this, solvedSketch);
                if (trimDoF) {
                    lastSolverStatus = 0;
                    byContinuation = true;  // as the ramp: a plain solve does not repeat it
                }
            }
        };
        if (updateGeoAfterSolving && err == 0 && lastDoF > 0 && newcomer < 0
            && solveTurningLines(getCompleteGeometry())) {
            lastSolverStatus = 0;
            byContinuation = true;  // as the ramp: a plain solve does not repeat it
        }
        else {
            runSolve();
            if (trimDoF) {
                lastDoF = *trimDoF;
                retrieveSolverDiagnostics();
            }
        }
        const int firstStatus = lastSolverStatus;
        if (firstStatus != 0 && err != -2) {// solving
            err = -1;
        }
        else if (err == -2) {
            // FreeCAD-CH (ops#656): a constraint that repeats what the others impose, and agrees
            // with them, is accepted as Onshape accepts it: the solve is a success (the geometry
            // is written, a dimension can be set, the recompute goes on), and the diagnosis still
            // names the repeated constraints. The solver leaves them out of the solve, so each
            // must hold at the solution; one that does not is a contradiction and stays an error.
            // The bar is 1e-7 (mm or rad), well under the solver's own 1e-5: an angle 1e-6 rad
            // off is 4 um at 4 m and is refused, as a conflict would be (skeptic, 11-10).
            const bool allHold = firstStatus == 0
                && std::all_of(lastRedundant.begin(), lastRedundant.end(), [&](int tag) {
                    const double residual = solvedSketch.calculateConstraintError(tag);
                    return std::abs(residual) < 1e-7;  // false for NaN
                });
            if (allHold) {
                err = 0;
            }
            else if (held && firstStatus != 0) {
                err = -1;  // ops#1557
            }
            else {
                // FreeCAD-CH (ops#1455, B2): the diagnosis called a two-equation tag fully
                // redundant because its trial met the solver's 1e-5, though only one of its
                // equations repeats the others; the real solve then leaves the other free and
                // misses 1e-7. Diagnose once more leaving at most one equation out per dependent
                // group, and solve again. Accepted only if every driving constraint holds to
                // 1e-7 (one equation of a repeat stays in the solve, where least squares could
                // absorb a disagreement); otherwise today's path, which sets the sketch up anew.
                // A first solve that failed comes here too: a left-out equation off by more than
                // the solver's 1e-5 at the solution fails every algorithm (System::solve).
                // The flag lives only for this block, thrown out of or not: moveGeometries and the
                // auto-constraint trials set up without a reset.
                struct FlagOff
                {
                    Sketch& sketch;
                    ~FlagOff()
                    {
                        sketch.setRedundancyByEquation(false);
                    }
                } flagOff {solvedSketch};
                solvedSketch.setRedundancyByEquation(true);
                const int retryDoF = solvedSketch.setUpSketch(
                    getCompleteGeometry(), Constraints.getValues(), getExternalGeometryCount());
                const auto diagnosed = [&]() {
                    return !solvedSketch.hasMalformedConstraints() && !solvedSketch.hasConflicts();
                };
                bool accepted = false;
                if (diagnosed() && retryDoF >= 0) {
                    runSolve();
                    accepted = lastSolverStatus == 0 && everyConstraintHolds(Constraints.getValues(), solvedSketch)
                        && !collapsesACurve(*this, solvedSketch);
                }
                if (accepted) {
                    const ShrinkFind shrunk = meetsAnAngleByShrinking(*this, solvedSketch);
                    if (shrunk.level != Shrunk::No) {
                        // as below for a solve that passes the first bar (ops#656 D4 row 4): an
                        // angle met by shrinking lines is left out and must hold at the solution.
                        // Done here, since below the diagnosis is by tag and the bar is not asked.
                        accepted = false;
                        if (shrunk.level == Shrunk::UnderTheBar) {
                            solvedSketch.setSkippedConstraints({shrunk.index});
                            solvedSketch.setUpSketch(getCompleteGeometry(),
                                                     Constraints.getValues(),
                                                     getExternalGeometryCount());
                            accepted = diagnosed() && solvedSketch.solve() == 0
                                && everyConstraintHolds(Constraints.getValues(), solvedSketch) && !collapsesACurve(*this, solvedSketch)
                                && holdsAsAnAngle(*this, solvedSketch, shrunk.index)
                                && meetsAnAngleByShrinking(*this, solvedSketch).level == Shrunk::No;
                        }
                    }
                }
                if (accepted && firstStatus != 0 && leavesTheDrawnSide(*this, solvedSketch)) {
                    // the first solve failed, so the user was warned before: not traded for a
                    // figure that flipped without a word
                    accepted = false;
                }
                if (accepted) {
                    byEquation = true;
                    lastDoF = trimDoF.value_or(retryDoF);
                    retrieveSolverDiagnostics();
                    err = 0;
                }
                else {
                    // solved around below, as the first solve left it
                    lastSolverStatus = firstStatus;
                    err = firstStatus == 0 ? -2 : -1;
                }
            }
        }
    }

    // FreeCAD-CH (ops#1471): the angle at a held point is sharper than the edge form: a circle of
    // radius 20 that crosses a line by 1e-9 meets the edge form's bar and is 1e-5 rad off at the point.
    // So a sketch that does not solve cleanly with it is solved from the start in the edge form,
    // exactly as it was before that rule. The other way round, one that was left in the edge form
    // because it was met as drawn is tried at the point when it does not solve.
    // An arc that passes a half turn may have flipped or only grown, and the constraints do not tell.
    // The edge form decides: what it solves stands. When it fails too (it is degenerate once an earlier
    // solve at the point has levelled the arc), the solution at the point is taken after all: the
    // constraints hold, no curve collapsed, and no point changed its side of a line.
    // At most four attempts, and a fifth if the last does not repeat the solution put aside: Always
    // gives no Tangent met as drawn, Never neither of the two, and sweepsMayPass stays set once it is.
    const bool pointFailsButForSweeps = tangentAtHeldPoint
        && (err != 0 || !everyConstraintHolds(Constraints.getValues(), solvedSketch)
            || collapsesACurve(*this, solvedSketch)
            || leavesTheDrawnSide(*this, solvedSketch, 1e-5, false));
    const bool onlyPastHalfTurn = tangentAtHeldPoint && !pointFailsButForSweeps && !sweepsMayPass
        && leavesTheDrawnSide(*this, solvedSketch);
    const bool pointFails = pointFailsButForSweeps || onlyPastHalfTurn;
    if (pointFails || (heldTangentMetAsDrawn && err != 0 && !held)) {
        for (const auto& [constraint, value] : referencesBefore) {
            constraint->setValue(value);
        }
        externalsBeforeRebuild = std::move(externalsBefore);
        pendingNewcomer = newcomer;
        pendingHeldTangents = pointFails ? Sketch::HeldTangents::Never
                                         : Sketch::HeldTangents::Always;
        if (onlyPastHalfTurn) {
            pendingPastHalfTurn = heldTangents;
        }
        pendingSweepsMayPass = sweepsMayPass;
        return solve(updateGeoAfterSolving);
    }

    // FreeCAD-CH (ops#1455): before a conflict is solved around, everything together. The diagnosis leaves one equation out of each
    // group that is dependent as drawn, and calls it a conflict when that one does not hold once the
    // rest is solved. A line that ends where an arc is widest is such a group: the arc moved along the
    // line, the rest is met by the radius and not by the line's end, and the miss is second order,
    // though the whole has a solution. Accepted only if every driving constraint holds to 1e-7 and
    // the figure is the drawn one (no curve collapsed, no angle met by shrinking, no side changed)
    bool together = false;  // solved so: a plain solve from there repeats it, not from the drawing
    // \a from: the drawing, or next to it (solvesBeside, below)
    auto trySolveTogether = [&](const std::vector<Part::Geometry*>& from) {
        struct FlagOff
        {
            Sketch& sketch;
            ~FlagOff()
            {
                sketch.setDependentTogether(false);
            }
        } flagOff {solvedSketch};
        solvedSketch.setDependentTogether(true);
        solvedSketch.setSkippedConstraints({});
        const int dof = solvedSketch.setUpSketch(
            from, Constraints.getValues(), getExternalGeometryCount());
        if (dof < 0 || solvedSketch.hasMalformedConstraints() || solvedSketch.hasConflicts()) {
            return false;
        }
        const std::vector<Constraint*>& constraints = Constraints.getValues();
        // a solve writes what the reference dimensions read; put back unless it is accepted
        struct References
        {
            std::vector<std::pair<Constraint*, double>> values;
            ~References()
            {
                for (const auto& [constraint, value] : values) {
                    constraint->setValue(value);
                }
            }
        } references;
        for (Constraint* c : constraints) {
            if (!c->isDriving) {
                references.values.emplace_back(c, c->getValue());
            }
        }
        // Then once more from the solution, diagnosed there as any sketch: as drawn, the end of the
        // line is free to first order, and the equations left in would stop a drag
        int dofThere = -1;
        auto holdsAsDrawn = [&]() {
            if (solveLadderOrPlain(constraints, newcomer) != 0) {
                return false;
            }
            std::vector<std::unique_ptr<Part::Geometry>> placed;
            for (Part::Geometry* geo : solvedSketch.extractGeometry()) {
                placed.emplace_back(geo);
            }
            std::vector<Part::Geometry*> start = getCompleteGeometry();
            for (std::size_t i = 0; i < placed.size() && i < start.size(); ++i) {
                start[i] = placed[i].get();
            }
            solvedSketch.setDependentTogether(false);
            dofThere = solvedSketch.setUpSketch(start, constraints, getExternalGeometryCount());
            if (dofThere < 0 || solvedSketch.hasMalformedConstraints() || solvedSketch.hasConflicts()
                || solvedSketch.solve() != 0 || !everyConstraintHolds(constraints, solvedSketch)
                || collapsesACurve(*this, solvedSketch)
                || meetsAnAngleByShrinking(*this, solvedSketch).level != Shrunk::No
                || leavesTheDrawnSide(*this, solvedSketch, 1e-3)) {
                // (a touching end is known along the line only to sqrt(2 r * miss): 4e-5 for the
                // solver's own 1e-10 at 10 mm; one farther off may be refused, never flipped)
                return false;
            }
            if (!blockedCurvesStay(*this, solvedSketch, [this](int geoId) {
                    return getGeometry(geoId);
                })) {
                return false;
            }
            // Nor may a line turn by a right angle or more: the sides above are asked of the
            // sketch's own curves only. A reference that moved past a line's other end turns it
            // round, and a line tied to an edge that turned 90 degrees could go either way (T27)
            return !turnsALine(*this, solvedSketch);
        };
        if (!holdsAsDrawn()) {
            return false;
        }
        // Nor may a figure at a distance from a reference that moved past it lie the other way round:
        // the user keeps the warning. Circles on an edge that turned 90 degrees could go either way,
        // as a line
        if (turnsATiedPoint(*this, solvedSketch, externalsBefore)) {
            return false;
        }
        references.values.clear();
        lastSolverStatus = 0;
        lastDoF = dofThere;
        retrieveSolverDiagnostics();
        byEquation = true;  // as the B2 retry: accepted with its own diagnosis
        together = true;
        byContinuation = false;
        return true;
    };
    auto solveTogether = [&]() {
        if (held) {
            return false;
        }
        try {
            return trySolveTogether(getCompleteGeometry());
        }
        catch (...) {
            solverNeedsUpdate = true;  // left as the trial had it
            throw;
        }
    };

    // FreeCAD-CH (ops#640, sketch conflicts): as Onshape does, a conflict does not stop the
    // sketch: its constraints are left out and the rest is solved (Onshape SK7b, SK8b). The same
    // for a repeated constraint that contradicts the others (a redundant one that does not hold).
    // The diagnosis above is kept: it names the constraints the marks show.
    const bool plainFirst = err == 0 && !byContinuation && !byEquation;
    if (held) {
        // ops#1557: nor the ways that go on from a plain solution, which ask this below
        byContinuation = true;
    }
    enum class Found
    {
        AsIs,        // by a plain solve
        ByEquation,  // by the B2 retry
        OtherWay     // a plain solve from the drawing does not repeat it
    };
    Found way = err != 0 || byContinuation ? Found::OtherWay
        : byEquation                       ? Found::ByEquation
                                           : Found::AsIs;
    // ops#1471: the solution at the held point that was put aside, before anything is left out
    bool backToThePoint = false;
    auto solvesAtThePoint = [&]() {
        backToThePoint = pastHalfTurn.has_value();
        return backToThePoint;
    };
    // FreeCAD-CH (ops#1523): with nothing free, turning is the only way to meet a dimension that takes
    // a line's ends past each other. Asked only once the solve has failed or shrunk a curve, so that
    // it costs and changes nothing where a sketch solves. Leaves the solver set up as drawn if not.
    auto turnsWithNothingFree = [&]() {
        if (held || !updateGeoAfterSolving || lastDoF != 0 || newcomer >= 0) {
            return false;
        }
        solvedSketch.setSkippedConstraints({});
        const int dof = solvedSketch.setUpSketch(
            getCompleteGeometry(), Constraints.getValues(), getExternalGeometryCount());
        if (dof != 0 || solvedSketch.hasMalformedConstraints() || solvedSketch.hasConflicts()
            || !solveTurningLines(getCompleteGeometry())) {
            return false;
        }
        lastSolverStatus = 0;
        way = Found::OtherWay;  // a plain solve does not repeat it
        return true;
    };
    auto mayTurnBySide = [&]() {
        return updateGeoAfterSolving && newcomer < 0
            && std::ranges::any_of(Constraints.getValues(), [](const Constraint* c) {
                   return c->isDriving && c->isActive && (c->Type == Distance || c->Type == Tangent);
               });
    };
    // FreeCAD-CH (ops#1455, notes/sketcher-ends-pass-1455.md): the same for a line that has no Angle
    // but a distance measured from it, whose side turns with it, and with freedom left too. Asked only
    // where the sketch did not converge, just before constraints are left out: nothing that solves
    // comes here. Never worse than without it: a trial that throws is one that is refused.
    auto turnsASidedLine = [&]() {
        const std::vector<Constraint*>& constraints = Constraints.getValues();
        if (!mayTurnBySide()) {
            return false;
        }
        try {
            solvedSketch.setSkippedConstraints({});
            const int dof = solvedSketch.setUpSketch(
                getCompleteGeometry(), constraints, getExternalGeometryCount());
            if (dof < 0 || solvedSketch.hasMalformedConstraints() || solvedSketch.hasConflicts()
                || !solveTurningLines(getCompleteGeometry(), /*sided*/ true)) {
                return false;
            }
        }
        catch (const Base::Exception&) {
            solvedSketch.setTurnedLines({});
            return false;
        }
        catch (const Standard_Failure&) {
            solvedSketch.setTurnedLines({});
            return false;
        }
        catch (const std::exception&) {
            solvedSketch.setTurnedLines({});
            return false;
        }
        lastSolverStatus = 0;
        way = Found::OtherWay;  // a plain solve does not repeat it
        return true;
    };
    // FreeCAD-CH (ops#1557 case 1): from an end that lies on its touching point the solver can see a
    // conflict that is not there, since the equations repeat to first order. So before anything is
    // left out, once more from the drawing with these ends a little beside it, to one side and to the
    // other: all together, or with a line turned round (ops#1523). Last, and only where the sketch
    // did not solve, with a line turned by its side: such a conflict hides that turnsASidedLine()
    // is to be asked
    auto solvesBeside = [&]() {
        if (held) {
            return false;
        }
        const std::vector<Part::Geometry*> drawn = getCompleteGeometry();
        const auto groups =
            endsOnTheirPlace(drawn, getExternalGeometryCount(), Constraints.getValues());
        if (groups.empty()) {
            return false;
        }
        const auto turnsFrom = [&](const std::vector<Part::Geometry*>& from, bool sided) {
            if (!updateGeoAfterSolving || newcomer >= 0) {
                return false;
            }
            solvedSketch.setSkippedConstraints({});
            const int dof = solvedSketch.setUpSketch(
                from, Constraints.getValues(), getExternalGeometryCount());
            // by an Angle only with nothing free, as turnsWithNothingFree() asks
            if (dof < 0 || (dof > 0 && !sided) || solvedSketch.hasMalformedConstraints()
                || solvedSketch.hasConflicts() || !solveTurningLines(from, sided)) {
                return false;
            }
            lastSolverStatus = 0;
            together = true;  // the ends are beside their place: to be put on it, as after the other
            return true;
        };
        try {
            // a tenth of how far from its place an end misses the curves by the solver's bar
            constexpr double usual = 0.05;
            // A turn is refused where anything but the edited dimension is missed by 1e-5. Beside a
            // large radius the usual step is longer than that, and a length that ends there misses by
            // all of it. So for a turn a shorter one too: two ends moved apart stay under the bar
            double widest = 0.0;
            for (const TouchingEnds& group : groups) {
                widest = std::max(widest, group.reach);
            }
            const double shorter = 4.5e-6 / widest;
            for (const double step : {usual, shorter}) {
                if (step > usual || (step < usual && err == 0)) {
                    break;
                }
                for (const bool sided : {false, true}) {
                    if (sided && (err == 0 || !mayTurnBySide())) {
                        break;
                    }
                    for (const double shift : {step, -step}) {
                        const auto beside = besideTheirPlace(drawn, groups, shift);
                        const std::vector<Part::Geometry*> from = pointersTo(beside);
                        if ((!sided && step == usual && trySolveTogether(from))
                            || turnsFrom(from, sided)) {
                            way = Found::OtherWay;  // a plain solve from the drawing does not repeat it
                            return true;
                        }
                    }
                }
            }
        }
        catch (const Base::Exception&) {  // refused, as if it had not been tried
            solvedSketch.setTurnedLines({});
            solverNeedsUpdate = true;
        }
        catch (const Standard_Failure&) {
            solvedSketch.setTurnedLines({});
            solverNeedsUpdate = true;
        }
        catch (const std::exception&) {
            solvedSketch.setTurnedLines({});
            solverNeedsUpdate = true;
        }
        return false;
    };
    // FreeCAD-CH (ops#1455): last before constraints are left out, the points where Split cut a line slide
    // along it. Nothing that solves comes here. \a shrunk: a curve shrank to a point where the changed
    // dimension's own entity was moved first; then the whole sketch can still solve at once from the
    // drawing, and solveAroundConflict() finds that and leaves nothing out
    auto slidesPoints = [&](bool shrunk = false) {
        if (held || !updateGeoAfterSolving || newcomer >= 0) {
            return false;
        }
        try {
            const auto lines = linesInPieces(*this);
            if (lines.empty()) {
                return false;
            }
            solvedSketch.setSkippedConstraints({});
            const int drawnDoF = solvedSketch.setUpSketch(
                getCompleteGeometry(), Constraints.getValues(), getExternalGeometryCount());
            if (drawnDoF < 0 || solvedSketch.hasMalformedConstraints() || solvedSketch.hasConflicts()
                || !missesOnlyChangedDimensions()) {
                return false;
            }
            if (shrunk && solvedSketch.solve() == 0 && !collapsesACurve(*this, solvedSketch)
                && meetsAnAngleByShrinking(*this, solvedSketch).level != Shrunk::OverTheBar
                && std::ranges::all_of(solvedSketch.getRedundant(), [this](int tag) {
                       return std::abs(solvedSketch.calculateConstraintError(tag)) < 1e-7;
                   })) {
                return false;
            }
            const auto dof = solveSlidingPoints(*this, solvedSketch, lines, externalsBefore);
            if (!dof) {
                return false;
            }
            lastDoF = *dof;
        }
        catch (const Base::Exception&) {  // refused, as if it had not been tried
            solverNeedsUpdate = true;
            return false;
        }
        catch (const Standard_Failure&) {
            solverNeedsUpdate = true;
            return false;
        }
        catch (const std::exception&) {
            solverNeedsUpdate = true;
            return false;
        }
        retrieveSolverDiagnostics();
        lastSolverStatus = 0;
        way = Found::OtherWay;  // a plain solve does not repeat it
        return true;
    };
    // FreeCAD-CH (ops#1601): last before constraints are left out for a conflict, the edited dimension solved
    // without the constraints that already followed from the others. Nothing that solves comes here
    auto solvesWithoutFollowers = [&]() {
        if (held || !updateGeoAfterSolving || newcomer >= 0) {
            return false;
        }
        std::map<const Constraint*, double> from = changedValues();
        std::erase_if(from, [](const auto& change) {
            return !isAnotherValue(change.second, change.first->getValue());
        });
        if (from.empty()) {
            return false;
        }
        try {
            const auto dof = solveWithoutFollowers(
                *this,
                solvedSketch,
                from,
                [&](const std::vector<Constraint*>& constraints) {
                    return solveLadderOrPlain(constraints, newcomer);
                },
                externalsBefore);
            if (!dof) {
                return false;
            }
            lastDoF = *dof;
        }
        catch (const Base::Exception&) {  // refused, as if it had not been tried
            solverNeedsUpdate = true;
            return false;
        }
        catch (const Standard_Failure&) {
            solverNeedsUpdate = true;
            return false;
        }
        catch (const std::exception&) {
            solverNeedsUpdate = true;
            return false;
        }
        retrieveSolverDiagnostics();
        lastSolverStatus = 0;
        way = Found::OtherWay;  // a plain solve from the drawing does not repeat it
        together = true;        // but one from there does
        return true;
    };
    // FreeCAD-CH (ops#1590, notes/side-turns-round-1590.md): a side held level or upright with a fixed length
    // can't turn round by moving steadily, since its length would pass zero: where an edited dimension
    // turned one, the solver jumped, or no figure as drawn exists. Solved again with such lengths taken in
    // the direction they are drawn, then with the sketch's own constraints from there. Taken only if no
    // line turned that the first solution left as drawn; otherwise that one stands
    auto keepsDrawnSides = [&]() {
        // of a plain solve only, which can be put back; a line turned on purpose (ops#1523) isn't one
        if (!plainFirst || way != Found::AsIs || held || lastSolvedAroundConflict
            || !solvedSketch.getSkippedConstraints().empty()) {
            return false;
        }
        const std::vector<Constraint*>& constraints = Constraints.getValues();
        std::set<int> sides;
        std::set<int> firstReversed;
        try {
            sides = levelSidesWithALength(*this);
            if (sides.empty()) {
                return false;
            }
            firstReversed = reversedLines(*this, solvedSketch);
        }
        catch (const Base::Exception&) {
            return false;
        }
        const auto turnsASide = [&](const std::set<int>& reversed) {
            return std::ranges::any_of(sides, [&](int geoId) { return reversed.contains(geoId); });
        };
        if (!turnsASide(firstReversed)) {
            return false;
        }
        if (!isEdited()) {
            return false;
        }
        // nor one that the steps skipped below, or the first solution, would have kept right
        const bool firstCrossed = leavesItsCrossing(*this, solvedSketch);
        const bool firstTurned = turnsATiedPoint(*this, solvedSketch, externalsBefore);
        const auto corners = untiedTwinCorners(*this);
        int dof = 0;
        const auto solvesFrom = [&](const std::vector<Part::Geometry*>& start, bool ladder) {
            dof = solvedSketch.setUpSketch(start, constraints, getExternalGeometryCount());
            return dof >= 0 && !solvedSketch.hasMalformedConstraints() && !solvedSketch.hasConflicts()
                && (ladder ? solveLadderOrPlain(constraints, newcomer) : solvedSketch.solve()) == 0;
        };
        const auto keeps = [&]() {
            solvedSketch.setDirectedLengths(sides);
            const bool solved = solvesFrom(getCompleteGeometry(), /*ladder*/ true);
            solvedSketch.setDirectedLengths({});
            if (!solved) {
                return false;
            }
            std::vector<std::unique_ptr<Part::Geometry>> there;
            std::vector<Part::Geometry*> start;
            for (Part::Geometry* geo : solvedSketch.extractGeometry(true, true)) {
                there.emplace_back(geo);
                start.push_back(geo);
            }
            if (!solvesFrom(start, /*ladder*/ false)
                || !everyConstraintHolds(constraints, solvedSketch)
                || collapsesACurve(*this, solvedSketch)
                || meetsAnAngleByShrinking(*this, solvedSketch).level != Shrunk::No
                || leavesTheDrawnSide(*this, solvedSketch, 1e-3, true, /*namedOnly*/ true)
                || (!firstCrossed && leavesItsCrossing(*this, solvedSketch))
                || (!firstTurned && turnsATiedPoint(*this, solvedSketch, externalsBefore))
                || opensACorner(solvedSketch, corners) || shrinksACircle(*this, solvedSketch)
                || !arcsOverThemselves(*this, solvedSketch, arcsInPieces(*this)).empty()
                || !blockedCurvesStay(*this, solvedSketch, [this](int geoId) {
                       return getGeometry(geoId);
                   })) {
                return false;
            }
            const std::set<int> reversed = reversedLines(*this, solvedSketch);
            return !turnsASide(reversed) && std::ranges::includes(firstReversed, reversed);
        };
        bool kept = false;
        try {
            kept = keeps();
        }
        catch (const Base::Exception&) {  // as if it had not been tried
        }
        catch (const Standard_Failure&) {
        }
        catch (const std::exception&) {
        }
        solvedSketch.setDirectedLengths({});
        if (kept) {
            lastDoF = dof;
            retrieveSolverDiagnostics();
            lastSolverStatus = 0;
            way = Found::OtherWay;  // a plain solve from the drawing does not repeat it
            together = true;        // but one from there does
            return true;
        }
        // the first solution again
        lastDoF = solvedSketch.setUpSketch(
            getCompleteGeometry(), constraints, getExternalGeometryCount());
        retrieveSolverDiagnostics();
        lastSolverStatus = solveLadderOrPlain(constraints, newcomer);
        if (lastSolverStatus != 0) {
            err = -1;
        }
        return false;
    };
    // FreeCAD-CH (ops#1604, notes/edit-jumps-1604.md): a changed dimension, solved at once, can leave a part that
    // it need not move at its mirror image. Solved once more with a whole first step, and that figure taken where
    // all that differs moved less. Only with nothing free: there a difference is another figure, elsewhere drift.
    // Also where the ladder solved it, but for its first rung, which moves the dimension's own entity alone: the
    // others move all that isn't the dimension's, and can end at a mirror image as the plain solve does
    auto keepsTheNearFigure = [&]() {
        if (!plainFirst || lastSolvedByMovers || way != Found::AsIs || held || lastDoF != 0
            || lastSolvedAroundConflict || !solvedSketch.getSkippedConstraints().empty()) {
            return false;
        }
        const std::vector<Constraint*>& constraints = Constraints.getValues();
        if (!isEdited() || std::ranges::any_of(constraints, [](const Constraint* c) {
                return c->Type == Sketcher::Group || c->Type == Sketcher::Text;
            })) {
            return false;
        }
        try {
            const std::set<int> firstReversed = reversedLines(*this, solvedSketch);
            const auto corners = untiedTwinCorners(*this);
            const bool firstTurned = turnsATiedPoint(*this, solvedSketch, externalsBefore);
            // an edit can rightly take a point across a line, in both figures then
            const auto sidesLeft = [&]() {
                std::set<DrawnSide> left;
                leavesTheDrawnSide(*this, solvedSketch, 1e-3, true, /*namedOnly*/ true, &left);
                return left;
            };
            const std::set<DrawnSide> firstLeft = sidesLeft();
            const auto accept = [&]() {
                return everyConstraintHolds(constraints, solvedSketch)
                    && !collapsesACurve(*this, solvedSketch)
                    && meetsAnAngleByShrinking(*this, solvedSketch).level == Shrunk::No
                    && std::ranges::includes(firstLeft, sidesLeft())
                    // else keepsTheOutline() is asked. Past a point it has a Distance from a line that keeps its
                    // direction can rightly grow, and solveNearer() sees its other crossing as further from there
                    && !leavesItsCrossing(*this, solvedSketch, nullptr, /*distanceTurned*/ true)
                    && (firstTurned || !turnsATiedPoint(*this, solvedSketch, externalsBefore))
                    && !opensACorner(solvedSketch, corners) && !shrinksACircle(*this, solvedSketch)
                    && arcsOverThemselves(*this, solvedSketch, arcsInPieces(*this)).empty()
                    && blockedCurvesStay(*this, solvedSketch, [this](int geoId) {
                           return getGeometry(geoId);
                       })
                    && std::ranges::includes(firstReversed, reversedLines(*this, solvedSketch));
            };
            if (solvedSketch.solveNearer(accept) != GCS::Success) {
                return false;
            }
        }
        catch (const Base::Exception&) {  // the first solution stands
            return false;
        }
        catch (const Standard_Failure&) {
            return false;
        }
        catch (const std::exception&) {
            return false;
        }
        way = Found::OtherWay;  // a plain solve from the drawing does not repeat it
        together = true;        // but one from there does
        return true;
    };
    // FreeCAD-CH (ops#1586, notes/split-outline-1586.md): a solve that meets every constraint and gives another
    // outline than the drawn one: an arc in pieces that lies over itself, or a line's end at the other
    // crossing of its circle. Solved again with the split points moving along; the arc is refused where a
    // changed dimension leaves no such figure. Otherwise the first solution stands
    auto keepsTheOutline = [&]() {
        // of a plain solve only: another way has a set-up and a diagnosis of its own, which could not be
        // put back. Held as saved: the figure was refused before the file was closed, or an undo brought
        // it back. It stays with its warning
        if (!plainFirst || (way != Found::AsIs && !held) || lastSolvedAroundConflict
            || !solvedSketch.getSkippedConstraints().empty()) {
            return false;
        }
        std::vector<std::vector<int>> over;
        std::vector<std::pair<std::pair<int, PointPos>, std::pair<int, PointPos>>> crossed;
        try {
            over = arcsOverThemselves(*this, solvedSketch, arcsInPieces(*this));
            // a line that turned round has its end elsewhere for that
            if (over.empty()
                && (held || !isEdited() || !leavesItsCrossing(*this, solvedSketch, &crossed)
                    || turnsALine(*this, solvedSketch))) {
                return false;
            }
        }
        catch (const Base::Exception&) {
            return false;
        }
        catch (const Standard_Failure&) {
            return false;
        }
        const auto setUp = [&](const std::vector<Part::Geometry*>& start) {
            solvedSketch.setSkippedConstraints({});
            lastDoF = solvedSketch.setUpSketch(start, Constraints.getValues(), getExternalGeometryCount());
            retrieveSolverDiagnostics();
            return lastDoF >= 0 && !solvedSketch.hasMalformedConstraints() && !solvedSketch.hasConflicts();
        };
        // once refused, the figure stays the last one and no value is remembered for it: the next
        // recompute refuses again where a dimension of its own is all that the drawing misses
        const auto missesOnlyDimensions = [&]() {
            if (!lastSolvedDatums.empty()) {
                return missesOnlyChangedDimensions();
            }
            const auto isOwn = [](int geoId) {
                return geoId == GeoEnum::GeoUndef || geoId > GeoEnum::RefExt;
            };
            const std::vector<Constraint*>& constraints = Constraints.getValues();
            bool any = false;
            for (const auto& [tag, error] : solvedSketch.calculateConstraintErrors()) {
                if (tag < 1 || tag > static_cast<int>(constraints.size()) || std::abs(error) <= 1e-5) {
                    continue;
                }
                const Constraint* c = constraints[tag - 1];
                if (!c->isDriving || !c->isActive) {
                    continue;
                }
                if (!c->isDimensional() || !isOwn(c->First) || !isOwn(c->Second) || !isOwn(c->Third)) {
                    return false;
                }
                any = true;
            }
            return any;
        };
        try {
            auto first = geometryOf(solvedSketch);
            auto dof = over.empty() || held
                ? std::nullopt
                : solveSlidingJoints(*this, solvedSketch, over, externalsBefore);
            const bool onlyChanged =
                !dof && setUp(getCompleteGeometry()) && missesOnlyDimensions();
            if (onlyChanged && over.empty()) {
                dof = solveAtTheirCrossings(
                    *this, solvedSketch, std::move(first), crossed, externalsBefore);
            }
            if (dof) {
                lastDoF = *dof;
                retrieveSolverDiagnostics();
                lastSolverStatus = 0;
                way = Found::OtherWay;  // a plain solve does not repeat it, but this was one
                together = true;
                return true;
            }
            if (onlyChanged && !over.empty() && solveAroundConflict({}, /*keepsArcsApart*/ true)) {
                way = Found::OtherWay;
                return true;
            }
        }
        catch (const Base::Exception&) {  // as if it had not been tried
        }
        catch (const Standard_Failure&) {
        }
        catch (const std::exception&) {
        }
        // the first solution again
        lastSolvedAroundConflict = false;
        lastNotApplied.clear();
        setUp(getCompleteGeometry());
        lastSolverStatus = solveLadderOrPlain(Constraints.getValues(), newcomer);
        if (lastSolverStatus != 0) {
            err = -1;
        }
        return false;
    };
    // FreeCAD-CH (ops#1602): the solve before left a constraint out, which clears the values a continuation
    // starts from. The dimension edited now may need one: from the figure the sketch stayed at, if that
    // meets every constraint with the values kept for it. Only where this dimension itself is left out
    // again (or nothing can be): an edit of another one, met with the warning standing, costs no steps
    // towards the refused value, and neither does a recompute. Nothing that solves comes here
    auto continuesOrLeavesOut = [&](const std::vector<int>& tags) {
        // ops#1603: without a diagnosis it is the first solve that failed, the same as the one with nothing
        // left out. Not with a tangency at a held point, which has two forms
        const bool wholeFails = err == -1 && !lastHasRedundancies && !held && !tangentAtHeldPoint
            && !heldTangentMetAsDrawn;
        const bool leftOut = solveAroundConflict(tags, false, wholeFails);
        if (held || !lastSolvedDatums.empty() || heldTangents != Sketch::HeldTangents::UnlessMet) {
            // not from a figure solved around a conflict: the steps were tried before. Nor in a second
            // form of a tangency at a point, whose solution could lie on the other side
            return leftOut;
        }
        const std::map<const Constraint*, double> edited = changedFrom(walkStart.asked);
        const std::map<const Constraint*, double> from = changedFrom(walkStart.met);
        const std::vector<Constraint*>& constraints = Constraints.getValues();
        const auto wasEdited = [&](int index) { return edited.count(constraints[index]) > 0; };
        // where freedom is left, a line held by an Angle may have to turn round: solveTurningLines() finds
        // that before this, where nothing repeats and only changed dimensions are missed. What it didn't
        // take stays left out, not solved another way without a word
        const auto isLine = [&](int geoId) {
            return geoId != GeoEnum::GeoUndef
                && dynamic_cast<const Part::GeomLineSegment*>(getGeometry(geoId));
        };
        const auto isLineAngle = [&](const Constraint* c) {
            return c->Type == Angle && c->isDriving && c->isActive && c->Third == GeoEnum::GeoUndef
                && isLine(c->First);
        };
        if (edited.empty() || from.empty() || (leftOut && std::ranges::none_of(lastNotApplied, wasEdited))) {
            return leftOut;
        }
        const auto setUp = [&](const std::set<int>& skipped) {
            solvedSketch.setSkippedConstraints(skipped);
            return solvedSketch.setUpSketch(
                getCompleteGeometry(), constraints, getExternalGeometryCount());
        };
        const auto holds = [&] { return everyConstraintHolds(constraints, solvedSketch); };
        const int dof = setUp({});
        if (dof >= 0 && !(dof > 0 && std::ranges::any_of(constraints, isLineAngle))
            && !solvedSketch.hasMalformedConstraints() && !solvedSketch.hasConflicts()
            && solvedSketch.solveByContinuation(from, holds) == GCS::Success && holds()
            && !collapsesACurve(*this, solvedSketch)
            && meetsAnAngleByShrinking(*this, solvedSketch).level == Shrunk::No
            && !(dof > 0 && turnsALine(*this, solvedSketch))) {
            lastSolvedAroundConflict = false;
            lastNotApplied.clear();
            lastDoF = dof;
            retrieveSolverDiagnostics();
            lastSolverStatus = 0;
            way = Found::OtherWay;  // a plain solve from the drawing does not repeat it
            return true;
        }
        if (!leftOut) {
            setUp({});
            return false;
        }
        // the solution with it left out again, which the steps wrote over
        for (const auto& [constraint, value] : references) {
            constraint->setValue(value);
        }
        setUp(lastNotApplied);
        lastSolverStatus = solvedSketch.solve();
        return lastSolverStatus == 0 || solveAroundConflict(tags, false, wholeFails);
    };
    if (!lastHasMalformedConstraints) {
        if ((err == -3 || err == -4) && lastHasConflict) {
            // FreeCAD-CH (ops#1455): a pair drawn at the other right angle is turned first
            if ((!held && retryFromTurnedStart(lastConflicting)) || solveTogether() || solvesAtThePoint()
                || solvesBeside() || solvesWithoutFollowers() || solveAroundConflict(lastConflicting)) {
                err = 0;
            }
        }
        else if ((err == -2 || err == -1) && lastHasRedundancies) {
            if (solveTogether() || solvesAtThePoint() || solvesBeside() || slidesPoints()
                || continuesOrLeavesOut(lastRedundant)) {
                err = 0;
            }
        }
        else if (err == -1) {
            // no convergence and no diagnosis: a conflict the rank test at the drawn parameters
            // does not see (Horizontal + Angle 30 on a line drawn at 10 degrees); pass 2 finds it
            if (solvesAtThePoint() || turnsWithNothingFree() || (!held && turnsASidedLine())
                || solvesBeside() || slidesPoints()
                || continuesOrLeavesOut({})) {
                err = 0;
            }
        }
        else if (err == 0 && !byContinuation && !byEquation && [&] {
                     // FreeCAD-CH (ops#1455 round 2, R2; Onshape O1f): a pair drawn on its saddle
                     // with its lengths free solved by shrinking a line (no conflict to name):
                     // turned instead, the length kept. Zero extra solves on a sketch with no such
                     // pair. On refusal the solve is redone exactly as above, from the drawn geometry;
                     // not after a datum ramp or the B2 retry, which the candidates' plain solve and
                     // the redo here don't repeat, and a redo that fails stays an error
                     const std::vector<int> saddles = shrunkSaddlePairs(*this, solvedSketch);
                     if (saddles.empty()) {
                         return false;
                     }
                     if (retryFromTurnedStart(saddles, true)) {
                         return true;
                     }
                     solvedSketch.setSkippedConstraints({});
                     solvedSketch.setUpSketch(getCompleteGeometry(),
                                              Constraints.getValues(),
                                              getExternalGeometryCount());
                     lastSolverStatus = solveLadderOrPlain(Constraints.getValues(), newcomer);
                     if (lastSolverStatus != 0) {
                         err = -1;
                     }
                     return false;
                 }()) {
            // turned: retryFromTurnedStart set the solver's state. Not a plain solution for the
            // corner closing below, as a pair turned out of a conflict isn't (ops#1455 group D)
            way = Found::OtherWay;
        }
        else if (err == 0 && !byContinuation && !byEquation && [&] {
                     // FreeCAD-CH (ops#1486; Onshape O2a): a line held to a used edge that turned a
                     // right angle can solve with no conflict to name (its length, added last, holds
                     // at the trial solution) and land against the edge: turned the edge's way
                     // instead. On refusal the solve is redone as above, for its side to be told
                     const std::vector<int> against = pairsAgainstTheirEdge();
                     if (against.empty()) {
                         return false;
                     }
                     std::vector<std::unique_ptr<Part::Geometry>> first;
                     std::vector<Part::Geometry*> start;
                     for (Part::Geometry* geo : solvedSketch.extractGeometry(true, true)) {
                         first.emplace_back(geo);
                         start.push_back(geo);
                     }
                     if (retryFromTurnedStart(against)) {
                         return true;
                     }
                     solvedSketch.setSkippedConstraints({});
                     solvedSketch.setUpSketch(getCompleteGeometry(),
                                              Constraints.getValues(),
                                              getExternalGeometryCount());
                     lastSolverStatus = solveLadderOrPlain(Constraints.getValues(), newcomer);
                     if (lastSolverStatus != 0) {
                         // not expected: it solved above. Then from that solution
                         solvedSketch.setUpSketch(
                             start, Constraints.getValues(), getExternalGeometryCount());
                         lastSolverStatus = solvedSketch.solve();
                     }
                     if (lastSolverStatus != 0) {
                         err = -1;
                     }
                     return false;
                 }()) {
            way = Found::OtherWay;  // turned, as above
        }
        else if (const ShrinkFind shrunk =
                     err == 0 ? meetsAnAngleByShrinking(*this, solvedSketch) : ShrinkFind();
                 shrunk.level == Shrunk::UnderTheBar && !collapsesACurve(*this, solvedSketch)
                 && [&] {
                        // FreeCAD-CH (ops#656 D4 row 4): the cycle agrees at the bar and the
                        // solver only shrank lines to close the last hair: the constraint is left
                        // out of the solve, as an agreeing repeat is, and must hold at the solution
                        solvedSketch.setSkippedConstraints({shrunk.index});
                        solvedSketch.setUpSketch(getCompleteGeometry(),
                                                 Constraints.getValues(),
                                                 getExternalGeometryCount());
                        if (solvedSketch.solve() == 0 && !collapsesACurve(*this, solvedSketch)
                            && holdsAsAnAngle(*this, solvedSketch, shrunk.index)) {
                            return true;
                        }
                        solvedSketch.setSkippedConstraints({});
                        solvedSketch.setUpSketch(getCompleteGeometry(),
                                                 Constraints.getValues(),
                                                 getExternalGeometryCount());
                        lastSolverStatus = solvedSketch.solve();
                        return false;
                    }()) {
            lastSolverStatus = 0;
        }
        else if (err == 0
                 && (shrunk.level != Shrunk::No || collapsesACurve(*this, solvedSketch))) {
            // solved by shrinking a curve to a point: a conflict too (PL1d); when nothing can be
            // left out to keep the curve, the solution stands as before. FreeCAD-CH (ops#1455): with a
            // point that Trim left, the solve without it first can keep the curve and every constraint;
            // not traded for a figure that flipped, since the user was warned before
            if (const auto dof = held ? std::nullopt : solveTrimPointsLast(
                    *this, solvedSketch, [&] { return !leavesTheDrawnSide(*this, solvedSketch); })) {
                lastDoF = *dof;
                retrieveSolverDiagnostics();
                lastSolverStatus = 0;
                way = Found::OtherWay;  // a plain solve does not repeat it
            }
            else if (!turnsWithNothingFree() && !solvesBeside()
                     && !slidesPoints(/*shrunk*/ true) && !solveAroundConflict({})) {
                solvedSketch.setSkippedConstraints({});
                solvedSketch.setUpSketch(
                    getCompleteGeometry(), Constraints.getValues(), getExternalGeometryCount());
                lastSolverStatus = solvedSketch.solve();
                if (lastSolverStatus != 0) {
                    // FreeCAD-CH (ops#1585): an error as any other, which the recompute tells once. The
                    // solution came from the ladder or in steps, and the plain solve does not repeat it
                    err = -1;
                }
            }
        }
        else if (err == 0 && updateGeoAfterSolving && newcomer < 0 && keepsDrawnSides()) {
            // solved again, the sides as drawn (ops#1590)
        }
        else if (err == 0 && updateGeoAfterSolving && newcomer < 0 && keepsTheNearFigure()) {
            // solved once more, nearer the drawing (ops#1604)
        }
        else if (err == 0 && updateGeoAfterSolving && newcomer < 0 && keepsTheOutline()) {
            // solved again, or the edited dimension left out
        }
        else if (int dofs = lastDoF; err == 0 && updateGeoAfterSolving && !byContinuation && !byEquation
                 && keepsShrunkCircles(*this, solvedSketch, externalsBefore, dofs)) {
            lastDoF = dofs;
            retrieveSolverDiagnostics();
            way = Found::OtherWay;  // a plain solve does not repeat it
        }
    }

    if (backToThePoint) {
        for (const auto& [constraint, value] : references) {
            constraint->setValue(value);
        }
        externalsBeforeRebuild = std::move(externalsBefore);
        pendingNewcomer = newcomer;
        pendingHeldTangents = *pastHalfTurn;
        pendingSweepsMayPass = true;
        return solve(updateGeoAfterSolving);
    }

    // FreeCAD-CH (ops#1486): before the drawn geometry, which tells the saddle, is written over
    if (notingEdgeSides && !held && err == 0 && lastSolverStatus == 0) {
        noteEdgeSides(externalsBefore);
    }

    // FreeCAD-CH (ops#1455 group D): a corner the edit opened, its twin tied, is kept closed when a
    // solution allows it. Only over a plain solution: not one solved around a conflict, continued,
    // retried or turned. A drag does not come here.
    std::vector<std::unique_ptr<Part::Geometry>> keptGeometry;
    if (way == Found::AsIs && updateGeoAfterSolving && lastSolverStatus == 0 && lastDoF > 0
        && !lastSolvedAroundConflict && solvedSketch.getSkippedConstraints().empty()) {
        try {
            closeTwinCorners(keptGeometry, newcomer);
        }
        catch (const Base::Exception&) {  // refused: the first solution stands
        }
        catch (const Standard_Failure&) {
        }
    }
    // FreeCAD-CH (ops#1557, ops#1561): then the ends that lie where two curves only touch
    const bool mayTouch = err == 0 && lastSolverStatus == 0 && !lastSolvedAroundConflict
        && solvedSketch.getSkippedConstraints().empty()
        && mayHaveTouchingEnds(getCompleteGeometry(), getExternalGeometryCount(), Constraints.getValues());
    if (mayTouch && (way != Found::OtherWay || together) && updateGeoAfterSolving) {
        try {
            placeTouchingEnds(keptGeometry, way == Found::ByEquation);
        }
        catch (const Base::Exception&) {  // refused: the solution stands
        }
        catch (const Standard_Failure&) {
        }
    }
    // ... and what is free with ends on their touching point, placed or drawn there. Not after the B2
    // retry, whose diagnosis is its own
    if (mayTouch && way != Found::ByEquation) {
        try {
            diagnoseBesideTouchingEnds(keptGeometry);
        }
        catch (const Base::Exception&) {  // the solution stands, with the diagnosis it had
            solverNeedsUpdate = true;
        }
        catch (const Standard_Failure&) {
            solverNeedsUpdate = true;
        }
    }

    if (lastHasMalformedConstraints) {
        Base::Console().error(
            this->getFullLabel(),
            QT_TRANSLATE_NOOP("Notifications", "The Sketch has malformed constraints!") "\n");
    }

    if (lastHasPartialRedundancies) {
        QString uniqueName = QString::fromLatin1(this->getNameInDocument());
        QString userLabel = QString::fromUtf8(Label.getValue());

        QString ref;
        if (uniqueName == userLabel) {
            ref = uniqueName;
        } else {
            ref = QStringLiteral("%1 (%2)").arg(uniqueName).arg(userLabel);
        }

        QString msg = QCoreApplication::translate(
            "Notifications",
            "\"%1\" has partially redundant constraint(s)."
        ).arg(ref);

        // FreeCAD-CH (ops#1455): to the log while what the solver left out holds; the panel says it.
        // Also in a sketch kept as it was saved with constraints left out (ops#1557): its own warning
        // says so
        const bool holds = err == 0
            && std::ranges::all_of(lastPartiallyRedundant, [this](int tag) {
                   return std::abs(solvedSketch.calculateConstraintError(tag)) < 1e-7;
               });
        if (holds || (lastSolveHeld && lastSolvedAroundConflict)) {
            Base::Console().log(this->getFullLabel(), "%s\n", msg.toUtf8().constData());
        }
        else if (err != 0 || lastSolvedAroundConflict) {
            // not solved, which is told by itself: this line only in the report view (ops#1593)
            Base::Console().developerWarning(this->getFullLabel(),
                                             "%s\n",
                                             msg.toUtf8().constData());
        }
        else {
            Base::Console().warning(this->getFullLabel(), "%s\n", msg.toUtf8().constData());
        }
    }

    lastSolveTime = solvedSketch.getSolveTime();

    // In uncommon situations, the analysis of QR decomposition leads to full rank, but the result
    // does not converge. We avoid marking a sketch as fully constrained when no convergence is
    // achieved.
    if (err == 0) {
        FullyConstrained.setValue(lastDoF == 0 && !lastSolvedAroundConflict);
        if (updateGeoAfterSolving) {
            // set the newly solved geometry
            std::vector<Part::Geometry*> geomlist;
            if (keptGeometry.empty()) {
                geomlist = solvedSketch.extractGeometry();
            }
            else {
                // the solution as it was found, or with its touching ends placed
                keptGeometry.resize(keptGeometry.size() - getExternalGeometryCount());
                for (auto& geo : keptGeometry) {
                    geomlist.push_back(geo.release());
                }
            }
            if (held && liesTheSame(geomlist, Geometry.getValues())) {
                // ops#1557: exactly as it came, not next to it
                for (std::size_t i = 0; i < geomlist.size(); ++i) {
                    delete geomlist[i];
                    geomlist[i] = Geometry.getValues()[i]->clone();
                }
            }
            Part::PropertyGeometryList tmp;
            tmp.setValues(std::move(geomlist));
            Geometry.moveValues(std::move(tmp));
            writeTurnedLines();  // ops#1523

            // FreeCAD-CH (ops#658): the datums the written geometry meets, for a continuation
            lastSolvedDatums.clear();
            if (!lastSolvedAroundConflict && lastSolverStatus == 0) {
                lastSolvedDatums = datumsOf(Constraints.getValues());
                savedDatums.clear();  // ops#1523: the file's values say nothing about this figure
            }
            noteWalkStart();  // ops#1602

            // FreeCAD-CH (ops#656): a solve that takes an arc's sweep through 0 (an Angle on the
            // arc is solved modulo 2 pi: 270 -> 72 degrees can land on -288) leaves a Midpoint's
            // point on the far side once the arc is written counterclockwise. Solve once more
            // from the written geometry, where the Midpoint's unknowns start at the arc's middle
            // (what the next recompute would do).
            static thread_local bool solvingAgain = false;
            if (!solvingAgain && midpointsOffTheirArcs(*this)) {
                Base::StateLocker again(solvingAgain, true);
                return solve(true);
            }
        }
    }
    else {
        for (const auto& [constraint, value] : references) {
            constraint->setValue(value);
        }
    }

    lastSolveAccepted = err == 0;  // FreeCAD-CH (ops#1455 PR 4)
    signalSolverUpdate();

    return err;
}

std::optional<double> SketchObject::drawnLength(int constrId, double value) const
{
    const Constraint* dimension = Constraints.getValues()[constrId];
    const bool isLength = dimension->Type == Distance || dimension->Type == DistanceX
        || dimension->Type == DistanceY || dimension->Type == Radius || dimension->Type == Diameter;
    const auto isExternal = [](int geoId) {
        return geoId != GeoEnum::GeoUndef && geoId <= GeoEnum::RefExt;
    };
    if (!isLength || !dimension->isDriving || !dimension->isActive || isExternal(dimension->First)
        || isExternal(dimension->Second) || isExternal(dimension->Third)) {
        return std::nullopt;
    }
    // copies, since a reference is written; in a sketch of its own, since solvedSketch holds the last solution
    std::vector<std::unique_ptr<Constraint>> copies;
    std::vector<Constraint*> constraints;
    for (const Constraint* c : Constraints.getValues()) {
        copies.emplace_back(c->clone());
        constraints.push_back(copies.back().get());
    }
    Constraint* reference = constraints[constrId];
    reference->isDriving = false;
    Sketch probe;
    if (probe.setUpSketch(getCompleteGeometry(), constraints, getExternalGeometryCount()) < 0
        || !everyConstraintHolds(constraints, probe)) {
        return std::nullopt;
    }
    probe.readReferences();
    const double length = reference->getValue();
    if (!std::isfinite(length) || length * value <= 0
        || std::abs(length - dimension->getValue()) < 1e-7) {
        return std::nullopt;
    }
    // a Distance to a line is read without its side: dragged across the line, the point doesn't meet it
    reference->isDriving = true;
    if (probe.setUpSketch(getCompleteGeometry(), constraints, getExternalGeometryCount()) < 0
        || !everyConstraintHolds(constraints, probe)) {
        return std::nullopt;
    }
    return length;
}

std::optional<std::pair<int, double>> SketchObject::freedDimension() const
{
    const auto& asked = lastAskedDatums();
    if (!lastSolvedDatums.empty() || asked.empty()) {
        return std::nullopt;  // the solve before met every dimension
    }
    // The constraints asked for then, in their order, less the ones deleted, switched off or made a reference
    // since. By what they constrain: a deletion moves the others up. A new or a changed one is another edit
    const std::vector<Constraint*>& present = Constraints.getValues();
    std::vector<std::array<int, 7>> takenAway;
    const auto take = [&](const std::pair<std::array<int, 7>, double>& before) {
        Constraint kind;
        kind.Type = static_cast<ConstraintType>(before.first[0]);
        if (std::isfinite(before.second) || !kind.isDimensional()) {  // a reference was in nobody's way
            takenAway.push_back(before.first);
        }
    };
    std::size_t at = 0;
    for (const auto& [identity, value] : datumsOf(present)) {
        const bool isDatum = std::isfinite(value);
        while (at < asked.size()
               && (asked[at].first != identity
                   || (isDatum
                       && (!std::isfinite(asked[at].second) || isAnotherValue(asked[at].second, value))))) {
            take(asked[at++]);
        }
        if (at == asked.size()) {
            return std::nullopt;
        }
        if (!isDatum && std::isfinite(asked[at].second)) {
            take(asked[at]);
        }
        ++at;
    }
    while (at < asked.size()) {
        take(asked[at++]);
    }
    if (takenAway.empty()) {
        return std::nullopt;
    }

    // copies, since a set-up writes the references; in a sketch of its own, as in drawnLength()
    std::vector<std::unique_ptr<Constraint>> copies;
    std::vector<Constraint*> constraints;
    for (const Constraint* c : present) {
        copies.emplace_back(c->clone());
        constraints.push_back(copies.back().get());
    }
    Sketch probe;
    if (probe.setUpSketch(getCompleteGeometry(), constraints, getExternalGeometryCount()) < 0) {
        return std::nullopt;
    }
    int missed = -1;
    for (const auto& [tag, error] : probe.calculateConstraintErrors()) {
        if (std::abs(error) < 1e-7 || tag < 1 || tag > static_cast<int>(present.size())
            || !present[tag - 1]->isDriving || !present[tag - 1]->isActive) {
            continue;
        }
        if (missed >= 0) {
            return std::nullopt;
        }
        missed = tag - 1;
    }
    if (missed < 0) {
        return std::nullopt;
    }
    // Taken away from the same figure: a constraint of curves that nothing ties to this one's was not in its way
    std::set<int> figure;
    const auto reach = [&](const Constraint& c) {
        for (std::size_t i = 0; i < c.getElementsSize(); ++i) {
            if (c.getGeoId(i) >= 0) {
                figure.insert(c.getGeoId(i));
            }
        }
    };
    reach(*present[missed]);
    for (std::size_t known = 0; known != figure.size();) {
        known = figure.size();
        for (const Constraint* c : present) {
            bool touches = false;
            for (std::size_t i = 0; c->isDriving && c->isActive && i < c->getElementsSize(); ++i) {
                touches = touches || figure.contains(c->getGeoId(i));
            }
            if (touches) {
                reach(*c);
            }
        }
    }
    if (std::ranges::none_of(takenAway, [&](const auto& identity) {
            return figure.contains(identity[1]) || figure.contains(identity[3]) || figure.contains(identity[5]);
        })) {
        return std::nullopt;
    }
    const std::optional<double> length = drawnLength(missed, present[missed]->getValue());
    return length ? std::optional(std::pair(missed, *length)) : std::nullopt;
}

int SketchObject::setDatum(int ConstrId, double Datum)
{
    const bool first = std::exchange(firstDatum, false);  // FreeCAD-CH (ops#1455): this call only
    // no need to check input data validity as this is an sketchobject managed operation.
    Base::StateLocker lock(managedoperation, true);

    // set the changed value for the constraint
    if (this->Constraints.hasInvalidGeometry())
        return -6;
    const std::vector<Constraint*>& vals = this->Constraints.getValues();
    if (ConstrId < 0 || ConstrId >= int(vals.size()))
        return -1;
    ConstraintType type = vals[ConstrId]->Type;
    // for tangent, value==0 is autodecide, value==Pi/2 is external and value==-Pi/2 is internal
    if (!vals[ConstrId]->isDimensional() && type != Tangent && type != Perpendicular)
        return -1;

    if ((type == Radius || type == Diameter || type == Weight) && Datum <= 0)
        return (Datum == 0) ? -5 : -4;

    if (type == Distance && Datum == 0)
            return -5;

    // copy the list
    std::vector<Constraint*> newVals(vals);
    double oldDatum = newVals[ConstrId]->getValue();
    // FreeCAD-CH (ops#1612, notes/left-out-value-typed-again-1612.md): a dimension left out so far, in a file
    // or by the edit before, has a value that the drawing doesn't meet, so no solve knows where to start
    std::optional<double> drawn;
    const auto leftOutSoFar = [&]() {
        if (lastSolvedAroundConflict) {
            return lastNotApplied.contains(ConstrId);
        }
        // no solve has written a figure since the file was opened or a step undone: the drawing tells. While
        // the set-up of the restore stands, a dimension that the drawing meets needs no further one
        return !savedDatums.empty() && walkStart.asked.empty()
            && !(solverSetUpIsCurrent
                 && std::abs(solvedSketch.calculateConstraintError(ConstrId + 1)) < 1e-7);
    };
    if (!first && lastSolvedDatums.empty() && leftOutSoFar()) {
        drawn = drawnLength(ConstrId, Datum);
    }
    newVals[ConstrId] = newVals[ConstrId]->clone();
    newVals[ConstrId]->setValue(Datum);

    this->Constraints.setValues(std::move(newVals));

    // The edit then goes as one of a sketch that was solved with the length drawn. A solve writes these
    // again, or clears them where it leaves something out; one that ends otherwise must not leave them
    struct DrawnStart
    {
        SketchObject& sketch;
        bool given {false};
        ~DrawnStart()
        {
            if (given) {
                sketch.lastSolvedDatums.clear();
            }
        }
    } drawnStart {*this};
    if (drawn) {
        lastSolvedDatums = datumsOf(Constraints.getValues());
        lastSolvedDatums[ConstrId].second = *drawn;
        drawnStart.given = true;
    }

    if (first && type != Tangent && type != Perpendicular) {  // FreeCAD-CH (ops#1455)
        pendingNewcomer = ConstrId;
    }
    // FreeCAD-CH (ops#1557): a value set is an edit, also the same one again
    auto settled = std::exchange(settledInputs, std::nullopt);
    int err = solve();

    if (err) {
        this->Constraints.getValues()[ConstrId]->setValue(oldDatum);// newVals is a shell now
        settledInputs = std::move(settled);
    }
    else {
        drawnStart.given = false;
    }

    return err;
}
double SketchObject::getDatum(int ConstrId) const
{
    if (!this->Constraints[ConstrId]->isDimensional()) {
        return 0.0;
    }
    return this->Constraints[ConstrId]->getValue();
}

// FreeCAD-CH (ops#1523): a reference reads the drawing, so an Angle about to become one says its half
// turn in its value: made driving again before a solve, it still holds
static void halfTurnIntoValue(Constraint* constraint)
{
    if (constraint->isHalfTurn()) {
        constraint->setValue(std::remainder(constraint->getValue() + std::numbers::pi, 2 * std::numbers::pi));
    }
    constraint->Orientation.setFlag(ConstraintOrientations::HalfTurn, false);
}

int SketchObject::setDriving(int ConstrId, bool isdriving)
{
    // no need to check input data validity as this is an sketchobject managed operation.
    Base::StateLocker lock(managedoperation, true);

    const std::vector<Constraint*>& vals = this->Constraints.getValues();

    int ret = testDrivingChange(ConstrId, isdriving);

    if (ret < 0)
        return ret;

    // copy the list
    std::vector<Constraint*> newVals(vals);
    newVals[ConstrId] = newVals[ConstrId]->clone();
    if (!isdriving) {
        halfTurnIntoValue(newVals[ConstrId]);
    }
    newVals[ConstrId]->isDriving = isdriving;
    setOrientation(newVals[ConstrId], newVals[ConstrId]->isDriving);

    this->Constraints.setValues(std::move(newVals));

    if (!isdriving)
        setExpression(Constraints.createPath(ConstrId), std::shared_ptr<App::Expression>());

    // if we do not have a recompute, the sketch must be solved to update the DoF of the solver
    if (noRecomputes)
        solve();

    return 0;
}

int SketchObject::getDriving(int ConstrId, bool& isdriving)
{
    const std::vector<Constraint*>& vals = this->Constraints.getValues();

    if (ConstrId < 0 || ConstrId >= int(vals.size()))
        return -1;

    if (!vals[ConstrId]->isDimensional())
        return -1;

    isdriving = vals[ConstrId]->isDriving;
    return 0;
}

int SketchObject::testDrivingChange(int ConstrId, bool isdriving)
{
    const std::vector<Constraint*>& vals = this->Constraints.getValues();

    if (ConstrId < 0 || ConstrId >= int(vals.size()))
        return -1;

    if (!vals[ConstrId]->isDimensional())
        return -2;

    if (!(vals[ConstrId]->First >= 0 || vals[ConstrId]->Second >= 0 || vals[ConstrId]->Third >= 0)
        && isdriving) {
        // a constraint that does not have at least one element as not-external-geometry can never
        // be driving.
        return -3;
    }

    return 0;
}

int SketchObject::setActive(int ConstrId, bool isactive)
{
    // no need to check input data validity as this is an sketchobject managed operation.
    Base::StateLocker lock(managedoperation, true);

    const std::vector<Constraint*>& vals = this->Constraints.getValues();

    if (ConstrId < 0 || ConstrId >= int(vals.size()))
        return -1;

    // copy the list
    std::vector<Constraint*> newVals(vals);
    // clone the changed Constraint
    Constraint* constNew = vals[ConstrId]->clone();
    constNew->isActive = isactive;
    constNew->turned = {};  // FreeCAD-CH (ops#1486): the user has seen to it
    setOrientation(constNew, constNew->isActive);

    newVals[ConstrId] = constNew;
    this->Constraints.setValues(std::move(newVals));

    // if we do not have a recompute, the sketch must be solved to update the DoF of the solver
    if (noRecomputes)
        solve();

    return 0;
}

int SketchObject::getActive(int ConstrId, bool& isactive)
{
    const std::vector<Constraint*>& vals = this->Constraints.getValues();

    if (ConstrId < 0 || ConstrId >= int(vals.size()))
        return -1;

    isactive = vals[ConstrId]->isActive;

    return 0;
}

bool SketchObject::isConstraintActiveInSketch(const Sketcher::Constraint* cstr) const
{
    // If the constraint is deactivated then it's over
    if (!cstr || !cstr->isActive) {
        return false;
    }

    if (cstr->Type == Group || cstr->Type == Text) {
        return true;
    }

    // If the constraint is not deactivated, it could still constraint something in a group
    for (int j = 0; cstr->hasElement(j); ++j) {
        if (isInGroup(cstr->getGeoId(j), false)) {
            return false;
        }
    }
    return true;
}

int SketchObject::toggleActive(int ConstrId)
{
    // no need to check input data validity as this is an sketchobject managed operation.
    Base::StateLocker lock(managedoperation, true);

    const std::vector<Constraint*>& vals = this->Constraints.getValues();

    if (ConstrId < 0 || ConstrId >= int(vals.size()))
        return -1;

    // copy the list
    std::vector<Constraint*> newVals(vals);
    // clone the changed Constraint
    Constraint* constNew = vals[ConstrId]->clone();
    constNew->isActive = !constNew->isActive;
    constNew->turned = {};  // FreeCAD-CH (ops#1486)
    setOrientation(constNew, constNew->isActive);

    newVals[ConstrId] = constNew;
    this->Constraints.setValues(std::move(newVals));

    // if we do not have a recompute, the sketch must be solved to update the DoF of the solver
    if (noRecomputes)
        solve();

    return 0;
}

int SketchObject::setLabelPosition(int ConstrId, float value)
{
    Base::StateLocker lock(managedoperation, true);

    const std::vector<Constraint*>& vals = this->Constraints.getValues();

    if (ConstrId < 0 || ConstrId >= int(vals.size())) {
        return -1;
    }

    // copy the list
    std::vector<Constraint*> newVals(vals);
    // clone the changed Constraint
    Constraint* constNew = vals[ConstrId]->clone();
    constNew->LabelPosition = value;
    newVals[ConstrId] = constNew;
    this->Constraints.setValues(std::move(newVals));
    solvedSketch.updateConstraints({ConstrId}, this->Constraints.getValues());

    return 0;
}

int SketchObject::getLabelPosition(int ConstrId, float& value)
{
    const std::vector<Constraint*>& vals = this->Constraints.getValues();

    if (ConstrId < 0 || ConstrId >= int(vals.size())) {
        return -1;
    }

    value = vals[ConstrId]->LabelPosition;

    return 0;
}

int SketchObject::setLabelDistance(int ConstrId, float value)
{
    Base::StateLocker lock(managedoperation, true);

    const std::vector<Constraint*>& vals = this->Constraints.getValues();

    if (ConstrId < 0 || ConstrId >= int(vals.size())) {
        return -1;
    }

    // copy the list
    std::vector<Constraint*> newVals(vals);
    // clone the changed Constraint
    Constraint* constNew = vals[ConstrId]->clone();
    constNew->LabelDistance = value;
    newVals[ConstrId] = constNew;
    this->Constraints.setValues(std::move(newVals));
    solvedSketch.updateConstraints({ConstrId}, this->Constraints.getValues());

    return 0;
}

int SketchObject::getLabelDistance(int ConstrId, float& value)
{
    const std::vector<Constraint*>& vals = this->Constraints.getValues();

    if (ConstrId < 0 || ConstrId >= int(vals.size())) {
        return -1;
    }

    value = vals[ConstrId]->LabelDistance;

    return 0;
}


/// Make all dimensionals Driving/non-Driving
int SketchObject::setDatumsDriving(bool isdriving)
{
    // no need to check input data validity as this is an sketchobject managed operation.
    Base::StateLocker lock(managedoperation, true);
    if (refusesEditOfConstraints()) {  // FreeCAD-CH (ops#1525)
        return -1;
    }

    const std::vector<Constraint*>& vals = this->Constraints.getValues();
    std::vector<Constraint*> newVals(vals);

    for (size_t i = 0; i < newVals.size(); i++) {
        if (!testDrivingChange(i, isdriving)) {
            newVals[i] = newVals[i]->clone();
            if (!isdriving) {
                halfTurnIntoValue(newVals[i]);
            }
            newVals[i]->isDriving = isdriving;
        }
    }

    this->Constraints.setValues(std::move(newVals));

    // newVals is a shell now
    const std::vector<Constraint*>& uvals = this->Constraints.getValues();

    for (size_t i = 0; i < uvals.size(); i++) {
        if (!isdriving && uvals[i]->isDimensional())
            setExpression(Constraints.createPath(i), std::shared_ptr<App::Expression>());
    }

    // if we do not have a recompute, the sketch must be solved to update the DoF of the solver
    if (noRecomputes)
        solve();

    return 0;
}

int SketchObject::moveDatumsToEnd()
{
    // no need to check input data validity as this is an sketchobject managed operation.
    Base::StateLocker lock(managedoperation, true);
    if (refusesEditOfConstraints()) {  // FreeCAD-CH (ops#1525)
        return -1;
    }

    const std::vector<Constraint*>& vals = this->Constraints.getValues();

    std::vector<Constraint*> copy(vals);
    std::vector<Constraint*> newVals(vals.size());

    int addindex = copy.size() - 1;

    // add the dimensionals at the end
    for (int i = copy.size() - 1; i >= 0; i--) {
        if (copy[i]->isDimensional()) {
            newVals[addindex] = copy[i];
            addindex--;
        }
    }

    // add the non-dimensionals
    for (int i = copy.size() - 1; i >= 0; i--) {
        if (!copy[i]->isDimensional()) {
            newVals[addindex] = copy[i];
            addindex--;
        }
    }

    this->Constraints.setValues(std::move(newVals));

    // if we do not have a recompute, the sketch must be solved to update the DoF of the solver
    if (noRecomputes)
        solve();

    return 0;
}

void SketchObject::reverseAngleConstraintToSupplementary(Constraint* constr, int constNum)
{
    // Edit the expression if any, else modify constraint value directly
    auto path = Constraints.createPath(constNum);
    auto expr = getExpression(path).expression;
    if (expr) {
        std::shared_ptr<App::Expression> newExpr;

        // if expression matches the pattern "180 - x" without or with a unit, extract "x"
        auto op = freecad_cast<App::OperatorExpression*>(expr.get());
        if (op && op->getOperator() == App::OperatorExpression::SUB) {
            auto leftNum = freecad_cast<App::NumberExpression*>(op->getLeft());
            if (leftNum && leftNum->getQuantity() == Quantity(180)) {
                newExpr = op->getRight()->copy();
            }
            auto leftOp = freecad_cast<App::OperatorExpression*>(op->getLeft());
            auto leftOpNum = leftOp ? freecad_cast<App::NumberExpression*>(leftOp->getLeft()) : nullptr;
            auto leftOpUnit = leftOp ? freecad_cast<App::UnitExpression*>(leftOp->getRight()) : nullptr;
            auto q = leftOpNum && leftOpUnit ? (leftOpNum->getQuantity() * leftOpUnit->getQuantity()).getValueAs(Base::Quantity::Degree) : 0;
            if (!newExpr && leftOp && leftOp->getOperator() == App::OperatorExpression::UNIT && fabs(q - 180) < .00001) {
                newExpr = op->getRight()->copy();
            }
        }

        if (!newExpr) {
            // evaluate expression to check if value is dimensionless or has unit
            auto result = std::unique_ptr(expr->eval());
            auto* number = freecad_cast<App::NumberExpression*>(result.get());
            auto value = number ? number->getQuantity() : Base::Quantity(NAN);
            if (!value.isValid() || !(value.isDimensionless() || value.getUnit() == Base::Unit::Angle)) {
                return;
            }

            // prepend "180 - ..." to expression, with or without unit as required
            App::Expression* valueExpr = new App::NumberExpression(expr->getOwner(), Base::Quantity(180));
            if (!value.isDimensionless()) {
                valueExpr = new App::OperatorExpression(expr->getOwner(),
                    valueExpr, App::OperatorExpression::UNIT, new App::UnitExpression(expr->getOwner(), Base::Quantity::Degree, "°"));
            }
            newExpr = std::make_shared<App::OperatorExpression>(expr->getOwner(),
                valueExpr, App::OperatorExpression::SUB, expr->copy().release());
        }
        try {
            setExpression(path, newExpr);
        }
        catch (const Base::Exception&) {
            Base::Console().error("Failed to set constraint expression.");
        }

        // Update value, so constraint arc will have updated size while dragging
        auto newResult = std::unique_ptr(newExpr->eval());
        auto* newNumber = freecad_cast<App::NumberExpression*>(newResult.get());
        auto newValue = newNumber ? newNumber->getQuantity() : Base::Quantity(NAN);
        if (newValue.isValid()) {
            constr->setValue(newValue.getValueAs(Base::Quantity::Radian));
        }
    }
    else {
        double actAngle = constr->getValue();
        constr->setValue(std::numbers::pi - actAngle);
    }

    std::swap(constr->First, constr->Second);
    std::swap(constr->FirstPos, constr->SecondPos);
    constr->FirstPos = (constr->FirstPos == Sketcher::PointPos::start) ? Sketcher::PointPos::end : Sketcher::PointPos::start;
}

void SketchObject::inverseAngleConstraint(Constraint* constr)
{
    constr->FirstPos = (constr->FirstPos == Sketcher::PointPos::start) ? Sketcher::PointPos::end : Sketcher::PointPos::start;
    constr->SecondPos = (constr->SecondPos == Sketcher::PointPos::start) ? Sketcher::PointPos::end : Sketcher::PointPos::start;
}

bool SketchObject::constraintHasExpression(int constNum) const
{
    return (bool)getExpression(Constraints.createPath(constNum)).expression;
}

std::string SketchObject::getConstraintExpression(int constNum) const
{
    auto expr = getExpression(Constraints.createPath(constNum)).expression;
    return expr ? expr->toString() : "";
}

int SketchObject::setVirtualSpace(int ConstrId, bool isinvirtualspace)
{
    // no need to check input data validity as this is an sketchobject managed operation.
    Base::StateLocker lock(managedoperation, true);

    const std::vector<Constraint*>& vals = this->Constraints.getValues();

    if (ConstrId < 0 || ConstrId >= int(vals.size()))
        return -1;

    // copy the list
    std::vector<Constraint*> newVals(vals);

    // clone the changed Constraint
    Constraint* constNew = vals[ConstrId]->clone();
    constNew->isInVirtualSpace = isinvirtualspace;
    newVals[ConstrId] = constNew;

    this->Constraints.setValues(std::move(newVals));
    solvedSketch.updateConstraints({ConstrId}, this->Constraints.getValues());

    // Solver didn't actually update, but we need this to inform view provider
    // to redraw
    signalSolverUpdate();

    return 0;
}

int SketchObject::setVirtualSpace(std::vector<int> constrIds, bool isinvirtualspace)
{
    // no need to check input data validity as this is an sketchobject managed operation.
    Base::StateLocker lock(managedoperation, true);

    if (constrIds.empty())
        return 0;

    std::sort(constrIds.begin(), constrIds.end());

    const std::vector<Constraint*>& vals = this->Constraints.getValues();

    if (constrIds.front() < 0 || constrIds.back() >= int(vals.size()))
        return -1;

    std::vector<Constraint*> newVals(vals);

    for (auto cid : constrIds) {
        // clone the changed Constraint
        if (vals[cid]->isInVirtualSpace != isinvirtualspace) {
            Constraint* constNew = vals[cid]->clone();
            constNew->isInVirtualSpace = isinvirtualspace;
            newVals[cid] = constNew;
        }
    }

    this->Constraints.setValues(std::move(newVals));
    solvedSketch.updateConstraints(constrIds, this->Constraints.getValues());

    // Solver didn't actually update, but we need this to inform view provider
    // to redraw
    signalSolverUpdate();

    return 0;
}


int SketchObject::getVirtualSpace(int ConstrId, bool& isinvirtualspace) const
{
    const std::vector<Constraint*>& vals = this->Constraints.getValues();

    if (ConstrId < 0 || ConstrId >= int(vals.size()))
        return -1;

    isinvirtualspace = vals[ConstrId]->isInVirtualSpace;
    return 0;
}

int SketchObject::toggleVirtualSpace(int ConstrId)
{
    // no need to check input data validity as this is an sketchobject managed operation.
    Base::StateLocker lock(managedoperation, true);

    const std::vector<Constraint*>& vals = this->Constraints.getValues();

    if (ConstrId < 0 || ConstrId >= int(vals.size()))
        return -1;

    // copy the list
    std::vector<Constraint*> newVals(vals);

    // clone the changed Constraint
    Constraint* constNew = vals[ConstrId]->clone();
    constNew->isInVirtualSpace = !constNew->isInVirtualSpace;
    newVals[ConstrId] = constNew;

    this->Constraints.setValues(std::move(newVals));
    solvedSketch.updateConstraints({ConstrId}, this->Constraints.getValues());

    // Solver didn't actually update, but we need this to inform view provider
    // to redraw
    signalSolverUpdate();

    return 0;
}


int SketchObject::setVisibility(std::vector<int> constrIds, bool isVisible)
{
    // no need to check input data validity as this is an sketchobject managed operation.
    Base::StateLocker lock(managedoperation, true);

    if (constrIds.empty())
        return 0;

    std::sort(constrIds.begin(), constrIds.end());

    const std::vector<Constraint*>& vals = this->Constraints.getValues();

    if (constrIds.front() < 0 || constrIds.back() >= int(vals.size()))
        return -1;

    std::vector<Constraint*> newVals(vals);
    bool changed = false;

    for (auto cid : constrIds) {
        // clone the changed Constraint
        if (vals[cid]->isVisible != isVisible) {
            Constraint* constNew = vals[cid]->clone();
            constNew->isVisible = isVisible;
            newVals[cid] = constNew;
            changed = true;
        }
    }

    // FreeCAD-CH (ops#1395): the constraints panel sets every constraint visible each time a
    // sketch opens; rewriting an unchanged list touched the sketch and marked the document modified
    if (changed) {
        this->Constraints.setValues(std::move(newVals));
    }

    // Solver didn't actually update, but we need this to inform view provider
    // to redraw
    signalSolverUpdate();

    return 0;
}

int SketchObject::setVisibility(int ConstrId, bool isVisible)
{
    // no need to check input data validity as this is an sketchobject managed operation.
    Base::StateLocker lock(managedoperation, true);

    const std::vector<Constraint*>& vals = this->Constraints.getValues();

    if (ConstrId < 0 || ConstrId >= int(vals.size()))
        return -1;

    // FreeCAD-CH (ops#1395): an unchanged visibility leaves the list (and the document) untouched
    if (vals[ConstrId]->isVisible == isVisible) {
        signalSolverUpdate();
        return 0;
    }

    // copy the list
    std::vector<Constraint*> newVals(vals);

    // clone the changed Constraint
    Constraint* constNew = vals[ConstrId]->clone();
    constNew->isVisible = isVisible;
    newVals[ConstrId] = constNew;

    this->Constraints.setValues(std::move(newVals));

    // Solver didn't actually update, but we need this to inform view provider
    // to redraw
    signalSolverUpdate();

    return 0;
}


int SketchObject::setUpSketch()
{
    // FreeCAD-CH (ops#640): the full diagnosis (constraint numbers may have changed since the
    // last solve left some out); the next solve leaves a conflict out again
    solvedSketch.setSkippedConstraints({});
    solvedSketch.setTurnedLines({});              // ops#1523
    solvedSketch.setDirectedLengths({});          // ops#1590
    solvedSketch.setRedundancyByEquation(false);  // FreeCAD-CH (ops#1455, B2)
    lastDoF = solvedSketch.setUpSketch(
        getCompleteGeometry(), Constraints.getValues(), getExternalGeometryCount());
    if (solvedSketch.hasTangentAtHeldPoint() && (lastDoF < 0 || solvedSketch.hasConflicts())) {
        // FreeCAD-CH (ops#1471): as solve() does with a tangency that does not hold at its point
        solvedSketch.setTangentsAtHeldPoints(Sketch::HeldTangents::Never);
        lastDoF = solvedSketch.setUpSketch(
            getCompleteGeometry(), Constraints.getValues(), getExternalGeometryCount());
    }

    // the last solve's names stay while its solve around stands: a conflict the diagnosis does not
    // see at the drawn parameters (solveAroundConflict, pass 2) is named only by that solve, and
    // the GUI sets up again right after adding a constraint (the marks went blank)
    const std::vector<int> namedBySolve = lastSolvedAroundConflict ? lastConflicting
                                                                   : std::vector<int>();
    retrieveSolverDiagnostics();
    if (lastDoF >= 0 && !lastHasConflict && !lastHasMalformedConstraints && !lastSolvedAroundConflict) {
        // FreeCAD-CH (ops#1557 case 1): as solve() reports it, with ends on their touching point
        const std::vector<Part::Geometry*> drawn = getCompleteGeometry();
        const auto groups =
            endsOnTheirPlace(drawn, getExternalGeometryCount(), Constraints.getValues());
        if (!groups.empty()
            && (lastHasRedundancies || lastHasPartialRedundancies || anyIsFree(solvedSketch, groups))) {
            const auto asDrawn = [&]() {  // as it was, if the figure beside can't be set up
                lastDoF = solvedSketch.setUpSketch(
                    drawn, Constraints.getValues(), getExternalGeometryCount());
                retrieveSolverDiagnostics();
            };
            try {
                const auto dof = setUpBeside(*this, solvedSketch, drawn, groups);
                if (dof) {
                    lastDoF = *dof;
                    retrieveSolverDiagnostics();
                }
                std::vector<std::unique_ptr<Part::Geometry>> there;  // as diagnosed
                for (Part::Geometry* geo : solvedSketch.extractGeometry(true, true)) {
                    there.emplace_back(geo);
                }
                solvedSketch.setUpSketch(drawn, Constraints.getValues(), getExternalGeometryCount());
                if (dof) {
                    tellWhatIsFree(solvedSketch, pointersTo(there));
                }
            }
            catch (const Base::Exception&) {
                asDrawn();
            }
            catch (const Standard_Failure&) {
                asDrawn();
            }
        }
    }
    if (!namedBySolve.empty()) {
        std::set<int> named(lastConflicting.begin(), lastConflicting.end());
        for (int tag : namedBySolve) {
            if (tag >= 1 && tag <= Constraints.getSize()) {
                named.insert(tag);
            }
        }
        lastConflicting.assign(named.begin(), named.end());
        lastHasConflict = !lastConflicting.empty();
    }
    keepSolveVerdictHonest();

    if (lastHasRedundancies || lastDoF < 0 || lastHasConflict || lastHasMalformedConstraints
        || lastHasPartialRedundancies)
        Constraints.touch();

    ++solverSetUpCount;
    // after the touch, which clears it. Withheld constraints read as none (ops#1525), so the solver
    // isn't set up on them, and their release may write nothing
    solverSetUpIsCurrent = !Constraints.isWithheld();
    return lastDoF;
}

// FreeCAD-CH (ops#1455 PR 4): a set-up without a solve (the GUI's after each added constraint,
// an unmanaged change, a tool's trial diagnosis) refreshes the redundant list but not the last
// solve's verdict: the verdict stands only while every repeat now named holds at the geometry
// as it is (the solve's 1e-7 bar), so a repeat that does not hold is never drawn as quiet
void SketchObject::keepSolveVerdictHonest()
{
    if (!lastSolveAccepted) {
        return;
    }
    for (int tag : lastRedundant) {
        if (!(std::abs(solvedSketch.calculateConstraintError(tag)) < 1e-7)) {  // false for NaN
            lastSolveAccepted = false;
            return;
        }
    }
}

int SketchObject::diagnoseAdditionalConstraints(
    std::vector<Sketcher::Constraint*> additionalconstraints)
{
    auto objectconstraints = Constraints.getValues();

    std::vector<Sketcher::Constraint*> allconstraints;
    allconstraints.reserve(objectconstraints.size() + additionalconstraints.size());

    std::ranges::copy(objectconstraints, back_inserter(allconstraints));
    std::ranges::copy(additionalconstraints, back_inserter(allconstraints));

    lastDoF =
        solvedSketch.setUpSketch(getCompleteGeometry(), allconstraints, getExternalGeometryCount());

    retrieveSolverDiagnostics();
    keepSolveVerdictHonest();  // FreeCAD-CH (ops#1455 PR 4)

    return lastDoF;
}

int SketchObject::deleteAllConstraints(DeleteOptions options)
{
    // no need to check input data validity as this is an sketchobject managed operation.
    Base::StateLocker lock(managedoperation, true);

    std::vector<Constraint*> newConstraints(0);

    this->Constraints.setValues(newConstraints);

    // if we do not have a recompute, the sketch must be solved to update the DoF of the solver
    if (noRecomputes && !options.testFlag(DeleteOption::NoSolve)) {
        solve(options.testFlag(DeleteOption::UpdateGeometry));
    }

    return 0;
}

void SketchObject::addGeometryState(const Constraint* cstr) const
{
    const std::vector<Part::Geometry*>& vals = getInternalGeometry();

    Sketcher::InternalType::InternalType constraintInternalAlignment = InternalType::None;
    bool constraintBlockedState = false;

    if (getInternalTypeState(cstr, constraintInternalAlignment)) {
        auto gf = GeometryFacade::getFacade(vals[cstr->First]);
        gf->setInternalType(constraintInternalAlignment);
    }
    else if (getBlockedState(cstr, constraintBlockedState)) {
        auto gf = GeometryFacade::getFacade(vals[cstr->First]);
        gf->setBlocked(constraintBlockedState);
    }
}

void SketchObject::removeGeometryState(const Constraint* cstr) const
{
    const std::vector<Part::Geometry*>& vals = getInternalGeometry();

    // Assign correct Internal Geometry Type (see SketchGeometryExtension)
    if (cstr->Type == InternalAlignment) {
        auto gf = GeometryFacade::getFacade(vals[cstr->First]);
        gf->setInternalType(InternalType::None);
    }

    // Assign Blocked geometry mode (see SketchGeometryExtension)
    if (cstr->Type == Block) {
        auto gf = GeometryFacade::getFacade(vals[cstr->First]);
        gf->setBlocked(false);
    }
}

// ConstraintList is used only to make copies.
int SketchObject::addConstraints(const std::vector<Constraint*>& ConstraintList)
{
    // no need to check input data validity as this is an sketchobject managed operation.
    Base::StateLocker lock(managedoperation, true);
    if (refusesEditOfConstraints()) {  // FreeCAD-CH (ops#1525)
        return -1;
    }

    const std::vector<Constraint*>& vals = this->Constraints.getValues();

    std::vector<Constraint*> newVals(vals);
    newVals.insert(newVals.end(), ConstraintList.begin(), ConstraintList.end());
    for (std::size_t i = newVals.size() - ConstraintList.size(); i < newVals.size(); i++) {
        Constraint* cnew = newVals[i]->clone();
        newVals[i] = cnew;

        if (cnew->Type == Tangent || cnew->Type == Perpendicular) {
            AutoLockTangencyAndPerpty(cnew);
        }

        setOrientation(cnew, false);

        addGeometryState(cnew);

        signalConstraintAdded(cnew);
    }

    this->Constraints.setValues(std::move(newVals));

    return this->Constraints.getSize() - 1;
}

int SketchObject::addCopyOfConstraints(const SketchObject& orig)
{
    // no need to check input data validity as this is an sketchobject managed operation.
    Base::StateLocker lock(managedoperation, true);
    if (refusesEditOfConstraints()) {  // FreeCAD-CH (ops#1525)
        return -1;
    }

    const std::vector<Constraint*>& vals = this->Constraints.getValues();

    const std::vector<Constraint*>& origvals = orig.Constraints.getValues();

    if (origvals.empty() && orig.Constraints.getSize() > 0) {
        // FreeCAD-CH (ops#280): a list flagged invalid (getValues() is empty) doesn't match orig's
        // geometry, so none of it is copied, nor its expressions
        Base::Console().warning(
            "The constraints of '%s' aren't copied to '%s': they don't match its geometry (its "
            "constraint list is flagged invalid). Repair '%s' and copy again.\n",
            orig.Label.getValue(),
            this->Label.getValue(),
            orig.Label.getValue()
        );
    }

    std::vector<Constraint*> newVals(vals);

    newVals.reserve(vals.size() + origvals.size());

    // A copy whose name is taken gets another: an expression is bound to a named constraint by
    // its name, and a lookup by name finds the first of two, so the copy's expression would go
    // to the other one (ops#261). The new name is free of the source's own later names too
    // (ops#267: dest a, source a and a2 gave a2 twice)
    std::set<std::string> names;
    for (const auto* constraint : vals) {
        if (!constraint->Name.empty()) {
            names.insert(constraint->Name);
        }
    }
    std::set<std::string> taken = names;
    for (const auto* original : origvals) {
        if (!original->Name.empty()) {
            names.insert(original->Name);
        }
    }
    for (const auto* original : origvals) {
        auto* copy = original->copy();
        if (!copy->Name.empty() && !taken.insert(copy->Name).second) {
            std::string name;
            for (int n = 2; !names.insert(name = copy->Name + std::to_string(n)).second; ++n) {
            }
            taken.insert(name);
            Base::Console().warning(
                "Constraint '%s' of '%s' is named '%s' in '%s': its name is taken there.\n",
                copy->Name.c_str(),
                orig.Label.getValue(),
                name.c_str(),
                this->Label.getValue()
            );
            copy->Name = std::move(name);
        }
        newVals.push_back(copy);
    }

    this->Constraints.setValues(std::move(newVals));

    if (noRecomputes) // if we do not have a recompute, the sketch must be solved to update the DoF of the solver
        solve();

    return this->Constraints.getSize() - 1;
}

namespace
{
// Calls a function on each variable of an expression
class VariableVisitor: public App::ExpressionVisitor
{
public:
    explicit VariableVisitor(std::function<void(App::VariableExpression&)> f)
        : f(std::move(f))
    {}
    void visit(App::Expression& e) override
    {
        if (auto* variable = freecad_cast<App::VariableExpression*>(&e)) {
            f(*variable);
        }
    }

private:
    std::function<void(App::VariableExpression&)> f;
};
}  // namespace

void SketchObject::addCopyOfExpressions(const SketchObject& orig, const std::vector<int>& indexMap)
{
    const std::vector<Constraint*>& origvals = orig.Constraints.getValues();

    // The expressions of the driving dimensions, which upstream's copy skipped (ops#261). Each
    // is parsed again with this sketch as its owner, as a save and reopen would, and each of its
    // references must name here what it named in orig: a reference to one of orig's constraints
    // is rewritten to name its copy (by index or by name, as it was written; ops#267), any other
    // must name the same object, property and sub-path (one to another property of orig names orig
    // explicitly, with a warning). When one can't, the expression isn't copied and the constraint
    // keeps its value.
    // The source's expressions are found by the constraint their path names: a path set from
    // Python can be ".Constraints[i]", which createPath ("Constraints[i]") doesn't find.
    auto indexOf = [&](const App::ObjectIdentifier& path) {
        auto it = std::find(origvals.begin(), origvals.end(), orig.Constraints.getConstraint(path));
        return it == origvals.end() ? -1 : static_cast<int>(it - origvals.begin());
    };
    auto copyOf = [&](int j) {
        return j >= 0 && j < static_cast<int>(indexMap.size()) ? indexMap[j] : -1;
    };
    std::map<int, const App::Expression*> sourceExpressions;
    for (const auto& [path, expression] : orig.ExpressionEngine.getExpressions()) {
        if (!expression) {
            continue;
        }
        if (path.getProperty() != &orig.Constraints) {
            // FreeCAD-CH (ops#277): e.g. Placement, which Merge Sketches copies by value from the
            // first sketch: the merged sketch doesn't follow the expression
            Base::Console().warning(
                "The expression '%s' on %s of '%s' isn't copied to '%s': only the constraints' "
                "expressions are.\n",
                expression->toString(true).c_str(),
                path.toString().c_str(),
                orig.Label.getValue(),
                this->Label.getValue()
            );
            continue;
        }
        if (origvals.empty()) {
            continue;  // flagged invalid: addCopyOfConstraints copied none (and said so)
        }
        try {
            int j = indexOf(path);
            if (j >= 0) {
                sourceExpressions[j] = expression;
            }
        }
        catch (const Base::Exception&) {
            // a path that names no constraint
        }
    }
    // getValuesForce(): getValues() is empty while the list is flagged invalid (PR 250 review L2)
    const auto& copies = this->Constraints.getValuesForce();
    for (const auto& [j, sourceExpression] : sourceExpressions) {
        const int target = copyOf(j);
        if (target == -1) {
            continue;  // the constraint isn't copied (Merge Sketches says so)
        }
        const std::string text = sourceExpression->toString(true);
        auto warn = [&](const std::string& why) {
            Base::Console().warning(
                "The expression '%s' of constraint %d of '%s' isn't copied to '%s': %s. The "
                "constraint keeps its value.\n",
                text.c_str(),
                j + 1,
                orig.Label.getValue(),
                this->Label.getValue(),
                why.c_str()
            );
        };
        if (target < 0 || target >= static_cast<int>(copies.size())) {
            warn("its copy would be constraint " + std::to_string(target + 1) + ", which '"
                 + this->Label.getValue() + "' doesn't have");
            continue;
        }
        if (!(origvals[j]->isDriving && origvals[j]->isDimensional())) {
            warn("the constraint isn't a driving dimension");
            continue;
        }
        try {
            std::shared_ptr<App::Expression> expr(App::Expression::parse(this, text));
            std::string why;  // why a reference isn't kept
            std::set<App::ObjectIdentifier> checked;
            std::vector<std::string> toSource;  // references kept that name orig itself
            VariableVisitor visitor([&](App::VariableExpression& variable) {
                if (!why.empty()) {
                    return;
                }
                const App::ObjectIdentifier id = variable.getPath();
                const std::string reference = id.toString();
                const std::string named =
                    "its reference '" + reference + "' would name something else there";
                try {
                    // what the reference named in orig
                    const auto sourceId = App::ObjectIdentifier::parse(&orig, reference);
                    if (sourceId.getProperty() == &orig.Constraints) {
                        const int k = indexOf(sourceId);
                        const int copy = copyOf(k);
                        if (copy < 0 || copy >= static_cast<int>(copies.size())) {
                            why = "its reference '" + reference + "' names constraint "
                                + std::to_string(k + 1) + ", which isn't copied";
                            return;
                        }
                        // parsed, so that it has the form a typed reference gets
                        const auto path = App::ObjectIdentifier::parse(
                            this,
                            std::string(this->Constraints.getName())
                                + (sourceId.getPropertyComponent(1).isArray()
                                       ? "[" + std::to_string(copy) + "]"
                                       : "." + copies[copy]->Name)
                        );
                        if (this->Constraints.getConstraint(path) != copies[copy]) {
                            why = named;
                            return;
                        }
                        variable.setPath(path);
                        checked.insert(path);
                        return;
                    }
                    App::ObjectIdentifier kept = id;
                    if (sourceId.getDocumentObject() == &orig && id.getDocumentObject() != &orig) {
                        // another property of orig, written relative to it (a reference that
                        // names its owner is stored that way): name orig explicitly
                        kept = App::ObjectIdentifier::parse(
                            this,
                            std::string(orig.getNameInDocument()) + "."
                                + sourceId.getPropertyName() + sourceId.getSubPathStr()
                        );
                    }
                    if (kept.getDocumentObject() != sourceId.getDocumentObject()
                        || kept.getProperty() != sourceId.getProperty()
                        || kept.getSubPathStr() != sourceId.getSubPathStr()) {
                        why = named;
                        return;
                    }
                    if (sourceId.getDocumentObject() == &orig) {
                        variable.setPath(kept);
                        toSource.push_back(kept.toString());
                    }
                    checked.insert(kept);
                }
                catch (const Base::Exception&) {
                    why = named;
                }
                catch (const std::exception&) {
                    why = named;
                }
            });
            expr->visit(visitor);
            // a reference the visitor didn't see (a range) isn't known to name the same thing
            if (why.empty()) {
                for (const auto& [id, hidden] : expr->getIdentifiers()) {
                    if (!checked.count(id)) {
                        why = "its reference '" + id.toString() + "' would name something else there";
                        break;
                    }
                }
            }
            if (!why.empty()) {
                warn(why);
                continue;
            }
            expr->comment = sourceExpression->comment;
            setExpression(this->Constraints.createPath(target), expr);
            for (const auto& reference : toSource) {
                Base::Console().warning(
                    "The expression '%s' of constraint %d of '%s' is copied to '%s', and its "
                    "reference '%s' still names '%s'.\n",
                    text.c_str(),
                    j + 1,
                    orig.Label.getValue(),
                    this->Label.getValue(),
                    reference.c_str(),
                    orig.Label.getValue()
                );
            }
        }
        catch (const Base::Exception& e) {
            warn(e.what());
        }
        catch (const std::exception& e) {
            warn(e.what());
        }
    }
}

int SketchObject::addConstraint(const Constraint* constraint)
{
    auto constraint_ptr = std::unique_ptr<Constraint>(constraint->clone());

    return addConstraint(std::move(constraint_ptr));
}

int SketchObject::addConstraint(std::unique_ptr<Constraint> constraint)
{
    // no need to check input data validity as this is an sketchobject managed operation.
    Base::StateLocker lock(managedoperation, true);
    if (refusesEditOfConstraints()) {  // FreeCAD-CH (ops#1525)
        return -1;
    }

    const std::vector<Constraint*>& vals = this->Constraints.getValues();

    std::vector<Constraint*> newVals(vals);

    Constraint* constNew = constraint.release();

    if (constNew->Type == Tangent || constNew->Type == Perpendicular) {
        AutoLockTangencyAndPerpty(constNew);
    }
    setOrientation(constNew, false);

    addGeometryState(constNew);

    signalConstraintAdded(constNew);

    newVals.push_back(constNew);// add new constraint at the back

    this->Constraints.setValues(std::move(newVals));

    const int added = this->Constraints.getSize() - 1;
    if (newcomerScopes > 0) {  // FreeCAD-CH (ops#1455): only the first of the act
        pendingNewcomer = ++newcomerAdds == 1 ? added : -1;
    }
    return added;
}

int SketchObject::delConstraint(int ConstrId, DeleteOptions options)
{
    // no need to check input data validity as this is an sketchobject managed operation.
    Base::StateLocker lock(managedoperation, true);

    const std::vector<Constraint*>& vals = this->Constraints.getValues();
    if (ConstrId < 0 || ConstrId >= int(vals.size())) {
        return -1;
    }

    std::vector<Constraint*> newVals(vals);
    auto ctriter = newVals.begin() + ConstrId;
    removeGeometryState(*ctriter);
    newVals.erase(ctriter);
    this->Constraints.setValues(std::move(newVals));

    // if we do not have a recompute, the sketch must be solved to update the DoF of the solver
    if (noRecomputes && !options.testFlag(DeleteOption::NoSolve)) {
        solve(options.testFlag(DeleteOption::UpdateGeometry));
    }

    return 0;
}

int SketchObject::delConstraints(std::vector<int> ConstrIds, DeleteOptions options)
{
    // no need to check input data validity as this is an sketchobject managed operation.
    Base::StateLocker lock(managedoperation, true);
    if (ConstrIds.empty()) {
        return 0;
    }

    const std::vector<Constraint*>& vals = this->Constraints.getValues();

    std::vector<Constraint*> newVals(vals);

    std::sort(ConstrIds.begin(), ConstrIds.end());

    if (ConstrIds.front() < 0 || ConstrIds.back() >= int(vals.size()))
        return -1;

    for (auto rit = ConstrIds.rbegin(); rit != ConstrIds.rend(); rit++) {
        auto ctriter = newVals.begin() + *rit;
        removeGeometryState(*ctriter);
        newVals.erase(ctriter);
    }

    this->Constraints.setValues(std::move(newVals));

    // if we do not have a recompute, the sketch must be solved to update the DoF of the solver
    if (noRecomputes && !options.testFlag(DeleteOption::NoSolve)) {
        solve(options.testFlag(DeleteOption::UpdateGeometry));
    }

    return 0;
}

int SketchObject::delConstraintOnPoint(int VertexId, bool onlyCoincident)
{
    int GeoId;
    PointPos PosId;
    if (VertexId == GeoEnum::RtPnt) {// RootPoint
        GeoId = Sketcher::GeoEnum::RtPnt;
        PosId = PointPos::start;
    }
    else
        getGeoVertexIndex(VertexId, GeoId, PosId);

    return delConstraintOnPoint(GeoId, PosId, onlyCoincident);
}

// clang-format on
int SketchObject::delConstraintOnPoint(int geoId, PointPos posId, bool onlyCoincident)
{
    // no need to check input data validity as this is an sketchobject managed operation.
    Base::StateLocker lock(managedoperation, true);
    if (refusesEditOfConstraints()) {  // FreeCAD-CH (ops#1525)
        return -1;
    }

    const std::vector<Constraint*>& vals = this->Constraints.getValues();
    std::vector<Constraint*> newVals;
    newVals.reserve(vals.size());

    // check if constraints can be redirected to some other point
    int replaceGeoId = GeoEnum::GeoUndef;
    PointPos replacePosId = Sketcher::PointPos::none;
    auto findReplacement = [geoId, posId, &replaceGeoId, &replacePosId, &vals]() {
        auto it = std::ranges::find_if(vals, [geoId, posId](auto& constr) {
            return constr->Type == Sketcher::Coincident
                && constr->involvesGeoIdAndPosId(geoId, posId);
        });

        if (it == vals.end()) {
            return;
        }

        if ((*it)->First == geoId && (*it)->FirstPos == posId) {
            replaceGeoId = (*it)->Second;
            replacePosId = (*it)->SecondPos;
        }
        else {
            replaceGeoId = (*it)->First;
            replacePosId = (*it)->FirstPos;
        }
    };

    auto transferToReplacement =
        [&geoId, &posId, &replaceGeoId, &replacePosId](int& constrGeoId, PointPos& constrPosId) {
            if (replaceGeoId == GeoEnum::GeoUndef) {
                return false;
            }
            if (geoId != constrGeoId || posId != constrPosId) {
                return false;
            }
            constrGeoId = replaceGeoId;
            constrPosId = replacePosId;
            return true;
        };

    findReplacement();

    auto performCoincidenceChecksOrChanges = [&](auto& constr) -> bool {
        if (replaceGeoId == GeoEnum::GeoUndef) {
            return false;
        }
        if (constr->involvesGeoIdAndPosId(replaceGeoId, replacePosId)) {
            return false;
        }
        // Assuming `constr` already involves geoId and posId, all conditions are already met
        constr->substituteIndexAndPos(geoId, posId, replaceGeoId, replacePosId);
        return true;
    };

    auto performAllConstraintChecksOrChanges = [&](auto& constr) -> std::optional<bool> {
        if (constr->Type != Sketcher::Coincident && onlyCoincident) {
            return true;
        }
        switch (constr->Type) {
            case Sketcher::Coincident:
                return performCoincidenceChecksOrChanges(constr);
            case Sketcher::Distance:
            case Sketcher::DistanceX:
            case Sketcher::DistanceY: {
                return (
                    transferToReplacement(constr->First, constr->FirstPos)
                    || transferToReplacement(constr->Second, constr->SecondPos)
                );
            }
            case Sketcher::PointOnObject:
            case Sketcher::Pierce:      // FreeCAD-CH (Onshape's Pierce): as Point on object
            case Sketcher::Midpoint: {  // FreeCAD-CH (ops#656): as Point on object
                const bool moved = transferToReplacement(constr->First, constr->FirstPos);
                if (moved) {
                    clearTrimMark(*constr);  // FreeCAD-CH (ops#1455): the other point isn't Trim's
                }
                return moved;
            }
            case Sketcher::Tangent:
            case Sketcher::Perpendicular: {
                // we could keep this constraint by converting it to a simple one, but that doesn't
                // always work (for example if tangent-via-point is necessary), and it is not really
                // worth it
                return false;
            }
            case Sketcher::Vertical:
            case Sketcher::Horizontal:
            case Sketcher::Symmetric: {
                return false;
            }
            default:
                return std::nullopt;
        }
    };

    // remove or redirect any constraints associated with the given point
    for (auto& constr : vals) {
        // keep the constraint if it doesn't involve the point
        if (!constr->involvesGeoIdAndPosId(geoId, posId)) {
            // for these constraints remove the constraint even if it is not directly associated
            // with the given point
            const bool isOneOfDistanceTypes = constr->Type == Sketcher::Distance
                || constr->Type == Sketcher::DistanceX || constr->Type == Sketcher::DistanceY;
            const bool involvesEntireCurve = constr->First == geoId
                && constr->FirstPos == PointPos::none;
            const bool isPosAnEndpoint = posId == PointPos::start || posId == PointPos::end;
            if (isOneOfDistanceTypes && involvesEntireCurve && isPosAnEndpoint) {
                continue;
            }
            newVals.push_back(constr);
            continue;
        }
        if (performAllConstraintChecksOrChanges(constr).value_or(true)) {
            newVals.push_back(constr);
        }
    }

    if (newVals.size() < vals.size()) {
        this->Constraints.setValues(std::move(newVals));

        return 0;
    }

    return -1;  // no such constraint
}

int SketchObject::transferConstraints(
    int fromGeoId,
    PointPos fromPosId,
    int toGeoId,
    PointPos toPosId,
    bool doNotTransformTangencies
)
{
    // no need to check input data validity as this is an sketchobject managed operation.
    Base::StateLocker lock(managedoperation, true);
    if (refusesEditOfConstraints()) {  // FreeCAD-CH (ops#1525)
        return -1;
    }

    const std::vector<Constraint*>& vals = this->Constraints.getValues();
    std::vector<Constraint*> newVals(vals);
    bool changed = false;
    for (int i = 0; i < int(newVals.size()); i++) {
        if (vals[i]->Type == Sketcher::InternalAlignment) {
            // Transferring internal alignment constraint can cause malformed constraints.
            // For example a B-spline pole being a point instead of a circle.
            continue;
        }
        if (vals[i]->Type == Sketcher::Pattern) {
            // FreeCAD-CH (sketch patterns): the record names whole geometries, never a coincident
            // point's stand-in (a deleted pivot removes the pattern)
            continue;
        }
        else if (
            vals[i]->involvesGeoIdAndPosId(fromGeoId, fromPosId)
            && !vals[i]->involvesGeoIdAndPosId(toGeoId, toPosId)
        ) {
            std::unique_ptr<Constraint> constNew(newVals[i]->clone());
            constNew->substituteIndexAndPos(fromGeoId, fromPosId, toGeoId, toPosId);
            clearTrimMark(*constNew);  // FreeCAD-CH (ops#1455): the other point isn't Trim's
            if (vals[i]->First < 0 && vals[i]->Second < 0) {
                // TODO: Can `vals[i]->Third` be involved as well?
                // If it is, we need to be sure at most ONE of these is external
                continue;
            }
            switch (vals[i]->Type) {
                case Sketcher::Tangent:
                case Sketcher::Perpendicular: {
                    // If not explicitly confirmed, nothing guarantees that a tangent can be freely
                    // transferred to another coincident point, as the transfer destination edge
                    // most likely won't be intended to be tangent. However, if it is an end to end
                    // point tangency, the user expects it to be substituted by a coincidence
                    // constraint.
                    if (!doNotTransformTangencies) {
                        constNew->Type = Sketcher::Coincident;
                    }
                    break;
                }
                case Sketcher::Angle:
                    // With respect to angle constraints, if it is a DeepSOIC style angle constraint
                    // (segment+segment+point), then no problem arises as the segments are
                    // PosId=none. In this case there is no call to this function.
                    //
                    // However, other angle constraints are problematic because they are created on
                    // segments, but internally operate on vertices, PosId=start Such constraint may
                    // not be successfully transferred on deletion of the segments.
                    continue;
                default:
                    break;
            }

            Constraint* constPtr = constNew.release();
            newVals[i] = constPtr;
            changed = true;
        }
    }

    // assign the new values only if something has changed
    if (changed) {
        this->Constraints.setValues(std::move(newVals));
    }
    return 0;
}
// clang-format off

std::unique_ptr<Constraint> SketchObject::createConstraint(
    Sketcher::ConstraintType constrType, int firstGeoId, Sketcher::PointPos firstPos,
    int secondGeoId, Sketcher::PointPos secondPos, int thirdGeoId, Sketcher::PointPos thirdPos)
{
    auto newConstr = std::make_unique<Sketcher::Constraint>();

    newConstr->Type = constrType;
    newConstr->First = firstGeoId;
    newConstr->FirstPos = firstPos;
    newConstr->Second = secondGeoId;
    newConstr->SecondPos = secondPos;
    newConstr->Third = thirdGeoId;
    newConstr->ThirdPos = thirdPos;
    return newConstr;
}

void SketchObject::addConstraint(Sketcher::ConstraintType constrType, int firstGeoId,
                                 Sketcher::PointPos firstPos, int secondGeoId,
                                 Sketcher::PointPos secondPos, int thirdGeoId,
                                 Sketcher::PointPos thirdPos)
{
    auto newConstr = createConstraint(
        constrType, firstGeoId, firstPos, secondGeoId, secondPos, thirdGeoId, thirdPos);

    this->addConstraint(std::move(newConstr));
}

ConstraintOrientations ccw2d(const Base::Vector3d& A, const Base::Vector3d& B, const Base::Vector3d& C)
{
    double signedArea = B.x * C.y - B.y * C.x - A.x * C.y + A.y * C.x + A.x * B.y - A.y * B.x;
    return signedArea > 0.0 ? ConstraintOrientations::CounterClockwise : ConstraintOrientations::Clockwise;
}
std::optional<gp_Circ> getCircle(const Part::Geometry* geo)
{
    if (auto* asCirc = freecad_cast<const Part::GeomCircle*>(geo)) {
        auto loc = asCirc->getLocation();
        return gp_Circ(gp_Ax2(gp_Pnt(loc.x, loc.y, loc.z), gp_Dir(1, 0, 0), gp_Dir(0, 1, 0)), std::max(asCirc->getRadius(), 0.0));
    }

    if (auto* asArcOfCirc = freecad_cast<const Part::GeomArcOfCircle*>(geo)) {
        auto loc = asArcOfCirc->getLocation();
        return gp_Circ(gp_Ax2(gp_Pnt(loc.x, loc.y, loc.z), gp_Dir(1, 0, 0), gp_Dir(0, 1, 0)), std::max(asArcOfCirc->getRadius(), 0.0));
    }
    return std::nullopt;
}
const Part::Geometry* SketchObject::getGeometryOrWarn(int geoId) const
{
    if (geoId == GeoEnum::GeoUndef) {
        return nullptr;
    }

    const Part::Geometry* geo = getGeometry(geoId);
    if (!geo) {
        // Without the referenced geometry, the side a signed constraint has to be solved on can't
        // be determined, and the constraint keeps ConstraintOrientations::None. Don't let this be
        // invisible (which will look like everything worked, when it didn't). This is useful when
        // debugging old files that didn't reload correctly.
        FC_WARN("Cannot determine constraint orientation, geometry "
                << geoId << " is unavailable in " << getFullName());
    }
    return geo;
}

void SketchObject::setOrientationDistance(Constraint* constr)
{
    // Try to find the orientation of point-line distance
    if (constr->FirstPos != PointPos::none && constr->Second != GeoEnum::GeoUndef) {
        auto* geo1AsLine =
            freecad_cast<const Part::GeomLineSegment*>(getGeometryOrWarn(constr->Second));
        if (geo1AsLine) {
            constr->Orientation = ccw2d(geo1AsLine->getStartPoint(), geo1AsLine->getEndPoint(), getPoint(constr->First, constr->FirstPos));
        }
        return;
    }

    // Try to find the orientation of circle-circle distance or circle-line
    if (constr->FirstPos == PointPos::none && constr->SecondPos == PointPos::none && constr->Second != GeoEnum::GeoUndef) {
        const Part::Geometry* firGeo = getGeometryOrWarn(constr->First);
        const Part::Geometry* secGeo = getGeometryOrWarn(constr->Second);
        auto geo1AsCirc = getCircle(firGeo);
        auto geo2AsCirc = getCircle(secGeo);

        if (geo1AsCirc && geo2AsCirc) { // circle-circle distance

            // If one of the circles is completely within the other, we will say that
            // it is internal, if they are not within each other orcompletly intersect we won't
            // make a call

            double centerDistance = geo1AsCirc->Location().Distance(geo2AsCirc->Location());

            auto circ1Radius = geo1AsCirc->Radius();
            auto circ2Radius = geo2AsCirc->Radius();
            if (centerDistance + circ1Radius < circ2Radius) {
                constr->Orientation = ConstraintOrientations::Internal; // Circ1 is within circ2
            } else if (centerDistance + circ2Radius < circ1Radius) {
                constr->Orientation = ConstraintOrientations::External; // Circ2 is within circ1
            }
            return;
        }

        auto* geo2AsLine = freecad_cast<const Part::GeomLineSegment*>(secGeo);
        if (geo1AsCirc && geo2AsLine) { // circle-line distance
            Base::Vector3d circCenter(geo1AsCirc->Location().X(), geo1AsCirc->Location().Y(), geo1AsCirc->Location().Z());
            bool internal = circCenter.DistanceToLine(geo2AsLine->getStartPoint(), geo2AsLine->getEndPoint()-geo2AsLine->getStartPoint()) < geo1AsCirc->Radius();
            auto ccw = ccw2d(geo2AsLine->getStartPoint(), geo2AsLine->getEndPoint(), circCenter);

            constr->Orientation = ccw | (internal ? ConstraintOrientations::Internal : ConstraintOrientations::External);
        }
    }
}
void SketchObject::setOrientationTangent(Constraint* constr)
{
    const Part::Geometry* firGeo = getGeometryOrWarn(constr->First);
    const Part::Geometry* secGeo = getGeometryOrWarn(constr->Second);

    auto impl = [&](const Part::Geometry* firGeo, const Part::Geometry* secGeo) -> bool {
        auto geo1AsCirc = getCircle(firGeo);
        auto* geo2AsLine = freecad_cast<const Part::GeomLineSegment*>(secGeo);

        if (!geo1AsCirc || !geo2AsLine) {
            return false;
        }

        Base::Vector3d circCenter(geo1AsCirc->Location().X(), geo1AsCirc->Location().Y(), geo1AsCirc->Location().Z());
        constr->Orientation = ccw2d(geo2AsLine->getStartPoint(), geo2AsLine->getEndPoint(), circCenter);
        return true;
    };

    // Tangent can be defined as line + [circle] or [circle] + line
    // so we test both
    if (impl(firGeo, secGeo)) {
        return;
    }
    if (impl(secGeo, firGeo)) {
        return;
    }
}
void SketchObject::reorientConstraintsOnReversedGeometry(const std::set<int>& reversedGeoIds)
{
    if (reversedGeoIds.empty()) {
        return;
    }

    auto constraints = Constraints.getValues();
    bool changed = false;

    for (auto& constr : constraints) {
        if (constr->Type != Distance && constr->Type != Tangent) {
            continue;
        }

        bool referencesReversed = false;
        for (int index = 0; constr->hasElement(index); ++index) {
            if (reversedGeoIds.count(constr->getElement(index).GeoId) > 0) {
                referencesReversed = true;
                break;
            }
        }

        if (!referencesReversed) {
            continue;
        }

        // The line turned around underneath the constraint, so the side it recorded no longer
        // describes where the geometry actually is. Read the side back out of the geometry rather
        // than inverting the flag, so that the sketch stays where the user left it.
        setOrientation(constr, true);
        changed = true;
    }

    if (changed) {
        Constraints.setValues(std::move(constraints));
    }
}

bool SketchObject::invertSignedSide(Constraint* constr)
{
    const bool ccw = constr->Orientation.testFlag(ConstraintOrientations::CounterClockwise);
    const bool cw = constr->Orientation.testFlag(ConstraintOrientations::Clockwise);
    bool external = false;
    for (std::size_t i = 0; constr->hasElement(i); ++i) {
        const int geoId = constr->getElement(i).GeoId;
        external = external || (geoId <= GeoEnum::RefExt && geoId != GeoEnum::GeoUndef);
    }
    if ((constr->Type == Distance || constr->Type == Tangent) && ccw != cw && external) {
        constr->Orientation.setFlag(ConstraintOrientations::CounterClockwise, cw);
        constr->Orientation.setFlag(ConstraintOrientations::Clockwise, ccw);
        return true;
    }
    return false;
}

namespace
{
// The line a signed constraint's side is read against (setOrientationDistance and
// setOrientationTangent): a Distance's Second, the line of a line-circle Tangent
int sideLineOf(const Sketcher::SketchObject& sketch, const Sketcher::Constraint& constr)
{
    using namespace Sketcher;
    auto isLine = [&sketch](int geoId) {
        return geoId != GeoEnum::GeoUndef
            && freecad_cast<const Part::GeomLineSegment*>(sketch.getGeometry(geoId)) != nullptr;
    };
    if (constr.Type == Sketcher::Distance) {
        return constr.Second;
    }
    if (constr.Type == Sketcher::Tangent) {
        if (isLine(constr.Second) && !isLine(constr.First)) {
            return constr.Second;
        }
        if (isLine(constr.First) && !isLine(constr.Second)) {
            return constr.First;
        }
    }
    return GeoEnum::GeoUndef;
}

// that line when it is an external one, else GeoUndef
int externalSideLineOf(const Sketcher::SketchObject& sketch, const Sketcher::Constraint& constr)
{
    using namespace Sketcher;
    const int line = sideLineOf(sketch, constr);
    return line <= GeoEnum::RefExt && line != GeoEnum::GeoUndef
            && freecad_cast<const Part::GeomLineSegment*>(sketch.getGeometry(line))
        ? line
        : GeoEnum::GeoUndef;
}

// +1 or -1 for a side read against a line, 0 for none
int signOf(Sketcher::ConstraintOrientation side)
{
    using Sketcher::ConstraintOrientations;
    return static_cast<int>(side.testFlag(ConstraintOrientations::CounterClockwise))
        - static_cast<int>(side.testFlag(ConstraintOrientations::Clockwise));
}
}  // namespace

bool SketchObject::isSideBack(const Constraint& constr) const
{
    const int geoId = externalSideLineOf(*this, constr);
    if (geoId == GeoEnum::GeoUndef || !constr.turned.from) {
        return false;
    }
    const auto* line = freecad_cast<const Part::GeomLineSegment*>(getGeometry(geoId));
    return signOf(constr.Orientation) == signOf(constr.turned.from->side)
        && runsAsBefore(line->getEndPoint() - line->getStartPoint(), constr.turned.from->first);
}

std::string SketchObject::turnedSideNotes() const
{
    std::set<int> lines;
    std::set<int> left;
    for (const Constraint* constr : Constraints.getValues()) {
        const int geoId = externalSideLineOf(*this, *constr);
        if (constr->turned.isSet && constr->isActive && geoId != GeoEnum::GeoUndef
            && !isSideBack(*constr)) {
            (constr->turned.left ? left : lines).insert(-geoId - 2);
        }
    }
    std::string notes;
    for (int line : lines) {
        notes += "ExternalEdge" + std::to_string(line)
            + " turned past 90 degrees or was re-made reversed inside its source; the sides of the "
              "constraints on it were read again from the sketch's place: check them\n";
    }
    for (int line : left) {
        notes += "ExternalEdge" + std::to_string(line)
            + " may have turned over with its source, which also changed; the constraints on it stay on "
              "the side they were: check them\n";
    }
    return notes;
}

void SketchObject::orientConstraintsAfterRebuild(const std::set<int>& reversedGeoIds,
                                                 const std::map<std::string, bool>& decided,
                                                 const std::set<int>& decidedReversed,
                                                 bool turnedOver,
                                                 const std::map<int, Base::Vector3d>& unsureLines,
                                                 const std::set<int>& leftBehind)
{
    const auto& externals = ExternalGeo.getValues();
    auto refOf = [&externals](int geoId) -> const std::string* {
        const auto index = static_cast<std::size_t>(-geoId - 1);
        if (index >= externals.size()) {
            return nullptr;
        }
        return &ExternalGeometryFacade::getFacade(externals[index])->getRef();
    };

    std::vector<Constraint*> constraints;
    bool changed = false;
    for (const Constraint* original : Constraints.getValues()) {
        Constraint* constr = original->clone();
        constraints.push_back(constr);
        if (constr->Type != Distance && constr->Type != Tangent) {
            continue;
        }
        const bool ccw = constr->Orientation.testFlag(ConstraintOrientations::CounterClockwise);
        const bool cw = constr->Orientation.testFlag(ConstraintOrientations::Clockwise);
        // decided: every external it references is in a link with a prediction, and they agree
        bool any = false;
        bool allDecided = true;
        bool reflected = false;
        bool referencesReversed = false;
        bool touchesDecided = false;
        for (int index = 0; constr->hasElement(index); ++index) {
            const int geoId = constr->getElement(index).GeoId;
            referencesReversed = referencesReversed || reversedGeoIds.count(geoId) > 0;
            if (geoId > GeoEnum::RefExt || geoId == GeoEnum::GeoUndef) {
                continue;
            }
            const std::string* ref = refOf(geoId);
            auto it = ref ? decided.find(*ref) : decided.end();
            touchesDecided = touchesDecided || it != decided.end();
            if (it == decided.end() || (any && it->second != reflected)) {
                allDecided = false;
                continue;
            }
            reflected = it->second;
            any = true;
        }
        if (!any) {
            allDecided = false;
        }
        // under a reflection the side follows the move only when its line moved with the link:
        // a side on the sketch's own line (or no single line) is left to today's rule
        const int sideLine = sideLineOf(*this, *constr);
        const bool sideLineMoved = sideLine <= GeoEnum::RefExt && sideLine != GeoEnum::GeoUndef;
        if (allDecided && ccw != cw && (!reflected || sideLineMoved)) {
            const bool invert = reflected != (decidedReversed.count(sideLine) > 0);
            if (invert) {
                constr->Orientation.setFlag(ConstraintOrientations::CounterClockwise, cw);
                constr->Orientation.setFlag(ConstraintOrientations::Clockwise, ccw);
                changed = true;
            }
            continue;
        }
        // today's result: the turn-over inversion, then the re-read, which is absolute. A side
        // written so may be the wrong one, and a signed side left so on a decided link (links
        // that disagree) is no longer vouched for: the links it touches lose their trust
        const ConstraintOrientation drawnSide = constr->Orientation;
        const auto sideBefore = constr->Orientation.toUnderlyingType();
        bool wrote = ccw != cw && touchesDecided;
        if (turnedOver && invertSignedSide(constr)) {
            changed = true;
            wrote = true;
        }
        if (referencesReversed) {
            setOrientation(constr, true);
            changed = true;
            wrote = wrote || ccw != cw || constr->Orientation.toUnderlyingType() != sideBefore;
            // one marked before keeps what it was before its first turn
            const auto unsure = unsureLines.find(externalSideLineOf(*this, *constr));
            if (unsure != unsureLines.end() && !constr->turned.isSet && signOf(constr->Orientation) != 0) {
                constr->turned.isSet = true;
                constr->turned.from = TurnedMark::Before {unsure->second, Base::Vector3d(), drawnSide};
            }
            else if (unsure != unsureLines.end()) {
                constr->turned.left = false;  // (ops#1574: read again, so it is no longer the side it was)
            }
        }
        if (wrote) {
            distrustLinksOf(*constr);
        }
        // FreeCAD-CH (ops#1574): its line's source turned over, and nothing above moved the side along.
        // The source turned over again has it right
        const int line = externalSideLineOf(*this, *constr);
        if (leftBehind.contains(line) && signOf(constr->Orientation) != 0
            && constr->Orientation.toUnderlyingType() == sideBefore) {
            if (constr->turned.left) {
                constr->turned = TurnedMark();
                changed = true;
            }
            else if (!constr->turned.isSet) {
                constr->turned.isSet = true;
                constr->turned.left = true;
                changed = true;
            }
        }
    }
    if (changed) {
        Constraints.setValues(std::move(constraints));
    }
    else {
        for (Constraint* copy : constraints) {
            delete copy;
        }
    }
}

void SketchObject::distrustLinksOf(const Constraint& constr)
{
    const auto& externals = ExternalGeo.getValues();
    for (int index = 0; constr.hasElement(index); ++index) {
        const int geoId = constr.getElement(index).GeoId;
        if (geoId > GeoEnum::RefExt || geoId == GeoEnum::GeoUndef) {
            continue;
        }
        const auto ext = static_cast<std::size_t>(-geoId - 1);
        if (ext < externals.size()) {
            trustedExternalIds.erase(GeometryFacade::getId(externals[ext]));
        }
    }
}

std::vector<std::pair<int, const Constraint*>>
SketchObject::signedConstraintsOf(const std::string& ref) const
{
    const auto& externals = ExternalGeo.getValues();
    std::vector<std::pair<int, const Constraint*>> found;
    int at = -1;
    for (const Constraint* constr : Constraints.getValues()) {
        ++at;
        if (constr->Type != Distance && constr->Type != Tangent) {
            continue;
        }
        for (int index = 0; constr->hasElement(index); ++index) {
            const int geoId = constr->getElement(index).GeoId;
            if (geoId > GeoEnum::RefExt || geoId == GeoEnum::GeoUndef) {
                continue;
            }
            const auto ext = static_cast<std::size_t>(-geoId - 1);
            if (ext < externals.size()
                && ExternalGeometryFacade::getFacade(externals[ext])->getRef() == ref) {
                found.emplace_back(at, constr);
                break;
            }
        }
    }
    return found;
}

std::vector<std::pair<int, int>>
SketchObject::signedSidesOf(const std::string& ref) const
{
    std::vector<std::pair<int, int>> sides;
    for (const auto& [at, constr] : signedConstraintsOf(ref)) {
        sides.emplace_back(at, static_cast<int>(constr->Orientation.toUnderlyingType()));
    }
    std::sort(sides.begin(), sides.end());
    return sides;
}

std::vector<std::pair<std::string, int>>
SketchObject::signedSideTagsOf(const std::string& ref) const
{
    std::vector<std::pair<std::string, int>> sides;
    for (const auto& [at, constr] : signedConstraintsOf(ref)) {
        sides.emplace_back(sideTagOf(*constr),
                           static_cast<int>(constr->Orientation.toUnderlyingType()));
    }
    std::sort(sides.begin(), sides.end());
    return sides;
}

// FreeCAD-CH (ops#1455 option B): this text is part of ExternalLineage's format (its version,
// lineageVersion in SketchObjectExternal.cpp): change it only with the version
std::string SketchObject::sideTagOf(const Constraint& constr) const
{
    std::string key = std::to_string(static_cast<int>(constr.Type));
    for (std::size_t index = 0; constr.hasElement(index); ++index) {
        const auto element = constr.getElement(index);
        // by geometry Id (i: the sketch's, e: an external), which a deletion does not shift;
        // a: the sketch's axes; u: none
        std::string id;
        if (element.GeoId == GeoEnum::GeoUndef) {
            id = "u";
        }
        else if (element.GeoId < 0 && element.GeoId > GeoEnum::RefExt) {
            id = "a" + std::to_string(element.GeoId);
        }
        else if (const Part::Geometry* geo = getGeometry(element.GeoId)) {
            id = (element.GeoId >= 0 ? "i" : "e") + std::to_string(GeometryFacade::getId(geo));
        }
        else {
            id = "?" + std::to_string(element.GeoId);
        }
        key += " " + id + "," + std::to_string(static_cast<int>(element.Pos));
    }
    return key;
}

void SketchObject::setOrientation(Constraint* constr, bool reset)
{
    if (!reset && !constr->Orientation.testFlag(ConstraintOrientations::None)) {
        return;
    }

    if (constr->Type == Distance) {
        setOrientationDistance(constr);
    } else if (constr->Type == Tangent) {
        setOrientationTangent(constr);
    }
}
std::unique_ptr<Constraint>
SketchObject::getConstraintAfterDeletingGeo(const Constraint* constr,
                                            const int deletedGeoId) const
{
    if (!constr) {
        return nullptr;
    }

    // TODO: While this is not incorrect, it recreates all constraints regardless of whether or not we need to.
    auto newConstr = std::unique_ptr<Constraint>(constr->clone());

    changeConstraintAfterDeletingGeo(newConstr.get(), deletedGeoId);

    if (newConstr->Type == ConstraintType::None) {
        return nullptr;
    }

    return newConstr;
}

void SketchObject::changeConstraintAfterDeletingGeo(Constraint* constr,
                                                    const int deletedGeoId) const
{
    if (!constr) {
        return;
    }

    // FreeCAD-CH (Onshape's sketch patterns, GA3-28b): a deleted copy empties its slot, which
    // stays empty; a deleted seed, pivot or direction line removes the pattern (the copies stay,
    // free, as the mirror's). A malformed record goes as any constraint on the geometry.
    if (auto record = PatternRecord::read(*constr)) {
        if (deletedGeoId < 0) {
            return;  // an external: the record names the sketch's own geometry only
        }
        if (std::ranges::find(record->seeds, deletedGeoId) != record->seeds.end()
            || record->pivot == deletedGeoId || record->direction1 == deletedGeoId
            || record->direction2 == deletedGeoId) {
            constr->Type = ConstraintType::None;
            return;
        }
        auto renumbered = [deletedGeoId](int geoId) {
            if (geoId == deletedGeoId) {
                return int(GeoEnum::GeoUndef);
            }
            return geoId > deletedGeoId ? geoId - 1 : geoId;
        };
        for (int& seed : record->seeds) {
            seed = renumbered(seed);
        }
        for (int* owned : {&record->pivot, &record->direction1, &record->direction2}) {
            *owned = renumbered(*owned);
        }
        for (auto& [slot, copy] : record->instances) {
            copy = renumbered(copy);
        }
        record->write(*constr);
        return;
    }

    for (int i = 0; constr->hasElement(i); ++i) {
        if (constr->getGeoId(i) == deletedGeoId){
            constr->Type = ConstraintType::None;
            return;
        }
    }

    // legacy to make sure we're not missing something...
    if (constr->involvesGeoId(deletedGeoId)) {
        constr->Type = ConstraintType::None;
        return;
    }

    int step = 1;
    std::function<bool (const int&)> needsUpdate = [&deletedGeoId](const int& givenId) -> bool {
        return givenId > deletedGeoId;
    };
    if (deletedGeoId < 0) {
        step = -1;
        needsUpdate = [&deletedGeoId](const int& givenId) -> bool {
            return givenId < deletedGeoId && givenId != GeoEnum::GeoUndef;
        };
    }

    for (int i = 0; constr->hasElement(i); ++i) {
        if (needsUpdate(constr->getGeoId(i))) {
            constr->setGeoId(i, constr->getGeoId(i) - step);
        }
    }
}

// clang-format on
std::optional<size_t> findPieceContainingPoint(
    const SketchObject* obj,
    const Part::Geometry* geo,
    const Base::Vector3d& point,
    const std::vector<int>& newIds,
    const std::vector<const Part::Geometry*>& newGeos
)
{
    double conParam;
    auto* geoAsCurve = static_cast<const Part::GeomCurve*>(geo);
    geoAsCurve->closestParameter(point, conParam);
    // Choose based on where the closest point lies
    // If it's not there, just leave this constraint out
    for (size_t i = 0; i < newIds.size(); ++i) {
        double newGeoFirstParam = static_cast<const Part::GeomCurve*>(newGeos[i])->getFirstParameter();
        double newGeoLastParam = static_cast<const Part::GeomCurve*>(newGeos[i])->getLastParameter();
        // For periodic curves the point may need a full revolution
        if ((newGeoFirstParam - conParam) > Precision::PApproximation() && obj->isClosedCurve(geo)) {
            conParam += (geoAsCurve->getLastParameter() - geoAsCurve->getFirstParameter());
        }
        if ((newGeoFirstParam - conParam) <= Precision::PApproximation()
            && (conParam - newGeoLastParam) <= Precision::PApproximation()) {
            return i;
        }
    }
    return std::nullopt;
}

// FreeCAD-CH (ops#656): the pieces of a line or of a conic share their carrier (the infinite line, the
// full circle or ellipse): Trim and Split tie them (collinear, or the same centre and radii), and the
// solver measures curve-level constraints (point on object, distances, tangency) on the carrier. A
// constraint on such a curve can go to any piece and keeps measuring the same thing.
static bool piecesShareCarrier(const Part::Geometry* geo)
{
    // Only the curves whose pieces are tied: parabolas and hyperbolas aren't (yet).
    return geo->is<Part::GeomLineSegment>() || geo->isDerivedFrom<Part::GeomCircle>()
        || geo->isDerivedFrom<Part::GeomArcOfCircle>() || geo->isDerivedFrom<Part::GeomEllipse>()
        || geo->isDerivedFrom<Part::GeomArcOfEllipse>();
}

// FreeCAD-CH (ops#656): the piece that holds `point`'s projection onto the old curve, or else the piece
// with an end nearest to that projection (the point lies on the part a Trim removed).
static size_t nearestPiece(
    const SketchObject* obj,
    const Part::Geometry* geo,
    const Base::Vector3d& point,
    const std::vector<int>& newIds,
    const std::vector<const Part::Geometry*>& newGeos
)
{
    if (auto idx = findPieceContainingPoint(obj, geo, point, newIds, newGeos)) {
        return idx.value();
    }
    auto* geoAsCurve = static_cast<const Part::GeomCurve*>(geo);
    double param {};
    geoAsCurve->closestParameter(point, param);
    const Base::Vector3d onCurve = geoAsCurve->pointAtParameter(param);
    size_t best = 0;
    double bestDistance = std::numeric_limits<double>::max();
    for (size_t i = 0; i < newGeos.size(); ++i) {
        auto* piece = static_cast<const Part::GeomCurve*>(newGeos[i]);
        for (const auto& end :
             {piece->pointAtParameter(piece->getFirstParameter()),
              piece->pointAtParameter(piece->getLastParameter())}) {
            const double d = (end - onCurve).Length();
            if (d < bestDistance) {
                bestDistance = d;
                best = i;
            }
        }
    }
    return best;
}

bool SketchObject::deriveConstraintsForPieces(
    const int oldId,
    const std::vector<int>& newIds,
    const Constraint* con,
    std::vector<Constraint*>& newConstraints,
    const bool assumeTangency
) const
{
    std::vector<const Part::Geometry*> newGeos;
    for (auto& newId : newIds) {
        newGeos.push_back(getGeometry(newId));
    }

    return deriveConstraintsForPieces(oldId, newIds, newGeos, con, newConstraints, assumeTangency);
}

bool SketchObject::deriveConstraintsForPieces(
    const int oldId,
    const std::vector<int>& newIds,
    const std::vector<const Part::Geometry*>& newGeos,
    const Constraint* con,
    std::vector<Constraint*>& newConstraints,
    const bool assumeTangency
) const
{
    const Part::Geometry* geo = getGeometry(oldId);
    const GeoElementId conGeoElementId = con->getElement(0);
    int conId = conGeoElementId.GeoId;
    PointPos conPos = conGeoElementId.Pos;
    if (conId == oldId) {
        const GeoElementId second = con->getElement(1);
        conId = second.GeoId;
        conPos = second.Pos;
    }

    bool newGeosLikelyNotCreated = std::ranges::find(newGeos, nullptr) != newGeos.end();

    bool transferToAll = false;
    switch (con->Type) {
        case Horizontal:
        case Vertical:
        case Parallel: {
            transferToAll = geo->is<Part::GeomLineSegment>();
        } break;
        case Tangent:
        case Perpendicular: {
            if (!assumeTangency && geo->is<Part::GeomLineSegment>()) {
                transferToAll = true;
                break;
            }

            // we assume the parts are forced to be tangential, so we only need to apply it to the
            // ones intersecting
            const Part::Geometry* conGeo = getGeometry(conId);
            if (!(conGeo && conGeo->isDerivedFrom<Part::GeomCurve>())) {
                return false;
            }

            // no use going forward if newGeos aren't ready
            if (newGeosLikelyNotCreated) {
                break;
            }

            // For now: just transfer to the first intersection
            // TODO: Actually check that there was perpendicularity earlier
            for (size_t i = 0; i < newIds.size(); ++i) {
                // by coincident or point on object constraint
                const auto& constraints = this->Constraints.getValues();

                const bool coincidentConstrFound = std::find_if(
                                                       constraints.begin(),
                                                       constraints.end(),
                                                       [&](const auto* constraint) {
                                                           return constraint->Type == Coincident
                                                               && constraint->involvesGeoId(newIds[i])
                                                               && constraint->involvesGeoId(conId);
                                                       }
                                                   )
                    != constraints.end();

                // by curve intersection
                bool intersects = false;
                if (!coincidentConstrFound) {
                    std::vector<std::pair<Base::Vector3d, Base::Vector3d>> intersections;
                    intersects
                        = static_cast<const Part::GeomCurve*>(newGeos[i])
                              ->intersect(static_cast<const Part::GeomCurve*>(conGeo), intersections);
                }

                if (coincidentConstrFound || intersects) {
                    Constraint* trans = con->copy();
                    trans->substituteIndex(oldId, newIds[i]);
                    newConstraints.push_back(trans);
                    return true;
                }
            }
            // FreeCAD-CH (ops#656): a tangency that touches none of the pieces (the touching point was
            // on the removed part, or the intersection of tangent curves isn't found numerically)
            // still holds on the carrier the pieces share: keep it on the first piece, don't drop it.
            if (piecesShareCarrier(geo) && con->FirstPos == PointPos::none
                && con->SecondPos == PointPos::none) {
                Constraint* trans = con->copy();
                trans->substituteIndex(oldId, newIds.front());
                newConstraints.push_back(trans);
                return true;
            }
        } break;
        case Angle: {
            const auto [thirdGeo, thirdPos] = con->getElement(2);
            if (thirdGeo == oldId) {
                // TODO: transfer to a coincident point,
                // is it possible to do it somewhere else and avoid?
                std::vector<int> GeoIdList;
                std::vector<PointPos> PosIdList;
                getDirectlyCoincidentPoints(thirdGeo, thirdPos, GeoIdList, PosIdList);
                if (GeoIdList.size() <= 1) {
                    // TODO: Even in this case we can add a point
                    return false;
                }

                // transfer only to the curve that actually intersects
                Base::Vector3d point(getPoint(thirdGeo, thirdPos));
                std::optional<size_t> idx = findPieceContainingPoint(this, geo, point, newIds, newGeos);

                if (idx.has_value()) {
                    Constraint* trans = con->copy();
                    trans->substituteIndexAndPos(GeoIdList[0], PosIdList[0], GeoIdList[1], PosIdList[1]);
                    trans->substituteIndex(oldId, newIds[idx.value()]);
                    newConstraints.push_back(trans);
                    return true;
                }
            }
            else if (thirdGeo != GeoEnum::GeoUndef) {
                // Angle via point but the point won't change, can transfer to all or first
                // transfer only to the curve that actually intersects
                Base::Vector3d point(getPoint(thirdGeo, thirdPos));
                std::optional<size_t> idx = findPieceContainingPoint(this, geo, point, newIds, newGeos);

                if (idx.has_value()) {
                    Constraint* trans = con->copy();
                    trans->substituteIndex(oldId, newIds[idx.value()]);
                    newConstraints.push_back(trans);
                    return true;
                }
                // FreeCAD-CH (ops#1455): the point may lie on the part a cut removed, on the carrier
                if (piecesShareCarrier(geo)) {
                    Constraint* trans = con->copy();
                    trans->substituteIndex(oldId, newIds[nearestPiece(this, geo, point, newIds, newGeos)]);
                    newConstraints.push_back(trans);
                    return true;
                }
                break;
            }
            else if (std::ranges::any_of(newGeos, [](const Part::Geometry* geo) {
                         return !geo->is<Part::GeomLineSegment>();
                     })) {
                // Angle without a specific point is only supported when _all_ geometries are lines.
                // If the original was a line, we may reach this point, for example, when converting
                // it to NURBS.

                // NOTE: We may decide to change this logic in the future. Follows
                // `Sketch::addConstraint`.
                return false;
            }
            else {
                // Straight up angle, can transfer to all or first
                transferToAll = true;
                break;
            }
        } break;
        case Distance:
        case DistanceX:
        case DistanceY:
        case Coincident:
        case PointOnObject: {
            if (con->FirstPos == PointPos::none && con->SecondPos == PointPos::none) {
                if (con->Second != GeoEnum::GeoUndef) {
                    // FreeCAD-CH (ops#656, report 27): a dimension between two whole curves (a
                    // concentric offset, a circle-to-line distance) stays one between whole curves,
                    // on one piece: the pieces share the carrier the solver measures on. It used to
                    // become "first piece's start to last piece's end", a different dimension.
                    if (!piecesShareCarrier(geo)) {
                        return false;
                    }
                    Constraint* trans = con->copy();
                    trans->substituteIndex(oldId, newIds.front());
                    newConstraints.push_back(trans);
                    return true;
                }
                if (newIds.size() > 1) {
                    // A curve's own length. For a line, the length between the outer ends of its
                    // pieces is still the old line's length. An arc's length has no equivalent on its
                    // pieces: drop it, visibly, rather than turn it into a chord.
                    if (!geo->is<Part::GeomLineSegment>()) {
                        return false;
                    }
                    Constraint* dist = con->copy();
                    dist->First = newIds.front();
                    dist->FirstPos = PointPos::start;
                    dist->Second = newIds.back();
                    dist->SecondPos = PointPos::end;
                    newConstraints.push_back(dist);
                    return true;
                }
            }

            if (conId == GeoEnum::GeoUndef || newGeosLikelyNotCreated) {
                // nothing further to do
                return false;
            }

            Base::Vector3d conPoint(getPoint(conId, conPos));
            if (piecesShareCarrier(geo)) {
                // FreeCAD-CH (ops#656): a point on (or a distance to) a line or conic holds on the
                // carrier: keep it on the piece nearest the point, even when the point lies on the
                // part a Trim removed, instead of letting the point come loose.
                Constraint* trans = con->copy();
                trans->First = conId;
                trans->FirstPos = conPos;
                trans->Second = newIds[nearestPiece(this, geo, conPoint, newIds, newGeos)];
                trans->SecondPos = PointPos::none;
                newConstraints.push_back(trans);
                return true;
            }
            double conParam;
            auto* geoAsCurve = static_cast<const Part::GeomCurve*>(geo);
            geoAsCurve->closestParameter(conPoint, conParam);
            // Choose based on where the closest point lies
            // If it's not there, just leave this constraint out
            for (size_t i = 0; i < newIds.size(); ++i) {
                double newGeoFirstParam
                    = static_cast<const Part::GeomCurve*>(newGeos[i])->getFirstParameter();
                double newGeoLastParam
                    = static_cast<const Part::GeomCurve*>(newGeos[i])->getLastParameter();
                // For periodic curves the point may need a full revolution
                if ((newGeoFirstParam - conParam) > Precision::PApproximation()
                    && isClosedCurve(geo)) {
                    conParam += (geoAsCurve->getLastParameter() - geoAsCurve->getFirstParameter());
                }
                if ((newGeoFirstParam - conParam) <= Precision::PApproximation()
                    && (conParam - newGeoLastParam) <= Precision::PApproximation()) {
                    Constraint* trans = con->copy();
                    trans->First = conId;
                    trans->FirstPos = conPos;
                    trans->Second = newIds[i];
                    trans->SecondPos = PointPos::none;
                    newConstraints.push_back(trans);
                    return true;
                }
            }
        } break;
        case Radius:
        case Diameter:
        case Equal: {
            // Only transfer to one of them (arbitrarily chosen here as the first) and only if the
            // curve is a conic or its arc
            // TODO: Some equalities may be transferred, using something along the lines of
            // `getDirectlyCoincidentPoints`
            if (geo->isDerivedFrom<Part::GeomConic>() || geo->isDerivedFrom<Part::GeomArcOfConic>()) {
                Constraint* trans = con->copy();
                trans->substituteIndex(oldId, newIds.front());
                newConstraints.push_back(trans);
                return true;  // FreeCAD-CH (ops#656): carried, not released
            }
        } break;
        case Block: {
            // FreeCAD-CH (ops#656): a Blocked curve's pieces stay Blocked (they used to come loose).
            // Each piece needs its own Block: the ties between the pieces don't fix them.
            for (auto& newId : newIds) {
                Constraint* trans = con->copy();
                trans->substituteIndex(oldId, newId);
                newConstraints.push_back(trans);
            }
            return true;
        }
        case Symmetric: {
            // FreeCAD-CH (ops#656): two points symmetric about a line that is cut stay symmetric
            // about its carrier (the pieces of a line are collinear).
            const auto [thirdGeo, thirdPos] = con->getElement(2);
            if (thirdGeo == oldId && thirdPos == PointPos::none && geo->is<Part::GeomLineSegment>()
                && con->getElement(0).GeoId != oldId && con->getElement(1).GeoId != oldId) {
                Constraint* trans = con->copy();
                trans->substituteIndex(oldId, newIds.front());
                newConstraints.push_back(trans);
                return true;
            }
        } break;
        default:
            // Release other constraints
            break;
    }

    if (!transferToAll) {
        return false;
    }

    if (assumeTangency) {
        // because the geometries are tangential, we can apply the constraint only to the first one
        // and the rest will follow
        Constraint* trans = con->copy();
        trans->substituteIndex(oldId, newIds[0]);
        newConstraints.push_back(trans);
    }
    else {
        for (auto& newId : newIds) {
            Constraint* trans = con->copy();
            trans->substituteIndex(oldId, newId);
            newConstraints.push_back(trans);
        }
    }

    return true;
}
// clang-format off

int SketchObject::removeAxesAlignment(const std::vector<int>& geoIdList)
{
    if (geoIdList.empty()) {
        return 0;
    }

    Base::StateLocker lock(managedoperation, true);
    if (refusesEditOfConstraints()) {  // FreeCAD-CH (ops#1525)
        return -1;
    }

    const std::vector<Constraint*>& currentConstraints = this->Constraints.getValues();
    std::vector<Constraint*> newConstraints;
    newConstraints.reserve(currentConstraints.size());

    bool changed = false;

    // Track reference geometry for converting multiple H/V constraints into Parallel constraints.
    // Maps ConstraintType (H or V) -> Geometry ID.
    std::map<Sketcher::ConstraintType, int> referenceGeoIds = {
        {Sketcher::Horizontal, GeoEnum::GeoUndef},
        {Sketcher::Vertical,   GeoEnum::GeoUndef}
    };

    for (Constraint* constr : currentConstraints) {
        bool involvesSelection = false;
        for (const auto& geoid : geoIdList) {
            if (constr->involvesGeoId(geoid)) {
                involvesSelection = true;
                break; // Found a match, no need to check other IDs for this constraint
            }
        }

        // If the constraint is not touched by our selection, keep it as is.
        if (!involvesSelection) {
            newConstraints.push_back(constr);
            continue;
        }

        // Processing the constraint based on type
        switch (constr->Type) {
        case Sketcher::Horizontal:
        case Sketcher::Vertical: {
            // Only remove alignment for Lines (PointPos::none), not individual points
            if (constr->FirstPos == Sketcher::PointPos::none &&
                constr->SecondPos == Sketcher::PointPos::none) {

                changed = true;

                // The first H/V constraint found acts as the "reference" and is effectively removed.
                // Subsequent H/V constraints are converted to be 'Parallel' to that first reference.
                if (referenceGeoIds[constr->Type] == GeoEnum::GeoUndef) {
                    referenceGeoIds[constr->Type] = constr->First;
                    // We do NOT add the constraint to newConstraints, effectively deleting it.
                }
                else {
                    // Convert to Parallel
                    Constraint* newConstr = new Constraint();
                    newConstr->Type = Sketcher::Parallel;
                    newConstr->First = referenceGeoIds[constr->Type];
                    newConstr->Second = constr->First;
                    newConstraints.push_back(newConstr);
                }
            }
            else {
                // If it's H/V on a specific point (not the whole line), keep it.
                newConstraints.push_back(constr);
            }
            break;
        }
        case Sketcher::Symmetric: {
            // Remove symmetry only if it is constrained relative to an Axis (H or V)
            bool isAxisSymmetry = (constr->Third == GeoEnum::HAxis || constr->Third == GeoEnum::VAxis);
            if (isAxisSymmetry && constr->ThirdPos == Sketcher::PointPos::none) {
                changed = true;
                // Delete constraint by not adding it to newConstraints
            }
            else {
                newConstraints.push_back(constr);
            }
            break;
        }
        case Sketcher::PointOnObject: {
            // Remove Point-on-Object only if constrained onto an Axis
            bool isOnAxis = (constr->Second == GeoEnum::HAxis || constr->Second == GeoEnum::VAxis);
            if (isOnAxis && constr->SecondPos == Sketcher::PointPos::none) {
                changed = true;
                // Delete constraint
            }
            else {
                newConstraints.push_back(constr);
            }
            break;
        }
        case Sketcher::DistanceX:
        case Sketcher::DistanceY: {
            changed = true;
            // Convert projected X/Y distance to standard Euclidean Distance
            // This preserves the length of the line while allowing it to rotate off-axis.
            Constraint* newConstr = constr->clone();
            newConstr->Type = Sketcher::Distance;
            newConstraints.push_back(newConstr);
            break;
        }
        default:
            // All other constraint types (e.g., Radius, Angle) are preserved unchanged
            newConstraints.push_back(constr);
            break;
        }
    }

    // If nothing was modified, return early to avoid triggering a sketch re-solve/update
    if (!changed) {
        return 0;
    }

    this->Constraints.setValues(newConstraints);
    return 0;
}
int SketchObject::getSingleScaleDefiningConstraint() const
{
    const std::vector<Constraint*>& vals = this->Constraints.getValues();

    int found = -1;
    for (size_t i = 0; i < vals.size(); ++i) {
        // An angle does not define scale
        if (vals[i]->isDimensional() && vals[i]->Type != Angle) {
            if (found != -1) { // More than one scale defining constraint
                return -1;
            }
            found = i;
        }
    }
    return found;
}

const std::vector<std::map<int, Sketcher::PointPos>> SketchObject::getCoincidenceGroups()
{
    // this function is different from getDirectlyCoincidentPoints in that:
    // - getDirectlyCoincidentPoints only considers direct coincidence (the points that are linked via a
    // single coincidence)
    // - this function provides an array of maps of points, each map containing the points that are
    // coincident by virtue
    //   of any number of interrelated coincidence constraints (if coincidence 1-2 and coincidence
    //   2-3, {1,2,3} are in that set)

    const std::vector<Sketcher::Constraint*>& vals = Constraints.getValues();

    std::vector<std::map<int, Sketcher::PointPos>> coincidenttree;
    // push the constraints
    for (const auto& constr : vals) {
        if (constr->Type != Sketcher::Coincident) {
            continue;
        }

        int firstpresentin = -1;
        int secondpresentin = -1;

        int i = 0;

        for (auto iti = coincidenttree.begin(); iti != coincidenttree.end(); ++iti, ++i) {
            // First
            std::map<int, Sketcher::PointPos>::const_iterator filiterator;
            filiterator = (*iti).find(constr->First);
            if (filiterator != (*iti).end() && constr->FirstPos == (*filiterator).second) {
                firstpresentin = i;
            }
            // Second
            filiterator = (*iti).find(constr->Second);
            if (filiterator != (*iti).end() && constr->SecondPos == (*filiterator).second) {
                secondpresentin = i;
            }
        }

        if (firstpresentin != -1 && secondpresentin != -1) {
            // we have to merge those sets into one
            coincidenttree[firstpresentin].insert(coincidenttree[secondpresentin].begin(),
                                                  coincidenttree[secondpresentin].end());
            coincidenttree.erase(coincidenttree.begin() + secondpresentin);
        }
        else if (firstpresentin == -1 && secondpresentin == -1) {
            // we do not have any of the values, so create a setCursor
            std::map<int, Sketcher::PointPos> tmp;
            tmp.insert(std::pair<int, Sketcher::PointPos>(constr->First, constr->FirstPos));
            tmp.insert(std::pair<int, Sketcher::PointPos>(constr->Second, constr->SecondPos));
            coincidenttree.push_back(std::move(tmp));
        }
        else if (firstpresentin != -1) {
            // add to existing group
            coincidenttree[firstpresentin].insert(
                std::pair<int, Sketcher::PointPos>(constr->Second, constr->SecondPos));
        }
        else {// secondpresentin != -1
            // add to existing group
            coincidenttree[secondpresentin].insert(
                std::pair<int, Sketcher::PointPos>(constr->First, constr->FirstPos));
        }
    }

    return coincidenttree;
}

void SketchObject::isCoincidentWithExternalGeometry(int GeoId, bool& start_external,
                                                    bool& mid_external, bool& end_external)
{
    start_external = false;
    mid_external = false;
    end_external = false;

    const std::vector<std::map<int, Sketcher::PointPos>> coincidenttree = getCoincidenceGroups();

    for (const auto& cGroup : coincidenttree) {
        const auto& geoId1iterator = cGroup.find(GeoId);
        if (geoId1iterator == cGroup.end()) {
            continue;
        }

        if (cGroup.begin()->first >= 0) {
            continue;
        }

        // `GeoId` is in this set and the first key in this ordered element key is external
        if (geoId1iterator->second == Sketcher::PointPos::start)
            start_external = true;
        else if (geoId1iterator->second == Sketcher::PointPos::mid)
            mid_external = true;
        else if (geoId1iterator->second == Sketcher::PointPos::end)
            end_external = true;
    }
}

const std::map<int, Sketcher::PointPos> SketchObject::getAllCoincidentPoints(int GeoId,
                                                                             PointPos PosId)
{
    const std::vector<std::map<int, Sketcher::PointPos>> coincidenttree = getCoincidenceGroups();

    for (const auto& cGroup : coincidenttree) {
        std::map<int, Sketcher::PointPos>::const_iterator geoId1iterator;

        geoId1iterator = cGroup.find(GeoId);

        if (geoId1iterator != cGroup.end()) {
            // If GeoId is in this set

            if (geoId1iterator->second == PosId)// and posId matches
                return cGroup;
        }
    }

    std::map<int, Sketcher::PointPos> empty;

    return empty;
}


void SketchObject::getDirectlyCoincidentPoints(int GeoId, PointPos PosId,
                                               std::vector<int>& GeoIdList,
                                               std::vector<PointPos>& PosIdList) const
{
    const std::vector<Constraint*>& constraints = this->Constraints.getValues();

    GeoIdList.clear();
    PosIdList.clear();
    GeoIdList.push_back(GeoId);
    PosIdList.push_back(PosId);
    for (const auto& constr : constraints) {
        if (constr->Type == Sketcher::Coincident) {
            if (constr->First == GeoId && constr->FirstPos == PosId) {
                GeoIdList.push_back(constr->Second);
                PosIdList.push_back(constr->SecondPos);
            }
            else if (constr->Second == GeoId && constr->SecondPos == PosId) {
                GeoIdList.push_back(constr->First);
                PosIdList.push_back(constr->FirstPos);
            }
        }
        if (constr->Type == Sketcher::Tangent) {
            if (constr->First == GeoId && constr->FirstPos == PosId &&
                (constr->SecondPos == Sketcher::PointPos::start ||
                 constr->SecondPos == Sketcher::PointPos::end)) {
                GeoIdList.push_back(constr->Second);
                PosIdList.push_back(constr->SecondPos);
            }
            if (constr->Second == GeoId && constr->SecondPos == PosId &&
                (constr->FirstPos == Sketcher::PointPos::start ||
                 constr->FirstPos == Sketcher::PointPos::end)) {
                GeoIdList.push_back(constr->First);
                PosIdList.push_back(constr->FirstPos);
            }
        }
    }
    if (GeoIdList.size() == 1) {
        GeoIdList.clear();
        PosIdList.clear();
    }
}

void SketchObject::getDirectlyCoincidentPoints(int VertexId, std::vector<int>& GeoIdList,
                                               std::vector<PointPos>& PosIdList) const
{
    int GeoId;
    PointPos PosId;
    getGeoVertexIndex(VertexId, GeoId, PosId);
    getDirectlyCoincidentPoints(GeoId, PosId, GeoIdList, PosIdList);
}

void SketchObject::getDirectlyCoincidentPoints(
    const int GeoId1,
    const int GeoId2,
    std::vector<int>& GeoIds3,
    std::vector<PointPos>& PosIds3
) const
{
    std::vector<int> constraints;
    getConstraintIndices(GeoId1, constraints);

    for (auto idx : constraints) {
        const auto* con = Constraints.getValues()[idx];

        if (!con->involvesGeoId(GeoId2)) {
            continue;
        }

        if (con->Type == Sketcher::ConstraintType::Coincident) {
            if (con->getElement(0).GeoId == GeoId1) {
                GeoIds3.push_back(con->getElement(0).GeoId);
                PosIds3.push_back(con->getElement(0).Pos);
            }
            else {
                GeoIds3.push_back(con->getElement(1).GeoId);
                PosIds3.push_back(con->getElement(1).Pos);
            }
        }
    }
}

bool SketchObject::arePointsCoincident(int GeoId1, PointPos PosId1, int GeoId2, PointPos PosId2)
{
    if (GeoId1 == GeoId2 && PosId1 == PosId2)
        return true;

    const std::vector<std::map<int, Sketcher::PointPos>> coincidenttree = getCoincidenceGroups();

    for (const auto& cGroup : coincidenttree) {
        const auto& geoId1iterator = cGroup.find(GeoId1);

        if (geoId1iterator != cGroup.end()) {
            // If First is in this set
            const auto& geoId2iterator = cGroup.find(GeoId2);

            if (geoId2iterator != cGroup.end()) {
                // If Second is in this set
                if (geoId1iterator->second == PosId1 && geoId2iterator->second == PosId2)
                    return true;
            }
        }
    }

    return false;
}
bool SketchObject::hasBlockConstraint() const
{
    return std::ranges::any_of(Constraints.getValues(), [](auto& c) {
        return c->Type == Block;
    });
}

void SketchObject::getConstraintIndices(int GeoId, std::vector<int>& constraintList) const
{
    const std::vector<Constraint*>& constraints = this->Constraints.getValues();
    int i = 0;

    for (const auto& constr : constraints) {
        if (constr->involvesGeoId(GeoId)) {
            constraintList.push_back(i);
        }
        ++i;
    }
}

void SketchObject::appendConflictMsg(const std::vector<int>& conflicting, std::string& msg)
{
    appendConstraintsMsg(conflicting,
                         "Remove the following conflicting constraint:",
                         "Remove at least one of the following conflicting constraints:",
                         msg);
}

void SketchObject::appendRedundantMsg(const std::vector<int>& redundant, std::string& msg)
{
    appendConstraintsMsg(redundant,
                         "Remove the following redundant constraint:",
                         "Remove the following redundant constraints:",
                         msg);
}

void SketchObject::appendMalformedConstraintsMsg(const std::vector<int>& malformed,
                                                 std::string& msg)
{
    appendConstraintsMsg(malformed,
                         "Remove the following malformed constraint:",
                         "Remove the following malformed constraints:",
                         msg);
}

void SketchObject::appendConstraintsMsg(const std::vector<int>& vector,
                                        const std::string& singularmsg,
                                        const std::string& pluralmsg, std::string& msg)
{
    std::stringstream ss;
    if (msg.length() > 0)
        ss << msg;
    if (!vector.empty()) {
        ss << (vector.size() == 1 ? singularmsg : pluralmsg) << " " << vector[0];
        for (unsigned int i = 1; i < vector.size(); i++)
            ss << ", " << vector[i];
        ss << "\n";
    }
    msg = ss.str();
}

bool SketchObject::evaluateConstraint(const Constraint* constraint) const
{
    // if requireXXX,  GeoUndef is treated as an error. If not requireXXX,
    // GeoUndef is accepted. Index range checking is done on everything regardless.

    // constraints always require a First!!
    bool requireSecond = false;
    bool requireThird = false;

    switch (constraint->Type) {
        case Radius:
        case Diameter:
        case Weight:
        case Horizontal:
        case Vertical:
        case Distance:
        case DistanceX:
        case DistanceY:
        case Coincident:
        case Perpendicular:
        case Parallel:
        case Equal:
        case PointOnObject:
        case Angle:
        case Text:
            break;
        case Tangent:
        case Group:
        case Midpoint:
        case Pierce:
            requireSecond = true;
            break;
        case Symmetric:
        case SnellsLaw:
            requireSecond = true;
            requireThird = true;
            break;
        default:
            break;
    }

    int intGeoCount = getHighestCurveIndex() + 1;
    int extGeoCount = getExternalGeometryCount();

    // FreeCAD-CH (sketch patterns): a pattern's record names the sketch's own geometry only; its
    // empty slots and a missing second direction are GeoUndef
    if (constraint->Type == Pattern) {
        auto record = PatternRecord::read(*constraint);
        if (!record || !record->namesEachGeometryOnce()) {
            return false;
        }
        auto own = [intGeoCount](int geoId) { return geoId >= 0 && geoId < intGeoCount; };
        auto ownOrUndef = [&own](int geoId) { return geoId == GeoEnum::GeoUndef || own(geoId); };
        bool valid = std::ranges::all_of(record->seeds, own)
            && (record->kind == PatternRecord::Kind::Circular ? own(record->pivot)
                                                               : own(record->direction1)
                     && ownOrUndef(record->direction2));
        for (const auto& [slot, copy] : record->instances) {
            valid = valid && ownOrUndef(copy);
        }
        if (!valid) {
            return false;
        }
        // and of the types the pattern's operations take them for: a point, a line, a circle or
        // an arc as a seed, its copies of its type, a point as the pivot, lines as directions
        auto isA = [this](int geoId, const Base::Type& type) {
            return getGeometry(geoId)->getTypeId() == type;
        };
        for (int seed : record->seeds) {
            valid = valid
                && (isA(seed, Part::GeomPoint::getClassTypeId())
                    || isA(seed, Part::GeomLineSegment::getClassTypeId())
                    || isA(seed, Part::GeomCircle::getClassTypeId())
                    || isA(seed, Part::GeomArcOfCircle::getClassTypeId()));
        }
        if (record->kind == PatternRecord::Kind::Circular) {
            valid = valid && isA(record->pivot, Part::GeomPoint::getClassTypeId());
        }
        else {
            valid = valid && isA(record->direction1, Part::GeomLineSegment::getClassTypeId())
                && (record->direction2 == GeoEnum::GeoUndef
                    || isA(record->direction2, Part::GeomLineSegment::getClassTypeId()));
        }
        for (const auto& [slot, copy] : record->instances) {
            valid = valid
                && (copy == GeoEnum::GeoUndef
                    || isA(copy, getGeometry(record->seeds[slot[0]])->getTypeId()));
        }
        return valid;
    }

    // the actual checks
    bool ret = true;
    int geoId;

    // First is always required and GeoId must be within range
    geoId = constraint->First;
    ret = ret && (geoId >= -extGeoCount && geoId < intGeoCount);

    geoId = constraint->Second;
    ret = ret
        && ((geoId == GeoEnum::GeoUndef && !requireSecond)
            || (geoId >= -extGeoCount && geoId < intGeoCount));

    geoId = constraint->Third;
    ret = ret
        && ((geoId == GeoEnum::GeoUndef && !requireThird)
            || (geoId >= -extGeoCount && geoId < intGeoCount));

    return ret;
}

bool SketchObject::evaluateConstraints() const
{
    int intGeoCount = getHighestCurveIndex() + 1;
    int extGeoCount = getExternalGeometryCount();

    std::vector<Part::Geometry*> geometry = getCompleteGeometry();
    const std::vector<Sketcher::Constraint*>& constraints = Constraints.getValuesForce();
    if (static_cast<int>(geometry.size()) != extGeoCount + intGeoCount) {
        return false;
    }
    if (geometry.size() < 2) {
        return false;
    }

    for (auto it : constraints) {
        if (!evaluateConstraint(it)) {
            return false;
        }
    }

    if (!constraints.empty()) {
        if (!Constraints.scanGeometry(geometry)) {
            return false;
        }
    }

    return true;
}

void SketchObject::validateConstraints()
{
    // no need to check input data validity as this is an sketchobject managed operation.
    Base::StateLocker lock(managedoperation, true);

    std::vector<Part::Geometry*> geometry = getCompleteGeometry();
    const std::vector<Sketcher::Constraint*>& constraints = Constraints.getValuesForce();

    std::vector<Sketcher::Constraint*> newConstraints;
    newConstraints.reserve(constraints.size());
    std::vector<Sketcher::Constraint*>::const_iterator it;
    for (it = constraints.begin(); it != constraints.end(); ++it) {
        bool valid = evaluateConstraint(*it);
        if (valid) {
            newConstraints.push_back(*it);
        }
    }

    if (newConstraints.size() != constraints.size()) {
        Constraints.setValues(std::move(newConstraints));
        acceptGeometry();
    }
    else if (!Constraints.scanGeometry(geometry)) {
        Constraints.acceptGeometry(geometry);
    }
    // FreeCAD-CH (ops#1525): the flag of an index past the geometry outlived the constraint
    // removed, so the others still read as none and the next edit deleted them. An open left them
    // unprepared, too
    const bool withheld = Constraints.isWithheld();
    Constraints.checkConstraintIndices(getHighestCurveIndex(), -getExternalGeometryCount());
    if (withheld && !Constraints.isWithheld()) {
        prepareReleasedConstraints();
    }
}

std::string SketchObject::validateExpression(const App::ObjectIdentifier& path,
                                             std::shared_ptr<const App::Expression> expr)
{
    const App::Property* prop = path.getProperty();

    assert(expr);

    if (!prop)
        return "Property not found";

    if (prop == &Constraints) {
        const Constraint* constraint = Constraints.getConstraint(path);

        if (!constraint->isDriving)
            return "Reference constraints cannot be set!";
    }

    auto deps = expr->getDeps();
    auto it = deps.find(this);
    if (it == deps.end()) {
        return "";
    }

    auto it2 = it->second.find("Constraints");
    if (it2 != it->second.end()) {
        for (auto& oid : it2->second) {
            const Constraint* constraint = Constraints.getConstraint(oid);

            if (!constraint->isDriving)
                return "Reference constraint from this sketch cannot be used in this "
                    "expression.";
        }
    }

    geoMap.clear();
    const auto &vals = getInternalGeometry();
    for(long i=0; i<(long)vals.size(); ++i) {
        auto geo = vals[i];
        auto gf = GeometryFacade::getFacade(geo);
        if(!gf->getId()) {
            gf->setId(++geoLastId);
        }
        else if(gf->getId() > geoLastId) {
            geoLastId = gf->getId();
        }
        while(!geoMap.insert(std::make_pair(gf->getId(),i)).second) {
            FC_WARN("duplicate geometry id " << gf->getId() << " -> " << geoLastId+1);
            gf->setId(++geoLastId);
        }
    }
    updateGeoHistory();

    return "";
}

// This function is necessary for precalculation of an angle when adding
//  an angle constraint. It is also used here, in SketchObject, to
//  lock down the type of tangency/perpendicularity.
double SketchObject::calculateAngleViaPoint(int GeoId1, int GeoId2, double px, double py)
{
    // Temporary sketch based calculation. Slow, but guaranteed consistency with constraints.
    Sketcher::Sketch sk;

    const auto* p1 = dynamic_cast<const Part::GeomCurve*>(this->getGeometry(GeoId1));
    const auto* p2 = dynamic_cast<const Part::GeomCurve*>(this->getGeometry(GeoId2));

    if (p1 && p2) {
        // TODO: Check if any of these are B-splines
        int i1 = sk.addGeometry(this->getGeometry(GeoId1));
        int i2 = sk.addGeometry(this->getGeometry(GeoId2));

        if (p1->is<Part::GeomBSplineCurve>() ||
            p2->is<Part::GeomBSplineCurve>()) {
            double p1ClosestParam, p2ClosestParam;
            Base::Vector3d pt(px, py, 0);
            p1->closestParameter(pt, p1ClosestParam);
            p2->closestParameter(pt, p2ClosestParam);

            return sk.calculateAngleViaParams(i1, i2, p1ClosestParam, p2ClosestParam);
        }

        return sk.calculateAngleViaPoint(i1, i2, px, py);
    }
    else
        throw Base::ValueError("Null geometry in calculateAngleViaPoint");
}

void SketchObject::constraintsRenamed(
    const std::map<App::ObjectIdentifier, App::ObjectIdentifier>& renamed)
{
    ExpressionEngine.renameExpressions(renamed);

    for (auto doc : App::GetApplication().getDocuments())
        doc->renameObjectIdentifiers(renamed);
}

void SketchObject::constraintsRemoved(const std::set<App::ObjectIdentifier>& removed)
{
    auto i = removed.begin();

    while (i != removed.end()) {
        ExpressionEngine.setValue(*i, std::shared_ptr<App::Expression>());
        ++i;
    }
}

// Tests if the provided point lies exactly in a curve (satisfies
//  point-on-object constraint). It is used to decide whether it is nesessary to
//  constrain a point onto curves when 3-element selection tangent-via-point-like
//  constraints are applied.
bool SketchObject::isPointOnCurve(int geoIdCurve, double px, double py)
{
    // DeepSOIC: this may be slow, but I wanted to reuse the existing code
    Sketcher::Sketch sk;
    int icrv = sk.addGeometry(this->getGeometry(geoIdCurve));
    Base::Vector3d pp;
    pp.x = px;
    pp.y = py;
    Part::GeomPoint p(pp);
    int ipnt = sk.addPoint(p);
    int icstr = sk.addPointOnObjectConstraint(ipnt, Sketcher::PointPos::start, icrv);
    double err = sk.calculateConstraintError(icstr);
    return err * err < 10.0 * sk.getSolverPrecision();
}

// This one was done just for fun to see to what precision the constraints are solved.
double SketchObject::calculateConstraintError(int ConstrId)
{
    Sketcher::Sketch sk;
    const std::vector<Constraint*>& clist = this->Constraints.getValues();
    if (ConstrId < 0 || ConstrId >= int(clist.size()))
        return std::numeric_limits<double>::quiet_NaN();

    Constraint* cstr = clist[ConstrId]->clone();
    double result = 0.0;
    try {
        std::vector<int> GeoIdList;
        int g;
        GeoIdList.push_back(cstr->First);
        GeoIdList.push_back(cstr->Second);
        GeoIdList.push_back(cstr->Third);

        // add only necessary geometry to the sketch
        for (std::size_t i = 0; i < GeoIdList.size(); i++) {
            g = GeoIdList[i];
            if (g != GeoEnum::GeoUndef) {
                GeoIdList[i] = sk.addGeometry(this->getGeometry(g));
            }
        }

        cstr->First = GeoIdList[0];
        cstr->Second = GeoIdList[1];
        cstr->Third = GeoIdList[2];
        int icstr = sk.addConstraint(cstr);
        result = sk.calculateConstraintError(icstr);
    }
    catch (...) {// cleanup
        delete cstr;
        throw;
    }
    delete cstr;
    return result;
}

bool SketchObject::getInternalTypeState(
    const Constraint* cstr, Sketcher::InternalType::InternalType& internaltypestate) const
{
    if (cstr->Type == InternalAlignment) {

        switch (cstr->AlignmentType) {
            case Undef:
            case NumInternalAlignmentType:
                internaltypestate = InternalType::None;
                break;
            case EllipseMajorDiameter:
                internaltypestate = InternalType::EllipseMajorDiameter;
                break;
            case EllipseMinorDiameter:
                internaltypestate = InternalType::EllipseMinorDiameter;
                break;
            case EllipseFocus1:
                internaltypestate = InternalType::EllipseFocus1;
                break;
            case EllipseFocus2:
                internaltypestate = InternalType::EllipseFocus2;
                break;
            case HyperbolaMajor:
                internaltypestate = InternalType::HyperbolaMajor;
                break;
            case HyperbolaMinor:
                internaltypestate = InternalType::HyperbolaMinor;
                break;
            case HyperbolaFocus:
                internaltypestate = InternalType::HyperbolaFocus;
                break;
            case ParabolaFocus:
                internaltypestate = InternalType::ParabolaFocus;
                break;
            case BSplineControlPoint:
                internaltypestate = InternalType::BSplineControlPoint;
                break;
            case BSplineKnotPoint:
                internaltypestate = InternalType::BSplineKnotPoint;
                break;
            case ParabolaFocalAxis:
                internaltypestate = InternalType::ParabolaFocalAxis;
                break;
        }

        return true;
    }

    return false;
}

bool SketchObject::getBlockedState(const Constraint* cstr, bool& blockedstate) const
{
    if (cstr->Type == Block) {
        blockedstate = true;
        return true;
    }

    return false;
}

/// changeConstraintsLocking locks or unlocks all tangent and perpendicular
///  constraints. (Constraint locking prevents it from flipping to another valid
///  configuration, when e.g. external geometry is updated from outside.) The
///  sketch solve is not triggered by the function, but the SketchObject is
///  touched (a recompute will be necessary). The geometry should not be affected
///  by the function.
/// The bLock argument specifies, what to do. If true, all constraints are
///  unlocked and locked again. If false, all tangent and perp. constraints are
///  unlocked.
int SketchObject::changeConstraintsLocking(bool bLock)
{
    // no need to check input data validity as this is an sketchobject managed operation.
    Base::StateLocker lock(managedoperation, true);
    if (refusesEditOfConstraints()) {  // FreeCAD-CH (ops#1525)
        return 0;
    }

    int cntSuccess = 0;
    int cntToBeAffected = 0;//==cntSuccess+cntFail
    const std::vector<Constraint*>& vals = this->Constraints.getValues();

    std::vector<Constraint*> newVals(vals);// modifiable copy of pointers array

    for (size_t i = 0; i < newVals.size(); i++) {
        if (newVals[i]->Type == Tangent || newVals[i]->Type == Perpendicular) {
            // create a constraint copy, affect it, replace the pointer
            cntToBeAffected++;
            Constraint* constNew = newVals[i]->clone();
            bool ret = AutoLockTangencyAndPerpty(newVals[i], /*bForce=*/true, bLock);

            if (ret)
                cntSuccess++;

            newVals[i] = constNew;
            Base::Console().log("Constraint%i will be affected\n", i + 1);
        }
    }

    this->Constraints.setValues(std::move(newVals));

    Base::Console().log("ChangeConstraintsLocking: affected %i of %i tangent/perp constraints\n",
                        cntSuccess,
                        cntToBeAffected);

    return cntSuccess;
}

/*!
 * \brief SketchObject::port_reversedExternalArcs finds constraints that link to endpoints of
 * external-geometry arcs, and swaps the endpoints in the constraints. This is needed after CCW
 * emulation was introduced, to port old sketches. \param justAnalyze if true, nothing is actually
 * done - only the number of constraints to be affected is returned. \return the number of
 * constraints changed/to be changed.
 */
int SketchObject::port_reversedExternalArcs(bool justAnalyze)
{
    // no need to check input data validity as this is an sketchobject managed operation.
    Base::StateLocker lock(managedoperation, true);
    if (refusesEditOfConstraints()) {  // FreeCAD-CH (ops#1525)
        return 0;
    }

    int cntToBeAffected = 0;
    const std::vector<Constraint*>& vals = this->Constraints.getValues();

    std::vector<Constraint*> newVals(vals);// modifiable copy of pointers array

    for (std::size_t ic = 0; ic < newVals.size(); ic++) {// ic = index of constraint
        bool affected = false;
        std::unique_ptr<Constraint> constNew;
        for (int ig = 1; ig <= 3; ig++) {
            // cycle through constraint.first, second, third
            int geoId = 0;
            Sketcher::PointPos posId = PointPos::none;
            switch (ig) {
                case 1:
                    geoId = newVals[ic]->First;
                    posId = newVals[ic]->FirstPos;
                    break;
                case 2:
                    geoId = newVals[ic]->Second;
                    posId = newVals[ic]->SecondPos;
                    break;
                case 3:
                    geoId = newVals[ic]->Third;
                    posId = newVals[ic]->ThirdPos;
                    break;
            }

            if (geoId <= GeoEnum::RefExt
                && (posId == Sketcher::PointPos::start || posId == Sketcher::PointPos::end)) {
                // we are dealing with a link to an endpoint of external geom
                Part::Geometry* g = this->ExternalGeo[-geoId - 1];
                if (g->is<Part::GeomArcOfCircle>()) {
                    const auto* segm = static_cast<const Part::GeomArcOfCircle*>(g);
                    if (segm->isReversed()) {
                        // Gotcha! a link to an endpoint of external arc that is reversed.
                        // create a constraint copy, affect it, replace the pointer
                        if (!affected)
                            constNew.reset(newVals[ic]->clone());
                        affected = true;
                        // Do the fix on temp vars
                        if (posId == Sketcher::PointPos::start)
                            posId = Sketcher::PointPos::end;
                        else if (posId == Sketcher::PointPos::end)
                            posId = Sketcher::PointPos::start;
                    }
                }
            }
            if (!affected)
                continue;
            // Propagate the fix made on temp vars to the constraint
            switch (ig) {
                case 1:
                    constNew->First = geoId;
                    constNew->FirstPos = posId;
                    break;
                case 2:
                    constNew->Second = geoId;
                    constNew->SecondPos = posId;
                    break;
                case 3:
                    constNew->Third = geoId;
                    constNew->ThirdPos = posId;
                    break;
            }
        }
        if (affected) {
            cntToBeAffected++;
            if (!justAnalyze) {
                newVals[ic] = constNew.release();
            }
            Base::Console().log("Constraint%i will be affected\n", ic + 1);
        };
    }

    if (!justAnalyze) {
        this->Constraints.setValues(std::move(newVals));
        Base::Console().log("Swapped start/end of reversed external arcs in %i constraints\n",
                            cntToBeAffected);
    }

    return cntToBeAffected;
}

/// Locks tangency/perpendicularity type of such a constraint.
/// The constraint passed must be writable (i.e. the one that is not
///  yet in the constraint list).
/// Tangency type (internal/external) is derived from current geometry
///  the constraint refers to.
/// Same for perpendicularity type.
///
/// This function catches exceptions, because it's not a reason to
///  not create a constraint if tangency/perp-ty type cannot be determined.
///
/// Arguments:
///  cstr - pointer to a constraint to be locked/unlocked
///  bForce - specifies whether to ignore the already locked constraint or not.
///  bLock - specifies whether to lock the constraint or not (if bForce is
///   true, the constraint gets unlocked, otherwise nothing is done at all).
///
/// Return values:
///  true - success.
///  false - fail (this indicates an error, or that a constraint locking isn't supported).
bool SketchObject::AutoLockTangencyAndPerpty(Constraint* cstr, bool bForce, bool bLock)
{
    using std::numbers::pi;

    try {
        /*tangency type already set. If not bForce - don't touch.*/
        if (cstr->getValue() != 0.0 && !bForce)
            return true;
        if (!bLock) {
            cstr->setValue(0.0);// reset
        }
        else {
            // decide on tangency type. Write the angle value into the datum field of the
            // constraint.
            int geoId1, geoId2, geoIdPt;
            PointPos posPt;
            geoId1 = cstr->First;
            geoId2 = cstr->Second;
            geoIdPt = cstr->Third;
            posPt = cstr->ThirdPos;
            if (geoIdPt == GeoEnum::GeoUndef) {// not tangent-via-point, try endpoint-to-endpoint...

                // First check if it is a tangency at knot constraint, if not continue with checking
                // for endpoints. Endpoint constraints make use of the AngleViaPoint framework at
                // solver level, so they need locking angle calculation, tangency at knot constraint
                // does not.
                auto geof = getGeometryFacade(cstr->First);
                if (!geof) {
                    return false;
                }
                if (geof->isInternalType(InternalType::BSplineKnotPoint)) {
                    // there is point that is a B-Spline knot in a two element constraint
                    // this is not implement using AngleViaPoint (TangencyViaPoint)
                    return false;
                }

                geoIdPt = cstr->First;
                posPt = cstr->FirstPos;
            }
            if (posPt == PointPos::none) {
                // not endpoint-to-curve and not endpoint-to-endpoint tangent (is simple tangency)
                // no tangency lockdown is implemented for simple tangency. Do nothing.
                return false;
            }

            Base::Vector3d p = getPoint(geoIdPt, posPt);

            // this piece of code is also present in Sketch.cpp, correct for offset
            // and to do the autodecision for old sketches.
            // the difference between the datum value and the actual angle to apply.
            // (datum=angle+offset)
            double angleOffset = 0.0;
            // the desired angle value (and we are to decide if 180* should be added to it)
            double angleDesire = 0.0;
            if (cstr->Type == Tangent) {
                angleOffset = -pi / 2;
                angleDesire = 0.0;
            }
            if (cstr->Type == Perpendicular) {
                angleOffset = 0;
                angleDesire = pi / 2;
            }

            double angleErr = calculateAngleViaPoint(geoId1, geoId2, p.x, p.y) - angleDesire;

            // bring angleErr to -pi..pi
            if (angleErr > pi)
                angleErr -= pi * 2;
            if (angleErr < -pi)
                angleErr += pi * 2;

            // the autodetector
            if (fabs(angleErr) > pi / 2)
                angleDesire += pi;

            // external tangency. The angle stored is offset by Pi/2 so that a value of 0.0 is
            // invalid and treated as "undecided".
            cstr->setValue(angleDesire + angleOffset);
        }
    }
    catch (Base::Exception& e) {
        // failure to determine tangency type is not a big deal, so a warning.
        Base::Console().warning("Error in AutoLockTangency. %s \n", e.what());
        return false;
    }
    return true;
}

int SketchObject::autoRemoveRedundants(DeleteOptions options)
{
    auto redundants = getLastRedundant();

    if (redundants.empty()) {
        return 0;
    }

    // getLastRedundant is base 1, while delConstraints is base 0
    for (size_t i = 0; i < redundants.size(); i++)
        redundants[i]--;

    delConstraints(redundants, options);

    return redundants.size();
}

int SketchObject::renameConstraint(int GeoId, std::string name)
{
    // only change the constraint item if the names are different
    const Constraint* item = Constraints[GeoId];

    if (item->Name != name) {
        // no need to check input data validity as this is an sketchobject managed operation.
        Base::StateLocker lock(managedoperation, true);

        Constraint* copy = item->clone();
        copy->Name = std::move(name);

        Constraints.set1Value(GeoId, copy);
        delete copy;

        // make sure any prospective solver access updates the constraint pointer that just got
        // invalidated
        solverNeedsUpdate = true;

        return 0;
    }
    return -1;
}
// clang-format on
