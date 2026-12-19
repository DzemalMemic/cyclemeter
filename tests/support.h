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

/// Samples the region has seen, whether or not they made it into the statistics.
std::uint64_t executions_of(const RegionReport& region);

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
#define SKIP_EXACT_COUNTS_UNDER_THREAD_SANITIZER() \
    GTEST_SKIP() << "ThreadSanitizer adds its own instructions to the block"
#else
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
/// (measured: between 6 and 39 apart), so a block with measurements inside cannot be compared to the
/// instruction with the same block without them.
#if defined(CYCLEMETER_TEST_UNDER_ADDRESS_SANITIZER)
#define SKIP_NESTED_COUNTS_UNDER_ADDRESS_SANITIZER() \
    GTEST_SKIP() << "AddressSanitizer makes the cost of a measurement depend on its call site"
#else
#define SKIP_NESTED_COUNTS_UNDER_ADDRESS_SANITIZER() static_cast<void>(0)
#endif

#define SKIP_WITHOUT_HARDWARE_COUNTERS()              \
    if (!::cyclemeter::test::has_hardware_counters()) \
    GTEST_SKIP() << "this machine exposes no hardware counters to the process"
