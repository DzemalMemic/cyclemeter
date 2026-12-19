#include "support.h"

#include <cyclemeter/cyclemeter.h>
#include <cyclemeter/report.h>

#include <gtest/gtest.h>

#include <cstdlib>
#include <sstream>
#include <stdexcept>
#include <string>

#ifdef CYCLEMETER_TEST_PERF_ATTRIBUTES
#include "perf_events/counter_group.h"
#endif

namespace cyclemeter::test
{
namespace
{
Options split_options()
{
    Options options;
    options.events = {HardwareEvent::cycles, HardwareEvent::instructions};
    options.kernel_events = options.events;
    return options;
}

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
