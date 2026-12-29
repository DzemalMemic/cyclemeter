#include "support.h"

#include <cyclemeter/cyclemeter.h>
#include <cyclemeter/report.h>

#include <gtest/gtest.h>

#include <cstdlib>
#include <sstream>
#include <stdexcept>
#include <string>
#include <vector>

#ifdef CYCLEMETER_TEST_PERF_ATTRIBUTES
#include <sched.h>
#include <thread>
#include "perf_events/counter_group.h"
#endif

namespace cyclemeter::test
{
namespace
{
/// Helper constructing Options that request split user and kernel counters covering cycles and instructions
/// for the split-counters tests.
Options split_options()
{
    Options options;
    options.events = {HardwareEvent::cycles, HardwareEvent::instructions};
    options.kernel_events = options.events;
    return options;
}

// Reject mixed combined and split kernel counting, repeated events within the kernel list and requests that
// exceed the shared slot limit.
TEST(SplitCountersTest, RejectsAmbiguousModesAndChecksTheSharedSlotBudget)
{
    Options options = split_options();
    options.count_kernel_mode = true;
    EXPECT_THROW(configure(options), std::invalid_argument);

    options.count_kernel_mode = false;
    options.kernel_events.push_back(HardwareEvent::cycles);
    EXPECT_THROW(configure(options), std::invalid_argument);

    options.kernel_events = {HardwareEvent::cycles, HardwareEvent::instructions, HardwareEvent::branches};
    options.events = Options{}.events;
    EXPECT_THROW(configure(options), std::invalid_argument);
}

#ifdef CYCLEMETER_TEST_PERF_ATTRIBUTES
// Try each prefix of one to four default events. Swap the first two when possible to vary the group
// leader. Compare RDPMC snapshots around a spin and verify unused slots stay zero.
TEST(SplitCountersTest, UserSpaceSnapshotsPreserveSelectedSlotsAndClearUnusedOnes)
{
    for (std::size_t size = 1; size <= 4; ++size)
    {
        SCOPED_TRACE(size);
        auto events = Options{}.events;
        events.erase(events.begin() + static_cast<std::ptrdiff_t>(size), events.end());
        if (size > 1)
            std::swap(events[0], events[1]);
        detail::CounterGroup group({detail::EventList(events)});
        if (group.access() != CounterAccess::user_space || group.counted_slots() != (1U << size) - 1)
            GTEST_SKIP() << "full RDPMC group unavailable";
        detail::CounterValues before{}, after{};
        before.fill(99);
        after.fill(99);
        std::uint64_t gap = 0;
        ASSERT_EQ(group.read(before, gap), detail::CounterRead::valid);
        spin(1000);
        ASSERT_EQ(group.read(after, gap), detail::CounterRead::valid);
        // Branch misses may legitimately stay at zero.
        for (std::size_t slot = 0; slot < size && slot < 3; ++slot)
            EXPECT_GT(after[slot], before[slot]);
        for (auto slot = size; slot < kMaxHardwareEvents; ++slot)
        {
            EXPECT_EQ(before[slot], 0U);
            EXPECT_EQ(after[slot], 0U);
        }
    }
}

#if CYCLEMETER_X86_64
// Put two events with known counts in the trailing pair. Swapping their slots or skipping
// either read must be visible without assuming a particular cycles-per-instruction ratio.
TEST(SplitCountersTest, UserSpaceSnapshotsKeepBranchAndInstructionCountsInTheLastPair)
{
    const std::vector<HardwareEvent> events = {HardwareEvent::cycles, HardwareEvent::branch_misses,
                                               HardwareEvent::branches, HardwareEvent::instructions};
    detail::CounterGroup group({detail::EventList(events)});
    if (group.access() != CounterAccess::user_space || group.counted_slots() != (1U << 4) - 1U)
        GTEST_SKIP() << "full RDPMC group unavailable";

    detail::CounterValues before{}, after{};
    std::uint64_t gap = 0;
    constexpr std::uint64_t iterations = 100'000;
    auto remaining = iterations;
    ASSERT_EQ(group.read(before, gap), detail::CounterRead::valid);
    asm volatile("1: nop; nop; nop; nop; dec %0; jne 1b" : "+r"(remaining) : : "cc", "memory");
    ASSERT_EQ(group.read(after, gap), detail::CounterRead::valid);

    // One branch and six instructions per iteration, plus the surrounding snapshot code.
    const auto branches = after[2] - before[2];
    const auto instructions = after[3] - before[3];
    EXPECT_GE(branches, iterations - 1);
    EXPECT_LT(branches, 2 * iterations);
    EXPECT_GE(instructions, 5 * iterations);
    EXPECT_LT(instructions, 7 * iterations);
}
#endif

// Spawns a worker pinned successively to two allowed CPUs inside a measurement and confirms the migration
// is reported as an observation, a migration, an interruption and a discard, keeping the latency out of
// latency_ns but visible in all_latency_ns.
TEST(SplitCountersTest, MigrationBetweenTwoAllowedCpusIsReportedAndDiscarded)
{
    cpu_set_t allowed;
    if (sched_getaffinity(0, sizeof(allowed), &allowed) != 0 || CPU_COUNT(&allowed) < 2)
        GTEST_SKIP() << "two allowed CPUs required";
    configure(split_options());
    reset();
    Region& block = region("migration");
    // Move the worker between two allowed CPUs inside the scope to exercise migration diagnostics and
    // the discard policy.
    std::thread worker(
        [&]
        {
            std::size_t cpu = 0;
            // Advance through allowed CPUs and pin the worker to the next one so the measured scope crosses
            // a CPU boundary.
            const auto pin_next = [&]
            {
                while (cpu < CPU_SETSIZE && !CPU_ISSET(cpu, &allowed))
                    ++cpu;
                if (cpu == CPU_SETSIZE)
                    return false;
                cpu_set_t target;
                CPU_ZERO(&target);
                CPU_SET(cpu, &target);
                ++cpu;
                return sched_setaffinity(0, sizeof(target), &target) == 0;
            };
            ASSERT_TRUE(pin_next());
            const ScopedMeasurement scope(block);
            EXPECT_TRUE(pin_next());
        });
    worker.join();
    const auto report = measured("migration");
    EXPECT_EQ(report.cpu_observations, 1U);
    EXPECT_EQ(report.cpu_migrations, 1U);
    EXPECT_EQ(report.interrupted_samples, 1U);
    EXPECT_EQ(report.discarded_samples, 1U);
    EXPECT_EQ(report.latency_ns.samples, 0U);
    EXPECT_EQ(report.all_latency_ns.samples, 1U);
}

// Verifies perf_attributes for ref_cycles emits the hardware type and PERF_COUNT_HW_REF_CPU_CYCLES config
// with user-only filters set and the pinned flag cleared.
TEST(SplitCountersTest, ReferenceCyclesAreDistinctAndHaveTheRequestedScope)
{
    const auto attr = detail::perf_attributes(HardwareEvent::ref_cycles, false, detail::PerfScope::user_only);
    EXPECT_EQ(attr.type, static_cast<unsigned>(PERF_TYPE_HARDWARE));
    EXPECT_EQ(attr.config, static_cast<std::uint64_t>(PERF_COUNT_HW_REF_CPU_CYCLES));
    EXPECT_TRUE(attr.exclude_kernel);
    EXPECT_FALSE(attr.exclude_user);
    EXPECT_FALSE(attr.pinned);
}

// perf_attributes emits independent exclude_user and exclude_kernel filters for user_only, kernel_only and
// combined scopes while keeping the config identical and pinning only the user scope.
TEST(SplitCountersTest, LinuxEventsUseIndependentPrivilegeFiltersInTheSameGroup)
{
    using detail::PerfScope;
    const auto user = detail::perf_attributes(HardwareEvent::instructions, true, PerfScope::user_only);
    const auto kernel = detail::perf_attributes(HardwareEvent::instructions, false, PerfScope::kernel_only);
    const auto combined = detail::perf_attributes(HardwareEvent::instructions, true, PerfScope::combined);

    EXPECT_EQ(user.exclude_user, 0U);
    EXPECT_EQ(user.exclude_kernel, 1U);
    EXPECT_EQ(kernel.exclude_user, 1U);
    EXPECT_EQ(kernel.exclude_kernel, 0U);
    EXPECT_EQ(combined.exclude_user, 0U);
    EXPECT_EQ(combined.exclude_kernel, 0U);
    EXPECT_EQ(user.config, kernel.config);
    EXPECT_EQ(user.pinned, 1U);
    EXPECT_EQ(kernel.pinned, 0U);
}
#endif

// Running a short measurement with split counters writes both event and kernel_event summaries into the
// region and the worker counter profile, and the JSON exposes kernel_cycles and counter_eligible_samples
// even when the kernel counters were not actually enabled.
TEST(SplitCountersTest, ReportsExplicitKernelEventsEvenWhenUnavailable)
{
    configure(split_options());
    reset();
    measure_spin("split.report", 100, 10);

    const Report report = collect_report();
    EXPECT_EQ(report.environment.events, split_options().events);
    EXPECT_EQ(report.environment.kernel_events, split_options().kernel_events);
    EXPECT_FALSE(report.environment.kernel_mode_requested);
    const RegionReport sample = measured("split.report");
    ASSERT_EQ(sample.events.size(), 2U);
    ASSERT_EQ(sample.kernel_events.size(), 2U);
    const WorkerCounterReport& worker = report.environment.worker_counters.back();
    ASSERT_EQ(worker.regions.size(), 1U);
    EXPECT_EQ(worker.regions.front().name, sample.name);
    EXPECT_EQ(worker.regions.front().counter_eligible_samples, sample.counter_eligible_samples);
    ASSERT_EQ(worker.regions.front().kernel_events.size(), 2U);
    EXPECT_EQ(worker.regions.front().kernel_events[0].samples, sample.kernel_cycles.samples);
    std::ostringstream json;
    write_json_report(json, report);
    EXPECT_NE(json.str().find("\"kernel_cycles\""), std::string::npos);
    EXPECT_NE(json.str().find("\"counter_eligible_samples\""), std::string::npos);
}

#if defined(__linux__)
// Making real system calls inside a measured scope must produce instruction counts in the kernel-scope
// summary that exceed the user-scope minimum, with matched sample counts, or skip if the platform cannot
// provide both.
TEST(SplitCountersTest, CountsSystemCallsInTheIndependentKernelScope)
{
    configure(split_options());
    reset();
    Region& block = region("split.system_calls");
    for (int sample = 0; sample < 200; ++sample)
    {
        const ScopedMeasurement measured_block(block);
        make_system_calls(20);
    }

    const RegionReport report = measured("split.system_calls");
    const RangeSummary user = report.event(HardwareEvent::instructions);
    const RangeSummary kernel = report.kernel_event(HardwareEvent::instructions);
    if (user.samples == 0 || kernel.samples == 0)
    {
        if (std::getenv("CYCLEMETER_REQUIRE_SPLIT_COUNTERS") != nullptr)
            FAIL() << "both user and kernel instruction counters are required";
        GTEST_SKIP() << "both user and kernel instruction counters are unavailable";
    }
    EXPECT_EQ(user.samples, kernel.samples);
    EXPECT_GT(report.cycles.samples, 0U);
    EXPECT_GT(report.kernel_cycles.samples, 0U);
    EXPECT_GT(kernel.minimum, user.minimum);
}
#endif
}  // namespace
}  // namespace cyclemeter::test
