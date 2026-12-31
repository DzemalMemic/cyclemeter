#include "support.h"
#include "statistics.h"
#include "timestamp_clock.h"

#include <cyclemeter/cyclemeter.h>
#include <cyclemeter/report.h>

#include <gtest/gtest.h>

#include <algorithm>
#include <atomic>
#include <clocale>
#include <limits>
#include <sstream>
#include <stdexcept>
#include <string>
#include <thread>
#include <vector>

namespace cyclemeter::test
{
namespace
{
// Constructor must reject a zero interval, then polling only returns a report when the interval has elapsed
// since the last due time, and polling does not clear accumulated worker samples.
TEST(PeriodicReporterTest, ReportsOnlyWhenDueAndDoesNotResetWorkers)
{
    using namespace std::chrono_literals;
    EXPECT_THROW(PeriodicReporter(0s), std::invalid_argument);
    PeriodicReporter reporter(5s);
    const PeriodicReporter::Clock::time_point start{};
    reset();
    measure_spin("monitor", 8, 10);
    ASSERT_TRUE(reporter.poll(start));
    EXPECT_FALSE(reporter.poll(start + 4999ms));
    measure_spin("monitor", 8, 2);
    ASSERT_TRUE(reporter.poll(start + 5s));
    EXPECT_EQ(executions_of(measured("monitor")), 12U);
    EXPECT_TRUE(reporter.poll(start + 30s));
    EXPECT_FALSE(reporter.poll(start + 30s));
    EXPECT_FALSE(reporter.poll(start));
}

// Interval one selects every call. Capacity four leaves four samples pending because each subsequent
// start publishes only the oldest. The first poll sees 15 - 4 = 11 samples. Destruction on the worker
// flushes the last four before the final poll.
TEST(PeriodicReporterTest, OnlyPublishedWorkerSamplesAppearBeforeTheFinalFlush)
{
    using namespace std::chrono_literals;
    reset();
    auto& block = region("monitor.worker");
    std::atomic<bool> ready{false};
    std::atomic<bool> done{false};
    // Queue fifteen observations with capacity four and keep the worker alive until the first poll.
    // Its exit then flushes the pending tail.
    std::thread worker(
        [&]
        {
            DeferredRecorder recorder(block, 1U, 4U);
            for (int i = 0; i < 15; ++i)
                // Perform the same small CPU workload for every pending entry to keep attention on
                // publication timing.
                recorder.measure([] { spin(10); });
            ready = true;
            while (!done.load())
                std::this_thread::yield();
        });
    while (!ready.load())
        std::this_thread::yield();
    PeriodicReporter reporter(1s);
    const PeriodicReporter::Clock::time_point start{};
    const auto during = reporter.poll(start);
    done = true;
    worker.join();
    const auto after = reporter.poll(start + 1s);
    // Sum eligible and discarded observations for the worker so snapshots can be compared before and after
    // the thread exits.
    const auto count = [](const Report& snapshot)
    {
        for (const auto& row : snapshot.regions)
            if (row.name == "monitor.worker")
                return row.counter_eligible_samples + row.discarded_samples;
        return std::uint64_t{0};
    };
    ASSERT_TRUE(during);
    ASSERT_TRUE(after);
    EXPECT_EQ(count(*during), 11U);
    EXPECT_EQ(count(*after), 15U);
}

// Two consecutive readings are acceptable for the short window only when their span exceeds the combined
// midpoint error budget of both brackets.
TEST(TimestampClockTest, ShortWindowIncludesTheErrorBudgetBoundary)
{
    using detail::can_use_short_timestamp_window;
    constexpr detail::TimestampReading start{0, 0, 3, 0};
    // Each 3 ns span allows 2 ns of midpoint error. The threshold is 100001 * (2 + 2) ns.
    EXPECT_TRUE(can_use_short_timestamp_window(start, {400004, 400004, 3, 0}));
    EXPECT_FALSE(can_use_short_timestamp_window(start, {400003, 400003, 3, 0}));
}

// Require the same known CPU at both endpoints and strictly increasing TSC and system clocks. Reject a
// CPU change, an unknown CPU or either clock failing to advance.
TEST(TimestampClockTest, ShortWindowRequiresIncreasingClocksOnTheSameKnownCpu)
{
    using detail::can_use_short_timestamp_window;
    constexpr detail::TimestampReading start{10, 100, 0, 1};
    constexpr detail::TimestampReading end{200000, 200000, 0, 1};
    EXPECT_TRUE(can_use_short_timestamp_window(start, end));
    EXPECT_FALSE(can_use_short_timestamp_window(start, {200000, 200000, 0, 2}));
    EXPECT_FALSE(can_use_short_timestamp_window(start, {200000, 200000, 0, -1}));
    EXPECT_FALSE(can_use_short_timestamp_window({0, 0, 0, -1}, {200000, 200000, 0, -1}));
    EXPECT_FALSE(can_use_short_timestamp_window(end, start));
    EXPECT_FALSE(can_use_short_timestamp_window(start, {200000, 100, 0, 1}));
    EXPECT_FALSE(can_use_short_timestamp_window(start, {9, 200000, 0, 1}));
}

// A short window is rejected when the pair of timestamps would overflow when summed and rounded, guarding
// the midpoint arithmetic against wrap-around.
TEST(TimestampClockTest, ShortWindowRejectsBracketsThatWouldOverflowARoundedSum)
{
    using detail::can_use_short_timestamp_window;
    constexpr auto max = std::numeric_limits<std::uint64_t>::max();
    EXPECT_FALSE(can_use_short_timestamp_window({0, 0, max, 0}, {1000000000, 1000000000, max, 0}));
    EXPECT_FALSE(can_use_short_timestamp_window({0, 0, 0, 0}, {1000000000, 1000000000, max, 0}));
}

/// Helper that returns true when the given substring occurs anywhere in the text, used by report assertions
/// for readability.
bool contains(const std::string& text, const std::string& part)
{
    return text.find(part) != std::string::npos;
}

/// Helper that renders a Report through write_text_report into a string so tests can inspect the
/// human-readable output.
std::string as_text(const Report& report)
{
    std::ostringstream out;
    write_text_report(out, report);
    return out.str();
}

/// Helper that renders a Report through write_json_report into a string so tests can inspect the JSON
/// output.
std::string as_json(const Report& report)
{
    std::ostringstream out;
    write_json_report(out, report);
    return out.str();
}

/// Builds a Report containing a single region populated with representative latency, cycle and event ranges
/// plus environment defaults so each formatter test shares the same fixture.
Report report_with_one_region(const std::string& name)
{
    RegionReport region;
    region.name = name;
    region.interrupted_samples = 7;
    region.latency_ns = {1'000, 250.0, 1'234'567.5, 300.0, 400.0, 500.0, 9'876'543.0};
    region.cycles = {1'000, 1'000.0, 1'500.0, 1'400.0, 1'800.0, 2'000.0, 3'000.0};
    region.events = {
        {HardwareEvent::cycles, {1'000, 1'000.0, 1'500.0, 3'000.0}},
        {HardwareEvent::instructions, {1'000, 3'000.0, 3'000.0, 3'000.0}},
        {HardwareEvent::branches, {1'000, 200.0, 200.0, 200.0}},
        {HardwareEvent::branch_misses, {1'000, 0.0, 5.0, 10.0}},
    };

    Report report;
    report.environment.counter_access = CounterAccess::user_space;
    report.environment.events = {HardwareEvent::cycles, HardwareEvent::instructions, HardwareEvent::branches,
                                 HardwareEvent::branch_misses};
    report.environment.timestamp_source = "tsc";
    report.environment.nanoseconds_per_tick = 0.25;
    report.regions.push_back(region);
    return report;
}

/// True when braces and brackets outside of strings are balanced and nested correctly.
bool is_structurally_valid_json(const std::string& json)
{
    std::string open;
    bool in_string = false;
    for (std::size_t position = 0; position < json.size(); ++position)
    {
        const char character = json[position];
        if (in_string)
        {
            if (character == '\\')
                ++position;
            else if (character == '"')
                in_string = false;
            continue;
        }
        if (character == '"')
            in_string = true;
        else if (character == '{' || character == '[')
            open.push_back(character);
        else if (character == '}' || character == ']')
        {
            const char expected = character == '}' ? '{' : '[';
            if (open.empty() || open.back() != expected)
                return false;
            open.pop_back();
        }
    }
    return open.empty() && !in_string;
}

// Walks RegionReport quality through its tiers by adjusting coverage, interruption count, p90 spread,
// kernel event coverage and counter read failures, asserting the matching quality label at each step and in
// the serialised report.
TEST(ReportTest, QualityChecksCoverageInterruptionsAndSpread)
{
    Report report;
    RegionReport& block = report.regions.emplace_back();
    block.name = "quality";
    block.latency_ns.samples = 99;
    EXPECT_EQ(block.quality(), "insufficient");
    block.latency_ns.samples = 100;
    block.counter_eligible_samples = 100;
    block.latency_ns.median = 100;
    block.latency_ns.p90 = 125;
    block.interrupted_samples = 1;
    block.cpu_observations = 100;
    block.cpu_migrations = 1;
    EXPECT_EQ(block.quality(), "stable");
    EXPECT_TRUE(contains(as_json(report), R"("quality": "stable")"));
    EXPECT_TRUE(contains(as_json(report), R"("cpu_migrations": 1)"));
    EXPECT_TRUE(contains(as_text(report), "CPU migrations 1 in 100"));
    block.interrupted_samples = 2;
    EXPECT_EQ(block.quality(), "noisy");
    block.interrupted_samples = 0;
    block.latency_ns.p90 = 126;
    EXPECT_EQ(block.quality(), "noisy");
    block.latency_ns.p90 = 105;
    block.kernel_events.push_back({HardwareEvent::cycles, {99, 1, 1, 1}});
    EXPECT_EQ(block.quality(), "incomplete");
    block.kernel_events.front().range.samples = 100;
    EXPECT_EQ(block.quality(), "stable");
    block.counter_read_failures = 1;
    EXPECT_EQ(block.quality(), "incomplete");
}

TEST(ReportTest, ExactTailRanksIncludeSlowValuesAndPreserveUnits)
{
    detail::Distribution data(100000);
    for (unsigned n = 1; n <= 100000; ++n)
        data.record(n);
    const auto stats = detail::summarize_distribution(data.tally, data.histogram, 0.5);
    EXPECT_TRUE(stats.percentiles_exact);
    EXPECT_EQ(stats.median, 25000);
    EXPECT_EQ(stats.p95, 47500);
    EXPECT_EQ(stats.p99, 49500);
    EXPECT_EQ(stats.p999, 49950);
    EXPECT_EQ(stats.p9999, 49995);
    EXPECT_EQ(stats.maximum, 50000);
    Report report;
    report.regions.emplace_back().latency_ns = stats;
    EXPECT_TRUE(contains(as_json(report), R"("p50": 25000)"));
    EXPECT_TRUE(contains(as_json(report), R"("p9999": 49995)"));
    data.record(200000);
    const auto estimated = detail::summarize_distribution(data.tally, data.histogram, 0.5);
    EXPECT_FALSE(estimated.percentiles_exact);
    EXPECT_LE(estimated.p99, estimated.p999);
    EXPECT_LE(estimated.p999, estimated.p9999);
    EXPECT_LE(estimated.p9999, estimated.maximum);
    EXPECT_EQ(estimated.maximum, 100000);
}

// With exact capacity the summariser reports the exact median, MAD, outlier count and bounds, and the
// report includes the confidence interval and MAD in both JSON and text form.
TEST(ReportTest, ExactSpreadPreservesSpikesAndScalesTheInterval)
{
    detail::Distribution data(7);
    for (const auto value : {90U, 95U, 99U, 100U, 102U, 105U, 500U})
        data.record(value);
    const auto stats = detail::summarize_distribution(data.tally, data.histogram, 0.5);
    EXPECT_EQ(stats.samples, 7U);
    EXPECT_EQ(stats.median, 50);
    EXPECT_EQ(stats.mad, 2.5);
    EXPECT_EQ(stats.outliers, 1U);
    EXPECT_EQ(stats.median_low, 45);
    EXPECT_EQ(stats.median_high, 250);
    EXPECT_EQ(stats.maximum, 250);
    Report report;
    report.regions.emplace_back().latency_ns = stats;
    EXPECT_TRUE(contains(as_json(report), R"("median_ci95": [45, 250])"));
    EXPECT_TRUE(contains(as_text(report), "MAD 2.50"));
}

// With five identical samples the summary omits a confidence interval, adding a sixth exposes MAD zero and
// one outlier, and the histogram fallback for a hundred samples yields inexact percentiles with bounds
// inside sensible limits and null MAD and outliers in JSON.
TEST(ReportTest, ZeroMadAndHistogramFallbackDoNotHideMissingEvidence)
{
    detail::Distribution data(6);
    for (int i = 0; i < 5; ++i)
        data.record(101);
    Report report;
    auto& region = report.regions.emplace_back();
    region.latency_ns = detail::summarize_distribution(data.tally, data.histogram);
    EXPECT_TRUE(contains(as_json(report), R"("median_ci95": null)"));
    data.record(102);
    const auto exact = detail::summarize_distribution(data.tally, data.histogram);
    EXPECT_EQ(exact.mad, 0);
    EXPECT_EQ(exact.outliers, 1U);
    for (unsigned i = 0; i < 94; ++i)
        data.record(103 + i);
    region.latency_ns = detail::summarize_distribution(data.tally, data.histogram);
    EXPECT_FALSE(region.latency_ns.percentiles_exact);
    EXPECT_TRUE(contains(as_json(report), R"("mad": null, "outliers": null)"));
    EXPECT_LE(region.latency_ns.median_low, 133);
    EXPECT_GE(region.latency_ns.median_high, 160);
    EXPECT_GT(region.latency_ns.median_low, 101);
    EXPECT_LT(region.latency_ns.median_high, 196);
}

// An empty second calibration leaves quality incomplete. With 100 samples in each window the larger p90
// sets a 400-cycle threshold in either order. A median of 399 is below resolution, 400 is stable and an
// unstable warm-up changes the verdict to noisy.
TEST(ReportTest, BothCalibrationWindowsAndWarmupConstrainQuality)
{
    Report report;
    auto& block = report.regions.emplace_back();
    block.counter_eligible_samples = block.latency_ns.samples = block.cycles.samples = 100;
    block.cycles.median = block.latency_ns.median = 399;
    auto& diagnostics = block.benchmark.emplace();
    diagnostics.warmup_stable = true;
    DistributionSummary before, after;
    before.samples = 100;
    before.p90 = 10;
    after.p90 = 20;
    diagnostics.calibrate(before, after);
    EXPECT_EQ(block.quality(), "incomplete");
    after.samples = 100;
    diagnostics.calibrate(before, after);
    EXPECT_EQ(block.quality(), "below_resolution");
    EXPECT_TRUE(contains(as_json(report), R"("minimum_reliable_cycles": 400)"));
    block.cycles.median = 400;
    EXPECT_EQ(block.quality(), "stable");
    diagnostics.warmup_stable = false;
    EXPECT_EQ(block.quality(), "noisy");
    diagnostics.calibrate(after, before);
    EXPECT_EQ(diagnostics.minimum_reliable_cycles, 400);
}

// Confirms that name_of returns stable canonical strings for several HardwareEvent values, since downstream
// tools depend on these spellings.
TEST(ReportTest, EventsHaveStableNames)
{
    EXPECT_EQ(name_of(HardwareEvent::cycles), "cycles");
    EXPECT_EQ(name_of(HardwareEvent::ref_cycles), "ref_cycles");
    EXPECT_EQ(name_of(HardwareEvent::branch_misses), "branch_misses");
    EXPECT_EQ(name_of(HardwareEvent::data_tlb_misses), "data_tlb_misses");
}

// RegionReport event lookup returns the summary for requested events and a zero-samples placeholder for
// events that were not recorded, so callers can safely query any event.
TEST(ReportTest, RegionAnswersForChosenEventsOnly)
{
    const RegionReport region = report_with_one_region("lookup").regions.front();

    EXPECT_EQ(region.event(HardwareEvent::branches).mean, 200.0);
    EXPECT_EQ(region.event(HardwareEvent::cache_misses).samples, 0U);
}

// The text report must include the region name, group digits with thousands separators for both floating
// and integral numbers, mention interrupted samples, describe counter access and show the derived clock
// frequency.
TEST(ReportTest, TextReportGroupsDigitsAndNamesTheRegion)
{
    const std::string text = as_text(report_with_one_region("order_validation"));

    EXPECT_TRUE(contains(text, "order_validation")) << text;
    EXPECT_TRUE(contains(text, "1,234,567.5")) << text;
    EXPECT_TRUE(contains(text, "9,876,543")) << text;
    EXPECT_TRUE(contains(text, "interrupted 7")) << text;
    EXPECT_TRUE(contains(text, "read in user space (RDPMC)")) << text;
    EXPECT_TRUE(contains(text, "4,000.0 MHz")) << text;
}

// With cache references and cache misses added, the text report prints instructions per cycle, branch miss
// ratio relative to branches, and cache miss ratio relative to cache references.
TEST(ReportTest, TextReportRelatesEventsToEachOther)
{
    Report report = report_with_one_region("ratios");
    report.regions.front().events.push_back({HardwareEvent::cache_references, {1'000, 400.0, 400.0, 400.0}});
    report.regions.front().events.push_back({HardwareEvent::cache_misses, {1'000, 100.0, 100.0, 100.0}});

    const std::string text = as_text(report);

    EXPECT_TRUE(contains(text, "2.00 per cycle")) << text;
    EXPECT_TRUE(contains(text, "2.50 % of branches")) << text;
    EXPECT_TRUE(contains(text, "25.00 % of cache references")) << text;
}

// When the environment lists all three compensated quantities the text report shows them all, but if only
// cache misses is selected it hides cycles and instructions and only prints the latency compensation.
TEST(ReportTest, TextReportNamesTheCompensatedCostOfChosenEventsOnly)
{
    Report report = report_with_one_region("compensation");
    report.environment.compensated_cost = {20.0, 300, 100};
    EXPECT_TRUE(
        contains(as_text(report), "compensated   20.0 ns, 300 cycles, 100 instructions per measurement"));

    report.environment.events = {HardwareEvent::cache_misses};

    EXPECT_TRUE(contains(as_text(report), "compensated   20.0 ns per measurement")) << as_text(report);
}

// The text report must list events in the environment order cycles then instructions then branches then
// branch_misses, verified by finding and ordering their line positions.
TEST(ReportTest, TextReportListsEventsInTheChosenOrder)
{
    const std::string text = as_text(report_with_one_region("order"));

    const std::size_t cycles = text.find("\n    cycles");
    const std::size_t instructions = text.find("\n    instructions");
    const std::size_t branches = text.find("\n    branches");
    const std::size_t branch_misses = text.find("\n    branch misses");

    ASSERT_NE(branch_misses, std::string::npos) << text;
    EXPECT_LT(cycles, instructions);
    EXPECT_LT(instructions, branches);
    EXPECT_LT(branches, branch_misses);
}

// When counter access is unavailable and event ranges are empty, the text report says latency only and
// marks counter-dependent lines as not measured, without emitting per-cycle derived numbers.
TEST(ReportTest, TextReportSaysWhenCountersWereNotMeasured)
{
    Report report = report_with_one_region("latency_only");
    report.environment.counter_access = CounterAccess::unavailable;
    report.regions.front().cycles = {};
    for (EventSummary& summary : report.regions.front().events)
        summary.range = {};

    const std::string text = as_text(report);

    EXPECT_TRUE(contains(text, "unavailable, latency only")) << text;
    EXPECT_TRUE(contains(text, "not measured")) << text;
    EXPECT_FALSE(contains(text, "per cycle")) << text;
}

// When invariant_timestamps is false the text report notes the lack of invariance next to the frequency,
// and the JSON report sets the same flag to false.
TEST(ReportTest, TextReportWarnsAboutTimestampsThatAreNotInvariant)
{
    Report report = report_with_one_region("timestamps");
    EXPECT_FALSE(contains(as_text(report), "not marked invariant"));

    report.environment.invariant_timestamps = false;

    EXPECT_TRUE(contains(as_text(report), "4,000.0 MHz (not marked invariant by the processor)"));
    EXPECT_TRUE(contains(as_json(report), "\"invariant_timestamps\": false"));
}

// The JSON report produced from the fixture is structurally valid and contains the region name, counter
// access and representative mean value.
TEST(ReportTest, JsonReportIsWellFormed)
{
    const std::string json = as_json(report_with_one_region("order_validation"));

    EXPECT_TRUE(is_structurally_valid_json(json)) << json;
    EXPECT_TRUE(contains(json, "\"name\": \"order_validation\"")) << json;
    EXPECT_TRUE(contains(json, "\"counter_access\": \"user_space\"")) << json;
    EXPECT_TRUE(contains(json, "\"mean\": 1234567.5")) << json;
}

/// Fixture that saves and restores LC_NUMERIC around each locale-sensitive test so changing locales does
/// not leak into other tests.
class NumericLocaleTest : public ::testing::Test
{
protected:
    /// Captures the current LC_NUMERIC value so it can be restored, defaulting to C if the query returns
    /// null.
    void SetUp() override
    {
        const char* current = std::setlocale(LC_NUMERIC, nullptr);
        previous_locale = current != nullptr ? current : "C";
    }

    /// Restores the previously captured LC_NUMERIC so subsequent tests run under the original locale.
    void TearDown() override { std::setlocale(LC_NUMERIC, previous_locale.c_str()); }

private:
    std::string previous_locale;
};

// Switches to a comma-decimal locale when available and verifies the JSON report still emits the dot as its
// decimal separator, skipping the test if no such locale is installed.
TEST_F(NumericLocaleTest, ReportUsesDotDecimalWhenTheProcessUsesComma)
{
    if (std::setlocale(LC_NUMERIC, "de_DE.UTF-8") == nullptr &&
        std::setlocale(LC_NUMERIC, "fr_FR.UTF-8") == nullptr)
        GTEST_SKIP() << "no supported comma-decimal locale is installed";

    Report report;
    report.environment.nanoseconds_per_tick = 1.5;
    const std::string json = as_json(report);

    EXPECT_TRUE(contains(json, R"("nanoseconds_per_tick": 1.5,)")) << json;
}

// The JSON report lists events in environment order and emits a well-formed per-event object with samples,
// minimum and mean values.
TEST(ReportTest, JsonReportNamesTheEvents)
{
    const std::string json = as_json(report_with_one_region("events"));

    EXPECT_TRUE(contains(json, R"("events": ["cycles", "instructions", "branches", "branch_misses"])"))
        << json;
    EXPECT_TRUE(contains(json, R"("instructions": {"samples": 1000, "minimum": 3000, "mean": 3000)")) << json;
    EXPECT_TRUE(contains(json, R"("branch_misses": {"samples": 1000, "minimum": 0, "mean": 5)")) << json;
}

// A default-constructed Report serialises to valid JSON with an empty regions array, so consumers can parse
// empty reports safely.
TEST(ReportTest, JsonReportWithoutRegionsIsWellFormed)
{
    const std::string json = as_json(Report{});

    EXPECT_TRUE(is_structurally_valid_json(json)) << json;
    EXPECT_TRUE(contains(json, "\"regions\": []")) << json;
}

// Region names containing quotes, backslashes and newlines are escaped so that the JSON remains
// structurally valid and includes the exact escape sequence.
TEST(ReportTest, JsonReportEscapesRegionNames)
{
    const std::string json = as_json(report_with_one_region("say \"hi\"\\now\n"));

    EXPECT_TRUE(is_structurally_valid_json(json)) << json;
    EXPECT_TRUE(contains(json, R"("say \"hi\"\\now\n")")) << json;
}

// Registering a region without measuring it keeps it visible in the collected report with zero samples and
// no interruptions, so callers see registered regions that never ran.
TEST(ReportTest, CollectedReportListsRegionsThatNeverRan)
{
    region("report.never_ran");

    const RegionReport never_ran = measured("report.never_ran");

    EXPECT_EQ(never_ran.latency_ns.samples, 0U);
    EXPECT_EQ(never_ran.interrupted_samples, 0U);
}

// When a child measurement starts inside a parent the parent discards its own sample, but the discarded
// sample still contributes to all_latency_ns and shows up in interrupted and disturbance counters and in
// the JSON.
TEST(ReportTest, DiscardedSamplesStillAppearInAllMeasuredLatency)
{
    configure(Options{});
    reset();
    Region& parent = region("report.parent_with_first_use");
    {
        const ScopedMeasurement measurement(parent);
        measure_spin("report.first_use_inside_parent", 10, 1);
    }

    const RegionReport result = measured("report.parent_with_first_use");
    EXPECT_EQ(result.latency_ns.samples, 0U);
    EXPECT_EQ(result.all_latency_ns.samples, 1U);
    EXPECT_EQ(result.interrupted_samples, 1U);
    EXPECT_EQ(result.instrument_disturbances, 1U);
    const std::string json = as_json(collect_report());
    EXPECT_TRUE(contains(json, R"("all_latency_ns": {"samples": 1)"));
    EXPECT_TRUE(contains(json, R"("instrument_disturbances": 1)"));
}

// A short-lived worker thread records samples that survive in environment.worker_counters until reset, with
// matching worker id, event counts bounded by latency samples, and JSON exposing worker_counters, and reset
// removes that entry.
TEST(ReportTest, FinishedWorkersRetainCounterProfilesUntilReset)
{
    reset();
    const Report before = collect_report();
    // Record five observations on a worker that exits before collection to test retention of its
    // profile.
    std::thread([] { measure_spin("report.finished_worker", 10, 5); }).join();

    const Report report = collect_report();
    const auto& profiles = report.environment.worker_counters;
    const auto& earlier_profiles = before.environment.worker_counters;
    ASSERT_EQ(profiles.size(), earlier_profiles.size() + 1);
    // Select the worker absent from the earlier snapshot so the newly finished worker can be checked
    // independently.
    const auto finished = std::find_if(
        profiles.begin(), profiles.end(),
        [&](const auto& profile)
        {
            // Compare worker identifiers to exclude profiles that were present before this worker
            // started.
            return std::none_of(earlier_profiles.begin(), earlier_profiles.end(),
                                [&](const auto& earlier) { return profile.worker_id == earlier.worker_id; });
        });
    ASSERT_NE(finished, profiles.end());
    EXPECT_GT(finished->worker_id, 0U);
    EXPECT_LE(finished->latency_samples, 5U);
    for (const auto& event : finished->events)
        EXPECT_LE(event.samples, finished->latency_samples);
    EXPECT_TRUE(contains(as_json(report), R"("worker_counters": [{"worker_id": )"));

    reset();
    const Report after_reset = collect_report();
    for (const auto& profile : after_reset.environment.worker_counters)
        EXPECT_NE(profile.worker_id, finished->worker_id);
}

// A measurement that ends with a timestamp earlier than the start increments invalid_timestamps and leaves
// both latency_ns and all_latency_ns empty so corrupt readings do not contaminate the distributions.
TEST(ReportTest, ABackwardsTimestampCannotPolluteEitherLatencyDistribution)
{
    Region& target = region("report.invalid_timestamp");
    Measurement begin = begin_measurement();
    begin.timestamp = std::numeric_limits<std::uint64_t>::max();
    end_measurement(target, begin);

    const RegionReport report = measured("report.invalid_timestamp");
    EXPECT_EQ(report.invalid_timestamps, 1U);
    EXPECT_EQ(report.latency_ns.samples, 0U);
    EXPECT_EQ(report.all_latency_ns.samples, 0U);
}

// Running a short measurement populates the environment with a non-empty timestamp source, positive
// nanoseconds per tick, default options and a measure_one_in value of one.
TEST(ReportTest, CollectedReportDescribesTheEnvironment)
{
    measure_spin("report.environment", 10, 10);

    const Environment environment = collect_report().environment;

    EXPECT_FALSE(environment.timestamp_source.empty());
    EXPECT_GT(environment.nanoseconds_per_tick, 0.0);
    EXPECT_TRUE(environment.interrupted_samples_discarded);
    EXPECT_EQ(environment.events, Options{}.events);
    EXPECT_FALSE(environment.kernel_mode_requested);
    EXPECT_FALSE(environment.kernel_mode_counted);
    EXPECT_EQ(environment.measure_one_in, 1U);
}

// Modes string reflects counter access and kernel mode state, reporting user mode only, the kernel refusal
// when requested but not granted, and user and kernel mode when both apply, with matching JSON flags.
TEST(ReportTest, ReportsSayWhatTheCountersCover)
{
    Report report = report_with_one_region("modes");
    EXPECT_TRUE(contains(as_text(report), "read in user space (RDPMC), user mode\n")) << as_text(report);

    report.environment.kernel_mode_requested = true;
    EXPECT_TRUE(contains(as_text(report), "user mode only (the kernel refused to count kernel mode)"));
    EXPECT_TRUE(contains(as_json(report), "\"kernel_mode_requested\": true"));
    EXPECT_TRUE(contains(as_json(report), "\"kernel_mode_counted\": false"));

    report.environment.kernel_mode_counted = true;
    EXPECT_TRUE(contains(as_text(report), "read in user space (RDPMC), user and kernel mode\n"));
    EXPECT_TRUE(contains(as_json(report), "\"kernel_mode_counted\": true"));
}

// When counter access is unavailable the text report must not describe modes even if kernel mode was
// requested, since no counters were actually read.
TEST(ReportTest, TextReportSaysNothingAboutModesWithoutCounters)
{
    Report report = report_with_one_region("no counters");
    report.environment.counter_access = CounterAccess::unavailable;
    report.environment.kernel_mode_requested = true;

    EXPECT_TRUE(contains(as_text(report), "unavailable, latency only\n")) << as_text(report);
}

// Sampling-related lines and JSON fields appear only when measure_one_in is greater than one, and skipped
// executions are then printed in text and JSON.
TEST(ReportTest, ReportsMentionSamplingOnlyWhenItIsOn)
{
    Report report = report_with_one_region("hot path");
    EXPECT_FALSE(contains(as_text(report), "sampling  ")) << as_text(report);
    EXPECT_FALSE(contains(as_text(report), "skipped"));
    EXPECT_TRUE(contains(as_json(report), "\"measure_one_in\": 1,"));
    EXPECT_TRUE(contains(as_json(report), "\"skipped_executions\": 0"));

    report.environment.measure_one_in = 1'000;
    report.regions.front().skipped_executions = 999'000;

    EXPECT_TRUE(
        contains(as_text(report), "sampling      one execution in 1,000 is measured, chosen at random\n"))
        << as_text(report);
    EXPECT_TRUE(contains(as_text(report), "skipped 999,000 (counted, not measured)"));
    EXPECT_TRUE(contains(as_json(report), "\"measure_one_in\": 1000"));
    EXPECT_TRUE(contains(as_json(report), "\"skipped_executions\": 999000"));
}

// The text report prints the number of measured threads with thousand separators, and additionally mentions
// threads without hardware counters when that count is nonzero, matching JSON fields.
TEST(ReportTest, TextReportSaysHowManyThreadsHadNoCounters)
{
    Report report = report_with_one_region("threads");
    report.environment.measured_threads = 1'200;
    EXPECT_TRUE(contains(as_text(report), "threads       1,200 measured\n")) << as_text(report);

    report.environment.threads_without_counters = 3;

    EXPECT_TRUE(
        contains(as_text(report), "1,200 measured, 3 of them without hardware counters (latency only)"));
    EXPECT_TRUE(contains(as_json(report), "\"measured_threads\": 1200"));
    EXPECT_TRUE(contains(as_json(report), "\"threads_without_counters\": 3"));
}
}  // namespace
}  // namespace cyclemeter::test
