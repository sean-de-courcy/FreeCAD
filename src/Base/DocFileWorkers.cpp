// SPDX-License-Identifier: LGPL-2.1-or-later

#include <FCConfig.h>

#include <algorithm>
#include <array>
#include <atomic>
#include <cerrno>
#include <cstdlib>
#include <iostream>
#include <stdexcept>
#include <streambuf>
#include <string>
#include <string_view>
#include <system_error>
#include <thread>
#include <vector>

#include <boost/thread/thread.hpp>

#ifdef _MSC_VER
# include <eh.h>
#else
# include <sys/resource.h>
#endif

#include "DocFileWorkers.h"

using namespace Base;

namespace
{

std::atomic<std::size_t> finishedMembers {0};

thread_local bool onWorker = false;
thread_local bool workerWrote = false;

/* Stands before the buffer of std::cout, cerr or clog while workers run. The applications replace
 * those buffers with one that feeds the console without a lock, and OCCT's readers print there on
 * a bad stream: a worker's text is dropped, and its job counts as failed. */
class ConsoleGate: public std::streambuf
{
public:
    std::atomic<std::streambuf*> target {nullptr};

protected:
    int_type overflow(int_type c) override
    {
        if (onWorker) {
            workerWrote = true;
            return traits_type::not_eof(c);
        }
        auto* to = target.load();
        if (!to) {
            return traits_type::eof();
        }
        if (traits_type::eq_int_type(c, traits_type::eof())) {
            return traits_type::not_eof(c);
        }
        return to->sputc(traits_type::to_char_type(c));
    }

    std::streamsize xsputn(const char* s, std::streamsize n) override
    {
        if (onWorker) {
            workerWrote = true;
            return n;
        }
        auto* to = target.load();
        return to ? to->sputn(s, n) : 0;
    }

    int sync() override
    {
        if (onWorker) {
            return 0;
        }
        auto* to = target.load();
        return to ? to->pubsync() : -1;
    }
};

/* The gates of the three streams. They are never destroyed, since another thread can be inside one
 * when the last pool gives the streams their own buffers back. */
class ConsoleGates
{
public:
    static ConsoleGates& instance()
    {
        static auto* gates = new ConsoleGates;
        return *gates;
    }

    void close()
    {
        std::lock_guard lock(_mutex);
        if (_users++ != 0) {
            return;
        }
        for (std::size_t i = 0; i < _streams.size(); ++i) {
            _gates[i].target = _streams[i]->rdbuf();
            setBuffer(*_streams[i], &_gates[i]);
        }
    }

    void open()
    {
        std::lock_guard lock(_mutex);
        if (--_users != 0) {
            return;
        }
        for (std::size_t i = 0; i < _streams.size(); ++i) {
            // Whoever replaced the buffer meanwhile keeps theirs
            if (_streams[i]->rdbuf() == &_gates[i]) {
                setBuffer(*_streams[i], _gates[i].target);
            }
        }
    }

private:
    /// rdbuf() clears the stream's error state: it stays as it was
    static void setBuffer(std::ostream& stream, std::streambuf* buffer)
    {
        const auto state = stream.rdstate();
        stream.rdbuf(buffer);
        stream.setstate(state);
    }

    std::mutex _mutex;
    int _users = 0;
    std::array<std::ostream*, 3> _streams {&std::cout, &std::cerr, &std::clog};
    std::array<ConsoleGate, 3> _gates;
};

#ifdef _MSC_VER
// A crash on a damaged member is an exception, as on the main thread (SystemHandler.cpp), and is
// not reported here: the caller's serial attempt meets it again
void __cdecl workerSeTranslator(unsigned int /*code*/, _EXCEPTION_POINTERS* /*info*/)
{
    throw std::runtime_error("structured exception");
}
#endif

// _dupenv_s under MSVC: clang-cl's -Wdeprecated rejects getenv there
std::string environmentValue(const char* name)
{
#ifdef _MSC_VER
    char* value = nullptr;
    std::size_t size = 0;
    if (_dupenv_s(&value, &size, name) != 0 || !value) {
        return {};
    }
    std::string text(value);
    std::free(value);
    return text;
#else
    const char* value = std::getenv(name);
    return value ? std::string(value) : std::string();
#endif
}

/* A worker's stack: 8 MB, what the main thread has on macOS and by default on Linux (1 MB on
 * Windows), or more where the user gave the main thread more. Only what is used takes memory. */
std::size_t stackSize()
{
    constexpr std::size_t least = std::size_t(8) << 20;
#ifndef _MSC_VER
    constexpr std::size_t most = std::size_t(64) << 20;  // of "unlimited", too
    rlimit limit {};
    if (getrlimit(RLIMIT_STACK, &limit) == 0) {
        return static_cast<std::size_t>(std::clamp<rlim_t>(limit.rlim_cur, least, most));
    }
#endif
    return least;
}

}  // namespace

struct DocFileWorkers::Threads
{
    std::vector<boost::thread> list;  // std::thread takes no stack size
};

std::size_t Base::workerStackSize()
{
    return stackSize();
}

void Base::runOnWorkerThreads(std::size_t count, const std::function<void()>& work)
{
    std::vector<boost::thread> threads;
    const int error = errno;
    try {
        const std::size_t wanted = stackSize();
        boost::thread::attributes attributes;
        attributes.set_stack_size(wanted);
        if (attributes.get_stack_size() >= wanted) {
            threads.reserve(count);
            for (std::size_t i = 0; i < count; ++i) {
                threads.emplace_back(attributes, work);
            }
        }
    }
    catch (const std::exception&) {
        // No more threads: those there are do the work
        errno = error;
    }
    if (threads.empty()) {
        work();  // the system refused the threads or their stack
    }
    for (auto& thread : threads) {
        thread.join();
    }
}

std::size_t Base::docFileWorkerMembersForTesting()
{
    return finishedMembers;
}

DocFileWorkers::Setting DocFileWorkers::setting()
{
    constexpr unsigned most = 6;
    const unsigned cores = std::thread::hardware_concurrency();
    Setting result {std::clamp(cores > 1 ? cores - 1 : 1U, 1U, most), false};
    const std::string value = environmentValue("FREECAD_CH_DOCFILE_THREADS");
    if (value.empty()) {
        return result;
    }
    const char* text = value.c_str();
    if (value == "verify") {
        result.verify = true;
        return result;
    }
    char* end = nullptr;
    const long count = std::strtol(text, &end, 10);
    if (end != text && *end == '\0' && count >= 0) {
        result.threads = static_cast<unsigned>(std::min(count, 64L));
    }
    return result;
}

DocFileWorkers::DocFileWorkers(unsigned threads)
    : _threads(std::make_unique<Threads>())
{
    ConsoleGates::instance().close();
    const int error = errno;
    try {
        const std::size_t wanted = stackSize();
        boost::thread::attributes attributes;
        attributes.set_stack_size(wanted);
        if (attributes.get_stack_size() < wanted) {
            return;  // refused, without an error: the calling thread does the work
        }
        _threads->list.reserve(threads);
        for (unsigned i = 0; i < threads; ++i) {
            _threads->list.emplace_back(attributes, [this] { run(); });
        }
    }
    catch (const std::exception&) {
        // The system gives no more threads: those there are do the work. With none, submit()
        // hands every job back. A save takes errno for a write error (Writer::checkErrNo()).
        errno = error;
    }
}

DocFileWorkers::~DocFileWorkers()
{
    {
        std::lock_guard lock(_mutex);
        _stop = true;
        _queue.clear();
    }
    _submitted.notify_all();
    for (auto& thread : _threads->list) {
        thread.join();
    }
    ConsoleGates::instance().open();
}

DocFileWorkers::JobPtr DocFileWorkers::submit(std::function<void()> work)
{
    auto job = std::make_shared<Job>();
    job->work = std::move(work);
    if (_threads->list.empty()) {
        job->done = true;
        job->failed = true;
        return job;
    }
    {
        std::lock_guard lock(_mutex);
        _queue.push_back(job);
    }
    _submitted.notify_one();
    return job;
}

bool DocFileWorkers::isDone(const Job& job)
{
    std::lock_guard lock(_mutex);
    return job.done;
}

bool DocFileWorkers::wait(const Job& job)
{
    std::unique_lock lock(_mutex);
    _finished.wait(lock, [&job] { return job.done; });
    return !job.failed;
}

void DocFileWorkers::run()
{
    onWorker = true;
#ifdef _MSC_VER
    _set_se_translator(workerSeTranslator);
#endif
    std::unique_lock lock(_mutex);
    while (true) {
        _submitted.wait(lock, [this] { return _stop || !_queue.empty(); });
        if (_stop) {
            return;
        }
        // The caller holds the job too, so what its work owns is destroyed on the caller's thread
        Job* job = _queue.front().get();
        JobPtr keep = std::move(_queue.front());
        _queue.pop_front();
        lock.unlock();
        workerWrote = false;
        bool failed = false;
        try {
            job->work();
        }
        catch (...) {
            failed = true;
        }
        failed = failed || workerWrote;
        if (!failed) {
            ++finishedMembers;
        }
        lock.lock();
        job->failed = failed;
        job->done = true;
        _finished.notify_all();
        keep.reset();
    }
}
