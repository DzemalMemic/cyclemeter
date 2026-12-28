#include "timestamp_clock.h"

#include "platform.h"
#include "timestamp.h"

#include <chrono>
#include <thread>

#if defined(__linux__)
#include <sched.h>
#include <time.h>
#endif

namespace cyclemeter::detail
{
namespace
{
constexpr int kReadingsPerInstant = 5;

/// Obtain a monotonic reference in nanoseconds, preferring the raw Linux clock for the tick-rate
/// comparison.
std::uint64_t monotonic_nanoseconds() noexcept
{
#if defined(__linux__)
    // The raw clock is not slewed by time synchronisation, so it is the better frequency reference.
    timespec time{};
    clock_gettime(CLOCK_MONOTONIC_RAW, &time);
    return static_cast<std::uint64_t>(time.tv_sec) * 1'000'000'000U +
           static_cast<std::uint64_t>(time.tv_nsec);
#else
    const auto since_epoch = std::chrono::steady_clock::now().time_since_epoch();
    return static_cast<std::uint64_t>(
        std::chrono::duration_cast<std::chrono::nanoseconds>(since_epoch).count());
#endif
}
}  // namespace

/// Save an initial paired clock reading to give future reports a common calibration origin.
TimestampClock::TimestampClock() noexcept
    : m_start(now())
{
}

/// Try five brackets around the timestamp read and retain the narrowest midpoint with its CPU information.
TimestampReading TimestampClock::now() noexcept
{
    // The two clocks cannot be read at the same moment; keep the reading where they were closest together.
    TimestampReading closest{0, 0, 0, -1};
    std::uint64_t narrowest_gap = ~std::uint64_t{0};
    for (int reading = 0; reading < kReadingsPerInstant; ++reading)
    {
        int cpu = -1;
#if defined(__linux__) && CYCLEMETER_X86_64
        cpu = sched_getcpu();
#endif
        const std::uint64_t before = monotonic_nanoseconds();
        const std::uint64_t ticks = read_timestamp();
        const std::uint64_t after = monotonic_nanoseconds();
        if (after - before < narrowest_gap)
        {
            narrowest_gap = after - before;
#if defined(__linux__) && CYCLEMETER_X86_64
            if (cpu != sched_getcpu())
                cpu = -1;
#endif
            closest = TimestampReading{ticks, before + narrowest_gap / 2, narrowest_gap, cpu};
        }
    }
    return closest;
}

/// Convert ticks using the reference interval, Mach timebase or a unit scale. Wait when the x86 interval is
/// too short to trust.
double TimestampClock::nanoseconds_per_tick() const noexcept
{
#if CYCLEMETER_X86_64
    constexpr std::uint64_t kShortestWindowNanoseconds = 20'000'000;
    TimestampReading end = now();
    if (end.nanoseconds - m_start.nanoseconds < kShortestWindowNanoseconds &&
        !(can_use_short_timestamp_window(m_start, end) && timestamps_are_invariant()))
    {
        const std::uint64_t remaining = kShortestWindowNanoseconds - (end.nanoseconds - m_start.nanoseconds);
        std::this_thread::sleep_for(std::chrono::nanoseconds(remaining));
        end = now();
    }
    return static_cast<double>(end.nanoseconds - m_start.nanoseconds) /
           static_cast<double>(end.ticks - m_start.ticks);
#elif CYCLEMETER_HAS_MACH_CLOCK
    mach_timebase_info_data_t timebase{};
    mach_timebase_info(&timebase);
    return static_cast<double>(timebase.numer) / static_cast<double>(timebase.denom);
#else
    return 1.0;
#endif
}
}  // namespace cyclemeter::detail
