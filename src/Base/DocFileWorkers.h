// SPDX-License-Identifier: LGPL-2.1-or-later

#pragma once

#include <FCGlobal.h>

#include <condition_variable>
#include <cstddef>
#include <deque>
#include <functional>
#include <memory>
#include <mutex>

namespace Base
{

/** Worker threads for the member files of one save or one open (ops#1303, fixes 6 and 7).
 *
 * ZipWriter::writeFiles() and XMLReader::readFiles() make one per call and hand it the parts of
 * their work that touch nothing shared: a shape's bytes, compressing them, parsing them. Everything
 * else stays on the calling thread, in the order of the files.
 *
 * A job reports nothing itself. When it throws, crashes (a structured exception on Windows) or
 * writes to the console, it only counts as failed, and the caller does the member again with the
 * serial code, whose messages and errors are the ones the user sees.
 */
class BaseExport DocFileWorkers
{
public:
    /// What FREECAD_CH_DOCFILE_THREADS asks for: unset the default count, 0 the serial code,
    /// `verify` the default count with each member of a save also made serially and compared
    struct Setting
    {
        unsigned threads = 0;
        bool verify = false;
    };
    static Setting setting();

    /// Fewer parallel members than this are not worth starting threads for
    static constexpr std::size_t MinMembers = 4;
    /// The members that may wait between the workers and the calling thread, and their bytes. The
    /// first one is always let in, whatever its size.
    static constexpr std::size_t MaxPending = 64;
    static constexpr std::size_t MaxPendingBytes = std::size_t(256) << 20;

    class Job
    {
        friend class DocFileWorkers;
        std::function<void()> work;
        bool done = false;
        bool failed = false;
    };
    using JobPtr = std::shared_ptr<Job>;

    explicit DocFileWorkers(unsigned threads);
    /// Drops the jobs not begun and joins the threads
    ~DocFileWorkers();

    DocFileWorkers(const DocFileWorkers&) = delete;
    DocFileWorkers(DocFileWorkers&&) = delete;
    DocFileWorkers& operator=(const DocFileWorkers&) = delete;
    DocFileWorkers& operator=(DocFileWorkers&&) = delete;

    JobPtr submit(std::function<void()> work);
    bool isDone(const Job& job);
    /// Waits for the job; false when it failed and the caller has to do the member itself
    bool wait(const Job& job);

private:
    /// The threads, each with at least the main thread's stack: the readers and writers of shapes
    /// call themselves once per level of a nested compound, and macOS gives a thread 512 KB
    struct Threads;

    void run();

    std::mutex _mutex;
    std::condition_variable _submitted;
    std::condition_variable _finished;
    std::deque<JobPtr> _queue;
    bool _stop = false;
    std::unique_ptr<Threads> _threads;
};

/// The jobs that worker threads have finished without failing since the program started
BaseExport std::size_t docFileWorkerMembersForTesting();

}  // namespace Base
