#include "thread_switch_ring.h"
#include <sys/resource.h>
#include <sys/wait.h>
#include <chrono>
#include <cstdio>
#include <cassert>
#include <csignal>

/// Reads per-thread resource usage and throws on failure so callers can snapshot voluntary and involuntary
/// switch counts around a measurement block.
rusage usage()
{
    rusage r{};
    if (getrusage(RUSAGE_THREAD, &r) != 0)
        throw std::runtime_error("getrusage");
    return r;
}

/// Use sleep and a busy child to exercise voluntary and involuntary scheduling paths and check the recorded
/// switches on a live host.
int main()
try
{
    cyclemeter_benchmark::ThreadSwitchRing counter;
    const auto start = counter.position();
    const auto a = usage();
    for (int i = 0; i < 32; ++i)
    {
        const auto before = counter.position();
        assert(usleep(1500) == 0);
        assert(counter.position() > before);
    }
    const auto b = usage();
    assert(b.ru_nvcsw - a.ru_nvcsw >= 32);
    const pid_t other = fork();
    assert(other >= 0);
    if (other == 0)
    {
        alarm(2);
        for (;;)
            asm volatile("" ::: "memory");
    }
    using Clock = std::chrono::steady_clock;
    const auto deadline = Clock::now() + std::chrono::milliseconds(300);
    const auto before = counter.position();
    const auto c = usage();
    while (Clock::now() < deadline)
        asm volatile("" ::: "memory");
    const auto d = usage();
    const auto after = counter.position();
    assert(kill(other, SIGTERM) == 0);
    assert(waitpid(other, nullptr, 0) == other);
    const auto preemptions = d.ru_nivcsw - c.ru_nivcsw;
    const auto total = counter.finish();
    constexpr auto bytes_per_switch = 2 * sizeof(perf_event_header);
    const auto observed = (after - before) / bytes_per_switch;
    assert(preemptions > 0 && observed >= static_cast<std::uint64_t>(preemptions));
    assert(total >= (after - start) / bytes_per_switch);
    std::printf(
        "Verified switches: sleeping 32/32, voluntary %ld, preemptions %ld, ring preempted span %llu, ring "
        "total %llu\n",
        b.ru_nvcsw - a.ru_nvcsw, preemptions, static_cast<unsigned long long>(observed),
        static_cast<unsigned long long>(total));
}
catch (const std::exception& ex)
{
    std::fprintf(stderr, "%s\n", ex.what());
    return 2;
}
