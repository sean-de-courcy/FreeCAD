// SPDX-License-Identifier: LGPL-2.1-or-later

#pragma once

// Eigen's full-pivot search, the largest |x| of a matrix's remaining corner, without a branch in
// its inner loop (ops#1524). Eigen's own loop branches on every packet, and its speed changes by up
// to a quarter with the address the linker gives it.
//
// Every file that uses FullPivHouseholderQR or FullPivLU on a MatrixXd includes this header:
// otherwise two versions of the same function exist, against the one-definition rule, and the
// linker keeps either.
//
// It replaces a part of Eigen's internals, so it is used only with the Eigen version it was written
// for, on x86-64 built for SSE2 and not AVX. Everything else keeps Eigen's loop. For a new Eigen
// version, compare find_coeff_loop in Eigen/src/Core/FindCoeff.h with the one of 5.0.1, then raise
// the version here; PivotSearchTest fails until that is done.

#include <type_traits>
#include <utility>

#include <Eigen/Core>

#if defined(EIGEN_VECTORIZE_SSE2) && !defined(EIGEN_VECTORIZE_AVX) \
    && (defined(_M_X64) || defined(__x86_64__)) && !defined(_M_ARM64EC)
# define GCS_PIVOT_SEARCH_PLATFORM
# if EIGEN_WORLD_VERSION == 3 && EIGEN_MAJOR_VERSION == 5 && EIGEN_MINOR_VERSION == 0 \
     && EIGEN_PATCH_VERSION == 1
#  define GCS_PIVOT_SEARCH
# endif
#endif

#ifdef GCS_PIVOT_SEARCH

# include <emmintrin.h>

namespace GCS::PivotSearch
{

using Corner = Eigen::Block<Eigen::MatrixXd, Eigen::Dynamic, Eigen::Dynamic, false>;
using Scores
    = Eigen::CwiseUnaryOp<Eigen::internal::scalar_score_coeff_op<double>, const Corner>;
using Evaluator = Eigen::internal::find_coeff_evaluator<Scores>;
using Largest = Eigen::internal::max_coeff_functor<double, Eigen::PropagateFast, false>;

// The same comparison as another type, which selects Eigen's own loop
struct EigenLargest: Largest
{
};

}  // namespace GCS::PivotSearch

namespace Eigen::internal
{

// Finds what Eigen's loop finds: the first strictly largest element in column order. With a NaN in
// the matrix Eigen's answer depends on where the NaN sits, so such a matrix goes to Eigen's loop.
template<>
struct find_coeff_loop<GCS::PivotSearch::Evaluator, GCS::PivotSearch::Largest, false, true>
{
    static constexpr bool IsBranchless = true;

    static void run(
        const GCS::PivotSearch::Evaluator& eval,
        GCS::PivotSearch::Largest& /*func*/,
        double& result,
        Index& outer,
        Index& inner
    )
    {
        const double firstResult = result;
        const Index firstOuter = outer;
        const Index firstInner = inner;
        const Index cols = eval.outerSize();
        const Index rows = eval.innerSize();

        const __m128d start = _mm_set1_pd(result);
        __m128d nans = _mm_cmpunord_pd(start, start);

        for (Index col = 0; col < cols; ++col) {
            const auto pair = [&eval, col](Index row) {
                return eval.template packetByOuterInner<Unaligned, Packet2d>(col, row);
            };

            __m128d max0 = _mm_set1_pd(result);
            __m128d max1 = max0;
            __m128d max2 = max0;
            __m128d max3 = max0;
            Index row = 0;
            for (; row + 8 <= rows; row += 8) {
                const __m128d x0 = pair(row);
                const __m128d x1 = pair(row + 2);
                const __m128d x2 = pair(row + 4);
                const __m128d x3 = pair(row + 6);
                max0 = _mm_max_pd(x0, max0);
                max1 = _mm_max_pd(x1, max1);
                max2 = _mm_max_pd(x2, max2);
                max3 = _mm_max_pd(x3, max3);
                nans = _mm_or_pd(nans, _mm_or_pd(_mm_cmpunord_pd(x0, x1), _mm_cmpunord_pd(x2, x3)));
            }
            max0 = _mm_max_pd(_mm_max_pd(max0, max1), _mm_max_pd(max2, max3));
            double largest = _mm_cvtsd_f64(_mm_max_sd(max0, _mm_unpackhi_pd(max0, max0)));
            for (; row < rows; ++row) {
                const double x = eval.coeffByOuterInner(col, row);
                largest = largest < x ? x : largest;
                nans = _mm_or_pd(nans, _mm_cmpunord_sd(_mm_set_sd(x), _mm_set_sd(x)));
            }

            if (result < largest) {
                result = largest;
                outer = col;
                inner = 0;
                while (eval.coeffByOuterInner(col, inner) != largest) {
                    ++inner;
                }
            }
        }

        if (_mm_movemask_pd(nans) != 0) {
            result = firstResult;
            outer = firstOuter;
            inner = firstInner;
            using GCS::PivotSearch::EigenLargest;
            using EigenLoop
                = find_coeff_loop<GCS::PivotSearch::Evaluator, EigenLargest, false, true>;
            EigenLargest func;
            EigenLoop::run(eval, func, result, outer, inner);
        }
    }
};

}  // namespace Eigen::internal

namespace GCS::PivotSearch
{

// The loop above is the one that the corner's maxCoeff() uses
static_assert(
    Eigen::internal::find_coeff_impl<Scores, Largest>::Loop::IsBranchless,
    "Eigen no longer searches its pivots through this loop"
);
using SearchedByEigen = decltype(std::declval<Eigen::MatrixXd&>()
                                     .bottomRightCorner(1, 1)
                                     .unaryExpr(Eigen::internal::scalar_score_coeff_op<double>()));
static_assert(
    std::is_same_v<Scores, std::remove_cv_t<SearchedByEigen>>,
    "Eigen's pivot search looks at another expression"
);

}  // namespace GCS::PivotSearch

#endif  // GCS_PIVOT_SEARCH
