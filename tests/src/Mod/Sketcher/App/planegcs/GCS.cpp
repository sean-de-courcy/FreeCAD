// SPDX-License-Identifier: LGPL-2.1-or-later

#include <gtest/gtest.h>

#include <array>
#include <bit>
#include <cmath>
#include <cstdint>

#include "Mod/Sketcher/App/planegcs/GCS.h"

class SystemTest: public GCS::System
{
public:
    size_t getNumberOfConstraints(int tagID = -1)
    {
        return _getNumberOfConstraints(tagID);
    }
    int getRedundancyTrials() const
    {
        return _getRedundancyTrials();
    }
};

class GCSTest: public ::testing::Test
{
protected:
    void SetUp() override
    {
        _system = std::make_unique<SystemTest>();
    }

    void TearDown() override
    {
        _system.reset();
    }

    SystemTest* System()
    {
        return _system.get();
    }

private:
    std::unique_ptr<SystemTest> _system;
};

TEST_F(GCSTest, clearConstraints)  // NOLINT
{
    // Arrange
    const size_t numConstraints {100};
    for (size_t i = 0; i < numConstraints; ++i) {
        System()->addConstraint(new GCS::Constraint());
    }
    ASSERT_EQ(numConstraints, System()->getNumberOfConstraints());

    // Act
    System()->clear();

    // Assert
    EXPECT_EQ(0, System()->getNumberOfConstraints());
}

// FreeCAD-CH (ops#940): a solve must not depend on where its parameters live in memory. The
// parameters of a sketch are separate heap allocations, so their address order changes from
// process to process. The solver used to order the Jacobian's columns by address
// (SubSystem::initialize, System::solve(A, B)) and to take the start value of a reduced equality
// from the last address (SubSystem::redirectParams), so the same sketch gave different bits, and
// sometimes a different solution, in every process.
namespace
{

// A quadrilateral p0 p1 p2 p3 with sides 10, 7, 9, 6 and the diagonal p0 p2 of 11; its side p3 p0
// is vertical (an Equal of x0 and x3, which the solver reduces to one unknown), so only a
// translation is left free. Every point starts off its place, and x0 and x3 start apart. The
// parameters are stored forward or reversed in memory; the order given to the solver is the same.
// With a drag, p2 is pulled towards (5, 5) by a temporary constraint, as Sketch::movePoint does,
// and the solve takes the two-subsystem path.
struct Quad
{
    std::array<double, 8> store {};
    bool reversed = false;

    double* param(int i)
    {
        return &store[reversed ? 7 - i : i];
    }
};

struct QuadResult
{
    int status = -1;
    std::array<double, 8> values {};
};

QuadResult solveQuad(bool reversed, bool drag)
{
    static const std::array<double, 8> start {0.3, 0.1, 9.2, 1.4, 12.5, 7.9, -0.4, 6.6};
    Quad quad;
    quad.reversed = reversed;
    for (int i = 0; i < 8; ++i) {
        *quad.param(i) = start[i];
    }
    std::array<GCS::Point, 4> pts;
    for (int i = 0; i < 4; ++i) {
        pts[i] = GCS::Point(quad.param(2 * i), quad.param(2 * i + 1));
    }
    double d01 = 10, d12 = 7, d23 = 9, d30 = 6, d02 = 11;
    double targetX = 5, targetY = 5;
    GCS::Point target(&targetX, &targetY);

    GCS::System system;
    system.addConstraintP2PDistance(pts[0], pts[1], &d01, 1);
    system.addConstraintP2PDistance(pts[1], pts[2], &d12, 2);
    system.addConstraintP2PDistance(pts[2], pts[3], &d23, 3);
    system.addConstraintP2PDistance(pts[3], pts[0], &d30, 4);
    system.addConstraintP2PDistance(pts[0], pts[2], &d02, 5);
    system.addConstraintEqual(pts[0].x, pts[3].x, 6);
    if (drag) {
        system.addConstraintP2PCoincident(pts[2], target, GCS::DefaultTemporaryConstraint);
    }
    GCS::VEC_pD params;
    for (int i = 0; i < 8; ++i) {
        params.push_back(quad.param(i));
    }
    system.declareUnknowns(params);
    system.initSolution();
    QuadResult result;
    result.status = system.solve(true, GCS::DogLeg);
    if (result.status == GCS::Success) {
        system.applySolution();
    }
    for (int i = 0; i < 8; ++i) {
        result.values[i] = *quad.param(i);
    }
    return result;
}

double distance(const std::array<double, 8>& v, int a, int b)
{
    return std::hypot(v[2 * a] - v[2 * b], v[2 * a + 1] - v[2 * b + 1]);
}

void expectSolvedQuad(const QuadResult& r)
{
    ASSERT_EQ(r.status, GCS::Success);
    const auto& v = r.values;
    EXPECT_NEAR(distance(v, 0, 1), 10, 1e-9);
    EXPECT_NEAR(distance(v, 1, 2), 7, 1e-9);
    EXPECT_NEAR(distance(v, 2, 3), 9, 1e-9);
    EXPECT_NEAR(distance(v, 3, 0), 6, 1e-9);
    EXPECT_NEAR(distance(v, 0, 2), 11, 1e-9);
    EXPECT_NEAR(v[0], v[6], 1e-9);
}

void expectSameBits(const QuadResult& a, const QuadResult& b)
{
    EXPECT_EQ(a.status, b.status);
    for (int i = 0; i < 8; ++i) {
        EXPECT_EQ(std::bit_cast<std::uint64_t>(a.values[i]), std::bit_cast<std::uint64_t>(b.values[i]))
            << "parameter " << i << ": " << a.values[i] << " forward, " << b.values[i] << " reversed";
    }
}

}  // namespace

TEST_F(GCSTest, solveDoesNotDependOnParameterAddresses)  // NOLINT
{
    QuadResult forward = solveQuad(false, false);
    QuadResult reversed = solveQuad(true, false);
    expectSolvedQuad(forward);
    expectSolvedQuad(reversed);
    expectSameBits(forward, reversed);
}

TEST_F(GCSTest, dragSolveDoesNotDependOnParameterAddresses)  // NOLINT
{
    QuadResult forward = solveQuad(false, true);
    QuadResult reversed = solveQuad(true, true);
    expectSolvedQuad(forward);
    expectSolvedQuad(reversed);
    expectSameBits(forward, reversed);
}

// FreeCAD-CH (ops#1455): when the one-equation contest skips the same equations as the whole-tag
// contest, the second trial solve of a diagnosis would repeat the first, and is left out
TEST_F(GCSTest, repeatedRedundancyTrialIsLeftOut)  // NOLINT
{
    // a point placed at (0, 0) by one tag and at (5, 5) by a later one: two groups, one for each
    // coordinate, and both contests skip the later tag's two equations, of which none holds
    double x = 1.0;
    double y = 2.0;
    double zero = 0.0;
    double five = 5.0;
    System()->addConstraintEqual(&x, &zero, 1);
    System()->addConstraintEqual(&y, &zero, 1);
    System()->addConstraintEqual(&x, &five, 2);
    System()->addConstraintEqual(&y, &five, 2);
    GCS::VEC_pD unknowns {&x, &y};
    System()->declareUnknowns(unknowns);

    System()->initSolution();

    EXPECT_EQ(System()->getRedundancyTrials(), 1);
    GCS::VEC_I conflicting;
    System()->getConflicting(conflicting);
    EXPECT_EQ(conflicting, (GCS::VEC_I {1, 2}));
    EXPECT_FALSE(System()->hasRedundant());
    // the diagnosis leaves the start as it was
    EXPECT_EQ(x, 1.0);
    EXPECT_EQ(y, 2.0);
}

TEST_F(GCSTest, differentRedundancyTrialIsMade)  // NOLINT
{
    // x = y (tag 1) and the point at the origin (tag 2): one group of three equations. The whole
    // tag skipped frees the point along x = y and neither row holds; one row skipped, it does
    double x = 1.0;
    double y = 1.0;
    double z = 3.0;
    double zero = 0.0;
    System()->addConstraintDifference(&x, &y, &zero, 1);
    System()->addConstraintEqual(&z, &zero, 1);
    System()->addConstraintEqual(&x, &zero, 2);
    System()->addConstraintEqual(&y, &zero, 2);
    GCS::VEC_pD unknowns {&x, &y, &z};
    System()->declareUnknowns(unknowns);

    System()->initSolution();

    EXPECT_EQ(System()->getRedundancyTrials(), 2);
    EXPECT_FALSE(System()->hasConflicting());
}

TEST_F(GCSTest, repeatedRedundancyTrialIsMadeWithAPointOnABSpline)  // NOLINT
{
    // the first case beside a point on a B-spline that starts on the interior knot, where the
    // constraint keeps whichever of the two spans the solve before it ended in: the second trial
    // is made. That it is made is what is checked, not that the span changes a result
    double x = 1.0;
    double y = 2.0;
    double zero = 0.0;
    double five = 5.0;
    System()->addConstraintEqual(&x, &zero, 1);
    System()->addConstraintEqual(&y, &zero, 1);
    System()->addConstraintEqual(&x, &five, 2);
    System()->addConstraintEqual(&y, &five, 2);

    std::array<double, 8> poles {0.0, 0.0, 1.0, 2.0, 3.0, 2.0, 4.0, 0.0};
    std::array<double, 4> weights {1.0, 1.0, 1.0, 1.0};
    std::array<double, 3> knots {0.0, 0.5, 1.0};
    GCS::BSpline spline;
    spline.degree = 2;
    spline.periodic = false;
    spline.mult = {3, 1, 3};
    for (std::size_t i = 0; i < weights.size(); ++i) {
        spline.poles.emplace_back(&poles[2 * i], &poles[2 * i + 1]);
        spline.weights.push_back(&weights[i]);
    }
    for (double& knot : knots) {
        spline.knots.push_back(&knot);
    }
    spline.setupFlattenedKnots();
    double px = 2.3;
    double py = 1.7;
    double param = 0.5;
    GCS::Point point(&px, &py);
    System()->addConstraintPointOnBSpline(point, spline, &param, 3);
    GCS::VEC_pD unknowns {&x, &y, &px, &py, &param};
    System()->declareUnknowns(unknowns);

    System()->initSolution();

    EXPECT_EQ(System()->getRedundancyTrials(), 2);
    GCS::VEC_I conflicting;
    System()->getConflicting(conflicting);
    EXPECT_EQ(conflicting, (GCS::VEC_I {1, 2}));
}

// FreeCAD-CH (ops#1455): on a rung of the ladder a diagnosis makes no trial solve when its dependent
// equations contradict each other to first order
class GCSFirstOrderTest: public GCSTest
{
protected:
    // a point placed by x, y and its distance from the origin, (3, 4) and 5 as drawn
    void addPlacedPoint()
    {
        GCS::Point origin(&zero, &zero);
        GCS::Point point(&x, &y);
        System()->addConstraintEqual(&x, &width, 1);
        System()->addConstraintEqual(&y, &height, 2);
        System()->addConstraintP2PDistance(origin, point, &radius, 3);
        GCS::VEC_pD unknowns {&x, &y};
        System()->declareUnknowns(unknowns);
    }

    void expectAsDrawn() const
    {
        EXPECT_EQ(x, 3.0);
        EXPECT_EQ(y, 4.0);
    }

    // the same point placed by its distances from two slanted lines through the origin and its
    // distance from it, turned by `turn`. The curved equation is among the independent ones here
    void addSlantedPoint(double turn)
    {
        const double angle = std::atan2(4.0, 3.0) + turn;
        width = std::fabs(5.0 * std::sin(angle - quarter));
        height = std::fabs(5.0 * std::sin(angle + quarter));
        GCS::Point origin(&zero, &zero);
        GCS::Point point(&x, &y);
        GCS::Line rising;
        rising.p1 = origin;
        rising.p2 = GCS::Point(&one, &one);
        GCS::Line falling;
        falling.p1 = origin;
        falling.p2 = GCS::Point(&minusOne, &one);
        System()->addConstraintP2LDistance(point, rising, &width, true, 1);
        System()->addConstraintP2LDistance(point, falling, &height, false, 2);
        System()->addConstraintP2PDistance(origin, point, &radius, 3);
        GCS::VEC_pD unknowns {&x, &y};
        System()->declareUnknowns(unknowns);
    }

    const double quarter = std::atan(1.0);  // 45 degrees
    double x = 3.0;
    double y = 4.0;
    double zero = 0.0;
    double one = 1.0;
    double minusOne = -1.0;
    double width = 3.0;
    double height = 4.0;
    double radius = 5.0;
};

TEST_F(GCSFirstOrderTest, contradictionGetsNoTrial)  // NOLINT
{
    radius = 5.5;
    addPlacedPoint();
    System()->setTrialOnlyToFirstOrder(true);

    System()->initSolution();

    EXPECT_EQ(System()->getRedundancyTrials(), 0);
    EXPECT_EQ(System()->getTrialsRefused(), 1);
    EXPECT_TRUE(System()->hasConflicting());
    EXPECT_FALSE(System()->hasRedundant());
    expectAsDrawn();
}

TEST_F(GCSFirstOrderTest, contradictionGetsItsTrialByDefault)  // NOLINT
{
    radius = 5.5;
    addPlacedPoint();

    System()->initSolution();

    EXPECT_GT(System()->getRedundancyTrials(), 0);
    EXPECT_EQ(System()->getTrialsRefused(), 0);
    EXPECT_TRUE(System()->hasConflicting());
    expectAsDrawn();
}

TEST_F(GCSFirstOrderTest, nonlinearTieGetsItsTrial)  // NOLINT
{
    // the point turned about the origin: x and y change together, the radius stays. To first order
    // they miss it by 5 (1 - cos(turn)), here about 0.3
    const double angle = std::atan2(4.0, 3.0) + 0.35;
    width = 5.0 * std::cos(angle);
    height = 5.0 * std::sin(angle);
    addPlacedPoint();
    System()->setTrialOnlyToFirstOrder(true);

    System()->initSolution();

    EXPECT_GT(System()->getRedundancyTrials(), 0);
    EXPECT_EQ(System()->getTrialsRefused(), 0);
    EXPECT_FALSE(System()->hasConflicting());
    EXPECT_TRUE(System()->hasRedundant());
    expectAsDrawn();
}

TEST_F(GCSFirstOrderTest, curvedIndependentEquationGetsItsTrial)  // NOLINT
{
    addSlantedPoint(75.0 * quarter / 45.0);
    System()->setTrialOnlyToFirstOrder(true);

    System()->initSolution();

    EXPECT_GT(System()->getRedundancyTrials(), 0);
    EXPECT_EQ(System()->getTrialsRefused(), 0);
    expectAsDrawn();
}

TEST_F(GCSFirstOrderTest, changedIndependentEquationGetsNoTrial)  // NOLINT
{
    // the step moves the point to x = 3.5, where the radius is still missed; it is put back
    width = 3.5;
    addPlacedPoint();
    System()->setTrialOnlyToFirstOrder(true);

    System()->initSolution();

    EXPECT_EQ(System()->getRedundancyTrials(), 0);
    EXPECT_EQ(System()->getTrialsRefused(), 1);
    EXPECT_TRUE(System()->hasConflicting());
    expectAsDrawn();
}

TEST_F(GCSFirstOrderTest, repeatChangedWithItsOriginalGetsItsTrial)  // NOLINT
{
    width = 3.75;
    addPlacedPoint();
    radius = std::hypot(3.75, 4.0);
    System()->addConstraintEqual(&x, &width, 4);
    System()->setTrialOnlyToFirstOrder(true);

    System()->initSolution();

    EXPECT_GT(System()->getRedundancyTrials(), 0);
    EXPECT_EQ(System()->getTrialsRefused(), 0);
    EXPECT_FALSE(System()->hasConflicting());
    expectAsDrawn();
}

TEST_F(GCSFirstOrderTest, mostlyClosedGapGetsItsTrial)  // NOLINT
{
    // turned as above, and the radius off by 0.02 besides: the step closes most of the gap, not all.
    // The dimensions do contradict each other, but the trial says so
    const double angle = std::atan2(4.0, 3.0) + 0.35;
    width = 5.0 * std::cos(angle);
    height = 5.0 * std::sin(angle);
    radius = 5.02;
    addPlacedPoint();
    System()->setTrialOnlyToFirstOrder(true);

    System()->initSolution();

    EXPECT_GT(System()->getRedundancyTrials(), 0);
    EXPECT_EQ(System()->getTrialsRefused(), 0);
    EXPECT_TRUE(System()->hasConflicting());
    expectAsDrawn();
}

TEST_F(GCSFirstOrderTest, contradictionBesideAPointOnABSplineGetsItsTrial)  // NOLINT
{
    // the constraint keeps the span it was last evaluated in: the check must not evaluate it elsewhere
    std::array<double, 6> poles {0.0, 0.0, 1.0, 2.0, 3.0, 0.0};
    std::array<double, 3> weights {1.0, 1.0, 1.0};
    std::array<double, 2> knots {0.0, 1.0};
    GCS::BSpline spline;
    spline.degree = 2;
    spline.periodic = false;
    spline.mult = {3, 3};
    for (std::size_t i = 0; i < weights.size(); ++i) {
        spline.poles.emplace_back(&poles[2 * i], &poles[2 * i + 1]);
        spline.weights.push_back(&weights[i]);
    }
    for (double& knot : knots) {
        spline.knots.push_back(&knot);
    }
    spline.setupFlattenedKnots();
    double px = 1.3;
    double py = 0.9;
    double param = 0.5;
    GCS::Point point(&px, &py);
    radius = 5.5;
    addPlacedPoint();
    System()->addConstraintPointOnBSpline(point, spline, &param, 4);
    GCS::VEC_pD unknowns {&x, &y, &px, &py, &param};
    System()->declareUnknowns(unknowns);
    System()->setTrialOnlyToFirstOrder(true);

    System()->initSolution();

    EXPECT_GT(System()->getRedundancyTrials(), 0);
    EXPECT_EQ(System()->getTrialsRefused(), 0);
    EXPECT_TRUE(System()->hasConflicting());
    expectAsDrawn();
}

// FreeCAD-CH (ops#1455): what a drag leaves in place

TEST_F(GCSTest, freeMotionFollowsTheExactConstraints)  // NOLINT
{
    // a sized line, its ends level: they share one y in the reduced system
    double x1 = 0.0;
    double y1 = 0.0;
    double x2 = 20.0;
    double y2 = 0.0;
    double length = 20.0;
    double fixed = 3.0;
    GCS::Point p1(&x1, &y1);
    GCS::Point p2(&x2, &y2);
    System()->addConstraintP2PDistance(p1, p2, &length, 1);
    System()->addConstraintEqual(&y1, &y2, 2);
    GCS::VEC_pD unknowns {&x1, &y1, &x2, &y2};
    System()->declareUnknowns(unknowns);
    System()->initSolution();

    const auto motion = System()->freeMotion({&x1, &y1, &x2, &y2, &fixed});

    ASSERT_TRUE(motion.has_value());
    EXPECT_GT(motion->row(0).norm(), 0.1);
    EXPECT_NEAR((motion->row(0) - motion->row(2)).norm(), 0.0, 1e-12);  // it can't get longer
    EXPECT_NEAR((motion->row(1) - motion->row(3)).norm(), 0.0, 1e-12);  // nor turn
    EXPECT_NEAR(motion->row(1).norm(), 1.0, 1e-12);                     // but go up
    EXPECT_NEAR(motion->row(0).dot(motion->row(1)), 0.0, 1e-12);
    EXPECT_EQ(motion->row(4).norm(), 0.0);
}

TEST_F(GCSTest, aDragConstraintIsExactAndNoPartOfTheDiagnosis)  // NOLINT
{
    double x = 1.0;
    double y = 2.0;
    double toX = 5.0;
    double toY = 6.0;
    double heldX = 1.0;
    GCS::Point point(&x, &y);
    GCS::Point target(&toX, &toY);
    GCS::VEC_pD unknowns {&x, &y};
    System()->declareUnknowns(unknowns);
    System()->initSolution();
    ASSERT_EQ(System()->dofsNumber(), 2);
    System()->addConstraintP2PCoincident(target, point, GCS::DefaultTemporaryConstraint);
    System()->addConstraintEqual(&x, &heldX, GCS::DragConstraint);
    System()->initSolution();

    EXPECT_TRUE(System()->canHoldDragConstraints());
    ASSERT_EQ(System()->solve(), GCS::Success);
    System()->applySolution();
    EXPECT_NEAR(x, 1.0, 1e-10);
    EXPECT_NEAR(y, 6.0, 1e-8);
    EXPECT_EQ(System()->dofsNumber(), 2);
}

TEST_F(GCSTest, aDragConstraintThatRepeatsAnotherCantBeHeld)  // NOLINT
{
    double x = 1.0;
    double y = 2.0;
    double held = 1.0;
    System()->addConstraintEqual(&x, &held, GCS::DragConstraint);
    System()->addConstraintEqual(&x, &held, GCS::DragConstraint);
    GCS::VEC_pD unknowns {&x, &y};
    System()->declareUnknowns(unknowns);
    System()->initSolution();

    EXPECT_FALSE(System()->canHoldDragConstraints());
    EXPECT_FALSE(System()->freeMotion({&x}).has_value());
}
