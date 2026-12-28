#pragma once

#include <cyclemeter/cyclemeter.h>
#include <cyclemeter/report.h>

#include <string_view>

namespace cyclemeter::test
{
/// A block whose instruction count depends only on `rounds`.
void spin(int rounds) noexcept;

/// A block that asks the kernel for something `calls` times and does next to nothing in user mode.
void make_system_calls(int calls) noexcept;

/// Measures `spin(rounds)` under the given region name, `samples` times.
void measure_spin(std::string_view region_name, int rounds, int samples);

/// The current statistics of one region; fails the test when the region is unknown.
RegionReport measured(std::string_view region_name);

/// Start with retained latency samples. Add interrupted samples only when the current policy discards
/// them. This helper assumes valid timestamps and an unchanged policy.
std::uint64_t executions_of(const RegionReport& region);

/// Probe the current reporting environment with a small measurement so hardware-dependent tests can skip
/// unavailable counters.
bool has_hardware_counters();
}  // namespace cyclemeter::test

#if defined(__SANITIZE_THREAD__)
#define CYCLEMETER_TEST_UNDER_THREAD_SANITIZER 1
#elif defined(__has_feature)
#if __has_feature(thread_sanitizer)
#define CYCLEMETER_TEST_UNDER_THREAD_SANITIZER 1
#endif
#endif

/// ThreadSanitizer runs its own bookkeeping inside every measured block, so exact counts are not the block's.
#if defined(CYCLEMETER_TEST_UNDER_THREAD_SANITIZER)
/// Skip exact-count assertions when ThreadSanitizer instruments the measured work.
#define SKIP_EXACT_COUNTS_UNDER_THREAD_SANITIZER() \
    GTEST_SKIP() << "ThreadSanitizer adds its own instructions to the block"
#else
/// Leave the assertion path enabled when the build does not detect ThreadSanitizer.
#define SKIP_EXACT_COUNTS_UNDER_THREAD_SANITIZER() static_cast<void>(0)
#endif

#if defined(__SANITIZE_ADDRESS__)
#define CYCLEMETER_TEST_UNDER_ADDRESS_SANITIZER 1
#elif defined(__has_feature)
#if __has_feature(address_sanitizer)
#define CYCLEMETER_TEST_UNDER_ADDRESS_SANITIZER 1
#endif
#endif

/// Under AddressSanitizer a begin/end pair costs a different number of instructions at each call site
/// (observed differences of 6 to 39 instructions). This prevents an instruction-for-instruction
/// comparison of a block with and without nested measurements.
#if defined(CYCLEMETER_TEST_UNDER_ADDRESS_SANITIZER)
/// Skip nested count comparisons when AddressSanitizer changes the cost of the individual measurement
/// sites.
#define SKIP_NESTED_COUNTS_UNDER_ADDRESS_SANITIZER() \
    GTEST_SKIP() << "AddressSanitizer makes the cost of a measurement depend on its call site"
#else
/// Let nested count checks proceed in builds without AddressSanitizer.
#define SKIP_NESTED_COUNTS_UNDER_ADDRESS_SANITIZER() static_cast<void>(0)
#endif

/// Probe before asserting hardware counts so the test skips a latency-only environment.
#define SKIP_WITHOUT_HARDWARE_COUNTERS()              \
    if (!::cyclemeter::test::has_hardware_counters()) \
    GTEST_SKIP() << "this machine exposes no hardware counters to the process"
