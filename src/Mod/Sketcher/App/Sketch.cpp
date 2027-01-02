// SPDX-License-Identifier: LGPL-2.1-or-later

/***************************************************************************
 *   Copyright (c) 2010 Jürgen Riegel <juergen.riegel@web.de>              *
 *                                                                         *
 *   This file is part of the FreeCAD CAx development system.              *
 *                                                                         *
 *   This library is free software; you can redistribute it and/or         *
 *   modify it under the terms of the GNU Library General Public           *
 *   License as published by the Free Software Foundation; either          *
 *   version 2 of the License, or (at your option) any later version.      *
 *                                                                         *
 *   This library  is distributed in the hope that it will be useful,      *
 *   but WITHOUT ANY WARRANTY; without even the implied warranty of        *
 *   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the         *
 *   GNU Library General Public License for more details.                  *
 *                                                                         *
 *   You should have received a copy of the GNU Library General Public     *
 *   License along with this library; see the file COPYING.LIB. If not,    *
 *   write to the Free Software Foundation, Inc., 59 Temple Place,         *
 *   Suite 330, Boston, MA  02111-1307, USA                                *
 *                                                                         *
 ***************************************************************************/

#include <algorithm>
#include <cmath>
#include <functional>
#include <numbers>
#include <iostream>
#include <limits>
#include <utility>

#include <BRepBuilderAPI_MakeWire.hxx>
#include <BRep_Builder.hxx>
#include <Precision.hxx>
#include <ShapeFix_Wire.hxx>
#include <Standard_Version.hxx>
#include <TopoDS.hxx>
#include <TopoDS_Compound.hxx>
#include <TopoDS_Edge.hxx>

#include <Base/Console.h>
#include <Base/Exception.h>
#include <Base/Reader.h>
#include <Base/TimeInfo.h>
#include <Base/VectorPy.h>
#include <Base/Writer.h>
#include <Mod/Part/App/ArcOfCirclePy.h>
#include <Mod/Part/App/ArcOfEllipsePy.h>
#include <Mod/Part/App/ArcOfHyperbolaPy.h>
#include <Mod/Part/App/ArcOfParabolaPy.h>
#include <Mod/Part/App/BSplineCurvePy.h>
#include <Mod/Part/App/CirclePy.h>
#include <Mod/Part/App/EllipsePy.h>
#include <Mod/Part/App/HyperbolaPy.h>
#include <Mod/Part/App/LineSegmentPy.h>
#include <Mod/Part/App/ParabolaPy.h>

#include "Constraint.h"
#include "GeometryFacade.h"
#include "Sketch.h"
#include "SketchPattern.h"
#include "SolverGeometryExtension.h"


// #define DEBUG_BLOCK_CONSTRAINT
#undef DEBUG_BLOCK_CONSTRAINT

using namespace Sketcher;
using namespace Base;
using namespace Part;

namespace
{

/**
 * @brief Distance from a point to a line, signed by the side the point is on.
 *
 * @param[in] line The line, read in its current solver state. Its direction runs from @c p1
 *                 to @c p2.
 * @param[in] pointX The x coordinate of the point.
 * @param[in] pointY The y coordinate of the point.
 * @return A positive value when the point lies counter-clockwise from the line direction, a
 *         negative value when it lies clockwise, and zero for a degenerate line.
 */
double signedDistanceToLine(const GCS::Line& line, double pointX, double pointY)
{
    const double startX = *line.p1.x;
    const double startY = *line.p1.y;
    const double deltaX = *line.p2.x - startX;
    const double deltaY = *line.p2.y - startY;
    const double length = std::hypot(deltaX, deltaY);

    if (length < Precision::Confusion()) {
        return 0.0;
    }

    return (deltaX * (pointY - startY) - deltaY * (pointX - startX)) / length;
}

/**
 * @brief Whether a constraint records which side of a line its subject sits on.
 *
 * Constraints restored from documents written before signed constraints existed carry
 * ConstraintOrientations::None, and so do constraints whose migration could not resolve the
 * geometry they reference. Reading that as Clockwise would silently mirror the sketch, so
 * callers must derive the side from the geometry itself instead.
 *
 * @param[in] orientation The orientation flags of the constraint.
 * @return @c true if the flags name a side, @c false if the side is unknown.
 */
bool hasKnownSide(ConstraintOrientation orientation)
{
    return orientation.testFlag(ConstraintOrientations::CounterClockwise)
        || orientation.testFlag(ConstraintOrientations::Clockwise);
}

/**
 * @brief The side of a line a tangent circle has to stay on.
 *
 * @param[in] orientation The orientation flags of the tangency constraint.
 * @param[in] line The line, read in its current solver state.
 * @param[in] circle The circle or arc, read in its current solver state.
 * @return @c true to keep the circle counter-clockwise from the line direction, taken from
 *         @p orientation when it names a side and from the current geometry otherwise.
 */
bool tangentSide(ConstraintOrientation orientation, const GCS::Line& line, const GCS::Circle& circle)
{
    if (hasKnownSide(orientation)) {
        return orientation.testFlag(ConstraintOrientations::CounterClockwise);
    }

    return signedDistanceToLine(line, *circle.center.x, *circle.center.y) > 0.0;
}

}  // namespace

TYPESYSTEM_SOURCE(Sketcher::Sketch, Base::Persistence)

Sketch::Sketch()
    : SolveTime(0)
    , RecalculateInitialSolutionWhileMovingPoint(false)
    , resolveAfterGeometryUpdated(false)
    , GCSsys()
    , ConstraintsCounter(0)
    , isInitMove(false)
    , isFine(true)
    , moveStep(0)
    , defaultSolver(GCS::DogLeg)
    , defaultSolverRedundant(GCS::DogLeg)
    , debugMode(GCS::Minimal)
{}

Sketch::~Sketch()
{
    clear();
}

void Sketch::clear()
{
    holdingNarrowed = false;
    // clear all internal data sets
    Points.clear();
    Lines.clear();
    Arcs.clear();
    Circles.clear();
    Ellipses.clear();
    ArcsOfEllipse.clear();
    ArcsOfHyperbola.clear();
    ArcsOfParabola.clear();
    BSplines.clear();
    resolveAfterGeometryUpdated = false;

    // deleting the doubles allocated with new
    for (auto param : Parameters) {
        delete param;
    }
    Parameters.clear();
    DrivenParameters.clear();
    for (auto fixParam : FixParameters) {
        delete fixParam;
    }
    FixParameters.clear();

    param2geoelement.clear();
    pDependencyGroups.clear();
    solverExtensions.clear();

    internalAlignmentGeometryMap.clear();
    tangentContactPoints.clear();
    tangentAtHeldPointFound = false;
    heldTangentMetAsDrawn = false;

    // deleting the geometry copied into this sketch
    for (auto geom : Geoms) {
        delete geom.geo;
    }
    Geoms.clear();

    // deleting the non-Driving constraints copied into this sketch
    // for (auto* constr : NonDrivingConstraints) {
    //     delete constr;
    // }
    Constrs.clear();

    GCSsys.clear();
    resetInitMove();
    ConstraintsCounter = 0;
    Conflicting.clear();
    Redundant.clear();
    PartiallyRedundant.clear();
    MalformedConstraints.clear();
}

bool Sketch::analyseBlockedGeometry(
    const std::vector<Part::Geometry*>& internalGeoList,
    const std::vector<Constraint*>& constraintList,
    std::vector<bool>& onlyblockedGeometry,
    std::vector<int>& blockedGeoIds
) const
{
    // To understand this function read the documentation in Sketch.h
    // It is important that "onlyblockedGeometry" ONLY identifies blocked geometry
    // that is not affected by any other driving constraint
    bool doesBlockAffectOtherConstraints = false;

    int geoindex = 0;
    for (auto g : internalGeoList) {
        if (GeometryFacade::getBlocked(g)) {
            // is it only affected by one constraint, the block constraint (and this is driving), or
            // by any other driving constraint ?
            bool blockOnly = true;
            bool blockisDriving = false;

            for (auto c : constraintList) {
                // is block driving
                if (c->Type == Sketcher::Block && c->isActive && c->First == geoindex) {
                    blockisDriving = true;
                }
                // We have another driving constraint (which may be InternalAlignment)
                if (c->Type != Sketcher::Block && c->isDriving
                    && (c->First == geoindex || c->Second == geoindex || c->Third == geoindex)) {
                    blockOnly = false;
                }
            }

            if (blockisDriving) {
                if (blockOnly) {
                    onlyblockedGeometry[geoindex] = true;  // we pre-fix this geometry
                }
                else {
                    // we will have to pos-analyse the first diagnose result for these geometries
                    // in order to avoid redundant constraints
                    doesBlockAffectOtherConstraints = true;
                    blockedGeoIds.push_back(geoindex);
                }
            }
        }
        geoindex++;
    }

    return doesBlockAffectOtherConstraints;
}

int Sketch::setUpSketch(
    const std::vector<Part::Geometry*>& GeoList,
    const std::vector<Constraint*>& ConstraintList,
    int extGeoCount
)
{
    Base::TimeElapsed start_time;

    clear();

    // The geometries that are in groups are going to be ignored by the solver.
    std::set<int> inGroupGeoIds;
    for (const auto& c : ConstraintList) {
        if (c->Type == Group || c->Type == Text) {
            // Start from index 1, as 0 is the frame.
            for (int i = 1; c->hasElement(i); ++i) {
                inGroupGeoIds.insert(c->getGeoId(i));
            }
        }
    }

    std::vector<Part::Geometry*> intGeoList, extGeoList;
    std::copy(GeoList.begin(), GeoList.end() - extGeoCount, std::back_inserter(intGeoList));
    std::copy(GeoList.end() - extGeoCount, GeoList.end(), std::back_inserter(extGeoList));

    // these geometries are blocked, frozen and sent as fixed parameters to the solver
    std::vector<bool> onlyBlockedGeometry(intGeoList.size(), false);
    // these constraints are unenforceable due to a Blocked constraint
    std::vector<bool> unenforceableConstraints(ConstraintList.size(), false);
    // FreeCAD-CH (ops#640): constraints a conflict is solved around are left out like these
    for (int index : skippedConstraints) {
        if (index >= 0 && index < static_cast<int>(unenforceableConstraints.size())) {
            unenforceableConstraints[index] = true;
        }
    }

    /* This implements the old block constraint. I have decided not to remove it at this time while
     * the new is tested, just in case the change needs to be reverted */
    /*if(!intGeoList.empty())
        getBlockedGeometry(blockedGeometry, unenforceableConstraints, ConstraintList);*/

    // Pre-analysis of blocked geometry (new block constraint) to fix geometry only affected by a
    // block constraint (see comment in Sketch.h)
    std::vector<int> blockedGeoIds;
    bool doesBlockAffectOtherConstraints
        = analyseBlockedGeometry(intGeoList, ConstraintList, onlyBlockedGeometry, blockedGeoIds);

#ifdef DEBUG_BLOCK_CONSTRAINT
    if (doesBlockAffectOtherConstraints) {
        Base::Console().log("\n  Block interferes with other constraints: Post-analysis required");
    }

    Base::Console().log("\nOnlyBlocked GeoIds:");
    size_t i = 0;
    bool found = false;
    for (; i < onlyBlockedGeometry.size(); i++) {
        if (onlyBlockedGeometry[i]) {
            Base::Console().log("\n  GeoId=%d", i);
            found = true;
        }
    }
    if (found) {
        Base::Console().log("\n  None");
    }

    Base::Console().log("\nNotOnlyBlocked GeoIds:");
    i = 0;
    for (; i < blockedGeoIds.size(); i++) {
        Base::Console().log("\n  GeoId=%d", blockedGeoIds[i]);
    }
    if (i == 0) {
        Base::Console().log("\n  None");
    }
    Base::Console().log("\n");
#endif  // DEBUG_BLOCK_CONSTRAINT

    buildInternalAlignmentGeometryMap(ConstraintList);

    addGeometry(intGeoList, onlyBlockedGeometry, inGroupGeoIds);
    int extStart = Geoms.size();
    addGeometry(extGeoList, true);
    int extEnd = Geoms.size() - 1;
    for (int i = extStart; i <= extEnd; i++) {
        Geoms[i].external = true;
    }

    // The Geoms list might be empty after an undo/redo
    if (!Geoms.empty()) {
        // Disable any constraint that act on geometries that are in a group.
        for (size_t i = 0; i < ConstraintList.size(); ++i) {
            const auto& c = ConstraintList[i];

            if (c->Type == Group || c->Type == Text) {
                continue;
            }

            for (int j = 0; c->hasElement(j); ++j) {
                if (inGroupGeoIds.count(c->getGeoId(j))) {
                    unenforceableConstraints[i] = true;
                    break;
                }
            }
        }

        // FreeCAD-CH (ops#1453): where a tangency's curves already share a held point
        buildTangentContactPoints(ConstraintList, unenforceableConstraints);
        addConstraints(ConstraintList, unenforceableConstraints);
        addHeldShares();
    }
    clearTemporaryConstraints();
    GCSsys.declareUnknowns(Parameters);
    GCSsys.declareDrivenParams(DrivenParameters);
    GCSsys.setRedundancyByEquation(redundancyByEquation);  // FreeCAD-CH (ops#1455, B2)
    GCSsys.setDependentTogether(dependentTogether);
    drawnParameters.clear();  // FreeCAD-CH (ops#1604)
    drawnParameters.reserve(Parameters.size());
    for (const double* param : Parameters) {
        drawnParameters.push_back(*param);
    }
    GCSsys.initSolution(defaultSolverRedundant);

    // Post-analysis
    // Now that we have all the parameters information, we deal properly with the block constraints
    // if necessary
    if (doesBlockAffectOtherConstraints) {

        std::vector<double*> params_to_block;

        bool unsatisfied_groups
            = analyseBlockedConstraintDependentParameters(blockedGeoIds, params_to_block);

        // I am unsure if more than one QR iterations are needed with the current implementation.
        //
        // With previous implementations mostly one QR iteration was enough, but if block constraint
        // is abused, more iterations were needed.
        int index = 0;
        while (unsatisfied_groups) {
            // We tried hard not to arrive to an unsatisfied group, so we try harder
            // This loop has the advantage that the user will notice increased effort to solve,
            // so they may understand that they are abusing the block constraint, while guaranteeing
            // that wrong behaviour of the block constraint is not undetected.

            // Another QR iteration
            fixParametersAndDiagnose(params_to_block);

            unsatisfied_groups
                = analyseBlockedConstraintDependentParameters(blockedGeoIds, params_to_block);

            if (debugMode == GCS::IterationLevel) {
                Base::Console().log("Sketcher::setUpSketch()-BlockConstraint-PostAnalysis:%d\n", index);
            }
            index++;
        }

        // 2. If something needs blocking, block-it
        fixParametersAndDiagnose(params_to_block);

#ifdef DEBUG_BLOCK_CONSTRAINT
        if (params_to_block.size() > 0) {
            std::vector<std::vector<double*>> groups;
            GCSsys.getDependentParamsGroups(groups);

            // Debug code block
            for (size_t i = 0; i < groups.size(); i++) {
                Base::Console().log("\nDepParams: Group %d:", i);
                for (size_t j = 0; j < groups[i].size(); j++) {
                    Base::Console().log(
                        "\n  Param=%x ,GeoId=%d, GeoPos=%d",
                        param2geoelement.find(*std::next(groups[i].begin(), j))->first,
                        param2geoelement.find(*std::next(groups[i].begin(), j))->second.first,
                        param2geoelement.find(*std::next(groups[i].begin(), j))->second.second
                    );
                }
            }
        }
#endif  // DEBUG_BLOCK_CONSTRAINT
    }

    // Now we set the Sketch status with the latest solver information
    GCSsys.getConflicting(Conflicting);
    GCSsys.getRedundant(Redundant);
    GCSsys.getPartiallyRedundant(PartiallyRedundant);
    GCSsys.getDependentParams(pDependentParametersList);

    calculateDependentParametersElements();

    if (debugMode == GCS::Minimal || debugMode == GCS::IterationLevel) {
        Base::TimeElapsed end_time;

        Base::Console().log(
            "Sketcher::setUpSketch()-T:%s\n",
            Base::TimeElapsed::diffTime(start_time, end_time).c_str()
        );
    }

    return GCSsys.dofsNumber();
}

// FreeCAD-CH (ops#1455): linear equations, so that a chain of line pieces shrinks and grows as a whole
void Sketch::addHeldShares()
{
    const auto angleAt = [this](const std::pair<int, PointPos>& end) -> double* {
        const GCS::Arc& arc = Arcs[Geoms[end.first].index];
        return end.second == PointPos::start ? arc.startAngle : arc.endAngle;
    };
    for (const HeldShare& held : heldShares) {
        if (held.onArcs) {  // FreeCAD-CH (ops#1586): the angles, which may be whole turns apart
            if (Geoms[held.point.first].type != Arc || Geoms[held.from.first].type != Arc
                || Geoms[held.to.first].type != Arc) {
                continue;
            }
            double* point = angleAt(held.point);
            double* from = angleAt(held.from);
            double* to = angleAt(held.to);
            auto* turns = new double(*point - (1.0 - held.share) * *from - held.share * *to);
            FixParameters.push_back(turns);
            auto* equation = new GCS::ConstraintCenterOfGravity(
                {point, from, to, turns},
                {1.0 - held.share, held.share, 1.0}
            );
            equation->setTag(++ConstraintsCounter);
            equation->setDriving(true);
            GCSsys.addConstraint(equation);
            continue;
        }
        const int point = getPointId(held.point.first, held.point.second);
        const int from = getPointId(held.from.first, held.from.second);
        const int to = getPointId(held.to.first, held.to.second);
        if (point < 0 || from < 0 || to < 0) {
            continue;
        }
        const bool alongX = std::abs(*Points[to].x - *Points[from].x)
            >= std::abs(*Points[to].y - *Points[from].y);
        const auto coordinate = [&](int id) {
            return alongX ? Points[id].x : Points[id].y;
        };
        auto* equation = new GCS::ConstraintCenterOfGravity(
            {coordinate(point), coordinate(from), coordinate(to)},
            {1.0 - held.share, held.share}
        );
        equation->setTag(++ConstraintsCounter);
        equation->setDriving(true);
        GCSsys.addConstraint(equation);
    }
}

void Sketch::buildInternalAlignmentGeometryMap(const std::vector<Constraint*>& constraintList)
{
    for (auto* c : constraintList) {
        if (c->Type == InternalAlignment) {
            internalAlignmentGeometryMap[c->First] = c->Second;
        }
    }
}

void Sketch::fixParametersAndDiagnose(std::vector<double*>& params_to_block)
{
    if (!params_to_block.empty()) {  // only there are parameters to fix
        for (auto p : params_to_block) {
            if (auto findparam = std::ranges::find(Parameters, p); findparam != Parameters.end()) {
                FixParameters.push_back(*findparam);
                Parameters.erase(findparam);
            }
        }

        pDependencyGroups.clear();
        clearTemporaryConstraints();
        GCSsys.invalidatedDiagnosis();
        GCSsys.declareUnknowns(Parameters);
        GCSsys.declareDrivenParams(DrivenParameters);
        GCSsys.initSolution(defaultSolverRedundant);
    }
}

bool Sketch::analyseBlockedConstraintDependentParameters(
    std::vector<int>& blockedGeoIds,
    std::vector<double*>& params_to_block
) const
{
    // 1. Retrieve solver information
    std::vector<std::vector<double*>> groups;
    GCSsys.getDependentParamsGroups(groups);

    // 2. Determine blockable parameters for each group (see documentation in header file).
    struct group
    {
        std::vector<double*> blockable_params_in_group;
        double* blocking_param_in_group = nullptr;
    };

    std::vector<group> prop_groups(groups.size());

#ifdef DEBUG_BLOCK_CONSTRAINT
    for (size_t i = 0; i < groups.size(); i++) {
        Base::Console().log("\nDepParams: Group %d:", i);
        for (size_t j = 0; j < groups[i].size(); j++) {
            Base::Console().log(
                "\n  Param=%x ,GeoId=%d, GeoPos=%d",
                param2geoelement.find(*std::next(groups[i].begin(), j))->first,
                param2geoelement.find(*std::next(groups[i].begin(), j))->second.first,
                param2geoelement.find(*std::next(groups[i].begin(), j))->second.second
            );
        }
    }
#endif  // DEBUG_BLOCK_CONSTRAINT

    for (size_t i = 0; i < groups.size(); i++) {
        for (size_t j = 0; j < groups[i].size(); j++) {

            double* thisparam = *std::next(groups[i].begin(), j);

            if (auto element = param2geoelement.find(thisparam); element != param2geoelement.end()) {

                if (auto blockable = std::ranges::find(blockedGeoIds, std::get<0>(element->second));
                    blockable != blockedGeoIds.end()) {
                    // This dependent parameter group contains at least one parameter that should be
                    // blocked, so added to the blockable list.
                    prop_groups[i].blockable_params_in_group.push_back(thisparam);
                }
            }
        }
    }

    // 3. Apply heuristic - pick the last blockable param available to block the group, starting
    // from the last group
    for (size_t i = prop_groups.size(); i-- > 0;) {
        for (size_t j = prop_groups[i].blockable_params_in_group.size(); j-- > 0;) {
            // check if parameter is already satisfying one group
            double* thisparam = prop_groups[i].blockable_params_in_group[j];
            auto pos = std::ranges::find(params_to_block, thisparam);

            if (pos == params_to_block.end()) {  // not found, so add
                params_to_block.push_back(thisparam);
                prop_groups[i].blocking_param_in_group = thisparam;
#ifdef DEBUG_BLOCK_CONSTRAINT
                Base::Console().log("\nTentatively blocking group %d, with param=%x", i, thisparam);
#endif  // DEBUG_BLOCK_CONSTRAINT
                break;
            }
        }
    }

    // 4. Check if groups are satisfied or are licitly unsatisfiable and thus deemed as satisfied
    bool unsatisfied_groups = false;
    for (auto& prop_group : prop_groups) {
        // 4.1. unsatisfiable group
        if (prop_group.blockable_params_in_group.empty()) {
            // this group does not contain any blockable parameter, so it is by definition satisfied
            // (or impossible to satisfy by block constraints)
            continue;
        }
        // 4.2. satisfiable and not satisfied
        if (!prop_group.blocking_param_in_group) {
            unsatisfied_groups = true;
        }
    }

    return unsatisfied_groups;
}

void Sketch::clearTemporaryConstraints()
{
    GCSsys.clearByTag(GCS::DefaultTemporaryConstraint);
    GCSsys.clearByTag(GCS::DragConstraint);
}

void Sketch::calculateDependentParametersElements()
{
    // initialize solve extensions to a know state
    solverExtensions.resize(Geoms.size());

    int i = 0;
    for (auto geo : Geoms) {

        if (!geo.geo->hasExtension(Sketcher::SolverGeometryExtension::getClassTypeId())) {
            geo.geo->setExtension(std::make_unique<Sketcher::SolverGeometryExtension>());
        }

        auto solvext = std::static_pointer_cast<Sketcher::SolverGeometryExtension>(
            geo.geo->getExtension(Sketcher::SolverGeometryExtension::getClassTypeId()).lock()
        );

        if (GCSsys.isEmptyDiagnoseMatrix()) {
            solvext->init(SolverGeometryExtension::Dependent);
        }
        else {
            solvext->init(SolverGeometryExtension::Independent);
        }

        solverExtensions[i] = solvext;
        i++;
    }

    for (auto param : pDependentParametersList) {

        auto element = param2geoelement.find(param);

        if (element != param2geoelement.end()) {
            auto geoid = std::get<0>(element->second);
            auto geopos = std::get<1>(element->second);
            auto solvext = std::static_pointer_cast<Sketcher::SolverGeometryExtension>(
                Geoms[geoid].geo->getExtension(Sketcher::SolverGeometryExtension::getClassTypeId()).lock()
            );

            auto index = std::get<2>(element->second);

            switch (geopos) {
                case PointPos::none:
                    solvext->setEdge(index, SolverGeometryExtension::Dependent);
                    break;
                case PointPos::start:
                    if (index == 0) {
                        solvext->setStartx(SolverGeometryExtension::Dependent);
                    }
                    else {
                        solvext->setStarty(SolverGeometryExtension::Dependent);
                    }
                    break;
                case PointPos::end:
                    if (index == 0) {
                        solvext->setEndx(SolverGeometryExtension::Dependent);
                    }
                    else {
                        solvext->setEndy(SolverGeometryExtension::Dependent);
                    }
                    break;
                case PointPos::mid:
                    if (index == 0) {
                        solvext->setMidx(SolverGeometryExtension::Dependent);
                    }
                    else {
                        solvext->setMidy(SolverGeometryExtension::Dependent);
                    }
                    break;
                case PointPos::NumPointPos:
                    // ignore
                    break;
            }
        }
    }

    std::vector<std::vector<double*>> groups;
    GCSsys.getDependentParamsGroups(groups);

    pDependencyGroups.resize(groups.size());

    // translate parameters into elements (Geoid, PointPos)
    for (size_t i = 0; i < groups.size(); i++) {
        for (size_t j = 0; j < groups[i].size(); j++) {

            auto element = param2geoelement.find(groups[i][j]);

            if (element != param2geoelement.end()) {
                pDependencyGroups[i].insert(
                    std::pair(std::get<0>(element->second), std::get<1>(element->second))
                );
            }
        }
    }

    // check if groups have a common element, if yes merge the groups
    auto havecommonelement = [](std::set<std::pair<int, Sketcher::PointPos>>::iterator begin1,
                                std::set<std::pair<int, Sketcher::PointPos>>::iterator end1,
                                std::set<std::pair<int, Sketcher::PointPos>>::iterator begin2,
                                std::set<std::pair<int, Sketcher::PointPos>>::iterator end2) {
        while (begin1 != end1 && begin2 != end2) {
            if (*begin1 < *begin2) {
                ++begin1;
            }
            else if (*begin2 < *begin1) {
                ++begin2;
            }
            else {
                return true;
            }
        }

        return false;
    };

    if (pDependencyGroups.size() > 1) {  // only if there is more than 1 group
        size_t endcount = pDependencyGroups.size() - 1;

        for (size_t i = 0; i < endcount; i++) {
            if (havecommonelement(
                    pDependencyGroups[i].begin(),
                    pDependencyGroups[i].end(),
                    pDependencyGroups[i + 1].begin(),
                    pDependencyGroups[i + 1].end()
                )) {
                pDependencyGroups[i].insert(
                    pDependencyGroups[i + 1].begin(),
                    pDependencyGroups[i + 1].end()
                );
                pDependencyGroups.erase(pDependencyGroups.begin() + i + 1);
                endcount--;
            }
        }
    }
}

std::set<std::pair<int, Sketcher::PointPos>> Sketch::getDependencyGroup(int geoId, PointPos pos) const
{
    geoId = checkGeoId(geoId);

    std::set<std::pair<int, Sketcher::PointPos>> group;

    auto key = std::make_pair(geoId, pos);

    for (auto& set : pDependencyGroups) {
        if (set.find(key) != set.end()) {
            group = set;
            break;
        }
    }

    return group;
}

std::shared_ptr<SolverGeometryExtension> Sketch::getSolverExtension(int geoId) const
{
    if (geoId >= 0 && geoId < int(solverExtensions.size())) {
        return solverExtensions[geoId];
    }

    return nullptr;
}

int Sketch::resetSolver()
{
    clearTemporaryConstraints();
    GCSsys.declareUnknowns(Parameters);
    GCSsys.declareDrivenParams(DrivenParameters);
    GCSsys.initSolution(defaultSolverRedundant);
    GCSsys.getConflicting(Conflicting);
    GCSsys.getRedundant(Redundant);
    GCSsys.getPartiallyRedundant(PartiallyRedundant);
    GCSsys.getDependentParams(pDependentParametersList);

    calculateDependentParametersElements();

    return GCSsys.dofsNumber();
}

const char* nameByType(Sketch::GeoType type)
{
    switch (type) {
        case Sketch::Point:
            return "point";
        case Sketch::Line:
            return "line";
        case Sketch::Arc:
            return "arc";
        case Sketch::Circle:
            return "circle";
        case Sketch::Ellipse:
            return "ellipse";
        case Sketch::ArcOfEllipse:
            return "arcofellipse";
        case Sketch::ArcOfHyperbola:
            return "arcofhyperbola";
        case Sketch::ArcOfParabola:
            return "arcofparabola";
        case Sketch::BSpline:
            return "bspline";
        case Sketch::None:
        default:
            return "unknown";
    }
}

// Geometry adding ==========================================================

int Sketch::addGeometry(const Part::Geometry* geo, bool fixed)
{
    if (geo->is<GeomPoint>()) {  // add a point
        const GeomPoint* point = static_cast<const GeomPoint*>(geo);
        auto pointf = GeometryFacade::getFacade(point);
        // create the definition struct for that geom
        return addPoint(*point, fixed);
    }
    else if (geo->is<GeomLineSegment>()) {  // add a line
        const GeomLineSegment* lineSeg = static_cast<const GeomLineSegment*>(geo);
        // create the definition struct for that geom
        return addLineSegment(*lineSeg, fixed);
    }
    else if (geo->is<GeomCircle>()) {  // add a circle
        const GeomCircle* circle = static_cast<const GeomCircle*>(geo);
        // create the definition struct for that geom
        return addCircle(*circle, fixed);
    }
    else if (geo->is<GeomEllipse>()) {  // add a ellipse
        const GeomEllipse* ellipse = static_cast<const GeomEllipse*>(geo);
        // create the definition struct for that geom
        return addEllipse(*ellipse, fixed);
    }
    else if (geo->is<GeomArcOfCircle>()) {  // add an arc
        const GeomArcOfCircle* aoc = static_cast<const GeomArcOfCircle*>(geo);
        // create the definition struct for that geom
        return addArc(*aoc, fixed);
    }
    else if (geo->is<GeomArcOfEllipse>()) {  // add an arc
        const GeomArcOfEllipse* aoe = static_cast<const GeomArcOfEllipse*>(geo);
        // create the definition struct for that geom
        return addArcOfEllipse(*aoe, fixed);
    }
    else if (geo->is<GeomArcOfHyperbola>()) {  // add an arc of hyperbola
        const GeomArcOfHyperbola* aoh = static_cast<const GeomArcOfHyperbola*>(geo);
        // create the definition struct for that geom
        return addArcOfHyperbola(*aoh, fixed);
    }
    else if (geo->is<GeomArcOfParabola>()) {  // add an arc of parabola
        const GeomArcOfParabola* aop = static_cast<const GeomArcOfParabola*>(geo);
        // create the definition struct for that geom
        return addArcOfParabola(*aop, fixed);
    }
    else if (geo->is<GeomBSplineCurve>()) {  // add a bspline
        const GeomBSplineCurve* bsp = static_cast<const GeomBSplineCurve*>(geo);

        // Current B-Spline implementation relies on OCCT calculations, so a second solve
        // is necessary to update actual solver implementation to account for changes in B-Spline
        // geometry
        resolveAfterGeometryUpdated = true;
        return addBSpline(*bsp, fixed);
    }
    else {
        throw Base::TypeError("Sketch::addGeometry(): Unknown or unsupported type added to a sketch");
    }
}

int Sketch::addGeometry(const std::vector<Part::Geometry*>& geos, bool fixed)
{
    int ret = -1;
    for (const auto& geo : geos) {
        ret = addGeometry(geo, fixed);
    }
    return ret;
}

int Sketch::addGeometry(
    const std::vector<Part::Geometry*>& geos,
    const std::vector<bool>& blockedGeometry,
    const std::set<int>& inGroupGeoIds
)
{
    assert(geos.size() == blockedGeometry.size());

    int ret = -1;
    int geoIdCounter = 0;
    std::vector<Part::Geometry*>::const_iterator it;
    std::vector<bool>::const_iterator bit;

    for (it = geos.begin(), bit = blockedGeometry.begin();
         it != geos.end() && bit != blockedGeometry.end();
         ++it, ++bit, ++geoIdCounter) {

        // Check if the current geometry is in group.
        bool isInGroup = inGroupGeoIds.count(geoIdCounter);
        if (isInGroup) {
            GeoDef def;
            def.geo = (*it)->clone();
            Geoms.push_back(def);
        }
        else {
            ret = addGeometry(*it, *bit);
        }
    }
    return ret;
}

int Sketch::addPoint(const Part::GeomPoint& point, bool fixed)
{
    std::vector<double*>& params = fixed ? FixParameters : Parameters;

    // create our own copy
    GeomPoint* p = static_cast<GeomPoint*>(point.clone());
    // create the definition struct for that geom
    GeoDef def;
    def.geo = p;
    def.type = Point;

    // set the parameter for the solver
    params.push_back(new double(p->getPoint().x));
    params.push_back(new double(p->getPoint().y));

    // set the points for later constraints
    GCS::Point p1;
    p1.x = params[params.size() - 2];
    p1.y = params[params.size() - 1];
    def.startPointId = Points.size();
    def.endPointId = Points.size();
    def.midPointId = Points.size();
    Points.push_back(p1);

    // store complete set
    Geoms.push_back(def);

    if (!fixed) {
        param2geoelement.emplace(
            std::piecewise_construct,
            std::forward_as_tuple(p1.x),
            std::forward_as_tuple(Geoms.size() - 1, Sketcher::PointPos::start, 0)
        );
        param2geoelement.emplace(
            std::piecewise_construct,
            std::forward_as_tuple(p1.y),
            std::forward_as_tuple(Geoms.size() - 1, Sketcher::PointPos::start, 1)
        );
    }

    // return the position of the newly added geometry
    return Geoms.size() - 1;
}

int Sketch::addLine(const Part::GeomLineSegment& /*line*/, bool /*fixed*/)
{
    // return the position of the newly added geometry
    return Geoms.size() - 1;
}

int Sketch::addLineSegment(const Part::GeomLineSegment& lineSegment, bool fixed)
{
    std::vector<double*>& params = fixed ? FixParameters : Parameters;

    // create our own copy
    GeomLineSegment* lineSeg = static_cast<GeomLineSegment*>(lineSegment.clone());
    // create the definition struct for that geom
    GeoDef def;
    def.geo = lineSeg;
    def.type = Line;

    // get the points from the line
    Base::Vector3d start = lineSeg->getStartPoint();
    Base::Vector3d end = lineSeg->getEndPoint();

    // the points for later constraints
    GCS::Point p1, p2;

    params.push_back(new double(start.x));
    params.push_back(new double(start.y));
    p1.x = params[params.size() - 2];
    p1.y = params[params.size() - 1];

    params.push_back(new double(end.x));
    params.push_back(new double(end.y));
    p2.x = params[params.size() - 2];
    p2.y = params[params.size() - 1];

    // add the points
    def.startPointId = Points.size();
    def.endPointId = Points.size() + 1;
    Points.push_back(p1);
    Points.push_back(p2);

    // set the line for later constraints
    GCS::Line l;
    l.p1 = p1;
    l.p2 = p2;
    def.index = Lines.size();
    Lines.push_back(l);

    // store complete set
    Geoms.push_back(def);

    if (!fixed) {
        param2geoelement.emplace(
            std::piecewise_construct,
            std::forward_as_tuple(p1.x),
            std::forward_as_tuple(Geoms.size() - 1, Sketcher::PointPos::start, 0)
        );
        param2geoelement.emplace(
            std::piecewise_construct,
            std::forward_as_tuple(p1.y),
            std::forward_as_tuple(Geoms.size() - 1, Sketcher::PointPos::start, 1)
        );
        param2geoelement.emplace(
            std::piecewise_construct,
            std::forward_as_tuple(p2.x),
            std::forward_as_tuple(Geoms.size() - 1, Sketcher::PointPos::end, 0)
        );
        param2geoelement.emplace(
            std::piecewise_construct,
            std::forward_as_tuple(p2.y),
            std::forward_as_tuple(Geoms.size() - 1, Sketcher::PointPos::end, 1)
        );
    }

    // return the position of the newly added geometry
    return Geoms.size() - 1;
}

int Sketch::addArc(const Part::GeomArcOfCircle& circleSegment, bool fixed)
{
    std::vector<double*>& params = fixed ? FixParameters : Parameters;

    // create our own copy
    GeomArcOfCircle* aoc = static_cast<GeomArcOfCircle*>(circleSegment.clone());
    // create the definition struct for that geom
    GeoDef def;
    def.geo = aoc;
    def.type = Arc;

    Base::Vector3d center = aoc->getCenter();
    Base::Vector3d startPnt = aoc->getStartPoint(/*emulateCCW=*/true);
    // FreeCAD-CH (ops#1621): with one angle for both ends, they start at one point
    const bool shrunk = !fixed && shrunkArcs.contains(static_cast<int>(Geoms.size()));
    Base::Vector3d endPnt = shrunk ? startPnt : aoc->getEndPoint(/*emulateCCW=*/true);
    double radius = aoc->getRadius();
    double startAngle, endAngle;
    aoc->getRange(startAngle, endAngle, /*emulateCCW=*/true);

    GCS::Point p1, p2, p3;

    params.push_back(new double(startPnt.x));
    params.push_back(new double(startPnt.y));
    p1.x = params[params.size() - 2];
    p1.y = params[params.size() - 1];

    params.push_back(new double(endPnt.x));
    params.push_back(new double(endPnt.y));
    p2.x = params[params.size() - 2];
    p2.y = params[params.size() - 1];

    params.push_back(new double(center.x));
    params.push_back(new double(center.y));
    p3.x = params[params.size() - 2];
    p3.y = params[params.size() - 1];

    def.startPointId = Points.size();
    Points.push_back(p1);
    def.endPointId = Points.size();
    Points.push_back(p2);
    def.midPointId = Points.size();
    Points.push_back(p3);

    params.push_back(new double(radius));
    double* r = params[params.size() - 1];
    params.push_back(new double(startAngle));
    double* a1 = params[params.size() - 1];
    if (!shrunk) {
        params.push_back(new double(endAngle));
    }
    double* a2 = params[params.size() - 1];

    // set the arc for later constraints
    GCS::Arc a;
    a.start = p1;
    a.end = p2;
    a.center = p3;
    a.rad = r;
    a.startAngle = a1;
    a.endAngle = a2;
    def.index = Arcs.size();
    Arcs.push_back(a);

    // store complete set
    Geoms.push_back(def);

    // arcs require an ArcRules constraint for the end points
    if (!fixed) {
        GCSsys.addConstraintArcRules(a);
    }

    if (!fixed) {
        param2geoelement.emplace(
            std::piecewise_construct,
            std::forward_as_tuple(p1.x),
            std::forward_as_tuple(Geoms.size() - 1, Sketcher::PointPos::start, 0)
        );
        param2geoelement.emplace(
            std::piecewise_construct,
            std::forward_as_tuple(p1.y),
            std::forward_as_tuple(Geoms.size() - 1, Sketcher::PointPos::start, 1)
        );
        param2geoelement.emplace(
            std::piecewise_construct,
            std::forward_as_tuple(p2.x),
            std::forward_as_tuple(Geoms.size() - 1, Sketcher::PointPos::end, 0)
        );
        param2geoelement.emplace(
            std::piecewise_construct,
            std::forward_as_tuple(p2.y),
            std::forward_as_tuple(Geoms.size() - 1, Sketcher::PointPos::end, 1)
        );
        param2geoelement.emplace(
            std::piecewise_construct,
            std::forward_as_tuple(p3.x),
            std::forward_as_tuple(Geoms.size() - 1, Sketcher::PointPos::mid, 0)
        );
        param2geoelement.emplace(
            std::piecewise_construct,
            std::forward_as_tuple(p3.y),
            std::forward_as_tuple(Geoms.size() - 1, Sketcher::PointPos::mid, 1)
        );
        param2geoelement.emplace(
            std::piecewise_construct,
            std::forward_as_tuple(r),
            std::forward_as_tuple(Geoms.size() - 1, Sketcher::PointPos::none, 0)
        );
        param2geoelement.emplace(
            std::piecewise_construct,
            std::forward_as_tuple(a1),
            std::forward_as_tuple(Geoms.size() - 1, Sketcher::PointPos::none, 1)
        );
        param2geoelement.emplace(
            std::piecewise_construct,
            std::forward_as_tuple(a2),
            std::forward_as_tuple(Geoms.size() - 1, Sketcher::PointPos::none, 2)
        );
    }

    // return the position of the newly added geometry
    return Geoms.size() - 1;
}

int Sketch::addArcOfEllipse(const Part::GeomArcOfEllipse& ellipseSegment, bool fixed)
{
    std::vector<double*>& params = fixed ? FixParameters : Parameters;

    // create our own copy
    GeomArcOfEllipse* aoe = static_cast<GeomArcOfEllipse*>(ellipseSegment.clone());
    // create the definition struct for that geom
    GeoDef def;
    def.geo = aoe;
    def.type = ArcOfEllipse;

    Base::Vector3d center = aoe->getCenter();
    Base::Vector3d startPnt = aoe->getStartPoint(/*emulateCCW=*/true);
    Base::Vector3d endPnt = aoe->getEndPoint(/*emulateCCW=*/true);
    double radmaj = aoe->getMajorRadius();
    double radmin = aoe->getMinorRadius();
    Base::Vector3d radmajdir = aoe->getMajorAxisDir();

    double dist_C_F = sqrt(radmaj * radmaj - radmin * radmin);
    // solver parameters
    Base::Vector3d focus1 = center + dist_C_F * radmajdir;

    double startAngle, endAngle;
    aoe->getRange(startAngle, endAngle, /*emulateCCW=*/true);

    GCS::Point p1, p2, p3;

    params.push_back(new double(startPnt.x));
    params.push_back(new double(startPnt.y));
    p1.x = params[params.size() - 2];
    p1.y = params[params.size() - 1];

    params.push_back(new double(endPnt.x));
    params.push_back(new double(endPnt.y));
    p2.x = params[params.size() - 2];
    p2.y = params[params.size() - 1];

    params.push_back(new double(center.x));
    params.push_back(new double(center.y));
    p3.x = params[params.size() - 2];
    p3.y = params[params.size() - 1];

    params.push_back(new double(focus1.x));
    params.push_back(new double(focus1.y));
    double* f1X = params[params.size() - 2];
    double* f1Y = params[params.size() - 1];

    def.startPointId = Points.size();
    Points.push_back(p1);
    def.endPointId = Points.size();
    Points.push_back(p2);
    def.midPointId = Points.size();
    Points.push_back(p3);

    // Points.push_back(f1);

    // add the radius parameters
    params.push_back(new double(radmin));
    double* rmin = params[params.size() - 1];
    params.push_back(new double(startAngle));
    double* a1 = params[params.size() - 1];
    params.push_back(new double(endAngle));
    double* a2 = params[params.size() - 1];

    // set the arc for later constraints
    GCS::ArcOfEllipse a;
    a.start = p1;
    a.end = p2;
    a.center = p3;
    a.focus1.x = f1X;
    a.focus1.y = f1Y;
    a.radmin = rmin;
    a.startAngle = a1;
    a.endAngle = a2;
    def.index = ArcsOfEllipse.size();
    ArcsOfEllipse.push_back(a);

    // store complete set
    Geoms.push_back(def);

    // arcs require an ArcRules constraint for the end points
    if (!fixed) {
        GCSsys.addConstraintArcOfEllipseRules(a);
    }

    if (!fixed) {
        param2geoelement.emplace(
            std::piecewise_construct,
            std::forward_as_tuple(p1.x),
            std::forward_as_tuple(Geoms.size() - 1, Sketcher::PointPos::start, 0)
        );
        param2geoelement.emplace(
            std::piecewise_construct,
            std::forward_as_tuple(p1.y),
            std::forward_as_tuple(Geoms.size() - 1, Sketcher::PointPos::start, 1)
        );
        param2geoelement.emplace(
            std::piecewise_construct,
            std::forward_as_tuple(p2.x),
            std::forward_as_tuple(Geoms.size() - 1, Sketcher::PointPos::end, 0)
        );
        param2geoelement.emplace(
            std::piecewise_construct,
            std::forward_as_tuple(p2.y),
            std::forward_as_tuple(Geoms.size() - 1, Sketcher::PointPos::end, 1)
        );
        param2geoelement.emplace(
            std::piecewise_construct,
            std::forward_as_tuple(p3.x),
            std::forward_as_tuple(Geoms.size() - 1, Sketcher::PointPos::mid, 0)
        );
        param2geoelement.emplace(
            std::piecewise_construct,
            std::forward_as_tuple(p3.y),
            std::forward_as_tuple(Geoms.size() - 1, Sketcher::PointPos::mid, 1)
        );
        param2geoelement.emplace(
            std::piecewise_construct,
            std::forward_as_tuple(f1X),
            std::forward_as_tuple(Geoms.size() - 1, Sketcher::PointPos::none, 0)
        );
        param2geoelement.emplace(
            std::piecewise_construct,
            std::forward_as_tuple(f1Y),
            std::forward_as_tuple(Geoms.size() - 1, Sketcher::PointPos::none, 1)
        );
        param2geoelement.emplace(
            std::piecewise_construct,
            std::forward_as_tuple(rmin),
            std::forward_as_tuple(Geoms.size() - 1, Sketcher::PointPos::none, 2)
        );
        param2geoelement.emplace(
            std::piecewise_construct,
            std::forward_as_tuple(a1),
            std::forward_as_tuple(Geoms.size() - 1, Sketcher::PointPos::none, 3)
        );
        param2geoelement.emplace(
            std::piecewise_construct,
            std::forward_as_tuple(a2),
            std::forward_as_tuple(Geoms.size() - 1, Sketcher::PointPos::none, 4)
        );
    }

    // return the position of the newly added geometry
    return Geoms.size() - 1;
}

int Sketch::addArcOfHyperbola(const Part::GeomArcOfHyperbola& hyperbolaSegment, bool fixed)
{
    std::vector<double*>& params = fixed ? FixParameters : Parameters;

    // create our own copy
    GeomArcOfHyperbola* aoh = static_cast<GeomArcOfHyperbola*>(hyperbolaSegment.clone());
    // create the definition struct for that geom
    GeoDef def;
    def.geo = aoh;
    def.type = ArcOfHyperbola;

    Base::Vector3d center = aoh->getCenter();
    Base::Vector3d startPnt = aoh->getStartPoint();
    Base::Vector3d endPnt = aoh->getEndPoint();
    double radmaj = aoh->getMajorRadius();
    double radmin = aoh->getMinorRadius();
    Base::Vector3d radmajdir = aoh->getMajorAxisDir();

    double dist_C_F = sqrt(radmaj * radmaj + radmin * radmin);
    // solver parameters
    Base::Vector3d focus1 = center + dist_C_F * radmajdir;  //+x

    double startAngle, endAngle;
    aoh->getRange(startAngle, endAngle, /*emulateCCW=*/true);

    GCS::Point p1, p2, p3;

    params.push_back(new double(startPnt.x));
    params.push_back(new double(startPnt.y));
    p1.x = params[params.size() - 2];
    p1.y = params[params.size() - 1];

    params.push_back(new double(endPnt.x));
    params.push_back(new double(endPnt.y));
    p2.x = params[params.size() - 2];
    p2.y = params[params.size() - 1];

    params.push_back(new double(center.x));
    params.push_back(new double(center.y));
    p3.x = params[params.size() - 2];
    p3.y = params[params.size() - 1];

    params.push_back(new double(focus1.x));
    params.push_back(new double(focus1.y));
    double* f1X = params[params.size() - 2];
    double* f1Y = params[params.size() - 1];

    def.startPointId = Points.size();
    Points.push_back(p1);
    def.endPointId = Points.size();
    Points.push_back(p2);
    def.midPointId = Points.size();
    Points.push_back(p3);

    // add the radius parameters
    params.push_back(new double(radmin));
    double* rmin = params[params.size() - 1];
    params.push_back(new double(startAngle));
    double* a1 = params[params.size() - 1];
    params.push_back(new double(endAngle));
    double* a2 = params[params.size() - 1];

    // set the arc for later constraints
    GCS::ArcOfHyperbola a;
    a.start = p1;
    a.end = p2;
    a.center = p3;
    a.focus1.x = f1X;
    a.focus1.y = f1Y;
    a.radmin = rmin;
    a.startAngle = a1;
    a.endAngle = a2;
    def.index = ArcsOfHyperbola.size();
    ArcsOfHyperbola.push_back(a);

    // store complete set
    Geoms.push_back(def);

    // arcs require an ArcRules constraint for the end points
    if (!fixed) {
        GCSsys.addConstraintArcOfHyperbolaRules(a);
    }

    if (!fixed) {
        param2geoelement.emplace(
            std::piecewise_construct,
            std::forward_as_tuple(p1.x),
            std::forward_as_tuple(Geoms.size() - 1, Sketcher::PointPos::start, 0)
        );
        param2geoelement.emplace(
            std::piecewise_construct,
            std::forward_as_tuple(p1.y),
            std::forward_as_tuple(Geoms.size() - 1, Sketcher::PointPos::start, 1)
        );
        param2geoelement.emplace(
            std::piecewise_construct,
            std::forward_as_tuple(p2.x),
            std::forward_as_tuple(Geoms.size() - 1, Sketcher::PointPos::end, 0)
        );
        param2geoelement.emplace(
            std::piecewise_construct,
            std::forward_as_tuple(p2.y),
            std::forward_as_tuple(Geoms.size() - 1, Sketcher::PointPos::end, 1)
        );
        param2geoelement.emplace(
            std::piecewise_construct,
            std::forward_as_tuple(p3.x),
            std::forward_as_tuple(Geoms.size() - 1, Sketcher::PointPos::mid, 0)
        );
        param2geoelement.emplace(
            std::piecewise_construct,
            std::forward_as_tuple(p3.y),
            std::forward_as_tuple(Geoms.size() - 1, Sketcher::PointPos::mid, 1)
        );
        param2geoelement.emplace(
            std::piecewise_construct,
            std::forward_as_tuple(f1X),
            std::forward_as_tuple(Geoms.size() - 1, Sketcher::PointPos::none, 0)
        );
        param2geoelement.emplace(
            std::piecewise_construct,
            std::forward_as_tuple(f1Y),
            std::forward_as_tuple(Geoms.size() - 1, Sketcher::PointPos::none, 1)
        );
        param2geoelement.emplace(
            std::piecewise_construct,
            std::forward_as_tuple(rmin),
            std::forward_as_tuple(Geoms.size() - 1, Sketcher::PointPos::none, 2)
        );
        param2geoelement.emplace(
            std::piecewise_construct,
            std::forward_as_tuple(a1),
            std::forward_as_tuple(Geoms.size() - 1, Sketcher::PointPos::none, 3)
        );
        param2geoelement.emplace(
            std::piecewise_construct,
            std::forward_as_tuple(a2),
            std::forward_as_tuple(Geoms.size() - 1, Sketcher::PointPos::none, 4)
        );
    }


    // return the position of the newly added geometry
    return Geoms.size() - 1;
}

int Sketch::addArcOfParabola(const Part::GeomArcOfParabola& parabolaSegment, bool fixed)
{
    std::vector<double*>& params = fixed ? FixParameters : Parameters;

    // create our own copy
    GeomArcOfParabola* aop = static_cast<GeomArcOfParabola*>(parabolaSegment.clone());
    // create the definition struct for that geom
    GeoDef def;
    def.geo = aop;
    def.type = ArcOfParabola;

    Base::Vector3d vertex = aop->getCenter();
    Base::Vector3d startPnt = aop->getStartPoint();
    Base::Vector3d endPnt = aop->getEndPoint();
    Base::Vector3d focus = aop->getFocus();

    double startAngle, endAngle;
    aop->getRange(startAngle, endAngle, /*emulateCCW=*/true);

    GCS::Point p1, p2, p3, p4;

    params.push_back(new double(startPnt.x));
    params.push_back(new double(startPnt.y));
    p1.x = params[params.size() - 2];
    p1.y = params[params.size() - 1];

    params.push_back(new double(endPnt.x));
    params.push_back(new double(endPnt.y));
    p2.x = params[params.size() - 2];
    p2.y = params[params.size() - 1];

    params.push_back(new double(vertex.x));
    params.push_back(new double(vertex.y));
    p3.x = params[params.size() - 2];
    p3.y = params[params.size() - 1];

    params.push_back(new double(focus.x));
    params.push_back(new double(focus.y));
    p4.x = params[params.size() - 2];
    p4.y = params[params.size() - 1];

    def.startPointId = Points.size();
    Points.push_back(p1);
    def.endPointId = Points.size();
    Points.push_back(p2);
    def.midPointId = Points.size();
    Points.push_back(p3);

    // add the radius parameters
    params.push_back(new double(startAngle));
    double* a1 = params[params.size() - 1];
    params.push_back(new double(endAngle));
    double* a2 = params[params.size() - 1];

    // set the arc for later constraints
    GCS::ArcOfParabola a;
    a.start = p1;
    a.end = p2;
    a.vertex = p3;
    a.focus1 = p4;
    a.startAngle = a1;
    a.endAngle = a2;
    def.index = ArcsOfParabola.size();
    ArcsOfParabola.push_back(a);

    // store complete set
    Geoms.push_back(def);

    // arcs require an ArcRules constraint for the end points
    if (!fixed) {
        GCSsys.addConstraintArcOfParabolaRules(a);
    }

    if (!fixed) {
        param2geoelement.emplace(
            std::piecewise_construct,
            std::forward_as_tuple(p1.x),
            std::forward_as_tuple(Geoms.size() - 1, Sketcher::PointPos::start, 0)
        );
        param2geoelement.emplace(
            std::piecewise_construct,
            std::forward_as_tuple(p1.y),
            std::forward_as_tuple(Geoms.size() - 1, Sketcher::PointPos::start, 1)
        );
        param2geoelement.emplace(
            std::piecewise_construct,
            std::forward_as_tuple(p2.x),
            std::forward_as_tuple(Geoms.size() - 1, Sketcher::PointPos::end, 0)
        );
        param2geoelement.emplace(
            std::piecewise_construct,
            std::forward_as_tuple(p2.y),
            std::forward_as_tuple(Geoms.size() - 1, Sketcher::PointPos::end, 1)
        );
        param2geoelement.emplace(
            std::piecewise_construct,
            std::forward_as_tuple(p3.x),
            std::forward_as_tuple(Geoms.size() - 1, Sketcher::PointPos::mid, 0)
        );
        param2geoelement.emplace(
            std::piecewise_construct,
            std::forward_as_tuple(p3.y),
            std::forward_as_tuple(Geoms.size() - 1, Sketcher::PointPos::mid, 1)
        );
        param2geoelement.emplace(
            std::piecewise_construct,
            std::forward_as_tuple(p4.x),
            std::forward_as_tuple(Geoms.size() - 1, Sketcher::PointPos::none, 0)
        );
        param2geoelement.emplace(
            std::piecewise_construct,
            std::forward_as_tuple(p4.y),
            std::forward_as_tuple(Geoms.size() - 1, Sketcher::PointPos::none, 1)
        );
        param2geoelement.emplace(
            std::piecewise_construct,
            std::forward_as_tuple(a1),
            std::forward_as_tuple(Geoms.size() - 1, Sketcher::PointPos::none, 2)
        );
        param2geoelement.emplace(
            std::piecewise_construct,
            std::forward_as_tuple(a2),
            std::forward_as_tuple(Geoms.size() - 1, Sketcher::PointPos::none, 3)
        );
    }

    // return the position of the newly added geometry
    return Geoms.size() - 1;
}

int Sketch::addBSpline(const Part::GeomBSplineCurve& bspline, bool fixed)
{
    std::vector<double*>& params = fixed ? FixParameters : Parameters;

    // create our own copy
    GeomBSplineCurve* bsp = static_cast<GeomBSplineCurve*>(bspline.clone());
    // create the definition struct for that geom
    GeoDef def;
    def.geo = bsp;
    def.type = BSpline;

    std::vector<Base::Vector3d> poles = bsp->getPoles();
    std::vector<double> weights = bsp->getWeights();
    std::vector<double> knots = bsp->getKnots();
    std::vector<int> mult = bsp->getMultiplicities();
    int degree = bsp->getDegree();
    bool periodic = bsp->isPeriodic();

    // OCC hack
    // c means there is a constraint on that weight, nc no constraint
    // OCC provides normalized weights when polynomic [1 1 1] [c c c] and unnormalized weights when
    // rational [5 1 5] [c nc c] then when changing from polynomic to rational, after the first
    // solve any not-constrained pole circle gets normalized to 1. This only happens when changing
    // from polynomic to rational, any subsequent change remains unnormalized [5 1 5] [c nc nc] This
    // creates a visual problem that one of the poles shrinks to 1 mm when deleting an equality
    // constraint.

    int lastoneindex = -1;
    int countones = 0;
    double lastnotone = 1.0;

    for (size_t i = 0; i < weights.size(); i++) {
        if (weights[i] != 1.0) {
            lastnotone = weights[i];
        }
        else {  // is 1.0
            lastoneindex = i;
            countones++;
        }
    }

    if (countones == 1) {
        weights[lastoneindex] = (lastnotone * 0.99);
    }

    // end hack

    Base::Vector3d startPnt = bsp->getStartPoint();
    Base::Vector3d endPnt = bsp->getEndPoint();

    std::vector<GCS::Point> spoles;

    int i = 0;
    for (const auto& pole : poles) {
        params.push_back(new double(pole.x));
        params.push_back(new double(pole.y));

        GCS::Point p;
        p.x = params[params.size() - 2];
        p.y = params[params.size() - 1];

        spoles.push_back(p);

        if (!fixed) {
            param2geoelement.emplace(
                std::piecewise_construct,
                std::forward_as_tuple(p.x),
                std::forward_as_tuple(Geoms.size(), Sketcher::PointPos::none, i++)
            );
            param2geoelement.emplace(
                std::piecewise_construct,
                std::forward_as_tuple(p.y),
                std::forward_as_tuple(Geoms.size(), Sketcher::PointPos::none, i++)
            );
        }
    }

    std::vector<double*> sweights;

    for (const auto& weight : weights) {
        auto r = new double(weight);
        params.push_back(r);
        sweights.push_back(params[params.size() - 1]);

        if (!fixed) {
            param2geoelement.emplace(
                std::piecewise_construct,
                std::forward_as_tuple(r),
                std::forward_as_tuple(Geoms.size(), Sketcher::PointPos::none, i++)
            );
        }
    }

    std::vector<double*> sknots;

    for (const auto& knot : knots) {
        double* _knot = new double(knot);
        // params.push_back(knot);
        sknots.push_back(_knot);
    }

    GCS::Point p1, p2;

    double* p1x = new double(startPnt.x);
    double* p1y = new double(startPnt.y);

    // If periodic, startpoint and endpoint do not play a role in the solver, this can remove
    // unnecessary DoF of determining where in the curve the start and the stop should be. However,
    // since start and end points are placed above knots, removing them leads to that knot being
    // unusable.
    params.push_back(p1x);
    params.push_back(p1y);

    p1.x = p1x;
    p1.y = p1y;

    double* p2x = new double(endPnt.x);
    double* p2y = new double(endPnt.y);

    // If periodic, startpoint and endpoint do not play a role in the solver, this can remove
    // unnecessary DoF of determining where in the curve the start and the stop should be. However,
    // since start and end points are placed above knots, removing them leads to that knot being
    // unusable.
    params.push_back(p2x);
    params.push_back(p2y);

    p2.x = p2x;
    p2.y = p2y;

    def.startPointId = Points.size();
    Points.push_back(p1);
    def.endPointId = Points.size();
    Points.push_back(p2);

    GCS::BSpline bs;
    bs.start = p1;
    bs.end = p2;
    bs.poles = spoles;
    bs.weights = sweights;
    bs.knots = sknots;
    bs.mult = mult;
    bs.degree = degree;
    bs.periodic = periodic;
    def.index = BSplines.size();

    // non-solver related, just to enable initialization of knotspoints which is not a parameter of
    // the solver
    bs.knotpointGeoids.resize(knots.size());

    for (auto& kpGeoId : bs.knotpointGeoids) {
        kpGeoId = GeoEnum::GeoUndef;
    }

    BSplines.push_back(bs);

    // store complete set
    Geoms.push_back(def);

    // WARNING: This is only valid where the multiplicity of the endpoints conforms with a BSpline
    // only then the startpoint is the first control point and the endpoint is the last control
    // point accordingly, it is never the case for a periodic BSpline. NOTE: For an external
    // B-spline (i.e. fixed=true) we must not set the coincident constraints as the points are not
    // movable anyway. See #issue 0003176: Sketcher: always over-constrained when referencing
    // external B-Spline
    if (!fixed && !bs.periodic) {
        if (bs.mult[0] > bs.degree) {
            GCSsys.addConstraintP2PCoincident(*(bs.poles.begin()), bs.start);
        }
        if (bs.mult[mult.size() - 1] > bs.degree) {
            GCSsys.addConstraintP2PCoincident(*(bs.poles.end() - 1), bs.end);
        }
    }

    if (!fixed) {
        // Note: Poles and weight parameters are emplaced above
        param2geoelement.emplace(
            std::piecewise_construct,
            std::forward_as_tuple(p1.x),
            std::forward_as_tuple(Geoms.size() - 1, Sketcher::PointPos::start, 0)
        );
        param2geoelement.emplace(
            std::piecewise_construct,
            std::forward_as_tuple(p1.y),
            std::forward_as_tuple(Geoms.size() - 1, Sketcher::PointPos::start, 1)
        );
        param2geoelement.emplace(
            std::piecewise_construct,
            std::forward_as_tuple(p2.x),
            std::forward_as_tuple(Geoms.size() - 1, Sketcher::PointPos::end, 0)
        );
        param2geoelement.emplace(
            std::piecewise_construct,
            std::forward_as_tuple(p2.y),
            std::forward_as_tuple(Geoms.size() - 1, Sketcher::PointPos::end, 1)
        );
    }

    // return the position of the newly added geometry
    return Geoms.size() - 1;
}

int Sketch::addCircle(const Part::GeomCircle& cir, bool fixed)
{
    std::vector<double*>& params = fixed ? FixParameters : Parameters;

    // create our own copy
    GeomCircle* circ = static_cast<GeomCircle*>(cir.clone());
    // create the definition struct for that geom
    GeoDef def;
    def.geo = circ;
    def.type = Circle;

    Base::Vector3d center = circ->getCenter();
    double radius = circ->getRadius();

    GCS::Point p1;

    params.push_back(new double(center.x));
    params.push_back(new double(center.y));
    p1.x = params[params.size() - 2];
    p1.y = params[params.size() - 1];

    params.push_back(new double(radius));

    def.midPointId = Points.size();
    Points.push_back(p1);

    // add the radius parameter
    double* r = params[params.size() - 1];

    // set the circle for later constraints
    GCS::Circle c;
    c.center = p1;
    c.rad = r;
    def.index = Circles.size();
    Circles.push_back(c);

    // store complete set
    Geoms.push_back(def);

    if (!fixed) {
        param2geoelement.emplace(
            std::piecewise_construct,
            std::forward_as_tuple(p1.x),
            std::forward_as_tuple(Geoms.size() - 1, Sketcher::PointPos::mid, 0)
        );
        param2geoelement.emplace(
            std::piecewise_construct,
            std::forward_as_tuple(p1.y),
            std::forward_as_tuple(Geoms.size() - 1, Sketcher::PointPos::mid, 1)
        );
        param2geoelement.emplace(
            std::piecewise_construct,
            std::forward_as_tuple(r),
            std::forward_as_tuple(Geoms.size() - 1, Sketcher::PointPos::none, 0)
        );
    }

    // return the position of the newly added geometry
    return Geoms.size() - 1;
}

int Sketch::addEllipse(const Part::GeomEllipse& elip, bool fixed)
{

    std::vector<double*>& params = fixed ? FixParameters : Parameters;

    // create our own copy
    GeomEllipse* elips = static_cast<GeomEllipse*>(elip.clone());
    // create the definition struct for that geom
    GeoDef def;
    def.geo = elips;
    def.type = Ellipse;

    Base::Vector3d center = elips->getCenter();
    double radmaj = elips->getMajorRadius();
    double radmin = elips->getMinorRadius();
    Base::Vector3d radmajdir = elips->getMajorAxisDir();

    double dist_C_F = sqrt(radmaj * radmaj - radmin * radmin);
    // solver parameters
    Base::Vector3d focus1 = center + dist_C_F * radmajdir;  //+x

    GCS::Point c;

    params.push_back(new double(center.x));
    params.push_back(new double(center.y));
    c.x = params[params.size() - 2];
    c.y = params[params.size() - 1];

    def.midPointId = Points.size();  // this takes midPointId+1
    Points.push_back(c);

    params.push_back(new double(focus1.x));
    params.push_back(new double(focus1.y));
    double* f1X = params[params.size() - 2];
    double* f1Y = params[params.size() - 1];

    // add the radius parameters
    params.push_back(new double(radmin));
    double* rmin = params[params.size() - 1];

    // set the ellipse for later constraints
    GCS::Ellipse e;
    e.focus1.x = f1X;
    e.focus1.y = f1Y;
    e.center = c;
    e.radmin = rmin;

    def.index = Ellipses.size();
    Ellipses.push_back(e);

    // store complete set
    Geoms.push_back(def);

    if (!fixed) {
        param2geoelement.emplace(
            std::piecewise_construct,
            std::forward_as_tuple(c.x),
            std::forward_as_tuple(Geoms.size() - 1, Sketcher::PointPos::mid, 0)
        );
        param2geoelement.emplace(
            std::piecewise_construct,
            std::forward_as_tuple(c.y),
            std::forward_as_tuple(Geoms.size() - 1, Sketcher::PointPos::mid, 1)
        );
        param2geoelement.emplace(
            std::piecewise_construct,
            std::forward_as_tuple(f1X),
            std::forward_as_tuple(Geoms.size() - 1, Sketcher::PointPos::none, 0)
        );
        param2geoelement.emplace(
            std::piecewise_construct,
            std::forward_as_tuple(f1Y),
            std::forward_as_tuple(Geoms.size() - 1, Sketcher::PointPos::none, 1)
        );
        param2geoelement.emplace(
            std::piecewise_construct,
            std::forward_as_tuple(rmin),
            std::forward_as_tuple(Geoms.size() - 1, Sketcher::PointPos::none, 2)
        );
    }

    // return the position of the newly added geometry
    return Geoms.size() - 1;
}

std::vector<Part::Geometry*> Sketch::extractGeometry(
    bool withConstructionElements,
    bool withExternalElements
) const
{
    std::vector<Part::Geometry*> temp;
    temp.reserve(Geoms.size());
    for (const auto& geom : Geoms) {
        auto gf = GeometryFacade::getFacade(geom.geo);
        if ((!geom.external || withExternalElements)
            && (!gf->getConstruction() || withConstructionElements)) {
            temp.push_back(geom.geo->clone());
        }
    }

    return temp;
}

GeoListFacade Sketch::extractGeoListFacade() const
{
    std::vector<GeometryFacadeUniquePtr> temp;
    temp.reserve(Geoms.size());
    int internalGeometryCount = 0;
    for (const auto& geom : Geoms) {
        // GeometryFacade is the owner of this allocation
        auto gf = GeometryFacade::getFacade(geom.geo->clone(), true);
        if (!geom.external) {
            internalGeometryCount++;
        }

        temp.push_back(std::move(gf));
    }

    return GeoListFacade::getGeoListModel(std::move(temp), internalGeometryCount);
}

void Sketch::updateExtension(int geoId, std::unique_ptr<Part::GeometryExtension>&& ext)
{
    geoId = checkGeoId(geoId);

    Geoms[geoId].geo->setExtension(std::move(ext));
}

Py::Tuple Sketch::getPyGeometry() const
{
    Py::Tuple tuple(Geoms.size());
    int i = 0;
    for (auto it = Geoms.begin(); it != Geoms.end(); ++it, ++i) {
        switch (it->type) {
            case Point: {
                Base::Vector3d temp(*(Points[it->startPointId].x), *(Points[it->startPointId].y), 0);
                tuple[i] = Py::asObject(new VectorPy(temp));
                break;
            }
            case Line: {
                auto* lineSeg = static_cast<GeomLineSegment*>(it->geo->clone());
                tuple[i] = Py::asObject(new LineSegmentPy(lineSeg));
                break;
            }
            case Arc: {
                auto* aoc = static_cast<GeomArcOfCircle*>(it->geo->clone());
                tuple[i] = Py::asObject(new ArcOfCirclePy(aoc));
                break;
            }
            case Circle: {
                auto* circle = static_cast<GeomCircle*>(it->geo->clone());
                tuple[i] = Py::asObject(new CirclePy(circle));
                break;
            }
            case Ellipse: {
                auto* ellipse = static_cast<GeomEllipse*>(it->geo->clone());
                tuple[i] = Py::asObject(new EllipsePy(ellipse));
                break;
            }
            case ArcOfEllipse: {
                auto* ellipse = static_cast<GeomArcOfEllipse*>(it->geo->clone());
                tuple[i] = Py::asObject(new ArcOfEllipsePy(ellipse));
                break;
            }
            case ArcOfHyperbola: {
                auto* aoh = static_cast<GeomArcOfHyperbola*>(it->geo->clone());
                tuple[i] = Py::asObject(new ArcOfHyperbolaPy(aoh));
                break;
            }
            case ArcOfParabola: {
                auto* aop = static_cast<GeomArcOfParabola*>(it->geo->clone());
                tuple[i] = Py::asObject(new ArcOfParabolaPy(aop));
                break;
            }
            case BSpline: {
                auto* bsp = static_cast<GeomBSplineCurve*>(it->geo->clone());
                tuple[i] = Py::asObject(new BSplineCurvePy(bsp));
                break;
            }
            default:
                // not implemented type in the sketch!
                break;
        }
    }
    return tuple;
}

int Sketch::checkGeoId(int geoId) const
{
    if (geoId < 0) {
        geoId += Geoms.size();  // convert negative external-geometry index to index into Geoms
    }
    if (!(geoId >= 0 && geoId < int(Geoms.size()))) {
        Base::Console().warning("geoId %d  Geoms.size %d\n", geoId, int(Geoms.size()));
        throw Base::IndexError("Sketch::checkGeoId. GeoId index out range.");
    }
    return geoId;
}

GCS::Curve* Sketch::getGCSCurveByGeoId(int geoId)
{
    geoId = checkGeoId(geoId);
    switch (Geoms[geoId].type) {
        case Line:
            return &Lines[Geoms[geoId].index];
            break;
        case Circle:
            return &Circles[Geoms[geoId].index];
            break;
        case Arc:
            return &Arcs[Geoms[geoId].index];
            break;
        case Ellipse:
            return &Ellipses[Geoms[geoId].index];
            break;
        case ArcOfEllipse:
            return &ArcsOfEllipse[Geoms[geoId].index];
            break;
        case ArcOfHyperbola:
            return &ArcsOfHyperbola[Geoms[geoId].index];
            break;
        case ArcOfParabola:
            return &ArcsOfParabola[Geoms[geoId].index];
            break;
        case BSpline:
            return &BSplines[Geoms[geoId].index];
            break;
        default:
            return nullptr;
    };
}

const GCS::Curve* Sketch::getGCSCurveByGeoId(int geoId) const
{
    // I hereby guarantee that if I modify the non-const version, I will still
    // never modify (this). I return const copy to enforce on my users.
    return const_cast<Sketch*>(this)->getGCSCurveByGeoId(geoId);
}

// constraint adding ==========================================================

int Sketch::addConstraint(const Constraint* constraint)
{
    if (Geoms.empty()) {
        throw Base::ValueError(
            "Sketch::addConstraint. Can't add constraint to a sketch with no geometry!"
        );
    }
    int rtn = -1;

    ConstrDef c;
    c.constr = const_cast<Constraint*>(constraint);
    c.driving = constraint->isDriving;

    switch (constraint->Type) {
        case DistanceX:
            if (constraint->FirstPos == PointPos::none) {  // horizontal length of a line
                c.value = new double(constraint->getValue());
                if (c.driving) {
                    FixParameters.push_back(c.value);
                }
                else {
                    Parameters.push_back(c.value);
                    DrivenParameters.push_back(c.value);
                }

                rtn = addDistanceXConstraint(constraint->First, c.value, c.driving);
            }
            else if (constraint->Second == GeoEnum::GeoUndef) {  // point on fixed x-coordinate
                c.value = new double(constraint->getValue());
                if (c.driving) {
                    FixParameters.push_back(c.value);
                }
                else {
                    Parameters.push_back(c.value);
                    DrivenParameters.push_back(c.value);
                }

                rtn = addCoordinateXConstraint(constraint->First, constraint->FirstPos, c.value, c.driving);
            }
            else if (constraint->SecondPos != PointPos::none) {  // point to point horizontal distance
                c.value = new double(constraint->getValue());
                if (c.driving) {
                    FixParameters.push_back(c.value);
                }
                else {
                    Parameters.push_back(c.value);
                    DrivenParameters.push_back(c.value);
                }

                rtn = addDistanceXConstraint(
                    constraint->First,
                    constraint->FirstPos,
                    constraint->Second,
                    constraint->SecondPos,
                    c.value,
                    c.driving
                );
            }
            break;
        case DistanceY:
            if (constraint->FirstPos == PointPos::none) {  // vertical length of a line
                c.value = new double(constraint->getValue());
                if (c.driving) {
                    FixParameters.push_back(c.value);
                }
                else {
                    Parameters.push_back(c.value);
                    DrivenParameters.push_back(c.value);
                }

                rtn = addDistanceYConstraint(constraint->First, c.value, c.driving);
            }
            else if (constraint->Second == GeoEnum::GeoUndef) {  // point on fixed y-coordinate
                c.value = new double(constraint->getValue());
                if (c.driving) {
                    FixParameters.push_back(c.value);
                }
                else {
                    Parameters.push_back(c.value);
                    DrivenParameters.push_back(c.value);
                }

                rtn = addCoordinateYConstraint(constraint->First, constraint->FirstPos, c.value, c.driving);
            }
            else if (constraint->SecondPos != PointPos::none) {  // point to point vertical distance
                c.value = new double(constraint->getValue());
                if (c.driving) {
                    FixParameters.push_back(c.value);
                }
                else {
                    Parameters.push_back(c.value);
                    DrivenParameters.push_back(c.value);
                }

                rtn = addDistanceYConstraint(
                    constraint->First,
                    constraint->FirstPos,
                    constraint->Second,
                    constraint->SecondPos,
                    c.value,
                    c.driving
                );
            }
            break;
        case Horizontal:
            if (constraint->Second == GeoEnum::GeoUndef) {  // horizontal line
                rtn = addHorizontalConstraint(constraint->First);
            }
            else {  // two points on the same horizontal line
                rtn = addHorizontalConstraint(
                    constraint->First,
                    constraint->FirstPos,
                    constraint->Second,
                    constraint->SecondPos
                );
            }
            break;
        case Vertical:
            if (constraint->Second == GeoEnum::GeoUndef) {  // vertical line
                rtn = addVerticalConstraint(constraint->First);
            }
            else {  // two points on the same vertical line
                rtn = addVerticalConstraint(
                    constraint->First,
                    constraint->FirstPos,
                    constraint->Second,
                    constraint->SecondPos
                );
            }
            break;
        case Coincident:
            rtn = addPointCoincidentConstraint(
                constraint->First,
                constraint->FirstPos,
                constraint->Second,
                constraint->SecondPos
            );
            break;
        case PointOnObject:
            if (Geoms[checkGeoId(constraint->Second)].type == BSpline) {
                c.value = new double(constraint->getValue());
                // Driving doesn't make sense here
                Parameters.push_back(c.value);

                rtn = addPointOnObjectConstraint(
                    constraint->First,
                    constraint->FirstPos,
                    constraint->Second,
                    c.value
                );
            }
            else {
                rtn = addPointOnObjectConstraint(
                    constraint->First,
                    constraint->FirstPos,
                    constraint->Second
                );
            }
            break;
        case Parallel:
            rtn = addParallelConstraint(constraint->First, constraint->Second);
            break;
        case Perpendicular:
            if (constraint->FirstPos != PointPos::none && constraint->SecondPos != PointPos::none
                && constraint->Third != GeoEnum::GeoUndef) {
                // point point line perpendicularity
                rtn = addPerpendicularConstraint(
                    constraint->First,
                    constraint->FirstPos,
                    constraint->Second,
                    constraint->SecondPos,
                    constraint->Third
                );
            }
            else if (
                constraint->FirstPos == PointPos::none && constraint->SecondPos == PointPos::none
                && constraint->Third == GeoEnum::GeoUndef
            ) {
                // simple perpendicularity
                rtn = addPerpendicularConstraint(constraint->First, constraint->Second);
            }
            else {
                // any other point-wise perpendicularity
                c.value = new double(constraint->getValue());
                if (c.driving) {
                    FixParameters.push_back(c.value);
                }
                else {
                    Parameters.push_back(c.value);
                    DrivenParameters.push_back(c.value);
                }

                rtn = addAngleAtPointConstraint(
                    constraint->First,
                    constraint->FirstPos,
                    constraint->Second,
                    constraint->SecondPos,
                    constraint->Third,
                    constraint->ThirdPos,
                    c.value,
                    constraint->Type,
                    c.driving
                );
            }
            break;
        case Tangent: {
            bool isSpecialCase = false;

            if (constraint->FirstPos == PointPos::none && constraint->SecondPos == PointPos::none
                && constraint->Third == GeoEnum::GeoUndef) {
                // simple tangency
                // FreeCAD-CH (ops#1453): at a point the curves already share, the edge form is a
                // combination of that point's coincidence rows to first order, so the diagnosis
                // calls it redundant (or the whole set conflicting after a move). There the
                // tangency goes in as angle-via-point instead; the saved constraint is unchanged.
                rtn = -1;
                auto contact = tangentContactPoints.find(constraint);
                if (contact != tangentContactPoints.end()) {
                    rtn = addTangentAtContactPoint(
                        constraint->First,
                        constraint->Second,
                        orientationAfterTurn(*constraint),
                        contact->second
                    );
                }
                if (rtn < 0) {
                    rtn = addTangentConstraint(
                        constraint->First,
                        constraint->Second,
                        orientationAfterTurn(*constraint)
                    );
                }

                isSpecialCase = true;
            }
            else if (constraint->FirstPos == PointPos::start && constraint->Third == GeoEnum::GeoUndef) {
                // check for B-Spline Knot to curve tangency
                auto knotgeoId = checkGeoId(constraint->First);
                if (Geoms[knotgeoId].type == Point) {
                    auto* point = static_cast<const GeomPoint*>(Geoms[knotgeoId].geo);

                    if (GeometryFacade::isInternalType(point, InternalType::BSplineKnotPoint)) {
                        auto bsplinegeoid = internalAlignmentGeometryMap.at(constraint->First);

                        bsplinegeoid = checkGeoId(bsplinegeoid);

                        auto linegeoid = checkGeoId(constraint->Second);

                        if (Geoms[linegeoid].type == Line) {
                            if (constraint->SecondPos == PointPos::none) {
                                rtn = addTangentLineAtBSplineKnotConstraint(
                                    linegeoid,
                                    bsplinegeoid,
                                    knotgeoId
                                );

                                isSpecialCase = true;
                            }
                            else if (
                                constraint->SecondPos == PointPos::start
                                || constraint->SecondPos == PointPos::end
                            ) {
                                rtn = addTangentLineEndpointAtBSplineKnotConstraint(
                                    linegeoid,
                                    constraint->SecondPos,
                                    bsplinegeoid,
                                    knotgeoId
                                );

                                isSpecialCase = true;
                            }
                        }
                    }
                }
            }
            if (!isSpecialCase) {
                // any other point-wise tangency (endpoint-to-curve, endpoint-to-endpoint,
                // tangent-via-point)
                c.value = new double(constraint->getValue());
                if (c.driving) {
                    FixParameters.push_back(c.value);
                }
                else {
                    Parameters.push_back(c.value);
                    DrivenParameters.push_back(c.value);
                }

                rtn = addAngleAtPointConstraint(
                    constraint->First,
                    constraint->FirstPos,
                    constraint->Second,
                    constraint->SecondPos,
                    constraint->Third,
                    constraint->ThirdPos,
                    c.value,
                    constraint->Type,
                    c.driving
                );
            }
            break;
        }
        case Distance:
            if (constraint->SecondPos != PointPos::none) {  // point to point distance
                c.value = new double(constraint->getValue());
                if (c.driving) {
                    FixParameters.push_back(c.value);
                }
                else {
                    Parameters.push_back(c.value);
                    DrivenParameters.push_back(c.value);
                }
                rtn = addDistanceConstraint(
                    constraint->First,
                    constraint->FirstPos,
                    constraint->Second,
                    constraint->SecondPos,
                    c.value,
                    c.driving
                );
            }
            else if (
                constraint->FirstPos == PointPos::none && constraint->SecondPos == PointPos::none
                && constraint->Second != GeoEnum::GeoUndef && constraint->Third == GeoEnum::GeoUndef
            ) {  // circle to circle, circle to
                 // arc, etc.

                c.value = new double(constraint->getValue());
                if (c.driving) {
                    FixParameters.push_back(c.value);
                }
                else {
                    Parameters.push_back(c.value);
                    DrivenParameters.push_back(c.value);
                }
                rtn = addDistanceConstraint(
                    constraint->First,
                    constraint->Second,
                    c.value,
                    orientationAfterTurn(*constraint),
                    c.driving
                );
            }
            else if (constraint->Second != GeoEnum::GeoUndef) {
                if (constraint->FirstPos != PointPos::none) {  // point to line distance
                    c.value = new double(constraint->getValue());
                    if (c.driving) {
                        FixParameters.push_back(c.value);
                    }
                    else {
                        Parameters.push_back(c.value);
                        DrivenParameters.push_back(c.value);
                    }
                    rtn = addDistanceConstraint(
                        constraint->First,
                        constraint->FirstPos,
                        constraint->Second,
                        c.value,
                        orientationAfterTurn(*constraint),
                        c.driving
                    );
                }
            }
            else {  // line length, arc length
                c.value = new double(constraint->getValue());
                if (c.driving) {
                    FixParameters.push_back(c.value);
                }
                else {
                    Parameters.push_back(c.value);
                    DrivenParameters.push_back(c.value);
                }

                if (c.driving && directedLengths.contains(constraint->First)) {  // FreeCAD-CH (ops#1590)
                    rtn = addDirectedLengthConstraint(constraint->First, c.value);
                }
                else {
                    rtn = addDistanceConstraint(constraint->First, c.value, c.driving);
                }
            }
            break;
        case Angle:
            if (constraint->Third != GeoEnum::GeoUndef) {
                c.value = new double(constraint->getValue());
                if (c.driving) {
                    FixParameters.push_back(c.value);
                }
                else {
                    Parameters.push_back(c.value);
                    DrivenParameters.push_back(c.value);
                }

                rtn = addAngleAtPointConstraint(
                    constraint->First,
                    constraint->FirstPos,
                    constraint->Second,
                    constraint->SecondPos,
                    constraint->Third,
                    constraint->ThirdPos,
                    c.value,
                    constraint->Type,
                    c.driving
                );
            }
            // angle between two lines (with explicit start points)
            else if (constraint->SecondPos != PointPos::none) {
                c.value = new double(constraint->getValue());
                if (c.driving) {
                    FixParameters.push_back(c.value);
                }
                else {
                    Parameters.push_back(c.value);
                    DrivenParameters.push_back(c.value);
                }

                rtn = addAngleConstraint(
                    constraint->First,
                    constraint->FirstPos,
                    constraint->Second,
                    constraint->SecondPos,
                    c.value,
                    c.driving,
                    isHalfTurn(*constraint)
                );
            }
            else if (constraint->Second != GeoEnum::GeoUndef) {  // angle between two lines
                c.value = new double(constraint->getValue());
                if (c.driving) {
                    FixParameters.push_back(c.value);
                }
                else {
                    Parameters.push_back(c.value);
                    DrivenParameters.push_back(c.value);
                }

                rtn = addAngleConstraint(
                    constraint->First,
                    constraint->Second,
                    c.value,
                    c.driving,
                    isHalfTurn(*constraint)
                );
            }
            else if (constraint->First != GeoEnum::GeoUndef) {  // orientation angle of a line
                c.value = new double(constraint->getValue());
                if (c.driving) {
                    FixParameters.push_back(c.value);
                }
                else {
                    Parameters.push_back(c.value);
                    DrivenParameters.push_back(c.value);
                }

                rtn = addAngleConstraint(
                    constraint->First,
                    c.value,
                    c.driving,
                    isHalfTurn(*constraint)
                );
            }
            break;
        case Radius: {
            c.value = new double(constraint->getValue());
            if (c.driving) {
                FixParameters.push_back(c.value);
            }
            else {
                Parameters.push_back(c.value);
                DrivenParameters.push_back(c.value);
            }

            rtn = addRadiusConstraint(constraint->First, c.value, c.driving);
            break;
        }
        case Diameter: {
            c.value = new double(constraint->getValue());
            if (c.driving) {
                FixParameters.push_back(c.value);
            }
            else {
                Parameters.push_back(c.value);
                DrivenParameters.push_back(c.value);
            }

            rtn = addDiameterConstraint(constraint->First, c.value, c.driving);
            break;
        }
        case Weight: {
            c.value = new double(constraint->getValue());
            if (c.driving) {
                FixParameters.push_back(c.value);
            }
            else {
                Parameters.push_back(c.value);
                DrivenParameters.push_back(c.value);
            }

            rtn = addRadiusConstraint(constraint->First, c.value, c.driving);
            break;
        }
        case Equal:
            rtn = addEqualConstraint(constraint->First, constraint->Second);
            break;
        case Symmetric:
            if (constraint->ThirdPos != PointPos::none) {
                rtn = addSymmetricConstraint(
                    constraint->First,
                    constraint->FirstPos,
                    constraint->Second,
                    constraint->SecondPos,
                    constraint->Third,
                    constraint->ThirdPos
                );
            }
            else {
                rtn = addSymmetricConstraint(
                    constraint->First,
                    constraint->FirstPos,
                    constraint->Second,
                    constraint->SecondPos,
                    constraint->Third
                );
            }
            break;
        case InternalAlignment:
            switch (constraint->AlignmentType) {
                case EllipseMajorDiameter:
                    rtn = addInternalAlignmentEllipseMajorDiameter(constraint->First, constraint->Second);
                    break;
                case EllipseMinorDiameter:
                    rtn = addInternalAlignmentEllipseMinorDiameter(constraint->First, constraint->Second);
                    break;
                case EllipseFocus1:
                    rtn = addInternalAlignmentEllipseFocus1(constraint->First, constraint->Second);
                    break;
                case EllipseFocus2:
                    rtn = addInternalAlignmentEllipseFocus2(constraint->First, constraint->Second);
                    break;
                case HyperbolaMajor:
                    rtn = addInternalAlignmentHyperbolaMajorDiameter(
                        constraint->First,
                        constraint->Second
                    );
                    break;
                case HyperbolaMinor:
                    rtn = addInternalAlignmentHyperbolaMinorDiameter(
                        constraint->First,
                        constraint->Second
                    );
                    break;
                case HyperbolaFocus:
                    rtn = addInternalAlignmentHyperbolaFocus(constraint->First, constraint->Second);
                    break;
                case ParabolaFocus:
                    rtn = addInternalAlignmentParabolaFocus(constraint->First, constraint->Second);
                    break;
                case BSplineControlPoint:
                    rtn = addInternalAlignmentBSplineControlPoint(
                        constraint->First,
                        constraint->Second,
                        constraint->InternalAlignmentIndex
                    );
                    break;
                case BSplineKnotPoint:
                    rtn = addInternalAlignmentKnotPoint(
                        constraint->First,
                        constraint->Second,
                        constraint->InternalAlignmentIndex
                    );
                    break;
                case ParabolaFocalAxis:
                    rtn = addInternalAlignmentParabolaFocalDistance(
                        constraint->First,
                        constraint->Second
                    );
                    break;
                default:
                    break;
            }
            break;
        case SnellsLaw: {
            c.value = new double(constraint->getValue());
            c.secondvalue = new double(constraint->getValue());

            if (c.driving) {
                FixParameters.push_back(c.value);
                FixParameters.push_back(c.secondvalue);
            }
            else {
                Parameters.push_back(c.value);
                Parameters.push_back(c.secondvalue);
                DrivenParameters.push_back(c.value);
                DrivenParameters.push_back(c.secondvalue);
            }

            // assert(constraint->ThirdPos==none); //will work anyway...
            rtn = addSnellsLawConstraint(
                constraint->First,
                constraint->FirstPos,
                constraint->Second,
                constraint->SecondPos,
                constraint->Third,
                c.value,
                c.secondvalue,
                c.driving
            );
        } break;
        case Text:
        case Group: {
            if (constraint->isElementsEmpty()) {
                return -1;
            }
            // Check that the first element is correctly the group construction line
            if (Geoms[checkGeoId(constraint->getGeoId(0))].type != Line) {
                return -1;
            }

            rtn = ++ConstraintsCounter;
            break;
        }
        case Pierce: {
            // FreeCAD-CH (Onshape's Pierce): the point where a model edge crosses the sketch plane
            // is a point of the edge's Intersection external, fixed: a coincidence with it. Only a
            // point geometry is a crossing (anything else is malformed: rtn stays -1)
            const int geoId2 = checkGeoId(constraint->Second);
            if (Geoms[geoId2].type != Point) {
                break;
            }
            if (constraint->FirstPos == PointPos::none) {
                // a line (its infinite extension), a circle or an arc (its circle) through the
                // crossing: a point on object of the crossing on the curve
                const auto type = Geoms[checkGeoId(constraint->First)].type;
                if (type != Line && type != Circle && type != Arc) {
                    break;
                }
                rtn = addPointOnObjectConstraint(constraint->Second, PointPos::start, constraint->First);
                break;
            }
            rtn = addPointCoincidentConstraint(
                constraint->First,
                constraint->FirstPos,
                constraint->Second,
                PointPos::start
            );
            break;
        }
        case Midpoint: {
            // FreeCAD-CH (ops#656): the point on the arc's circle at the parameter u, and u the
            // mean of the arc's end angles: u - start = end - u = h, with u and h two unknowns of
            // their own (as a point on a B-spline has its parameter). Two equations net on the
            // point. The solver's arcs run counterclockwise from start to end angle, so u is the
            // middle of the arc itself, over 180 degrees too, never the far side of the circle.
            const int geoId1 = checkGeoId(constraint->First);
            const int geoId2 = checkGeoId(constraint->Second);
            const int pointId = getPointId(geoId1, constraint->FirstPos);
            if (Geoms[geoId2].type != Arc || pointId < 0 || pointId >= int(Points.size())
                || geoId1 == geoId2) {
                break;  // rtn stays -1: malformed (only arcs of circles have this middle)
            }
            // the same Midpoint again (same point, same arc) repeats the first and agrees with it
            // always: no equations, so no unknowns of its own left out of the solve as a
            // redundant constraint's are (they kept their start, and an edit of the arc failed)
            // (both driving: a Midpoint is always saved driving, but a non-driving one read from
            // an edited file would hold nothing and has no value for the driven-value update)
            const bool repeat = c.driving && std::ranges::any_of(Constrs, [&](const ConstrDef& other) {
                return other.constr && other.driving && other.constr->Type == Midpoint
                    && checkGeoId(other.constr->First) == geoId1
                    && other.constr->FirstPos == constraint->FirstPos
                    && checkGeoId(other.constr->Second) == geoId2;
            });
            if (repeat) {
                rtn = ++ConstraintsCounter;
                break;
            }
            GCS::Arc& a = Arcs[Geoms[geoId2].index];
            c.value = new double((*a.startAngle + *a.endAngle) / 2.0);
            c.secondvalue = new double((*a.endAngle - *a.startAngle) / 2.0);
            Parameters.push_back(c.value);
            Parameters.push_back(c.secondvalue);
            const int tag = ++ConstraintsCounter;
            GCSsys.addConstraintCurveValue(Points[pointId], a, c.value, tag, c.driving);
            GCSsys.addConstraintDifference(a.startAngle, c.value, c.secondvalue, tag, c.driving);
            GCSsys.addConstraintDifference(c.value, a.endAngle, c.secondvalue, tag, c.driving);
            rtn = ConstraintsCounter;
            break;
        }
        case Pattern:  // FreeCAD-CH (Onshape's sketch patterns)
            rtn = addPatternConstraint(constraint, c);
            if (rtn == -1) {
                ++ConstraintsCounter;  // malformed: the later constraints keep their tags
            }
            break;
        case Sketcher::None:   // ambiguous enum value
        case Sketcher::Block:  // handled separately while adding geometry
        case NumConstraintTypes:
            break;
    }

    Constrs.push_back(c);
    return rtn;
}

// FreeCAD-CH (Onshape's sketch patterns): see Sketch.h and SketchPattern.h. Per live slot, the
// copy's points are its seed's, rotated about the pivot by k step angles (circular) or moved by
// a and b times the direction lines (linear): a point's point, a line's ends, a circle's centre, an
// arc's centre. A circle's or arc's radius is its seed's, and an arc's end angles are its seed's
// (plus k steps, circular). The step angle is the pattern's value, a fixed parameter. Equations
// per copy: as many as the copy's own unknowns, so a pattern adds no redundancy.
int Sketch::addPatternConstraint(const Constraint* constraint, ConstrDef& c)
{
    const auto record = PatternRecord::read(*constraint);
    if (!record || !record->namesEachGeometryOnce()) {
        return -1;
    }
    const int internalCount = std::ranges::count_if(Geoms, [](const GeoDef& g) { return !g.external; });
    auto internal = [&](int geoId) {
        return geoId >= 0 && geoId < internalCount && !Geoms[geoId].external;
    };
    auto patterned = [](GeoType type) {
        return type == Point || type == Line || type == Circle || type == Arc;
    };
    for (int seed : record->seeds) {
        if (!internal(seed) || !patterned(Geoms[seed].type)) {
            return -1;
        }
    }
    const bool circular = record->kind == PatternRecord::Kind::Circular;
    if (circular && (!internal(record->pivot) || Geoms[record->pivot].type != Point)) {
        return -1;
    }
    if (!circular) {
        auto line = [&](int geoId) { return internal(geoId) && Geoms[geoId].type == Line; };
        if (!line(record->direction1)
            || (record->direction2 != GeoEnum::GeoUndef && !line(record->direction2))
            || (record->count2 > 1 && record->direction2 == GeoEnum::GeoUndef)) {
            return -1;
        }
    }
    for (const auto& [slot, copy] : record->instances) {
        if (copy == GeoEnum::GeoUndef) {
            continue;
        }
        const int seed = record->seeds[slot[0]];
        if (!internal(copy) || copy == seed || Geoms[copy].type != Geoms[seed].type) {
            return -1;
        }
    }
    if (!c.driving) {
        return ++ConstraintsCounter;  // a reference pattern holds nothing
    }

    const int tag = ++ConstraintsCounter;
    if (circular) {
        c.value = new double(record->stepAngle());
        FixParameters.push_back(c.value);
    }
    constexpr double turn = 2.0 * std::numbers::pi;
    for (const auto& [slot, copy] : record->instances) {
        if (copy == GeoEnum::GeoUndef) {
            continue;
        }
        const GeoDef& seedDef = Geoms[record->seeds[slot[0]]];
        const GeoDef& copyDef = Geoms[copy];
        std::vector<std::pair<int, int>> points;  // (copy point, seed point) in Points
        switch (seedDef.type) {
            case Point:
                points.emplace_back(copyDef.startPointId, seedDef.startPointId);
                break;
            case Line:
                points.emplace_back(copyDef.startPointId, seedDef.startPointId);
                points.emplace_back(copyDef.endPointId, seedDef.endPointId);
                break;
            default:  // Circle, Arc: the centre
                points.emplace_back(copyDef.midPointId, seedDef.midPointId);
                break;
        }
        const double k = slot[1];
        for (const auto& [to, from] : points) {
            if (circular) {
                GCSsys.addConstraintPatternRotation(
                    Points[to],
                    Points[from],
                    Points[Geoms[record->pivot].startPointId],
                    c.value,
                    k,
                    tag
                );
                continue;
            }
            const GCS::Point& s1 = Points[Geoms[record->direction1].startPointId];
            const GCS::Point& e1 = Points[Geoms[record->direction1].endPointId];
            for (bool x : {true, false}) {
                std::vector<double*> params {x ? Points[from].x : Points[from].y,
                                             x ? e1.x : e1.y,
                                             x ? s1.x : s1.y};
                std::vector<double> weights {1.0, double(slot[1]), -double(slot[1])};
                if (slot[2] != 0) {
                    const GCS::Point& s2 = Points[Geoms[record->direction2].startPointId];
                    const GCS::Point& e2 = Points[Geoms[record->direction2].endPointId];
                    params.push_back(x ? e2.x : e2.y);
                    params.push_back(x ? s2.x : s2.y);
                    weights.push_back(double(slot[2]));
                    weights.push_back(-double(slot[2]));
                }
                GCSsys.addConstraintLinearSum(x ? Points[to].x : Points[to].y, params, weights, 0.0, tag);
            }
        }
        if (seedDef.type == Circle) {
            GCSsys.addConstraintEqual(Circles[copyDef.index].rad, Circles[seedDef.index].rad, tag);
        }
        else if (seedDef.type == Arc) {
            GCS::Arc& seedArc = Arcs[seedDef.index];
            GCS::Arc& copyArc = Arcs[copyDef.index];
            GCSsys.addConstraintEqual(copyArc.rad, seedArc.rad, tag);
            // the copy's end angles, k steps on (circular), up to whole turns: the angles as they
            // are now give the turns, so the solve never spins an arc by a turn
            for (auto [to, from] : {std::pair {copyArc.startAngle, seedArc.startAngle},
                                    std::pair {copyArc.endAngle, seedArc.endAngle}}) {
                std::vector<double*> params {from};
                std::vector<double> weights {1.0};
                double offset = 0.0;
                if (circular) {
                    params.push_back(c.value);
                    weights.push_back(k);
                    offset = k * *c.value;
                }
                const double turns = std::round((*to - *from - offset) / turn);
                GCSsys.addConstraintLinearSum(to, params, weights, turns * turn, tag);
            }
        }
    }
    return tag;
}

int Sketch::addConstraints(const std::vector<Constraint*>& ConstraintList)
{
    int rtn = -1;
    int cid = 0;

    for (auto it = ConstraintList.cbegin(); it != ConstraintList.cend(); ++it, ++cid) {
        rtn = addConstraint(*it);

        if (rtn == -1) {
            int humanConstraintId = cid + 1;
            Base::Console().error("Sketcher constraint number %d is malformed!\n", humanConstraintId);
            MalformedConstraints.push_back(humanConstraintId);
        }
    }

    return rtn;
}

int Sketch::addConstraints(
    const std::vector<Constraint*>& ConstraintList,
    const std::vector<bool>& unenforceableConstraints
)
{
    int rtn = -1;

    int cid = 0;
    for (auto it = ConstraintList.cbegin(); it != ConstraintList.cend(); ++it, ++cid) {
        if (!unenforceableConstraints[cid] && (*it)->Type != Block && (*it)->isActive) {
            rtn = addConstraint(*it);

            if (rtn == -1) {
                int humanConstraintId = cid + 1;
                Base::Console().error("Sketcher constraint number %d is malformed!\n", humanConstraintId);
                MalformedConstraints.push_back(humanConstraintId);
            }
        }
        else {
            ++ConstraintsCounter;  // For correct solver redundant reporting
        }
    }

    return rtn;
}

bool Sketch::updateConstraints(
    const std::vector<int>& constrIds,
    const std::vector<Constraint*>& ConstraintList
)
{
    if (Constrs.size() != ConstraintList.size()) {
        return false;
    }

    int size = static_cast<int>(ConstraintList.size());
    auto it = std::find_if(constrIds.begin(), constrIds.end(), [size](int id) {
        return id < 0 || id >= size;
    });
    if (it != constrIds.end()) {
        return false;
    }

    for (int id : constrIds) {
        Constraint* constr = ConstraintList[id];
        Constrs[id].constr = constr;
        Constrs[id].driving = constr->isDriving;
    }

    return true;
}

void Sketch::getBlockedGeometry(
    std::vector<bool>& blockedGeometry,
    std::vector<bool>& unenforceableConstraints,
    const std::vector<Constraint*>& ConstraintList
) const
{
    std::vector<int> internalAlignmentConstraintIndex;
    std::vector<int> internalAlignmentgeo;

    std::vector<int> geo2blockingconstraintindex(blockedGeometry.size(), -1);

    // Detect Blocked and internal constraints
    int i = 0;
    for (auto it = ConstraintList.cbegin(); it != ConstraintList.cend(); ++it, ++i) {
        switch ((*it)->Type) {
            case Block: {
                int geoid = (*it)->First;

                if (geoid >= 0 && geoid < int(blockedGeometry.size())) {
                    blockedGeometry[geoid] = true;
                    geo2blockingconstraintindex[geoid] = i;
                }
            } break;
            case InternalAlignment:
                internalAlignmentConstraintIndex.push_back(i);
                break;
            default:
                break;
        }
    }

    // if a GeoId is blocked and it is linked to Internal Alignment, then GeoIds linked via Internal
    // Alignment are also to be blocked
    for (auto idx : internalAlignmentConstraintIndex) {
        if (blockedGeometry[ConstraintList[idx]->Second]) {
            blockedGeometry[ConstraintList[idx]->First] = true;
            // associated geometry gets the same blocking constraint index as the blocked element
            geo2blockingconstraintindex[ConstraintList[idx]->First]
                = geo2blockingconstraintindex[ConstraintList[idx]->Second];
            internalAlignmentgeo.push_back(ConstraintList[idx]->First);
            unenforceableConstraints[idx] = true;
        }
    }

    i = 0;
    for (auto it = ConstraintList.begin(); it != ConstraintList.end(); ++it, ++i) {
        if ((*it)->isDriving) {
            // additionally any further constraint on auxiliary elements linked via Internal
            // Alignment are also unenforceable.
            for (auto& iag : internalAlignmentgeo) {
                if ((*it)->First == iag || (*it)->Second == iag || (*it)->Third == iag) {
                    unenforceableConstraints[i] = true;
                }
            }
            // IMPORTANT NOTE:
            // The rest of the ignoring of redundant/conflicting applies to constraints introduced
            // before the blocking constraint only Constraints introduced after the block will not
            // be ignored and will lead to redundancy/conflicting status as per normal solver
            // behaviour

            // further, any constraint taking only one element, which is blocked is also
            // unenforceable
            if ((*it)->Second == GeoEnum::GeoUndef && (*it)->Third == GeoEnum::GeoUndef
                && (*it)->First >= 0) {
                if (blockedGeometry[(*it)->First] && i < geo2blockingconstraintindex[(*it)->First]) {
                    unenforceableConstraints[i] = true;
                }
            }
            // further any constraint on only two elements where both elements are blocked or one is
            // blocked and the other is an axis or external provided that the constraints precede
            // the last block constraint.
            else if ((*it)->Third == GeoEnum::GeoUndef) {
                if (((*it)->First >= 0 && (*it)->Second >= 0 && blockedGeometry[(*it)->First]
                     && blockedGeometry[(*it)->Second]
                     && (i < geo2blockingconstraintindex[(*it)->First]
                         || i < geo2blockingconstraintindex[(*it)->Second]))
                    || ((*it)->First < 0 && (*it)->Second >= 0 && blockedGeometry[(*it)->Second]
                        && i < geo2blockingconstraintindex[(*it)->Second])
                    || ((*it)->First >= 0 && (*it)->Second < 0 && blockedGeometry[(*it)->First]
                        && i < geo2blockingconstraintindex[(*it)->First])) {
                    unenforceableConstraints[i] = true;
                }
            }
            // further any constraint on three elements where the three of them are blocked, or two
            // are blocked and the other is an axis or external geo or any constraint on three
            // elements where one is blocked and the other two are axis or external geo, provided
            // that the constraints precede the last block constraint.
            else {
                if (((*it)->First >= 0 && (*it)->Second >= 0 && (*it)->Third >= 0
                     && blockedGeometry[(*it)->First] && blockedGeometry[(*it)->Second]
                     && blockedGeometry[(*it)->Third]
                     && (i < geo2blockingconstraintindex[(*it)->First]
                         || i < geo2blockingconstraintindex[(*it)->Second]
                         || i < geo2blockingconstraintindex[(*it)->Third]))
                    || ((*it)->First < 0 && (*it)->Second >= 0 && (*it)->Third >= 0
                        && blockedGeometry[(*it)->Second] && blockedGeometry[(*it)->Third]
                        && (i < geo2blockingconstraintindex[(*it)->Second]
                            || i < geo2blockingconstraintindex[(*it)->Third]))
                    || ((*it)->First >= 0 && (*it)->Second < 0 && (*it)->Third >= 0
                        && blockedGeometry[(*it)->First] && blockedGeometry[(*it)->Third]
                        && (i < geo2blockingconstraintindex[(*it)->First]
                            || i < geo2blockingconstraintindex[(*it)->Third]))
                    || ((*it)->First >= 0 && (*it)->Second >= 0 && (*it)->Third < 0
                        && blockedGeometry[(*it)->First] && blockedGeometry[(*it)->Second]
                        && (i < geo2blockingconstraintindex[(*it)->First]
                            || i < geo2blockingconstraintindex[(*it)->Second]))
                    || ((*it)->First >= 0 && (*it)->Second < 0 && (*it)->Third < 0
                        && blockedGeometry[(*it)->First]
                        && i < geo2blockingconstraintindex[(*it)->First])
                    || ((*it)->First < 0 && (*it)->Second >= 0 && (*it)->Third < 0
                        && blockedGeometry[(*it)->Second]
                        && i < geo2blockingconstraintindex[(*it)->Second])
                    || ((*it)->First < 0 && (*it)->Second < 0 && (*it)->Third >= 0
                        && blockedGeometry[(*it)->Third]
                        && i < geo2blockingconstraintindex[(*it)->Third])) {

                    unenforceableConstraints[i] = true;
                }
            }
        }
    }
}

int Sketch::addCoordinateXConstraint(int geoId, PointPos pos, double* value, bool driving)
{
    geoId = checkGeoId(geoId);

    int pointId = getPointId(geoId, pos);

    if (pointId >= 0 && pointId < int(Points.size())) {

        GCS::Point& p = Points[pointId];
        int tag = ++ConstraintsCounter;
        GCSsys.addConstraintCoordinateX(p, value, tag, driving);
        return ConstraintsCounter;
    }
    return -1;
}

int Sketch::addCoordinateYConstraint(int geoId, PointPos pos, double* value, bool driving)
{
    geoId = checkGeoId(geoId);

    int pointId = getPointId(geoId, pos);

    if (pointId >= 0 && pointId < int(Points.size())) {
        GCS::Point& p = Points[pointId];
        int tag = ++ConstraintsCounter;
        GCSsys.addConstraintCoordinateY(p, value, tag, driving);
        return ConstraintsCounter;
    }
    return -1;
}

int Sketch::addDistanceXConstraint(int geoId, double* value, bool driving)
{
    geoId = checkGeoId(geoId);

    if (Geoms[geoId].type != Line) {
        return -1;
    }

    GCS::Line& l = Lines[Geoms[geoId].index];

    int tag = ++ConstraintsCounter;
    GCSsys.addConstraintDifference(l.p1.x, l.p2.x, value, tag, driving);
    return ConstraintsCounter;
}

int Sketch::addDistanceYConstraint(int geoId, double* value, bool driving)
{
    geoId = checkGeoId(geoId);

    if (Geoms[geoId].type != Line) {
        return -1;
    }

    GCS::Line& l = Lines[Geoms[geoId].index];

    int tag = ++ConstraintsCounter;
    GCSsys.addConstraintDifference(l.p1.y, l.p2.y, value, tag, driving);
    return ConstraintsCounter;
}

int Sketch::addDistanceXConstraint(
    int geoId1,
    PointPos pos1,
    int geoId2,
    PointPos pos2,
    double* value,
    bool driving
)
{
    geoId1 = checkGeoId(geoId1);
    geoId2 = checkGeoId(geoId2);

    int pointId1 = getPointId(geoId1, pos1);
    int pointId2 = getPointId(geoId2, pos2);

    if (pointId1 >= 0 && pointId1 < int(Points.size()) && pointId2 >= 0
        && pointId2 < int(Points.size())) {
        GCS::Point& p1 = Points[pointId1];
        GCS::Point& p2 = Points[pointId2];

        int tag = ++ConstraintsCounter;
        GCSsys.addConstraintDifference(p1.x, p2.x, value, tag, driving);
        return ConstraintsCounter;
    }
    return -1;
}

int Sketch::addDistanceYConstraint(
    int geoId1,
    PointPos pos1,
    int geoId2,
    PointPos pos2,
    double* value,
    bool driving
)
{
    geoId1 = checkGeoId(geoId1);
    geoId2 = checkGeoId(geoId2);

    int pointId1 = getPointId(geoId1, pos1);
    int pointId2 = getPointId(geoId2, pos2);

    if (pointId1 >= 0 && pointId1 < int(Points.size()) && pointId2 >= 0
        && pointId2 < int(Points.size())) {
        GCS::Point& p1 = Points[pointId1];
        GCS::Point& p2 = Points[pointId2];

        int tag = ++ConstraintsCounter;
        GCSsys.addConstraintDifference(p1.y, p2.y, value, tag, driving);
        return ConstraintsCounter;
    }
    return -1;
}

// horizontal line constraint
int Sketch::addHorizontalConstraint(int geoId)
{
    geoId = checkGeoId(geoId);

    if (Geoms[geoId].type != Line) {
        return -1;
    }

    GCS::Line& l = Lines[Geoms[geoId].index];
    int tag = ++ConstraintsCounter;
    GCSsys.addConstraintHorizontal(l, tag);
    return ConstraintsCounter;
}

// two points on a horizontal line constraint
int Sketch::addHorizontalConstraint(int geoId1, PointPos pos1, int geoId2, PointPos pos2)
{
    geoId1 = checkGeoId(geoId1);
    geoId2 = checkGeoId(geoId2);

    int pointId1 = getPointId(geoId1, pos1);
    int pointId2 = getPointId(geoId2, pos2);

    if (pointId1 >= 0 && pointId1 < int(Points.size()) && pointId2 >= 0
        && pointId2 < int(Points.size())) {
        GCS::Point& p1 = Points[pointId1];
        GCS::Point& p2 = Points[pointId2];
        int tag = ++ConstraintsCounter;
        GCSsys.addConstraintHorizontal(p1, p2, tag);
        return ConstraintsCounter;
    }
    return -1;
}

// vertical line constraint
int Sketch::addVerticalConstraint(int geoId)
{
    geoId = checkGeoId(geoId);

    if (Geoms[geoId].type != Line) {
        return -1;
    }

    GCS::Line& l = Lines[Geoms[geoId].index];
    int tag = ++ConstraintsCounter;
    GCSsys.addConstraintVertical(l, tag);
    return ConstraintsCounter;
}

// two points on a vertical line constraint
int Sketch::addVerticalConstraint(int geoId1, PointPos pos1, int geoId2, PointPos pos2)
{
    geoId1 = checkGeoId(geoId1);
    geoId2 = checkGeoId(geoId2);

    int pointId1 = getPointId(geoId1, pos1);
    int pointId2 = getPointId(geoId2, pos2);

    if (pointId1 >= 0 && pointId1 < int(Points.size()) && pointId2 >= 0
        && pointId2 < int(Points.size())) {
        GCS::Point& p1 = Points[pointId1];
        GCS::Point& p2 = Points[pointId2];
        int tag = ++ConstraintsCounter;
        GCSsys.addConstraintVertical(p1, p2, tag);
        return ConstraintsCounter;
    }
    return -1;
}

int Sketch::addPointCoincidentConstraint(int geoId1, PointPos pos1, int geoId2, PointPos pos2)
{
    geoId1 = checkGeoId(geoId1);
    geoId2 = checkGeoId(geoId2);

    int pointId1 = getPointId(geoId1, pos1);
    int pointId2 = getPointId(geoId2, pos2);

    if (pointId1 >= 0 && pointId1 < int(Points.size()) && pointId2 >= 0
        && pointId2 < int(Points.size())) {
        GCS::Point& p1 = Points[pointId1];
        GCS::Point& p2 = Points[pointId2];
        int tag = ++ConstraintsCounter;
        GCSsys.addConstraintP2PCoincident(p1, p2, tag);
        return ConstraintsCounter;
    }
    return -1;
}

int Sketch::addParallelConstraint(int geoId1, int geoId2)
{
    geoId1 = checkGeoId(geoId1);
    geoId2 = checkGeoId(geoId2);

    if (Geoms[geoId1].type != Line || Geoms[geoId2].type != Line) {
        return -1;
    }

    GCS::Line& l1 = Lines[Geoms[geoId1].index];
    GCS::Line& l2 = Lines[Geoms[geoId2].index];
    int tag = ++ConstraintsCounter;
    GCSsys.addConstraintParallel(l1, l2, tag);
    return ConstraintsCounter;
}

// simple perpendicularity constraint
int Sketch::addPerpendicularConstraint(int geoId1, int geoId2)
{
    // accepts the following combinations:
    // 1) Line1, Line2/Circle2/Arc2
    // 2) Circle1, Line2 (converted to case #1)
    // 3) Arc1, Line2 (converted to case #1)
    geoId1 = checkGeoId(geoId1);
    geoId2 = checkGeoId(geoId2);

    if (Geoms[geoId2].type == Line) {
        if (Geoms[geoId1].type == Line) {
            GCS::Line& l1 = Lines[Geoms[geoId1].index];
            GCS::Line& l2 = Lines[Geoms[geoId2].index];
            int tag = ++ConstraintsCounter;
            GCSsys.addConstraintPerpendicular(l1, l2, tag);
            return ConstraintsCounter;
        }
        else {
            std::swap(geoId1, geoId2);
        }
    }

    if (Geoms[geoId1].type == Line) {
        GCS::Line& l1 = Lines[Geoms[geoId1].index];
        if (Geoms[geoId2].type == Arc || Geoms[geoId2].type == Circle) {
            GCS::Point& p2 = Points[Geoms[geoId2].midPointId];
            int tag = ++ConstraintsCounter;
            GCSsys.addConstraintPointOnLine(p2, l1, tag);
            return ConstraintsCounter;
        }
    }

    Base::Console().warning(
        "Perpendicular constraints between %s and %s are not supported.\n",
        nameByType(Geoms[geoId1].type),
        nameByType(Geoms[geoId2].type)
    );
    return -1;
}

int Sketch::addPerpendicularConstraint(int geoId1, PointPos pos1, int geoId2, PointPos pos2, int geoId3)
{
    geoId1 = checkGeoId(geoId1);
    geoId2 = checkGeoId(geoId2);
    geoId3 = checkGeoId(geoId3);
    int pointId1 = getPointId(geoId1, pos1);
    int pointId2 = getPointId(geoId2, pos2);

    if (pointId1 >= 0 && pointId1 < int(Points.size()) && pointId2 >= 0
        && pointId2 < int(Points.size()) && Geoms[geoId3].type == Line) {
        GCS::Point& p1 = Points[pointId1];
        GCS::Point& p2 = Points[pointId2];
        GCS::Line& l = Lines[geoId3];
        int tag = ++ConstraintsCounter;
        GCSsys.addConstraintPerpendicular(p1, p2, l, tag);
        return ConstraintsCounter;
    }
    Base::Console().warning(
        "Perpendicular constraints need a line.\n",
        nameByType(Geoms[geoId1].type),
        nameByType(Geoms[geoId2].type)
    );
    return -1;
}

// simple tangency constraint
int Sketch::addTangentConstraint(int geoId1, int geoId2, ConstraintOrientation orientation)
{
    // accepts the following combinations:
    // 1) Line1, Line2/Circle2/Arc2
    // 2) Circle1, Line2 (converted to case #1)
    //    Circle1, Circle2/Arc2
    // 3) Arc1, Line2 (converted to case #1)
    //    Arc1, Circle2/Arc2
    geoId1 = checkGeoId(geoId1);
    geoId2 = checkGeoId(geoId2);

    if (Geoms[geoId2].type == Line) {
        if (Geoms[geoId1].type == Line) {
            GCS::Line& l1 = Lines[Geoms[geoId1].index];
            GCS::Point& l2p1 = Points[Geoms[geoId2].startPointId];
            GCS::Point& l2p2 = Points[Geoms[geoId2].endPointId];
            int tag = ++ConstraintsCounter;
            GCSsys.addConstraintPointOnLine(l2p1, l1, tag);
            GCSsys.addConstraintPointOnLine(l2p2, l1, tag);
            return ConstraintsCounter;
        }
        else {
            std::swap(geoId1, geoId2);
        }
    }

    if (Geoms[geoId1].type == Line) {
        GCS::Line& l = Lines[Geoms[geoId1].index];
        if (Geoms[geoId2].type == Arc) {
            GCS::Arc& a = Arcs[Geoms[geoId2].index];
            int tag = ++ConstraintsCounter;
            GCSsys.addConstraintTangent(l, a, tangentSide(orientation, l, a), tag);
            return ConstraintsCounter;
        }
        else if (Geoms[geoId2].type == Circle) {
            GCS::Circle& c = Circles[Geoms[geoId2].index];
            int tag = ++ConstraintsCounter;
            GCSsys.addConstraintTangent(l, c, tangentSide(orientation, l, c), tag);
            return ConstraintsCounter;
        }
        else if (Geoms[geoId2].type == Ellipse) {
            GCS::Ellipse& e = Ellipses[Geoms[geoId2].index];
            int tag = ++ConstraintsCounter;
            GCSsys.addConstraintTangent(l, e, tag);
            return ConstraintsCounter;
        }
        else if (Geoms[geoId2].type == ArcOfEllipse) {
            GCS::ArcOfEllipse& a = ArcsOfEllipse[Geoms[geoId2].index];
            int tag = ++ConstraintsCounter;
            GCSsys.addConstraintTangent(l, a, tag);
            return ConstraintsCounter;
        }
        else if (Geoms[geoId2].type == BSpline) {
            Base::Console().error(
                "Direct tangency constraint between line and B-spline is not "
                "supported. Use tangent-via-point instead."
            );
            return -1;
        }
    }
    else if (Geoms[geoId1].type == Circle) {
        GCS::Circle& c = Circles[Geoms[geoId1].index];
        if (Geoms[geoId2].type == Circle) {
            GCS::Circle& c2 = Circles[Geoms[geoId2].index];
            int tag = ++ConstraintsCounter;
            GCSsys.addConstraintTangent(c, c2, tag);
            return ConstraintsCounter;
        }
        else if (Geoms[geoId2].type == Ellipse) {
            Base::Console().error(
                "Direct tangency constraint between circle and ellipse is not "
                "supported. Use tangent-via-point instead."
            );
            return -1;
        }
        else if (Geoms[geoId2].type == Arc) {
            GCS::Arc& a = Arcs[Geoms[geoId2].index];
            int tag = ++ConstraintsCounter;
            GCSsys.addConstraintTangent(c, a, tag);
            return ConstraintsCounter;
        }
        else if (Geoms[geoId2].type == BSpline) {
            Base::Console().error(
                "Direct tangency constraint between circle and B-spline is not "
                "supported. Use tangent-via-point instead."
            );
            return -1;
        }
    }
    else if (Geoms[geoId1].type == Ellipse) {
        if (Geoms[geoId2].type == Circle) {
            Base::Console().error(
                "Direct tangency constraint between circle and ellipse is not "
                "supported. Use tangent-via-point instead."
            );
            return -1;
        }
        else if (Geoms[geoId2].type == Arc) {
            Base::Console().error(
                "Direct tangency constraint between arc and ellipse is not "
                "supported. Use tangent-via-point instead."
            );
            return -1;
        }
        else if (Geoms[geoId2].type == BSpline) {
            Base::Console().error(
                "Direct tangency constraint between ellipse and B-spline is not "
                "supported. Use tangent-via-point instead."
            );
            return -1;
        }
    }
    else if (Geoms[geoId1].type == Arc) {
        GCS::Arc& a = Arcs[Geoms[geoId1].index];
        if (Geoms[geoId2].type == Circle) {
            GCS::Circle& c = Circles[Geoms[geoId2].index];
            int tag = ++ConstraintsCounter;
            GCSsys.addConstraintTangent(c, a, tag);
            return ConstraintsCounter;
        }
        else if (Geoms[geoId2].type == Ellipse) {
            Base::Console().error(
                "Direct tangency constraint between arc and ellipse is not "
                "supported. Use tangent-via-point instead."
            );
            return -1;
        }
        else if (Geoms[geoId2].type == Arc) {
            GCS::Arc& a2 = Arcs[Geoms[geoId2].index];
            int tag = ++ConstraintsCounter;
            GCSsys.addConstraintTangent(a, a2, tag);
            return ConstraintsCounter;
        }
        else if (Geoms[geoId2].type == BSpline) {
            Base::Console().error(
                "Direct tangency constraint between arc and B-spline is not "
                "supported. Use tangent-via-point instead."
            );
            return -1;
        }
    }
    else if (Geoms[geoId1].type == BSpline) {
        Base::Console().error(
            "Direct tangency constraint including B-splines is not "
            "supported. Use tangent-via-point instead."
        );
        return -1;
    }

    return -1;
}

void Sketch::buildTangentContactPoints(
    const std::vector<Constraint*>& constraintList,
    const std::vector<bool>& unenforceableConstraints
)
{
    // FreeCAD-CH (ops#1453, notes/sketcher-robustness-1455.md part 1a). An edge-to-edge Tangent
    // of a line, circle or arc pair gets a contact point when an end of one of its curves is held
    // on the other one by the constraints that go into this solve:
    //  (i)   a Coincident with an end of the other curve,
    //  (ii)  a PointOnObject on the other curve,
    //  (iii) a chain of Coincidents to a point for which (i) or (ii) holds,
    //  (iv)  the other curve is external and the chain holds an external point lying on it
    //        (judged here, at each set-up).
    // The first held end wins: the first curve's start, its end, then the second curve's.
    // FreeCAD-CH (ops#1471, notes/fillet-runon-arc-in-pieces-1471.md D0): with no such end,
    //  (v)   the first point of a PointOnObject on one of the curves that (i)-(iv) hold on the
    //        other: a circle through an outside vertex that lies on the outside line it touches.
    // The angle at such a point is far sharper than the edge form's gap: a circle that slid along the
    // line by s crosses it by s^2 / 2r and is s / r off at the point. A sketch solved before (v) can be
    // saved so, and there an edit of something else must not move the circle, nor find it unmet. So
    // when each of these Tangents is met as drawn to the edge form's bar, but not at the point, they
    // stay in the edge form (HeldTangents::UnlessMet; SketchObject::solve asks for the point when that
    // does not solve). Outside geometry that moved leaves one unmet as drawn: it is given at the point.
    // A point that an endpoint-to-curve Tangent or Perpendicular alone holds on a curve is not looked
    // for: such a pair keeps the edge form.
    tangentContactPoints.clear();
    tangentAtHeldPointFound = false;
    heldTangentMetAsDrawn = false;

    const int geoCount = static_cast<int>(Geoms.size());
    const int pointCount = static_cast<int>(Points.size());
    auto toIndex = [geoCount](int geoId) {
        const int index = geoId < 0 ? geoId + geoCount : geoId;
        return (geoId != GeoEnum::GeoUndef && index >= 0 && index < geoCount) ? index : -1;
    };
    auto inSolve = [&](size_t i) {
        const Constraint* constr = constraintList[i];
        return i < unenforceableConstraints.size() && !unenforceableConstraints[i]
            && constr->isActive && constr->isDriving && constr->Type != Block;
    };
    auto isCurve = [this](int index) {
        const GeoType type = Geoms[index].type;
        return type == Line || type == Arc || type == Circle;
    };

    std::vector<size_t> tangents;
    for (size_t i = 0; i < constraintList.size(); ++i) {
        const Constraint* constr = constraintList[i];
        if (constr->Type != Tangent || constr->FirstPos != PointPos::none
            || constr->SecondPos != PointPos::none || constr->Third != GeoEnum::GeoUndef
            || !inSolve(i)) {
            continue;
        }
        const int first = toIndex(constr->First);
        const int second = toIndex(constr->Second);
        if (first < 0 || second < 0 || first == second || !isCurve(first) || !isCurve(second)
            || (Geoms[first].type == Line && Geoms[second].type == Line)) {
            continue;
        }
        tangents.push_back(i);
    }
    if (tangents.empty()) {
        return;
    }

    // Coincidence classes of the solver points, over point-to-point Coincidents only
    std::vector<int> parent(pointCount);
    for (int p = 0; p < pointCount; ++p) {
        parent[p] = p;
    }
    auto root = [&parent](int p) {
        while (parent[p] != p) {
            parent[p] = parent[parent[p]];
            p = parent[p];
        }
        return p;
    };
    auto pointOf = [&](int geoId, PointPos pos) {
        const int index = toIndex(geoId);
        const int id = index < 0 ? -1 : getPointId(index, pos);
        return id < pointCount ? id : -1;
    };
    std::vector<std::pair<int, int>> onObject;  // (point, curve index)
    for (size_t i = 0; i < constraintList.size(); ++i) {
        if (!inSolve(i)) {
            continue;
        }
        const Constraint* constr = constraintList[i];
        if (constr->Type == Coincident) {
            const int p1 = pointOf(constr->First, constr->FirstPos);
            const int p2 = pointOf(constr->Second, constr->SecondPos);
            if (p1 >= 0 && p2 >= 0) {
                parent[root(p1)] = root(p2);
            }
        }
        else if (constr->Type == PointOnObject) {
            const int p = pointOf(constr->First, constr->FirstPos);
            const int curve = toIndex(constr->Second);
            if (p >= 0 && curve >= 0) {
                onObject.emplace_back(p, curve);
            }
        }
    }

    std::vector<int> owner(pointCount, -1);
    for (int g = 0; g < geoCount; ++g) {
        for (int id : {Geoms[g].startPointId, Geoms[g].midPointId, Geoms[g].endPointId}) {
            if (id >= 0 && id < pointCount) {
                owner[id] = g;
            }
        }
    }
    auto distanceToCurve = [this](int pointId, int curve) {
        const GCS::Point& p = Points[pointId];
        const GeoDef& def = Geoms[curve];
        if (def.type == Line) {
            const GCS::Line& line = Lines[def.index];
            if (std::hypot(*line.p2.x - *line.p1.x, *line.p2.y - *line.p1.y)
                < Precision::Confusion()) {
                return std::numeric_limits<double>::infinity();
            }
            return std::abs(signedDistanceToLine(line, *p.x, *p.y));
        }
        const GCS::Circle& circle = def.type == Arc
            ? static_cast<const GCS::Circle&>(Arcs[def.index])
            : Circles[def.index];
        return std::abs(std::hypot(*p.x - *circle.center.x, *p.y - *circle.center.y) - *circle.rad);
    };
    auto heldOn = [&](int pointId, int curve) {
        const int cls = root(pointId);
        const GeoDef& other = Geoms[curve];
        for (int end : {other.startPointId, other.endPointId}) {
            if (end >= 0 && end < pointCount && end != pointId && root(end) == cls) {
                return true;  // (i), (iii)
            }
        }
        for (const auto& [point, onCurve] : onObject) {
            if (onCurve == curve && root(point) == cls) {
                return true;  // (ii), (iii)
            }
        }
        if (other.external) {
            for (int q = 0; q < pointCount; ++q) {
                if (owner[q] >= 0 && owner[q] != curve && Geoms[owner[q]].external
                    && root(q) == cls && distanceToCurve(q, curve) < Precision::Confusion()) {
                    return true;  // (iv)
                }
            }
        }
        return false;
    };

    // the gap or overlap the edge form of the Tangent sees between two curves as drawn
    auto edgeMiss = [&](int first, int second) {
        if (Geoms[first].type == Line) {
            std::swap(first, second);
        }
        auto radiusOf = [this](int curve) {
            const GeoDef& def = Geoms[curve];
            return def.type == Arc ? *Arcs[def.index].rad : *Circles[def.index].rad;
        };
        const int centre = Geoms[first].midPointId;
        if (Geoms[second].type == Line) {
            return std::abs(distanceToCurve(centre, second) - radiusOf(first));
        }
        const GCS::Point& c1 = Points[centre];
        const GCS::Point& c2 = Points[Geoms[second].midPointId];
        const double apart = std::hypot(*c1.x - *c2.x, *c1.y - *c2.y);
        const double r1 = radiusOf(first);
        const double r2 = radiusOf(second);
        return std::min(std::abs(apart - (r1 + r2)), std::abs(apart - std::abs(r1 - r2)));
    };

    std::vector<std::pair<const Constraint*, int>> atThirdPoint;  // (v)
    bool metAsDrawn = true;
    bool metAtThePoint = true;
    for (size_t i : tangents) {
        const Constraint* constr = constraintList[i];
        const int first = toIndex(constr->First);
        const int second = toIndex(constr->Second);
        int contact = -1;
        for (const auto& [curve, other] : {std::pair {first, second}, std::pair {second, first}}) {
            for (int end : {Geoms[curve].startPointId, Geoms[curve].endPointId}) {
                if (contact < 0 && end >= 0 && end < pointCount && heldOn(end, other)) {
                    contact = end;
                }
            }
        }
        if (contact >= 0) {
            tangentContactPoints.emplace(constr, contact);
        }
        else if (heldTangents != HeldTangents::Never) {
            // never a centre of the pair: held on a curve too, it is no place the curves touch
            auto isCentreOf = [&](int point, int curve) {
                const int centre = Geoms[curve].type == Line ? -1 : Geoms[curve].midPointId;
                return centre >= 0 && centre < pointCount && root(centre) == root(point);
            };
            for (const auto& [point, onCurve] : onObject) {
                if ((onCurve == first || onCurve == second) && !isCentreOf(point, first)
                    && !isCentreOf(point, second)
                    && heldOn(point, onCurve == first ? second : first)) {
                    constexpr double bar = 1e-7;  // what a repeated constraint may miss by (ops#656)
                    const double angle = GCSsys.calculateAngleViaPoint(
                        *getGCSCurveByGeoId(first), *getGCSCurveByGeoId(second), Points[point]);
                    metAsDrawn = metAsDrawn && distanceToCurve(point, first) <= bar
                        && distanceToCurve(point, second) <= bar && edgeMiss(first, second) <= bar;
                    metAtThePoint = metAtThePoint
                        && std::abs(std::remainder(angle, std::numbers::pi)) <= bar;
                    atThirdPoint.emplace_back(constr, point);
                    break;
                }
            }
        }
    }
    if (atThirdPoint.empty()) {
        return;
    }
    if (heldTangents == HeldTangents::UnlessMet && metAsDrawn && !metAtThePoint) {
        heldTangentMetAsDrawn = true;
        return;
    }
    tangentAtHeldPointFound = true;
    tangentContactPoints.insert(atThirdPoint.begin(), atThirdPoint.end());
}

int Sketch::addTangentAtContactPoint(
    int geoId1,
    int geoId2,
    ConstraintOrientation orientation,
    int pointId
)
{
    using std::numbers::pi;
    geoId1 = checkGeoId(geoId1);
    geoId2 = checkGeoId(geoId2);
    if (pointId < 0 || pointId >= static_cast<int>(Points.size())) {
        return -1;
    }
    if (Geoms[geoId2].type == Line) {
        std::swap(geoId1, geoId2);
    }
    auto isCircular = [](GeoType type) {
        return type == Arc || type == Circle;
    };
    const GeoType type1 = Geoms[geoId1].type;
    const GeoType type2 = Geoms[geoId2].type;
    if (!isCircular(type2) || !(type1 == Line || isCircular(type1))) {
        return -1;
    }
    GCS::Curve* crv1 = getGCSCurveByGeoId(geoId1);
    GCS::Curve* crv2 = getGCSCurveByGeoId(geoId2);
    if (!crv1 || !crv2) {
        return -1;
    }
    auto* circle2 = static_cast<GCS::Circle*>(crv2);

    // The side is the one the edge form takes (addTangentConstraint, System::addConstraintTangent),
    // never a fresh guess, so the two forms cannot disagree. The normals (Geo.cpp) are a line's
    // counter-clockwise normal and a circle's from the point to its centre: angle 0 when they agree.
    double angle = pi;
    if (type1 == Line) {
        if (tangentSide(orientation, Lines[Geoms[geoId1].index], *circle2)) {
            angle = 0.0;
        }
    }
    else {
        auto* circle1 = static_cast<GCS::Circle*>(crv1);
        const double distance = std::hypot(
            *circle2->center.x - *circle1->center.x,
            *circle2->center.y - *circle1->center.y
        );
        if (distance < Precision::Confusion()) {
            return -1;  // concentric: no single contact point
        }
        if (distance < *circle1->rad || distance < *circle2->rad) {
            angle = 0.0;  // internal, as System::addConstraintTangent decides it
        }
    }

    // A drawing far from that side (over 45 degrees) keeps the edge form.
    const double drawn = GCSsys.calculateAngleViaPoint(*crv1, *crv2, Points[pointId]);
    if (!(std::abs(std::remainder(drawn - angle, 2 * pi)) <= pi / 4)) {
        return -1;
    }

    auto* value = new double(angle);
    FixParameters.push_back(value);
    int tag = ++ConstraintsCounter;
    GCSsys.addConstraintAngleViaPoint(*crv1, *crv2, Points[pointId], value, tag, true);
    return ConstraintsCounter;
}

int Sketch::addTangentLineAtBSplineKnotConstraint(
    int checkedlinegeoId,
    int checkedbsplinegeoId,
    int checkedknotgeoid
)
{
    GCS::BSpline& b = BSplines[Geoms[checkedbsplinegeoId].index];
    GCS::Line& l = Lines[Geoms[checkedlinegeoId].index];

    size_t knotindex = b.knots.size();

    const auto knotIt = std::ranges::find(b.knotpointGeoids, checkedknotgeoid);

    knotindex = std::distance(b.knotpointGeoids.begin(), knotIt);

    if (knotindex >= b.knots.size()) {
        Base::Console().error("addConstraint: Knot index out-of-range!\n");
        return -1;
    }

    if (b.mult[knotindex] >= b.degree) {
        if (b.periodic || (knotindex > 0 && knotindex < (b.knots.size() - 1))) {
            Base::Console().error(
                "addTangentLineAtBSplineKnotConstraint: cannot set constraint "
                "when B-spline slope is discontinuous at knot!\n"
            );
            return -1;
        }
        else {
            // TODO: Let angle-at-point do the work. Requires a `double * value`
            // return addAngleAtPointConstraint(
            //     linegeoid, PointPos::none,
            //     bsplinegeoid, PointPos::none,
            //     knotgeoId, PointPos::start,
            //     nullptr, Tangent, true);

            // For now we just throw an error.
            Base::Console().error(
                "addTangentLineAtBSplineKnotConstraint: This method cannot set tangent constraints "
                "at end knots of a B-spline. Constrain the start/end points instead.\n"
            );
            return -1;
        }
    }
    else {
        // increases ConstraintsCounter
        int tag
            = Sketch::addPointOnObjectConstraint(checkedknotgeoid, PointPos::start, checkedlinegeoId);
        GCSsys.addConstraintTangentAtBSplineKnot(b, l, knotindex, tag);
        return ConstraintsCounter;
    }
}

int Sketch::addTangentLineEndpointAtBSplineKnotConstraint(
    int checkedlinegeoId,
    PointPos endpointPos,
    int checkedbsplinegeoId,
    int checkedknotgeoid
)
{
    GCS::BSpline& b = BSplines[Geoms[checkedbsplinegeoId].index];
    GCS::Line& l = Lines[Geoms[checkedlinegeoId].index];
    auto pointId = getPointId(checkedlinegeoId, endpointPos);
    auto pointIdKnot = getPointId(checkedknotgeoid, PointPos::start);
    GCS::Point& p = Points[pointId];
    GCS::Point& pk = Points[pointIdKnot];

    size_t knotindex = b.knots.size();

    auto knotIt = std::ranges::find(b.knotpointGeoids, checkedknotgeoid);

    knotindex = std::distance(b.knotpointGeoids.begin(), knotIt);

    if (knotindex >= b.knots.size()) {
        Base::Console().error("addConstraint: Knot index out-of-range!\n");
        return -1;
    }

    if (b.mult[knotindex] >= b.degree) {
        if (b.periodic || (knotindex > 0 && knotindex < (b.knots.size() - 1))) {
            Base::Console().error(
                "addTangentLineEndpointAtBSplineKnotConstraint: cannot set "
                "constraint when B-spline slope is discontinuous at knot!\n"
            );
            return -1;
        }
        else {
            // TODO: Let angle-at-point do the work. Requires a `double * value`
            // return addAngleAtPointConstraint(
            //     linegeoid, endpointPos,
            //     bsplinegeoid, PointPos::none,
            //     knotgeoId, PointPos::start,
            //     nullptr, Tangent, true);

            // For now we just throw an error.
            Base::Console().error(
                "addTangentLineEndpointAtBSplineKnotConstraint: This method "
                "cannot set tangent constraint at end knots of a B-spline. "
                "Constrain the start/end points instead.\n"
            );
            return -1;
        }
    }
    else {
        int tag = ++ConstraintsCounter;
        GCSsys.addConstraintP2PCoincident(p, pk, tag);
        GCSsys.addConstraintTangentAtBSplineKnot(b, l, knotindex, tag);
        return ConstraintsCounter;
    }
}

// This function handles any type of tangent, perpendicular and angle
//  constraint that involves a point.
//  i.e. endpoint-to-curve, endpoint-to-endpoint and tangent-via-point
// geoid1, geoid2 and geoid3 as in the constraint object.
// For perp-ty and tangency, angle is used to lock the direction.
// angle==0 - autodetect direction. +pi/2, -pi/2 - specific direction.
int Sketch::addAngleAtPointConstraint(
    int geoId1,
    PointPos pos1,
    int geoId2,
    PointPos pos2,
    int geoId3,
    PointPos pos3,
    double* value,
    ConstraintType cTyp,
    bool driving
)
{
    using std::numbers::pi;
    if (!(cTyp == Angle || cTyp == Tangent || cTyp == Perpendicular)) {
        // assert(0);//none of the three types. Why are we here??
        return -1;
    }

    bool avp = geoId3 != GeoEnum::GeoUndef;                       // is angle-via-point?
    bool e2c = pos2 == PointPos::none && pos1 != PointPos::none;  // is endpoint-to-curve?
    bool e2e = pos2 != PointPos::none && pos1 != PointPos::none;  // is endpoint-to-endpoint?

    if (!(avp || e2c || e2e)) {
        // assert(0);//none of the three types. Why are we here??
        return -1;
    }

    geoId1 = checkGeoId(geoId1);
    geoId2 = checkGeoId(geoId2);
    if (avp) {
        geoId3 = checkGeoId(geoId3);
    }

    if (Geoms[geoId1].type == Point || Geoms[geoId2].type == Point) {
        Base::Console().error("addAngleAtPointConstraint: one of the curves is a point!\n");
        return -1;
    }

    GCS::Curve* crv1 = getGCSCurveByGeoId(geoId1);
    GCS::Curve* crv2 = getGCSCurveByGeoId(geoId2);
    if (!crv1 || !crv2) {
        Base::Console().error("addAngleAtPointConstraint: getGCSCurveByGeoId returned NULL!\n");
        return -1;
    }

    int pointId = -1;
    if (avp) {
        pointId = getPointId(geoId3, pos3);
    }
    else if (e2e || e2c) {
        pointId = getPointId(geoId1, pos1);
    }

    if (pointId < 0 || pointId >= int(Points.size())) {
        Base::Console().error("addAngleAtPointConstraint: point index out of range.\n");
        return -1;
    }
    GCS::Point& p = Points[pointId];
    GCS::Point* p2 = nullptr;
    if (e2e) {  // we need second point
        int pointId = getPointId(geoId2, pos2);
        if (pointId < 0 || pointId >= int(Points.size())) {
            Base::Console().error("addAngleAtPointConstraint: point index out of range.\n");
            return -1;
        }
        p2 = &(Points[pointId]);
    }

    double* angle = value;

    // For tangency/perpendicularity, we don't just copy the angle.
    // The angle stored for tangency/perpendicularity is offset, so that the options
    //  are -Pi/2 and Pi/2. If value is 0 - this is an indicator of an old sketch.
    //  Use autodetect then.
    // The same functionality is implemented in SketchObject.cpp, where
    //  it is used to permanently lock down the autodecision.
    if (cTyp != Angle) {
        // The same functionality is implemented in SketchObject.cpp, where
        //  it is used to permanently lock down the autodecision.
        // the difference between the datum value and the actual angle to apply.
        // (datum=angle+offset)
        double angleOffset = 0.0;
        // the desired angle value (and we are to decide if 180* should be added to it)
        double angleDesire = 0.0;
        if (cTyp == Tangent) {
            angleOffset = -pi / 2;
            angleDesire = 0.0;
        }
        if (cTyp == Perpendicular) {
            angleOffset = 0;
            angleDesire = pi / 2;
        }

        if (*value == 0.0) {  // autodetect tangency internal/external (and same for perpendicularity)
            double angleErr = GCSsys.calculateAngleViaPoint(*crv1, *crv2, p) - angleDesire;
            // bring angleErr to -pi..pi
            if (angleErr > pi) {
                angleErr -= pi * 2;
            }
            if (angleErr < -pi) {
                angleErr += pi * 2;
            }

            // the autodetector
            if (fabs(angleErr) > pi / 2) {
                angleDesire += pi;
            }

            *angle = angleDesire;
        }
        else {
            *angle = *value - angleOffset;
        }
    }

    int tag = -1;
    // FIXME: Perform construction of any parameters where this method is called instead of here
    if (e2c) {
        if (Geoms[geoId2].type == BSpline) {
            GCS::Point& p1 = Points[getPointId(geoId1, pos1)];
            auto* partBsp = static_cast<GeomBSplineCurve*>(Geoms[geoId2].geo);
            double uNear;
            partBsp->closestParameter(Base::Vector3d(*p1.x, *p1.y, 0.0), uNear);
            double* pointparam = new double(uNear);
            Parameters.push_back(pointparam);
            --ConstraintsCounter;  // Do this just before point-on-object because ConstraintsCounter
                                   // is increased again before being used
            tag = addPointOnObjectConstraint(
                geoId1,
                pos1,
                geoId2,
                pointparam,
                driving
            );  // increases ConstraintsCounter
            GCSsys.addConstraintAngleViaPointAndParam(*crv2, *crv1, p, pointparam, angle, tag, driving);
        }
        else {
            // increases ConstraintsCounter
            tag = Sketch::addPointOnObjectConstraint(
                geoId1,
                pos1,
                geoId2,
                driving
            );  // increases ConstraintsCounter
            GCSsys.addConstraintAngleViaPoint(*crv1, *crv2, p, angle, tag, driving);
        }
    }
    if (e2e) {
        tag = ++ConstraintsCounter;
        GCSsys.addConstraintP2PCoincident(p, *p2, tag, driving);
        if (Geoms[geoId1].type == BSpline && Geoms[geoId2].type == BSpline) {
            GCSsys.addConstraintAngleViaTwoPoints(*crv1, *crv2, p, *p2, angle, tag, driving);
        }
        else {
            GCSsys.addConstraintAngleViaPoint(*crv1, *crv2, p, angle, tag, driving);
        }
    }
    if (avp) {
        tag = ++ConstraintsCounter;
        if (Geoms[geoId1].type == BSpline || Geoms[geoId2].type == BSpline) {
            if (Geoms[geoId1].type == BSpline && Geoms[geoId2].type == BSpline) {
                GCS::Point& p3 = Points[getPointId(geoId3, pos3)];
                auto* partBsp = static_cast<GeomBSplineCurve*>(Geoms[geoId1].geo);
                double uNear;
                partBsp->closestParameter(Base::Vector3d(*p3.x, *p3.y, 0.0), uNear);
                double* pointparam1 = new double(uNear);
                Parameters.push_back(pointparam1);
                --ConstraintsCounter;  // Do this just before point-on-object because
                                       // ConstraintsCounter is increased again before being used
                addPointOnObjectConstraint(
                    geoId3,
                    pos3,
                    geoId1,
                    pointparam1,
                    driving
                );  // increases ConstraintsCounter
                partBsp = static_cast<GeomBSplineCurve*>(Geoms[geoId2].geo);
                partBsp->closestParameter(Base::Vector3d(*p3.x, *p3.y, 0.0), uNear);
                double* pointparam2 = new double(uNear);
                --ConstraintsCounter;  // Do this just before point-on-object because
                                       // ConstraintsCounter is increased again before being used
                addPointOnObjectConstraint(
                    geoId3,
                    pos3,
                    geoId2,
                    pointparam2,
                    driving
                );  // increases ConstraintsCounter
                Parameters.push_back(pointparam2);
                GCSsys.addConstraintAngleViaPointAndTwoParams(
                    *crv1,
                    *crv2,
                    p,
                    pointparam1,
                    pointparam2,
                    angle,
                    tag,
                    driving
                );
            }
            else {
                if (Geoms[geoId1].type != BSpline) {
                    std::swap(geoId1, geoId2);
                    std::swap(crv1, crv2);
                    std::swap(pos1, pos2);
                    // FIXME: Confirm whether or not this is needed
                    // *angle = -*angle;
                }
                GCS::Point& p3 = Points[getPointId(geoId3, pos3)];
                auto* partBsp = static_cast<GeomBSplineCurve*>(Geoms[geoId1].geo);
                double uNear;
                partBsp->closestParameter(Base::Vector3d(*p3.x, *p3.y, 0.0), uNear);
                double* pointparam = new double(uNear);
                Parameters.push_back(pointparam);
                --ConstraintsCounter;  // Do this just before point-on-object because
                                       // ConstraintsCounter is increased again before being used
                addPointOnObjectConstraint(
                    geoId3,
                    pos3,
                    geoId1,
                    pointparam,
                    driving
                );  // increases ConstraintsCounter
                GCSsys.addConstraintAngleViaPointAndParam(*crv1, *crv2, p, pointparam, angle, tag, driving);
            }
        }
        else {
            GCSsys.addConstraintAngleViaPoint(*crv1, *crv2, p, angle, tag, driving);
        }
    }

    return ConstraintsCounter;
}

// FreeCAD-CH (ops#1590): the length of a level or upright line, from its left or lower end as it is now
int Sketch::addDirectedLengthConstraint(int geoId, double* value)
{
    geoId = checkGeoId(geoId);
    if (Geoms[geoId].type != Line) {
        return -1;
    }
    const GCS::Line& l = Lines[Geoms[geoId].index];
    const double dx = *l.p2.x - *l.p1.x;
    const double dy = *l.p2.y - *l.p1.y;
    const bool level = std::abs(dx) > std::abs(dy);
    double* from = level ? l.p1.x : l.p1.y;
    double* to = level ? l.p2.x : l.p2.y;
    if ((level ? dx : dy) < 0.0) {
        std::swap(from, to);
    }
    int tag = ++ConstraintsCounter;
    GCSsys.addConstraintDifference(from, to, value, tag, true);
    return ConstraintsCounter;
}

// line length and arc length constraint
int Sketch::addDistanceConstraint(int geoId, double* value, bool driving)
{
    geoId = checkGeoId(geoId);

    int tag = ++ConstraintsCounter;
    if (Geoms[geoId].type == Line) {
        GCS::Line& l = Lines[Geoms[geoId].index];
        GCSsys.addConstraintP2PDistance(l.p1, l.p2, value, tag, driving);
    }
    else if (Geoms[geoId].type == Arc) {
        GCS::Arc& a = Arcs[Geoms[geoId].index];
        GCSsys.addConstraintArcLength(a, value, tag, driving);
    }
    else {
        return -1;
    }
    return ConstraintsCounter;
}

// point to line or circular distance constraint
int Sketch::addDistanceConstraint(
    int geoId1,
    PointPos pos1,
    int geoId2,
    double* value,
    ConstraintOrientation orientation,
    bool driving
)
{
    geoId1 = checkGeoId(geoId1);
    geoId2 = checkGeoId(geoId2);

    int pointId1 = getPointId(geoId1, pos1);
    if (pointId1 < 0 || pointId1 >= int(Points.size())) {
        return -1;
    }
    GCS::Point& p1 = Points[pointId1];

    if (Geoms[geoId2].type == Line) {
        GCS::Line& l2 = Lines[Geoms[geoId2].index];

        const bool counterClockwise = hasKnownSide(orientation)
            ? orientation.testFlag(ConstraintOrientations::CounterClockwise)
            : signedDistanceToLine(l2, *p1.x, *p1.y) > 0.0;

        int tag = ++ConstraintsCounter;
        GCSsys.addConstraintP2LDistance(p1, l2, value, counterClockwise, tag, driving);
        return ConstraintsCounter;
    }
    else {
        GCS::Circle* c2;
        if (Geoms[geoId2].type == Circle) {
            c2 = &Circles[Geoms[geoId2].index];
        }
        else if (Geoms[geoId2].type == Arc) {
            c2 = &Arcs[Geoms[geoId2].index];
        }
        else {
            return -1;
        }
        int tag = ++ConstraintsCounter;
        GCSsys.addConstraintP2CDistance(p1, *c2, value, tag, driving);
        return ConstraintsCounter;
    }
}

// point to point distance constraint
int Sketch::addDistanceConstraint(
    int geoId1,
    PointPos pos1,
    int geoId2,
    PointPos pos2,
    double* value,
    bool driving
)
{
    geoId1 = checkGeoId(geoId1);
    geoId2 = checkGeoId(geoId2);

    int pointId1 = getPointId(geoId1, pos1);
    int pointId2 = getPointId(geoId2, pos2);

    if (pointId1 >= 0 && pointId1 < int(Points.size()) && pointId2 >= 0
        && pointId2 < int(Points.size())) {
        GCS::Point& p1 = Points[pointId1];
        GCS::Point& p2 = Points[pointId2];

        int tag = ++ConstraintsCounter;
        GCSsys.addConstraintP2PDistance(p1, p2, value, tag, driving);
        return ConstraintsCounter;
    }
    return -1;
}

// circular-(circular or line) distance constraint
int Sketch::addDistanceConstraint(
    int geoId1,
    int geoId2,
    double* value,
    ConstraintOrientation orientation,
    bool driving
)
{
    geoId1 = checkGeoId(geoId1);
    geoId2 = checkGeoId(geoId2);

    if (Geoms[geoId2].type == Line) {
        GCS::Circle* c1;
        if (Geoms[geoId1].type == Circle) {
            c1 = &Circles[Geoms[geoId1].index];
        }
        else if (Geoms[geoId1].type == Arc) {
            c1 = &Arcs[Geoms[geoId1].index];
        }
        else {
            return -1;
        }

        GCS::Line* l = &Lines[Geoms[geoId2].index];

        bool counterClockwise = orientation.testFlag(ConstraintOrientations::CounterClockwise);
        bool internal = orientation.testFlag(ConstraintOrientations::Internal);
        if (!hasKnownSide(orientation)) {
            const double signedDistance = signedDistanceToLine(*l, *c1->center.x, *c1->center.y);
            counterClockwise = signedDistance > 0.0;
            internal = std::abs(signedDistance) < *c1->rad;
        }

        int tag = ++ConstraintsCounter;
        GCSsys.addConstraintC2LDistance(*c1, *l, value, counterClockwise, internal, tag, driving);
        return ConstraintsCounter;
    }
    else {
        GCS::Circle *c1 {}, *c2 {};
        if (Geoms[geoId1].type == Circle) {
            c1 = &Circles[Geoms[geoId1].index];
        }
        else if (Geoms[geoId1].type == Arc) {
            c1 = &Arcs[Geoms[geoId1].index];
        }
        if (Geoms[geoId2].type == Circle) {
            c2 = &Circles[Geoms[geoId2].index];
        }
        else if (Geoms[geoId2].type == Arc) {
            c2 = &Arcs[Geoms[geoId2].index];
        }
        if (c1 == nullptr || c2 == nullptr) {
            return -1;
        }

        int tag = ++ConstraintsCounter;

        std::optional<bool> c1Bigger = std::nullopt;
        if (orientation.testFlag(ConstraintOrientations::Internal)) {
            c1Bigger = false;
        }
        else if (orientation.testFlag(ConstraintOrientations::External)) {
            c1Bigger = true;
        }

        GCSsys.addConstraintC2CDistance(*c1, *c2, value, c1Bigger, tag, driving);
        return ConstraintsCounter;
    }
}


int Sketch::addRadiusConstraint(int geoId, double* value, bool driving)
{
    geoId = checkGeoId(geoId);

    if (Geoms[geoId].type == Circle) {
        GCS::Circle& c = Circles[Geoms[geoId].index];
        int tag = ++ConstraintsCounter;
        GCSsys.addConstraintCircleRadius(c, value, tag, driving);
        return ConstraintsCounter;
    }
    else if (Geoms[geoId].type == Arc) {
        GCS::Arc& a = Arcs[Geoms[geoId].index];
        int tag = ++ConstraintsCounter;
        GCSsys.addConstraintArcRadius(a, value, tag, driving);
        return ConstraintsCounter;
    }
    return -1;
}

int Sketch::addDiameterConstraint(int geoId, double* value, bool driving)
{
    geoId = checkGeoId(geoId);

    if (Geoms[geoId].type == Circle) {
        GCS::Circle& c = Circles[Geoms[geoId].index];
        int tag = ++ConstraintsCounter;
        GCSsys.addConstraintCircleDiameter(c, value, tag, driving);
        return ConstraintsCounter;
    }
    else if (Geoms[geoId].type == Arc) {
        GCS::Arc& a = Arcs[Geoms[geoId].index];
        int tag = ++ConstraintsCounter;
        GCSsys.addConstraintArcDiameter(a, value, tag, driving);
        return ConstraintsCounter;
    }
    return -1;
}

// line orientation angle constraint
int Sketch::addAngleConstraint(int geoId, double* value, bool driving, bool halfTurn)
{
    geoId = checkGeoId(geoId);

    if (Geoms[geoId].type == Line) {
        GCS::Line& l = Lines[Geoms[geoId].index];

        int tag = ++ConstraintsCounter;
        GCSsys.addConstraintP2PAngle(halfTurn ? l.p2 : l.p1, halfTurn ? l.p1 : l.p2, value, tag, driving);
        return ConstraintsCounter;
    }
    else if (Geoms[geoId].type == Arc) {
        GCS::Arc& a = Arcs[Geoms[geoId].index];

        int tag = ++ConstraintsCounter;
        GCSsys.addConstraintL2LAngle(a.center, a.start, a.center, a.end, value, tag, driving);
        return ConstraintsCounter;
    }
    return -1;
}

// line to line angle constraint
int Sketch::addAngleConstraint(int geoId1, int geoId2, double* value, bool driving, bool halfTurn)
{
    geoId1 = checkGeoId(geoId1);
    geoId2 = checkGeoId(geoId2);

    if (Geoms[geoId1].type != Line || Geoms[geoId2].type != Line) {
        return -1;
    }

    GCS::Line& l1 = Lines[Geoms[geoId1].index];
    GCS::Line& l2 = Lines[Geoms[geoId2].index];

    int tag = ++ConstraintsCounter;
    if (halfTurn) {
        GCSsys.addConstraintL2LAngle(l1.p1, l1.p2, l2.p2, l2.p1, value, tag, driving);
    }
    else {
        GCSsys.addConstraintL2LAngle(l1, l2, value, tag, driving);
    }
    return ConstraintsCounter;
}

// line to line angle constraint (with explicitly given start points)
int Sketch::addAngleConstraint(
    int geoId1,
    PointPos pos1,
    int geoId2,
    PointPos pos2,
    double* value,
    bool driving,
    bool halfTurn
)
{
    geoId1 = checkGeoId(geoId1);
    geoId2 = checkGeoId(geoId2);

    if (Geoms[geoId1].type != Line || Geoms[geoId2].type != Line) {
        return -1;
    }

    GCS::Point *l1p1 = nullptr, *l1p2 = nullptr;
    if (pos1 == PointPos::start) {
        l1p1 = &Points[Geoms[geoId1].startPointId];
        l1p2 = &Points[Geoms[geoId1].endPointId];
    }
    else if (pos1 == PointPos::end) {
        l1p1 = &Points[Geoms[geoId1].endPointId];
        l1p2 = &Points[Geoms[geoId1].startPointId];
    }

    GCS::Point *l2p1 = nullptr, *l2p2 = nullptr;
    if (pos2 == PointPos::start) {
        l2p1 = &Points[Geoms[geoId2].startPointId];
        l2p2 = &Points[Geoms[geoId2].endPointId];
    }
    else if (pos2 == PointPos::end) {
        l2p1 = &Points[Geoms[geoId2].endPointId];
        l2p2 = &Points[Geoms[geoId2].startPointId];
    }

    if (!l1p1 || !l2p1) {
        return -1;
    }
    if (halfTurn) {
        std::swap(l2p1, l2p2);
    }

    int tag = ++ConstraintsCounter;
    GCSsys.addConstraintL2LAngle(*l1p1, *l1p2, *l2p1, *l2p2, value, tag, driving);
    return ConstraintsCounter;
}


int Sketch::addEqualConstraint(int geoId1, int geoId2)
{
    geoId1 = checkGeoId(geoId1);
    geoId2 = checkGeoId(geoId2);

    if (Geoms[geoId1].type == Line && Geoms[geoId2].type == Line) {
        GCS::Line& l1 = Lines[Geoms[geoId1].index];
        GCS::Line& l2 = Lines[Geoms[geoId2].index];

        int tag = ++ConstraintsCounter;
        GCSsys.addConstraintEqualLength(l1, l2, tag);
        return ConstraintsCounter;
    }

    if (Geoms[geoId2].type == Circle) {
        if (Geoms[geoId1].type == Circle) {
            GCS::Circle& c1 = Circles[Geoms[geoId1].index];
            GCS::Circle& c2 = Circles[Geoms[geoId2].index];
            int tag = ++ConstraintsCounter;
            GCSsys.addConstraintEqualRadius(c1, c2, tag);
            return ConstraintsCounter;
        }
        else {
            std::swap(geoId1, geoId2);
        }
    }

    if (Geoms[geoId2].type == Ellipse) {
        if (Geoms[geoId1].type == Ellipse) {
            GCS::Ellipse& e1 = Ellipses[Geoms[geoId1].index];
            GCS::Ellipse& e2 = Ellipses[Geoms[geoId2].index];
            int tag = ++ConstraintsCounter;
            GCSsys.addConstraintEqualRadii(e1, e2, tag);
            return ConstraintsCounter;
        }
        else {
            std::swap(geoId1, geoId2);
        }
    }

    if (Geoms[geoId1].type == Circle) {
        GCS::Circle& c1 = Circles[Geoms[geoId1].index];
        if (Geoms[geoId2].type == Arc) {
            GCS::Arc& a2 = Arcs[Geoms[geoId2].index];
            int tag = ++ConstraintsCounter;
            GCSsys.addConstraintEqualRadius(c1, a2, tag);
            return ConstraintsCounter;
        }
    }

    if (Geoms[geoId1].type == Arc && Geoms[geoId2].type == Arc) {
        GCS::Arc& a1 = Arcs[Geoms[geoId1].index];
        GCS::Arc& a2 = Arcs[Geoms[geoId2].index];
        int tag = ++ConstraintsCounter;
        GCSsys.addConstraintEqualRadius(a1, a2, tag);
        return ConstraintsCounter;
    }

    if (Geoms[geoId2].type == ArcOfEllipse) {
        if (Geoms[geoId1].type == ArcOfEllipse) {
            GCS::ArcOfEllipse& a1 = ArcsOfEllipse[Geoms[geoId1].index];
            GCS::ArcOfEllipse& a2 = ArcsOfEllipse[Geoms[geoId2].index];
            int tag = ++ConstraintsCounter;
            GCSsys.addConstraintEqualRadii(a1, a2, tag);
            return ConstraintsCounter;
        }
    }

    if (Geoms[geoId2].type == ArcOfHyperbola) {
        if (Geoms[geoId1].type == ArcOfHyperbola) {
            GCS::ArcOfHyperbola& a1 = ArcsOfHyperbola[Geoms[geoId1].index];
            GCS::ArcOfHyperbola& a2 = ArcsOfHyperbola[Geoms[geoId2].index];
            int tag = ++ConstraintsCounter;
            GCSsys.addConstraintEqualRadii(a1, a2, tag);
            return ConstraintsCounter;
        }
    }

    if (Geoms[geoId2].type == ArcOfParabola) {
        if (Geoms[geoId1].type == ArcOfParabola) {
            GCS::ArcOfParabola& a1 = ArcsOfParabola[Geoms[geoId1].index];
            GCS::ArcOfParabola& a2 = ArcsOfParabola[Geoms[geoId2].index];
            int tag = ++ConstraintsCounter;
            GCSsys.addConstraintEqualFocus(a1, a2, tag);
            return ConstraintsCounter;
        }
    }

    if (Geoms[geoId1].type == Ellipse) {
        GCS::Ellipse& e1 = Ellipses[Geoms[geoId1].index];
        if (Geoms[geoId2].type == ArcOfEllipse) {
            GCS::ArcOfEllipse& a2 = ArcsOfEllipse[Geoms[geoId2].index];
            int tag = ++ConstraintsCounter;
            GCSsys.addConstraintEqualRadii(a2, e1, tag);
            return ConstraintsCounter;
        }
    }

    Base::Console().warning(
        "Equality constraints between %s and %s are not supported.\n",
        nameByType(Geoms[geoId1].type),
        nameByType(Geoms[geoId2].type)
    );
    return -1;
}

// point on object constraint
int Sketch::addPointOnObjectConstraint(int geoId1, PointPos pos1, int geoId2, bool driving)
{
    geoId1 = checkGeoId(geoId1);
    geoId2 = checkGeoId(geoId2);

    int pointId1 = getPointId(geoId1, pos1);

    if (pointId1 >= 0 && pointId1 < int(Points.size())) {
        GCS::Point& p1 = Points[pointId1];

        if (Geoms[geoId2].type == Line) {
            GCS::Line& l2 = Lines[Geoms[geoId2].index];
            int tag = ++ConstraintsCounter;
            GCSsys.addConstraintPointOnLine(p1, l2, tag, driving);
            return ConstraintsCounter;
        }
        else if (Geoms[geoId2].type == Arc) {
            GCS::Arc& a = Arcs[Geoms[geoId2].index];
            int tag = ++ConstraintsCounter;
            GCSsys.addConstraintPointOnArc(p1, a, tag, driving);
            return ConstraintsCounter;
        }
        else if (Geoms[geoId2].type == Circle) {
            GCS::Circle& c = Circles[Geoms[geoId2].index];
            int tag = ++ConstraintsCounter;
            GCSsys.addConstraintPointOnCircle(p1, c, tag, driving);
            return ConstraintsCounter;
        }
        else if (Geoms[geoId2].type == Ellipse) {
            GCS::Ellipse& e = Ellipses[Geoms[geoId2].index];
            int tag = ++ConstraintsCounter;
            GCSsys.addConstraintPointOnEllipse(p1, e, tag, driving);
            return ConstraintsCounter;
        }
        else if (Geoms[geoId2].type == ArcOfEllipse) {
            GCS::ArcOfEllipse& a = ArcsOfEllipse[Geoms[geoId2].index];
            int tag = ++ConstraintsCounter;
            GCSsys.addConstraintPointOnEllipse(p1, a, tag, driving);
            return ConstraintsCounter;
        }
        else if (Geoms[geoId2].type == ArcOfHyperbola) {
            GCS::ArcOfHyperbola& a = ArcsOfHyperbola[Geoms[geoId2].index];
            int tag = ++ConstraintsCounter;
            GCSsys.addConstraintPointOnHyperbolicArc(p1, a, tag, driving);
            return ConstraintsCounter;
        }
        else if (Geoms[geoId2].type == ArcOfParabola) {
            GCS::ArcOfParabola& a = ArcsOfParabola[Geoms[geoId2].index];
            int tag = ++ConstraintsCounter;
            GCSsys.addConstraintPointOnParabolicArc(p1, a, tag, driving);
            return ConstraintsCounter;
        }
    }
    return -1;
}

int Sketch::addPointOnObjectConstraint(int geoId1, PointPos pos1, int geoId2, double* pointparam, bool driving)
{
    geoId1 = checkGeoId(geoId1);
    geoId2 = checkGeoId(geoId2);

    int pointId1 = getPointId(geoId1, pos1);

    if (pointId1 >= 0 && pointId1 < int(Points.size())) {
        GCS::Point& p1 = Points[pointId1];

        if (Geoms[geoId2].type == BSpline) {
            GCS::BSpline& b = BSplines[Geoms[geoId2].index];
            int tag = ++ConstraintsCounter;
            auto partBsp = static_cast<GeomBSplineCurve*>(Geoms[geoId2].geo);
            double uNear;
            partBsp->closestParameter(Base::Vector3d(*p1.x, *p1.y, 0.0), uNear);
            *pointparam = uNear;
            GCSsys.addConstraintPointOnBSpline(p1, b, pointparam, tag, driving);

            return ConstraintsCounter;
        }
    }
    return -1;
}

// symmetric points constraint
int Sketch::addSymmetricConstraint(int geoId1, PointPos pos1, int geoId2, PointPos pos2, int geoId3)
{
    geoId1 = checkGeoId(geoId1);
    geoId2 = checkGeoId(geoId2);
    geoId3 = checkGeoId(geoId3);

    if (Geoms[geoId3].type != Line) {
        return -1;
    }

    // Special handling for arc endpoint symmetry when the arc's center is on the symmetry axis.
    // In this specific geometric configuration, the perpendicularity part of the symmetry
    // constraint is inherently redundant. Applying it would lead to solver errors.
    // We detect this case and add only the midpoint-on-line part of the constraint,
    // which is sufficient to enforce symmetry without causing redundancy.

    // Step 1: Check if the two points (p1, p2) are endpoints of the same arc.
    // We iterate through all geometries to find an arc whose start/end points match our input
    // points.
    int arcGeoId = -1;
    for (int i = 0; i < (int)Geoms.size(); ++i) {
        if (Geoms[i].type == Arc) {
            int arcStartPointId = Geoms[i].startPointId;
            int arcEndPointId = Geoms[i].endPointId;

            int p1_Id = getPointId(geoId1, pos1);
            int p2_Id = getPointId(geoId2, pos2);

            if ((p1_Id == arcStartPointId && p2_Id == arcEndPointId)
                || (p1_Id == arcEndPointId && p2_Id == arcStartPointId)) {
                arcGeoId = i;
                break;
            }
        }
    }

    if (arcGeoId != -1) {
        // Step 2: We found the arc. Now check if its center lies on the symmetry line.
        int centerPointId = Geoms[arcGeoId].midPointId;
        GCS::Point& center = Points[centerPointId];
        GCS::Line& l = Lines[Geoms[geoId3].index];  // The symmetry line

        double dx = *l.p2.x - *l.p1.x;
        double dy = *l.p2.y - *l.p1.y;
        double line_len_sq = dx * dx + dy * dy;

        if (line_len_sq > Precision::SquareConfusion()) {
            double area = (*center.x - *l.p1.x) * dy - (*center.y - *l.p1.y) * dx;
            if (std::abs(area) / sqrt(line_len_sq) < Precision::Confusion()) {
                // The center IS on the symmetry line. This is the degenerate case.
                // Weaken the constraint by only adding the midpoint part.
                int pointId1 = getPointId(geoId1, pos1);
                int pointId2 = getPointId(geoId2, pos2);
                GCS::Point& p1 = Points[pointId1];
                GCS::Point& p2 = Points[pointId2];
                int tag = ++ConstraintsCounter;
                // addConstraintMidpointOnLine is a GCS::System method, but we can call it from
                // here.
                GCSsys.addConstraintMidpointOnLine(p1, p2, l.p1, l.p2, tag);
                return ConstraintsCounter;
            }
        }
    }

    int pointId1 = getPointId(geoId1, pos1);
    int pointId2 = getPointId(geoId2, pos2);

    if (pointId1 >= 0 && pointId1 < int(Points.size()) && pointId2 >= 0
        && pointId2 < int(Points.size())) {
        GCS::Point& p1 = Points[pointId1];
        GCS::Point& p2 = Points[pointId2];
        GCS::Line& l = Lines[Geoms[geoId3].index];
        int tag = ++ConstraintsCounter;
        GCSsys.addConstraintP2PSymmetric(p1, p2, l, tag);
        return ConstraintsCounter;
    }
    return -1;
}

int Sketch::addSymmetricConstraint(
    int geoId1,
    PointPos pos1,
    int geoId2,
    PointPos pos2,
    int geoId3,
    PointPos pos3
)
{
    geoId1 = checkGeoId(geoId1);
    geoId2 = checkGeoId(geoId2);
    geoId3 = checkGeoId(geoId3);

    int pointId1 = getPointId(geoId1, pos1);
    int pointId2 = getPointId(geoId2, pos2);
    int pointId3 = getPointId(geoId3, pos3);

    if (pointId1 >= 0 && pointId1 < int(Points.size()) && pointId2 >= 0
        && pointId2 < int(Points.size()) && pointId3 >= 0 && pointId3 < int(Points.size())) {
        GCS::Point& p1 = Points[pointId1];
        GCS::Point& p2 = Points[pointId2];
        GCS::Point& p = Points[pointId3];
        int tag = ++ConstraintsCounter;
        GCSsys.addConstraintP2PSymmetric(p1, p2, p, tag);
        return ConstraintsCounter;
    }
    return -1;
}

int Sketch::addSnellsLawConstraint(
    int geoIdRay1,
    PointPos posRay1,
    int geoIdRay2,
    PointPos posRay2,
    int geoIdBnd,
    double* value,
    double* secondvalue,
    bool driving
)
{

    geoIdRay1 = checkGeoId(geoIdRay1);
    geoIdRay2 = checkGeoId(geoIdRay2);
    geoIdBnd = checkGeoId(geoIdBnd);

    if (Geoms[geoIdRay1].type == Point || Geoms[geoIdRay2].type == Point) {
        Base::Console().error("addSnellsLawConstraint: point is not a curve. Not applicable!\n");
        return -1;
    }

    GCS::Curve* ray1 = getGCSCurveByGeoId(geoIdRay1);
    GCS::Curve* ray2 = getGCSCurveByGeoId(geoIdRay2);
    GCS::Curve* boundary = getGCSCurveByGeoId(geoIdBnd);
    if (!ray1 || !ray2 || !boundary) {
        Base::Console().error("addSnellsLawConstraint: getGCSCurveByGeoId returned NULL!\n");
        return -1;
    }

    int pointId1 = getPointId(geoIdRay1, posRay1);
    int pointId2 = getPointId(geoIdRay2, posRay2);
    if (pointId1 < 0 || pointId1 >= int(Points.size()) || pointId2 < 0
        || pointId2 >= int(Points.size())) {
        Base::Console().error("addSnellsLawConstraint: point index out of range.\n");
        return -1;
    }
    GCS::Point& p1 = Points[pointId1];

    // add the parameters (refractive indexes)
    // n1 uses the place hold by n2divn1, so that is retrievable in updateNonDrivingConstraints
    double* n1 = value;
    double* n2 = secondvalue;

    double n2divn1 = *value;

    if (fabs(n2divn1) >= 1.0) {
        *n2 = n2divn1;
        *n1 = 1.0;
    }
    else {
        *n2 = 1.0;
        *n1 = 1 / n2divn1;
    }

    int tag = -1;
    // increases ConstraintsCounter
    // tag = Sketch::addPointOnObjectConstraint(geoIdRay1, posRay1, geoIdBnd);
    tag = ++ConstraintsCounter;
    // GCSsys.addConstraintP2PCoincident(p1, p2, tag);
    GCSsys.addConstraintSnellsLaw(
        *ray1,
        *ray2,
        *boundary,
        p1,
        n1,
        n2,
        posRay1 == PointPos::start,
        posRay2 == PointPos::end,
        tag,
        driving
    );
    return ConstraintsCounter;
}


int Sketch::addInternalAlignmentEllipseMajorDiameter(int geoId1, int geoId2)
{
    std::swap(geoId1, geoId2);

    geoId1 = checkGeoId(geoId1);
    geoId2 = checkGeoId(geoId2);

    if (Geoms[geoId1].type != Ellipse && Geoms[geoId1].type != ArcOfEllipse) {
        return -1;
    }
    if (Geoms[geoId2].type != Line) {
        return -1;
    }

    int pointId1 = getPointId(geoId2, PointPos::start);
    int pointId2 = getPointId(geoId2, PointPos::end);

    if (pointId1 >= 0 && pointId1 < int(Points.size()) && pointId2 >= 0
        && pointId2 < int(Points.size())) {
        GCS::Point& p1 = Points[pointId1];
        GCS::Point& p2 = Points[pointId2];

        if (Geoms[geoId1].type == Ellipse) {
            GCS::Ellipse& e1 = Ellipses[Geoms[geoId1].index];

            // constraints
            // 1. start point with ellipse -a
            // 2. end point with ellipse +a
            int tag = ++ConstraintsCounter;
            GCSsys.addConstraintInternalAlignmentEllipseMajorDiameter(e1, p1, p2, tag);
            return ConstraintsCounter;
        }
        else {
            GCS::ArcOfEllipse& a1 = ArcsOfEllipse[Geoms[geoId1].index];

            int tag = ++ConstraintsCounter;
            GCSsys.addConstraintInternalAlignmentEllipseMajorDiameter(a1, p1, p2, tag);
            return ConstraintsCounter;
        }
    }
    return -1;
}

int Sketch::addInternalAlignmentEllipseMinorDiameter(int geoId1, int geoId2)
{
    std::swap(geoId1, geoId2);

    geoId1 = checkGeoId(geoId1);
    geoId2 = checkGeoId(geoId2);

    if (Geoms[geoId1].type != Ellipse && Geoms[geoId1].type != ArcOfEllipse) {
        return -1;
    }
    if (Geoms[geoId2].type != Line) {
        return -1;
    }

    int pointId1 = getPointId(geoId2, PointPos::start);
    int pointId2 = getPointId(geoId2, PointPos::end);

    if (pointId1 >= 0 && pointId1 < int(Points.size()) && pointId2 >= 0
        && pointId2 < int(Points.size())) {
        GCS::Point& p1 = Points[pointId1];
        GCS::Point& p2 = Points[pointId2];

        if (Geoms[geoId1].type == Ellipse) {
            GCS::Ellipse& e1 = Ellipses[Geoms[geoId1].index];

            // constraints
            // 1. start point with ellipse -a
            // 2. end point with ellipse +a
            int tag = ++ConstraintsCounter;
            GCSsys.addConstraintInternalAlignmentEllipseMinorDiameter(e1, p1, p2, tag);
            return ConstraintsCounter;
        }
        else {
            GCS::ArcOfEllipse& a1 = ArcsOfEllipse[Geoms[geoId1].index];

            int tag = ++ConstraintsCounter;
            GCSsys.addConstraintInternalAlignmentEllipseMinorDiameter(a1, p1, p2, tag);
            return ConstraintsCounter;
        }
    }
    return -1;
}

int Sketch::addInternalAlignmentEllipseFocus1(int geoId1, int geoId2)
{
    std::swap(geoId1, geoId2);

    geoId1 = checkGeoId(geoId1);
    geoId2 = checkGeoId(geoId2);

    if (Geoms[geoId1].type != Ellipse && Geoms[geoId1].type != ArcOfEllipse) {
        return -1;
    }
    if (Geoms[geoId2].type != Point) {
        return -1;
    }

    int pointId1 = getPointId(geoId2, PointPos::start);

    if (pointId1 >= 0 && pointId1 < int(Points.size())) {
        GCS::Point& p1 = Points[pointId1];

        if (Geoms[geoId1].type == Ellipse) {
            GCS::Ellipse& e1 = Ellipses[Geoms[geoId1].index];

            // constraints
            // 1. start point with ellipse -a
            // 2. end point with ellipse +a
            int tag = ++ConstraintsCounter;
            GCSsys.addConstraintInternalAlignmentEllipseFocus1(e1, p1, tag);
            return ConstraintsCounter;
        }
        else {
            GCS::ArcOfEllipse& a1 = ArcsOfEllipse[Geoms[geoId1].index];

            int tag = ++ConstraintsCounter;
            GCSsys.addConstraintInternalAlignmentEllipseFocus1(a1, p1, tag);
            return ConstraintsCounter;
        }
    }
    return -1;
}


int Sketch::addInternalAlignmentEllipseFocus2(int geoId1, int geoId2)
{
    std::swap(geoId1, geoId2);

    geoId1 = checkGeoId(geoId1);
    geoId2 = checkGeoId(geoId2);

    if (Geoms[geoId1].type != Ellipse && Geoms[geoId1].type != ArcOfEllipse) {
        return -1;
    }
    if (Geoms[geoId2].type != Point) {
        return -1;
    }

    int pointId1 = getPointId(geoId2, PointPos::start);

    if (pointId1 >= 0 && pointId1 < int(Points.size())) {
        GCS::Point& p1 = Points[pointId1];

        if (Geoms[geoId1].type == Ellipse) {
            GCS::Ellipse& e1 = Ellipses[Geoms[geoId1].index];

            // constraints
            // 1. start point with ellipse -a
            // 2. end point with ellipse +a
            int tag = ++ConstraintsCounter;
            GCSsys.addConstraintInternalAlignmentEllipseFocus2(e1, p1, tag);
            return ConstraintsCounter;
        }
        else {
            GCS::ArcOfEllipse& a1 = ArcsOfEllipse[Geoms[geoId1].index];

            int tag = ++ConstraintsCounter;
            GCSsys.addConstraintInternalAlignmentEllipseFocus2(a1, p1, tag);
            return ConstraintsCounter;
        }
    }
    return -1;
}


int Sketch::addInternalAlignmentHyperbolaMajorDiameter(int geoId1, int geoId2)
{
    std::swap(geoId1, geoId2);

    geoId1 = checkGeoId(geoId1);
    geoId2 = checkGeoId(geoId2);

    if (Geoms[geoId1].type != ArcOfHyperbola) {
        return -1;
    }
    if (Geoms[geoId2].type != Line) {
        return -1;
    }

    int pointId1 = getPointId(geoId2, PointPos::start);
    int pointId2 = getPointId(geoId2, PointPos::end);

    if (pointId1 >= 0 && pointId1 < int(Points.size()) && pointId2 >= 0
        && pointId2 < int(Points.size())) {

        GCS::Point& p1 = Points[pointId1];
        GCS::Point& p2 = Points[pointId2];

        GCS::ArcOfHyperbola& a1 = ArcsOfHyperbola[Geoms[geoId1].index];

        int tag = ++ConstraintsCounter;
        GCSsys.addConstraintInternalAlignmentHyperbolaMajorDiameter(a1, p1, p2, tag);
        return ConstraintsCounter;
    }

    return -1;
}

int Sketch::addInternalAlignmentHyperbolaMinorDiameter(int geoId1, int geoId2)
{
    std::swap(geoId1, geoId2);

    geoId1 = checkGeoId(geoId1);
    geoId2 = checkGeoId(geoId2);

    if (Geoms[geoId1].type != ArcOfHyperbola) {
        return -1;
    }
    if (Geoms[geoId2].type != Line) {
        return -1;
    }

    int pointId1 = getPointId(geoId2, PointPos::start);
    int pointId2 = getPointId(geoId2, PointPos::end);

    if (pointId1 >= 0 && pointId1 < int(Points.size()) && pointId2 >= 0
        && pointId2 < int(Points.size())) {

        GCS::Point& p1 = Points[pointId1];
        GCS::Point& p2 = Points[pointId2];

        GCS::ArcOfHyperbola& a1 = ArcsOfHyperbola[Geoms[geoId1].index];

        int tag = ++ConstraintsCounter;
        GCSsys.addConstraintInternalAlignmentHyperbolaMinorDiameter(a1, p1, p2, tag);
        return ConstraintsCounter;
    }

    return -1;
}

int Sketch::addInternalAlignmentHyperbolaFocus(int geoId1, int geoId2)
{
    std::swap(geoId1, geoId2);

    geoId1 = checkGeoId(geoId1);
    geoId2 = checkGeoId(geoId2);

    if (Geoms[geoId1].type != ArcOfHyperbola) {
        return -1;
    }
    if (Geoms[geoId2].type != Point) {
        return -1;
    }

    int pointId1 = getPointId(geoId2, PointPos::start);

    if (pointId1 >= 0 && pointId1 < int(Points.size())) {
        GCS::Point& p1 = Points[pointId1];

        GCS::ArcOfHyperbola& a1 = ArcsOfHyperbola[Geoms[geoId1].index];

        int tag = ++ConstraintsCounter;
        GCSsys.addConstraintInternalAlignmentHyperbolaFocus(a1, p1, tag);
        return ConstraintsCounter;
    }
    return -1;
}

int Sketch::addInternalAlignmentParabolaFocus(int geoId1, int geoId2)
{
    std::swap(geoId1, geoId2);

    geoId1 = checkGeoId(geoId1);
    geoId2 = checkGeoId(geoId2);

    if (Geoms[geoId1].type != ArcOfParabola) {
        return -1;
    }
    if (Geoms[geoId2].type != Point) {
        return -1;
    }

    int pointId1 = getPointId(geoId2, PointPos::start);

    if (pointId1 >= 0 && pointId1 < int(Points.size())) {
        GCS::Point& p1 = Points[pointId1];

        GCS::ArcOfParabola& a1 = ArcsOfParabola[Geoms[geoId1].index];

        int tag = ++ConstraintsCounter;
        GCSsys.addConstraintInternalAlignmentParabolaFocus(a1, p1, tag);
        return ConstraintsCounter;
    }
    return -1;
}

int Sketch::addInternalAlignmentParabolaFocalDistance(int geoId1, int geoId2)
{
    std::swap(geoId1, geoId2);

    geoId1 = checkGeoId(geoId1);
    geoId2 = checkGeoId(geoId2);

    if (Geoms[geoId1].type != ArcOfParabola) {
        return -1;
    }
    if (Geoms[geoId2].type != Line) {
        return -1;
    }

    int pointId1 = getPointId(geoId2, PointPos::start);
    int pointId2 = getPointId(geoId2, PointPos::end);

    if (pointId1 >= 0 && pointId1 < int(Points.size()) && pointId2 >= 0
        && pointId2 < int(Points.size())) {

        GCS::Point& p1 = Points[pointId1];
        GCS::Point& p2 = Points[pointId2];

        GCS::ArcOfParabola& a1 = ArcsOfParabola[Geoms[geoId1].index];

        auto& vertexpoint = a1.vertex;
        auto& focuspoint = a1.focus1;

        int tag = ++ConstraintsCounter;
        GCSsys.addConstraintP2PCoincident(p1, vertexpoint, tag);
        GCSsys.addConstraintP2PCoincident(p2, focuspoint, tag);

        return ConstraintsCounter;
    }

    return -1;
}

int Sketch::addInternalAlignmentBSplineControlPoint(int geoId1, int geoId2, int poleindex)
{
    std::swap(geoId1, geoId2);

    geoId1 = checkGeoId(geoId1);
    geoId2 = checkGeoId(geoId2);

    if (Geoms[geoId1].type != BSpline) {
        return -1;
    }
    if (Geoms[geoId2].type != Circle) {
        return -1;
    }

    int pointId1 = getPointId(geoId2, PointPos::mid);

    if (pointId1 >= 0 && pointId1 < int(Points.size())) {
        GCS::Circle& c = Circles[Geoms[geoId2].index];

        GCS::BSpline& b = BSplines[Geoms[geoId1].index];

        assert(poleindex < static_cast<int>(b.poles.size()) && poleindex >= 0);

        int tag = ++ConstraintsCounter;
        GCSsys.addConstraintInternalAlignmentBSplineControlPoint(b, c, poleindex, tag);
        return ConstraintsCounter;
    }
    return -1;
}

int Sketch::addInternalAlignmentKnotPoint(int geoId1, int geoId2, int knotindex)
{
    std::swap(geoId1, geoId2);

    geoId1 = checkGeoId(geoId1);
    geoId2 = checkGeoId(geoId2);

    if (Geoms[geoId1].type != BSpline) {
        return -1;
    }
    if (Geoms[geoId2].type != Point) {
        return -1;
    }

    int pointId1 = getPointId(geoId2, PointPos::start);

    if (pointId1 >= 0 && pointId1 < int(Points.size())) {
        GCS::Point& p = Points[pointId1];
        GCS::BSpline& b = BSplines[Geoms[geoId1].index];

        assert(knotindex < static_cast<int>(b.knots.size()) && knotindex >= 0);

        b.knotpointGeoids[knotindex] = geoId2;
        int tag = ++ConstraintsCounter;
        GCSsys.addConstraintInternalAlignmentKnotPoint(b, p, knotindex, tag);

        return ConstraintsCounter;
    }
    return -1;
}

double Sketch::calculateAngleViaPoint(int geoId1, int geoId2, double px, double py)
{
    geoId1 = checkGeoId(geoId1);
    geoId2 = checkGeoId(geoId2);

    GCS::Point p;
    p.x = &px;
    p.y = &py;

    // check pointers
    GCS::Curve* crv1 = getGCSCurveByGeoId(geoId1);
    GCS::Curve* crv2 = getGCSCurveByGeoId(geoId2);
    if (!crv1 || !crv2) {
        throw Base::ValueError("calculateAngleViaPoint: getGCSCurveByGeoId returned NULL!");
    }

    return GCSsys.calculateAngleViaPoint(*crv1, *crv2, p);
}

double Sketch::calculateAngleViaParams(int geoId1, int geoId2, double param1, double param2)
{
    geoId1 = checkGeoId(geoId1);
    geoId2 = checkGeoId(geoId2);

    // check pointers
    GCS::Curve* crv1 = getGCSCurveByGeoId(geoId1);
    GCS::Curve* crv2 = getGCSCurveByGeoId(geoId2);
    if (!crv1 || !crv2) {
        throw Base::ValueError("calculateAngleViaPoint: getGCSCurveByGeoId returned NULL!");
    }
    // FIXME: This should probably not be needed
    auto* crv1AsBSpline = dynamic_cast<GCS::BSpline*>(crv1);
    if (crv1AsBSpline && crv1AsBSpline->flattenedknots.empty()) {
        crv1AsBSpline->setupFlattenedKnots();
    }
    auto* crv2AsBSpline = dynamic_cast<GCS::BSpline*>(crv2);
    if (crv2AsBSpline && crv2AsBSpline->flattenedknots.empty()) {
        crv2AsBSpline->setupFlattenedKnots();
    }

    return GCSsys.calculateAngleViaParams(*crv1, *crv2, &param1, &param2);
}

Base::Vector3d Sketch::calculateNormalAtPoint(int geoIdCurve, double px, double py) const
{
    geoIdCurve = checkGeoId(geoIdCurve);

    GCS::Point p;
    p.x = &px;
    p.y = &py;

    // check pointers
    const GCS::Curve* crv = getGCSCurveByGeoId(geoIdCurve);
    if (!crv) {
        throw Base::ValueError("calculateNormalAtPoint: getGCSCurveByGeoId returned NULL!\n");
    }

    double tx = 0.0, ty = 0.0;
    GCSsys.calculateNormalAtPoint(*crv, p, tx, ty);
    return Base::Vector3d(tx, ty, 0.0);
}

bool Sketch::updateGeometry()
{
    // FreeCAD-CH (ops#1583): a refusal goes to the log. It is one attempt of a solve, which has others
    // or fails with its status: the sketch then says what is wrong, once. In a drag the step is left out
    int i = 0;
    for (const GeoDef& it : Geoms) {
        try {
            updateGeometry(it);
            ++i;
        }
        catch (Base::Exception& e) {
            Base::Console().log("Updating geometry: Error build geometry(%d): %s\n", i, e.what());
            return false;
        }
        catch (const Standard_Failure& e) {
            Base::Console()
                .log("Updating geometry: Error build geometry(%d): %s\n", i, e.GetMessageString());
            return false;
        }
    }
    // FreeCAD-CH (ops#656): while dragging, a Midpoint's half sweep h must stay in (0, pi). A step
    // that takes it through 0 (an arc's end dragged through its start) leaves the point at
    // u = start + h on the far side of the circle once the arc is written back counterclockwise:
    // no valid step. (Outside a drag SketchObject::solve solves again from the written arc.)
    for (const ConstrDef& c : Constrs) {
        if (isInitMove && c.constr && c.constr->Type == Midpoint && c.secondvalue
            && !(*c.secondvalue > 0.0 && *c.secondvalue < std::numbers::pi)) {
            return false;
        }
    }
    // FreeCAD-CH (ops#1621): the solver's angles are not wrapped, the written arc's are: an end that
    // passed the other one leaves the rest of the circle instead of the arc
    if (isInitMove && moveKind == MoveKind::Dragged) {
        for (const int geoId : dragJoinedArcs) {
            if (!isArcInOrder(geoId)) {
                return false;
            }
        }
    }
    return true;
}

void Sketch::tryUpdateGeometry()
{
    for (const GeoDef& it : Geoms) {
        updateGeometry(it);
    }
}

void Sketch::updateGeometry(const GeoDef& it)
{
    if (it.type == Point) {
        updatePoint(it);
    }
    else if (it.type == Line) {
        updateLineSegment(it);
    }
    else if (it.type == Arc) {
        updateArcOfCircle(it);
    }
    else if (it.type == ArcOfEllipse) {
        updateArcOfEllipse(it);
    }
    else if (it.type == Circle) {
        updateCircle(it);
    }
    else if (it.type == Ellipse) {
        updateEllipse(it);
    }
    else if (it.type == ArcOfHyperbola) {
        updateArcOfHyperbola(it);
    }
    else if (it.type == ArcOfParabola) {
        updateArcOfParabola(it);
    }
    else if (it.type == BSpline) {
        updateBSpline(it);
    }
}

void Sketch::updatePoint(const GeoDef& def)
{
    GeomPoint* point = static_cast<GeomPoint*>(def.geo);
    auto pointf = GeometryFacade::getFacade(point);

    point->setPoint(Vector3d(*Points[def.startPointId].x, *Points[def.startPointId].y, 0.0));
}

void Sketch::updateLineSegment(const GeoDef& def)
{
    GeomLineSegment* lineSeg = static_cast<GeomLineSegment*>(def.geo);
    lineSeg->setPoints(
        Vector3d(*Lines[def.index].p1.x, *Lines[def.index].p1.y, 0.0),
        Vector3d(*Lines[def.index].p2.x, *Lines[def.index].p2.y, 0.0)
    );
}

void Sketch::updateArcOfCircle(const GeoDef& def)
{
    GCS::Arc& myArc = Arcs[def.index];
    GeomArcOfCircle* aoc = static_cast<GeomArcOfCircle*>(def.geo);
    aoc->setCenter(Vector3d(*Points[def.midPointId].x, *Points[def.midPointId].y, 0.0));
    aoc->setRadius(*myArc.rad);
    if (myArc.startAngle == myArc.endAngle) {  // FreeCAD-CH (ops#1621): no arc has no length
        double start = 0.0;
        double end = 0.0;
        aoc->getRange(start, end, /*emulateCCWXY=*/true);
        aoc->setRange(*myArc.startAngle, *myArc.startAngle + end - start, /*emulateCCWXY=*/true);
        return;
    }
    aoc->setRange(*myArc.startAngle, *myArc.endAngle, /*emulateCCWXY=*/true);
}

void Sketch::updateArcOfEllipse(const GeoDef& def)
{
    GCS::ArcOfEllipse& myArc = ArcsOfEllipse[def.index];

    GeomArcOfEllipse* aoe = static_cast<GeomArcOfEllipse*>(def.geo);

    Base::Vector3d center = Vector3d(*Points[def.midPointId].x, *Points[def.midPointId].y, 0.0);
    Base::Vector3d f1 = Vector3d(*myArc.focus1.x, *myArc.focus1.y, 0.0);
    double radmin = *myArc.radmin;

    Base::Vector3d fd = f1 - center;
    double radmaj = sqrt(fd * fd + radmin * radmin);

    aoe->setCenter(center);
    // ensure that ellipse's major radius is always larger than minor radius... may
    // still cause problems with degenerates.
    if (radmaj >= aoe->getMinorRadius()) {
        aoe->setMajorRadius(radmaj);
        aoe->setMinorRadius(radmin);
    }
    else {
        aoe->setMinorRadius(radmin);
        aoe->setMajorRadius(radmaj);
    }
    aoe->setMajorAxisDir(fd);
    aoe->setRange(*myArc.startAngle, *myArc.endAngle, /*emulateCCWXY=*/true);
}

void Sketch::updateArcOfHyperbola(const GeoDef& def)
{
    GCS::ArcOfHyperbola& myArc = ArcsOfHyperbola[def.index];

    GeomArcOfHyperbola* aoh = static_cast<GeomArcOfHyperbola*>(def.geo);

    Base::Vector3d center = Vector3d(*Points[def.midPointId].x, *Points[def.midPointId].y, 0.0);
    Base::Vector3d f1 = Vector3d(*myArc.focus1.x, *myArc.focus1.y, 0.0);
    double radmin = *myArc.radmin;

    Base::Vector3d fd = f1 - center;
    double radmaj = sqrt(fd * fd - radmin * radmin);

    aoh->setCenter(center);
    if (radmaj >= aoh->getMinorRadius()) {
        aoh->setMajorRadius(radmaj);
        aoh->setMinorRadius(radmin);
    }
    else {
        aoh->setMinorRadius(radmin);
        aoh->setMajorRadius(radmaj);
    }
    aoh->setMajorAxisDir(fd);
    aoh->setRange(*myArc.startAngle, *myArc.endAngle, /*emulateCCWXY=*/true);
}

void Sketch::updateArcOfParabola(const GeoDef& def)
{
    GCS::ArcOfParabola& myArc = ArcsOfParabola[def.index];

    GeomArcOfParabola* aop = static_cast<GeomArcOfParabola*>(def.geo);

    Base::Vector3d vertex = Vector3d(*Points[def.midPointId].x, *Points[def.midPointId].y, 0.0);
    Base::Vector3d f1 = Vector3d(*myArc.focus1.x, *myArc.focus1.y, 0.0);

    Base::Vector3d fd = f1 - vertex;

    aop->setXAxisDir(fd);
    aop->setCenter(vertex);
    aop->setFocal(fd.Length());
    aop->setRange(*myArc.startAngle, *myArc.endAngle, /*emulateCCWXY=*/true);
}

void Sketch::updateCircle(const GeoDef& def)
{
    GeomCircle* circ = static_cast<GeomCircle*>(def.geo);
    circ->setCenter(Vector3d(*Points[def.midPointId].x, *Points[def.midPointId].y, 0.0));
    circ->setRadius(*Circles[def.index].rad);
}

void Sketch::updateEllipse(const GeoDef& def)
{
    GeomEllipse* ellipse = static_cast<GeomEllipse*>(def.geo);

    Base::Vector3d center = Vector3d(*Points[def.midPointId].x, *Points[def.midPointId].y, 0.0);
    Base::Vector3d f1 = Vector3d(*Ellipses[def.index].focus1.x, *Ellipses[def.index].focus1.y, 0.0);
    double radmin = *Ellipses[def.index].radmin;

    Base::Vector3d fd = f1 - center;
    double radmaj = sqrt(fd * fd + radmin * radmin);

    ellipse->setCenter(center);
    // ensure that ellipse's major radius is always larger than minor radius... may
    // still cause problems with degenerates.
    if (radmaj >= ellipse->getMinorRadius()) {
        ellipse->setMajorRadius(radmaj);
        ellipse->setMinorRadius(radmin);
    }
    else {
        ellipse->setMinorRadius(radmin);
        ellipse->setMajorRadius(radmaj);
    }
    ellipse->setMajorAxisDir(fd);
}

void Sketch::updateBSpline(const GeoDef& def)
{
    GCS::BSpline& mybsp = BSplines[def.index];

    GeomBSplineCurve* bsp = static_cast<GeomBSplineCurve*>(def.geo);

    std::vector<Base::Vector3d> poles;
    std::vector<double> weights;

    std::vector<GCS::Point>::const_iterator it1;
    std::vector<double*>::const_iterator it2;

    for (it1 = mybsp.poles.begin(), it2 = mybsp.weights.begin();
         it1 != mybsp.poles.end() && it2 != mybsp.weights.end();
         ++it1, ++it2) {
        poles.emplace_back(*(*it1).x, *(*it1).y, 0.0);
        weights.push_back(*(*it2));
    }

    bsp->setPoles(poles, weights);

    std::vector<double> knots;
    std::vector<int> mult;

    // This is the code that should be here when/if b-spline gets its full
    // implementation in the solver.
    /*std::vector<double *>::const_iterator it3;
    std::vector<int>::const_iterator it4;

    for( it3 = mybsp.knots.begin(), it4 = mybsp.mult.begin(); it3 != mybsp.knots.end()
    && it4 != mybsp.mult.end(); ++it3, ++it4) { knots.push_back(*(*it3));
        mult.push_back((*it4));
    }

    bsp->setKnots(knots,mult);*/
}

bool Sketch::updateNonDrivingConstraints()
{
    for (auto& constrDef : Constrs) {
        if (constrDef.driving) {
            continue;
        }
        if (constrDef.constr->Type == Pattern) {
            continue;  // FreeCAD-CH: a reference pattern (only from a file) has no value to read
        }
        if (constrDef.constr->Type == SnellsLaw) {
            double n1 = *(constrDef.value);
            double n2 = *(constrDef.secondvalue);

            constrDef.constr->setValue(n2 / n1);
        }
        else if (constrDef.constr->Type == Angle) {

            constrDef.constr->setValue(std::fmod(*(constrDef.value), 2.0 * std::numbers::pi));
        }
        else {
            constrDef.constr->setValue(*(constrDef.value));
        }
    }

    return true;
}

// solving ==========================================================

int Sketch::solve()
{
    captureGroupStates();

    Base::TimeElapsed start_time;
    std::string solvername;

    auto result = internalSolve(solvername);

    Base::TimeElapsed end_time;

    if (debugMode == GCS::Minimal || debugMode == GCS::IterationLevel) {

        Base::Console().log(
            "Sketcher::Solve()-%s-T:%s\n",
            solvername.c_str(),
            Base::TimeElapsed::diffTime(start_time, end_time).c_str()
        );
    }

    SolveTime = Base::TimeElapsed::diffTimeF(start_time, end_time);

    if (result == GCS::Success) {
        applyGroupTransformations();
    }

    return result;
}

int Sketch::solveByContinuation(
    const std::map<const Constraint*, double>& from,
    const std::function<bool()>& mayStart
)
{
    if (isInitMove) {
        return GCS::Failed;
    }
    struct Ramp
    {
        double* value;
        double start;
        double target;
    };
    std::vector<Ramp> ramps;
    for (const ConstrDef& def : Constrs) {
        // a constraint with a second value (Snell's law) keeps its own form of the datum (n1, n2
        // normalised from the ratio): not the constraint's value, so not ramped
        if (!def.driving || !def.value || def.secondvalue) {
            continue;
        }
        const auto it = from.find(def.constr);
        if (it != from.end() && std::isfinite(it->second) && it->second != *def.value) {
            ramps.push_back({def.value, it->second, *def.value});
        }
    }
    if (ramps.empty()) {
        return GCS::Failed;
    }
    auto rampTo = [&ramps](double t) {
        for (const Ramp& ramp : ramps) {
            *ramp.value = t >= 1.0 ? ramp.target : ramp.start + t * (ramp.target - ramp.start);
        }
    };
    if (mayStart) {
        rampTo(0.0);
        const bool may = mayStart();
        rampTo(1.0);
        if (!may) {
            return GCS::Failed;
        }
    }

    captureGroupStates();
    // the fallbacks of internalSolve() leave the system uninitialised (the augmented system's
    // temporary constraints are cleared): set it up again from the parameters as they are
    clearTemporaryConstraints();
    GCSsys.initSolution(defaultSolverRedundant);
    isFine = true;
    Base::TimeElapsed start_time;

    std::vector<double> before;
    before.reserve(Parameters.size());
    for (const double* param : Parameters) {
        before.push_back(*param);
    }
    // From the drawn geometry (the start values, t = 0) in steps that double while the solver
    // converges and halve when it does not; bounded, since a step is a solve of the whole sketch.
    // Each step may take ten times solve()'s iterations: at r 4 m DogLeg's steps stay a few mm
    // long (they leave the curve), about 4 degrees of an arc in 100 iterations.
    // Both settings are the walk's only: a solve that throws doesn't leave them behind
    struct WalkSettings
    {
        GCS::System& system;
        int maxIter;
        void restore()
        {
            system.maxIter = maxIter;
            system.stopsWhenStalled = false;
        }
        ~WalkSettings()
        {
            restore();
        }
    } walkSettings {GCSsys, GCSsys.maxIter};
    GCSsys.maxIter = std::max(GCSsys.maxIter, 100) * 10;
    // FreeCAD-CH (ops#1603): of those, none where the error no longer falls: a value without a figure
    GCSsys.stopsWhenStalled = true;
    bool solved = false;
    double reached = 0.0;
    double step = 0.25;
    // and bounded in time: a value that no geometry meets (a typo) is refused within seconds on a
    // large sketch, not minutes (each failed step is a full solve at ten times the iterations)
    constexpr double budgetSeconds = 3.0;
    constexpr double smallestStep = 1.0 / 512;
    // FreeCAD-CH (ops#1603): after a failed step the smallest one is tried from the same place. Where
    // not even that has a solution the steps between them are not tried, each a full failed solve
    bool leadsOn = false;
    for (int attempt = 0; attempt < 48 && step >= smallestStep; ++attempt) {
        if (attempt > 0
            && Base::TimeElapsed::diffTimeF(start_time, Base::TimeElapsed()) > budgetSeconds) {
            break;
        }
        const double t = std::min(1.0, reached + step);
        rampTo(t);
        GCSsys.startFromCurrent();  // the solve starts from the last step's solution
        if (GCSsys.solve(isFine, GCS::DogLeg) == GCS::Success) {
            GCSsys.applySolution();
            reached = t;
            leadsOn = false;
            if (reached >= 1.0) {
                solved = true;
                break;
            }
            step *= 2.0;
        }
        else {
            if (!leadsOn) {
                rampTo(std::min(1.0, reached + smallestStep));
                GCSsys.startFromCurrent();
                // not applied: the next step starts where the last one ended
                leadsOn = GCSsys.solve(isFine, GCS::DogLeg) == GCS::Success;
                if (!leadsOn) {
                    break;
                }
            }
            step /= 2.0;
        }
    }
    walkSettings.restore();
    rampTo(1.0);
    if (solved && !updateGeometry()) {
        solved = false;
    }
    if (solved && resolveAfterGeometryUpdated) {
        // as internalSolve: geometry OCCT computes is read back once (it starts solved)
        GCSsys.startFromCurrent();
        std::string solvername;
        solved = internalSolve(solvername, 1) == GCS::Success;
    }
    if (!solved) {
        for (std::size_t i = 0; i < Parameters.size(); ++i) {
            *Parameters[i] = before[i];
        }
        updateGeometry();
    }
    GCSsys.startFromCurrent();
    if (solved) {
        updateNonDrivingConstraints();
        applyGroupTransformations();
    }

    Base::TimeElapsed end_time;
    SolveTime = Base::TimeElapsed::diffTimeF(start_time, end_time);
    if (debugMode == GCS::Minimal || debugMode == GCS::IterationLevel) {
        Base::Console().log("Sketcher::solveByContinuation()-%s-T:%s\n",
                            solved ? "solved" : "failed",
                            Base::TimeElapsed::diffTime(start_time, end_time).c_str());
    }
    return solved ? GCS::Success : GCS::Failed;
}

// FreeCAD-CH (ops#1604)
int Sketch::solveNearer(const std::function<bool()>& accept)
{
    if (isInitMove || holdingNarrowed || resolveAfterGeometryUpdated
        || drawnParameters.size() != Parameters.size()) {
        return GCS::Failed;
    }
    const auto put = [this](const std::vector<double>& values) {
        for (std::size_t i = 0; i < Parameters.size(); ++i) {
            *Parameters[i] = values[i];
        }
    };
    // every curve's points, its radius, and a conic's focus. And its points as seen from each other: where
    // the edit moves an arc's centre, an end at its mirror place on the arc can be the nearer one
    const auto places = [this]() {
        std::vector<Base::Vector3d> all;
        const auto conic = [&all](const auto& curve) {
            all.emplace_back(*curve.focus1.x, *curve.focus1.y, 0.0);
            all.emplace_back(*curve.focus1.x - *curve.center.x, *curve.focus1.y - *curve.center.y, 0.0);
            all.emplace_back(*curve.radmin, 0.0, 0.0);
        };
        for (int geoId = 0; geoId < static_cast<int>(Geoms.size()); ++geoId) {
            std::vector<Base::Vector3d> points;
            for (const PointPos pos : {PointPos::start, PointPos::end, PointPos::mid}) {
                if (getPointId(geoId, pos) != -1) {
                    points.push_back(getPoint(geoId, pos));
                }
            }
            for (std::size_t i = 0; i < points.size(); ++i) {
                all.push_back(points[i]);
                for (std::size_t j = 0; j < i; ++j) {
                    all.push_back(points[i] - points[j]);
                }
            }
            if (Geoms[geoId].type == Circle) {
                all.emplace_back(*Circles[Geoms[geoId].index].rad, 0.0, 0.0);
            }
            else if (Geoms[geoId].type == Arc) {
                all.emplace_back(*Arcs[Geoms[geoId].index].rad, 0.0, 0.0);
            }
            else if (Geoms[geoId].type == Ellipse) {
                conic(Ellipses[Geoms[geoId].index]);
            }
            else if (Geoms[geoId].type == ArcOfEllipse) {
                conic(ArcsOfEllipse[Geoms[geoId].index]);
            }
            else if (Geoms[geoId].type == ArcOfHyperbola) {
                conic(ArcsOfHyperbola[Geoms[geoId].index]);
            }
            else if (Geoms[geoId].type == ArcOfParabola) {
                const GCS::Point& focus = ArcsOfParabola[Geoms[geoId].index].focus1;
                all.emplace_back(*focus.x, *focus.y, 0.0);
            }
        }
        // So can a point on another curve's circle, or at a distance from a point, that the edit moves: two
        // points that a constraint holds apart as turnsATiedPoint() reads them, as seen from each other
        const auto anchor = [this](int geoId, PointPos pos) {
            if (pos == PointPos::none && geoId >= 0 && geoId < static_cast<int>(Geoms.size())
                && Geoms[geoId].type != Line) {
                pos = PointPos::mid;  // a round curve's centre
            }
            return pos;
        };
        for (const ConstrDef& def : Constrs) {
            const Constraint* c = def.constr;
            if (!def.driving
                || !(c->Type == Distance || c->Type == PointOnObject
                     || (c->Type == Tangent && c->FirstPos == PointPos::none))) {
                continue;
            }
            const PointPos first = anchor(c->First, c->FirstPos);
            const PointPos second = anchor(c->Second, c->SecondPos);
            // none for a line, nor for other geometry (a negative id), which the solve doesn't move
            if (getPointId(c->First, first) != -1 && getPointId(c->Second, second) != -1) {
                all.push_back(getPoint(c->Second, second) - getPoint(c->First, first));
            }
        }
        return all;
    };
    std::vector<double> found;
    found.reserve(Parameters.size());
    for (const double* param : Parameters) {
        found.push_back(*param);
    }
    const double firstTime = SolveTime;
    Base::TimeElapsed startTime;
    const std::vector<Base::Vector3d> first = places();
    const auto putBack = [&]() {
        clearTemporaryConstraints();
        put(found);
        updateGeometry();
        GCSsys.startFromCurrent();
        updateNonDrivingConstraints();
        SolveTime = firstTime + Base::TimeElapsed::diffTimeF(startTime, Base::TimeElapsed());
    };
    try {
        put(drawnParameters);
        updateGeometry();
        const std::vector<Base::Vector3d> drawn = places();
        const auto movedLess = [&]() {
            constexpr double same = 1e-4;  // under it the two are one figure, solved twice
            constexpr double clearly = 1e-6;
            const std::vector<Base::Vector3d> second = places();
            bool differs = false;
            for (std::size_t i = 0; i < drawn.size(); ++i) {
                if ((second[i] - first[i]).Length() <= same) {
                    continue;
                }
                differs = true;
                // false for NaN
                if (!((second[i] - drawn[i]).Length() < (first[i] - drawn[i]).Length() - clearly)) {
                    return false;
                }
            }
            return differs;
        };
        // the fallbacks of internalSolve() leave the system uninitialised, as solveByContinuation() says;
        // the diagnosis is kept
        clearTemporaryConstraints();
        GCSsys.initSolution(defaultSolverRedundant);
        isFine = true;
        GCSsys.wholeFirstStep = true;
        const int status = GCSsys.solve(isFine, GCS::DogLeg);
        GCSsys.wholeFirstStep = false;
        if (status == GCS::Success) {
            GCSsys.applySolution();
            if (movedLess() && updateGeometry() && accept()) {
                GCSsys.startFromCurrent();
                updateNonDrivingConstraints();
                SolveTime = firstTime + Base::TimeElapsed::diffTimeF(startTime, Base::TimeElapsed());
                return GCS::Success;
            }
        }
    }
    catch (...) {
        GCSsys.wholeFirstStep = false;
        putBack();
        throw;
    }
    putBack();
    return GCS::Failed;
}

int Sketch::solveHolding(
    const std::function<bool(int geoId, PointPos pos, int index)>& isFree,
    const std::map<int, double>& allowedErrors,
    bool fullTrial
)
{
    if (isInitMove) {
        return GCS::Failed;
    }

    std::vector<double*> unknowns;
    std::vector<double*> geometry;  // the free parameters of geometry
    for (double* param : Parameters) {
        const auto element = param2geoelement.find(param);
        if (element == param2geoelement.end()) {
            // a driven dimension's value: always computed, as in a whole solve
            unknowns.push_back(param);
            continue;
        }
        const auto& [geoId, pos, index] = element->second;
        if (isFree(geoId, pos, index)) {
            unknowns.push_back(param);
            geometry.push_back(param);
        }
    }
    if (geometry.empty()) {
        return GCS::Failed;
    }
    const bool whole = unknowns.size() == Parameters.size();

    captureGroupStates();
    Base::TimeElapsed start_time;

    std::vector<double> before;
    before.reserve(Parameters.size());
    for (double* param : Parameters) {
        before.push_back(*param);
    }

    // Least motion: the Gauss-Newton step of least norm moves only what the changed constraints
    // need (a length's end along the line, an arc's ends out from its centre); the full-pivot LU
    // step zeroes some unknowns instead and moves the others further
    struct GaussStepGuard
    {
        GCS::System& system;
        GCS::DogLegGaussStep saved;
        ~GaussStepGuard()
        {
            system.dogLegGaussStep = saved;
        }
    } guard {GCSsys, GCSsys.dogLegGaussStep};

    clearTemporaryConstraints();
    if (!whole || holdingNarrowed) {
        // a whole system set up at the drawn parameters keeps setUpSketch's diagnosis
        GCSsys.invalidatedDiagnosis();
        GCSsys.declareUnknowns(unknowns);
        GCSsys.declareDrivenParams(DrivenParameters);
        holdingNarrowed = !whole;
    }
    // The diagnosis a narrowed system needs is made here, before the weak holds exist (ops#855).
    // Its trial solve (identifyConflictingRedundantConstraints) keeps every driving constraint
    // it does not skip, temporary ones included: with the holds there, a changed dimension the
    // held parameters cannot meet made it inconsistent, and it ran all its iterations, each a
    // dense factorisation of (constraints + holds) x unknowns, minutes on a connected sketch of a
    // few hundred entities. The holds keep the diagnosis (negative tags), so the initSolution()
    // after them only partitions the system again. The trial is also bounded by the size of the
    // system: the solver's own count up to 150 unknowns (100 by default), then 100 x (150 / n)^3,
    // at least 5. A trial cut short names no redundant constraint, and the rung
    // then fails at its own solve or at the check of every constraint below: today's solve
    // follows. Deterministic, so a result never depends on the machine's speed.
    {
        struct TrialGuard
        {
            GCS::System& system;
            int maxIter;
            bool multiplier;
            ~TrialGuard()
            {
                system.maxIterRedundant = maxIter;
                system.sketchSizeMultiplierRedundant = multiplier;
                system.setTrialOnlyToFirstOrder(false);
            }
        } trialGuard {GCSsys, GCSsys.maxIterRedundant, GCSsys.sketchSizeMultiplierRedundant};
        const double size = static_cast<double>(unknowns.size());
        const int effective = GCSsys.sketchSizeMultiplierRedundant
            ? GCSsys.maxIterRedundant * static_cast<int>(unknowns.size())
            : GCSsys.maxIterRedundant;
        const int bySize = size <= 150.0
            ? effective
            : std::max(5, static_cast<int>(100.0 * std::pow(150.0 / size, 3)));
        GCSsys.sketchSizeMultiplierRedundant = false;
        GCSsys.maxIterRedundant = std::min(effective, bySize);
        GCSsys.setTrialOnlyToFirstOrder(!whole && !fullTrial);
        GCSsys.initSolution(defaultSolverRedundant);
    }
    // Least motion, exactly: every free parameter of geometry is held weakly where it is drawn, and
    // the constraints are solved as the hard part of one problem (planegcs's SQP, as a drag's is).
    // An iterated least-norm step alone reaches the constraints, not their nearest point: a line
    // moved square to itself also slid along itself. The weak holds are temporary constraints, so
    // the diagnosis does not see them.
    InitParameters.assign(geometry.size(), 0.0);
    for (std::size_t i = 0; i < geometry.size(); ++i) {
        InitParameters[i] = *geometry[i];
        GCSsys.addConstraintEqual(geometry[i], &InitParameters[i], GCS::DefaultTemporaryConstraint);
    }
    // the diagnosis above keeps the solver's own step: the least-norm step factors a dense
    // constraints x constraints matrix per iteration (ops#855); only the solve below moves by
    // least motion
    GCSsys.initSolution(defaultSolverRedundant);
    GCSsys.dogLegGaussStep = GCS::LeastNormFullPivLU;
    const int ret = GCSsys.solve(isFine, GCS::DogLeg);

    bool holds = ret == GCS::Success;
    if (holds) {
        GCSsys.applySolution();
        // a constraint none of whose parameters is an unknown is in no subsystem the solver
        // checks: every one is read here, in one pass (a tag absent: not in the solve at all)
        const std::map<int, double> errors = GCSsys.calculateConstraintErrorsByTag();
        for (const auto& [tag, allowed] : allowedErrors) {
            const auto error = errors.find(tag);
            if (error != errors.end() && !(std::abs(error->second) <= allowed)) {
                holds = false;
                break;
            }
        }
    }
    if (holds && !updateGeometry()) {
        holds = false;
    }
    if (!holds) {
        for (std::size_t i = 0; i < Parameters.size(); ++i) {
            *Parameters[i] = before[i];
        }
        updateGeometry();
    }

    Base::TimeElapsed end_time;
    SolveTime = Base::TimeElapsed::diffTimeF(start_time, end_time);

    return holds ? GCS::Success : GCS::Failed;
}

int Sketch::endHolding(bool solved)
{
    clearTemporaryConstraints();
    if (holdingNarrowed) {
        // the whole sketch again, for what follows (a drag, a later solve); the diagnosis is
        // redone for it at the current parameters, and the lists read at set up are kept
        GCSsys.invalidatedDiagnosis();
        GCSsys.declareUnknowns(Parameters);
        GCSsys.declareDrivenParams(DrivenParameters);
        holdingNarrowed = false;
    }
    // set up again without the weak holds (the diagnosis is kept when it is the whole sketch's)
    GCSsys.initSolution(defaultSolverRedundant);
    if (!solved) {
        return GCS::Failed;
    }
    updateNonDrivingConstraints();
    int ret = GCS::Success;
    if (resolveAfterGeometryUpdated) {
        // as internalSolve: geometry OCCT computes is read back once (it starts solved)
        std::string solvername;
        ret = internalSolve(solvername, 1);
    }
    if (ret == GCS::Success) {
        applyGroupTransformations();
    }
    return ret;
}

int Sketch::placeHolding(
    const std::map<std::tuple<int, PointPos, int>, double>& pose,
    const std::map<int, double>& allowedErrors
)
{
    if (isInitMove || holdingNarrowed) {
        return GCS::Failed;
    }

    std::vector<double> before;
    before.reserve(Parameters.size());
    std::vector<std::pair<double*, double>> writes;
    for (double* param : Parameters) {
        before.push_back(*param);
        const auto element = param2geoelement.find(param);
        if (element == param2geoelement.end()) {
            continue;
        }
        if (const auto placed = pose.find(element->second); placed != pose.end()) {
            writes.emplace_back(param, placed->second);
        }
    }
    if (writes.empty() || writes.size() != pose.size()) {
        return GCS::Failed;  // a parameter of the entity is not an unknown (blocked, external)
    }

    captureGroupStates();
    Base::TimeElapsed start_time;

    for (const auto& [param, value] : writes) {
        *param = value;
    }
    const std::map<int, double> errors = GCSsys.calculateConstraintErrorsByTag();
    bool holds = std::ranges::all_of(allowedErrors, [&errors](const auto& allowed) {
        const auto error = errors.find(allowed.first);
        return error == errors.end() || std::abs(error->second) <= allowed.second;  // NaN refuses
    });

    // The errors are not enough: some rules carry no tag to read. The solver enforces them all, and
    // a pose that meets them is one it leaves unmoved. Only its first algorithm: the others are for
    // a start that is not solved yet
    constexpr double unmoved = 1e-7;
    bool written = false;   // the geometry, from the pose
    bool resolved = false;  // the second solve ran: its fallbacks can leave the system uninitialised
    if (holds) {
        std::vector<double> placed;
        placed.reserve(Parameters.size());
        for (const double* param : Parameters) {
            placed.push_back(*param);
        }
        GCSsys.startFromCurrent();
        isFine = true;
        holds = GCSsys.solve(isFine, GCS::DogLeg) == GCS::Success;
        if (holds) {
            GCSsys.applySolution();
            for (std::size_t i = 0; i < Parameters.size() && holds; ++i) {
                // a driven dimension's value is no geometry: it is computed anew
                holds = !param2geoelement.contains(Parameters[i])
                    || std::abs(*Parameters[i] - placed[i]) <= unmoved;
            }
        }
    }
    if (holds) {
        written = true;
        holds = updateGeometry();
    }
    if (holds) {
        // as endHolding(): what a solve does once it has succeeded
        updateNonDrivingConstraints();
        GCSsys.startFromCurrent();
        if (resolveAfterGeometryUpdated) {
            resolved = true;
            std::string solvername;
            holds = internalSolve(solvername, 1) == GCS::Success;
        }
    }
    if (holds) {
        applyGroupTransformations();
    }
    else {
        for (std::size_t i = 0; i < Parameters.size(); ++i) {
            *Parameters[i] = before[i];
        }
        if (written) {
            updateGeometry();
            updateNonDrivingConstraints();
        }
        if (resolved) {
            GCSsys.initSolution(defaultSolverRedundant);
        }
        else {
            GCSsys.startFromCurrent();
        }
    }

    Base::TimeElapsed end_time;
    SolveTime = Base::TimeElapsed::diffTimeF(start_time, end_time);

    return holds ? GCS::Success : GCS::Failed;
}

std::map<int, double> Sketch::calculateConstraintErrors() const
{
    return GCSsys.calculateConstraintErrorsByTag();
}

ConstraintOrientation Sketch::orientationAfterTurn(const Constraint& constraint) const
{
    ConstraintOrientation orientation = constraint.Orientation;
    if (turnedLines.empty()) {
        return orientation;
    }
    const auto isLine = [this](int geoId) {
        return geoId >= 0 && geoId < static_cast<int>(Geoms.size()) && Geoms[geoId].type == Line;
    };
    if (constraint.Type == Angle) {
        if (constraint.isDriving && constraint.Third == GeoEnum::GeoUndef
            && turnedLines.count(constraint.First) != turnedLines.count(constraint.Second)) {
            orientation.setFlag(
                ConstraintOrientations::HalfTurn,
                !orientation.testFlag(ConstraintOrientations::HalfTurn)
            );
        }
        return orientation;
    }
    int line = GeoEnum::GeoUndef;  // the one the side is read against, from its start to its end
    if (constraint.Type == Distance) {
        line = constraint.Second;
    }
    else if (constraint.Type == Tangent && isLine(constraint.First) != isLine(constraint.Second)) {
        line = isLine(constraint.First) ? constraint.First : constraint.Second;
    }
    const bool ccw = orientation.testFlag(ConstraintOrientations::CounterClockwise);
    const bool cw = orientation.testFlag(ConstraintOrientations::Clockwise);
    if (ccw != cw && turnedLines.count(line)) {
        orientation.setFlag(ConstraintOrientations::CounterClockwise, cw);
        orientation.setFlag(ConstraintOrientations::Clockwise, ccw);
    }
    return orientation;
}

bool Sketch::isHalfTurn(const Constraint& constraint) const
{
    // a reference reads the drawing
    return constraint.isDriving
        && orientationAfterTurn(constraint).testFlag(ConstraintOrientations::HalfTurn);
}

std::optional<Sketch::TurnedLines> Sketch::linesTurnedByLeastMotion(
    const std::function<bool(int geoId, PointPos pos, int index)>& isFree, bool sided)
{
    // dense: the cost grows with the cube of this
    constexpr int maxUnknowns = 600;
    GCS::SET_pD held;
    if (isFree) {
        for (double* param : Parameters) {
            const auto element = param2geoelement.find(param);
            if (element != param2geoelement.end()
                && !isFree(std::get<0>(element->second), std::get<1>(element->second), std::get<2>(element->second))) {
                held.insert(param);
            }
        }
    }
    const auto found = GCSsys.linesTurnedByLeastMotion(maxUnknowns, held, sided);
    if (!found) {
        return std::nullopt;
    }
    TurnedLines turned;
    if (found->lines.empty()) {
        return turned;
    }
    std::set<std::pair<double*, double*>> ends;
    for (const auto& [one, other] : found->lines) {
        ends.emplace(one, other);
        ends.emplace(other, one);
    }
    for (int geoId = 0; geoId < static_cast<int>(Geoms.size()); ++geoId) {
        if (Geoms[geoId].type == Line) {
            const GCS::Line& line = Lines[Geoms[geoId].index];
            if (ends.count({line.p1.x, line.p2.x})) {
                turned.geoIds.insert(geoId);
            }
        }
    }
    std::vector<std::pair<double*, double>> drawn;
    for (const auto& [param, value] : found->end) {
        drawn.emplace_back(param, *param);
        *param = value;
    }
    const bool placed = updateGeometry();
    if (placed) {
        for (Part::Geometry* geo : extractGeometry()) {
            turned.geometry.emplace_back(geo);
        }
    }
    for (const auto& [param, value] : drawn) {
        *param = value;
    }
    updateGeometry();
    return placed ? std::optional(std::move(turned)) : std::nullopt;
}

int Sketch::internalSolve(std::string& solvername, int level)
{
    if (!isInitMove) {  // make sure we are in single subsystem mode
        clearTemporaryConstraints();
        isFine = true;
    }

    int ret = -1;
    bool valid_solution;
    int defaultsoltype = -1;

    if (isInitMove) {
        solvername = "DogLeg";  // DogLeg is used for dragging (same as before)
        ret = GCSsys.solve(isFine, GCS::DogLeg);
    }
    else {
        switch (defaultSolver) {
            case 0:
                solvername = "BFGS";
                ret = GCSsys.solve(isFine, GCS::BFGS);
                defaultsoltype = 2;
                break;
            case 1:  // solving with the LevenbergMarquardt solver
                solvername = "LevenbergMarquardt";
                ret = GCSsys.solve(isFine, GCS::LevenbergMarquardt);
                defaultsoltype = 1;
                break;
            case 2:  // solving with the BFGS solver
                solvername = "DogLeg";
                ret = GCSsys.solve(isFine, GCS::DogLeg);
                defaultsoltype = 0;
                break;
        }
    }

    // if successfully solved try to write the parameters back
    if (ret == GCS::Success) {
        GCSsys.applySolution();
        valid_solution = updateGeometry();
        if (!valid_solution) {
            GCSsys.undoSolution();
            updateGeometry();
            Base::Console().log("Invalid solution from %s solver.\n", solvername.c_str());
            if (moveKind == MoveKind::Dragged) {
                // FreeCAD-CH (ops#1455, ops#1623): goes on without what is held, or from the last step
                ret = GCS::SuccessfulSolutionInvalid;
            }
        }
        else {
            updateNonDrivingConstraints();
        }
    }
    else {
        valid_solution = false;
        if (debugMode == GCS::Minimal || debugMode == GCS::IterationLevel) {

            Base::Console().log("Sketcher::Solve()-%s- Failed!! Falling back...\n", solvername.c_str());
        }
    }

    if (!valid_solution && !isInitMove) {  // Fall back to other solvers
        for (int soltype = 0; soltype < 4; soltype++) {

            if (soltype == defaultsoltype) {
                continue;  // skip default solver
            }

            switch (soltype) {
                case 0:
                    solvername = "DogLeg";
                    ret = GCSsys.solve(isFine, GCS::DogLeg);
                    break;
                case 1:  // solving with the LevenbergMarquardt solver
                    solvername = "LevenbergMarquardt";
                    ret = GCSsys.solve(isFine, GCS::LevenbergMarquardt);
                    break;
                case 2:  // solving with the BFGS solver
                    solvername = "BFGS";
                    ret = GCSsys.solve(isFine, GCS::BFGS);
                    break;
                // last resort: augment the system with a second subsystem and use the SQP solver
                case 3:
                    solvername = "SQP(augmented system)";
                    InitParameters.resize(Parameters.size());
                    int i = 0;
                    for (auto it = Parameters.begin(); it != Parameters.end(); ++it, ++i) {
                        InitParameters[i] = **it;
                        GCSsys.addConstraintEqual(
                            *it,
                            &InitParameters[i],
                            GCS::DefaultTemporaryConstraint
                        );
                    }
                    GCSsys.initSolution();
                    ret = GCSsys.solve(isFine);
                    break;
            }

            // if successfully solved try to write the parameters back
            if (ret == GCS::Success) {
                GCSsys.applySolution();
                valid_solution = updateGeometry();
                if (!valid_solution) {
                    GCSsys.undoSolution();
                    updateGeometry();
                    Base::Console().log("Invalid solution from %s solver.\n", solvername.c_str());
                    ret = GCS::SuccessfulSolutionInvalid;
                }
                else {
                    updateNonDrivingConstraints();
                }
            }
            else {
                valid_solution = false;
                if (debugMode == GCS::Minimal || debugMode == GCS::IterationLevel) {
                    Base::Console().log(
                        "Sketcher::Solve()-%s- Failed!! Falling back...\n",
                        solvername.c_str()
                    );
                }
            }

            if (soltype == 3) {  // cleanup temporary constraints of the augmented system
                clearTemporaryConstraints();
            }

            if (valid_solution) {
                if (soltype == 1) {
                    Base::Console().log(
                        "Important: the LevenbergMarquardt solver succeeded where "
                        "the DogLeg solver had failed.\n"
                    );
                }
                else if (soltype == 2) {
                    Base::Console().log(
                        "Important: the BFGS solver succeeded where the DogLeg and "
                        "LevenbergMarquardt solvers have failed.\n"
                    );
                }
                else if (soltype == 3) {
                    Base::Console().log(
                        "Important: the SQP solver succeeded where all single "
                        "subsystem solvers have failed.\n"
                    );
                }
                else if (soltype > 0) {
                    Base::Console().log("All solvers failed.\n");
                }

                break;
            }
        }  // soltype
    }

    // For OCCT reliant geometry that needs an extra solve() for example to update non-driving
    // constraints.
    if (resolveAfterGeometryUpdated && ret == GCS::Success && level == 0) {
        return internalSolve(solvername, 1);
    }

    return ret;
}

int Sketch::initMove(const std::vector<GeoElementId>& geoEltIds, bool fine, MoveKind kind)
{
    dragHolds = {};
    moveKind = kind;
    saysStuckDrag = false;
    GCSsys.takeBackDependent();
    if (hasConflicts()) {
        // don't try to move sketches that contain conflicting constraints
        isInitMove = false;
        return -1;
    }
    isFine = fine;

    clearTemporaryConstraints();
    addMoveTargets(geoEltIds);
    GCSsys.initSolution();
    if (kind == MoveKind::Dragged) {
        saysStuckDrag = GCSsys.leaveOutDependent();  // FreeCAD-CH (ops#1601)
        chooseDragHolds(geoEltIds);
    }
    shownStep = {};
    dragJoinedArcs.clear();
    if (kind == MoveKind::Dragged) {
        for (const int geoId : arcsJoinedAtBothEnds()) {
            if (isArcInOrder(geoId)) {
                dragJoinedArcs.push_back(geoId);
            }
        }
        rememberShownStep();
        shownStep.moved = false;
    }
    isInitMove = true;

    return 0;
}

void Sketch::addMoveTargets(const std::vector<GeoElementId>& geoEltIds)
{
    arcCentreHold = -1;
    MoveParameters.clear();

    // We need to reserve enough size in the vec or the dynamic resizing
    // (emplace_back in the for loop below) will trigger reallocation.
    // Which will corrupt pointers we're storing.
    size_t reserveSize = 0;
    for (auto& pair : geoEltIds) {
        int geoId = checkGeoId(pair.GeoId);
        Sketcher::PointPos pos = pair.Pos;
        if (Geoms[geoId].type == BSpline && (pos == PointPos::none || pos == PointPos::mid)) {
            GCS::BSpline& bsp = BSplines[Geoms[geoId].index];
            reserveSize += bsp.poles.size() * 2;
        }
        else {
            reserveSize += 6;  // 6 is the max for all other cases.
        }
    }
    MoveParameters.reserve(reserveSize);

    for (auto& pair : geoEltIds) {
        int geoId = checkGeoId(pair.GeoId);
        Sketcher::PointPos pos = pair.Pos;

        if (Geoms[geoId].type == Point) {
            if (pos == PointPos::start) {
                GCS::Point& point = Points[Geoms[geoId].startPointId];
                GCS::Point p0;
                p0.x = &MoveParameters.emplace_back(*point.x);
                p0.y = &MoveParameters.emplace_back(*point.y);
                GCSsys.addConstraintP2PCoincident(p0, point, GCS::DefaultTemporaryConstraint);
            }
        }
        else if (Geoms[geoId].type == Line) {
            if (pos == PointPos::start || pos == PointPos::end) {
                GCS::Point p0;
                GCS::Point& p = pos == PointPos::start ? Points[Geoms[geoId].startPointId]
                                                       : Points[Geoms[geoId].endPointId];
                p0.x = &MoveParameters.emplace_back(*p.x);
                p0.y = &MoveParameters.emplace_back(*p.y);
                GCSsys.addConstraintP2PCoincident(p0, p, GCS::DefaultTemporaryConstraint);
            }
            else if (pos == PointPos::none || pos == PointPos::mid) {
                GCS::Point p1, p2;
                GCS::Line& l = Lines[Geoms[geoId].index];
                p1.x = &MoveParameters.emplace_back(*l.p1.x);
                p1.y = &MoveParameters.emplace_back(*l.p1.y);
                p2.x = &MoveParameters.emplace_back(*l.p2.x);
                p2.y = &MoveParameters.emplace_back(*l.p2.y);
                GCSsys.addConstraintP2PCoincident(p1, l.p1, GCS::DefaultTemporaryConstraint);
                GCSsys.addConstraintP2PCoincident(p2, l.p2, GCS::DefaultTemporaryConstraint);
            }
        }
        else if (Geoms[geoId].type == Circle) {
            GCS::Point& center = Points[Geoms[geoId].midPointId];
            GCS::Point p0, p1;
            if (pos == PointPos::mid) {
                p0.x = &MoveParameters.emplace_back(*center.x);
                p0.y = &MoveParameters.emplace_back(*center.y);
                GCSsys.addConstraintP2PCoincident(p0, center, GCS::DefaultTemporaryConstraint);
            }
            else if (pos == PointPos::none) {
                // bool pole = GeometryFacade::isInternalType(Geoms[geoId].geo,
                // InternalType::BSplineControlPoint);
                GCS::Circle& c = Circles[Geoms[geoId].index];
                p0.x = &MoveParameters.emplace_back(*center.x);
                p0.y = &MoveParameters.emplace_back(*center.y + *c.rad);
                GCSsys.addConstraintPointOnCircle(p0, c, GCS::DefaultTemporaryConstraint);
                p1.x = &MoveParameters.emplace_back(*center.x);
                p1.y = &MoveParameters.emplace_back(*center.y);
                int i = GCSsys.addConstraintP2PCoincident(p1, center, GCS::DefaultTemporaryConstraint);
                GCSsys.rescaleConstraint(i - 1, 0.01);
                GCSsys.rescaleConstraint(i, 0.01);
            }
        }
        else if (Geoms[geoId].type == Ellipse) {
            if (pos == PointPos::mid || pos == PointPos::none) {
                GCS::Point& center = Points[Geoms[geoId].midPointId];
                GCS::Point p0;
                p0.x = &MoveParameters.emplace_back(*center.x);
                p0.y = &MoveParameters.emplace_back(*center.y);
                GCSsys.addConstraintP2PCoincident(p0, center, GCS::DefaultTemporaryConstraint);
            }
        }
        else if (Geoms[geoId].type == ArcOfEllipse) {

            GCS::Point& center = Points[Geoms[geoId].midPointId];
            GCS::Point p0, p1;
            if (pos == PointPos::mid || pos == PointPos::none) {
                p0.x = &MoveParameters.emplace_back(*center.x);
                p0.y = &MoveParameters.emplace_back(*center.y);
                GCSsys.addConstraintP2PCoincident(p0, center, GCS::DefaultTemporaryConstraint);
            }
            else if (pos == PointPos::start || pos == PointPos::end) {
                if (pos == PointPos::start || pos == PointPos::end) {
                    GCS::Point& p = (pos == PointPos::start) ? Points[Geoms[geoId].startPointId]
                                                             : Points[Geoms[geoId].endPointId];

                    p0.x = &MoveParameters.emplace_back(*p.x);
                    p0.y = &MoveParameters.emplace_back(*p.y);
                    GCSsys.addConstraintP2PCoincident(p0, p, GCS::DefaultTemporaryConstraint);
                }

                p1.x = &MoveParameters.emplace_back(*center.x);
                p1.y = &MoveParameters.emplace_back(*center.y);

                int i = GCSsys.addConstraintP2PCoincident(p1, center, GCS::DefaultTemporaryConstraint);
                GCSsys.rescaleConstraint(i - 1, 0.01);
                GCSsys.rescaleConstraint(i, 0.01);
            }
        }
        else if (Geoms[geoId].type == ArcOfHyperbola) {
            GCS::Point& center = Points[Geoms[geoId].midPointId];
            GCS::Point p0, p1;
            if (pos == PointPos::mid || pos == PointPos::none) {
                p0.x = &MoveParameters.emplace_back(*center.x);
                p0.y = &MoveParameters.emplace_back(*center.y);
                GCSsys.addConstraintP2PCoincident(p0, center, GCS::DefaultTemporaryConstraint);
            }
            else if (pos == PointPos::start || pos == PointPos::end) {
                GCS::Point& p = (pos == PointPos::start) ? Points[Geoms[geoId].startPointId]
                                                         : Points[Geoms[geoId].endPointId];
                p0.x = &MoveParameters.emplace_back(*p.x);
                p0.y = &MoveParameters.emplace_back(*p.y);
                GCSsys.addConstraintP2PCoincident(p0, p, GCS::DefaultTemporaryConstraint);
                p1.x = &MoveParameters.emplace_back(*center.x);
                p1.y = &MoveParameters.emplace_back(*center.y);
                int i = GCSsys.addConstraintP2PCoincident(p1, center, GCS::DefaultTemporaryConstraint);
                GCSsys.rescaleConstraint(i - 1, 0.01);
                GCSsys.rescaleConstraint(i, 0.01);
            }
        }
        else if (Geoms[geoId].type == ArcOfParabola) {
            GCS::Point& center = Points[Geoms[geoId].midPointId];
            GCS::Point p0, p1;
            if (pos == PointPos::mid || pos == PointPos::none) {
                p0.x = &MoveParameters.emplace_back(*center.x);
                p0.y = &MoveParameters.emplace_back(*center.y);
                GCSsys.addConstraintP2PCoincident(p0, center, GCS::DefaultTemporaryConstraint);
            }
            else if (pos == PointPos::start || pos == PointPos::end) {
                GCS::Point& p = (pos == PointPos::start) ? Points[Geoms[geoId].startPointId]
                                                         : Points[Geoms[geoId].endPointId];
                p0.x = &MoveParameters.emplace_back(*p.x);
                p0.y = &MoveParameters.emplace_back(*p.y);
                GCSsys.addConstraintP2PCoincident(p0, p, GCS::DefaultTemporaryConstraint);
                p1.x = &MoveParameters.emplace_back(*center.x);
                p1.y = &MoveParameters.emplace_back(*center.y);
                int i = GCSsys.addConstraintP2PCoincident(p1, center, GCS::DefaultTemporaryConstraint);
                GCSsys.rescaleConstraint(i - 1, 0.01);
                GCSsys.rescaleConstraint(i, 0.01);
            }
        }
        else if (Geoms[geoId].type == BSpline) {
            if (pos == PointPos::start || pos == PointPos::end) {
                GCS::Point p0;
                GCS::Point& p = pos == PointPos::start ? Points[Geoms[geoId].startPointId]
                                                       : Points[Geoms[geoId].endPointId];
                p0.x = &MoveParameters.emplace_back(*p.x);
                p0.y = &MoveParameters.emplace_back(*p.y);
                GCSsys.addConstraintP2PCoincident(p0, p, GCS::DefaultTemporaryConstraint);
            }
            else if (pos == PointPos::none || pos == PointPos::mid) {
                GCS::BSpline& bsp = BSplines[Geoms[geoId].index];
                for (auto pole : bsp.poles) {
                    GCS::Point p1;
                    p1.x = &MoveParameters.emplace_back(*pole.x);
                    p1.y = &MoveParameters.emplace_back(*pole.y);
                    GCSsys.addConstraintP2PCoincident(p1, pole, GCS::DefaultTemporaryConstraint);
                }
            }
        }
        else if (Geoms[geoId].type == Arc) {
            GCS::Point& center = Points[Geoms[geoId].midPointId];
            GCS::Point p0, p1;
            if (pos == PointPos::mid) {
                p0.x = &MoveParameters.emplace_back(*center.x);
                p0.y = &MoveParameters.emplace_back(*center.y);
                GCSsys.addConstraintP2PCoincident(p0, center, GCS::DefaultTemporaryConstraint);
            }
            else if (pos == PointPos::none && geoEltIds.size() > 1) {
                // When group dragging, arcs should move without modification.
                GCS::Point p2;
                GCS::Point& sp = Points[Geoms[geoId].startPointId];
                GCS::Point& ep = Points[Geoms[geoId].endPointId];
                p0.x = &MoveParameters.emplace_back(*sp.x);
                p0.y = &MoveParameters.emplace_back(*sp.y);
                GCSsys.addConstraintP2PCoincident(p0, sp, GCS::DefaultTemporaryConstraint);

                p2.x = &MoveParameters.emplace_back(*ep.x);
                p2.y = &MoveParameters.emplace_back(*ep.y);
                GCSsys.addConstraintP2PCoincident(p2, ep, GCS::DefaultTemporaryConstraint);

                p1.x = &MoveParameters.emplace_back(*center.x);
                p1.y = &MoveParameters.emplace_back(*center.y);
                int i = GCSsys.addConstraintP2PCoincident(p1, center, GCS::DefaultTemporaryConstraint);
                GCSsys.rescaleConstraint(i - 2, 0.01);
                GCSsys.rescaleConstraint(i - 1, 0.01);
                GCSsys.rescaleConstraint(i, 0.01);
            }
            else if (pos == PointPos::start || pos == PointPos::end || pos == PointPos::none) {
                if (pos == PointPos::start || pos == PointPos::end) {
                    GCS::Point& p = (pos == PointPos::start) ? Points[Geoms[geoId].startPointId]
                                                             : Points[Geoms[geoId].endPointId];
                    p0.x = &MoveParameters.emplace_back(*p.x);
                    p0.y = &MoveParameters.emplace_back(*p.y);
                    GCSsys.addConstraintP2PCoincident(p0, p, GCS::DefaultTemporaryConstraint);
                }
                else if (pos == PointPos::none) {
                    GCS::Arc& a = Arcs[Geoms[geoId].index];
                    p0.x = &MoveParameters.emplace_back(*center.x);
                    p0.y = &MoveParameters.emplace_back(*center.y + *a.rad);
                    GCSsys.addConstraintPointOnArc(p0, a, GCS::DefaultTemporaryConstraint);
                }

                p1.x = &MoveParameters.emplace_back(*center.x);
                p1.y = &MoveParameters.emplace_back(*center.y);
                int i = GCSsys.addConstraintP2PCoincident(p1, center, GCS::DefaultTemporaryConstraint);
                GCSsys.rescaleConstraint(i - 1, 0.01);
                GCSsys.rescaleConstraint(i, 0.01);
                arcCentreHold = i;
            }
        }
    }

    InitParameters = MoveParameters;
}

namespace
{

/// FreeCAD-CH (ops#1455): motions below this are none (per unit of the most a parameter can move)
constexpr double noMotion = 1e-7;

/// FreeCAD-CH (ops#1455): equations taken one after the other, as the motions they forbid
class HeldMotions
{
public:
    /// what is left of a motion once the equations taken hold
    Eigen::RowVectorXd left(Eigen::RowVectorXd motion) const
    {
        for (const Eigen::RowVectorXd& held : taken) {
            motion -= motion.dot(held) * held;
        }
        return motion;
    }

    bool allows(const Eigen::RowVectorXd& motion) const
    {
        return left(motion).norm() > noMotion;
    }

    /// false if the equations taken before imply this one
    bool take(const Eigen::RowVectorXd& motion)
    {
        const Eigen::RowVectorXd rest = left(motion);
        const double size = rest.norm();
        if (size <= noMotion) {
            return false;
        }
        taken.push_back(left(rest / size).normalized());  // twice: against rounding
        return true;
    }

private:
    std::vector<Eigen::RowVectorXd> taken;
};

}  // namespace

std::set<int> Sketch::curvesAtEnds(int geoId) const
{
    const auto indexOf = [this](int id) {
        return id < 0 ? id + static_cast<int>(Geoms.size()) : id;
    };
    std::set<std::pair<int, PointPos>> points {{geoId, PointPos::start}, {geoId, PointPos::end}};
    std::set<int> curves;
    for (bool grown = true; grown;) {
        grown = false;
        for (const ConstrDef& def : Constrs) {
            const Constraint* constraint = def.constr;
            if (!constraint || constraint->FirstPos == PointPos::none
                || (constraint->Type != Coincident && constraint->Type != PointOnObject
                    && constraint->Type != Tangent && constraint->Type != Perpendicular)) {
                continue;
            }
            const std::pair first {indexOf(constraint->First), constraint->FirstPos};
            const std::pair second {indexOf(constraint->Second), constraint->SecondPos};
            if (second.second == PointPos::none) {  // the first point lies on the second curve
                if (points.contains(first)) {
                    curves.insert(second.first);
                }
            }
            else if (points.contains(first) != points.contains(second)) {
                points.insert({first, second});
                grown = true;
            }
        }
    }
    for (const auto& [id, pos] : points) {
        if (id >= 0 && id < static_cast<int>(Geoms.size()) && Geoms[id].type != Point) {
            curves.insert(id);
        }
    }
    curves.erase(geoId);
    return curves;
}

void Sketch::chooseDragHolds(const std::vector<GeoElementId>& geoEltIds)
{
    if (geoEltIds.size() != 1) {
        return;
    }
    const int geoId = checkGeoId(geoEltIds[0].GeoId);
    const PointPos pos = geoEltIds[0].Pos;
    if (Geoms[geoId].type == Line && (pos == PointPos::none || pos == PointPos::mid)) {
        chooseLineHolds(geoId);
    }
    else if (Geoms[geoId].type == Arc && (pos == PointPos::start || pos == PointPos::end)) {
        chooseArcEndHolds(geoId, pos);
    }
    else if (Geoms[geoId].type == Arc && pos == PointPos::none) {
        chooseArcBodyHolds(geoId);
    }
    if (dragHolds.rule == DragHolds::Rule::None || dragHolds.rule == DragHolds::Rule::LineStays) {
        return;
    }
    if (dragHolds.rule != DragHolds::Rule::ArcEnd && !dragHolds.needed[0] && !dragHolds.needed[1]) {
        dragHolds = {};  // the constraints do it all
        return;
    }

    addDragHolds(geoId, pos);
    GCSsys.initSolution();
    if (!GCSsys.canHoldDragConstraints()) {
        dragHolds = {};
        clearTemporaryConstraints();
        addMoveTargets(geoEltIds);
        GCSsys.initSolution();
    }
}

void Sketch::chooseLineHolds(int geoId)
{
    const GCS::Line& line = Lines[Geoms[geoId].index];
    const Base::Vector2d along(*line.p2.x - *line.p1.x, *line.p2.y - *line.p1.y);
    const double length = along.Length();
    if (length < Precision::Confusion()) {
        return;
    }

    // the line's two ends, then what tells whether a curve at an end is fixed where it lies
    GCS::VEC_pD params {line.p1.x, line.p1.y, line.p2.x, line.p2.y};
    std::vector<std::pair<int, Eigen::Index>> curves;
    bool othersMove = false;
    for (const int id : curvesAtEnds(geoId)) {
        curves.emplace_back(id, static_cast<Eigen::Index>(params.size()));
        if (Geoms[id].type == Line) {
            const GCS::Line& other = Lines[Geoms[id].index];
            params.insert(params.end(), {other.p1.x, other.p1.y, other.p2.x, other.p2.y});
        }
        else if (Geoms[id].type == Circle || Geoms[id].type == Arc) {
            const GCS::Circle& other = Geoms[id].type == Circle
                ? Circles[Geoms[id].index]
                : static_cast<const GCS::Circle&>(Arcs[Geoms[id].index]);
            params.insert(params.end(), {other.center.x, other.center.y, other.rad});
        }
        else {
            othersMove = true;
        }
    }

    const auto motion = GCSsys.freeMotion(params);
    if (!motion) {
        return;
    }
    const auto start = motion->middleRows(0, 2);
    const auto end = motion->middleRows(2, 2);
    if (start.norm() <= noMotion || end.norm() <= noMotion) {
        // an end that can't move at all: the line could only turn about it, and it doesn't. The end
        // of a crank at its dead centre only looks like that, so the line is pulled aside once.
        // (Not found: a slider at the dead centre of a crank it hangs on. No pull at the line moves it)
        const Base::Vector2d aside(-along.y / 10.0, along.x / 10.0);
        const std::array<double, 4> ends {*line.p1.x, *line.p1.y, *line.p2.x, *line.p2.y};
        for (std::size_t i = 0; i + 1 < MoveParameters.size(); i += 2) {
            MoveParameters[i] += aside.x;
            MoveParameters[i + 1] += aside.y;
        }
        const bool solved = GCSsys.solve(isFine, GCS::DogLeg) == GCS::Success;
        bool startStays = false;
        bool endStays = false;
        if (solved) {
            GCSsys.applySolution();
            constexpr double unmoved = 1e-6;
            startStays = std::hypot(*line.p1.x - ends[0], *line.p1.y - ends[1]) <= unmoved;
            endStays = std::hypot(*line.p2.x - ends[2], *line.p2.y - ends[3]) <= unmoved;
        }
        GCSsys.undoSolution();
        GCSsys.evaluateDrivenConstraints();
        MoveParameters = InitParameters;
        if (startStays || endStays) {
            dragHolds.rule = DragHolds::Rule::LineStays;
        }
        return;
    }

    // Where a curve at an end can give way, the drag is solved as any other move: what Onshape
    // leaves in place then waits for its rows dr-1 and dr-2
    for (const auto& [id, row] : curves) {
        if (Geoms[id].type == Line) {
            const GCS::Line& other = Lines[Geoms[id].index];
            const Base::Vector2d by(*other.p2.x - *other.p1.x, *other.p2.y - *other.p1.y);
            const Eigen::RowVector2d across(-by.y, by.x);
            const double size = std::max(across.norm(), Precision::Confusion());
            // a line that only slides along itself or gets longer stays the line it is
            othersMove = othersMove || (across * motion->middleRows(row, 2)).norm() > noMotion * size
                || (across * motion->middleRows(row + 2, 2)).norm() > noMotion * size;
        }
        else if (Geoms[id].type == Circle || Geoms[id].type == Arc) {
            othersMove = othersMove || motion->middleRows(row, 3).norm() > noMotion;
        }
    }
    if (othersMove) {
        return;
    }

    const Eigen::RowVector2d direction(along.x / length, along.y / length);
    const Eigen::RowVector2d across(-direction.y(), direction.x());
    const Eigen::RowVectorXd turns = across * (end - start);
    const Eigen::RowVectorXd stretches = direction * (end - start);
    const Eigen::RowVectorXd goesSideways = across * start;

    HeldMotions held;
    const bool needsDirection = held.take(turns);
    if (!held.allows(goesSideways)) {
        return;  // a ladder between two walls: it only moves by turning
    }
    const bool needsLength = held.take(stretches);
    if (!held.allows(goesSideways)) {
        return;  // between two lines that aren't parallel: it only moves by getting longer
    }
    dragHolds.rule = DragHolds::Rule::Line;
    dragHolds.needed = {needsDirection, needsLength};
    dragValues = {0.0, 0.0, direction.x(), direction.y(), length};
}

void Sketch::chooseArcEndHolds(int geoId, PointPos pos)
{
    const GCS::Arc& arc = Arcs[Geoms[geoId].index];
    const GCS::Point& dragged = pos == PointPos::start ? arc.start : arc.end;
    const GCS::Point& other = pos == PointPos::start ? arc.end : arc.start;
    const auto motion = GCSsys.freeMotion({dragged.x, dragged.y, other.x, other.y});
    if (!motion) {
        return;
    }
    // in how many directions the dragged end still moves
    const auto freedom = [&motion](HeldMotions held) {
        const Eigen::Index wider = motion->row(0).norm() >= motion->row(1).norm() ? 0 : 1;
        const bool one = held.take(motion->row(wider));
        const bool two = held.take(motion->row(1 - wider));
        return static_cast<int>(one) + static_cast<int>(two);
    };

    HeldMotions held;
    const int before = freedom(held);
    // the coordinate that moves more first: along a slope the other one follows from it
    const std::size_t first = motion->row(2).norm() >= motion->row(3).norm() ? 0 : 1;
    std::array<bool, 2> needed {};
    needed[first] = held.take(motion->row(2 + static_cast<Eigen::Index>(first)));
    needed[1 - first] = held.take(motion->row(3 - static_cast<Eigen::Index>(first)));
    if (before == 0 || freedom(held) != before) {
        return;
    }
    dragHolds.rule = DragHolds::Rule::ArcEnd;
    dragHolds.needed = needed;
    dragHolds.freeEnd = before == 2;
    dragValues = {*other.x, *other.y};
}

void Sketch::chooseArcBodyHolds(int geoId)
{
    const GCS::Arc& arc = Arcs[Geoms[geoId].index];
    const auto motion
        = GCSsys.freeMotion({arc.startAngle, arc.endAngle, arc.center.x, arc.center.y, arc.rad});
    if (!motion) {
        return;
    }
    // in how many ways the centre and the radius still change
    const auto freedom = [&motion](HeldMotions held) {
        std::array<Eigen::Index, 3> rows {2, 3, 4};
        std::ranges::sort(rows, std::greater {}, [&motion](Eigen::Index row) {
            return motion->row(row).norm();
        });
        int count = 0;
        for (const Eigen::Index row : rows) {
            count += held.take(motion->row(row)) ? 1 : 0;
        }
        return count;
    };

    HeldMotions held;
    const int before = freedom(held);
    const bool needsStart = held.take(motion->row(0));
    const bool needsEnd = held.take(motion->row(1));
    if (before == 0 || freedom(held) != before) {
        return;  // between two held ends only the bulge changes; the cap of a slot swings with it
    }
    dragHolds.rule = DragHolds::Rule::ArcBody;
    dragHolds.needed = {needsStart, needsEnd};
    dragValues = {*arc.startAngle, *arc.endAngle};
}

void Sketch::addDragHolds(int geoId, PointPos pos)
{
    const auto [first, second] = dragHolds.needed;
    switch (dragHolds.rule) {
        case DragHolds::Rule::Line: {
            GCS::Line& line = Lines[Geoms[geoId].index];
            if (first) {
                GCS::Line direction;
                direction.p1 = GCS::Point(&dragValues[0], &dragValues[1]);
                direction.p2 = GCS::Point(&dragValues[2], &dragValues[3]);
                GCSsys.addConstraintParallel(line, direction, GCS::DragConstraint);
            }
            if (second) {
                GCSsys.addConstraintP2PDistance(
                    line.p1,
                    line.p2,
                    &dragValues[4],
                    GCS::DragConstraint
                );
            }
            break;
        }
        case DragHolds::Rule::ArcEnd: {
            GCS::Arc& arc = Arcs[Geoms[geoId].index];
            GCS::Point& other = pos == PointPos::start ? arc.end : arc.start;
            if (first) {
                GCSsys.addConstraintEqual(other.x, &dragValues[0], GCS::DragConstraint);
            }
            if (second) {
                GCSsys.addConstraintEqual(other.y, &dragValues[1], GCS::DragConstraint);
            }
            // the centre goes where the two ends put it
            GCSsys.rescaleConstraint(arcCentreHold - 1, 0.0);
            GCSsys.rescaleConstraint(arcCentreHold, 0.0);
            break;
        }
        case DragHolds::Rule::ArcBody: {
            GCS::Arc& arc = Arcs[Geoms[geoId].index];
            if (first) {
                GCSsys.addConstraintEqual(arc.startAngle, &dragValues[0], GCS::DragConstraint);
            }
            if (second) {
                GCSsys.addConstraintEqual(arc.endAngle, &dragValues[1], GCS::DragConstraint);
            }
            break;
        }
        default:
            break;
    }
}

int Sketch::initMove(int geoId, PointPos pos, bool fine)
{
    std::vector<GeoElementId> geoEltIds = {GeoElementId(geoId, pos)};
    return initMove(geoEltIds, fine);
}

void Sketch::resetInitMove()
{
    isInitMove = false;
    moveKind = MoveKind::Placed;
    dragHolds = {};
    GCSsys.takeBackDependent();
}

int Sketch::initBSplinePieceMove(int geoId, PointPos pos, const Base::Vector3d& firstPoint, bool fine)
{
    isFine = fine;
    moveKind = MoveKind::Placed;
    dragHolds = {};
    GCSsys.takeBackDependent();

    geoId = checkGeoId(geoId);

    clearTemporaryConstraints();

    // don't try to move sketches that contain conflicting constraints
    if (hasConflicts()) {
        isInitMove = false;
        return -1;
    }

    // this is only meant for B-Splines
    if (Geoms[geoId].type != BSpline || pos == PointPos::start || pos == PointPos::end) {
        return -1;
    }

    GCS::BSpline& bsp = BSplines[Geoms[geoId].index];

    // If spline has too few poles, just move all
    if (bsp.poles.size() <= std::size_t(bsp.degree + 1)) {
        return initMove({GeoElementId(geoId, pos)}, fine, MoveKind::Dragged);
    }

    // Find the closest knot
    auto partBsp = static_cast<GeomBSplineCurve*>(Geoms[geoId].geo);
    double uNear;
    partBsp->closestParameter(firstPoint, uNear);
    auto& knots = bsp.knots;
    auto upperknot = std::upper_bound(knots.begin(), knots.end(), uNear, [](double u, double* element) {
        return u < *element;
    });

    size_t idx = 0;
    // skipping the first knot for adjustment
    // TODO: ensure this works for periodic as well
    for (size_t i = 1; i < bsp.mult.size() && knots[i] != *upperknot; ++i) {
        idx += bsp.mult[i];
    }

    MoveParameters.resize(2 * (bsp.degree + 1));  // x[idx],y[idx],x[idx+1],y[idx+1],...

    size_t mvindex = 0;
    auto lastIt = (idx + bsp.degree + 1) % bsp.poles.size();
    for (size_t i = idx; i != lastIt; i = (i + 1) % bsp.poles.size(), ++mvindex) {
        GCS::Point p1;
        p1.x = &MoveParameters[mvindex];
        ++mvindex;
        p1.y = &MoveParameters[mvindex];

        *p1.x = *bsp.poles[i].x;
        *p1.y = *bsp.poles[i].y;

        GCSsys.addConstraintP2PCoincident(p1, bsp.poles[i], GCS::DefaultTemporaryConstraint);
    }

    InitParameters = MoveParameters;

    GCSsys.initSolution();
    isInitMove = true;
    // FreeCAD-CH (ops#1623): this is always a drag, and it stays at its limit as the others do
    moveKind = MoveKind::Dragged;
    dragJoinedArcs.clear();
    rememberShownStep();
    shownStep.moved = false;
    return 0;
}

int Sketch::moveGeometries(
    const std::vector<GeoElementId>& geoEltIds,
    Base::Vector3d toPoint,
    bool relative,
    MoveKind kind
)
{
    if (hasConflicts()) {
        // don't try to move sketches that contain conflicting constraints
        return -1;
    }

    if (!isInitMove || (kind == MoveKind::Placed && moveKind == MoveKind::Dragged)) {
        initMove(geoEltIds, true, kind);
        initToPoint = toPoint;
        moveStep = 0;
    }
    else {
        if (!relative && RecalculateInitialSolutionWhileMovingPoint) {
            if (moveStep == 0) {
                moveStep = (toPoint - initToPoint).Length();
            }
            else {
                // I am getting too far away from the original solution so reinit the solution
                if ((toPoint - initToPoint).Length() > 20 * moveStep) {
                    // FreeCAD-CH (ops#1455): holding what was chosen at the press
                    isFine = true;
                    clearTemporaryConstraints();
                    addMoveTargets(geoEltIds);
                    if (dragHolds.rule != DragHolds::Rule::None) {
                        addDragHolds(checkGeoId(geoEltIds[0].GeoId), geoEltIds[0].Pos);
                    }
                    GCSsys.initSolution();
                    if (dragHolds.rule != DragHolds::Rule::None && !GCSsys.canHoldDragConstraints()) {
                        dragHolds = {};
                        clearTemporaryConstraints();
                        addMoveTargets(geoEltIds);
                        GCSsys.initSolution();
                    }
                    initToPoint = toPoint;
                }
            }
        }
    }

    if (dragHolds.rule == DragHolds::Rule::LineStays) {
        return GCS::Success;
    }

    setMoveTargets(geoEltIds, toPoint, relative);
    int result = solve();
    // FreeCAD-CH (ops#1455): an arc's end that could go anywhere stops short of the cursor: the held
    // end is too far away for the radius
    bool stopsShort = false;
    if (result == GCS::Success && dragHolds.rule == DragHolds::Rule::ArcEnd && dragHolds.freeEnd) {
        const int geoId = checkGeoId(geoEltIds[0].GeoId);
        const Base::Vector3d end = getPoint(geoId, geoEltIds[0].Pos);
        stopsShort = std::hypot(end.x - MoveParameters[0], end.y - MoveParameters[1])
            > 0.01 * *Arcs[Geoms[geoId].index].rad;
    }
    if (dragHolds.rule != DragHolds::Rule::None && (result != GCS::Success || stopsShort)) {
        // What is held is in the way of this drag: it goes on without. After a failed solve the solver
        // has put the parameters back, but a group's members lie where the step before left them: the
        // frames as they were then, captured by solve(), still tell how far they have to go
        dragHolds = {};
        clearTemporaryConstraints();
        addMoveTargets(geoEltIds);
        GCSsys.initSolution();
        setMoveTargets(geoEltIds, toPoint, relative);
        if (stopsShort) {
            captureGroupStates();
        }
        std::string solvername;
        result = internalSolve(solvername);
        if (result == GCS::Success) {
            applyGroupTransformations();
        }
    }
    if (moveKind == MoveKind::Dragged) {
        result = goOnFromShownStep(geoEltIds, relative, result);
    }
    // FreeCAD-CH (ops#1601): the figure stays where the last step that held left it. Said once a drag
    if (result != GCS::Success && std::exchange(saysStuckDrag, false)) {
        Base::Console().log("Drag: no step taken, a constraint that depends on the others would not hold\n");
    }
    return result;
}

bool Sketch::isArcInOrder(int geoId) const
{
    const GCS::Arc& arc = Arcs[Geoms[geoId].index];
    const double sweep = *arc.endAngle - *arc.startAngle;
    return sweep > 0.0 && sweep < 2.0 * std::numbers::pi;
}

std::vector<int> Sketch::arcsJoinedAtBothEnds() const
{
    std::set<std::pair<int, PointPos>> joined;
    for (const ConstrDef& def : Constrs) {
        const Constraint* c = def.constr;
        if (c && c->Second != GeoEnum::GeoUndef
            && (c->Type == Coincident || c->Type == PointOnObject || c->Type == Tangent
                || c->Type == Perpendicular)) {
            joined.emplace(checkGeoId(c->First), c->FirstPos);
            joined.emplace(checkGeoId(c->Second), c->SecondPos);
        }
    }
    std::vector<int> arcs;
    for (int geoId = 0; geoId < static_cast<int>(Geoms.size()); ++geoId) {
        if (Geoms[geoId].type == Arc && joined.contains({geoId, PointPos::start})
            && joined.contains({geoId, PointPos::end})) {
            arcs.push_back(geoId);
        }
    }
    return arcs;
}

std::vector<int> Sketch::arcsPastTheirEnds() const
{
    const auto mayRunOn = [&](const Constraint& c, int arcId) {
        const auto isArc = [&](int id) {
            return id != GeoEnum::GeoUndef && checkGeoId(id) == arcId;
        };
        switch (c.Type) {
            case Tangent:
            case Perpendicular:
                return (isArc(c.First) && c.FirstPos != PointPos::none)
                    || (isArc(c.Second) && c.SecondPos != PointPos::none)
                    // the joint is a point of its own, or the tangency is with the whole curve
                    || (c.Third != GeoEnum::GeoUndef && (isArc(c.First) || isArc(c.Second)));
            case Pattern:
            case Group:
            case Text:
                return c.involvesGeoId(arcId);
            default:
                return false;
        }
    };
    std::vector<int> past;
    for (int geoId : arcsJoinedAtBothEnds()) {
        const GCS::Arc& arc = Arcs[Geoms[geoId].index];
        if (*arc.endAngle < *arc.startAngle
            && std::ranges::none_of(Constrs, [&](const ConstrDef& def) {
                   return def.constr && def.constr->isActive && mayRunOn(*def.constr, geoId);
               })) {
            past.push_back(geoId);
        }
    }
    return past;
}

std::vector<double> Sketch::parameterValues() const
{
    std::vector<double> values;
    values.reserve(Parameters.size());
    for (const double* param : Parameters) {
        values.push_back(*param);
    }
    return values;
}

void Sketch::putParameters(const std::vector<double>& values)
{
    for (std::size_t i = 0; i < values.size(); ++i) {
        *Parameters[i] = values[i];
    }
    GCSsys.evaluateDrivenConstraints();
}

void Sketch::rememberShownStep()
{
    shownStep.parameters = parameterValues();
    shownStep.targets = MoveParameters;
    shownStep.moved = true;
}

double Sketch::distanceToMoveTargets()
{
    return std::fabs(GCSsys.calculateConstraintErrorByTag(GCS::DefaultTemporaryConstraint));
}

// FreeCAD-CH (ops#1623): every step of a drag is solved from the figure of the press, and one that
// asks for more than the sketch allows often finds nothing there: the figure went back to the press,
// or stayed there when the mouse was let go. Such a step goes on from the figure shown last, in parts
// where the whole way fails, and keeps the one that gets nearest to the mouse. The next step starts
// from the press again, so that a mouse that comes back brings the figure back.
int Sketch::goOnFromShownStep(const std::vector<GeoElementId>& geoEltIds, bool relative, int result)
{
    if (shownStep.parameters.size() != Parameters.size()
        || shownStep.targets.size() != MoveParameters.size() || MoveParameters.empty()) {
        if (result == GCS::Success) {
            rememberShownStep();
        }
        return result;
    }

    const auto noFarther = [](double distance, double than) {
        return distance <= than * (1.0 + 1e-6) + Precision::Confusion();
    };
    const std::vector<double> asked = MoveParameters;
    const std::vector<double> found = parameterValues();
    if (result == GCS::Success) {
        const double distance = distanceToMoveTargets();
        putParameters(shownStep.parameters);
        const bool nearer = noFarther(distance, distanceToMoveTargets());
        putParameters(found);
        if (nearer) {
            rememberShownStep();
            shownStep.atLimit = false;
            return result;
        }
        captureGroupStates();  // the members went with this step: they go back with the frame
    }

    GCSsys.undoSolution();
    const std::vector<double> pressed = parameterValues();
    putParameters(shownStep.parameters);
    updateGeometry();
    applyGroupTransformations();
    captureGroupStates();

    std::vector<double> from = shownStep.targets;
    const Base::Vector2d mouse(asked[0], asked[1]);
    if (!shownStep.moved && !relative && geoEltIds.size() == 1 && geoEltIds[0].Pos == PointPos::none) {
        // a circle is taken hold of anywhere on it: the way starts at the place nearest to the mouse
        const GeoDef& geo = Geoms[checkGeoId(geoEltIds[0].GeoId)];
        if (geo.type == Circle || geo.type == Arc) {
            const GCS::Circle& circle = geo.type == Circle
                ? Circles[geo.index]
                : static_cast<const GCS::Circle&>(Arcs[geo.index]);
            const Base::Vector2d centre(*circle.center.x, *circle.center.y);
            const Base::Vector2d out = mouse - centre;
            if (out.Length() > Precision::Confusion()) {
                const Base::Vector2d rim = centre + out * (*circle.rad / out.Length());
                from[0] = rim.x;
                from[1] = rim.y;
            }
        }
    }

    // at the limit most of the steps get no further: few tries then, for the speed of a large sketch
    const int tries = shownStep.atLimit ? 4 : 12;
    std::vector<double> best = shownStep.parameters;
    double done = 0.0;
    double part = 1.0;
    for (int i = 0; i < tries && done < 1.0; ++i) {
        const double next = std::min(1.0, done + part);
        for (std::size_t j = 0; j < asked.size(); ++j) {
            MoveParameters[j] = std::lerp(from[j], asked[j], next);
        }
        const double before = distanceToMoveTargets();
        GCSsys.startFromCurrent();
        std::string solvername;
        if (internalSolve(solvername) == GCS::Success && noFarther(distanceToMoveTargets(), before)) {
            best = parameterValues();
            done = next;
            part *= 2.0;
        }
        else {
            putParameters(best);
            part /= 2.0;
        }
    }

    putParameters(pressed);
    GCSsys.startFromCurrent();
    MoveParameters = asked;
    if (done == 0.0 && !shownStep.moved) {
        updateGeometry();
        applyGroupTransformations();
        return result;
    }
    putParameters(best);
    updateGeometry();
    updateNonDrivingConstraints();
    applyGroupTransformations();
    rememberShownStep();
    // where the way came to, not what was asked: the next step goes on from there
    for (std::size_t j = 0; j < asked.size(); ++j) {
        shownStep.targets[j] = std::lerp(from[j], asked[j], done);
    }
    shownStep.atLimit = done < 1.0;
    return GCS::Success;
}

void Sketch::setMoveTargets(
    const std::vector<GeoElementId>& geoEltIds,
    const Base::Vector3d& toPoint,
    bool relative
)
{
    if (relative) {
        for (size_t i = 0; i < MoveParameters.size() - 1; i += 2) {
            MoveParameters[i] = InitParameters[i] + toPoint.x;
            MoveParameters[i + 1] = InitParameters[i + 1] + toPoint.y;
        }
    }
    else {
        size_t i = 0;
        for (auto& pair : geoEltIds) {
            if (i >= MoveParameters.size()) {
                break;
            }
            int geoId = checkGeoId(pair.GeoId);
            Sketcher::PointPos pos = pair.Pos;

            if (Geoms[geoId].type == Point) {
                if (pos == PointPos::start) {
                    MoveParameters[i] = toPoint.x;
                    MoveParameters[i + 1] = toPoint.y;
                    i += 2;
                }
            }
            else if (Geoms[geoId].type == Line) {
                if (pos == PointPos::start || pos == PointPos::end) {
                    MoveParameters[i] = toPoint.x;
                    MoveParameters[i + 1] = toPoint.y;
                    i += 2;
                }
                else if (pos == PointPos::none || pos == PointPos::mid) {
                    double dx = (InitParameters[i + 2] - InitParameters[i]) * 0.5;
                    double dy = (InitParameters[i + 3] - InitParameters[i + 1]) * 0.5;
                    MoveParameters[i] = toPoint.x - dx;
                    MoveParameters[i + 1] = toPoint.y - dy;
                    MoveParameters[i + 2] = toPoint.x + dx;
                    MoveParameters[i + 3] = toPoint.y + dy;
                    i += 4;
                }
            }
            else if (Geoms[geoId].type == Circle || Geoms[geoId].type == Ellipse) {
                if (pos == PointPos::mid || pos == PointPos::none) {
                    MoveParameters[i] = toPoint.x;
                    MoveParameters[i + 1] = toPoint.y;
                    i += 2;
                }
            }
            else if (
                Geoms[geoId].type == Arc || Geoms[geoId].type == ArcOfEllipse
                || Geoms[geoId].type == ArcOfHyperbola || Geoms[geoId].type == ArcOfParabola
            ) {
                MoveParameters[i] = toPoint.x;
                MoveParameters[i + 1] = toPoint.y;
                i += 2;
            }
            else if (Geoms[geoId].type == BSpline) {
                if (pos == PointPos::start || pos == PointPos::end) {
                    MoveParameters[i] = toPoint.x;
                    MoveParameters[i + 1] = toPoint.y;
                    i += 2;
                }
                else if (pos == PointPos::none || pos == PointPos::mid) {
                    GCS::BSpline& bsp = BSplines[Geoms[geoId].index];

                    double cx = 0, cy = 0;  // geometric center
                    for (size_t j = 0; j < bsp.poles.size() * 2; j += 2) {
                        cx += InitParameters[i + j];
                        cy += InitParameters[i + j + 1];
                        j += 2;
                    }

                    cx /= bsp.poles.size();
                    cy /= bsp.poles.size();

                    for (size_t j = 0; j < bsp.poles.size() * 2; j += 2) {
                        MoveParameters[i + j] = toPoint.x + InitParameters[i + j] - cx;
                        MoveParameters[i + j + 1] = toPoint.y + InitParameters[i + j + 1] - cy;
                        j += 2;
                    }
                    i += bsp.poles.size() * 2;
                }
            }
        }
    }
}

int Sketch::moveGeometry(int geoId, PointPos pos, Base::Vector3d toPoint, bool relative)
{
    std::vector<GeoElementId> geoEltIds = {GeoElementId(geoId, pos)};
    return moveGeometries(geoEltIds, toPoint, relative);
}

int Sketch::setDatum(int /*constrId*/, double /*value*/)
{
    return -1;
}

int Sketch::getPointId(int geoId, PointPos pos) const
{
    // do a range check first
    if (geoId < 0 || geoId >= (int)Geoms.size()) {
        return -1;
    }
    switch (pos) {
        case PointPos::start:
            return Geoms[geoId].startPointId;
        case PointPos::end:
            return Geoms[geoId].endPointId;
        case PointPos::mid:
            return Geoms[geoId].midPointId;
        case PointPos::none:
        case PointPos::NumPointPos:
            break;
    }
    return -1;
}

Base::Vector3d Sketch::getPoint(int geoId, PointPos pos) const
{
    geoId = checkGeoId(geoId);
    int pointId = getPointId(geoId, pos);
    if (pointId != -1) {
        return Base::Vector3d(*Points[pointId].x, *Points[pointId].y, 0);
    }

    return Base::Vector3d();
}

TopoShape Sketch::toShape() const
{
    TopoShape result;
    std::vector<GeoDef>::const_iterator it = Geoms.begin();

    std::list<TopoDS_Edge> edge_list;
    std::list<TopoDS_Vertex> vertex_list;
    std::list<TopoDS_Wire> wires;

    // collecting all (non constructive and non external) edges out of the sketch
    for (; it != Geoms.end(); ++it) {
        auto gf = GeometryFacade::getFacade(it->geo);
        if (!it->external && !gf->getConstruction()) {

            if (it->type != Point) {
                auto shape = it->geo->toShape();
                if (!shape.IsNull()) {
                    edge_list.push_back(TopoDS::Edge(shape));
                }
            }
            else {
                vertex_list.push_back(TopoDS::Vertex(it->geo->toShape()));
            }
        }
    }

    // Hint: Use ShapeAnalysis_FreeBounds::ConnectEdgesToWires() as an alternative
    //
    // sort them together to wires
    while (!edge_list.empty()) {
        BRepBuilderAPI_MakeWire mkWire;
        // add and erase first edge
        mkWire.Add(edge_list.front());
        edge_list.pop_front();

        TopoDS_Wire new_wire = mkWire.Wire();  // current new wire

        // try to connect each edge to the wire, the wire is complete if no more edges are
        // connectible
        bool found = false;
        do {
            found = false;
            for (auto pE = edge_list.begin(); pE != edge_list.end(); ++pE) {
                mkWire.Add(*pE);
                if (mkWire.Error() != BRepBuilderAPI_DisconnectedWire) {
                    // edge added ==> remove it from list
                    found = true;
                    edge_list.erase(pE);
                    new_wire = mkWire.Wire();
                    break;
                }
            }
        } while (found);

        // Fix any topological issues of the wire
        ShapeFix_Wire aFix;
        aFix.SetPrecision(Precision::Confusion());
        aFix.Load(new_wire);
        aFix.FixReorder();
        aFix.FixConnected();
        aFix.FixClosed();
        wires.push_back(aFix.Wire());
    }

    if (wires.size() == 1 && vertex_list.empty()) {
        result = *wires.begin();
    }
    else if (wires.size() > 1 || !vertex_list.empty()) {
        // FIXME: The right way here would be to determine the outer and inner wires and
        // generate a face with holes (inner wires have to be tagged REVERSE or INNER).
        // that's the only way to transport a somewhat more complex sketch...
        // result = *wires.begin();

        // I think a compound can be used as container because it is just a collection of
        // shapes and doesn't need too much information about the topology.
        // The actual knowledge how to create a prism from several wires should go to the Pad
        // feature (Werner).
        BRep_Builder builder;
        TopoDS_Compound comp;
        builder.MakeCompound(comp);
        for (auto& wire : wires) {
            builder.Add(comp, wire);
        }
        for (auto& vertex : vertex_list) {
            builder.Add(comp, vertex);
        }
        result.setShape(comp);
    }

    return result;
}

// Persistence implementer -------------------------------------------------

unsigned int Sketch::getMemSize() const
{
    return 0;
}

void Sketch::Save(Writer&) const
{}

void Sketch::Restore(XMLReader&)
{}

// Group functions related -------------------------------------------------

Sketch::GroupLineState Sketch::getGroupLineState(int geoId) const
{
    GroupLineState state;
    state.startPoint = getPoint(geoId, PointPos::start);
    state.endPoint = getPoint(geoId, PointPos::end);
    return state;
}

void Sketch::captureGroupStates()
{
    preSolveGroupStates.clear();

    // A set to keep track of which parameters we've already moved.
    std::set<double*> movedParams;

    for (const auto& constrDef : Constrs) {
        const Constraint* c = constrDef.constr;

        if ((c->Type != Group && c->Type != Text) || !c->hasElement(1)) {
            continue;
        }

        // --- Capture Frame State ---
        int frameGeoId = c->getGeoId(0);
        preSolveGroupStates[frameGeoId] = getGroupLineState(frameGeoId);
    }
}

void Sketch::applyGroupTransformations()
{
    if (preSolveGroupStates.empty()) {
        return;
    }

    for (const auto& constrDef : Constrs) {
        const Constraint* c = constrDef.constr;
        if ((c->Type != Group && c->Type != Text) || !c->hasElement(1)) {
            continue;
        }

        int frameGeoId = c->getGeoId(0);

        // Get the "before" and "after" states of the frame line
        GroupLineState preSolveFrame = preSolveGroupStates.at(frameGeoId);
        GroupLineState postSolveFrame = getGroupLineState(frameGeoId);

        // --- Calculate the Transformation ---
        Base::Vector3d preVec = preSolveFrame.getVec();
        Base::Vector3d postVec = postSolveFrame.getVec();

        // Handle potential zero-length lines to avoid division by zero
        double preLen = preVec.Length();
        double scale = (preLen > Precision::Confusion()) ? postVec.Length() / preLen : 1.0;

        // --- Create the Transformation Matrix ---

        // 1. T1: Matrix to translate the group to the origin (using pre-solve start point)
        Base::Matrix4D T1;  // Identity
        T1[0][3] = -preSolveFrame.startPoint.x;
        T1[1][3] = -preSolveFrame.startPoint.y;
        T1[2][3] = 0;

        // 2. S: Matrix for scaling
        Base::Matrix4D S;  // Identity
        S[0][0] = scale;
        S[1][1] = scale;
        S[2][2] = scale;

        // 3. R: Matrix for rotation
        Base::Matrix4D R;  // Identity
        if (preLen > Precision::Confusion()) {
            // We can get the axis and angle from the two vectors and use rotLine
            Base::Vector3d rotationAxis = preVec.Cross(postVec);
            double rotationAngle = preVec.GetAngle(postVec);
            // Only apply rotation if the vectors are not collinear
            if (rotationAxis.Length() > Precision::Confusion()) {
                R.rotLine(rotationAxis, rotationAngle);
            }
        }

        // 4. T2: Matrix to translate the group to its new final position
        Base::Matrix4D T2;  // Identity
        T2[0][3] = postSolveFrame.startPoint.x;
        T2[1][3] = postSolveFrame.startPoint.y;
        T2[2][3] = 0;

        // 5. Combine the matrices in the correct order: T_final = T2 * R * S * T1
        Base::Matrix4D transform = T2 * R * S * T1;

        // --- Loop through grouped elements and apply the transform ---
        for (int i = 1; c->hasElement(i); ++i) {
            int groupedGeoId = c->getGeoId(i);
            if (groupedGeoId == GeoEnum::GeoUndef) {
                continue;
            }

            // Get the slave's current (pre-solve) state
            Part::Geometry* groupedGeo = Geoms[checkGeoId(groupedGeoId)].geo;

            // Apply the calculated transformation
            groupedGeo->transform(transform);
        }
    }

    preSolveGroupStates.clear();
}
