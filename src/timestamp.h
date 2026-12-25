#pragma once

#include "platform.h"

#include <cstdint>

#if CYCLEMETER_X86_64
#include <cpuid.h>
#include <x86intrin.h>
#elif CYCLEMETER_HAS_MACH_CLOCK
#include <mach/mach_time.h>
#else
#include <chrono>
#endif

namespace cyclemeter::detail
{
#if CYCLEMETER_X86_64

inline constexpr const char* kTimestampSource = "tsc";

/// Waits until every earlier instruction has finished, then reads the time-stamp counter.
inline std::uint64_t read_timestamp() noexcept
{
    _mm_lfence();
    return __rdtsc();
}

/// Reads the counter without waiting for earlier instructions: cheaper, and exact enough to time the
/// instrument itself.
inline std::uint64_t approximate_timestamp() noexcept { return __rdtsc(); }

/// Taken immediately before the measured block: no instruction of the block can start earlier.
inline std::uint64_t timestamp_before_block() noexcept
{
    const std::uint64_t ticks = read_timestamp();
    _mm_lfence();
    return ticks;
}

/// True when the processor promises a counter that ticks at one rate on every core and in every power state.
inline bool timestamps_are_invariant() noexcept
{
    constexpr unsigned kPowerManagementLeaf = 0x80000007;
    constexpr unsigned kInvariantCounterBit = 1U << 8;

    unsigned eax = 0;
    unsigned ebx = 0;
    unsigned ecx = 0;
    unsigned edx = 0;
    return __get_cpuid(kPowerManagementLeaf, &eax, &ebx, &ecx, &edx) != 0 &&
           (edx & kInvariantCounterBit) != 0;
}

#elif CYCLEMETER_HAS_MACH_CLOCK

inline constexpr const char* kTimestampSource = "mach_continuous_time";

/// Keep timestamps in native ticks and convert only when generating a report.
inline std::uint64_t read_timestamp() noexcept { return mach_continuous_time(); }

inline std::uint64_t approximate_timestamp() noexcept { return read_timestamp(); }

inline std::uint64_t timestamp_before_block() noexcept { return read_timestamp(); }

inline bool timestamps_are_invariant() noexcept { return true; }

#else

inline constexpr const char* kTimestampSource = "steady_clock";

inline std::uint64_t read_timestamp() noexcept
{
    const auto since_epoch = std::chrono::steady_clock::now().time_since_epoch();
    return static_cast<std::uint64_t>(
        std::chrono::duration_cast<std::chrono::nanoseconds>(since_epoch).count());
}

inline std::uint64_t approximate_timestamp() noexcept { return read_timestamp(); }

inline std::uint64_t timestamp_before_block() noexcept { return read_timestamp(); }

inline bool timestamps_are_invariant() noexcept { return true; }

#endif

/// Taken immediately after the measured block: every instruction of the block has finished.
inline std::uint64_t timestamp_after_block() noexcept { return read_timestamp(); }
}  // namespace cyclemeter::detail
