#include "support.h"

#include <cyclemeter/cyclemeter.h>
#include <cyclemeter/report.h>

#include <gtest/gtest.h>

#include <cstdint>
#include <stdexcept>
#include <thread>

namespace cyclemeter::test
{
namespace
{
class SamplingTest : public ::testing::Test
{
protected:
    void SetUp() override
    {
        configure(Options{});
        reset();
    }
    void TearDown() override { configure(Options{}); }

    static void measure_one_execution_in(std::uint32_t executions)
    {
        Options options;
        options.measure_one_in = executions;
        configure(options);
    }
};

TEST_F(SamplingTest, NothingIsSkippedUnlessSamplingIsOn)
{
    measure_spin("sampling.off", 10, 100);

    const RegionReport region = measured("sampling.off");

    EXPECT_EQ(executions_of(region), 100U);
    EXPECT_EQ(region.skipped_executions, 0U);
}

TEST_F(SamplingTest, EveryExecutionIsEitherMeasuredOrSkipped)
{
    measure_one_execution_in(10);
    measure_spin("sampling.accounting", 10, 10'000);

    const RegionReport region = measured("sampling.accounting");

    EXPECT_EQ(executions_of(region) + region.skipped_executions, 10'000U);
}

TEST_F(SamplingTest, AboutOneExecutionInTheChosenNumberIsMeasured)
{
    measure_one_execution_in(10);
    measure_spin("sampling.share", 10, 10'000);

    const std::uint64_t measured_executions = executions_of(measured("sampling.share"));

    EXPECT_GT(measured_executions, 800U);
    EXPECT_LT(measured_executions, 1'200U);
}

TEST_F(SamplingTest, RegularCallPatternDoesNotFallInStepWithSampling)
{
    Region& odd_calls = region("sampling.odd_calls");
    Region& even_calls = region("sampling.even_calls");
    measure_one_execution_in(2);

    // Measuring exactly every second execution would see one of these regions and never the other.
    for (int round = 0; round < 4'000; ++round)
    {
        {
            const ScopedMeasurement odd(odd_calls);
            spin(10);
        }
        {
            const ScopedMeasurement even(even_calls);
            spin(10);
        }
    }

    EXPECT_GT(executions_of(measured("sampling.odd_calls")), 1'000U);
    EXPECT_GT(executions_of(measured("sampling.even_calls")), 1'000U);
}

TEST_F(SamplingTest, MeasuredExecutionsCountTheSameInstructionsAsWithoutSampling)
{
    SKIP_WITHOUT_HARDWARE_COUNTERS();
    SKIP_EXACT_COUNTS_UNDER_THREAD_SANITIZER();
    measure_spin("sampling.every_execution", 1000, 500);
    measure_one_execution_in(8);
    measure_spin("sampling.one_in_eight", 1000, 4'000);

    const RangeSummary every = measured("sampling.every_execution").event(HardwareEvent::instructions);
    const RangeSummary sampled = measured("sampling.one_in_eight").event(HardwareEvent::instructions);

    EXPECT_NEAR(sampled.minimum, every.minimum, 8.0);
}

TEST_F(SamplingTest, EnclosingBlockDoesNotPayForSkippedMeasurementsInside)
{
    SKIP_WITHOUT_HARDWARE_COUNTERS();
    SKIP_EXACT_COUNTS_UNDER_THREAD_SANITIZER();
    SKIP_NESTED_COUNTS_UNDER_ADDRESS_SANITIZER();
    Region& flat = region("sampling.flat");
    Region& enclosing = region("sampling.enclosing");
    Region& inner = region("sampling.inner");
    constexpr int kInnerBlocks = 50;

    for (int repetition = 0; repetition < 300; ++repetition)
    {
        const ScopedMeasurement whole(flat);
        spin(1000);
        for (int block = 0; block < kInnerBlocks; ++block)
            spin(20);
    }
    measure_one_execution_in(4);
    for (int repetition = 0; repetition < 1'200; ++repetition)
    {
        const ScopedMeasurement whole(enclosing);
        spin(1000);
        for (int block = 0; block < kInnerBlocks; ++block)
        {
            const Measurement part = begin_measurement();
            spin(20);
            end_measurement(inner, part);
        }
    }

    const double flat_instructions = measured("sampling.flat").event(HardwareEvent::instructions).mean;
    const double enclosing_instructions =
        measured("sampling.enclosing").event(HardwareEvent::instructions).mean;

    EXPECT_GT(measured("sampling.inner").skipped_executions, 0U);
    EXPECT_NEAR(enclosing_instructions, flat_instructions, flat_instructions * 0.01);
}

TEST_F(SamplingTest, FirstExecutionOfAThreadIsNoMoreLikelyToBeMeasuredThanOthers)
{
    measure_one_execution_in(1'000);

    // 200 executions in all: measuring the first one of every thread would give 20 samples.
    for (int thread = 0; thread < 20; ++thread)
    {
        std::thread worker([] { measure_spin("sampling.short_threads", 10, 10); });
        worker.join();
    }

    const RegionReport region = measured("sampling.short_threads");
    EXPECT_LE(executions_of(region), 3U);
    EXPECT_EQ(executions_of(region) + region.skipped_executions, 200U);
}

TEST_F(SamplingTest, RegionThatWasOnlySkippedIsStillReported)
{
    measure_one_execution_in(1'000'000'000);
    measure_spin("sampling.only_skipped", 10, 10);

    const RegionReport region = measured("sampling.only_skipped");

    EXPECT_EQ(region.latency_ns.samples, 0U);
    EXPECT_EQ(region.skipped_executions, 10U);
}

TEST_F(SamplingTest, SmallerIntervalTakesEffectAtOnce)
{
    measure_one_execution_in(1'000'000);
    measure_spin("sampling.rarely", 10, 100);

    measure_one_execution_in(1);
    measure_spin("sampling.every_execution_again", 10, 100);

    const RegionReport region = measured("sampling.every_execution_again");
    EXPECT_EQ(executions_of(region), 100U);
    EXPECT_EQ(region.skipped_executions, 0U);
}

TEST_F(SamplingTest, ResetForgetsSkippedExecutions)
{
    measure_one_execution_in(4);
    measure_spin("sampling.reset", 10, 1'000);

    reset();

    EXPECT_EQ(measured("sampling.reset").skipped_executions, 0U);
}

TEST_F(SamplingTest, SkippedExecutionsOfFinishedThreadsAreKept)
{
    measure_one_execution_in(5);

    std::thread worker([] { measure_spin("sampling.finished_thread", 10, 1'000); });
    worker.join();

    const RegionReport region = measured("sampling.finished_thread");
    EXPECT_GT(region.skipped_executions, 0U);
    EXPECT_EQ(executions_of(region) + region.skipped_executions, 1'000U);
}

TEST_F(SamplingTest, ScopedIntervalOfZeroIsRejected)
{
    Region& rejected = region("sampling.per_scope_zero");

    EXPECT_THROW({ const ScopedMeasurement bad(rejected, 0); }, std::invalid_argument);
    const RegionReport report = measured("sampling.per_scope_zero");
    EXPECT_EQ(report.latency_ns.samples, 0U);
    EXPECT_EQ(report.skipped_executions, 0U);
}

TEST_F(SamplingTest, InterleavedScopedIntervalsDoNotInfluenceEachOtherOrGlobal)
{
    measure_one_execution_in(1'000'000);
    Region& one_in_two = region("sampling.interleaved.half");
    Region& one_in_eight = region("sampling.interleaved.eighth");
    Region& only_global = region("sampling.interleaved.global");

    for (int repetition = 0; repetition < 8'000; ++repetition)
    {
        {
            const ScopedMeasurement half_scope(one_in_two, 2);
            spin(10);
        }
        {
            const ScopedMeasurement eighth_scope(one_in_eight, 8);
            spin(10);
        }
        {
            const ScopedMeasurement global_scope(only_global);
            spin(10);
        }
    }

    const RegionReport half = measured("sampling.interleaved.half");
    const RegionReport eighth = measured("sampling.interleaved.eighth");
    const RegionReport global_region = measured("sampling.interleaved.global");

    // Exact accounting per region, independent of the others.
    EXPECT_EQ(executions_of(half) + half.skipped_executions, 8'000U);
    EXPECT_EQ(executions_of(eighth) + eighth.skipped_executions, 8'000U);
    EXPECT_EQ(executions_of(global_region) + global_region.skipped_executions, 8'000U);

    // Each region observes its own scoped interval only.
    EXPECT_GT(executions_of(half), 3'600U);
    EXPECT_LT(executions_of(half), 4'400U);
    EXPECT_GT(executions_of(eighth), 800U);
    EXPECT_LT(executions_of(eighth), 1'200U);
    // The global-only region keeps obeying the global interval (one in a million).
    EXPECT_LE(executions_of(global_region), 5U);
}

TEST_F(SamplingTest, ScopedIntervalChangeTakesEffectAtOnce)
{
    Region& switched = region("sampling.per_scope_switch");

    for (int repetition = 0; repetition < 100; ++repetition)
    {
        const ScopedMeasurement scoped(switched, 1'000'000);
        spin(10);
    }
    const auto previous = executions_of(measured("sampling.per_scope_switch"));
    EXPECT_LT(previous, 10U);
    for (int repetition = 0; repetition < 100; ++repetition)
    {
        const ScopedMeasurement scoped(switched, 1);
        spin(10);
    }

    const RegionReport report = measured("sampling.per_scope_switch");
    EXPECT_EQ(executions_of(report), previous + 100U);
    EXPECT_EQ(executions_of(report) + report.skipped_executions, 200U);
}

TEST_F(SamplingTest, ResetAlsoForgetsScopedSkippedExecutions)
{
    Region& to_reset = region("sampling.per_scope_reset");
    for (int repetition = 0; repetition < 1'000; ++repetition)
    {
        const ScopedMeasurement scoped(to_reset, 4);
        spin(10);
    }

    EXPECT_GT(measured("sampling.per_scope_reset").skipped_executions, 0U);
    reset();

    const RegionReport report = measured("sampling.per_scope_reset");
    EXPECT_EQ(report.skipped_executions, 0U);
    EXPECT_EQ(report.latency_ns.samples, 0U);
}

TEST_F(SamplingTest, ScopedSkippedExecutionsOfFinishedThreadsAreKept)
{
    std::thread worker(
        []
        {
            Region& worker_region = region("sampling.per_scope_finished");
            for (int repetition = 0; repetition < 1'000; ++repetition)
            {
                const ScopedMeasurement scoped(worker_region, 5);
                spin(10);
            }
        });
    worker.join();

    const RegionReport report = measured("sampling.per_scope_finished");
    EXPECT_GT(report.skipped_executions, 0U);
    EXPECT_GT(executions_of(report), 0U);
    EXPECT_EQ(executions_of(report) + report.skipped_executions, 1'000U);
}

TEST_F(SamplingTest, IntervalOfZeroIsRejected)
{
    Options options;
    options.measure_one_in = 0;

    EXPECT_THROW(configure(options), std::invalid_argument);
    EXPECT_EQ(collect_report().environment.measure_one_in, 1U);
}

TEST_F(SamplingTest, ReportNamesTheInterval)
{
    measure_spin("sampling.already_measuring", 10, 10);

    EXPECT_NO_THROW(measure_one_execution_in(250));

    EXPECT_EQ(collect_report().environment.measure_one_in, 250U);
}
}  // namespace
}  // namespace cyclemeter::test
