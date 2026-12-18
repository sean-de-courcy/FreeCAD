// SPDX-License-Identifier: LGPL-2.1-or-later
// FreeCAD-CH: named step times for profiling a slow feature (ops#1463)

#pragma once

#include <string>
#include <vector>

#include <Mod/Part/PartGlobal.h>

namespace Part::KernelBudget
{

/** A named step's wall time (ops#1463): what a slow feature's steps cost, for
 * Part.stepTimes(). Inclusive, and summed over calls on every thread; a step inside itself counts
 * each time. Two reads of the clock and a lock per timer: for steps, not inner loops. */
class PartExport StepTimer
{
public:
    explicit StepTimer(const char* name);
    ~StepTimer();
    /// Ends the step now (the destructor then adds nothing)
    void stop();
    StepTimer(const StepTimer&) = delete;
    StepTimer(StepTimer&&) = delete;
    StepTimer& operator=(const StepTimer&) = delete;
    StepTimer& operator=(StepTimer&&) = delete;

private:
    const char* name;
    long long began {0};
    bool running {true};
};

/// One named step's total: seconds and calls since the start or the last reset
struct StepTime
{
    std::string name;
    double seconds {0.0};
    long calls {0};
};
/// The steps' totals in name order; `reset` clears them after reading
PartExport std::vector<StepTime> stepTimes(bool reset);
/// Adds count calls and no time to a named step: a counter (the faces a check skipped)
PartExport void stepCount(const char* name, long count);

}  // namespace Part::KernelBudget
