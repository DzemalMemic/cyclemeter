#include "support.h"

#include <cyclemeter/benchmark.h>
#include <cyclemeter/cyclemeter.h>
#include <cyclemeter/report.h>

#include <gtest/gtest.h>

#include <chrono>
#include <stdexcept>
#include <thread>

namespace cyclemeter::test
{
namespace
{
class MeasurementTest : public ::testing::Test
{
protected:
    void SetUp() override
    {
        configure(Options{});
        reset();
    }

    static void keep_interrupted_samples()
    {
        Options options;
        options.discard_interrupted_samples = false;
        configure(options);
    }
};

TEST_F(MeasurementTest, BatchCalibrationIsBoundedAndOnlyTheBatchIsRecorded)
{
    keep_interrupted_samples();
    unsigned calls = 0;
    const auto work = [&] { ++calls; };
    EXPECT_THROW(choose_batch_size(work, std::chrono::nanoseconds(0)), std::invalid_argument);
    EXPECT_THROW(choose_batch_size(work, std::chrono::seconds(1), 0), std::invalid_argument);
    const auto size = choose_batch_size(work, std::chrono::hours(1), 7);
    ASSERT_EQ(size, 7U);
    EXPECT_EQ(calls, 5U * (1 + 2 + 4 + 7));
    calls = 0;
    Region& block = region("batch");
    EXPECT_THROW(measure_batch(block, 0, work), std::invalid_argument);
    measure_batch(block, size, work);
    EXPECT_EQ(calls, size);
    EXPECT_EQ(executions_of(measured("batch")), 1U);
    EXPECT_EQ(measured("batch").operations_per_sample, size);
}

TEST_F(MeasurementTest, BatchTrialsAndWarmupRespectNoiseAndWorkLimits)
{
    using Tick = std::chrono::steady_clock::duration;
    EXPECT_TRUE(detail::stable_trials({Tick(1), Tick(98), Tick(100), Tick(103), Tick(200)}));
    EXPECT_FALSE(detail::stable_trials({Tick(1), Tick(98), Tick(100), Tick(104), Tick(200)}));
    EXPECT_FALSE(detail::stable_trials({}));
    EXPECT_TRUE(detail::warmup_converged({Tick(50), Tick(51), Tick(50)}));
    EXPECT_FALSE(detail::warmup_converged({Tick(52), Tick(50), Tick(50)}));
    EXPECT_TRUE(detail::warmup_converged({Tick(103), Tick(102), Tick(100)}));
    EXPECT_FALSE(detail::warmup_converged({}));
    unsigned calls = 0;
    const auto work = [&] { ++calls; };
    EXPECT_THROW(warm_up(work, 0), std::invalid_argument);
    const auto warmup = warm_up(work, 2);
    EXPECT_EQ(calls, 10U);
    EXPECT_FALSE(warmup.stable);
    EXPECT_EQ(warmup.windows, 2U);
    const auto plan = plan_batch(work, std::chrono::hours(1), 3);
    EXPECT_EQ(plan.size, 3U);
    EXPECT_FALSE(plan.target_reached);
}

TEST_F(MeasurementTest, InconsistentAndFailedBatchesCannotBeCompared)
{
    keep_interrupted_samples();
    Region& block = region("mixed");
    measure_batch(block, 3, [] { spin(10); });
    std::thread worker([&] { measure_batch(block, 4, [] { spin(10); }); });
    worker.join();
    EXPECT_EQ(measured("mixed").operations_per_sample, 0U);
    EXPECT_EQ(measured("mixed").quality(), "incomplete");
    reset();
    measure_batch(block, 2, [] { spin(10); });
    EXPECT_EQ(measured("mixed").operations_per_sample, 2U);
    EXPECT_THROW(measure_batch(block, 2, [] { throw std::runtime_error("failed"); }), std::runtime_error);
    EXPECT_EQ(measured("mixed").operations_per_sample, 0U);
    EXPECT_EQ(measured("mixed").quality(), "incomplete");
    EXPECT_EQ(measured("mixed").latency_ns.samples, 1U);
    EXPECT_EQ(measured("mixed").discarded_samples, 1U);
    EXPECT_EQ(measured("mixed").all_latency_ns.samples, 2U);
    reset();
    EXPECT_THROW(measure_batch(block, 2, [] { throw std::runtime_error("failed"); }), std::runtime_error);
    EXPECT_EQ(measured("mixed").quality(), "incomplete");
    measure_batch(block, 2, [] { spin(10); });
    EXPECT_EQ(measured("mixed").operations_per_sample, 0U);
    EXPECT_EQ(measured("mixed").counter_eligible_samples, 1U);
}

TEST_F(MeasurementTest, SameNameAlwaysGivesTheSameRegion)
{
    EXPECT_EQ(&region("lookup.first"), &region("lookup.first"));
    EXPECT_NE(&region("lookup.first"), &region("lookup.second"));
}

TEST_F(MeasurementTest, EveryMeasurementBecomesOneSample)
{
    measure_spin("counting", 10, 100);

    EXPECT_EQ(executions_of(measured("counting")), 100U);
}

TEST_F(MeasurementTest, ScopedMeasurementRecordsWhenItsScopeEnds)
{
    Region& block = region("scoped");
    {
        const ScopedMeasurement measurement(block);
        EXPECT_EQ(executions_of(measured("scoped")), 0U);
        spin(10);
    }

    EXPECT_EQ(executions_of(measured("scoped")), 1U);
}

#if !defined(CYCLEMETER_DISABLED)
TEST_F(MeasurementTest, MacrosRecordUnderTheNameOfTheBlock)
{
    for (int repetition = 0; repetition < 3; ++repetition)
    {
        CYCLEMETER_BEGIN(macro_block);
        spin(10);
        CYCLEMETER_END(macro_block);

        CYCLEMETER_SCOPE(macro_scope);
        spin(10);
    }

    EXPECT_EQ(executions_of(measured("macro_block")), 3U);
    EXPECT_EQ(executions_of(measured("macro_scope")), 3U);
}
#endif

TEST_F(MeasurementTest, ResetForgetsSamplesButKeepsRegions)
{
    measure_spin("forgotten", 10, 5);

    reset();

    EXPECT_EQ(executions_of(measured("forgotten")), 0U);
}

TEST_F(MeasurementTest, LatencyIsReportedInNanoseconds)
{
    keep_interrupted_samples();
    Region& block = region("sleeping_latency");
    {
        const ScopedMeasurement measurement(block);
        std::this_thread::sleep_for(std::chrono::milliseconds(20));
    }

    const RegionReport sleeping = measured("sleeping_latency");
    EXPECT_GE(sleeping.latency_ns.minimum, 19.9e6);
    EXPECT_LT(sleeping.latency_ns.minimum, 500e6);
}

TEST_F(MeasurementTest, InstructionsGrowInStepWithTheWork)
{
    SKIP_WITHOUT_HARDWARE_COUNTERS();
    measure_spin("work.1000", 1000, 500);
    measure_spin("work.2000", 2000, 500);
    measure_spin("work.3000", 3000, 500);

    const double first_step = measured("work.2000").event(HardwareEvent::instructions).mean -
                              measured("work.1000").event(HardwareEvent::instructions).mean;
    const double second_step = measured("work.3000").event(HardwareEvent::instructions).mean -
                               measured("work.2000").event(HardwareEvent::instructions).mean;

    EXPECT_GT(first_step, 3'000.0);
    EXPECT_NEAR(first_step, second_step, first_step * 0.001);
}

TEST_F(MeasurementTest, InstructionCountOfABlockIsRepeatable)
{
    SKIP_WITHOUT_HARDWARE_COUNTERS();
    SKIP_EXACT_COUNTS_UNDER_THREAD_SANITIZER();
    measure_spin("repeatable", 1000, 2000);

    const RangeSummary instructions = measured("repeatable").event(HardwareEvent::instructions);
    EXPECT_LT(instructions.mean - instructions.minimum, 1.0);
}

TEST_F(MeasurementTest, CyclesTrackTheWork)
{
    SKIP_WITHOUT_HARDWARE_COUNTERS();
    measure_spin("cycles.1000", 1000, 500);
    measure_spin("cycles.4000", 4000, 500);

    const double ratio = measured("cycles.4000").cycles.median / measured("cycles.1000").cycles.median;
    EXPECT_NEAR(ratio, 4.0, 0.4);
}

TEST_F(MeasurementTest, EmptyBlockCostsAlmostNothingAfterCompensation)
{
    SKIP_WITHOUT_HARDWARE_COUNTERS();
    SKIP_EXACT_COUNTS_UNDER_THREAD_SANITIZER();
    measure_spin("empty", 0, 2000);

    const RegionReport empty = measured("empty");
    EXPECT_LT(empty.event(HardwareEvent::instructions).mean, 16.0);
    EXPECT_LT(empty.cycles.median, 500.0);
}

TEST_F(MeasurementTest, BlockThatSleepsIsLeftOutAsInterrupted)
{
    SKIP_WITHOUT_HARDWARE_COUNTERS();
    Region& block = region("sleeping_discarded");
    {
        const ScopedMeasurement measurement(block);
        std::this_thread::sleep_for(std::chrono::milliseconds(2));
    }

    const RegionReport sleeping = measured("sleeping_discarded");
    EXPECT_EQ(sleeping.interrupted_samples, 1U);
    EXPECT_EQ(sleeping.latency_ns.samples, 0U);
}

TEST_F(MeasurementTest, InterruptedSamplesAreKeptOnRequest)
{
    SKIP_WITHOUT_HARDWARE_COUNTERS();
    keep_interrupted_samples();
    Region& block = region("sleeping_kept");
    {
        const ScopedMeasurement measurement(block);
        std::this_thread::sleep_for(std::chrono::milliseconds(2));
    }

    const RegionReport sleeping = measured("sleeping_kept");
    EXPECT_EQ(sleeping.interrupted_samples, 1U);
    EXPECT_EQ(sleeping.latency_ns.samples, 1U);
}

TEST_F(MeasurementTest, MoreEventsThanCountersAreRejected)
{
    Options options;
    options.events = {HardwareEvent::cycles,           HardwareEvent::instructions,
                      HardwareEvent::branches,         HardwareEvent::branch_misses,
                      HardwareEvent::cache_references, HardwareEvent::cache_misses,
                      HardwareEvent::l1_data_misses};
    ASSERT_GT(options.events.size(), kMaxHardwareEvents);

    EXPECT_THROW(configure(options), std::invalid_argument);
}

TEST_F(MeasurementTest, RepeatedEventIsRejected)
{
    Options options;
    options.events = {HardwareEvent::cycles, HardwareEvent::instructions, HardwareEvent::cycles};

    EXPECT_THROW(configure(options), std::invalid_argument);
}

TEST_F(MeasurementTest, EventsCannotChangeOnceAThreadMeasures)
{
    measure_spin("configure.already_measuring", 1, 1);
    Options other_events;
    other_events.events = {HardwareEvent::instructions};

    EXPECT_THROW(configure(other_events), std::logic_error);
    EXPECT_NO_THROW(configure(Options{}));
}

TEST_F(MeasurementTest, RejectedOptionsChangeNothing)
{
    Options rejected;
    rejected.discard_interrupted_samples = false;
    rejected.events = {HardwareEvent::cycles, HardwareEvent::cycles};

    EXPECT_THROW(configure(rejected), std::invalid_argument);

    EXPECT_TRUE(collect_report().environment.interrupted_samples_discarded);
}

TEST_F(MeasurementTest, WorkOfTheKernelIsNotCountedByDefault)
{
    SKIP_WITHOUT_HARDWARE_COUNTERS();
    SKIP_EXACT_COUNTS_UNDER_THREAD_SANITIZER();
    Region& block = region("kernel.not_counted");
    constexpr double kFewerThanTheKernelNeedsForItsSystemCalls = 1'000.0;

    for (int sample = 0; sample < 200; ++sample)
    {
        const ScopedMeasurement measurement(block);
        make_system_calls(20);
    }

    EXPECT_LT(measured("kernel.not_counted").event(HardwareEvent::instructions).minimum,
              kFewerThanTheKernelNeedsForItsSystemCalls);
    EXPECT_FALSE(collect_report().environment.kernel_mode_counted);
}

/// The same work twice: once measured as one block, once with ten measured blocks inside it.
void measure_flat_and_enclosing_blocks(int repetitions)
{
    Region& flat = region("nesting.flat");
    Region& enclosing = region("nesting.enclosing");
    Region& inner = region("nesting.inner");
    constexpr int kInnerBlocks = 10;

    for (int repetition = 0; repetition < repetitions; ++repetition)
    {
        {
            const ScopedMeasurement whole(flat);
            spin(1000);
            for (int block = 0; block < kInnerBlocks; ++block)
                spin(100);
        }
        {
            const ScopedMeasurement whole(enclosing);
            spin(1000);
            for (int block = 0; block < kInnerBlocks; ++block)
            {
                const ScopedMeasurement part(inner);
                spin(100);
            }
        }
    }
}

TEST_F(MeasurementTest, EnclosingBlockDoesNotPayForTheMeasurementsInside)
{
    SKIP_WITHOUT_HARDWARE_COUNTERS();
    SKIP_EXACT_COUNTS_UNDER_THREAD_SANITIZER();
    SKIP_NESTED_COUNTS_UNDER_ADDRESS_SANITIZER();
    measure_flat_and_enclosing_blocks(300);

    const double flat = measured("nesting.flat").event(HardwareEvent::instructions).mean;
    const double enclosing = measured("nesting.enclosing").event(HardwareEvent::instructions).mean;

    EXPECT_NEAR(enclosing, flat, flat * 0.005);
}

TEST_F(MeasurementTest, EnclosingBlockLatencyLeavesOutTheInstrument)
{
    measure_flat_and_enclosing_blocks(300);

    const double flat = measured("nesting.flat").latency_ns.median;
    const double enclosing = measured("nesting.enclosing").latency_ns.median;

    EXPECT_LT(enclosing, flat * 2 + 2'000.0);
}

TEST_F(MeasurementTest, InnerBlocksAreMeasuredAsUsualInsideAnother)
{
    SKIP_WITHOUT_HARDWARE_COUNTERS();
    SKIP_EXACT_COUNTS_UNDER_THREAD_SANITIZER();
    measure_spin("nesting.alone", 100, 300);
    measure_flat_and_enclosing_blocks(30);

    const double alone = measured("nesting.alone").event(HardwareEvent::instructions).mean;
    const double inside = measured("nesting.inner").event(HardwareEvent::instructions).mean;

    EXPECT_NEAR(inside, alone, 16.0);
}

TEST_F(MeasurementTest, BlocksCanBeNestedThreeDeep)
{
    SKIP_WITHOUT_HARDWARE_COUNTERS();
    SKIP_EXACT_COUNTS_UNDER_THREAD_SANITIZER();
    Region& flat = region("depth.flat");
    Region& outer = region("depth.outer");
    Region& middle = region("depth.middle");
    Region& inner = region("depth.inner");

    for (int repetition = 0; repetition < 300; ++repetition)
    {
        {
            const ScopedMeasurement whole(flat);
            for (int block = 0; block < 12; ++block)
                spin(200);
        }
        {
            const ScopedMeasurement whole(outer);
            for (int half = 0; half < 3; ++half)
            {
                const ScopedMeasurement part(middle);
                for (int block = 0; block < 4; ++block)
                {
                    const ScopedMeasurement piece(inner);
                    spin(200);
                }
            }
        }
    }

    const double flat_instructions = measured("depth.flat").event(HardwareEvent::instructions).mean;
    const double outer_instructions = measured("depth.outer").event(HardwareEvent::instructions).mean;
    EXPECT_NEAR(outer_instructions, flat_instructions, flat_instructions * 0.005);
}

TEST_F(MeasurementTest, FirstUseOfARegionInsideABlockLeavesThatSampleOut)
{
    Region& enclosing = region("first_use.enclosing");
    Region& inner = region("first_use.inner");
    for (int repetition = 0; repetition < 3; ++repetition)
    {
        const ScopedMeasurement whole(enclosing);
        const ScopedMeasurement part(inner);
        spin(10);
    }

    const RegionReport first_use = measured("first_use.enclosing");
    EXPECT_EQ(executions_of(first_use), 3U);
    EXPECT_GE(first_use.interrupted_samples, 1U)
        << "the instrument set up the inner region inside the first sample";
    EXPECT_LE(first_use.latency_ns.samples, 2U);
}
}  // namespace
}  // namespace cyclemeter::test
