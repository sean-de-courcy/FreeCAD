// SPDX-License-Identifier: LGPL-2.1-or-later

#include <bit>
#include <cstdint>
#include <limits>
#include <ostream>
#include <random>

#include <gtest/gtest.h>

#include <Eigen/Core>

#include "Mod/Sketcher/App/planegcs/PivotSearch.h"

// The solver's pivot search must find the element Eigen's own finds, to the last bit (ops#1524)

namespace
{

struct Pivot
{
    std::uint64_t value;
    Eigen::Index row;
    Eigen::Index col;

    bool operator==(const Pivot&) const = default;
};

std::ostream& operator<<(std::ostream& out, const Pivot& pivot)
{
    return out << std::bit_cast<double>(pivot.value) << " at " << pivot.row << ", " << pivot.col;
}

using Score = Eigen::internal::scalar_score_coeff_op<double>;

template<typename Matrix>
Pivot search(Matrix& matrix, Eigen::Index row, Eigen::Index col)
{
    Pivot found {0, -1, -1};
    const double value = matrix.bottomRightCorner(matrix.rows() - row, matrix.cols() - col)
                             .unaryExpr(Score())
                             .maxCoeff(&found.row, &found.col);
    found.value = std::bit_cast<std::uint64_t>(value);
    return found;
}

// As Eigen's decompositions of a MatrixXd search the corner that starts at (row, col)
Pivot solverSearch(Eigen::MatrixXd& matrix, Eigen::Index row, Eigen::Index col)
{
    return search(matrix, row, col);
}

// The same call on a Map, another type, which PivotSearch.h leaves to Eigen's own loop
Pivot eigenSearch(Eigen::MatrixXd& matrix, Eigen::Index row, Eigen::Index col)
{
    Eigen::Map<Eigen::MatrixXd> map(matrix.data(), matrix.rows(), matrix.cols());
    return search(map, row, col);
}

enum class Fill
{
    Random,
    Ties,
    SignsOnly,
    Zeros,
    Denormals,
    Infinities,
    NaNs,
    NaNsAndInfinities,
    AllNaN
};

double element(Fill fill, std::mt19937_64& random)
{
    constexpr double inf = std::numeric_limits<double>::infinity();
    constexpr double nan = std::numeric_limits<double>::quiet_NaN();
    const double sign = random() % 2 == 0 ? 1.0 : -1.0;
    const double any = sign * static_cast<double>(random() >> 11U) * 0x1p-53;
    const bool rare = random() % 9 == 0;
    switch (fill) {
        case Fill::Random:
            return any;
        case Fill::Ties:
            return sign * static_cast<double>(random() % 3);
        case Fill::SignsOnly:
            return sign;
        case Fill::Zeros:
            return sign * 0.0;
        case Fill::Denormals:
            return any * 1e-310;
        case Fill::Infinities:
            return rare ? sign * inf : any;
        case Fill::NaNs:
            return rare ? nan : any;
        case Fill::NaNsAndInfinities:
            return rare ? (random() % 2 == 0 ? nan : sign * inf) : any;
        case Fill::AllNaN:
            return nan;
    }
    return any;
}

class PivotSearchTest: public ::testing::TestWithParam<Fill>
{
};

}  // namespace

TEST_P(PivotSearchTest, findsTheElementEigenFinds)
{
    std::mt19937_64 random(1524);  // NOLINT: the same matrices on every run
    for (int round = 0; round < 2000; ++round) {
        const auto rows = static_cast<Eigen::Index>(1 + random() % 35);
        const auto cols = static_cast<Eigen::Index>(1 + random() % 12);
        Eigen::MatrixXd matrix(rows, cols);
        for (Eigen::Index i = 0; i < matrix.size(); ++i) {
            matrix.data()[i] = element(GetParam(), random);
        }
        // Every start inside the column, so that the corner is aligned and not
        const auto row = static_cast<Eigen::Index>(random() % rows);
        const auto col = static_cast<Eigen::Index>(random() % cols);
        ASSERT_EQ(solverSearch(matrix, 0, 0), eigenSearch(matrix, 0, 0)) << matrix;
        ASSERT_EQ(solverSearch(matrix, row, col), eigenSearch(matrix, row, col))
            << "from " << row << ", " << col << " in\n"
            << matrix;
    }
}

INSTANTIATE_TEST_SUITE_P(
    Fills,
    PivotSearchTest,
    ::testing::Values(
        Fill::Random,
        Fill::Ties,
        Fill::SignsOnly,
        Fill::Zeros,
        Fill::Denormals,
        Fill::Infinities,
        Fill::NaNs,
        Fill::NaNsAndInfinities,
        Fill::AllNaN
    )
);

// One element at every place of a corner whose rows cover the loop's eights and its rest
TEST(PivotSearchTest, findsASingleElementAtEveryPlace)
{
    for (Eigen::Index rows = 1; rows <= 19; ++rows) {
        for (Eigen::Index at = 0; at < rows * 3; ++at) {
            Eigen::MatrixXd matrix = Eigen::MatrixXd::Constant(rows, 3, -1.0);
            matrix.data()[at] = -2.0;
            const Pivot expected {std::bit_cast<std::uint64_t>(2.0), at % rows, at / rows};
            ASSERT_EQ(solverSearch(matrix, 0, 0), expected) << rows << " rows";
        }
    }
}

// A NaN at every place, after a new largest element and before a larger one: there Eigen's loop
// can lose the first of them, and the search must do the same
TEST(PivotSearchTest, treatsANaNAtEveryPlaceAsEigenDoes)
{
    constexpr double nan = std::numeric_limits<double>::quiet_NaN();
    for (Eigen::Index rows = 1; rows <= 19; ++rows) {
        for (Eigen::Index at = 0; at < rows * 3; ++at) {
            for (Eigen::Index later = at + 1; later <= rows * 3; ++later) {
                Eigen::MatrixXd matrix = Eigen::MatrixXd::Constant(rows, 3, -1.0);
                matrix.data()[at] = nan;
                if (at > 0) {
                    matrix.data()[at - 1] = -2.0;
                }
                if (later < rows * 3) {
                    matrix.data()[later] = -3.0;
                }
                ASSERT_EQ(solverSearch(matrix, 0, 0), eigenSearch(matrix, 0, 0)) << matrix;
            }
        }
    }
}

// A failure here is a slower solver, not a wrong one: see PivotSearch.h
TEST(PivotSearchTest, isWrittenForThisEigen)
{
#if defined(GCS_PIVOT_SEARCH_PLATFORM) && !defined(GCS_PIVOT_SEARCH)
    FAIL() << "the sketch solver fell back to Eigen's own pivot search: PivotSearch.h was written "
              "for another Eigen version than this build's";
#endif
}
