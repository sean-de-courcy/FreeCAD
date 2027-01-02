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

#pragma once

#include <memory>
#include <functional>
#include <array>
#include <optional>
#include <map>
#include <tuple>

#include <Base/Persistence.h>
#include <CXX/Objects.hxx>
#include <Mod/Part/App/TopoShape.h>

#include "Constraint.h"
#include "GeoList.h"
#include "planegcs/GCS.h"


namespace Sketcher
{
// Forward declarations
class SolverGeometryExtension;

/// FreeCAD-CH (ops#1455): who moves the geometry
enum class MoveKind
{
    Placed,  ///< a command or a script: what is moved goes as near its target as it can
    Dragged  ///< the user's drag: also, what Onshape leaves in place while dragging stays
};

class SketcherExport Sketch: public Base::Persistence
{
    TYPESYSTEM_HEADER_WITH_OVERRIDE();

public:
    Sketch();
    ~Sketch() override;

    // from base class
    unsigned int getMemSize() const override;
    void Save(Base::Writer& /*writer*/) const override;
    void Restore(Base::XMLReader& /*reader*/) override;

    /// solve the actual set up sketch
    int solve();
    /** FreeCAD-CH (ops#640, ops#656 D4 row 1): solves the set up sketch with only some parameters
     * as unknowns, by least motion; every other parameter is held exactly where it is.
     *
     * @param isFree whether a parameter of the geometry geoId (point pos, index in that point or
     *        in the curve's own parameters) is an unknown. A driven dimension's value is always one.
     * @param allowedErrors the constraints (1-based tags) that must hold at the solution, each with
     *        the largest error allowed there.
     * @return GCS::Success with the geometry written when the solve converged and every one of
     *         @p allowedErrors holds; otherwise GCS::Failed with the parameters as they were.
     *         Call endHolding() after the last one: the solver may be left set up for a part of
     *         the sketch. The diagnosis (conflicts, redundancies, degrees of freedom) is always the
     *         one setUpSketch made.
     * @param fullTrial FreeCAD-CH (ops#1455): false: a narrowed system whose dependent constraints
     *        contradict each other to first order gets no trial solve in its diagnosis (it would cost up
     *        to 100 factorisations, nearly always to fail); trialsRefused() counts them.
     */
    int solveHolding(
        const std::function<bool(int geoId, PointPos pos, int index)>& isFree,
        const std::map<int, double>& allowedErrors,
        bool fullTrial = true
    );
    /// FreeCAD-CH (ops#1455): how many diagnoses solveHolding() made without a trial solve so far
    int trialsRefused() const
    {
        return GCSsys.getTrialsRefused();
    }
    /** FreeCAD-CH (ops#658): solves the set up sketch again, after solve() failed, with the driving
     * datums of the constraints in @p from ramped from the value given there (the one the drawn
     * geometry was solved with) to their set up value, in steps each of which the solver
     * converges from the one before. A change that moves geometry far (an arc Angle 270 -> 72
     * degrees at r 4 m: the end travels about 14 m) is more than the solver's trust region covers
     * in its iterations, since its steps leave the curve. Only DogLeg, as solve()'s first try.
     *
     * @p mayStart (ops#1602), when given, is asked with the drawn geometry and the values it would
     * start from set up: nothing is tried where it says no.
     *
     * @return GCS::Success with the geometry written as solve() writes it; otherwise GCS::Failed
     *         with the parameters as they were. The datums are at their set up values either way.
     */
    int solveByContinuation(
        const std::map<const Constraint*, double>& from,
        const std::function<bool()>& mayStart = {}
    );
    /** FreeCAD-CH (ops#1604): after a solve that succeeded, solves once more from the drawn geometry, the
     * first step the whole Gauss-Newton one. A solve starts with short steps downhill, which carry parts
     * along that the changed dimension need not move; one drawn close to its mirror image can end up as
     * that. The whole step leaves such parts where they are. The second figure is taken only if every point,
     * radius and focus that differs moved less than in the first, also as seen from the other points of
     * its curve and from the point that a constraint holds it apart from, and @p accept agrees.
     *
     * @return GCS::Success with the second figure; otherwise GCS::Failed with the first, to the bit
     */
    int solveNearer(const std::function<bool()>& accept);
    /** FreeCAD-CH (ops#1621): the arcs of circles whose ends the solve took past each other: both are
     * joined to, or lie on, something, and the solver's end angle is below its start angle. Written back,
     * such an arc is the rest of its circle. Not one that runs on (a Tangent or a Perpendicular at an end),
     * nor one of a pattern or a group. Only of a solution from the drawing: a set-up takes the angles anew
     */
    std::vector<int> arcsPastTheirEnds() const;
    /// FreeCAD-CH (ops#656): sets the whole sketch up again after solveHolding(); with @p solved,
    /// finishes the solve as solve() does. Returns GCS::Success when that finish succeeded.
    int endHolding(bool solved);
    /** FreeCAD-CH (ops#1455): writes a pose worked out in closed form into the set up sketch and
     * keeps it only when it is a solution the solver leaves where it is ("place, then check").
     *
     * @param pose the value of each parameter of the placed entity, by geometry id, point and index
     *        in that point (or in the curve's own parameters). Each must be an unknown: a blocked or
     *        an external one refuses the pose.
     * @param allowedErrors as for solveHolding().
     * @return GCS::Success with the solve finished as solve() finishes it; otherwise GCS::Failed with
     *         the sketch as it was, ready for solve(). It makes no diagnosis: setUpSketch's holds.
     */
    int placeHolding(
        const std::map<std::tuple<int, PointPos, int>, double>& pose,
        const std::map<int, double>& allowedErrors
    );
    /// FreeCAD-CH (ops#656): every constraint's error at the current parameters, by tag, one pass
    std::map<int, double> calculateConstraintErrors() const;
    /// FreeCAD-CH (ops#1523): what linesTurnedByLeastMotion() finds
    struct TurnedLines
    {
        std::set<int> geoIds;
        /// the internal geometry where the path ends; empty when no line turns
        std::vector<std::unique_ptr<Part::Geometry>> geometry;
    };
    /// FreeCAD-CH (ops#1523): the lines whose Angle holds as set up and that would run the other way
    /// if the sketch met its constraints by least motion, moving only what @p isFree says (all, if
    /// empty); no value if it cannot, or is not known. Not after solve()
    /// With @p sided also lines without an Angle that a distance is measured from (ops#1455)
    std::optional<TurnedLines> linesTurnedByLeastMotion(
        const std::function<bool(int geoId, PointPos pos, int index)>& isFree = {},
        bool sided = false);
    /// FreeCAD-CH (ops#1523): lines that the next setUpSketch takes as turned round, on top of what
    /// their constraints say (a trial); until set again. See orientationAfterTurn()
    void setTurnedLines(std::set<int> geoIds)
    {
        turnedLines = std::move(geoIds);
    }
    const std::set<int>& getTurnedLines() const
    {
        return turnedLines;
    }
    /// FreeCAD-CH (ops#1621): arcs of circles that the next setUpSketch gives one angle for both their ends
    /// (a trial): no length, as Onshape shrinks an arc whose ends would pass each other. Until set again.
    /// The arc is written with the length it had
    void setShrunkArcs(std::set<int> geoIds)
    {
        shrunkArcs = std::move(geoIds);
    }
    /// FreeCAD-CH (ops#1590): lines whose length the next setUpSketch takes along X or Y in the direction
    /// they have in its geometry (a trial), as DistanceX and DistanceY do; until set again. Only for
    /// lines that are level or upright there and that other constraints hold so
    void setDirectedLengths(std::set<int> geoIds)
    {
        directedLengths = std::move(geoIds);
    }
    /// The orientation a constraint has once the lines of setTurnedLines() run the other way: the
    /// HalfTurn of a driving Angle, and the side of the line that a Distance or a Tangent names. The
    /// line's kind is read from the last setUpSketch
    ConstraintOrientation orientationAfterTurn(const Constraint& constraint) const;
    /// resets the solver
    int resetSolver();
    /// get standard (aka fine) solver precision
    double getSolverPrecision()
    {
        return GCSsys.getFinePrecision();
    }
    /// delete all geometry and constraints, leave an empty sketch
    void clear();
    /** set the sketch up with geoms and constraints
     *
     * returns the degree of freedom of a sketch and calculates a list of
     * conflicting constraints
     *
     * 0 degrees of freedom correspond to a fully constrained sketch
     * -1 degrees of freedom correspond to an over-constrained sketch
     * positive degrees of freedom correspond to an under-constrained sketch
     *
     * an over-constrained sketch will always contain conflicting constraints
     * a fully constrained or under-constrained sketch may contain conflicting
     * constraints or may not
     */
    int setUpSketch(
        const std::vector<Part::Geometry*>& GeoList,
        const std::vector<Constraint*>& ConstraintList,
        int extGeoCount = 0
    );
    /// return the actual geometry of the sketch a TopoShape
    Part::TopoShape toShape() const;
    /// add unspecified geometry
    int addGeometry(const Part::Geometry* geo, bool fixed = false);
    /// add unspecified geometry
    int addGeometry(const std::vector<Part::Geometry*>& geos, bool fixed = false);
    /// add unspecified geometry, where each element's "fixed" status is given by the
    /// blockedGeometry array
    int addGeometry(
        const std::vector<Part::Geometry*>& geos,
        const std::vector<bool>& blockedGeometry,
        const std::set<int>& inGroupGeoIds
    );
    /// get boolean list indicating whether the geometry is to be blocked or not
    void getBlockedGeometry(
        std::vector<bool>& blockedGeometry,
        std::vector<bool>& unenforceableConstraints,
        const std::vector<Constraint*>& ConstraintList
    ) const;
    /// returns the actual geometry
    std::vector<Part::Geometry*> extractGeometry(
        bool withConstructionElements = true,
        bool withExternalElements = false
    ) const;

    GeoListFacade extractGeoListFacade() const;

    void updateExtension(int geoId, std::unique_ptr<Part::GeometryExtension>&& ext);
    /// get the geometry as python objects
    Py::Tuple getPyGeometry() const;

    /// retrieves the index of a point
    int getPointId(int geoId, PointPos pos) const;
    /// retrieves a point
    Base::Vector3d getPoint(int geoId, PointPos pos) const;

    /// FreeCAD-CH (ops#640, sketch conflicts): constraint indices (0-based) the next setUpSketch
    /// leaves out of the solve, as it does unenforceable ones (a conflict solved around)
    void setSkippedConstraints(std::set<int> skipped)
    {
        skippedConstraints = std::move(skipped);
    }
    const std::set<int>& getSkippedConstraints() const
    {
        return skippedConstraints;
    }
    /// FreeCAD-CH (ops#1455, notes/loose-point-slides-1455.md): a point that the next setUpSketch holds
    /// at a share of the way from one point to another, along the axis their drawn line is nearer to
    struct HeldShare
    {
        std::pair<int, PointPos> point;
        std::pair<int, PointPos> from;
        std::pair<int, PointPos> to;
        double share = 0.0;
        /// ops#1586: ends of arcs about one centre, held by their angles: where the point is now, which
        /// must be its share up to whole turns
        bool onArcs = false;
    };
    /// Until set again. The tags of these equations follow those of the sketch's constraints
    void setHeldShares(std::vector<HeldShare> shares)
    {
        heldShares = std::move(shares);
    }
    /// FreeCAD-CH (ops#1455): see GCS::System::setDependentTogether; lasts until set again
    void setDependentTogether(bool together)
    {
        dependentTogether = together;
        GCSsys.setDependentTogether(together);
    }
    /// FreeCAD-CH (ops#1455, B2): the next setUpSketch diagnoses with at most one equation left
    /// out per dependent group (SketchObject::solve's retry only, cleared before it returns)
    void setRedundancyByEquation(bool byEquation)
    {
        redundancyByEquation = byEquation;
        GCSsys.setRedundancyByEquation(byEquation);
    }
    /// FreeCAD-CH (ops#1471): when a set-up gives a Tangent at a third point held on both of its curves
    /// (buildTangentContactPoints, (v)), not only at an end of one of them. UnlessMet: not when every
    /// such Tangent is met as drawn to the edge form's bar, though not at the point
    enum class HeldTangents
    {
        UnlessMet,
        Always,
        Never
    };
    void setTangentsAtHeldPoints(HeldTangents when)
    {
        heldTangents = when;
    }
    /// whether the last setUpSketch asked for such a Tangent at its point (one drawn over 45 degrees
    /// off, or a concentric pair, is given in the edge form all the same)
    bool hasTangentAtHeldPoint() const
    {
        return tangentAtHeldPointFound;
    }
    /// whether it found such Tangents and left them in the edge form, met as drawn
    bool hasHeldTangentMetAsDrawn() const
    {
        return heldTangentMetAsDrawn;
    }

    // Inline methods
    inline bool hasConflicts() const
    {
        return !Conflicting.empty();
    }
    inline const std::vector<int>& getConflicting() const
    {
        return Conflicting;
    }
    inline bool hasRedundancies() const
    {
        return !Redundant.empty();
    }
    inline const std::vector<int>& getRedundant() const
    {
        return Redundant;
    }
    inline bool hasPartialRedundancies() const
    {
        return !PartiallyRedundant.empty();
    }
    inline const std::vector<int>& getPartiallyRedundant() const
    {
        return PartiallyRedundant;
    }

    inline float getSolveTime() const
    {
        return SolveTime;
    }

    inline bool hasMalformedConstraints() const
    {
        return !MalformedConstraints.empty();
    }
    inline const std::vector<int>& getMalformedConstraints() const
    {
        return MalformedConstraints;
    }

public:
    std::set<std::pair<int, Sketcher::PointPos>> getDependencyGroup(int geoId, PointPos pos) const;

    std::shared_ptr<SolverGeometryExtension> getSolverExtension(int geoId) const;


public:
    /** set the datum of a distance or angle constraint to a certain value and solve
     * This can cause the solving to fail!
     */
    int setDatum(int constrId, double value);

    /** initializes a point (or curve) drag by setting the current
     * sketch status as a reference
     */
    int initMove(
        const std::vector<GeoElementId>& geoEltIds,
        bool fine = true,
        MoveKind kind = MoveKind::Placed
    );
    int initMove(int geoId, PointPos pos, bool fine = true);

    /** Initializes a B-spline piece drag by setting the current
     * sketch status as a reference. Only moves piece around `firstPoint`.
     */
    int initBSplinePieceMove(int geoId, PointPos pos, const Base::Vector3d& firstPoint, bool fine = true);

    /** Resets the initialization of a point or curve drag
     */
    void resetInitMove();

    /** Limits a b-spline drag to the segment around `firstPoint`.
     */
    int limitBSplineMove(int geoId, PointPos pos, const Base::Vector3d& firstPoint);

    /** move this point (or curve) to a new location and solve.
     * This will introduce some additional weak constraints expressing
     * a condition for satisfying the new point location!
     * The relative flag permits moving relatively to the current position.
     * A move that initMove() has set up keeps the kind it was given there, except that a Placed
     * one never runs with the equations of a drag.
     */
    int moveGeometries(
        const std::vector<GeoElementId>& geoEltIds,
        Base::Vector3d toPoint,
        bool relative = false,
        MoveKind kind = MoveKind::Placed
    );
    int moveGeometry(int geoId, PointPos pos, Base::Vector3d toPoint, bool relative = false);

    /**
     * Sets whether the initial solution should be recalculated while dragging after a certain
     * distance from the previous drag point for smoother dragging operation.
     */
    bool getRecalculateInitialSolutionWhileMovingPoint() const
    {
        return RecalculateInitialSolutionWhileMovingPoint;
    }

    void setRecalculateInitialSolutionWhileMovingPoint(bool recalculateInitialSolutionWhileMovingPoint)
    {
        RecalculateInitialSolutionWhileMovingPoint = recalculateInitialSolutionWhileMovingPoint;
    }

    /// add dedicated geometry
    //@{
    /// add a point
    int addPoint(const Part::GeomPoint& point, bool fixed = false);
    /// add an infinite line
    int addLine(const Part::GeomLineSegment& line, bool fixed = false);
    /// add a line segment
    int addLineSegment(const Part::GeomLineSegment& lineSegment, bool fixed = false);
    /// add a arc (circle segment)
    int addArc(const Part::GeomArcOfCircle& circleSegment, bool fixed = false);
    /// add a circle
    int addCircle(const Part::GeomCircle& circle, bool fixed = false);
    /// add an ellipse
    int addEllipse(const Part::GeomEllipse& ellipse, bool fixed = false);
    /// add an arc of ellipse
    int addArcOfEllipse(const Part::GeomArcOfEllipse& ellipseSegment, bool fixed = false);
    /// add an arc of hyperbola
    int addArcOfHyperbola(const Part::GeomArcOfHyperbola& hyperbolaSegment, bool fixed = false);
    /// add an arc of parabola
    int addArcOfParabola(const Part::GeomArcOfParabola& parabolaSegment, bool fixed = false);
    /// add a BSpline
    int addBSpline(const Part::GeomBSplineCurve& spline, bool fixed = false);
    //@}


    /// constraints
    //@{
    /// add all constraints in the list
    int addConstraints(const std::vector<Constraint*>& ConstraintList);
    /// add all constraints in the list, provided that are enforceable
    int addConstraints(
        const std::vector<Constraint*>& ConstraintList,
        const std::vector<bool>& unenforceableConstraints
    );
    /// add one constraint to the sketch
    int addConstraint(const Constraint* constraint);

    /// Updates the internal constraints of the given indexes
    bool updateConstraints(
        const std::vector<int>& constrIds,
        const std::vector<Constraint*>& ConstraintList
    );

    /**
     *   add a fixed X coordinate constraint to a point
     *
     *   double * value is a pointer to double allocated in the heap, containing the
     *   constraint value and already inserted into either the FixParameters or
     *   Parameters array, as the case may be.
     */
    int addCoordinateXConstraint(int geoId, PointPos pos, double* value, bool driving = true);
    /**
     *   add a fixed Y coordinate constraint to a point
     *
     *   double * value is a pointer to double allocated in the heap, containing the
     *   constraint value and already inserted into either the FixParameters or
     *   Parameters array, as the case may be.
     */
    int addCoordinateYConstraint(int geoId, PointPos pos, double* value, bool driving = true);
    /**
     *   add a horizontal distance constraint to two points or line ends
     *
     *   double * value is a pointer to double allocated in the heap, containing the
     *   constraint value and already inserted into either the FixParameters or
     *   Parameters array, as the case may be.
     */
    int addDistanceXConstraint(int geoId, double* value, bool driving = true);
    /**
     *   add a horizontal distance constraint to two points or line ends
     *
     *   double * value is a pointer to double allocated in the heap, containing the
     *   constraint value and already inserted into either the FixParameters or
     *   Parameters array, as the case may be.
     */
    int addDistanceXConstraint(
        int geoId1,
        PointPos pos1,
        int geoId2,
        PointPos pos2,
        double* value,
        bool driving = true
    );
    /**
     *   add a vertical distance constraint to two points or line ends
     *
     *   double * value is a pointer to double allocated in the heap, containing the
     *   constraint value and already inserted into either the FixParameters or
     *   Parameters array, as the case may be.
     */
    int addDistanceYConstraint(int geoId, double* value, bool driving = true);
    /**
     *   add a vertical distance constraint to two points or line ends
     *
     *   double * value is a pointer to double allocated in the heap, containing the
     *   constraint value and already inserted into either the FixParameters or
     *   Parameters array, as the case may be.
     */
    int addDistanceYConstraint(
        int geoId1,
        PointPos pos1,
        int geoId2,
        PointPos pos2,
        double* value,
        bool driving = true
    );
    /// add a horizontal constraint to a geometry
    int addHorizontalConstraint(int geoId);
    int addHorizontalConstraint(int geoId1, PointPos pos1, int geoId2, PointPos pos2);
    /// add a vertical constraint to a geometry
    int addVerticalConstraint(int geoId);
    int addVerticalConstraint(int geoId1, PointPos pos1, int geoId2, PointPos pos2);
    /// add a coincident constraint to two points of two geometries
    int addPointCoincidentConstraint(int geoId1, PointPos pos1, int geoId2, PointPos pos2);
    /**
     *   add a length or distance constraint
     *
     *   double * value is a pointer to double allocated in the heap, containing the
     *   constraint value and already inserted into either the FixParameters or
     *   Parameters array, as the case may be.
     */
    int addDistanceConstraint(int geoId1, double* value, bool driving = true);
    /// FreeCAD-CH (ops#1590): add the length of a level or upright line in the direction it has now
    int addDirectedLengthConstraint(int geoId, double* value);
    /**
     *   add a length or distance constraint
     *
     *   double * value is a pointer to double allocated in the heap, containing the
     *   constraint value and already inserted into either the FixParameters or
     *   Parameters array, as the case may be.
     */
    int addDistanceConstraint(
        int geoId1,
        PointPos pos1,
        int geoId2,
        double* value,
        ConstraintOrientation orientation,
        bool driving = true
    );
    /**
     *   add a length or distance constraint
     *
     *   double * value is a pointer to double allocated in the heap, containing the
     *   constraint value and already inserted into either the FixParameters or
     *   Parameters array, as the case may be.
     */
    int addDistanceConstraint(
        int geoId1,
        PointPos pos1,
        int geoId2,
        PointPos pos2,
        double* value,
        bool driving = true
    );
    /**
     *   add a length or distance constraint
     *
     *   double * value is a pointer to double allocated in the heap, containing the
     *   constraint value and already inserted into either the FixParameters or
     *   Parameters array, as the case may be.
     */
    int addDistanceConstraint(
        int geoId1,
        int geoId2,
        double* value,
        ConstraintOrientation orientation,
        bool driving = true
    );

    /// add a parallel constraint between two lines
    int addParallelConstraint(int geoId1, int geoId2);
    /// add a perpendicular constraint between two lines
    int addPerpendicularConstraint(int geoId1, int geoId2);
    /// add a perpendicular constraint between two points and a line
    int addPerpendicularConstraint(int geoId1, PointPos pos1, int geoId2, PointPos pos2, int geoId3);
    /// add a tangency constraint between two geometries
    int addTangentConstraint(int geoId1, int geoId2, ConstraintOrientation orientation);
    /// FreeCAD-CH (ops#1453): an edge-to-edge tangency given to the solver as angle-via-point at
    /// the solver point @p pointId the two curves already share. -1 when the pair or the drawn
    /// angle does not allow it (the caller then adds the edge form).
    int addTangentAtContactPoint(int geoId1, int geoId2, ConstraintOrientation orientation, int pointId);
    int addTangentLineAtBSplineKnotConstraint(
        int checkedlinegeoId,
        int checkedbsplinegeoId,
        int checkedknotgeoid
    );
    int addTangentLineEndpointAtBSplineKnotConstraint(
        int checkedlinegeoId,
        PointPos endpointPos,
        int checkedbsplinegeoId,
        int checkedknotgeoid
    );
    int addAngleAtPointConstraint(
        int geoId1,
        PointPos pos1,
        int geoId2,
        PointPos pos2,
        int geoId3,
        PointPos pos3,
        double* value,
        ConstraintType cTyp,
        bool driving = true
    );
    /**
     *   add a radius constraint on a circle or an arc
     *
     *   double * value is a pointer to double allocated in the heap, containing the
     *   constraint value and already inserted into either the FixParameters or
     *   Parameters array, as the case may be.
     */
    int addRadiusConstraint(int geoId, double* value, bool driving = true);
    /**
     *   add a radius constraint on a circle or an arc
     *
     *   double * value is a pointer to double allocated in the heap, containing the
     *   constraint value and already inserted into either the FixParameters or
     *   Parameters array, as the case may be.
     */
    int addDiameterConstraint(int geoId, double* value, bool driving = true);
    /**
     *   add an angle constraint on a line or between two lines
     *
     *   double * value is a pointer to double allocated in the heap, containing the
     *   constraint value and already inserted into either the FixParameters or
     *   Parameters array, as the case may be.
     */
    /// @p halfTurn: the direction is the value plus half a turn (ops#1523), of a line only
    int addAngleConstraint(int geoId, double* value, bool driving = true, bool halfTurn = false);
    /**
     *   add an angle constraint on a line or between two lines
     *
     *   double * value is a pointer to double allocated in the heap, containing the
     *   constraint value and already inserted into either the FixParameters or
     *   Parameters array, as the case may be.
     */
    int addAngleConstraint(
        int geoId1,
        int geoId2,
        double* value,
        bool driving = true,
        bool halfTurn = false
    );
    /**
     *   add an angle constraint on a line or between two lines
     *
     *   double * value is a pointer to double allocated in the heap, containing the
     *   constraint value and already inserted into either the FixParameters or
     *   Parameters array, as the case may be.
     */
    int addAngleConstraint(
        int geoId1,
        PointPos pos1,
        int geoId2,
        PointPos pos2,
        double* value,
        bool driving = true,
        bool halfTurn = false
    );
    /**
     *   add angle-via-point constraint between any two curves
     *
     *   double * value is a pointer to double allocated in the heap, containing the
     *   constraint value and already inserted into either the FixParameters or
     *   Parameters array, as the case may be.
     */
    int addAngleViaPointConstraint(
        int geoId1,
        int geoId2,
        int geoId3,
        PointPos pos3,
        double value,
        bool driving = true
    );
    /// add an equal length or radius constraints between two lines or between circles and arcs
    int addEqualConstraint(int geoId1, int geoId2);
    /// add a point on line constraint
    int addPointOnObjectConstraint(int geoId1, PointPos pos1, int geoId2, bool driving = true);
    /// add a point on B-spline constraint: needs a parameter
    int addPointOnObjectConstraint(
        int geoId1,
        PointPos pos1,
        int geoId2,
        double* pointparam,
        bool driving = true
    );
    /// add a symmetric constraint between two points with respect to a line
    int addSymmetricConstraint(int geoId1, PointPos pos1, int geoId2, PointPos pos2, int geoId3);
    /// add a symmetric constraint between three points, the last point is in the middle of the
    /// first two
    int addSymmetricConstraint(
        int geoId1,
        PointPos pos1,
        int geoId2,
        PointPos pos2,
        int geoId3,
        PointPos pos3
    );
    /**
     *   add a snell's law constraint
     *
     *   double * value and double * second are each a pointer to double
     *   allocated in the heap and already inserted into either the
     *   FixParameters or Parameters array, as the case may be.
     *
     *   value must contain the constraint value (the ratio of n2/n1)
     *   second may be initialized to any value, however the solver will
     *   provide n1 in value and n2 in second.
     */
    int addSnellsLawConstraint(
        int geoIdRay1,
        PointPos posRay1,
        int geoIdRay2,
        PointPos posRay2,
        int geoIdBnd,
        double* value,
        double* second,
        bool driving = true
    );
    //@}

    /// Internal Alignment constraints
    //@{
    /// add InternalAlignmentEllipseMajorDiameter to a line and an ellipse
    int addInternalAlignmentEllipseMajorDiameter(int geoId1, int geoId2);
    int addInternalAlignmentEllipseMinorDiameter(int geoId1, int geoId2);
    int addInternalAlignmentEllipseFocus1(int geoId1, int geoId2);
    int addInternalAlignmentEllipseFocus2(int geoId1, int geoId2);
    /// add InternalAlignmentHyperbolaMajorRadius to a line and a hyperbola
    int addInternalAlignmentHyperbolaMajorDiameter(int geoId1, int geoId2);
    int addInternalAlignmentHyperbolaMinorDiameter(int geoId1, int geoId2);
    int addInternalAlignmentHyperbolaFocus(int geoId1, int geoId2);
    int addInternalAlignmentParabolaFocus(int geoId1, int geoId2);
    int addInternalAlignmentParabolaFocalDistance(int geoId1, int geoId2);
    int addInternalAlignmentBSplineControlPoint(int geoId1, int geoId2, int poleindex);
    int addInternalAlignmentKnotPoint(int geoId1, int geoId2, int knotindex);
    //@}
public:
    // This func is to be used during angle-via-point constraint creation. It calculates
    // the angle between geoId1,geoId2 at point px,py. The point should be on both curves,
    // otherwise the result will be systematically off (but smoothly approach the correct
    // value as the point approaches intersection of curves).
    double calculateAngleViaPoint(int geoId1, int geoId2, double px, double py);

    double calculateAngleViaParams(int geoId1, int geoId2, double param1, double param2);

    // This is to be used for rendering of angle-via-point constraint.
    Base::Vector3d calculateNormalAtPoint(int geoIdCurve, double px, double py) const;

    // icstr should be the value returned by addXXXXConstraint
    // see more info in respective function in GCS.
    double calculateConstraintError(int icstr)
    {
        return GCSsys.calculateConstraintErrorByTag(icstr);
    }

    /// Returns the size of the Geometry
    int getGeometrySize() const
    {
        return Geoms.size();
    }

    enum GeoType
    {
        None = 0,
        Point = 1,    // 1 Point(start), 2 Parameters(x,y)
        Line = 2,     // 2 Points(start,end), 4 Parameters(x1,y1,x2,y2)
        Arc = 3,      // 3 Points(start,end,mid), (4)+5 Parameters((x1,y1,x2,y2),x,y,r,a1,a2)
        Circle = 4,   // 1 Point(mid), 3 Parameters(x,y,r)
        Ellipse = 5,  // 1 Point(mid), 5 Parameters(x,y,r1,r2,phi)
                      // phi=angle xaxis of ellipse with respect of sketch xaxis
        ArcOfEllipse = 6,
        ArcOfHyperbola = 7,
        ArcOfParabola = 8,
        BSpline = 9
    };

private:
    float SolveTime;
    bool RecalculateInitialSolutionWhileMovingPoint;

    // regulates a second solve for cases where there result of having update the geometry (e.g. via
    // OCCT) needs to be taken into account by the solver (for example to provide the right value of
    // non-driving constraints)
    bool resolveAfterGeometryUpdated;

private:
    /// container element to store and work with the geometric elements of this sketch
    struct GeoDef
    {
        Part::Geometry* geo {};  ///< Pointer to the geometry
        GeoType type = None;     ///< Type of the geometry
        bool external = false;   ///< Flag for external geometries
        int index = -1;          ///< Index in the corresponding storage vector (Lines, Arcs, ...)
        int startPointId = -1;   ///< Index in Points of the start point of this geometry
        int midPointId = -1;     ///< Index in Points of the mid point of this geometry
        int endPointId = -1;     ///< Index in Points of the end point of this geometry
    };
    /// container element to store and work with the constraints of this sketch
    struct ConstrDef
    {
        Constraint* constr {};  ///< Pointer to the constraint
        bool driving = true;
        double* value {};
        double* secondvalue {};  ///< Needed for SnellsLaw
    };
    /// FreeCAD-CH (Onshape's sketch patterns): the solver's equations of one Pattern constraint
    /// (SketchPattern.h): every copy where the pattern puts its seed. -1 when malformed.
    int addPatternConstraint(const Constraint* constraint, ConstrDef& c);

    /// FreeCAD-CH (ops#1523): whether an Angle's direction is its value plus half a turn
    bool isHalfTurn(const Constraint& constraint) const;

    std::vector<GeoDef> Geoms;
    std::vector<ConstrDef> Constrs;
    GCS::System GCSsys;
    int ConstraintsCounter;
    std::vector<int> Conflicting;
    std::set<int> skippedConstraints;
    std::set<int> turnedLines;  // ops#1523, never reset by clear()
    std::set<int> directedLengths;  // ops#1590, never reset by clear()
    std::set<int> shrunkArcs;       // ops#1621, nor this
    std::vector<HeldShare> heldShares;  // ops#1455, never reset by clear()
    void addHeldShares();
    bool redundancyByEquation = false;
    bool dependentTogether = false;
    /// FreeCAD-CH (ops#1453): the edge-to-edge Tangents whose curves already share a held point,
    /// with the solver point their tangency is given at. Built once per setUpSketch.
    std::map<const Constraint*, int> tangentContactPoints;
    HeldTangents heldTangents = HeldTangents::UnlessMet;  // ops#1471, never reset by clear()
    bool tangentAtHeldPointFound = false;                 // set by buildTangentContactPoints()
    bool heldTangentMetAsDrawn = false;                   // the same
    void buildTangentContactPoints(
        const std::vector<Constraint*>& constraintList,
        const std::vector<bool>& unenforceableConstraints
    );
    std::vector<int> Redundant;
    std::vector<int> PartiallyRedundant;
    std::vector<int> MalformedConstraints;

    std::vector<double*> pDependentParametersList;

    // map of geoIds to corresponding solverextensions. This is useful when solved geometry is NOT
    // to be assigned to the SketchObject
    std::vector<std::shared_ptr<SolverGeometryExtension>> solverExtensions;

    // maps a geoid corresponding to an internalgeometry (focus,knot,pole) to the geometry it
    // defines (ellipse, hyperbola, B-Spline)
    std::map<int, int> internalAlignmentGeometryMap;

    std::vector<std::set<std::pair<int, Sketcher::PointPos>>> pDependencyGroups;

    // this map is intended to convert a parameter (double *) into a GeoId/PointPos and parameter
    // number
    std::map<double*, std::tuple<int, Sketcher::PointPos, int>> param2geoelement;

    // solving parameters
    std::vector<double*> Parameters;        // with memory allocation
    std::vector<double> drawnParameters;    // FreeCAD-CH (ops#1604): their values as set up
    std::vector<double*> DrivenParameters;  // with memory allocation
    std::vector<double*> FixParameters;     // with memory allocation
    std::vector<double> MoveParameters, InitParameters;
    std::vector<GCS::Point> Points;
    std::vector<GCS::Line> Lines;
    std::vector<GCS::Arc> Arcs;
    std::vector<GCS::Circle> Circles;
    std::vector<GCS::Ellipse> Ellipses;
    std::vector<GCS::ArcOfEllipse> ArcsOfEllipse;
    std::vector<GCS::ArcOfHyperbola> ArcsOfHyperbola;
    std::vector<GCS::ArcOfParabola> ArcsOfParabola;
    std::vector<GCS::BSpline> BSplines;

    /// FreeCAD-CH (ops#656): solveHolding() left the solver set up for a part of the sketch
    bool holdingNarrowed = false;
    bool isInitMove;
    bool isFine;
    Base::Vector3d initToPoint;
    double moveStep;

    /// FreeCAD-CH (ops#1455): what a drag leaves in place, chosen once, at the press. A new start
    /// on the way holds the same, at the values of the press.
    struct DragHolds
    {
        enum class Rule
        {
            None,       ///< nothing: the drag is solved as any other move
            LineStays,  ///< a line of which an end is held: nothing moves
            Line,       ///< the line's direction and its length
            ArcEnd,     ///< the arc's other end, x and y
            ArcBody     ///< the arc's two angles
        };
        Rule rule = Rule::None;
        /// which of the rule's two equations are needed: one that the constraints imply is left
        /// out, since the solver refuses equations that depend on each other
        std::array<bool, 2> needed {};
        bool freeEnd = false;  ///< ArcEnd: the dragged end can go anywhere, not only along a curve
    };
    MoveKind moveKind = MoveKind::Placed;
    DragHolds dragHolds;
    // FreeCAD-CH (ops#1601): the drag goes without a constraint that depends on the others, and a step
    // not taken for it has not been reported yet
    bool saysStuckDrag = false;
    /// FreeCAD-CH (ops#1623): the last figure a drag's step was shown at, and what it was asked for
    struct ShownStep
    {
        std::vector<double> parameters;
        std::vector<double> targets;
        bool moved = false;    ///< false: still the figure of the press
        bool atLimit = false;  ///< the step before got no further
    };
    ShownStep shownStep;
    /// FreeCAD-CH (ops#1621): the arcs of circles whose two ends are both joined to something: a drag
    /// that takes one end past the other would leave the part of the circle that was not there
    std::vector<int> dragJoinedArcs;
    /// the values the equations hold; the solver has pointers to them
    std::array<double, 5> dragValues {};
    /// the last of the two constraints that hold a dragged arc's centre a little, -1 if none
    int arcCentreHold = -1;

    // Group related things :
    /// container to store information about groups
    struct GroupLineState
    {
        Base::Vector3d startPoint;
        Base::Vector3d endPoint;

        // Convenience method to get the length (scale)
        double getLength() const
        {
            return (endPoint - startPoint).Length();
        }

        // Convenience method to get the orientation vector
        Base::Vector3d getVec() const
        {
            return endPoint - startPoint;
        }
    };
    // This map stores the state of group lines just BEFORE a solve.
    // We will use this to calculate the transformation AFTER the solve.
    // Key: GeoId of the frame line.
    // Value: it's initial position.
    std::map<int, GroupLineState> preSolveGroupStates;
    void captureGroupStates();
    void applyGroupTransformations();
    GroupLineState getGroupLineState(int geoId) const;

public:
    GCS::Algorithm defaultSolver;
    GCS::Algorithm defaultSolverRedundant;
    inline void setDogLegGaussStep(GCS::DogLegGaussStep mode)
    {
        GCSsys.dogLegGaussStep = mode;
    }
    inline void setDebugMode(GCS::DebugMode mode)
    {
        debugMode = mode;
        GCSsys.debugMode = mode;
    }
    inline GCS::DebugMode getDebugMode()
    {
        return debugMode;
    }
    inline void setAutoQRThreshold(int val)
    {
        GCSsys.autoQRThreshold = val;
    }
    inline void setSketchAutoAlgo(bool val)
    {
        GCSsys.autoChooseAlgorithm = val;
    }
    inline void setMaxIter(int maxiter)
    {
        GCSsys.maxIter = maxiter;
    }
    inline void setMaxIterRedundant(int maxiter)
    {
        GCSsys.maxIterRedundant = maxiter;
    }
    inline void setSketchSizeMultiplier(bool mult)
    {
        GCSsys.sketchSizeMultiplier = mult;
    }
    inline void setSketchSizeMultiplierRedundant(bool mult)
    {
        GCSsys.sketchSizeMultiplierRedundant = mult;
    }
    inline void setConvergence(double conv)
    {
        GCSsys.convergence = conv;
    }
    inline void setConvergenceRedundant(double conv)
    {
        GCSsys.convergenceRedundant = conv;
    }
    inline void setQRAlgorithm(GCS::QRAlgorithm alg)
    {
        GCSsys.qrAlgorithm = alg;
    }
    inline GCS::QRAlgorithm getQRAlgorithm()
    {
        return GCSsys.qrAlgorithm;
    }
    inline void setQRPivotThreshold(double val)
    {
        GCSsys.qrpivotThreshold = val;
    }
    inline void setLM_eps(double val)
    {
        GCSsys.LM_eps = val;
    }
    inline void setLM_eps1(double val)
    {
        GCSsys.LM_eps1 = val;
    }
    inline void setLM_tau(double val)
    {
        GCSsys.LM_tau = val;
    }
    inline void setDL_tolg(double val)
    {
        GCSsys.DL_tolg = val;
    }
    inline void setDL_tolx(double val)
    {
        GCSsys.DL_tolx = val;
    }
    inline void setDL_tolf(double val)
    {
        GCSsys.DL_tolf = val;
    }
    inline void setLM_epsRedundant(double val)
    {
        GCSsys.LM_epsRedundant = val;
    }
    inline void setLM_eps1Redundant(double val)
    {
        GCSsys.LM_eps1Redundant = val;
    }
    inline void setLM_tauRedundant(double val)
    {
        GCSsys.LM_tauRedundant = val;
    }
    inline void setDL_tolgRedundant(double val)
    {
        GCSsys.DL_tolgRedundant = val;
    }
    inline void setDL_tolxRedundant(double val)
    {
        GCSsys.DL_tolxRedundant = val;
    }
    inline void setDL_tolfRedundant(double val)
    {
        GCSsys.DL_tolfRedundant = val;
    }

private:
    GCS::DebugMode debugMode;

private:
    bool updateGeometry();
    void tryUpdateGeometry();
    void updateGeometry(const GeoDef&);
    void updatePoint(const GeoDef&);
    void updateLineSegment(const GeoDef&);
    void updateArcOfCircle(const GeoDef&);
    void updateArcOfEllipse(const GeoDef&);
    void updateArcOfHyperbola(const GeoDef&);
    void updateArcOfParabola(const GeoDef&);
    void updateCircle(const GeoDef&);
    void updateEllipse(const GeoDef&);
    void updateBSpline(const GeoDef&);
    bool updateNonDrivingConstraints();

    void calculateDependentParametersElements();

    void clearTemporaryConstraints();

    // FreeCAD-CH (ops#1455): a drag as Onshape does it, notes in ops, sketcher-drag-1455.md
    void addMoveTargets(const std::vector<GeoElementId>& geoEltIds);
    /// the arcs of circles whose ends are both joined to, or lie on, something
    std::vector<int> arcsJoinedAtBothEnds() const;
    /// false once the solver's angles of the arc have taken one end past the other: written back, it
    /// would be the rest of the circle
    bool isArcInOrder(int geoId) const;
    void rememberShownStep();
    std::vector<double> parameterValues() const;
    void putParameters(const std::vector<double>& values);
    double distanceToMoveTargets();
    int goOnFromShownStep(const std::vector<GeoElementId>& geoEltIds, bool relative, int result);
    void setMoveTargets(
        const std::vector<GeoElementId>& geoEltIds,
        const Base::Vector3d& toPoint,
        bool relative
    );
    void chooseDragHolds(const std::vector<GeoElementId>& geoEltIds);
    void chooseLineHolds(int geoId);
    void chooseArcEndHolds(int geoId, PointPos pos);
    void chooseArcBodyHolds(int geoId);
    void addDragHolds(int geoId, PointPos pos);
    /// the curves that the ends of the line are joined to or lie on
    std::set<int> curvesAtEnds(int geoId) const;

    void buildInternalAlignmentGeometryMap(const std::vector<Constraint*>& constraintList);

    int internalSolve(std::string& solvername, int level = 0);

    /// checks if the index bounds and converts negative indices to positive
    int checkGeoId(int geoId) const;
    GCS::Curve* getGCSCurveByGeoId(int geoId);
    const GCS::Curve* getGCSCurveByGeoId(int geoId) const;

    // Block constraints

    /** This function performs a pre-analysis of blocked geometries, separating them into:
     *
     *  1) onlyblockedGeometry : Geometries affected exclusively by a block constraint.
     *
     *  2) blockedGeoIds       : Geometries affected notonly by a block constraint.
     *
     * This is important because 1) can be pre-fixed when creating geometry and constraints
     * before GCS::diagnose() via initSolution(). This is important because if no other constraint
     * affect the geometry, the geometry parameters won't even appear in the Jacobian, and they
     * won't be reported as dependent parameters.
     *
     * On the contrary 2) cannot be pre-fixed because it would lead to redundant constraints and
     * requires a post-analysis, see analyseBlockedConstraintDependentParameters, to fix just the
     * parameters that fulfil the dependacy groups.
     */
    bool analyseBlockedGeometry(
        const std::vector<Part::Geometry*>& internalGeoList,
        const std::vector<Constraint*>& constraintList,
        std::vector<bool>& onlyblockedGeometry,
        std::vector<int>& blockedGeoIds
    ) const;

    /* This function performs a post-analysis of blocked geometries (see analyseBlockedGeometry for
     * more detail on the pre-analysis).
     *
     * Basically identifies which parameters shall be fixed to make geometries having blocking
     * constraints fixed, while not leading to redundant/conflicting constraints. These parameters
     * must belong to blocked geometry. This is, groups may comprise parameters belonging to blocked
     * geometry and parameters belonging to unconstrained geometry. It is licit that the latter
     * remain as dependent parameters. The former are referred to as "blockable parameters".
     *
     * Extending this concept, there may be unsatisfiable groups (because they do not comprise any
     * bloackable parameter), and it is the desired outcome NOT to satisfy such groups.
     *
     * There is not a single combination of fixed parameters from the blockable parameters that
     * satisfy all the dependency groups. However:
     *
     * 1) some combinations do not satisfy all the dependency groups that must be satisfied (e.g.
     * fixing one group containing two blockable parameters with a given one may result in another
     * group, fixable only by the former, not to be satisfied). This leads, in a subsequent
     * diagnosis, to satisfiable unsatisfied groups.
     *
     * 2) some combinations lead to partially redundant constraints, that the solver will silently
     * drop in a subsequent diagnosis, thereby reducing the rank of the system fixing less than it
     * should.
     *
     * Implementation rationale (at this time):
     *
     * The implementation is on the order of the groups provided by the QR decomposition used to
     * reveal the parameters (see System::identifyDependentParameters in GCS). Zeros are made over
     * the pilot of the full R matrix of the QR decomposition, which is a top triangular
     * matrix.This, together with the permutation matrix, allow one to know groups of dependent
     * parameters (cols between rank and full size). Each group refers to a new parameter not
     * affected by the rank in combination with other free parameters intervening in the rank
     * (because of the triangular shape of the R matrix). This results in that each the first column
     * between the rank and the full size, may only depend on a number of parameters, while the last
     * full size column may be dependent on any amount of previously introduced parameters.
     *
     * Thus the rationale is: start from the last group (having **potentially** the larger amount of
     * parameters) and selecting as blocking for that group the latest blockable parameter. Because
     * previous groups do not have access to the last parameter, this can never interfere with
     * previous groups. However, because the last parameter may not be a blockable one, there is a
     * risk of selecting a parameter common with other group, albeit the probability is reduced and
     * probably (I have not demonstrated it though and I am not sure), it leads to the right
     * solution in one iteration.
     *
     */
    bool analyseBlockedConstraintDependentParameters(
        std::vector<int>& blockedGeoIds,
        std::vector<double*>& params_to_block
    ) const;

    /// utility function refactoring fixing the provided parameters and running a new diagnose
    void fixParametersAndDiagnose(std::vector<double*>& params_to_block);
};

}  // namespace Sketcher
