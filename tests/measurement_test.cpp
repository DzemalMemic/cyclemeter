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
/// Fixture that resets configuration and sample state before every test, isolating the individual
/// measurement behaviour tests from one another.
class MeasurementTest : public ::testing::Test
{
protected:
    /// Restores the default options and clears any accumulated samples, so each test in this fixture starts
    /// from a known, empty state.
    void SetUp() override
    {
        configure(Options{});
        reset();
    }

    /// Configure Cyclemeter for this test so interrupted samples remain in the report distributions.
    static void keep_interrupted_samples()
    {
        Options options;
        options.discard_interrupted_samples = false;
        configure(options);
    }
};

// Reject a zero duration or size limit, bound the pilot calls and check that one valid batch contributes
// exactly one sample with the requested operation count.
TEST_F(MeasurementTest, BatchCalibrationIsBoundedAndOnlyTheBatchIsRecorded)
{
    keep_interrupted_samples();
    unsigned calls = 0;
    // Count callback invocations to distinguish calibration work from the operations in one recorded batch.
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

// Exercises stable_trials and warmup_converged edge cases, then checks warm_up rejects zero windows and
// that plan_batch stops at the given size when the target time cannot be reached.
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
    // Count calls to check that the warmup window limit bounds work even before stability is reached.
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

// A region measured with mixed batch sizes or a throwing batch body becomes incomplete with zero
// operations_per_sample, and the accounting of samples, discards and all_latency stays consistent across
// resets.
TEST_F(MeasurementTest, InconsistentAndFailedBatchesCannotBeCompared)
{
    keep_interrupted_samples();
    Region& block = region("mixed");
    // Use ten spin rounds per operation to establish a three-operation batch on the calling thread.
    measure_batch(block, 3, [] { spin(10); });
    // Start a second worker that records a four-operation batch under the same region to test
    // conflicting batch sizes. Repeat the same spin workload in the other worker so the batch size is
    // the relevant difference.
    std::thread worker([&] { measure_batch(block, 4, [] { spin(10); }); });
    worker.join();
    EXPECT_EQ(measured("mixed").operations_per_sample, 0U);
    EXPECT_EQ(measured("mixed").quality(), "incomplete");
    reset();
    // Record a complete two-operation batch before introducing a callback failure.
    measure_batch(block, 2, [] { spin(10); });
    EXPECT_EQ(measured("mixed").operations_per_sample, 2U);
    // Throw inside a batch to test the failure path with a previously successful observation.
    EXPECT_THROW(measure_batch(block, 2, [] { throw std::runtime_error("failed"); }), std::runtime_error);
    EXPECT_EQ(measured("mixed").operations_per_sample, 0U);
    EXPECT_EQ(measured("mixed").quality(), "incomplete");
    EXPECT_EQ(measured("mixed").latency_ns.samples, 1U);
    EXPECT_EQ(measured("mixed").discarded_samples, 1U);
    EXPECT_EQ(measured("mixed").all_latency_ns.samples, 2U);
    reset();
    // Fail the first batch after reset to check how incomplete work affects the new generation.
    EXPECT_THROW(measure_batch(block, 2, [] { throw std::runtime_error("failed"); }), std::runtime_error);
    EXPECT_EQ(measured("mixed").quality(), "incomplete");
    // Finish a valid batch after the failure to check whether the region still exposes incomplete
    // evidence.
    measure_batch(block, 2, [] { spin(10); });
    EXPECT_EQ(measured("mixed").operations_per_sample, 0U);
    EXPECT_EQ(measured("mixed").counter_eligible_samples, 1U);
}

// Two region() lookups with the same name return the same object while a different name yields a different
// one, confirming name-based identity.
TEST_F(MeasurementTest, SameNameAlwaysGivesTheSameRegion)
{
    EXPECT_EQ(&region("lookup.first"), &region("lookup.first"));
    EXPECT_NE(&region("lookup.first"), &region("lookup.second"));
}

// A hundred spin measurements record a hundred samples, so the sample count equals the number of
// executions.
TEST_F(MeasurementTest, EveryMeasurementBecomesOneSample)
{
    measure_spin("counting", 10, 100);

    EXPECT_EQ(executions_of(measured("counting")), 100U);
}

// While the ScopedMeasurement is alive the region has no samples, and after its scope ends exactly one
// sample is recorded, verifying RAII timing.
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
// Three iterations of CYCLEMETER_BEGIN/END and CYCLEMETER_SCOPE record three samples each under the macro's
// block name, confirming the macros map names to regions.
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

// After reset, a previously measured region still exists but reports zero executions, showing reset clears
// samples without removing regions.
TEST_F(MeasurementTest, ResetForgetsSamplesButKeepsRegions)
{
    measure_spin("forgotten", 10, 5);

    reset();

    EXPECT_EQ(executions_of(measured("forgotten")), 0U);
}

// A block that sleeps 20 milliseconds reports its latency minimum between 19.9 million and 500 million,
// confirming latency is expressed in nanoseconds.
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

// Measuring spins of 1000, 2000 and 3000 iterations shows the instruction-count means grow linearly with
// work, with equal steps within 0.1%.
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

// After many spin measurements the gap between the mean and the minimum instruction count is below one,
// showing the instruction count of a fixed block is essentially constant.
TEST_F(MeasurementTest, InstructionCountOfABlockIsRepeatable)
{
    SKIP_WITHOUT_HARDWARE_COUNTERS();
    SKIP_EXACT_COUNTS_UNDER_THREAD_SANITIZER();
    measure_spin("repeatable", 1000, 2000);

    const RangeSummary instructions = measured("repeatable").event(HardwareEvent::instructions);
    EXPECT_LT(instructions.mean - instructions.minimum, 1.0);
}

// A spin with four times the work gives roughly four times the median cycle count, confirming that measured
// cycles scale with the amount of work.
TEST_F(MeasurementTest, CyclesTrackTheWork)
{
    SKIP_WITHOUT_HARDWARE_COUNTERS();
    measure_spin("cycles.1000", 1000, 500);
    measure_spin("cycles.4000", 4000, 500);

    const double ratio = measured("cycles.4000").cycles.median / measured("cycles.1000").cycles.median;
    EXPECT_NEAR(ratio, 4.0, 0.4);
}

// Measuring a zero-work block gives a mean instruction count below sixteen and a median cycle count below
// five hundred, confirming the instrument compensates for its own overhead.
TEST_F(MeasurementTest, EmptyBlockCostsAlmostNothingAfterCompensation)
{
    SKIP_WITHOUT_HARDWARE_COUNTERS();
    SKIP_EXACT_COUNTS_UNDER_THREAD_SANITIZER();
    measure_spin("empty", 0, 2000);

    const RegionReport empty = measured("empty");
    EXPECT_LT(empty.event(HardwareEvent::instructions).mean, 16.0);
    EXPECT_LT(empty.cycles.median, 500.0);
}

// A sleeping measurement is flagged as interrupted and no latency sample is recorded, confirming the
// default discard-on-interrupt behaviour.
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

// When discard_interrupted_samples is off, a sleeping block is still flagged as interrupted but its latency
// sample is retained in the report.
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

// Configure throws invalid_argument when the requested event list exceeds kMaxHardwareEvents, preventing
// oversubscription of the available hardware counters.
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

// Configure throws invalid_argument when the event list contains the same hardware event twice, so
// duplicate selections cannot be installed.
TEST_F(MeasurementTest, RepeatedEventIsRejected)
{
    Options options;
    options.events = {HardwareEvent::cycles, HardwareEvent::instructions, HardwareEvent::cycles};

    EXPECT_THROW(configure(options), std::invalid_argument);
}

// After a thread measures, configure with a different event list throws logic_error while configure with
// the already-active default list is accepted.
TEST_F(MeasurementTest, EventsCannotChangeOnceAThreadMeasures)
{
    measure_spin("configure.already_measuring", 1, 1);
    Options other_events;
    other_events.events = {HardwareEvent::instructions};

    EXPECT_THROW(configure(other_events), std::logic_error);
    EXPECT_NO_THROW(configure(Options{}));
}

// A configure call that fails validation leaves the environment unchanged, so the discard-interrupted flag
// remains at its previous value.
TEST_F(MeasurementTest, RejectedOptionsChangeNothing)
{
    Options rejected;
    rejected.discard_interrupted_samples = false;
    rejected.events = {HardwareEvent::cycles, HardwareEvent::cycles};

    EXPECT_THROW(configure(rejected), std::invalid_argument);

    EXPECT_TRUE(collect_report().environment.interrupted_samples_discarded);
}

// A block that makes system calls shows an instruction minimum below the kernel's syscall cost, and the
// environment reports kernel_mode_counted as false.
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

// Instruction means of flat and enclosing blocks agree within 0.5%, showing inner measurements are
// subtracted from the enclosing counts.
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

// The enclosing block's median latency does not exceed roughly twice the flat median plus a small overhead,
// meaning instrument time is deducted from latency too.
TEST_F(MeasurementTest, EnclosingBlockLatencyLeavesOutTheInstrument)
{
    measure_flat_and_enclosing_blocks(300);

    const double flat = measured("nesting.flat").latency_ns.median;
    const double enclosing = measured("nesting.enclosing").latency_ns.median;

    EXPECT_LT(enclosing, flat * 2 + 2'000.0);
}

// An inner block nested inside an enclosing one reports the same instruction mean (within 16) as the same
// spin measured alone.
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

// Three levels of nesting (outer, middle, inner) still let the outer region's instruction mean match the
// flat equivalent within 0.5%.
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

// Calling prepare_region on a region before and after collecting its samples does not change the region's
// execution count or reported samples.
TEST_F(MeasurementTest, PrepareRegionPreservesSamplesWithoutAddingExecutions)
{
    Region& prepared = region("prepare.preserve");
    prepare_region(prepared);
    prepare_region(prepared);
    measure_spin("prepare.preserve", 10, 5);
    ASSERT_EQ(executions_of(measured("prepare.preserve")), 5U);

    prepare_region(prepared);
    EXPECT_EQ(executions_of(measured("prepare.preserve")), 5U);
}

// Preparing both regions before a nested measurement avoids the first-use allocation disturbance inside the
// first enclosing sample.
TEST_F(MeasurementTest, PrepareRegionMovesFirstUseAllocationOutsideTheEnclosingBlock)
{
    Region& enclosing = region("prepare.first_use.enclosing");
    Region& inner = region("prepare.first_use.inner");

    // Prepare both regions on the worker before nesting the scopes so initial storage allocation stays
    // outside the timing window.
    std::thread worker(
        [&]
        {
            prepare_region(enclosing);
            prepare_region(inner);
            const ScopedMeasurement whole(enclosing);
            const ScopedMeasurement part(inner);
            spin(10);
        });
    worker.join();

    const RegionReport prepared = measured("prepare.first_use.enclosing");
    EXPECT_EQ(executions_of(prepared), 1U);
    EXPECT_EQ(prepared.instrument_disturbances, 0U)
        << "prepare_region should allocate the inner region before the first parent sample";
}

// After reset, re-preparing the two regions lets a nested measurement run disturbance-free, because
// prepare_region takes the generation bump into account.
TEST_F(MeasurementTest, PrepareRegionAppliesPendingResetBeforeNestedMeasurement)
{
    Region& enclosing = region("prepare.reset.enclosing");
    Region& inner = region("prepare.reset.inner");

    prepare_region(enclosing);
    prepare_region(inner);
    {
        const ScopedMeasurement whole(enclosing);
        const ScopedMeasurement part(inner);
        spin(10);
    }

    reset();
    prepare_region(enclosing);
    prepare_region(inner);

    for (int repetition = 0; repetition < 3; ++repetition)
    {
        const ScopedMeasurement whole(enclosing);
        const ScopedMeasurement part(inner);
        spin(10);
    }

    const RegionReport prepared = measured("prepare.reset.enclosing");
    EXPECT_EQ(executions_of(prepared), 3U);
    EXPECT_EQ(prepared.instrument_disturbances, 0U);
}

// A worker thread that never called prepare_region still shows the first-use disturbance on its enclosing
// block, even though the main thread had prepared the regions.
TEST_F(MeasurementTest, PrepareRegionIsThreadLocalAndDoesNotPrepareOtherThreads)
{
    Region& enclosing = region("prepare.thread_local.enclosing");
    Region& inner = region("prepare.thread_local.inner");

    prepare_region(enclosing);
    prepare_region(inner);

    // Repeat the nested scopes on a separate thread to distinguish first-use interference from
    // subsequent measurements.
    std::thread worker(
        [&]
        {
            for (int repetition = 0; repetition < 3; ++repetition)
            {
                const ScopedMeasurement whole(enclosing);
                const ScopedMeasurement part(inner);
                spin(10);
            }
        });
    worker.join();

    const RegionReport unprepared = measured("prepare.thread_local.enclosing");
    EXPECT_EQ(executions_of(unprepared), 3U);
    EXPECT_GE(unprepared.instrument_disturbances, 1U)
        << "a thread that never called prepare_region must still see the first-use disturbance";
}

// First use of the nested region allocates thread-local storage. Check that the enclosing sample is marked
// interrupted and excluded from the retained latency distribution.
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
