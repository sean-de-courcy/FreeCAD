// SPDX-License-Identifier: LGPL-2.1-or-later

#include <algorithm>
#include <array>
#include <cmath>
#include <limits>
#include <map>
#include <numbers>
#include <numeric>
#include <optional>
#include <set>

#include "Constraint.h"
#include "GeometryFacade.h"
#include "SketchObject.h"
#include "SketchTouchingEnds.h"

using namespace Sketcher;

namespace
{

struct RoundCurve
{
    Base::Vector3d centre;
    double radius;
};

std::optional<RoundCurve> asRound(const Part::Geometry* geo)
{
    if (const auto* arc = dynamic_cast<const Part::GeomArcOfCircle*>(geo)) {
        return RoundCurve {arc->getCenter(), arc->getRadius()};
    }
    if (const auto* circle = dynamic_cast<const Part::GeomCircle*>(geo)) {
        return RoundCurve {circle->getCenter(), circle->getRadius()};
    }
    return std::nullopt;
}

struct Touch
{
    Base::Vector3d place;
    Base::Vector3d along;
    double radius;  // of the circle that misses a line as these two curves miss each other
};

std::optional<Touch> touchOf(const RoundCurve& round, const Part::Geometry* other, double bar)
{
    // two ends off the place by the reach and a rounding error or two
    const double close = 10.0 * bar;
    if (const auto* line = dynamic_cast<const Part::GeomLineSegment*>(other)) {
        const Base::Vector3d start = line->getStartPoint();
        Base::Vector3d along = line->getEndPoint() - start;
        if (along.Length() < 1e-7) {
            return std::nullopt;
        }
        along.Normalize();
        const Base::Vector3d foot = start + along * ((round.centre - start) * along);
        if (std::abs((foot - round.centre).Length() - round.radius) > close) {
            return std::nullopt;
        }
        return Touch {foot, along, round.radius};
    }
    const std::optional<RoundCurve> second = asRound(other);
    if (!second) {
        return std::nullopt;
    }
    Base::Vector3d apart = second->centre - round.centre;
    const double distance = apart.Length();
    const double difference = round.radius - second->radius;
    // too near each other to tell the direction of the place, as two arcs of one circle
    if (distance < 1e-3 * std::max(round.radius, second->radius)) {
        return std::nullopt;
    }
    apart.Normalize();
    const double product = round.radius * second->radius;
    const Base::Vector3d along(-apart.y, apart.x, 0.0);
    if (std::abs(distance - round.radius - second->radius) <= close) {
        return Touch {
            round.centre + apart * round.radius,
            along,
            product / (round.radius + second->radius)
        };
    }
    if (std::abs(distance - std::abs(difference)) <= close) {
        const double side = difference > 0.0 ? 1.0 : -1.0;
        return Touch {
            round.centre + apart * (side * round.radius),
            along,
            product / std::abs(difference)
        };
    }
    return std::nullopt;
}

double lengthOf(const Part::Geometry* geo)
{
    if (const auto* line = dynamic_cast<const Part::GeomLineSegment*>(geo)) {
        return (line->getEndPoint() - line->getStartPoint()).Length();
    }
    if (const auto* arc = dynamic_cast<const Part::GeomArcOfCircle*>(geo)) {
        double from = 0.0;
        double to = 0.0;
        arc->getRange(from, to, true);
        return arc->getRadius() * (to - from);
    }
    return std::numeric_limits<double>::infinity();
}

bool hasEnds(const Part::Geometry* geo)
{
    return geo
        && (geo->is<Part::GeomLineSegment>() || geo->is<Part::GeomArcOfCircle>());
}

/// The sketch's points as the constraints tie them, a number for each: 4 per curve
class Ties
{
public:
    explicit Ties(int curves)
        : curves(curves)
        , parent(4 * static_cast<std::size_t>(curves))
    {
        std::iota(parent.begin(), parent.end(), 0);
    }
    /// the curve's index in the list, or -1
    int index(int geoId) const
    {
        const int at = geoId < 0 ? geoId + curves : geoId;
        return geoId != GeoEnum::GeoUndef && at >= 0 && at < curves ? at : -1;
    }
    int root(int curve, PointPos pos)
    {
        int at = 4 * curve + static_cast<int>(pos);
        while (parent[at] != at) {
            parent[at] = parent[parent[at]];
            at = parent[at];
        }
        return at;
    }
    void tie(int a, PointPos posA, int b, PointPos posB)
    {
        parent[root(a, posA)] = root(b, posB);
    }

private:
    int curves;
    std::vector<int> parent;
};

/// What the constraints say of the sketch's points, wherever these are
struct Held
{
    Ties ties;
    std::map<int, std::set<int>> on;  ///< the curves each group of tied points is held on
    std::set<int> fixed;              ///< the groups that need no placing, or allow none

    /// two curves, one of them round, and nothing that places the point or forbids it
    bool mayTouch(int root, const std::vector<Part::Geometry*>& geometry) const
    {
        const std::set<int>& curves = on.at(root);
        return curves.size() >= 2 && !fixed.contains(root)
            && std::any_of(curves.begin(), curves.end(), [&](int curve) {
                   return asRound(geometry[curve]).has_value();
               });
    }
};

Held whatHolds(
    const std::vector<Part::Geometry*>& geometry,
    int externalCount,
    const std::vector<Constraint*>& constraints
)
{
    const int count = static_cast<int>(geometry.size());
    const int internal = count - externalCount;
    Held held {Ties(count), {}, {}};
    if (std::none_of(geometry.begin(), geometry.end(), [](const Part::Geometry* geo) {
            return geo && (geo->is<Part::GeomArcOfCircle>() || geo->is<Part::GeomCircle>());
        })) {
        return held;
    }

    Ties& ties = held.ties;
    struct On
    {
        int curve;
        PointPos pos;
        int target;
    };
    std::vector<On> onCurves;
    std::vector<const Constraint*> tangents;
    std::vector<int> blocked;
    // the curves in a group or a text don't move, and the solver leaves out what is asked of them
    // (Sketch::setUpSketch()); the first element is the frame, which does
    std::set<int> grouped;
    for (const Constraint* c : constraints) {
        if (c->Type == Group || c->Type == Text) {
            for (int i = 1; c->hasElement(i); ++i) {
                const int curve = ties.index(c->getGeoId(i));
                if (curve >= 0 && grouped.insert(curve).second) {
                    blocked.push_back(curve);
                }
            }
        }
    }
    const auto asksOfAGroup = [&](const Constraint* c) {
        for (int i = 0; c->hasElement(i); ++i) {
            if (grouped.contains(ties.index(c->getGeoId(i)))) {
                return true;
            }
        }
        return false;
    };
    for (const Constraint* c : constraints) {
        if (!c->isActive || !c->isDriving || c->Type == Group || c->Type == Text
            || (!grouped.empty() && asksOfAGroup(c))) {
            continue;
        }
        const int first = ties.index(c->First);
        const int second = ties.index(c->Second);
        if (c->Type == Block && first >= 0) {
            blocked.push_back(first);
        }
        if (c->Type == Tangent) {
            tangents.push_back(c);
        }
        if (first < 0 || second < 0 || c->FirstPos == PointPos::none) {
            continue;
        }
        if (c->SecondPos == PointPos::none) {
            if (c->Type == PointOnObject || c->Type == Tangent || c->Type == Perpendicular) {
                onCurves.push_back({first, c->FirstPos, second});
            }
        }
        else if (c->Type == Coincident || c->Type == Tangent || c->Type == Perpendicular) {
            ties.tie(first, c->FirstPos, second, c->SecondPos);
        }
    }

    // those that end in it, and those it is held to
    std::map<int, std::set<int>>& heldOn = held.on;
    std::set<int>& fixed = held.fixed;
    for (int curve = 0; curve < count; ++curve) {
        if (!hasEnds(geometry[curve])) {
            if (curve >= internal && geometry[curve]) {
                for (PointPos pos : {PointPos::start, PointPos::end, PointPos::mid}) {
                    fixed.insert(ties.root(curve, pos));
                }
            }
            continue;
        }
        for (PointPos pos : {PointPos::start, PointPos::end}) {
            heldOn[ties.root(curve, pos)].insert(curve);
        }
        if (curve >= internal) {
            for (PointPos pos : {PointPos::start, PointPos::end, PointPos::mid}) {
                fixed.insert(ties.root(curve, pos));
            }
        }
    }
    for (const On& on : onCurves) {
        heldOn[ties.root(on.curve, on.pos)].insert(on.target);
    }
    for (int curve : blocked) {
        for (PointPos pos : {PointPos::start, PointPos::end, PointPos::mid}) {
            fixed.insert(ties.root(curve, pos));
        }
    }
    // a Tangent given at a point is met there to first order. One between two curves is given at the
    // first of their ends that is held on both (Sketch::buildTangentContactPoints())
    for (const Constraint* c : tangents) {
        const std::array<std::pair<int, PointPos>, 3> points {
            {{ties.index(c->First), c->FirstPos},
             {ties.index(c->Second), c->SecondPos},
             {ties.index(c->Third), c->ThirdPos}}
        };
        bool atPoint = false;
        for (const auto& [curve, pos] : points) {
            if (curve >= 0 && pos != PointPos::none) {
                fixed.insert(ties.root(curve, pos));
                atPoint = true;
            }
        }
        const int first = points[0].first;
        const int second = points[1].first;
        if (atPoint || first < 0 || second < 0) {
            continue;
        }
        for (const auto& [curve, against] : {std::pair(first, second), std::pair(second, first)}) {
            for (PointPos pos : {PointPos::start, PointPos::end}) {
                if (!atPoint && hasEnds(geometry[curve])) {
                    const int root = ties.root(curve, pos);
                    if (heldOn[root].contains(against)) {
                        fixed.insert(root);
                        atPoint = true;
                    }
                }
            }
        }
    }

    return held;
}

}  // namespace

bool Sketcher::mayHaveTouchingEnds(
    const std::vector<Part::Geometry*>& geometry,
    int externalCount,
    const std::vector<Constraint*>& constraints
)
{
    const Held holds = whatHolds(geometry, externalCount, constraints);
    return std::any_of(holds.on.begin(), holds.on.end(), [&](const auto& group) {
        return holds.mayTouch(group.first, geometry);
    });
}

std::vector<TouchingEnds> Sketcher::touchingEnds(
    const std::vector<Part::Geometry*>& geometry,
    int externalCount,
    const std::vector<Constraint*>& constraints,
    double bar
)
{
    const int internal = static_cast<int>(geometry.size()) - externalCount;
    Held holds = whatHolds(geometry, externalCount, constraints);
    std::vector<TouchingEnds> found;
    for (const auto& [root, held] : holds.on) {
        if (!holds.mayTouch(root, geometry)) {
            continue;
        }
        TouchingEnds group;
        double shortest = std::numeric_limits<double>::infinity();
        double radius = 0.0;
        bool agree = true;
        for (int round : held) {
            const std::optional<RoundCurve> circle = asRound(geometry[round]);
            for (int other : held) {
                if (!circle || other == round || (asRound(geometry[other]) && other < round)) {
                    continue;
                }
                const std::optional<Touch> touch = touchOf(*circle, geometry[other], bar);
                if (!touch) {
                    continue;
                }
                if (group.round < 0) {
                    group.round = round;
                    group.other = other;
                    group.place = touch->place;
                    group.along = touch->along;
                    radius = touch->radius;
                }
                agree = agree && (touch->place - group.place).Length() <= 1e-7;
            }
        }
        if (group.round < 0 || !agree) {
            continue;
        }
        for (int curve : held) {
            shortest = std::min(shortest, lengthOf(geometry[curve]));
            if (curve >= internal || !hasEnds(geometry[curve])
                || GeometryFacade::getConstruction(geometry[curve])) {
                continue;
            }
            for (PointPos pos : {PointPos::start, PointPos::end}) {
                if (holds.ties.root(curve, pos) == root) {
                    group.ends.emplace_back(curve, pos);
                    const Base::Vector3d at = SketchObject::getPoint(geometry[curve], pos);
                    group.off = std::max(group.off, (at - group.place).Length());
                }
            }
        }
        group.reach = std::min({2.0 * std::sqrt(2.0 * radius * bar), 1e-3, 1e-3 * shortest});
        if (!group.ends.empty() && group.off <= group.reach) {
            found.push_back(std::move(group));
        }
    }
    return found;
}

std::vector<TouchingEnds> Sketcher::endsOnTheirPlace(
    const std::vector<Part::Geometry*>& geometry,
    int externalCount,
    const std::vector<Constraint*>& constraints
)
{
    std::vector<TouchingEnds> groups = touchingEnds(geometry, externalCount, constraints);
    std::erase_if(groups, [](const TouchingEnds& group) { return group.off > 1e-7; });
    return groups;
}

std::vector<std::unique_ptr<Part::Geometry>> Sketcher::besideTheirPlace(
    const std::vector<Part::Geometry*>& geometry,
    const std::vector<TouchingEnds>& groups,
    double shift
)
{
    std::vector<std::unique_ptr<Part::Geometry>> moved;
    moved.reserve(geometry.size());
    for (const Part::Geometry* geo : geometry) {
        moved.emplace_back(geo->clone());
    }
    for (const TouchingEnds& group : groups) {
        const Base::Vector3d at = group.place + group.along * (shift * group.reach);
        for (const auto& [curve, pos] : group.ends) {
            if (auto* line = dynamic_cast<Part::GeomLineSegment*>(moved[curve].get())) {
                if (pos == PointPos::start) {
                    line->setPoints(at, line->getEndPoint());
                }
                else {
                    line->setPoints(line->getStartPoint(), at);
                }
            }
            else if (auto* arc = dynamic_cast<Part::GeomArcOfCircle*>(moved[curve].get())) {
                double from = 0.0;
                double to = 0.0;
                arc->getRange(from, to, true);
                double& angle = pos == PointPos::start ? from : to;
                const Base::Vector3d out = at - arc->getCenter();
                // the turn nearest to the one the arc has
                angle += std::remainder(std::atan2(out.y, out.x) - angle, 2.0 * std::numbers::pi);
                arc->setRange(from, to, true);
            }
        }
    }
    return moved;
}
