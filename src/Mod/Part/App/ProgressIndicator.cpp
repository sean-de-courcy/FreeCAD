// SPDX-License-Identifier: LGPL-2.1-or-later

/***************************************************************************
 *   Copyright (c) 2009 Werner Mayer <wmayer[at]users.sourceforge.net>     *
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

// FreeCAD-CH (ops#1221): on macOS and Linux OCCT is built with OCC_CONVERT_SIGNALS (its
// adm/cmake/occt_defs_flags.cmake), where a signal reaches OCCT's handlers by
// Standard_ErrorHandler::Abort's jump; its template has that jump only where this is defined.
// Nothing here uses OCC_CATCH_SIGNALS, Standard_ErrorHandler::Callback or Standard_Mutex (which
// derives from it, its members inline or OCCT's by this macro), and no other file of Part
// instantiates Abort<Standard_ProgramError> (SignalException.cpp's, without the macro, are OSD's)
#if !defined(_WIN32) && !defined(OCC_CONVERT_SIGNALS)
# define OCC_CONVERT_SIGNALS
#endif

#include "PreCompiled.h"

#include <algorithm>
#include <array>
#include <atomic>
#include <cerrno>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <unordered_map>
#include <unordered_set>
#include <utility>
#include <thread>
#include <atomic>
#include <chrono>
#include <condition_variable>
#include <exception>
#include <map>
#include <memory>
#include <mutex>
#include <sstream>
#include <string>
#include <vector>

#include <QThread>

#ifdef _WIN32
# ifndef NOMINMAX
#  define NOMINMAX
# endif
# ifndef WIN32_LEAN_AND_MEAN
#  define WIN32_LEAN_AND_MEAN
# endif
# include <windows.h>
# include <dbghelp.h>
# include <eh.h>
# include <psapi.h>
# pragma comment(lib, "dbghelp.lib")
# pragma comment(lib, "psapi.lib")
#elif defined(__APPLE__)
# include <mach/mach.h>
# include <mach/thread_info.h>
# include <pthread.h>
# include <time.h>
#else
# include <pthread.h>
# include <time.h>
#endif
#if !defined(_WIN32) && !defined(__APPLE__)
# include <unistd.h>
#endif
#ifndef _WIN32
# include <cxxabi.h>
# include <dlfcn.h>
# include <execinfo.h>
# include <setjmp.h>
# include <signal.h>
# include <sys/mman.h>
#endif

#include <initializer_list>

#include <BRepAdaptor_Surface.hxx>
#include <BRepCheck_Analyzer.hxx>
#include <BRepCheck_Edge.hxx>
#include <BRepCheck_Face.hxx>
#include <BRepCheck_Result.hxx>
#include <BRepCheck_Shell.hxx>
#include <BRepCheck_Solid.hxx>
#include <BRepCheck_Vertex.hxx>
#include <BRepCheck_Wire.hxx>
#include <BRepLib_MakePolygon.hxx>
#include <BRepTools.hxx>
#include <BRepTopAdaptor_FClass2d.hxx>
#include <BRep_Builder.hxx>
#include <BRep_CurveRepresentation.hxx>
#include <BRep_GCurve.hxx>
#include <BRep_PointRepresentation.hxx>
#include <BRep_TEdge.hxx>
#include <BRep_TFace.hxx>
#include <BRep_TVertex.hxx>
#include <BRep_Tool.hxx>
#include <BinTools.hxx>
#include <Bnd_Box2d.hxx>
#include <Geom2d_Curve.hxx>
#include <Geom2d_BSplineCurve.hxx>
#include <Geom2d_Circle.hxx>
#include <Geom2d_Ellipse.hxx>
#include <Geom2d_Line.hxx>
#include <Geom2d_TrimmedCurve.hxx>
#include <Geom_BSplineCurve.hxx>
#include <Geom_Circle.hxx>
#include <Geom_Curve.hxx>
#include <Geom_Ellipse.hxx>
#include <Geom_Line.hxx>
#include <Geom_TrimmedCurve.hxx>
#include <Geom_Plane.hxx>
#include <Geom_Surface.hxx>
#include <Standard_ErrorHandler.hxx>
#include <Standard_ProgramError.hxx>
#include <Precision.hxx>
#include <TopExp.hxx>
#include <TopExp_Explorer.hxx>
#include <TopTools_IndexedDataMapOfShapeListOfShape.hxx>
#include <TopTools_IndexedMapOfShape.hxx>
#include <TopTools_MapOfOrientedShape.hxx>
#include <TopoDS.hxx>
#include <TopoDS_Face.hxx>
#include <TopoDS_Iterator.hxx>
#include <TopoDS_Wire.hxx>
#include <TopoDS_Edge.hxx>
#include <TopoDS_Shell.hxx>
#include <Message_ProgressRange.hxx>
#include <Message_ProgressScope.hxx>
#include <TopoDS_Shape.hxx>
#include <TopLoc_Location.hxx>
#include <gp_Trsf.hxx>

#include <App/Application.h>
#include <Base/Console.h>
#include <Base/Exception.h>
#include <Base/Parameter.h>

#include "KernelBudget.h"
#include "KernelBudgetUncounted.h"
#include "StepTimes.h"
#include "ValidFaces.h"
#include "PlaneCurves.h"
#include "ProgressIndicator.h"


using namespace Part;
/*!
  \code
  #include <XSControl_WorkSession.hxx>
  #include <Transfer_TransientProcess.hxx>

  STEPControl_Reader aReader;
  Handle(Message_ProgressIndicator) pi = new ProgressIndicator();

  aReader.ReadFile("myfile.stp");
  aReader.TransferRoots(pi->Start());

  \endcode
 */

ProgressIndicator::ProgressIndicator()
{
    progress = std::make_unique<Base::SequencerLauncher>("Processing...", 100);
}

ProgressIndicator::~ProgressIndicator()
{
    progress->stop();
}

void ProgressIndicator::Show(const Message_ProgressScope& theScope, const Standard_Boolean isForce)
{
    (void)isForce;
    const char* name = theScope.Name();
    progress->setText(name ? name : "Processing...");
    std::size_t current = static_cast<std::size_t>(100. * theScope.Value() / theScope.MaxValue());
    if (current != currentStep) {
        currentStep = current;
        progress->setProgress(currentStep);
    }
}

Standard_Boolean ProgressIndicator::UserBreak()
{
    return progress->wasCanceled();
}

void ProgressIndicator::Reset()
{}

// ---------------------------------------------------------------------------------------------
// FreeCAD-CH kernel safety S1: a time limit and Esc for a feature's long geometry calls
// (KernelBudget.h)

namespace Part::KernelBudget
{
namespace
{
using Clock = std::chrono::steady_clock;

#ifdef _WIN32
double fileTimeSeconds(const FILETIME& time)
{
    ULARGE_INTEGER value;
    value.LowPart = time.dwLowDateTime;
    value.HighPart = time.dwHighDateTime;
    return static_cast<double>(value.QuadPart) * 1e-7;  // 100 ns units
}

double threadTimes(HANDLE thread)
{
    FILETIME created, ended, kernel, user;
    if (!GetThreadTimes(thread, &created, &ended, &kernel, &user)) {
        return 0.0;
    }
    return fileTimeSeconds(kernel) + fileTimeSeconds(user);
}
#endif

/// The calling thread's own CPU time (user and kernel), in seconds; 0 where it can't be read
double ownCpuSeconds()
{
#ifdef _WIN32
    return threadTimes(GetCurrentThread());
#else
    timespec time {};
    if (clock_gettime(CLOCK_THREAD_CPUTIME_ID, &time) != 0) {
        return 0.0;
    }
    return static_cast<double>(time.tv_sec) + static_cast<double>(time.tv_nsec) * 1e-9;
#endif
}

/// The memory the process holds for itself (Windows: private bytes; macOS: its footprint; Linux:
/// resident), in bytes; 0 where it can't be read
double processMemory()
{
#ifdef _WIN32
    PROCESS_MEMORY_COUNTERS_EX counters {};
    counters.cb = sizeof(counters);
    if (!GetProcessMemoryInfo(
            GetCurrentProcess(),
            reinterpret_cast<PROCESS_MEMORY_COUNTERS*>(&counters),
            sizeof(counters)
        )) {
        return 0.0;
    }
    return static_cast<double>(counters.PrivateUsage);
#elif defined(__APPLE__)
    task_vm_info_data_t info {};
    mach_msg_type_number_t count = TASK_VM_INFO_COUNT;
    if (task_info(mach_task_self(), TASK_VM_INFO, reinterpret_cast<task_info_t>(&info), &count)
        != KERN_SUCCESS) {
        return 0.0;
    }
    return static_cast<double>(info.phys_footprint);
#else
    double pages = 0.0;
    double resident = 0.0;
    if (std::FILE* file = std::fopen("/proc/self/statm", "r")) {
        if (std::fscanf(file, "%lf %lf", &pages, &resident) != 2) {
            resident = 0.0;
        }
        std::fclose(file);
    }
    return resident * static_cast<double>(sysconf(_SC_PAGESIZE));
#endif
}

/// Another thread's CPU time, read while it runs: the worker opens it on itself (open()), the
/// caller reads it (seconds())
class ThreadCpuClock
{
public:
    ThreadCpuClock() = default;
    ThreadCpuClock(const ThreadCpuClock&) = delete;
    ThreadCpuClock& operator=(const ThreadCpuClock&) = delete;
    ThreadCpuClock(ThreadCpuClock&&) = delete;
    ThreadCpuClock& operator=(ThreadCpuClock&&) = delete;
    ~ThreadCpuClock()
    {
#ifdef _WIN32
        if (handle) {
            CloseHandle(handle);
        }
#endif
    }
    /// On the thread to read later
    void open()
    {
#ifdef _WIN32
        HANDLE own = nullptr;
        if (DuplicateHandle(
                GetCurrentProcess(),
                GetCurrentThread(),
                GetCurrentProcess(),
                &own,
                THREAD_QUERY_LIMITED_INFORMATION,
                FALSE,
                0
            )) {
            handle = own;
            ready.store(true, std::memory_order_release);
        }
#elif defined(__APPLE__)
        port = pthread_mach_thread_np(pthread_self());
        ready.store(port != MACH_PORT_NULL, std::memory_order_release);
#else
        ready.store(pthread_getcpuclockid(pthread_self(), &clock) == 0, std::memory_order_release);
#endif
    }
    /// From another thread, while the thread runs; 0 before open()
    double seconds() const
    {
        if (!ready.load(std::memory_order_acquire)) {
            return 0.0;
        }
#ifdef _WIN32
        return threadTimes(handle);
#elif defined(__APPLE__)
        thread_basic_info_data_t info {};
        mach_msg_type_number_t count = THREAD_BASIC_INFO_COUNT;
        if (thread_info(port, THREAD_BASIC_INFO, reinterpret_cast<thread_info_t>(&info), &count)
            != KERN_SUCCESS) {
            return 0.0;
        }
        return static_cast<double>(info.user_time.seconds + info.system_time.seconds)
            + static_cast<double>(info.user_time.microseconds + info.system_time.microseconds)
            * 1e-6;
#else
        timespec time {};
        if (clock_gettime(clock, &time) != 0) {
            return 0.0;
        }
        return static_cast<double>(time.tv_sec) + static_cast<double>(time.tv_nsec) * 1e-9;
#endif
    }

private:
    std::atomic<bool> ready {false};
#ifdef _WIN32
    HANDLE handle {nullptr};
#elif defined(__APPLE__)
    mach_port_t port {MACH_PORT_NULL};
#else
    clockid_t clock {};
#endif
};

/// A thread the sampler can read the stack of
struct SampleTarget
{
#ifdef _WIN32
    HANDLE handle {nullptr};
    ULONG_PTR stackLow {0};
    ULONG_PTR stackHigh {0};
#else
    pthread_t thread {};
#endif
    /// On the thread itself. Windows: the caller closes the handle
    void open()
    {
#ifdef _WIN32
        handle = nullptr;
        DuplicateHandle(
            GetCurrentProcess(),
            GetCurrentThread(),
            GetCurrentProcess(),
            &handle,
            THREAD_SUSPEND_RESUME | THREAD_GET_CONTEXT | THREAD_QUERY_INFORMATION,
            FALSE,
            0
        );
        GetCurrentThreadStackLimits(&stackLow, &stackHigh);
#else
        thread = pthread_self();
#endif
    }
    bool valid() const
    {
#ifdef _WIN32
        return handle != nullptr;
#else
        return true;
#endif
    }
};

/// What the caller and the worker share; the worker frees the work's captures on its thread
struct Call
{
    Call() = default;
    Call(const Call&) = delete;
    Call(Call&&) = delete;
    Call& operator=(const Call&) = delete;
    Call& operator=(Call&&) = delete;
    ~Call()
    {
#ifdef _WIN32
        if (sample.handle) {
            CloseHandle(sample.handle);
        }
#endif
    }
    // The worker's thread, for the sampler while the caller waits for it
    SampleTarget sample;
    std::atomic<bool> sampleReady {false};
    std::mutex mutex;
    std::condition_variable finished;
    bool done {false};
    std::exception_ptr error;
    std::atomic<bool> cancel {false};
    std::function<void(const Message_ProgressRange&)> work;
    // The worker's own CPU time: read through its clock while it runs, its total once it ends
    ThreadCpuClock clock;
    std::atomic<bool> ended {false};
    double cpuAtEnd {0.0};
    // The work ended in a hardware fault (ops#958): its error is the fault's
    bool faulted {false};
    // Work under an optional limit of its own (runOptional(), ops#1564 N2): its Booleans run
    // serially, so that whether it ends within that limit doesn't depend on the cores
    bool ownLimit {false};

    double cpuSeconds() const
    {
        if (ended.load(std::memory_order_acquire)) {
            return cpuAtEnd;
        }
        return clock.seconds();
    }
};

/// The worker's progress: no display (no GUI off the main thread), a cancel the caller sets
class CancelIndicator: public Message_ProgressIndicator
{
public:
    explicit CancelIndicator(std::shared_ptr<Call> call)
        : call(std::move(call))
    {}
    void Show(const Message_ProgressScope& /*theScope*/, const Standard_Boolean /*isForce*/) override
    {}
    Standard_Boolean UserBreak() override
    {
        return call->cancel.load() ? Standard_True : Standard_False;
    }

private:
    std::shared_ptr<Call> call;
};

/// Abandoned workers. Never destroyed: a worker may outlive every static at exit
struct Registry
{
    std::mutex mutex;
    std::vector<QThread*> abandoned;
    int total {0};
};

Registry& registry()
{
    static auto* instance = new Registry;
    return *instance;
}

/// Deletes the abandoned workers that have ended
void sweep()
{
    Registry& reg = registry();
    std::lock_guard<std::mutex> lock(reg.mutex);
    auto& list = reg.abandoned;
    for (auto it = list.begin(); it != list.end();) {
        if ((*it)->isFinished()) {
            (*it)->wait();
            delete *it;
            it = list.erase(it);
        }
        else {
            ++it;
        }
    }
}

thread_local int scopeDepth = 0;
thread_local double scopeLimit = 0.0;
// The limit is CPU time (ruling c758, ops#743): the calling thread's own since the outermost Scope
// began, and its workers' own. Other programs' load doesn't count. Neither does work in OCCT's
// thread pool, which a worker waits for: the wall clock's backstop stops a hang there
thread_local double scopeCpuStart = 0.0;
thread_local double scopeWorkerCpu = 0.0;
thread_local Clock::time_point scopeDeadline;
// The memory ceiling (ops#640, breakthrough 3): the process's memory when the outermost Scope
// began, and how much it may grow (bytes; 0: no ceiling)
thread_local double scopeMemoryStart = 0.0;
thread_local double scopeMemoryLimit = 0.0;
thread_local bool onWorker = false;
// On a worker: its work runs under an optional limit of its own (Call::ownLimit)
thread_local bool workerOwnLimit = false;
// Why the outermost Scope's limit or Esc stopped a call, where one did (the first)
thread_local std::string scopeFired;
// runOptional(): a stop by the limit is the caller's to report, and was it one
thread_local bool limitStopIsOptional = false;
thread_local bool limitStopped = false;
// runOptional()'s own limit, in CPU seconds of its worker (0: none but the feature's)
thread_local double optionalSeconds = 0.0;

// Large: OCCT recurses deeply, and a secondary thread gets 512 KB on macOS by default
constexpr unsigned workerStackSize = 64U * 1024U * 1024U;

std::string seconds(double value)
{
    std::ostringstream text;
    text.precision(value < 10 ? 2 : 3);
    text << value;
    return text.str();
}

// buildCatchingNullReads() (ops#1221): its guards on this thread, and the null reads it took
thread_local volatile int nullReadDepth = 0;
thread_local volatile int nullReadsSeen = 0;
// Below it an address is the null page's (Windows reserves the first 64 KB; Linux and macOS map
// nothing there by default)
constexpr std::uintptr_t nullPageEnd = 0x10000;
constexpr const char* nullReadText
    = "OCCT read a null pointer (address below 64 KB) while it built; taken as its failure";
// faultNextGuardedBuildForTest()
std::atomic<int> faultNextGuardedBuild {0};

#ifdef _WIN32
/// The structured exceptions a worker turns into the feature's error (FreeCAD-CH, ops#958): faults
/// of the kernel's code. Others (a C++ exception, a breakpoint, a stack overflow) are left as they
/// are
int workerFault(unsigned long code)
{
    switch (code) {
        case EXCEPTION_ACCESS_VIOLATION:
        case EXCEPTION_IN_PAGE_ERROR:
        case EXCEPTION_ARRAY_BOUNDS_EXCEEDED:
        case EXCEPTION_DATATYPE_MISALIGNMENT:
        case EXCEPTION_ILLEGAL_INSTRUCTION:
        case EXCEPTION_PRIV_INSTRUCTION:
        case EXCEPTION_INT_DIVIDE_BY_ZERO:
            return EXCEPTION_EXECUTE_HANDLER;
        default:
            return EXCEPTION_CONTINUE_SEARCH;
    }
}

/// The work alone under a structured exception handler: the fault's code, or 0. It is the innermost
/// handler around the work, so its filter sees a fault before any catch (...) outside it: Windows
/// Release builds compile with /EHa (FREECAD_RELEASE_SEH), where catch (...) also takes structured
/// exceptions (CI run 45014205931). No object to unwind may live in this function (C2712). __try is
/// MSVC's (and clang-cl's) extension, Windows only
# if defined(__clang__)
#  pragma clang diagnostic push
#  pragma clang diagnostic ignored "-Wlanguage-extension-token"
# endif
unsigned long invokeGuarded(const Call& call, const Message_ProgressRange& range)
{
    __try {
        call.work(range);
        return 0;
    }
    __except (workerFault(GetExceptionCode())) {
        return GetExceptionCode();
    }
}
# if defined(__clang__)
#  pragma clang diagnostic pop
# endif

/// The work, its C++ errors kept for the caller: the fault's code, or 0
unsigned long runGuarded(const std::shared_ptr<Call>* call)
{
    unsigned long fault = 0;
    try {
        Handle(CancelIndicator) indicator = new CancelIndicator(*call);
        fault = invokeGuarded(**call, indicator->Start());
    }
    catch (...) {
        (*call)->error = std::current_exception();
    }
    return fault;
}

std::string faultText(unsigned long code)
{
    std::ostringstream text;
    text << "structured exception 0x" << std::hex << code;
    return text.str();
}

/// An access violation at an address of the null page (buildCatchingNullReads())
bool isNullRead(const EXCEPTION_RECORD* record)
{
    // ExceptionInformation[0]: 0 a read (1 a write, 8 an execution), [1] the address
    return record != nullptr && record->ExceptionCode == EXCEPTION_ACCESS_VIOLATION
        && record->NumberParameters >= 2 && record->ExceptionInformation[0] == 0
        && record->ExceptionInformation[1] < nullPageEnd;
}

// The translator that was set on this thread where the outermost guard set its own (the main
// thread's, Base/SystemHandler.cpp, turns every fault into Base::AccessViolation)
thread_local _se_translator_function outerTranslator = nullptr;

/// buildCatchingNullReads()'s translator: a null read is OCCT's error, thrown where it was read, so
/// that OCCT's own catch (compiled /EHa, whose frames call the translator) takes it as any of its
/// errors; anything else goes to the outer translator, or stays a structured exception
void nullReadTranslator(unsigned int code, EXCEPTION_POINTERS* pointers)
{
    if (pointers != nullptr && isNullRead(pointers->ExceptionRecord)) {
        nullReadsSeen = nullReadsSeen + 1;
        throw Standard_ProgramError(nullReadText);
    }
    if (outerTranslator != nullptr) {
        outerTranslator(code, pointers);
    }
}

int nullReadFilter(const EXCEPTION_POINTERS* pointers)
{
    if (pointers != nullptr && isNullRead(pointers->ExceptionRecord)) {
        nullReadsSeen = nullReadsSeen + 1;
        return EXCEPTION_EXECUTE_HANDLER;
    }
    return EXCEPTION_CONTINUE_SEARCH;
}

/// The build under a handler of null reads alone: true where one reached it (no frame with a
/// translating catch inside took it; frames compiled /EHsc don't translate). Inside the worker's
/// guard, so it sees the read first. No object to unwind may live here (C2712)
# if defined(__clang__)
#  pragma clang diagnostic push
#  pragma clang diagnostic ignored "-Wlanguage-extension-token"
# endif
bool runNullReadGuarded(const std::function<void()>& body)
{
    __try {
        body();
        return false;
    }
    __except (nullReadFilter(GetExceptionInformation())) {
        return true;
    }
}
# if defined(__clang__)
#  pragma clang diagnostic pop
# endif
#else
// FreeCAD-CH (ops#958): on macOS and Linux a fault's signal action is the process's (the crash
// reporter's, Base/CrashReporter/Writer.cpp, or Linux's SystemHandler), and ends the process from any
// thread. The worker's guard: a handler, installed before each worker starts where another replaced
// it, that jumps back into runGuarded() on a guarded worker and hands every other fault to the
// action that was there before
constexpr std::array<int, 4> faultSignals {SIGSEGV, SIGBUS, SIGILL, SIGFPE};
std::array<struct sigaction, faultSignals.size()> previousActions {};
std::mutex armMutex;
// Set only while a worker's work runs
thread_local sigjmp_buf* faultJump = nullptr;
thread_local volatile sig_atomic_t faultSignal = 0;
// ops#1564: parallel Boolean steps at work (PoolStep), and the faults taken on other threads
// (OCCT's pool threads) while one was. The thread that loads the module (the main one) is never
// taken for a pool's
std::atomic<int> poolSteps {0};
std::atomic<unsigned> poolFaults {0};
std::atomic<int> poolFaultSignal {0};
const pthread_t loadingThread = pthread_self();
constexpr const char* poolFaultText
    = "a fault on one of OCCT's pool threads while it built; the feature fails";
// On this thread: PoolSteps held, and the fault taken inside or for one (0: none), which fails the
// guarded worker (runGuarded())
thread_local int poolStepDepth = 0;
thread_local volatile sig_atomic_t stepFaultSignal = 0;
constexpr const char* stepFaultText
    = "a fault while a parallel Boolean built; the feature fails";

/// The work, its C++ errors kept for the caller
void runWork(const std::shared_ptr<Call>* call)
{
    try {
        Handle(CancelIndicator) indicator = new CancelIndicator(*call);
        (*call)->work(indicator->Start());
    }
    catch (...) {
        (*call)->error = std::current_exception();
    }
}

void faultHandler(int sig, siginfo_t* info, void* context)
{
    // ops#1221: a null read inside buildCatchingNullReads() is OCCT's error, raised OCCT's way (as
    // OSD_signal.cxx's SegvHandler does): a jump to the innermost handler of OCCT's on this thread,
    // one inside the build or the guard's own, which throws it
    // (A fault the kernel raises without an address, a non-canonical pointer on x86-64, has
    // si_addr 0 and si_code SI_KERNEL: not a null read)
    if (nullReadDepth > 0 && info != nullptr
        && reinterpret_cast<std::uintptr_t>(info->si_addr) < nullPageEnd
        && ((sig == SIGSEGV && (info->si_code == SEGV_MAPERR || info->si_code == SEGV_ACCERR))
            || (sig == SIGBUS && info->si_code == BUS_ADRERR))
        && Standard_ErrorHandler::IsInTryBlock()) {
        nullReadsSeen = nullReadsSeen + 1;
        sigset_t unblock;
        sigemptyset(&unblock);
        sigaddset(&unblock, sig);
        pthread_sigmask(SIG_UNBLOCK, &unblock, nullptr);
        Standard_ErrorHandler::Abort(Standard_ProgramError(nullReadText));
    }
    // ops#1564 (skeptic r2 point 1): a fault on a worker inside a parallel Boolean, where it takes a
    // pool job of its own (OSD_ThreadPool's launcher runs jobs on its own thread), is OCCT's error
    // there, as below for a pool thread: performJob()'s handler takes it, and the launcher waits for
    // the pool's jobs, whose ranges and functors live on this stack, and releases the pool's
    // threads. A jump to runGuarded() would skip that. The worker fails as on a fault
    if (poolStepDepth > 0 && faultJump != nullptr && Standard_ErrorHandler::IsInTryBlock()) {
        stepFaultSignal = sig;
        sigset_t unblock;
        sigemptyset(&unblock);
        sigaddset(&unblock, sig);
        pthread_sigmask(SIG_UNBLOCK, &unblock, nullptr);
        Standard_ErrorHandler::Abort(Standard_ProgramError(stepFaultText));
    }
    if (sigjmp_buf* jump = faultJump) {
        faultJump = nullptr;
        faultSignal = sig;
        siglongjmp(*jump, 1);
    }
    // ops#1564: a fault on one of OCCT's pool threads (a parallel Boolean of a guarded worker) is
    // OCCT's error on that thread, raised as OSD_signal.cxx's handler does: a jump to the innermost
    // handler of OCCT's there, which OSD_ThreadPool::performJob() installs around each job and
    // hands to the launching worker. Each PoolStep held meanwhile takes it as its own (skeptic r2
    // point 2: not any guarded worker's; with two steps at once, both fail)
    if (poolSteps.load() > 0 && !pthread_equal(pthread_self(), loadingThread)
        && Standard_ErrorHandler::IsInTryBlock()) {
        poolFaultSignal.store(sig);
        poolFaults.fetch_add(1);
        sigset_t unblock;
        sigemptyset(&unblock);
        sigaddset(&unblock, sig);
        pthread_sigmask(SIG_UNBLOCK, &unblock, nullptr);
        Standard_ErrorHandler::Abort(Standard_ProgramError(poolFaultText));
    }
    for (size_t i = 0; i < faultSignals.size(); ++i) {
        if (faultSignals[i] != sig) {
            continue;
        }
        const struct sigaction& previous = previousActions[i];
        if ((previous.sa_flags & SA_SIGINFO) != 0) {
            previous.sa_sigaction(sig, info, context);
        }
        else if (previous.sa_handler == SIG_DFL) {
            signal(sig, SIG_DFL);
            raise(sig);
        }
        else if (previous.sa_handler != SIG_IGN) {
            previous.sa_handler(sig);
        }
        return;
    }
}

/// On the calling thread, before a worker starts
void armFaultHandlers()
{
    std::lock_guard<std::mutex> lock(armMutex);
    for (size_t i = 0; i < faultSignals.size(); ++i) {
        struct sigaction current {};
        if (sigaction(faultSignals[i], nullptr, &current) != 0) {
            continue;
        }
        if ((current.sa_flags & SA_SIGINFO) != 0 && current.sa_sigaction == faultHandler) {
            continue;
        }
        previousActions[i] = current;
        struct sigaction guard {};
        guard.sa_sigaction = faultHandler;
        guard.sa_flags = SA_SIGINFO | SA_ONSTACK;
        sigemptyset(&guard.sa_mask);
        sigaction(faultSignals[i], &guard, nullptr);
    }
}

/// runWork() where a fault jumps back here: the fault's signal, or 0. The jump restores the mask.
/// No object to unwind lives here
/// A fault inside or for one of the work's parallel Booleans (PoolStep, ops#1564) counts as the
/// work's own
unsigned long runGuarded(const std::shared_ptr<Call>* call)
{
    sigjmp_buf jump;
    stepFaultSignal = 0;
    if (sigsetjmp(jump, 1) != 0) {
        // A jump from inside a PoolStep (a fault outside OCCT's handlers, so outside any pool job
        // of this thread's) skipped its destructor
        poolSteps.fetch_sub(poolStepDepth);
        poolStepDepth = 0;
        return static_cast<unsigned long>(faultSignal);
    }
    faultSignal = 0;
    faultJump = &jump;
    runWork(call);
    faultJump = nullptr;
    // Each PoolStep ended with its scope; none is left counted for the next work on the thread
    if (poolStepDepth != 0) {
        poolSteps.fetch_sub(poolStepDepth);
        poolStepDepth = 0;
    }
    return static_cast<unsigned long>(stepFaultSignal);
}

std::string faultText(unsigned long sig)
{
    return "signal " + std::to_string(sig);
}

/// The build under a handler of OCCT's own (what OCC_CATCH_SIGNALS declares): true where a null read
/// jumped back here (faultHandler(): no handler of OCCT's inside the build was active), the build's
/// frames skipped. Being the innermost handler at the start, every jump lands here or inside
# if !defined(OCC_CONVERT_SIGNALS)
#  error "Standard_ErrorHandler::Abort would throw from the signal handler without OCC_CONVERT_SIGNALS"
# endif
bool runNullReadGuarded(const std::function<void()>& body)
{
    Standard_ErrorHandler handler;
    if (setjmp(handler.Label()) != 0) {
        return true;
    }
    body();
    return false;
}

/// The worker's own stack for the handler, so that a fault near the stack's end reaches it
class AlternateStack
{
public:
    AlternateStack()
        : memory(stackBytes)
    {
        stack_t stack {};
        stack.ss_sp = memory.data();
        stack.ss_size = memory.size();
        installed = sigaltstack(&stack, nullptr) == 0;
    }
    ~AlternateStack()
    {
        if (installed) {
            stack_t stack {};
            stack.ss_flags = SS_DISABLE;
            sigaltstack(&stack, nullptr);
        }
    }
    AlternateStack(const AlternateStack&) = delete;
    AlternateStack(AlternateStack&&) = delete;
    AlternateStack& operator=(const AlternateStack&) = delete;
    AlternateStack& operator=(AlternateStack&&) = delete;

private:
    static constexpr size_t stackBytes = 256U * 1024U;
    std::vector<char> memory;
    bool installed {false};
};
#endif

void runWorker(const std::shared_ptr<Call>& call)
{
    onWorker = true;
    workerOwnLimit = call->ownLimit;
    call->clock.open();
    call->sample.open();
    call->sampleReady.store(call->sample.valid(), std::memory_order_release);
    // FreeCAD-CH (ops#958): the C runtime's SIGSEGV action, which turns an access violation into
    // Base::AccessViolation on the main thread (SystemHandler.cpp), is per thread and unset here;
    // under /EHsc (RelWithDebInfo, Debug) catch (...) doesn't see the fault, and under /EHa (Release)
    // it takes it before any guard outside the work, so the guard is the work's innermost handler
    // (invokeGuarded(); a catch (...) inside the work, compiled /EHa, still takes it first); on
    // macOS and Linux the process's action ends the process from any thread: a fault in OCCT ended
    // the process. Now it fails the call, which
    // raises it on the calling thread, and fails the feature even where a caller catches it (review
    // pr958-r1 T1). On macOS and Linux the work's frames are not unwound (their destructors don't
    // run: a leak); on Windows __except unwinds those stopped at a call site. Either way the state
    // they leave is not to be trusted; OCC_CATCH_SIGNALS leaves no handler behind on Windows
    unsigned long fault = 0;
    {
#ifndef _WIN32
        AlternateStack alternate;
#endif
        fault = runGuarded(&call);
    }
    if (fault != 0) {
        call->faulted = true;
        call->error = std::make_exception_ptr(Base::AccessViolation(
            "Illegal storage access in the geometry kernel (" + faultText(fault)
            + "): the feature's shape was not built"
        ));
        // The captures may be half built: kept, never destroyed (a second fault there would be
        // outside the guard)
        // NOLINTNEXTLINE(cppcoreguidelines-owning-memory)
        static_cast<void>(new std::function<void(const Message_ProgressRange&)>(std::move(call->work)));
    }
    // The work's captures (makers, shapes) are freed here, on this thread
    call->work = nullptr;
    call->cpuAtEnd = ownCpuSeconds();
    call->ended.store(true, std::memory_order_release);
    {
        std::lock_guard<std::mutex> lock(call->mutex);
        call->done = true;
    }
    call->finished.notify_all();
}

bool waitFor(const std::shared_ptr<Call>& call, std::chrono::milliseconds time)
{
    std::unique_lock<std::mutex> lock(call->mutex);
    return call->finished.wait_for(lock, time, [&call]() { return call->done; });
}

/// The CPU time the outermost Scope on this thread has spent: this thread's since it began, and
/// its ended workers'
double scopeSpent()
{
    return std::max(0.0, ownCpuSeconds() - scopeCpuStart) + scopeWorkerCpu;
}

/// Whether the outermost Scope's limit has passed, with `running` CPU seconds of a worker still at
/// work, or the wall clock's backstop
bool scopeOverLimit(double running = 0.0)
{
    return scopeLimit > 0
        && (scopeSpent() + running >= scopeLimit || Clock::now() >= scopeDeadline);
}

constexpr double bytesPerGigabyte = 1024.0 * 1024.0 * 1024.0;

/// By how much the process's memory has grown past `start`, where that is `ceiling` bytes or more
/// (a ceiling of 0: never); else 0
double grownPast(double start, double ceiling)
{
    if (!(ceiling > 0.0)) {
        return 0.0;
    }
    const double grown = processMemory() - start;
    return grown >= ceiling ? grown : 0.0;
}

std::string gigabytes(double bytes)
{
    std::ostringstream text;
    text.setf(std::ios::fixed);
    text.precision(1);
    text << bytes / bytesPerGigabyte;
    return text.str();
}

/// The memory ceiling that was passed, for the error
std::string memoryText(double grown, double ceiling)
{
    return "its memory grew by " + gigabytes(grown)
        + " GB, over the memory limit for one feature's geometry (" + gigabytes(ceiling)
        + " GB, Part preference GeometryMemoryLimit)";
}

/// The limit that has passed, for the error: the CPU time, or the wall clock's backstop
std::string limitText()
{
    // The computing time first: where both have passed, the work computed past its limit
    if (scopeSpent() < scopeLimit && Clock::now() >= scopeDeadline) {
        return seconds(wallBackstop * scopeLimit) + " s on the clock, " + seconds(wallBackstop)
            + " times the time limit for one feature's geometry (Part preference GeometryTimeLimit, "
            + seconds(scopeLimit) + " s of computing time)";
    }
    return seconds(scopeLimit)
        + " s of computing time, the time limit for one feature's geometry (Part preference "
          "GeometryTimeLimit)";
}
}  // namespace

// The sampler (ops#640, breakthrough 1): names a slow step's hot function from the stacks of the
// thread that runs it, taken by a thread of its own past a delay
namespace
{
long long clockNanos()
{
    return std::chrono::duration_cast<std::chrono::nanoseconds>(Clock::now().time_since_epoch())
        .count();
}

// Each Phase's wall time on this thread, and how deep in it this thread is
thread_local std::array<double, phaseCount> phaseSeconds {};
thread_local std::array<int, phaseCount> phaseDepth {};

constexpr int maxFrames = 2048;
// About an hour at the default period: later samples are counted as dropped
constexpr std::size_t maxSamples = 7200;

/// One sample: the function of each frame above the Sampler's start, innermost first
using Stack = std::vector<std::uintptr_t>;

struct SamplerService
{
    std::mutex mutex;
    std::condition_variable wake;
    bool started {false};
    unsigned long long lastTicket {0};
    // The armed Sampler's, 0 when none is
    unsigned long long ticket {0};
    Clock::time_point next;
    Clock::duration period {};
    std::vector<Stack> samples;
    int dropped {0};
    SampleTarget target;
    std::thread::id targetId;
    // The worker the armed thread waits for in run(): sampled in its place (its work is there)
    std::thread::id waiting;
    const Call* worker {nullptr};
#ifdef _WIN32
    // The innermost frames where the Sampler was made (return address, stack pointer): a sample's
    // innermost frame among them and every frame outside it are the start's, left out
    std::array<std::pair<std::uintptr_t, std::uintptr_t>, 24> armFrames {};
    int armCount {0};
#endif
};

SamplerService& samplerService()
{
    // Never destroyed: its thread may outlive static destructors
    static auto* service = new SamplerService;
    return *service;
}

std::uintptr_t frameBuffer[maxFrames];

#ifdef _WIN32
// Each sampled frame's stack pointer (only the Windows unwinder records them)
std::uintptr_t frameStack[maxFrames];
# if defined(_M_X64)
/// The return addresses from `context` outwards, and each frame's stack pointer, while that is in
/// the stack [low, high). No allocation: the thread whose stack this is may be suspended holding
/// the heap's lock
int unwindStack(CONTEXT& context, std::uintptr_t* out, std::uintptr_t* sp, int max, ULONG_PTR low, ULONG_PTR high)
{
    int count = 0;
    __try {
        while (count < max && context.Rip != 0 && context.Rsp >= low && context.Rsp < high) {
            sp[count] = static_cast<std::uintptr_t>(context.Rsp);
            out[count++] = static_cast<std::uintptr_t>(context.Rip);
            DWORD64 imageBase = 0;
            PRUNTIME_FUNCTION function = RtlLookupFunctionEntry(context.Rip, &imageBase, nullptr);
            if (function) {
                PVOID handlerData = nullptr;
                DWORD64 establisher = 0;
                RtlVirtualUnwind(
                    UNW_FLAG_NHANDLER,
                    imageBase,
                    context.Rip,
                    function,
                    &context,
                    &handlerData,
                    &establisher,
                    nullptr
                );
            }
            else {
                // A leaf function: its return address is on top of the stack
                if (context.Rsp + sizeof(DWORD64) > high) {
                    break;
                }
                context.Rip = *reinterpret_cast<const DWORD64*>(context.Rsp);
                context.Rsp += sizeof(DWORD64);
            }
        }
    }
    __except (EXCEPTION_EXECUTE_HANDLER) {
        // A stack it cannot read on: the frames read
    }
    return count;
}
# endif

/// The target's stack: suspended while it is read, nothing allocated meanwhile
int captureTarget(const SampleTarget& target, std::uintptr_t* out, int max)
{
# if defined(_M_X64)
    if (SuspendThread(target.handle) == static_cast<DWORD>(-1)) {
        return 0;
    }
    alignas(16) CONTEXT context {};
    context.ContextFlags = CONTEXT_CONTROL | CONTEXT_INTEGER;
    int count = 0;
    if (GetThreadContext(target.handle, &context)) {
        count = unwindStack(context, out, frameStack, max, target.stackLow, target.stackHigh);
    }
    ResumeThread(target.handle);
    return count;
# else
    (void)target;
    (void)out;
    (void)max;
    return 0;
# endif
}

/// The start of the function that holds the address (a return address: the call before it)
std::uintptr_t functionOf(std::uintptr_t address, bool innermost)
{
# if defined(_M_X64)
    const DWORD64 look = innermost ? address : address - 1;
    DWORD64 imageBase = 0;
    if (PRUNTIME_FUNCTION function = RtlLookupFunctionEntry(look, &imageBase, nullptr)) {
        return static_cast<std::uintptr_t>(imageBase + function->BeginAddress);
    }
# else
    (void)innermost;
# endif
    return address;
}

std::string symbolName(std::uintptr_t address)
{
    const HANDLE process = GetCurrentProcess();
    char buffer[sizeof(SYMBOL_INFO) + 512] {};
    auto* symbol = reinterpret_cast<SYMBOL_INFO*>(buffer);
    symbol->SizeOfStruct = sizeof(SYMBOL_INFO);
    symbol->MaxNameLen = 511;
    DWORD64 displacement = 0;
    if (SymFromAddr(process, address, &displacement, symbol)) {
        return symbol->Name;
    }
    IMAGEHLP_MODULE64 module {};
    module.SizeOfStruct = sizeof(module);
    std::ostringstream text;
    if (SymGetModuleInfo64(process, address, &module)) {
        text << module.ModuleName << "+0x" << std::hex << (address - module.BaseOfImage);
    }
    else {
        text << "0x" << std::hex << address;
    }
    return text.str();
}

void prepareNames()
{
    // DbgHelp is single-threaded: only finish() calls it, under the service's mutex
    static const bool initialized = []() {
        SymSetOptions(SYMOPT_UNDNAME | SYMOPT_DEFERRED_LOADS | SYMOPT_FAIL_CRITICAL_ERRORS);
        return SymInitialize(GetCurrentProcess(), nullptr, TRUE) != FALSE;
    }();
    (void)initialized;
    // Modules loaded since
    SymRefreshModuleList(GetCurrentProcess());
}
#else
std::atomic<int> signalWanted {0};
std::atomic<int> signalBusy {0};
std::atomic<int> signalDone {0};
std::atomic<int> signalCount {0};
void* signalFrames[maxFrames];

void onSampleSignal(int)
{
    if (signalWanted.exchange(0) == 0) {
        return;
    }
    const int saved = errno;
    signalBusy.store(1);
    signalCount.store(backtrace(signalFrames, maxFrames));
    signalBusy.store(0);
    signalDone.store(1);
    errno = saved;
}

void installSampleSignal()
{
    static const bool installed = []() {
        // backtrace() loads its unwinder the first time: not in the handler
        void* frames[4];
        backtrace(frames, 4);
        struct sigaction action {};
        action.sa_handler = onSampleSignal;
        sigemptyset(&action.sa_mask);
        action.sa_flags = SA_RESTART;
        return sigaction(SIGPROF, &action, nullptr) == 0;
    }();
    (void)installed;
}

int captureTarget(const SampleTarget& target, std::uintptr_t* out, int max)
{
    // A handler still running from a sample given up on: wait for it
    for (int i = 0; i < 200 && signalBusy.load() != 0; ++i) {
        std::this_thread::sleep_for(std::chrono::milliseconds(1));
    }
    if (signalBusy.load() != 0) {
        return 0;
    }
    signalDone.store(0);
    signalWanted.store(1);
    if (pthread_kill(target.thread, SIGPROF) != 0) {
        signalWanted.store(0);
        return 0;
    }
    for (int i = 0; i < 200 && signalDone.load() == 0; ++i) {
        std::this_thread::sleep_for(std::chrono::milliseconds(1));
    }
    if (signalDone.load() == 0) {
        signalWanted.store(0);
        return 0;
    }
    const int count = std::min(signalCount.load(), max);
    for (int i = 0; i < count; ++i) {
        out[i] = reinterpret_cast<std::uintptr_t>(signalFrames[i]);
    }
    return count;
}

std::uintptr_t functionOf(std::uintptr_t address, bool innermost)
{
    Dl_info info {};
    const auto look = innermost ? address : address - 1;
    if (dladdr(reinterpret_cast<void*>(look), &info) != 0 && info.dli_saddr) {
        return reinterpret_cast<std::uintptr_t>(info.dli_saddr);
    }
    return address;
}

std::string symbolName(std::uintptr_t address)
{
    Dl_info info {};
    std::ostringstream text;
    if (dladdr(reinterpret_cast<void*>(address), &info) != 0) {
        if (info.dli_sname) {
            int status = 0;
            char* plain = abi::__cxa_demangle(info.dli_sname, nullptr, nullptr, &status);
            std::string name = status == 0 && plain ? plain : info.dli_sname;
            std::free(plain);
            // Without the parameters, as DbgHelp names them
            if (const auto open = name.find('('); open != std::string::npos && open > 0) {
                name.resize(open);
            }
            return name;
        }
        if (info.dli_fname) {
            std::string file = info.dli_fname;
            text << file.substr(file.find_last_of('/') + 1) << "+0x" << std::hex
                 << (address - reinterpret_cast<std::uintptr_t>(info.dli_fbase));
            return text.str();
        }
    }
    text << "0x" << std::hex << address;
    return text.str();
}

void prepareNames()
{}
#endif

/// One sample's frames above the Sampler's start, as their functions
Stack toStack(const SamplerService& service, const std::uintptr_t* frames, int count, bool ofWorker)
{
#ifdef _WIN32
    if (!ofWorker)
    // The first frame unchanged since the start (its return address and stack pointer) and
    // those outside it are the start's: the frame inside it called the Sampler, and is kept
    for (int i = 1; i < count; ++i) {
        const std::pair<std::uintptr_t, std::uintptr_t> frame(frames[i], frameStack[i]);
        const auto end = service.armFrames.begin() + service.armCount;
        if (std::find(service.armFrames.begin(), end, frame) != end) {
            count = i;
            break;
        }
    }
#else
    // POSIX keeps every frame (backtrace() at each start would cost): the start's frames are in
    // every sample, and rank after deeper frames in as many
    (void)service;
    (void)ofWorker;
#endif
    Stack stack;
    stack.reserve(static_cast<std::size_t>(std::max(count, 0)));
    for (int i = 0; i < count; ++i) {
        stack.push_back(functionOf(frames[i], i == 0));
    }
    return stack;
}

/// The process's hard memory stop, in bytes: FREECAD_CH_MEMORY_ABORT_GB (0: none). For unattended
/// runs: the per-feature ceiling can't stop code no run() covers (a link assignment) nor a call
/// that doesn't read its cancel, and such a runaway takes the host down
double hardMemoryStop()
{
    static const double bytes = []() {
        const char* value = std::getenv("FREECAD_CH_MEMORY_ABORT_GB");
        char* end = nullptr;
        const double gigabytes = value ? std::strtod(value, &end) : 0.0;
        return value && end != value && gigabytes > 0.0 ? gigabytes * 1024.0 * 1024.0 * 1024.0 : 0.0;
    }();
    return bytes;
}

/// Past the hard stop: the stack of the last thread that made a Sampler goes to stderr, and the
/// process ends (exit code 86)
void stopProcessForMemory(SamplerService& service, double memory)
{
    std::fprintf(
        stderr,
        "FreeCAD-CH: the process holds %.1f GB, over FREECAD_CH_MEMORY_ABORT_GB: it is stopped "
        "(exit code 86). The thread that ran the last feature was in (innermost first):\n",
        memory / (1024.0 * 1024.0 * 1024.0)
    );
    // The worker that thread waits for, where there is one: the work is there
    const bool ofWorker = service.worker && service.waiting == service.targetId
        && service.worker->sampleReady.load(std::memory_order_acquire)
        && !service.worker->ended.load(std::memory_order_acquire);
    const bool known = service.targetId != std::thread::id() && service.target.valid();
    const int count = ofWorker || known
        ? captureTarget(ofWorker ? service.worker->sample : service.target, frameBuffer, maxFrames)
        : 0;
    if (count > 0) {
        prepareNames();
        for (int i = 0; i < count && i < 80; ++i) {
            std::fprintf(stderr, "  %s\n", symbolName(functionOf(frameBuffer[i], i == 0)).c_str());
        }
    }
    std::fflush(nullptr);
    std::_Exit(86);
}

void samplerLoop()
{
    SamplerService& service = samplerService();
    std::unique_lock<std::mutex> lock(service.mutex);
    const double hardStop = hardMemoryStop();
    for (;;) {
        if (hardStop > 0.0) {
            if (const double memory = processMemory(); memory >= hardStop) {
                stopProcessForMemory(service, memory);
            }
            // Read four times a second, armed or not
            const auto tick = Clock::now() + std::chrono::milliseconds(250);
            if (service.ticket == 0 || Clock::now() < service.next) {
                service.wake.wait_until(lock, service.ticket == 0 ? tick : std::min(tick, service.next));
                if (service.ticket == 0 || Clock::now() < service.next) {
                    continue;
                }
            }
        }
        if (service.ticket == 0) {
            service.wake.wait(lock);
            continue;
        }
        if (Clock::now() < service.next) {
            service.wake.wait_until(lock, service.next);
            continue;
        }
        service.next += service.period;
        if (service.samples.size() >= maxSamples) {
            ++service.dropped;
            continue;
        }
        // Under the lock: finish() waits for the sample in hand
        // The worker the armed thread waits for, where there is one: the work is there
        const bool ofWorker = service.worker && service.waiting == service.targetId
            && service.worker->sampleReady.load(std::memory_order_acquire)
            && !service.worker->ended.load(std::memory_order_acquire);
        const int count = captureTarget(ofWorker ? service.worker->sample : service.target, frameBuffer, maxFrames);
        if (count > 0) {
            service.samples.push_back(toStack(service, frameBuffer, count, ofWorker));
        }
    }
}

bool samplerDisabled()
{
    static const bool disabled = []() {
        const char* value = std::getenv("FREECAD_CH_SAMPLER");
        return value && std::string(value) == "off";
    }();
    return disabled;
}

/// The Scope's sampler's delay: FREECAD_CH_SAMPLER as a number of seconds (for tests), else the default
double scopeSamplerDelay()
{
    static const double delay = []() {
        const char* value = std::getenv("FREECAD_CH_SAMPLER");
        char* end = nullptr;
        const double seconds = value ? std::strtod(value, &end) : 0.0;
        return value && end != value && seconds >= 0.0 ? seconds : Sampler::defaultDelay;
    }();
    return delay;
}

/// The report of a Sampler's samples
SampleReport rank(const std::vector<Stack>& samples, int top)
{
    SampleReport report;
    report.samples = static_cast<int>(samples.size());
    if (samples.empty()) {
        return report;
    }
    prepareNames();
    std::unordered_map<std::uintptr_t, std::string> names;
    auto nameOf = [&names](std::uintptr_t function) -> const std::string& {
        auto found = names.find(function);
        if (found == names.end()) {
            found = names.emplace(function, symbolName(function)).first;
        }
        return found->second;
    };
    struct Count
    {
        int samples {0};
        double depth {0.0};
        int self {0};
        // The samples it was in calling each function
        std::unordered_map<std::string, int> callees;
    };
    std::unordered_map<std::string, Count> counts;
    for (const Stack& stack : samples) {
        std::unordered_set<std::string> seen;
        std::unordered_set<std::string> seenCalls;
        for (std::size_t i = 0; i < stack.size(); ++i) {
            const std::string& name = nameOf(stack[i]);
            if (i == 0) {
                ++counts[name].self;
            }
            else if (const std::string& callee = nameOf(stack[i - 1]);
                     callee != name && seenCalls.insert(name + '\n' + callee).second) {
                ++counts[name].callees[callee];
            }
            if (seen.insert(name).second) {
                Count& count = counts[name];
                ++count.samples;
                // From the outer end: deeper is larger
                count.depth += static_cast<double>(stack.size() - i);
            }
        }
    }
    // A function that only passes on (nine tenths of its samples in one callee) names nothing:
    // the callee is listed instead
    std::vector<std::pair<std::string, Count>> all;
    for (const auto& entry : counts) {
        int most = 0;
        for (const auto& callee : entry.second.callees) {
            most = std::max(most, callee.second);
        }
        if (10 * most < 9 * entry.second.samples) {
            all.push_back(entry);
        }
    }
    std::sort(all.begin(), all.end(), [](const auto& one, const auto& other) {
        if (one.second.samples != other.second.samples) {
            return one.second.samples > other.second.samples;
        }
        return one.second.depth / one.second.samples > other.second.depth / other.second.samples;
    });
    for (const auto& [name, count] : all) {
        if (static_cast<int>(report.top.size()) >= top) {
            break;
        }
        report.top.push_back({name, count.samples});
    }
    all.assign(counts.begin(), counts.end());
    std::sort(all.begin(), all.end(), [](const auto& one, const auto& other) {
        return one.second.self > other.second.self;
    });
    for (const auto& [name, count] : all) {
        if (count.self == 0 || static_cast<int>(report.self.size()) >= 5) {
            break;
        }
        report.self.push_back({name, count.self});
    }
    return report;
}
}  // namespace

const char* phaseName(Phase phase)
{
    switch (phase) {
        case Phase::Solve:
            return "solve";
        case Phase::BuildShape:
            return "buildShape";
        case Phase::Occt:
            return "occt";
        case Phase::Check:
            return "check";
        case Phase::Refine:
            return "refine";
        case Phase::ElementMap:
            return "elementMap";
    }
    return "?";
}

PhaseTimer::PhaseTimer(Phase phase)
    : index(static_cast<int>(phase))
    , outer(phaseDepth[index]++ == 0)
{
    if (outer) {
        began = clockNanos();
    }
}

PhaseTimer::~PhaseTimer()
{
    --phaseDepth[index];
    if (outer) {
        phaseSeconds[index] += static_cast<double>(clockNanos() - began) * 1e-9;
    }
}

namespace
{
std::mutex& stepTimesMutex()
{
    static std::mutex mutex;
    return mutex;
}
std::map<std::string, StepTime>& stepTimesMap()
{
    static std::map<std::string, StepTime> times;
    return times;
}
}  // namespace

StepTimer::StepTimer(const char* name)
    : name(name)
    , began(clockNanos())
{}

StepTimer::~StepTimer()
{
    stop();
}

void StepTimer::stop()
{
    if (!running) {
        return;
    }
    running = false;
    const double seconds = static_cast<double>(clockNanos() - began) * 1e-9;
    std::lock_guard<std::mutex> lock(stepTimesMutex());
    StepTime& time = stepTimesMap()[name];
    time.name = name;
    time.seconds += seconds;
    ++time.calls;
}

std::vector<StepTime> stepTimes(bool reset)
{
    std::lock_guard<std::mutex> lock(stepTimesMutex());
    std::vector<StepTime> result;
    for (const auto& entry : stepTimesMap()) {
        result.push_back(entry.second);
    }
    if (reset) {
        stepTimesMap().clear();
    }
    return result;
}

void stepCount(const char* name, long count)
{
    if (count <= 0) {
        return;
    }
    std::lock_guard<std::mutex> lock(stepTimesMutex());
    StepTime& time = stepTimesMap()[name];
    time.name = name;
    time.calls += count;
}

namespace
{
std::atomic<unsigned long> validFacesRepairs {0};
/// ValidFacesScopes open on any thread: the faces checked valid by parts are remembered only then
std::atomic<int> openValidFacesScopes {0};
void forgetRememberedFaces();

struct NotedFace
{
    TopoDS_Shape face;
    unsigned long generation {0};
};

/// This thread's notes (ops#1463 B), by TShape; the handles keep each TShape alive, so no
/// address is reused while noted
thread_local std::unordered_multimap<const TopoDS_TShape*, NotedFace> notedFaces;
thread_local int validFacesDepth = 0;

std::string validFacesModeText()
{
#ifdef _MSC_VER
    char* value = nullptr;
    std::size_t size = 0;
    if (_dupenv_s(&value, &size, "FREECAD_CH_VALID_INPUT_FACES") != 0 || !value) {
        return {};
    }
    std::string text(value);
    std::free(value);
    return text;
#else
    const char* value = std::getenv("FREECAD_CH_VALID_INPUT_FACES");
    return value ? std::string(value) : std::string();
#endif
}

// The same transform: one datum, or the same matrix (PartDesign's results share their inputs'
// TShapes under other location datums; as Feature.cpp's sameTransform)
bool sameMatrix(const TopLoc_Location& a, const TopLoc_Location& b)
{
    if (a.IsEqual(b)) {
        return true;
    }
    const gp_Trsf& ta = a.Transformation();
    const gp_Trsf& tb = b.Transformation();
    for (int row = 1; row <= 3; ++row) {
        for (int col = 1; col <= 4; ++col) {
            const double tolerance = col == 4 ? 1e-9 : 1e-12;
            if (std::abs(ta.Value(row, col) - tb.Value(row, col)) > tolerance) {
                return false;
            }
        }
    }
    return true;
}
}  // namespace

ValidFacesScope::ValidFacesScope()
{
    ++validFacesDepth;
    ++openValidFacesScopes;
}

ValidFacesScope::~ValidFacesScope()
{
    // Any scope's end clears: a nested recompute's end loses the outer one's notes, which is safe
    --validFacesDepth;
    --openValidFacesScopes;
    notedFaces.clear();
    forgetRememberedFaces();
}

ValidFacesMode validFacesMode()
{
    static const ValidFacesMode mode = [] {
        const std::string text = validFacesModeText();
        if (text == "off") {
            return ValidFacesMode::Off;
        }
        if (text == "verify") {
            return ValidFacesMode::Verify;
        }
        return ValidFacesMode::On;
    }();
    return mode;
}

unsigned long validFacesGeneration()
{
    return validFacesRepairs.load();
}

void noteValidFaces(const TopoDS_Shape& shape, unsigned long generation)
{
    if (validFacesDepth <= 0 || shape.IsNull() || validFacesMode() == ValidFacesMode::Off
        || generation != validFacesRepairs.load()) {
        return;
    }
    long count = 0;
    for (TopExp_Explorer it(shape, TopAbs_FACE); it.More(); it.Next()) {
        notedFaces.emplace(it.Current().TShape().get(), NotedFace {it.Current(), generation});
        ++count;
    }
    stepCount("validFaces.noted", count);
}

bool notedValid(const TopoDS_Shape& face)
{
    if (validFacesDepth <= 0 || notedFaces.empty() || face.IsNull()) {
        return false;
    }
    const unsigned long now = validFacesRepairs.load();
    auto range = notedFaces.equal_range(face.TShape().get());
    for (auto it = range.first; it != range.second; ++it) {
        const TopoDS_Shape& noted = it->second.face;
        if (it->second.generation == now && noted.Orientation() == face.Orientation()
            && sameMatrix(noted.Location(), face.Location())) {
            return true;
        }
    }
    return false;
}

void forgetValidFaces()
{
    ++validFacesRepairs;
    notedFaces.clear();
    forgetRememberedFaces();
}

Sampler::Sampler(double delay, double period)
    : started(clockNanos())
    , phasesAtStart(phaseSeconds)
{
    if (samplerDisabled() || !(period > 0.0) || !std::isfinite(delay)) {
        return;
    }
    SamplerService& service = samplerService();
#ifdef _WIN32
    // This thread's handle, once (a thread arms many; never closed)
    thread_local const SampleTarget self = []() {
        SampleTarget target;
        target.open();
        return target;
    }();
    if (!self.valid()) {
        return;
    }
    const ULONG_PTR low = self.stackLow;
    const ULONG_PTR high = self.stackHigh;
    // The frames from here outwards, a few: those a sample still has are the start's
    std::array<std::pair<std::uintptr_t, std::uintptr_t>, 24> armFrames {};
    int armCount = 0;
# if defined(_M_X64)
    {
        alignas(16) CONTEXT context {};
        RtlCaptureContext(&context);
        std::uintptr_t rips[24];
        std::uintptr_t sps[24];
        armCount = unwindStack(context, rips, sps, 24, low, high);
        for (int i = 0; i < armCount; ++i) {
            armFrames[i] = {rips[i], sps[i]};
        }
    }
# endif
#else
    installSampleSignal();
#endif
    std::lock_guard<std::mutex> lock(service.mutex);
    if (service.ticket != 0) {
        // Another one samples: this one reports its wall and phases only
        return;
    }
    if (!service.started) {
        std::thread(samplerLoop).detach();
        service.started = true;
    }
    ticket = ++service.lastTicket;
    service.ticket = ticket;
    service.samples.clear();
    service.dropped = 0;
    service.period = std::chrono::duration_cast<Clock::duration>(std::chrono::duration<double>(period));
    service.next = Clock::now()
        + std::chrono::duration_cast<Clock::duration>(std::chrono::duration<double>(std::max(0.0, delay)));
#ifdef _WIN32
    service.target = self;
    service.armFrames = armFrames;
    service.armCount = armCount;
#else
    service.target.open();
#endif
    service.targetId = std::this_thread::get_id();
    service.wake.notify_all();
}

Sampler::~Sampler()
{
    if (!finished) {
        finish(0);
    }
}

SampleReport Sampler::finish(int top)
{
    std::vector<Stack> samples;
    if (!finished && ticket != 0) {
        SamplerService& service = samplerService();
        std::lock_guard<std::mutex> lock(service.mutex);
        if (service.ticket == ticket) {
            service.ticket = 0;
            samples.swap(service.samples);
        }
    }
    finished = true;
    SampleReport report;
    if (top > 0 && !samples.empty()) {
        // DbgHelp under the service's lock: one caller at a time
        SamplerService& service = samplerService();
        std::lock_guard<std::mutex> lock(service.mutex);
        report = rank(samples, top);
    }
    report.samples = static_cast<int>(samples.size());
    report.wall = static_cast<double>(clockNanos() - started) * 1e-9;
    for (int i = 0; i < phaseCount; ++i) {
        report.phases[i] = phaseSeconds[i] - phasesAtStart[i];
    }
    return report;
}

std::string describe(const SampleReport& report)
{
    std::ostringstream text;
    text.setf(std::ios::fixed);
    text.precision(1);
    text << report.wall << " s, " << report.samples << " samples";
    if (!report.top.empty()) {
        text << "; hot:";
        for (std::size_t i = 0; i < report.top.size(); ++i) {
            text << (i ? ", " : " ") << report.top[i].name << " ("
                 << std::lround(100.0 * report.top[i].count / std::max(1, report.samples)) << " %)";
        }
    }
    text << "; phases:";
    for (int i = 0; i < phaseCount; ++i) {
        text << " " << phaseName(static_cast<Phase>(i)) << " " << report.phases[i] << " s";
    }
    return text.str();
}


double threadCpuSeconds()
{
    return ownCpuSeconds();
}

double limit()
{
    const double value = App::GetApplication()
                             .GetParameterGroupByPath("User parameter:BaseApp/Preferences/Mod/Part/General")
                             ->GetFloat("GeometryTimeLimit", 300.0);
    // A limit no feature reaches is none (and its deadline would overflow the clock)
    if (!std::isfinite(value) || value > 1e6) {
        return 0.0;
    }
    return value;
}

double optionalLimit()
{
    const double value = App::GetApplication()
                             .GetParameterGroupByPath("User parameter:BaseApp/Preferences/Mod/Part/General")
                             ->GetFloat("GeometryOptionalLimit", 30.0);
    if (!std::isfinite(value) || value <= 0.0) {
        return 30.0;
    }
    return std::min(value, 1e6);
}

bool parallelBooleans()
{
    static const bool parallel = [] {
        const char* value = std::getenv("FREECAD_CH_SERIAL_BOOLEANS");
        if (value && std::string(value) == "1") {
            return false;
        }
        if (value && std::string(value) == "0") {
            return true;
        }
#ifdef _WIN32
        // Not yet on Windows, where PoolStep does nothing (ops#1571)
        return false;
#else
        return true;
#endif
    }();
    // Work under an optional limit of its own: serial (ops#1564 N2)
    return parallel && !(onWorker && workerOwnLimit);
}

bool stepFaulted()
{
#ifndef _WIN32
    return stepFaultSignal != 0;
#else
    return false;
#endif
}

PoolStep::PoolStep()
{
#ifndef _WIN32
    // Only on a guarded worker: elsewhere a fault ends the process as before
    if (faultJump == nullptr) {
        return;
    }
    counted = true;
    poolFaultsAtStart = poolFaults.load();
    ++poolStepDepth;
    poolSteps.fetch_add(1);
#endif
}

PoolStep::~PoolStep()
{
#ifndef _WIN32
    if (!counted) {
        return;
    }
    poolSteps.fetch_sub(1);
    --poolStepDepth;
    if (poolFaults.load() != poolFaultsAtStart && stepFaultSignal == 0) {
        stepFaultSignal = poolFaultSignal.load();
    }
#endif
}

double memoryLimit()
{
    const double value = App::GetApplication()
                             .GetParameterGroupByPath("User parameter:BaseApp/Preferences/Mod/Part/General")
                             ->GetFloat("GeometryMemoryLimit", 4.0);
    if (!std::isfinite(value) || value <= 0.0 || value > 1e6) {
        return 0.0;
    }
    return value;
}

Scope::Scope(bool timeLimited)
{
    if (scopeDepth++ == 0) {
        outermost = true;
        // Every feature's, time-limited or not: a runaway takes the machine down either way
        scopeMemoryLimit = onWorker ? 0.0 : memoryLimit() * bytesPerGigabyte;
        scopeMemoryStart = scopeMemoryLimit > 0.0 ? processMemory() : 0.0;
        // Unlimited: no deadline but Esc (0), or no worker at all when the preference is negative,
        // as a call outside any Scope (run())
        scopeLimit = timeLimited ? limit() : std::min(limit(), 0.0);
        scopeFired.clear();
        scopeCpuStart = ownCpuSeconds();
        scopeWorkerCpu = 0.0;
        scopeDeadline = Clock::now()
            + std::chrono::duration_cast<Clock::duration>(
                            std::chrono::duration<double>(wallBackstop * std::max(0.0, scopeLimit))
            );
        // Names the hot function of a feature past the sampler's delay (ops#640, breakthrough 1)
        if (!onWorker && !samplerDisabled()) {
            sampler = std::make_unique<Sampler>(scopeSamplerDelay());
        }
    }
}

Scope::~Scope()
{
    --scopeDepth;
    if (outermost && !onWorker) {
        // What the time limit counted for this feature (Part.stepTimes(): its seconds, per feature)
        const double spent = scopeSpent();
        std::lock_guard<std::mutex> lock(stepTimesMutex());
        StepTime& time = stepTimesMap()["scope.countedCpu"];
        time.name = "scope.countedCpu";
        time.seconds += spent;
        ++time.calls;
    }
    if (sampler) {
        const SampleReport report = sampler->finish();
        if (report.samples > 0) {
            Base::Console().log("KernelBudget sampler: a feature's recompute took %s\n",
                                describe(report).c_str());
        }
    }
}

std::string Scope::fired() const
{
    if (!outermost) {
        return {};
    }
    // Steps no run() covers grew past the ceiling: the feature fails with it all the same (no
    // warning-only stop, decision 418)
    if (scopeFired.empty()) {
        if (const double grown = grownPast(scopeMemoryStart, scopeMemoryLimit); grown > 0.0) {
            scopeFired = "The feature was stopped: " + memoryText(grown, scopeMemoryLimit)
                + ": the feature is not built";
        }
    }
    return scopeFired;
}

bool pastDeadline()
{
    return scopeDepth > 0 && !onWorker && scopeOverLimit();
}

UncountedTime::UncountedTime()
    : active(scopeDepth > 0 && !onWorker)
{
    if (active) {
        cpu = ownCpuSeconds();
        wall = Clock::now();
    }
}

UncountedTime::~UncountedTime()
{
    if (active && scopeDepth > 0) {
        scopeCpuStart += std::max(0.0, ownCpuSeconds() - cpu);
        scopeDeadline += Clock::now() - wall;
    }
}

OwnBudget::OwnBudget()
    : active(scopeDepth > 0 && !onWorker)
{
    if (active) {
        cpuStart = scopeCpuStart;
        workerCpu = scopeWorkerCpu;
        deadline = scopeDeadline;
        fired = scopeFired;
        stopIsOptional = limitStopIsOptional;
        stopped = limitStopped;
        cpu = ownCpuSeconds();
        wall = Clock::now();
        scopeCpuStart = cpu;
        scopeWorkerCpu = 0.0;
        scopeDeadline = wall
            + std::chrono::duration_cast<Clock::duration>(
                            std::chrono::duration<double>(wallBackstop * std::max(0.0, scopeLimit))
            );
        limitStopIsOptional = false;
        limitStopped = false;
    }
}

OwnBudget::~OwnBudget()
{
    if (active && scopeDepth > 0) {
        scopeCpuStart = cpuStart + std::max(0.0, ownCpuSeconds() - cpu);
        scopeWorkerCpu = workerCpu;
        scopeDeadline = deadline + (Clock::now() - wall);
        scopeFired = std::move(fired);
        limitStopIsOptional = stopIsOptional;
        limitStopped = stopped;
    }
}

bool inScope()
{
    return scopeDepth > 0 && !onWorker;
}

void stopIfPastDeadline(const char* what)
{
    if (scopeDepth > 0 && !onWorker) {
        if (const double grown = grownPast(scopeMemoryStart, scopeMemoryLimit); grown > 0.0) {
            Base::CADKernelError error(
                std::string(what ? what : "The geometry") + " could not start: "
                + memoryText(grown, scopeMemoryLimit) + ": the feature is not built"
            );
            if (scopeFired.empty()) {
                scopeFired = error.what();
            }
            throw error;
        }
    }
    if (!pastDeadline()) {
        return;
    }
    Base::CADKernelError error(
        std::string(what ? what : "The geometry")
        + " could not start: the feature's geometry took longer than " + limitText()
        + " already: the feature is not built"
    );
    if (scopeFired.empty()) {
        scopeFired = error.what();
    }
    throw error;
}

int abandonedRunning()
{
    sweep();
    Registry& reg = registry();
    std::lock_guard<std::mutex> lock(reg.mutex);
    return static_cast<int>(reg.abandoned.size());
}

int abandonedTotal()
{
    Registry& reg = registry();
    std::lock_guard<std::mutex> lock(reg.mutex);
    return reg.total;
}

namespace
{
#ifndef _WIN32
/** At exit, a worker still inside OCCT would meet OCCT's, Qt's and FreeCAD's static destructors
 * (Windows ends the other threads before its DLLs' destructors run; Linux and macOS don't): the
 * workers get a cancel and a moment, and if one still runs, the process ends without destructors.
 */
void endAbandoned()
{
    Registry& reg = registry();
    const auto until = Clock::now() + std::chrono::seconds(2);
    for (;;) {
        {
            std::lock_guard<std::mutex> lock(reg.mutex);
            bool running = false;
            for (auto* thread : reg.abandoned) {
                running = running || !thread->isFinished();
            }
            if (!running) {
                return;
            }
        }
        if (Clock::now() >= until) {
            std::fflush(nullptr);
            std::_Exit(EXIT_SUCCESS);
        }
        std::this_thread::sleep_for(std::chrono::milliseconds(50));
    }
}
#endif

void abandon(QThread* thread)
{
    thread->setPriority(QThread::IdlePriority);
    Registry& reg = registry();
    std::lock_guard<std::mutex> lock(reg.mutex);
#ifndef _WIN32
    static const bool registered = std::atexit(endAbandoned) == 0;
    (void)registered;
#endif
    reg.abandoned.push_back(thread);
    ++reg.total;
}

/// Keeps the GUI repainting and reads Esc while the worker runs; true when the worker ended
bool waitProcessing(
    const std::shared_ptr<Call>& call,
    std::unique_ptr<Base::SequencerLauncher>& launcher,
    const std::string& name,
    size_t& step,
    const std::function<bool()>& stop
)
{
    if (!launcher && !Base::Sequencer().isRunning()) {
        // Its own progress bar when no recompute shows one
        launcher = std::make_unique<Base::SequencerLauncher>((name + "...").c_str(), 0);
    }
    while (!waitFor(call, std::chrono::milliseconds(40))) {
        if (stop()) {
            return false;
        }
        // Repaints and reads Esc: the progress bar's filter passes nothing else
        if (launcher) {
            launcher->setProgress(++step);
        }
        else if (!Base::Sequencer().wasCanceled()) {
            Base::Sequencer().checkAbort();
        }
    }
    return true;
}

// How long a worker that reads the document's own shapes is waited for after its cancel: it is
// abandoned only after this (OCCT reads the cancel at its own checks), since the document's
// shapes change after the feature fails (its pass-through is redrawn and meshed)
constexpr auto sharedGrace = std::chrono::seconds(30);
}  // namespace

void run(const char* what, const std::function<void(const Message_ProgressRange&)>& work, Inputs inputs)
{
    PhaseTimer phase(Phase::Occt);
    if (onWorker) {
        // Inside a worker's own work: it runs under that worker's limit
        work(Message_ProgressRange());
        return;
    }
    // A feature's limit; outside one (a script, a command), no limit but Esc
    const double seconds_ = scopeDepth > 0 ? scopeLimit : std::min(limit(), 0.0);
    if (seconds_ < 0) {
        // No worker: as before the time limit (to measure what the worker costs)
        work(Message_ProgressRange());
        return;
    }
    sweep();
    const Clock::time_point started = Clock::now();
    const bool limited = seconds_ > 0;
    const std::string name = what ? what : "The geometry";
    // Noted for the feature: whatever its code does with the exception, it fails (kernel-4)
    auto fire = [](Base::CADKernelError error) {
        if (scopeDepth > 0 && scopeFired.empty()) {
            scopeFired = error.what();
        }
        return error;
    };
    auto limitStop = [&fire](Base::CADKernelError error) {
        limitStopped = true;
        return limitStopIsOptional ? error : fire(error);
    };
    auto stopped = [&]() {
        const double elapsed = std::chrono::duration<double>(Clock::now() - started).count();
        return fire(Base::CADKernelError(
            name + " was stopped with Esc after " + seconds(elapsed) + " s: the feature is not built"
        ));
    };
    if (Base::Sequencer().wasCanceled()) {
        throw stopped();
    }
    // The memory ceiling: the feature's, or this call's own outside one (a script, a command)
    const double memoryCeiling = scopeDepth > 0 ? scopeMemoryLimit : memoryLimit() * bytesPerGigabyte;
    const double memoryStart = scopeDepth > 0
        ? scopeMemoryStart
        : (memoryCeiling > 0.0 ? processMemory() : 0.0);
    if (const double grown = grownPast(memoryStart, memoryCeiling); grown > 0.0) {
        throw fire(Base::CADKernelError(
            name + " could not start: " + memoryText(grown, memoryCeiling)
            + ": the feature is not built"
        ));
    }
    if (limited && scopeOverLimit()) {
        throw limitStop(Base::CADKernelError(
            name + " could not start: the feature's geometry took longer than " + limitText()
            + " already: the feature is not built"
        ));
    }
    // runOptional()'s own limit (ops#941): not started where the feature's limit leaves less, so
    // that its own limit, and never the feature's, is the one that stops it
    const double ownLimit = limitStopIsOptional ? optionalSeconds : 0.0;
    const auto ownWall = std::chrono::duration_cast<Clock::duration>(
        std::chrono::duration<double>(wallBackstop * ownLimit)
    );
    if (ownLimit > 0.0 && limited
        && (scopeSpent() + ownLimit >= scopeLimit || started + ownWall >= scopeDeadline)) {
        throw limitStop(Base::CADKernelError(
            name + " was not started: the feature's geometry has less than " + seconds(ownLimit)
            + " s of its limit left"
        ));
    }

    auto call = std::make_shared<Call>();
    call->work = work;
    call->ownLimit = ownLimit > 0.0;
#ifndef _WIN32
    armFaultHandlers();
#endif
    QThread* thread = QThread::create([call]() { runWorker(call); });
    thread->setStackSize(workerStackSize);
    thread->start();

    bool timeout = false;
    bool cancelled = false;
    // The growth past the memory ceiling, where it was passed: never an optional stop
    double overMemory = 0.0;
    std::unique_ptr<Base::SequencerLauncher> launcher;
    size_t step = 0;
    // The sampler reads the worker's stack while this thread waits for it
    struct Stand
    {
        explicit Stand(const Call* call)
            : call(call)
        {
            SamplerService& service = samplerService();
            std::lock_guard<std::mutex> lock(service.mutex);
            service.worker = call;
            service.waiting = std::this_thread::get_id();
        }
        ~Stand()
        {
            SamplerService& service = samplerService();
            std::lock_guard<std::mutex> lock(service.mutex);
            if (service.worker == call) {
                service.worker = nullptr;
            }
        }
        Stand(const Stand&) = delete;
        Stand(Stand&&) = delete;
        Stand& operator=(const Stand&) = delete;
        Stand& operator=(Stand&&) = delete;
        const Call* call;
    };
    std::unique_ptr<Stand> stand;
    if (!waitFor(call, std::chrono::milliseconds(150))) {
        stand = std::make_unique<Stand>(call.get());
        try {
            waitProcessing(call, launcher, name, step, [&]() {
                cancelled = Base::Sequencer().wasCanceled();
                timeout = !cancelled
                    && ((limited && scopeOverLimit(call->cpuSeconds()))
                        || (ownLimit > 0.0
                            && (call->cpuSeconds() >= ownLimit
                                || Clock::now() - started >= ownWall)));
                overMemory = cancelled || timeout ? 0.0 : grownPast(memoryStart, memoryCeiling);
                return cancelled || timeout || overMemory > 0.0;
            });
        }
        catch (const Base::AbortException&) {
            // Esc confirmed in the bar's dialog (checkAbort())
            cancelled = true;
        }
    }

    if (timeout || cancelled || overMemory > 0.0) {
        call->cancel = true;
        bool ended = waitFor(call, std::chrono::milliseconds(300));
        if (!ended && inputs == Inputs::Shared) {
            // It reads the document's shapes: waited for until OCCT reads the cancel
            const auto until = Clock::now() + sharedGrace;
            try {
                ended = waitProcessing(call, launcher, name + " (stopping)", step, [&]() {
                    return Clock::now() >= until;
                });
            }
            catch (const Base::AbortException&) {
                ended = waitFor(call, sharedGrace);
            }
        }
        // Before the thread ends or is abandoned
        stand.reset();
        if (scopeDepth > 0) {
            scopeWorkerCpu += call->cpuSeconds();
        }
        if (ended) {
            thread->wait();
            delete thread;
        }
        else {
            abandon(thread);
        }
        if (cancelled) {
            throw stopped();
        }
        if (overMemory > 0.0) {
            throw fire(Base::CADKernelError(
                name + " was stopped: " + memoryText(overMemory, memoryCeiling)
                + ": the feature is not built"
            ));
        }
        throw limitStop(Base::CADKernelError(
            name + " took longer than " + limitText() + ", and was stopped: the feature is not built"
        ));
    }
    stand.reset();
    thread->wait();
    delete thread;
    if (scopeDepth > 0) {
        scopeWorkerCpu += call->cpuSeconds();
    }
    if (call->faulted) {
        // Noted for the feature as a stop by the limit is (kernel-4): a caller that catches the
        // error and builds on (a pattern's instance dropped, a retry) does so after a fault in
        // state nothing has checked, so the feature fails whatever its code does
        try {
            std::rethrow_exception(call->error);
        }
        catch (const Base::Exception& error) {
            if (scopeDepth > 0 && scopeFired.empty()) {
                scopeFired = error.what();
            }
            throw;
        }
    }
    if (call->error) {
        std::rethrow_exception(call->error);
    }
}

namespace
{
/// A page reserved without access, read: a fault at a wild address (test only)
void readReservedPage()
{
#ifdef _WIN32
    void* page = VirtualAlloc(nullptr, 4096, MEM_RESERVE, PAGE_NOACCESS);
#else
    void* page = mmap(nullptr, 4096, PROT_NONE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
#endif
    const int* volatile target = static_cast<const int*>(page);
    const volatile int value = *target;
    static_cast<void>(value);
}

void readNullPage()
{
    const int* volatile target = nullptr;
    const volatile int value = *target;
    static_cast<void>(value);
}

/// This thread inside buildCatchingNullReads(): the outermost sets the translator (Windows)
class NullReadDepth
{
public:
    NullReadDepth()
    {
#ifdef _WIN32
        if (nullReadDepth == 0) {
# pragma warning(push)
# pragma warning(disable : 4535)  // the translator takes effect in OCCT's frames, compiled /EHa
            previous = _set_se_translator(nullReadTranslator);
# pragma warning(pop)
            outerTranslator = previous;
            outermost = true;
        }
#endif
        nullReadDepth = nullReadDepth + 1;
    }
    ~NullReadDepth()
    {
        nullReadDepth = nullReadDepth - 1;
#ifdef _WIN32
        if (outermost) {
# pragma warning(push)
# pragma warning(disable : 4535)
            _set_se_translator(previous);
# pragma warning(pop)
            outerTranslator = nullptr;
        }
#endif
    }
    NullReadDepth(const NullReadDepth&) = delete;
    NullReadDepth(NullReadDepth&&) = delete;
    NullReadDepth& operator=(const NullReadDepth&) = delete;
    NullReadDepth& operator=(NullReadDepth&&) = delete;

private:
#ifdef _WIN32
    _se_translator_function previous {nullptr};
    bool outermost {false};
#endif
};
}  // namespace

void buildCatchingNullReads(const std::function<void()>& build, NullRead& outcome)
{
    outcome = NullRead::None;
#ifndef _WIN32
    // The handler also where the build runs on the calling thread (no limit)
    armFaultHandlers();
#endif
    const int seenBefore = nullReadsSeen;
    bool abandoned = false;
    try {
        NullReadDepth depth;
        abandoned = runNullReadGuarded([&build]() {
            const int inject = faultNextGuardedBuild.exchange(0);
            if (inject == 1) {
                readNullPage();
            }
            else if (inject == 2) {
                readReservedPage();
            }
            build();
        });
    }
    catch (...) {
        if (nullReadsSeen != seenBefore) {
            outcome = NullRead::Caught;
        }
        throw;
    }
    if (abandoned) {
        outcome = NullRead::Abandoned;
        throw Standard_ProgramError(nullReadText);
    }
    if (nullReadsSeen != seenBefore) {
        outcome = NullRead::Caught;
    }
}

void faultNextGuardedBuildForTest(int kind)
{
    faultNextGuardedBuild.store(kind);
}

bool runOptional(
    const char* what,
    const std::function<void(const Message_ProgressRange&)>& work,
    double seconds,
    Inputs inputs
)
{
    struct Restore
    {
        bool optional = limitStopIsOptional;
        double own = optionalSeconds;
        ~Restore()
        {
            limitStopIsOptional = optional;
            optionalSeconds = own;
        }
    } restore;
    limitStopIsOptional = true;
    optionalSeconds = seconds > 0.0 ? seconds : 0.0;
    limitStopped = false;
    try {
        run(what, work, inputs);
    }
    catch (const Base::CADKernelError&) {
        if (limitStopped) {
            limitStopped = false;
            return false;
        }
        throw;
    }
    return true;
}

TopoDS_Shape exactCopy(const TopoDS_Shape& shape)
{
    if (shape.IsNull()) {
        return shape;
    }
    // Without triangulations: they are the redraw's, and the work doesn't read them
    std::stringstream stream(std::ios::in | std::ios::out | std::ios::binary);
    BinTools::Write(shape, stream, false, false, BinTools_FormatVersion_CURRENT);
    TopoDS_Shape copy;
    BinTools::Read(copy, stream);
    return copy;
}

bool isValid(const TopoDS_Shape& shape, const char* what)
{
    PhaseTimer phase(Phase::Check);
    if (shape.IsNull()) {
        return false;
    }
    // A copy: an abandoned check reads nothing the document changes
    const TopoDS_Shape copy = exactCopy(shape);
    auto valid = std::make_shared<bool>(false);
    run(what, [copy, valid](const Message_ProgressRange& /*range*/) { *valid = checkValid(copy); });
    return *valid;
}

namespace
{
// A face checked by parts from this many wires on: below it OCCT's check of the whole face is as
// fast (a pocket's floor of 97 wires: 0.07 s whole, 0.4 s by single holes, kernel-9's profile)
constexpr int manyWires = 300;
// Holes checked together with the outer wire in one part: OCCT compares each two of them, so a
// batch checks more pairs than the boxes ask for, and the outer wire once per batch
constexpr std::size_t holesPerPart = 30;

int wireCount(const TopoDS_Face& face)
{
    int count = 0;
    for (TopoDS_Iterator it(face); it.More(); it.Next()) {
        ++count;
    }
    return count;
}

// Whether a face is checked by parts: many wires, every one a wire, on a surface that is neither
// periodic nor closed (no seams: the outer wire is one loop), without natural restriction
bool plainWires(const TopoDS_Face& face)
{
    if (BRep_Tool::NaturalRestriction(face)) {
        return false;
    }
    for (TopoDS_Iterator it(face); it.More(); it.Next()) {
        if (it.Value().ShapeType() != TopAbs_WIRE) {
            return false;
        }
    }
    const Handle(Geom_Surface) surface = BRep_Tool::Surface(face);
    return !surface.IsNull() && !surface->IsUPeriodic() && !surface->IsVPeriodic()
        && !surface->IsUClosed() && !surface->IsVClosed();
}

bool byParts(const TopoDS_Face& face)
{
    return wireCount(face) >= manyWires && plainWires(face);
}

// Every wire of the face holds edges only, and every edge vertices only: what the check by
// edges walks (a vertex set in a wire, or a wire in a wire, has checks of its own in OCCT)
bool plainEdges(const TopoDS_Face& face)
{
    for (TopoDS_Iterator wire(face); wire.More(); wire.Next()) {
        for (TopoDS_Iterator edge(wire.Value()); edge.More(); edge.Next()) {
            if (edge.Value().ShapeType() != TopAbs_EDGE) {
                return false;
            }
            for (TopoDS_Iterator vertex(edge.Value()); vertex.More(); vertex.Next()) {
                if (vertex.Value().ShapeType() != TopAbs_VERTEX) {
                    return false;
                }
            }
        }
    }
    return true;
}

// A face checked edge by edge from this many edges on (ops#796). BRepCheck_Analyzer checks each
// vertex and each edge of a face "in the face", and each such check first walks the whole face
// to find its vertex or edge: edges squared for one face. A logo's outlines of 3600 segments on
// one side of a box took 10 s a check, and every feature after them paid it again (the designed
// model: two such Pockets and their pattern 26 s, 64 s and 126 s)
constexpr int manyEdges = 200;

// FREECAD_CH_CHECK_BY_EDGES: "off" checks such a face whole, as before; "verify" checks it both
// ways, reports a difference and returns the whole check's answer; "verify-all" does so for a
// face of any number of edges (the test suites' shapes have few)
std::string byEdgesMode()
{
#ifdef _MSC_VER
    char* value = nullptr;
    std::size_t size = 0;
    if (_dupenv_s(&value, &size, "FREECAD_CH_CHECK_BY_EDGES") != 0 || !value) {
        return {};
    }
    std::string text(value);
    std::free(value);
    return text;
#else
    const char* value = std::getenv("FREECAD_CH_CHECK_BY_EDGES");
    return value ? std::string(value) : std::string();
#endif
}

// Whether a face is checked edge by edge: many edges, on the faces byParts() takes (no seams)
bool byEdges(const TopoDS_Face& face)
{
    static const std::string mode = byEdgesMode();
    if (mode == "off") {
        return false;
    }
    const int enough = mode == "verify-all" ? 1 : manyEdges;
    int count = 0;
    for (TopExp_Explorer it(face, TopAbs_EDGE); it.More() && count < enough; it.Next()) {
        ++count;
    }
    return count >= enough && plainWires(face) && plainEdges(face);
}

// A shape's own status, as BRepCheck_Analyzer::IsValid() reads it: the first one
bool ownStatusOk(const Handle(BRepCheck_Result)& result)
{
    const auto& list = result->Status();
    return list.IsEmpty() || list.First() == BRepCheck_NoError;
}

// A shape's status in a context, as BRepCheck_Analyzer::ValidSub() reads it: every one
bool statusOkIn(const Handle(BRepCheck_Result)& result, const TopoDS_Shape& context)
{
    if (!result->IsStatusOnShape(context)) {
        return true;
    }
    for (const BRepCheck_Status status : result->StatusOnShape(context)) {
        if (status != BRepCheck_NoError) {
            return false;
        }
    }
    return true;
}

// Reading the sub-shapes of one kind as BRepCheck_Analyzer::ValidSub() does. The analyzer keeps
// one result for each sub-shape with its orientation, and checks a sub-shape in a context once,
// on the result of its first occurrence. ValidSub() walks the occurrences and stops, with no
// error, at the first one whose own result has no status for the context: an occurrence of a
// shape met before with another orientation. What it reads is the occurrences before that one
class ReadAsValidSub
{
public:
    // Whether this occurrence's status in the context is read; false from the stop on
    bool reads(const TopoDS_Shape& occurrence)
    {
        if (stopped) {
            return false;
        }
        const int before = first.Extent();
        const int index = first.Add(occurrence);
        if (index > before || first(index).IsEqual(occurrence)) {
            return true;
        }
        stopped = true;
        return false;
    }

private:
    TopTools_IndexedMapOfShape first;
    bool stopped {false};
};

// BRepCheck_Analyzer(face).IsValid(), check for check (OCCT 8.0.1's BRepCheck_Analyzer.cxx, the
// EDGE and FACE cases of its task, IsValid() and ValidSub()), with one change: a vertex or an
// edge is checked "in the face" on a copy of the face that holds this edge alone. Those two
// checks (BRepCheck_Vertex::InContext, BRepCheck_Edge::InContext) read the vertex or the edge
// and the face's surface, locations and tolerance, nothing else of the face, once they have
// found their shape in it; the copy has the same surface, locations, tolerance and orientation.
// The wires' checks and the face's own are made on the face itself, as the analyzer makes them.
// An OCCT exception is the analyzer's CheckFail: invalid. For a face byEdges() takes
bool faceValidByEdges(const TopoDS_Face& face)
{
    try {
        OCC_CATCH_SIGNALS
        Handle(BRepCheck_Face) faceCheck = new BRepCheck_Face(face);
        if (!ownStatusOk(faceCheck)) {
            return false;
        }
        BRep_Builder builder;
        // The copy of the face with one edge alone
        auto partOf = [&builder, &face](const TopoDS_Shape& edge) {
            TopoDS_Wire wire;
            builder.MakeWire(wire);
            builder.Add(wire, edge);
            TopoDS_Face part = TopoDS::Face(face.EmptyCopied());
            builder.Add(part, wire);
            return part;
        };
        // The vertices in the face: those ValidSub(face, VERTEX) reads
        ReadAsValidSub faceVertices;
        TopTools_MapOfShape verticesDone;
        for (TopExp_Explorer edge(face, TopAbs_EDGE); edge.More(); edge.Next()) {
            bool more = true;
            const TopoDS_Face part = partOf(edge.Current());
            for (TopExp_Explorer it(edge.Current(), TopAbs_VERTEX); it.More(); it.Next()) {
                more = faceVertices.reads(it.Current());
                if (!more) {
                    break;
                }
                if (!verticesDone.Add(it.Current())) {
                    continue;
                }
                Handle(BRepCheck_Vertex) check = new BRepCheck_Vertex(TopoDS::Vertex(it.Current()));
                check->InContext(part);
                if (!statusOkIn(check, part)) {
                    return false;
                }
            }
            if (!more) {
                break;
            }
        }
        // The edges: each one's own status and its vertices in it, as IsValid() reads them going
        // down the face; in the face, every status up to ValidSub(face, EDGE)'s stop, and after
        // it the four that make the analyzer's task call the face unorientable
        ReadAsValidSub faceEdges;
        TopTools_MapOfShape edgesDone;
        for (TopExp_Explorer it(face, TopAbs_EDGE); it.More(); it.Next()) {
            const bool read = faceEdges.reads(it.Current());
            if (!edgesDone.Add(it.Current())) {
                continue;
            }
            const TopoDS_Edge& edge = TopoDS::Edge(it.Current());
            Handle(BRepCheck_Edge) edgeCheck = new BRepCheck_Edge(edge);
            const BRepCheck_Status polygon = edgeCheck->CheckPolygonOnTriangulation(edge);
            if (polygon != BRepCheck_NoError) {
                edgeCheck->SetStatus(polygon);
            }
            ReadAsValidSub edgeVertices;
            TopTools_MapOfShape done;
            for (TopExp_Explorer vertex(edge, TopAbs_VERTEX); vertex.More(); vertex.Next()) {
                if (!edgeVertices.reads(vertex.Current())) {
                    break;
                }
                if (!done.Add(vertex.Current())) {
                    continue;
                }
                Handle(BRepCheck_Vertex) check
                    = new BRepCheck_Vertex(TopoDS::Vertex(vertex.Current()));
                check->InContext(edge);
                if (!ownStatusOk(check) || !statusOkIn(check, edge)) {
                    return false;
                }
            }
            const TopoDS_Face part = partOf(edge);
            edgeCheck->InContext(part);
            if (!ownStatusOk(edgeCheck)) {
                return false;
            }
            if (!edgeCheck->IsStatusOnShape(part)) {
                continue;
            }
            for (const BRepCheck_Status status : edgeCheck->StatusOnShape(part)) {
                const bool stopsWires = status == BRepCheck_NoCurveOnSurface
                    || status == BRepCheck_InvalidCurveOnSurface || status == BRepCheck_InvalidRange
                    || status == BRepCheck_InvalidCurveOnClosedSurface;
                if (stopsWires || (read && status != BRepCheck_NoError)) {
                    return false;
                }
            }
        }
        for (TopoDS_Iterator it(face); it.More(); it.Next()) {
            Handle(BRepCheck_Wire) wireCheck = new BRepCheck_Wire(TopoDS::Wire(it.Value()));
            wireCheck->InContext(face);
            if (!statusOkIn(wireCheck, face) || !ownStatusOk(wireCheck)) {
                return false;
            }
        }
        faceCheck->OrientationOfWires(Standard_True);
        return ownStatusOk(faceCheck);
    }
    catch (const Standard_Failure&) {
        return false;
    }
}

// A face, or a part of one, checked whole: edge by edge where it has many edges
bool wholeFaceValid(const TopoDS_Face& face)
{
    if (!byEdges(face)) {
        return BRepCheck_Analyzer(face).IsValid() == Standard_True;
    }
    static const bool verify = byEdgesMode().starts_with("verify");
    const bool fast = faceValidByEdges(face);
    if (!verify) {
        return fast;
    }
    const bool whole = BRepCheck_Analyzer(face).IsValid() == Standard_True;
    if (fast != whole) {
        Base::Console().error(
            "check by edges: %s where BRepCheck_Analyzer finds the face %s\n",
            fast ? "valid" : "invalid",
            whole ? "valid" : "invalid"
        );
    }
    return whole;
}

// The face with only these wires: the same surface, location, tolerance and orientation, so the
// wires' edges find their curves on it as on the face
bool partValid(const TopoDS_Face& face, std::initializer_list<const TopoDS_Shape*> wires)
{
    TopoDS_Face part = TopoDS::Face(face.EmptyCopied());
    BRep_Builder builder;
    for (const TopoDS_Shape* wire : wires) {
        builder.Add(part, *wire);
    }
    return wholeFaceValid(part);
}

// FREECAD_CH_CHECK_PCURVES: "off" checks the face's parts on its own edges, "verify" both ways
// (ops#1303, notes/boolean-040-speed-1303.md 2g)
std::string pcurvesMode()
{
    static const std::string mode = [] {
#ifdef _MSC_VER
        char* value = nullptr;
        std::size_t size = 0;
        if (_dupenv_s(&value, &size, "FREECAD_CH_CHECK_PCURVES") != 0 || !value) {
            return std::string();
        }
        std::string text(value);
        std::free(value);
        return text;
#else
        const char* value = std::getenv("FREECAD_CH_CHECK_PCURVES");
        return value ? std::string(value) : std::string();
#endif
    }();
    return mode;
}

// A TShape's state bits, for a copy of it
void copyState(const TopoDS_TShape& from, TopoDS_TShape& to)
{
    to.Checked(from.Checked());
    to.Orientable(from.Orientable());
    to.Closed(from.Closed());
    to.Infinite(from.Infinite());
    to.Convex(from.Convex());
}

// A private copy of a planar face for its check by parts (ops#1303, notes/boolean-040-speed-1303.md
// 2g). Its wires and edges are new TShapes with the same contents: each edge's tolerance, flags and
// every curve representation (polygons too) in order, the face's own vertices, the same children in
// the same order, locations and orientations; an edge two wires share stays one edge. Then each
// edge occurrence without a curve on the plane gets the one BRep_Tool::CurveOnPlane builds, stored,
// so that the parts do not project it again at every read; not when one of its vertices is further
// than half its tolerance from that curve's end on the plane, a check the vertex in the face's
// context runs only on a stored curve. The face, its edges and vertices are only read. Null when the
// face is not one to copy. The edges stored and kept are counted under the caller's names
TopoDS_Face planeCurvesCopy(const TopoDS_Face& face, const char* storedName, const char* keptName)
{
    if (!BRep_Tool::Surface(face)->IsKind(STANDARD_TYPE(Geom_Plane))) {
        return {};
    }
    BRep_Builder builder;
    auto bare = [](TopoDS_Shape shape) {
        shape.Location(TopLoc_Location());
        shape.Orientation(TopAbs_FORWARD);
        return shape;
    };
    TopoDS_Face work = TopoDS::Face(face.EmptyCopied());
    TopoDS_Shape workBare = bare(work);
    std::unordered_map<const TopoDS_TShape*, Handle(TopoDS_TShape)> copies;
    std::unordered_set<const TopoDS_TShape*> wiresSeen;
    for (TopoDS_Iterator wires(face, false, false); wires.More(); wires.Next()) {
        const TopoDS_Shape& wire = wires.Value();
        // a wire used twice would become two wires in the copy: such a face is checked as it is
        if (wire.ShapeType() != TopAbs_WIRE || !wiresSeen.insert(wire.TShape().get()).second) {
            return {};
        }
        TopoDS_Shape wireCopy = wire;
        wireCopy.TShape(wire.TShape()->EmptyCopy());
        copyState(*wire.TShape(), *wireCopy.TShape());
        TopoDS_Shape wireBare = bare(wireCopy);
        for (TopoDS_Iterator edges(wire, false, false); edges.More(); edges.Next()) {
            const TopoDS_Shape& edge = edges.Value();
            const Handle(BRep_TEdge) from = Handle(BRep_TEdge)::DownCast(edge.TShape());
            if (edge.ShapeType() != TopAbs_EDGE || from.IsNull()) {
                return {};
            }
            TopoDS_Shape edgeCopy = edge;
            auto found = copies.find(from.get());
            if (found != copies.end()) {
                edgeCopy.TShape(found->second);
            }
            else {
                Handle(BRep_TEdge) to = new BRep_TEdge();
                to->Tolerance(from->Tolerance());
                to->SameParameter(from->SameParameter());
                to->SameRange(from->SameRange());
                to->Degenerated(from->Degenerated());
                for (const auto& curve : from->Curves()) {
                    to->ChangeCurves().Append(curve->Copy());
                }
                copyState(*from, *to);
                edgeCopy.TShape(to);
                TopoDS_Shape edgeBare = bare(edgeCopy);
                for (TopoDS_Iterator vertices(edge, false, false); vertices.More(); vertices.Next()) {
                    builder.Add(edgeBare, vertices.Value());
                }
                copies.emplace(from.get(), to);
            }
            builder.Add(wireBare, edgeCopy);
        }
        builder.Add(workBare, wireCopy);
    }
    const Handle(Geom_Surface) placed = BRep_Tool::Surface(work);
    long stored = 0;
    long kept = 0;
    for (TopExp_Explorer it(work, TopAbs_EDGE); it.More(); it.Next()) {
        const TopoDS_Edge& edge = TopoDS::Edge(it.Current());
        bool isStored = true;
        double first = 0;
        double last = 0;
        const Handle(Geom2d_Curve) curve = BRep_Tool::CurveOnSurface(edge, work, first, last, &isStored);
        if (curve.IsNull() || isStored) {
            continue;
        }
        bool withinTolerance = true;
        try {
            for (TopoDS_Iterator vertices(edge); vertices.More() && withinTolerance; vertices.Next()) {
                const TopoDS_Vertex& vertex = TopoDS::Vertex(vertices.Value());
                const gp_Pnt2d uv = curve->Value(BRep_Tool::Parameter(vertex, edge));
                withinTolerance = placed->Value(uv.X(), uv.Y()).Distance(BRep_Tool::Pnt(vertex))
                    <= 0.5 * BRep_Tool::Tolerance(vertex);
            }
        }
        catch (const Standard_Failure&) {
            withinTolerance = false;
        }
        if (!withinTolerance) {
            ++kept;
            continue;
        }
        builder.UpdateEdge(edge, curve, work, BRep_Tool::Tolerance(edge));
        ++stored;
    }
    stepCount(storedName, stored);
    stepCount(keptName, kept);
    return work;
}

bool faceValidByPartsOn(const TopoDS_Face& face, bool oldGrouping);

// The check by parts, on planeCurvesCopy()'s copy unless FREECAD_CH_CHECK_PCURVES is "off"
bool faceValidByParts(const TopoDS_Face& face, bool oldGrouping)
{
    const std::string mode = pcurvesMode();
    if (mode == "off") {
        return faceValidByPartsOn(face, oldGrouping);
    }
    TopoDS_Face work;
    {
        StepTimer timer("check.planeCurves");
        work = planeCurvesCopy(face, "check.planeCurvesStored", "check.planeCurvesKept");
    }
    if (work.IsNull()) {
        return faceValidByPartsOn(face, oldGrouping);
    }
    const bool valid = faceValidByPartsOn(work, oldGrouping);
    if (mode.starts_with("verify")) {
        const bool before = faceValidByPartsOn(face, oldGrouping);
        stepCount("check.planeCurvesVerified", 1);
        if (before != valid) {
            Base::Console().error(
                "check pcurves: %s where the face's own edges find it %s\n",
                valid ? "valid" : "invalid",
                before ? "valid" : "invalid"
            );
        }
        return before;
    }
    return valid;
}

// oldGrouping: the batches and pairs as before ops#1303 (the holes with the outer wire in their
// order, each crossing pair in a part of its own), for FREECAD_CH_CHECK_GROUPING
bool faceValidByPartsOn(const TopoDS_Face& face, bool oldGrouping)
{
    const TopoDS_Wire outer = BRepTools::OuterWire(face);
    if (outer.IsNull()) {
        return wholeFaceValid(face);
    }
    std::vector<TopoDS_Shape> holes;
    for (TopoDS_Iterator it(face); it.More(); it.Next()) {
        if (!it.Value().IsSame(outer)) {
            holes.push_back(it.Value());
        }
    }
    // Two holes whose boxes in the parameters overlap are checked together below (a sweep along
    // u): crossing or nested holes overlap there. The margin, a millionth of the face's span,
    // only adds pairs
    Bnd_Box2d all;
    BRepTools::AddUVBounds(face, all);
    double u0 = 0;
    double v0 = 0;
    double u1 = 0;
    double v1 = 0;
    all.Get(u0, v0, u1, v1);
    const double margin = 1e-6 * std::hypot(u1 - u0, v1 - v0) + 1e-9;
    struct Box
    {
        double u0, v0, u1, v1;
        std::size_t hole;
    };
    std::vector<Box> boxes;
    boxes.reserve(holes.size());
    for (std::size_t k = 0; k < holes.size(); ++k) {
        Bnd_Box2d box;
        BRepTools::AddUVBounds(face, TopoDS::Wire(holes[k]), box);
        if (box.IsVoid()) {
            return wholeFaceValid(face);
        }
        Box b {0, 0, 0, 0, k};
        box.Get(b.u0, b.v0, b.u1, b.v1);
        boxes.push_back({b.u0 - margin, b.v0 - margin, b.u1 + margin, b.v1 + margin, k});
    }
    const bool onPlane = BRepAdaptor_Surface(face, Standard_False).GetType() == GeomAbs_Plane;
    const Handle(Geom_Surface) surface = BRep_Tool::Surface(face);  // located, as the holes
    // On a plane a part may hold a rectangle around its holes as its outer wire, not the face's
    // (ops#1103): wide enough that it never touches a hole, a tenth of the holes' span
    auto rectangle = [&](double bu0, double bv0, double bu1, double bv1) -> TopoDS_Shape {
        const double grow = std::max(0.1 * std::hypot(bu1 - bu0, bv1 - bv0), margin);
        bu0 -= grow;
        bv0 -= grow;
        bu1 += grow;
        bv1 += grow;
        // Counter-clockwise in (u, v): the outer wire of the face's own TShape. BRep_Builder::Add
        // composes a wire with the face's orientation, so a reversed face (a solid's bottom) gets
        // it reversed, or it is stored clockwise and reads as a hole
        BRepLib_MakePolygon polygon(
            surface->Value(bu0, bv0),
            surface->Value(bu1, bv0),
            surface->Value(bu1, bv1),
            surface->Value(bu0, bv1),
            Standard_True
        );
        if (!polygon.IsDone()) {
            return {};
        }
        TopoDS_Shape box = polygon.Wire();
        if (face.Orientation() == TopAbs_REVERSED) {
            box.Reverse();
        }
        return box;
    };
    // Interior holes (ops#1463 C2): on a plane, a hole whose box, grown by its largest tolerance,
    // meets no outer-wire edge's box grown by the edge's, and a point of which classifies strictly
    // inside the outer wire, can neither cross the outer wire (OCCT's wire crossing test reads the
    // pcurves at 1e-10, the tolerances only excuse shared vertices) nor lie outside it (it is
    // connected and doesn't meet it). What a part with the real outer wire adds over a rectangle
    // is only those two, so its batches take a rectangle: a batch of 30 such holes in a 300-edge
    // outline took 0.13-0.16 s with it, 0.016 s without
    std::vector<char> interior(holes.size(), 0);
    if (onPlane && !surface.IsNull()) {
        std::vector<Bnd_Box2d> outerBoxes;
        for (TopoDS_Iterator it(outer); it.More(); it.Next()) {
            if (it.Value().ShapeType() != TopAbs_EDGE) {
                outerBoxes.clear();
                break;
            }
            const TopoDS_Edge& edge = TopoDS::Edge(it.Value());
            Bnd_Box2d box;
            BRepTools::AddUVBounds(face, edge, box);
            if (box.IsVoid()) {
                outerBoxes.clear();
                break;
            }
            double tolerance = BRep_Tool::Tolerance(edge);
            for (TopoDS_Iterator vertex(edge); vertex.More(); vertex.Next()) {
                if (vertex.Value().ShapeType() == TopAbs_VERTEX) {
                    tolerance = std::max(tolerance, BRep_Tool::Tolerance(TopoDS::Vertex(vertex.Value())));
                }
            }
            box.Enlarge(tolerance + margin);
            outerBoxes.push_back(box);
        }
        // As OCCT's ClassifyWires classifies: a forward copy holding the outer wire alone, as the
        // face's own TShape holds it (a reversed face's composed wire would read as a hole)
        const TopoDS_Wire outerForward = BRepTools::OuterWire(TopoDS::Face(face.Oriented(TopAbs_FORWARD)));
        TopoDS_Face outerOnly = TopoDS::Face(face.EmptyCopied());
        outerOnly.Orientation(TopAbs_FORWARD);
        BRep_Builder builder;
        if (!outerForward.IsNull()) {
            builder.Add(outerOnly, outerForward);
        }
        std::unique_ptr<BRepTopAdaptor_FClass2d> classifier;
        if (!outerBoxes.empty() && !outerForward.IsNull()) {
            classifier = std::make_unique<BRepTopAdaptor_FClass2d>(outerOnly, Precision::PConfusion());
            if (classifier->PerformInfinitePoint() != TopAbs_OUT) {
                classifier.reset();
            }
        }
        for (std::size_t k = 0; classifier && k < holes.size(); ++k) {
            const TopoDS_Shape& hole = holes[k];
            if (hole.Orientation() != TopAbs_FORWARD && hole.Orientation() != TopAbs_REVERSED) {
                continue;
            }
            double tolerance = 0.0;
            TopoDS_Edge first;
            bool plain = true;
            for (TopoDS_Iterator edge(hole); edge.More() && plain; edge.Next()) {
                if (edge.Value().ShapeType() != TopAbs_EDGE) {
                    plain = false;
                    break;
                }
                if (first.IsNull()) {
                    first = TopoDS::Edge(edge.Value());
                }
                tolerance = std::max(tolerance, BRep_Tool::Tolerance(TopoDS::Edge(edge.Value())));
                for (TopoDS_Iterator vertex(edge.Value()); vertex.More(); vertex.Next()) {
                    if (vertex.Value().ShapeType() == TopAbs_VERTEX) {
                        tolerance = std::max(tolerance, BRep_Tool::Tolerance(TopoDS::Vertex(vertex.Value())));
                    }
                }
            }
            if (!plain || first.IsNull()) {
                continue;
            }
            Bnd_Box2d box;
            box.Update(boxes[k].u0, boxes[k].v0, boxes[k].u1, boxes[k].v1);
            box.Enlarge(tolerance);
            if (std::ranges::any_of(outerBoxes, [&box](const Bnd_Box2d& edgeBox) {
                    return !box.IsOut(edgeBox);
                })) {
                continue;
            }
            double f = 0;
            double l = 0;
            const Handle(Geom2d_Curve) pcurve = BRep_Tool::CurveOnSurface(first, face, f, l);
            if (pcurve.IsNull()) {
                continue;
            }
            if (classifier->Perform(pcurve->Value(0.5 * (f + l))) == TopAbs_IN) {
                interior[k] = 1;
            }
        }
    }
    // The batches, by position (strips along u, then along v; ties by index), so neighbours share
    // a batch and fewer pairs cross batches: the interior holes, and the others, which keep the
    // outer wire (ops#1303: a refined plate's outline of one closed edge leaves no hole interior,
    // and batches by index left 1.9 crossing pairs a hole where position leaves 0.5). Each hole's
    // batch is recorded for the pairs below
    std::vector<std::size_t> batchOf(holes.size(), 0);
    std::vector<std::vector<std::size_t>> withOuter;
    std::vector<std::vector<std::size_t>> inRectangle;
    {
        std::vector<std::size_t> inner;
        std::vector<std::size_t> rest;
        for (std::size_t k = 0; k < holes.size(); ++k) {
            (interior[k] ? inner : rest).push_back(k);
        }
        // Strips along u, then along v inside a strip, ties by index; then runs of holesPerPart
        auto byPosition = [&boxes](std::vector<std::size_t>& list, std::vector<std::vector<std::size_t>>& batches) {
            if (list.empty()) {
                return;
            }
            // a box that is not finite has no place: in their order (the sort needs an order)
            const bool finite = std::ranges::all_of(list, [&boxes](std::size_t k) {
                return std::isfinite(boxes[k].u0) && std::isfinite(boxes[k].u1)
                    && std::isfinite(boxes[k].v0) && std::isfinite(boxes[k].v1);
            });
            if (!finite) {
                for (std::size_t first = 0; first < list.size(); first += holesPerPart) {
                    batches.emplace_back(
                        list.begin() + static_cast<std::ptrdiff_t>(first),
                        list.begin()
                            + static_cast<std::ptrdiff_t>(std::min(list.size(), first + holesPerPart))
                    );
                }
                return;
            }
            auto centreU = [&boxes](std::size_t k) { return 0.5 * (boxes[k].u0 + boxes[k].u1); };
            auto centreV = [&boxes](std::size_t k) { return 0.5 * (boxes[k].v0 + boxes[k].v1); };
            double lo = centreU(list.front());
            double hi = lo;
            for (std::size_t k : list) {
                lo = std::min(lo, centreU(k));
                hi = std::max(hi, centreU(k));
            }
            const auto strips = static_cast<double>(std::max<std::size_t>(
                1,
                static_cast<std::size_t>(std::ceil(std::sqrt(static_cast<double>(list.size()) / holesPerPart)))
            ));
            const double width = (hi - lo) / strips;
            auto strip = [&](std::size_t k) {
                return width > 0 ? std::min(strips - 1, std::floor((centreU(k) - lo) / width)) : 0.0;
            };
            std::ranges::sort(list, [&](std::size_t a, std::size_t b) {
                const double sa = strip(a);
                const double sb = strip(b);
                if (sa != sb) {
                    return sa < sb;
                }
                if (centreV(a) != centreV(b)) {
                    return centreV(a) < centreV(b);
                }
                return a < b;
            });
            for (std::size_t first = 0; first < list.size(); first += holesPerPart) {
                batches.emplace_back(
                    list.begin() + static_cast<std::ptrdiff_t>(first),
                    list.begin() + static_cast<std::ptrdiff_t>(std::min(list.size(), first + holesPerPart))
                );
                // In the face's order inside a batch: BRepCheck_Analyzer stops reading the edges'
                // statuses of a face at an edge it met before (two holes sharing an edge), so a
                // part must not put such holes before a hole the face has before them
                std::ranges::sort(batches.back());
            }
        };
        if (oldGrouping) {
            for (std::size_t first = 0; first < rest.size(); first += holesPerPart) {
                withOuter.emplace_back(
                    rest.begin() + static_cast<std::ptrdiff_t>(first),
                    rest.begin() + static_cast<std::ptrdiff_t>(std::min(rest.size(), first + holesPerPart))
                );
            }
        }
        else {
            byPosition(rest, withOuter);
        }
        byPosition(inner, inRectangle);
        std::size_t id = 0;
        for (const auto* batches : {&withOuter, &inRectangle}) {
            for (const auto& batch : *batches) {
                for (std::size_t k : batch) {
                    batchOf[k] = id;
                }
                ++id;
            }
        }
        stepCount("check.interiorHoles", static_cast<long>(inner.size()));
    }
    // The batches with the outer wire: the holes' own checks, their orientation, inside the outer
    // wire, and each two holes of a batch. With none, the outer wire alone
    for (const auto& batch : withOuter) {
        TopoDS_Face part = TopoDS::Face(face.EmptyCopied());
        BRep_Builder builder;
        builder.Add(part, outer);
        for (std::size_t k : batch) {
            builder.Add(part, holes[k]);
        }
        if (!wholeFaceValid(part)) {
            return false;
        }
    }
    if (withOuter.empty() && !partValid(face, {&outer})) {
        return false;
    }
    // The interior batches in a rectangle around each: the holes' own checks, their orientation
    // and each two holes of a batch
    for (const auto& batch : inRectangle) {
        double bu0 = boxes[batch.front()].u0;
        double bv0 = boxes[batch.front()].v0;
        double bu1 = boxes[batch.front()].u1;
        double bv1 = boxes[batch.front()].v1;
        for (std::size_t k : batch) {
            bu0 = std::min(bu0, boxes[k].u0);
            bv0 = std::min(bv0, boxes[k].v0);
            bu1 = std::max(bu1, boxes[k].u1);
            bv1 = std::max(bv1, boxes[k].v1);
        }
        TopoDS_Face part = TopoDS::Face(face.EmptyCopied());
        BRep_Builder builder;
        const TopoDS_Shape box = rectangle(bu0, bv0, bu1, bv1);
        builder.Add(part, box.IsNull() ? TopoDS_Shape(outer) : box);
        for (std::size_t k : batch) {
            builder.Add(part, holes[k]);
        }
        if (!wholeFaceValid(part)) {
            return false;
        }
    }
    const std::vector<Box> boxOf = boxes;  // by hole, before the sweep's order
    std::sort(boxes.begin(), boxes.end(), [](const Box& a, const Box& b) { return a.u0 < b.u0; });
    // Two holes of different batches whose boxes overlap are checked together in one more part.
    // On a plane that part holds a rectangle around its holes as its outer wire, not the
    // face's (ops#1103). The part only has to find two holes that cross, touch or nest, which
    // OCCT finds between the holes alone; each hole met the real outer wire in its batch, or was
    // shown clear of it and inside it. The real one was checked again from nothing in every
    // pair's part (its edges projected onto the plane, its classifier): a plate of 900 holes with
    // a 1000-edge outline took 190 s. Other surfaces keep the real outer wire (a rectangle in the
    // parameters is not one there).
    auto groupValid = [&](const std::vector<std::size_t>& group) {
        TopoDS_Shape frame = outer;
        if (onPlane && !surface.IsNull()) {
            double bu0 = boxOf[group.front()].u0;
            double bv0 = boxOf[group.front()].v0;
            double bu1 = boxOf[group.front()].u1;
            double bv1 = boxOf[group.front()].v1;
            for (std::size_t k : group) {
                bu0 = std::min(bu0, boxOf[k].u0);
                bv0 = std::min(bv0, boxOf[k].v0);
                bu1 = std::max(bu1, boxOf[k].u1);
                bv1 = std::max(bv1, boxOf[k].v1);
            }
            const TopoDS_Shape box = rectangle(bu0, bv0, bu1, bv1);
            if (!box.IsNull()) {
                frame = box;
            }
        }
        TopoDS_Face part = TopoDS::Face(face.EmptyCopied());
        BRep_Builder builder;
        builder.Add(part, frame);
        for (std::size_t k : group) {
            builder.Add(part, holes[k]);
        }
        return wholeFaceValid(part);
    };
    // The pairs by their two batches (ops#1303): a part's cost is its holes' own checks, about
    // the same for each hole each time it is in a part, and a hole at a batch's border was in a
    // part of two for each neighbour across it. The pairs between two batches share one part,
    // which checks every two of its holes: more than asked, and two holes that cross, touch or
    // nest make the face invalid whichever part finds them. More holes than a batch may hold:
    // pair by pair
    std::map<std::pair<std::size_t, std::size_t>, std::vector<std::pair<std::size_t, std::size_t>>> crossing;
    for (std::size_t a = 0; a < boxes.size(); ++a) {
        for (std::size_t b = a + 1; b < boxes.size() && boxes[b].u0 <= boxes[a].u1; ++b) {
            const std::size_t first = batchOf[boxes[a].hole];
            const std::size_t second = batchOf[boxes[b].hole];
            if (boxes[b].v0 > boxes[a].v1 || boxes[a].v0 > boxes[b].v1 || first == second) {
                continue;  // apart, or checked together in their batch
            }
            crossing[std::minmax(first, second)].emplace_back(
                std::min(boxes[a].hole, boxes[b].hole),
                std::max(boxes[a].hole, boxes[b].hole)
            );
        }
    }
    long pairs = 0;
    long parts = 0;
    for (auto& [batches, list] : crossing) {
        pairs += static_cast<long>(list.size());
        std::vector<std::size_t> group;
        for (const auto& [first, second] : list) {
            group.push_back(first);
            group.push_back(second);
        }
        std::ranges::sort(group);
        group.erase(std::unique(group.begin(), group.end()), group.end());
        // never in runs of holesPerPart: a pair split over two runs would go unchecked
        if (group.size() <= holesPerPart && !oldGrouping) {
            ++parts;
            if (!groupValid(group)) {
                return false;
            }
            continue;
        }
        std::ranges::sort(list);
        for (const auto& [first, second] : list) {
            ++parts;
            if (!groupValid({first, second})) {
                return false;
            }
        }
    }
    stepCount("check.crossPairs", pairs);
    stepCount("check.crossParts", parts);
    return true;
}

bool statusOk(const Handle(BRepCheck_Result)& result)
{
    const auto& list = result->Status();
    return list.IsEmpty() || list.First() == BRepCheck_NoError;
}
}  // namespace

TopoDS_Face withPlaneCurves(const TopoDS_Face& face, const char* storedName, const char* keptName)
{
    return planeCurvesCopy(face, storedName, keptName);
}

namespace
{
bool checkValidByFaces(const TopoDS_Shape& shape);

// A face checked valid by parts is not checked again while it is the same face (ops#1303): the
// refine's spoiled check and the refined result's check read the same two faces of thousands of
// holes, 28 s each. "The same" is by everything the check reads, as two hashes (FaceState), not
// by an argument about what ran in between: the refine raises and puts back tolerances in place.
struct FaceState
{
    std::uint64_t one {0xcbf29ce484222325ULL};
    std::uint64_t two {0x9ae16a3b2f90404fULL};
    void bytes(const void* data, std::size_t size)
    {
        const auto* byte = static_cast<const unsigned char*>(data);
        for (std::size_t k = 0; k < size; ++k) {
            one = (one ^ byte[k]) * 0x100000001b3ULL;
            two = (two + byte[k] + 0x9e3779b97f4a7c15ULL) * 0xff51afd7ed558ccdULL;
            two ^= two >> 29;
        }
    }
    template<typename T>
    void add(const T& value)
    {
        bytes(&value, sizeof(T));
    }
    void add(const gp_Pnt& point)
    {
        add(point.X());
        add(point.Y());
        add(point.Z());
    }
    void add(const gp_Pnt2d& point)
    {
        add(point.X());
        add(point.Y());
    }
    void add(const TopLoc_Location& location)
    {
        const bool identity = location.IsIdentity();
        add(identity);
        if (!identity) {
            const gp_Trsf& transform = location.Transformation();
            for (int row = 1; row <= 3; ++row) {
                for (int col = 1; col <= 4; ++col) {
                    add(transform.Value(row, col));
                }
            }
        }
    }
    void addShape(const TopoDS_Shape& shape)
    {
        add(shape.ShapeType());
        add(shape.TShape().get());
        add(shape.Orientation());
        add(shape.Location());
        add(shape.Closed());
    }
};

// A curve's whole definition, or false for a kind not read here (the face is then not remembered)
void addAxis(FaceState& state, const gp_Ax1& axis)
{
    state.add(axis.Location());
    state.add(gp_Pnt(axis.Direction().XYZ()));
}
void addAxes(FaceState& state, const gp_Ax2& axes)
{
    state.add(axes.Location());
    state.add(gp_Pnt(axes.Direction().XYZ()));
    state.add(gp_Pnt(axes.XDirection().XYZ()));
    state.add(gp_Pnt(axes.YDirection().XYZ()));
}
void addAxes(FaceState& state, const gp_Ax22d& axes)
{
    state.add(axes.Location());
    state.add(gp_Pnt2d(axes.XDirection().XY()));
    state.add(gp_Pnt2d(axes.YDirection().XY()));
}
template<typename Spline>
void addSpline(FaceState& state, const Spline& spline)
{
    state.add(spline->Degree());
    state.add(spline->IsPeriodic());
    state.add(spline->IsRational());
    state.add(spline->NbPoles());
    state.add(spline->NbKnots());
    for (int k = 1; k <= spline->NbPoles(); ++k) {
        state.add(spline->Pole(k));
        state.add(spline->Weight(k));
    }
    for (int k = 1; k <= spline->NbKnots(); ++k) {
        state.add(spline->Knot(k));
        state.add(spline->Multiplicity(k));
    }
}
bool addCurve(FaceState& state, Handle(Geom_Curve) curve)
{
    for (int depth = 0; depth < 4; ++depth) {
        const Handle(Geom_TrimmedCurve) trimmed = Handle(Geom_TrimmedCurve)::DownCast(curve);
        if (trimmed.IsNull()) {
            break;
        }
        state.add(1);
        state.add(trimmed->FirstParameter());
        state.add(trimmed->LastParameter());
        curve = trimmed->BasisCurve();
    }
    if (const auto line = Handle(Geom_Line)::DownCast(curve); !line.IsNull()) {
        state.add(2);
        addAxis(state, line->Position());
        return true;
    }
    if (const auto circle = Handle(Geom_Circle)::DownCast(curve); !circle.IsNull()) {
        state.add(3);
        addAxes(state, circle->Position());
        state.add(circle->Radius());
        return true;
    }
    if (const auto ellipse = Handle(Geom_Ellipse)::DownCast(curve); !ellipse.IsNull()) {
        state.add(4);
        addAxes(state, ellipse->Position());
        state.add(ellipse->MajorRadius());
        state.add(ellipse->MinorRadius());
        return true;
    }
    if (const auto spline = Handle(Geom_BSplineCurve)::DownCast(curve); !spline.IsNull()) {
        state.add(5);
        addSpline(state, spline);
        return true;
    }
    return false;
}
bool addCurve(FaceState& state, Handle(Geom2d_Curve) curve)
{
    for (int depth = 0; depth < 4; ++depth) {
        const Handle(Geom2d_TrimmedCurve) trimmed = Handle(Geom2d_TrimmedCurve)::DownCast(curve);
        if (trimmed.IsNull()) {
            break;
        }
        state.add(1);
        state.add(trimmed->FirstParameter());
        state.add(trimmed->LastParameter());
        curve = trimmed->BasisCurve();
    }
    if (const auto line = Handle(Geom2d_Line)::DownCast(curve); !line.IsNull()) {
        state.add(2);
        state.add(line->Location());
        state.add(gp_Pnt2d(line->Direction().XY()));
        return true;
    }
    if (const auto circle = Handle(Geom2d_Circle)::DownCast(curve); !circle.IsNull()) {
        state.add(3);
        addAxes(state, circle->Position());
        state.add(circle->Radius());
        return true;
    }
    if (const auto ellipse = Handle(Geom2d_Ellipse)::DownCast(curve); !ellipse.IsNull()) {
        state.add(4);
        addAxes(state, ellipse->Position());
        state.add(ellipse->MajorRadius());
        state.add(ellipse->MinorRadius());
        return true;
    }
    if (const auto spline = Handle(Geom2d_BSplineCurve)::DownCast(curve); !spline.IsNull()) {
        state.add(5);
        addSpline(state, spline);
        return true;
    }
    return false;
}

// The state of a by-parts face on a plane, or false where it is not one this reads whole: another
// surface, a mesh or a polygon (the edge check reads them), a wire or an edge that holds anything
// else, a vertex with a stored parameter, a curve that is not a line, circle, ellipse or B-spline
// (trimmed or not: those are read whole, so one changed in place differs)
bool faceState(const TopoDS_Face& face, FaceState& state)
{
    try {
        const Handle(BRep_TFace) tface = Handle(BRep_TFace)::DownCast(face.TShape());
        if (tface.IsNull() || !tface->Triangulation().IsNull()) {
            return false;
        }
        const Handle(Geom_Plane) plane = Handle(Geom_Plane)::DownCast(tface->Surface());
        if (plane.IsNull()) {
            return false;
        }
        state.addShape(face);
        state.add(tface->Location());
        state.add(tface->Tolerance());
        state.add(tface->NaturalRestriction());
        const gp_Ax3& position = plane->Position();
        state.add(position.Location());
        state.add(gp_Pnt(position.XDirection().XYZ()));
        state.add(gp_Pnt(position.YDirection().XYZ()));
        state.add(gp_Pnt(position.Direction().XYZ()));
        for (TopoDS_Iterator wire(face); wire.More(); wire.Next()) {
            if (wire.Value().ShapeType() != TopAbs_WIRE) {
                return false;
            }
            state.addShape(wire.Value());
            for (TopoDS_Iterator edge(wire.Value()); edge.More(); edge.Next()) {
                const Handle(BRep_TEdge) tedge = Handle(BRep_TEdge)::DownCast(edge.Value().TShape());
                if (edge.Value().ShapeType() != TopAbs_EDGE || tedge.IsNull()) {
                    return false;
                }
                state.addShape(edge.Value());
                state.add(tedge->Tolerance());
                state.add(tedge->SameParameter());
                state.add(tedge->SameRange());
                state.add(tedge->Degenerated());
                state.add(tedge->Curves().Extent());
                for (const Handle(BRep_CurveRepresentation)& curve : tedge->Curves()) {
                    if (curve->IsPolygon3D() || curve->IsPolygonOnTriangulation()
                        || curve->IsPolygonOnSurface()) {
                        return false;
                    }
                    const bool is3d = curve->IsCurve3D();
                    const bool onSurface = curve->IsCurveOnSurface();
                    const bool onClosed = curve->IsCurveOnClosedSurface();
                    state.add(is3d);
                    state.add(onSurface);
                    state.add(onClosed);
                    state.add(curve->IsRegularity());
                    state.add(curve->Location());
                    const Handle(BRep_GCurve) ranged = Handle(BRep_GCurve)::DownCast(curve);
                    if (ranged.IsNull()) {
                        continue;
                    }
                    const double first = ranged->First();
                    const double last = ranged->Last();
                    if (Precision::IsInfinite(first) || Precision::IsInfinite(last)) {
                        return false;
                    }
                    state.add(first);
                    state.add(last);
                    if (is3d) {
                        const Handle(Geom_Curve)& curve3d = curve->Curve3D();
                        state.add(curve3d.IsNull());
                        if (!curve3d.IsNull() && !addCurve(state, curve3d)) {
                            return false;
                        }
                    }
                    if (onSurface) {
                        state.add(curve->Surface().get());
                        state.add(curve->Surface() == tface->Surface());
                        for (const Handle(Geom2d_Curve)& pcurve :
                             {curve->PCurve(), onClosed ? curve->PCurve2() : Handle(Geom2d_Curve)()}) {
                            state.add(pcurve.IsNull());
                            if (!pcurve.IsNull() && !addCurve(state, pcurve)) {
                                return false;
                            }
                        }
                    }
                }
                for (TopoDS_Iterator vertex(edge.Value()); vertex.More(); vertex.Next()) {
                    const Handle(BRep_TVertex) tvertex
                        = Handle(BRep_TVertex)::DownCast(vertex.Value().TShape());
                    if (vertex.Value().ShapeType() != TopAbs_VERTEX || tvertex.IsNull()) {
                        return false;
                    }
                    state.addShape(vertex.Value());
                    state.add(tvertex->Tolerance());
                    state.add(tvertex->Pnt());
                    if (!tvertex->Points().IsEmpty()) {
                        return false;  // the vertex check reads them
                    }
                }
            }
        }
        return true;
    }
    catch (const Standard_Failure&) {
        return false;
    }
}

struct RememberedFace
{
    TopoDS_Shape face;  // keeps the TShapes, so no address in the state is reused
    std::uint64_t one {0};
    std::uint64_t two {0};
};
std::mutex& rememberedMutex()
{
    static std::mutex mutex;
    return mutex;
}
std::unordered_multimap<const TopoDS_TShape*, RememberedFace>& rememberedFaces()
{
    static std::unordered_multimap<const TopoDS_TShape*, RememberedFace> faces;
    return faces;
}

// FREECAD_CH_CHECKED_FACES=off: every face is checked each time, as before
bool rememberOff()
{
    static const bool off = [] {
#ifdef _MSC_VER
        char* value = nullptr;
        std::size_t size = 0;
        if (_dupenv_s(&value, &size, "FREECAD_CH_CHECKED_FACES") != 0 || !value) {
            return false;
        }
        const bool isOff = std::string(value) == "off";
        std::free(value);
        return isOff;
#else
        const char* value = std::getenv("FREECAD_CH_CHECKED_FACES");
        return value && std::string(value) == "off";
#endif
    }();
    return off;
}

// FREECAD_CH_CHECK_GROUPING: "old" batches and pairs as before ops#1303; "verify" both ways,
// logging each face they disagree on (and remembers nothing)
std::string groupingMode()
{
    static const std::string mode = [] {
#ifdef _MSC_VER
        char* value = nullptr;
        std::size_t size = 0;
        if (_dupenv_s(&value, &size, "FREECAD_CH_CHECK_GROUPING") != 0 || !value) {
            return std::string();
        }
        std::string text(value);
        std::free(value);
        return text;
#else
        const char* value = std::getenv("FREECAD_CH_CHECK_GROUPING");
        return value ? std::string(value) : std::string();
#endif
    }();
    return mode;
}

/// faceValidByParts(), or its verdict "valid" for this face in this state earlier in the recompute
bool partsFaceValid(const TopoDS_Face& face)
{
    const std::string grouping = groupingMode();
    if (grouping == "verify") {
        const bool before = faceValidByParts(face, true);
        const bool now = faceValidByParts(face, false);
        stepCount("check.groupingVerified", 1);
        if (before != now) {
            Base::Console().error(
                "check grouping: %s where the grouping before ops#1303 finds the face %s\n",
                now ? "valid" : "invalid",
                before ? "valid" : "invalid"
            );
        }
        return before;
    }
    const bool oldGrouping = grouping == "old";
    FaceState state;
    const bool known = !oldGrouping && openValidFacesScopes.load() > 0 && !rememberOff()
        && faceState(face, state);
    if (known) {
        std::lock_guard<std::mutex> lock(rememberedMutex());
        auto range = rememberedFaces().equal_range(face.TShape().get());
        for (auto it = range.first; it != range.second; ++it) {
            if (it->second.one == state.one && it->second.two == state.two) {
                stepCount("check.facesRemembered", 1);
                return true;
            }
        }
    }
    const bool valid = faceValidByParts(face, oldGrouping);
    if (valid && known) {
        // the same state after the check as before it (a worker left behind by a stopped
        // recompute may read a face while its owner changes it)
        FaceState after;
        if (faceState(face, after) && after.one == state.one && after.two == state.two) {
            std::lock_guard<std::mutex> lock(rememberedMutex());
            if (openValidFacesScopes.load() > 0) {
                rememberedFaces().emplace(face.TShape().get(), RememberedFace {face, state.one, state.two});
            }
        }
    }
    return valid;
}
}

namespace
{
void forgetRememberedFaces()
{
    std::lock_guard<std::mutex> lock(rememberedMutex());
    rememberedFaces().clear();
}
}

bool checkValid(const TopoDS_Shape& shape)
{
    PhaseTimer phase(Phase::Check);
    if (shape.IsNull()) {
        return false;
    }
    // FREECAD_CH_CHECK_BY_EDGES=verify, verify-all: the whole shape both ways too
    static const bool verify = byEdgesMode().starts_with("verify");
    if (!verify) {
        return checkValidByFaces(shape);
    }
    const bool byFaces = checkValidByFaces(shape);
    const bool whole = BRepCheck_Analyzer(shape).IsValid() == Standard_True;
    if (byFaces != whole) {
        Base::Console().error(
            "check by faces: %s where BRepCheck_Analyzer finds the shape %s\n",
            byFaces ? "valid" : "invalid",
            whole ? "valid" : "invalid"
        );
    }
    return whole;
}

namespace
{
bool checkValidByFaces(const TopoDS_Shape& shape)
{
    // By parts only for solids (alone or in compounds) with a face that has many wires, every
    // face in a shell and every shell in a solid; anything else as BRepCheck_Analyzer checks it
    bool anyByParts = false;
    for (TopExp_Explorer it(shape, TopAbs_FACE); it.More() && !anyByParts; it.Next()) {
        const TopoDS_Face& face = TopoDS::Face(it.Current());
        anyByParts = byParts(face) || byEdges(face);
    }
    const bool solidsOnly = TopExp_Explorer(shape, TopAbs_SHELL, TopAbs_SOLID).More() == Standard_False
        && TopExp_Explorer(shape, TopAbs_FACE, TopAbs_SHELL).More() == Standard_False
        && TopExp_Explorer(shape, TopAbs_EDGE, TopAbs_FACE).More() == Standard_False
        && TopExp_Explorer(shape, TopAbs_VERTEX, TopAbs_EDGE).More() == Standard_False;
    const bool oneFace = shape.ShapeType() == TopAbs_FACE;
    if (!anyByParts || !(solidsOnly || oneFace)) {
        return BRepCheck_Analyzer(shape).IsValid() == Standard_True;
    }
    if (oneFace) {
        return byParts(TopoDS::Face(shape)) ? partsFaceValid(TopoDS::Face(shape))
                                            : wholeFaceValid(TopoDS::Face(shape));
    }
    // Each face once (shared faces too), as the analyzer checks each sub-shape once
    TopTools_IndexedMapOfShape faces;
    TopExp::MapShapes(shape, TopAbs_FACE, faces);
    for (int k = 1; k <= faces.Extent(); ++k) {
        const TopoDS_Face& face = TopoDS::Face(faces(k));
        const bool valid = byParts(face) ? partsFaceValid(face) : wholeFaceValid(face);
        if (!valid) {
            return false;
        }
    }
    for (TopExp_Explorer solid(shape, TopAbs_SOLID); solid.More(); solid.Next()) {
        Handle(BRepCheck_Solid) solidCheck = new BRepCheck_Solid(TopoDS::Solid(solid.Current()));
        if (!statusOk(solidCheck)) {
            return false;
        }
        for (TopExp_Explorer it(solid.Current(), TopAbs_SHELL); it.More(); it.Next()) {
            Handle(BRepCheck_Shell) shell = new BRepCheck_Shell(TopoDS::Shell(it.Current()));
            if (!statusOk(shell) || shell->Closed() != BRepCheck_NoError
                || !orientedConsistently(*shell, TopoDS::Shell(it.Current()))) {
                return false;
            }
        }
    }
    return true;
}

}  // namespace

namespace
{
std::string fastOrientationMode()
{
#ifdef _MSC_VER
    char* value = nullptr;
    std::size_t size = 0;
    if (_dupenv_s(&value, &size, "FREECAD_CH_FAST_ORIENTATION") != 0 || !value) {
        return {};
    }
    std::string text(value);
    std::free(value);
    return text;
#else
    const char* value = std::getenv("FREECAD_CH_FAST_ORIENTATION");
    return value ? std::string(value) : std::string();
#endif
}

// True only where BRepCheck_Shell::Orientation() finds no error: it takes the faces as the shell's
// explorer gives them (keyed without orientation: a face twice is RedundantFace), and for each edge
// that isn't degenerated the faces that use it; with two faces, the edge's first use in each, an
// error where they agree; with one face (once, or twice as a seam) nothing; three or more uses are
// left to OCCT, as are unoriented faces and uses (which its edge map leaves out)
bool fastOriented(const TopoDS_Shell& shell)
{
    struct Use
    {
        int face {0};
        TopAbs_Orientation orientation {TopAbs_FORWARD};
    };
    struct Uses
    {
        int count {0};
        Use use[2];
    };
    TopTools_IndexedMapOfShape faces;
    TopTools_IndexedMapOfShape edges;
    std::vector<Uses> uses;
    for (TopExp_Explorer f(shell, TopAbs_FACE); f.More(); f.Next()) {
        const TopoDS_Shape& face = f.Current();
        if (face.Orientation() != TopAbs_FORWARD && face.Orientation() != TopAbs_REVERSED) {
            return false;
        }
        if (faces.Contains(face)) {
            return false;
        }
        const int faceIndex = faces.Add(face);
        for (TopExp_Explorer e(face, TopAbs_EDGE); e.More(); e.Next()) {
            const TopoDS_Shape& edge = e.Current();
            if (edge.Orientation() != TopAbs_FORWARD && edge.Orientation() != TopAbs_REVERSED) {
                return false;
            }
            const int k = edges.Add(edge);
            if (static_cast<std::size_t>(k) > uses.size()) {
                uses.resize(k);
            }
            Uses& u = uses[k - 1];
            if (u.count == 2) {
                return false;
            }
            u.use[u.count++] = {faceIndex, edge.Orientation()};
        }
    }
    for (int k = 1; k <= edges.Extent(); ++k) {
        const Uses& u = uses[k - 1];
        if (u.count < 2 || u.use[0].face == u.use[1].face) {
            continue;
        }
        if (BRep_Tool::Degenerated(TopoDS::Edge(edges(k)))) {
            continue;
        }
        if (u.use[0].orientation == u.use[1].orientation) {
            return false;
        }
    }
    return true;
}
}  // namespace

bool orientedConsistently(BRepCheck_Shell& check, const TopoDS_Shell& shell)
{
    const std::string mode = fastOrientationMode();
    if (mode == "off") {
        return check.Orientation() == BRepCheck_NoError;
    }
    const bool fast = fastOriented(shell);
    if (mode != "verify") {
        return fast || check.Orientation() == BRepCheck_NoError;
    }
    const bool occt = check.Orientation() == BRepCheck_NoError;
    if (fast && !occt) {
        Base::Console().error("fast orientation: true where BRepCheck_Shell finds an error\n");
    }
    return occt;
}


namespace
{
std::string narrowCheckMode()
{
#ifdef _MSC_VER
    char* value = nullptr;
    std::size_t size = 0;
    if (_dupenv_s(&value, &size, "FREECAD_CH_NARROW_CHECK") != 0 || !value) {
        return {};
    }
    std::string text(value);
    std::free(value);
    return text;
#else
    const char* value = std::getenv("FREECAD_CH_NARROW_CHECK");
    return value ? std::string(value) : std::string();
#endif
}

bool solidsOnly(const TopoDS_Shape& shape)
{
    return TopExp_Explorer(shape, TopAbs_SHELL, TopAbs_SOLID).More() == Standard_False
        && TopExp_Explorer(shape, TopAbs_FACE, TopAbs_SHELL).More() == Standard_False
        && TopExp_Explorer(shape, TopAbs_EDGE, TopAbs_FACE).More() == Standard_False
        && TopExp_Explorer(shape, TopAbs_VERTEX, TopAbs_EDGE).More() == Standard_False
        && TopExp_Explorer(shape, TopAbs_SOLID).More() == Standard_True;
}

bool narrowValid(const TopoDS_Shape& shape, const TopoDS_Shape& base, bool facesChecked)
{
    if (base.IsNull() || !solidsOnly(shape)) {
        return facesChecked || checkValid(shape);
    }
    // The base's faces as its explorer gives them: with their orientation and transform
    TopTools_MapOfOrientedShape kept;
    for (TopExp_Explorer it(base, TopAbs_FACE); it.More(); it.Next()) {
        kept.Add(it.Current());
    }
    // Each face once (shared faces too), as the analyzer checks each sub-shape once
    TopTools_IndexedMapOfShape faces;
    TopExp::MapShapes(shape, TopAbs_FACE, faces);
    std::vector<char> check(faces.Extent() + 1, 0);
    std::vector<int> changed;
    for (TopExp_Explorer it(shape, TopAbs_FACE); it.More(); it.Next()) {
        if (!kept.Contains(it.Current())) {
            const int k = faces.FindIndex(it.Current());
            if (!check[k]) {
                check[k] = 1;
                changed.push_back(k);
            }
        }
    }
    // Their neighbours: every face with a vertex of a changed face (those with an edge of it too)
    if (!changed.empty() && !facesChecked) {
        TopTools_IndexedDataMapOfShapeListOfShape vertexFaces;
        TopExp::MapShapesAndAncestors(shape, TopAbs_VERTEX, TopAbs_FACE, vertexFaces);
        for (const int k : changed) {
            TopTools_IndexedMapOfShape vertices;
            TopExp::MapShapes(faces(k), TopAbs_VERTEX, vertices);
            for (int v = 1; v <= vertices.Extent(); ++v) {
                const int index = vertexFaces.FindIndex(vertices(v));
                if (index == 0) {
                    continue;
                }
                for (const auto& face : vertexFaces(index)) {
                    check[faces.FindIndex(face)] = 1;
                }
            }
        }
    }
    for (int k = 1; k <= faces.Extent() && !facesChecked; ++k) {
        if (!check[k]) {
            continue;
        }
        const TopoDS_Face& face = TopoDS::Face(faces(k));
        const bool valid = byParts(face) ? partsFaceValid(face) : wholeFaceValid(face);
        if (!valid) {
            return false;
        }
    }
    for (TopExp_Explorer solid(shape, TopAbs_SOLID); solid.More(); solid.Next()) {
        Handle(BRepCheck_Solid) solidCheck = new BRepCheck_Solid(TopoDS::Solid(solid.Current()));
        if (!statusOk(solidCheck)) {
            return false;
        }
        for (TopExp_Explorer it(solid.Current(), TopAbs_SHELL); it.More(); it.Next()) {
            Handle(BRepCheck_Shell) shell = new BRepCheck_Shell(TopoDS::Shell(it.Current()));
            if (!statusOk(shell) || shell->Closed() != BRepCheck_NoError
                || !orientedConsistently(*shell, TopoDS::Shell(it.Current()))) {
                return false;
            }
        }
    }
    return true;
}
}  // namespace

bool checkValidChanged(const TopoDS_Shape& shape, const TopoDS_Shape& base, bool facesChecked)
{
    if (shape.IsNull()) {
        return false;
    }
    const std::string mode = narrowCheckMode();
    if (mode == "off") {
        return BRepCheck_Analyzer(shape).IsValid() == Standard_True;
    }
    if (mode != "verify") {
        return narrowValid(shape, base, facesChecked);
    }
    const bool narrow = narrowValid(shape, base, facesChecked);
    const bool whole = BRepCheck_Analyzer(shape).IsValid() == Standard_True;
    if (narrow != whole) {
        Base::Console().error(
            "narrow check: %s where BRepCheck_Analyzer finds the shape %s\n",
            narrow ? "valid" : "invalid",
            whole ? "valid" : "invalid"
        );
    }
    return whole;
}

}  // namespace Part::KernelBudget
