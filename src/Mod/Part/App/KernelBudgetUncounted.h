// SPDX-License-Identifier: LGPL-2.1-or-later

#pragma once

#include <chrono>

#include <Mod/Part/PartGlobal.h>

namespace Part::KernelBudget
{

/** Work on the calling thread that the feature's time limit doesn't count: its CPU time and wall
 * time are given back to the outermost Scope's budget when it ends. For report-only measures
 * (the dress-up contract's run, notes/fillet-contract-design.md), never for a build's own steps.
 * Outside a Scope, or on a worker, it does nothing. */
class PartExport UncountedTime
{
public:
    UncountedTime();
    ~UncountedTime();
    UncountedTime(const UncountedTime&) = delete;
    UncountedTime(UncountedTime&&) = delete;
    UncountedTime& operator=(const UncountedTime&) = delete;
    UncountedTime& operator=(UncountedTime&&) = delete;

private:
    bool active {false};
    double cpu {0.0};
    std::chrono::steady_clock::time_point wall;
};

}  // namespace Part::KernelBudget
