// SPDX-License-Identifier: LGPL-2.1-or-later

#pragma once

#include <chrono>
#include <string>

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

/** Work on the calling thread with a time budget of its own inside a feature's Scope (the fillet
 * witness, ops#1385 S4, case G10): within it, run() and pastDeadline() count from its start against
 * the outermost Scope's limit afresh. When it ends, the outer Scope's clock and deadline (moved on by
 * the time the work took, as UncountedTime does), its workers' time and why it was stopped are put
 * back as they were: a stop inside it never stops the feature. The memory ceiling still counts, at
 * the feature's end (Scope::fired()). Outside a Scope, or on a worker, it does nothing. */
class PartExport OwnBudget
{
public:
    OwnBudget();
    ~OwnBudget();
    OwnBudget(const OwnBudget&) = delete;
    OwnBudget(OwnBudget&&) = delete;
    OwnBudget& operator=(const OwnBudget&) = delete;
    OwnBudget& operator=(OwnBudget&&) = delete;

private:
    bool active {false};
    double cpuStart {0.0};
    double workerCpu {0.0};
    std::chrono::steady_clock::time_point deadline;
    std::string fired;
    bool stopIsOptional {false};
    bool stopped {false};
    double cpu {0.0};
    std::chrono::steady_clock::time_point wall;
};

}  // namespace Part::KernelBudget
