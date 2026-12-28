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
/// Restore default options before and after sampling tests and clear observations on entry so each case
/// starts with independent counts.
class SamplingTest : public ::testing::Test
{
protected:
    /// Before each test, resets to default options and clears accumulated samples so sampling settings
    /// start from a known state.
    void SetUp() override
    {
        configure(Options{});
        reset();
    }
    /// Restores default options after each test so sampling intervals set by this test do not leak into the
    /// next.
    void TearDown() override { configure(Options{}); }

    /// Use executions as the sampling interval N. On average, the sampler selects about one call in N.
    static void measure_one_execution_in(std::uint32_t executions)
    {
        Options options;
        options.measure_one_in = executions;
        configure(options);
    }
};

// With the default interval of one, all 100 calls are measured and skipped_executions stays zero.
TEST_F(SamplingTest, NothingIsSkippedUnlessSamplingIsOn)
{
    measure_spin("sampling.off", 10, 100);

    const RegionReport region = measured("sampling.off");

    EXPECT_EQ(executions_of(region), 100U);
    EXPECT_EQ(region.skipped_executions, 0U);
}

// Under one-in-ten sampling across ten thousand executions, measured plus skipped equals the total,
// confirming no execution is unaccounted for.
TEST_F(SamplingTest, EveryExecutionIsEitherMeasuredOrSkipped)
{
    measure_one_execution_in(10);
    measure_spin("sampling.accounting", 10, 10'000);

    const RegionReport region = measured("sampling.accounting");

    EXPECT_EQ(executions_of(region) + region.skipped_executions, 10'000U);
}

// With a one-in-ten interval, about ten percent of ten thousand executions are measured, staying within 800
// to 1200.
TEST_F(SamplingTest, AboutOneExecutionInTheChosenNumberIsMeasured)
{
    measure_one_execution_in(10);
    measure_spin("sampling.share", 10, 10'000);

    const std::uint64_t measured_executions = executions_of(measured("sampling.share"));

    EXPECT_GT(measured_executions, 800U);
    EXPECT_LT(measured_executions, 1'200U);
}

// Alternate two regions at a one-in-two rate and require substantial counts for both to catch a periodic
// sampler that systematically misses one region.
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

// The minimum instruction count of a sampled region matches an unsampled baseline within eight, so the
// chosen samples measure the same work.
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

// Even when inner measurements are mostly skipped, the enclosing block's instruction mean stays within one
// percent of the flat baseline, showing skipped work is still subtracted correctly.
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

// Start twenty short-lived threads at a one-in-a-thousand rate and check for at most three samples to
// detect an unintended forced first sample per thread.
TEST_F(SamplingTest, FirstExecutionOfAThreadIsNoMoreLikelyToBeMeasuredThanOthers)
{
    measure_one_execution_in(1'000);

    // 200 executions in all: measuring the first one of every thread would give 20 samples.
    for (int thread = 0; thread < 20; ++thread)
    {
        // Run ten calls in a new thread to expose any bias toward selecting the first invocation.
        std::thread worker([] { measure_spin("sampling.short_threads", 10, 10); });
        worker.join();
    }

    const RegionReport region = measured("sampling.short_threads");
    EXPECT_LE(executions_of(region), 3U);
    EXPECT_EQ(executions_of(region) + region.skipped_executions, 200U);
}

// With an enormous interval, a region whose executions are all skipped still appears in the report with
// zero latency samples and the full skip count.
TEST_F(SamplingTest, RegionThatWasOnlySkippedIsStillReported)
{
    measure_one_execution_in(1'000'000'000);
    measure_spin("sampling.only_skipped", 10, 10);

    const RegionReport region = measured("sampling.only_skipped");

    EXPECT_EQ(region.latency_ns.samples, 0U);
    EXPECT_EQ(region.skipped_executions, 10U);
}

// Switching from an enormous interval back to one means every subsequent execution is measured and none are
// skipped.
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

// After a global reset, the skipped_executions counter of a previously-sampled region returns to zero along
// with any latency samples.
TEST_F(SamplingTest, ResetForgetsSkippedExecutions)
{
    measure_one_execution_in(4);
    measure_spin("sampling.reset", 10, 1'000);

    reset();

    EXPECT_EQ(measured("sampling.reset").skipped_executions, 0U);
}

// After a worker thread finishes, the parent report still sees its skipped executions summed with its
// measured ones to equal the total calls.
TEST_F(SamplingTest, SkippedExecutionsOfFinishedThreadsAreKept)
{
    measure_one_execution_in(5);

    // Accumulate a thousand sampling decisions before exit so both executed and skipped counts can be
    // checked after the worker exits.
    std::thread worker([] { measure_spin("sampling.finished_thread", 10, 1'000); });
    worker.join();

    const RegionReport region = measured("sampling.finished_thread");
    EXPECT_GT(region.skipped_executions, 0U);
    EXPECT_EQ(executions_of(region) + region.skipped_executions, 1'000U);
}

// Constructing a ScopedMeasurement with interval zero throws invalid_argument and leaves the region with no
// samples and no skips.
TEST_F(SamplingTest, ScopedIntervalOfZeroIsRejected)
{
    Region& rejected = region("sampling.per_scope_zero");

    EXPECT_THROW({ const ScopedMeasurement bad(rejected, 0); }, std::invalid_argument);
    const RegionReport report = measured("sampling.per_scope_zero");
    EXPECT_EQ(report.latency_ns.samples, 0U);
    EXPECT_EQ(report.skipped_executions, 0U);
}

// Three regions with different per-scope intervals each see their own expected measured ratio while the
// global one-in-a-million interval still applies to the third region.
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

// After measuring under a huge per-scope interval the next loop uses an interval of one and immediately
// measures every execution.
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

// A region's scoped skipped_executions counter is cleared by a global reset, along with any latency samples
// recorded in that generation.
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

// A worker thread running a scoped interval contributes both measured and skipped counts whose sum equals
// its executions, even after it exits.
TEST_F(SamplingTest, ScopedSkippedExecutionsOfFinishedThreadsAreKept)
{
    // Use a local one-in-five interval for a thousand calls, then exit to test persistence of skips
    // from a local sampling policy.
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

// Configure with measure_one_in equal to zero throws invalid_argument and leaves the environment's interval
// at its default of one.
TEST_F(SamplingTest, IntervalOfZeroIsRejected)
{
    Options options;
    options.measure_one_in = 0;

    EXPECT_THROW(configure(options), std::invalid_argument);
    EXPECT_EQ(collect_report().environment.measure_one_in, 1U);
}

// After setting the one-in-250 interval, the environment in the collected report reflects that value, so
// the choice is visible to readers.
TEST_F(SamplingTest, ReportNamesTheInterval)
{
    measure_spin("sampling.already_measuring", 10, 10);

    EXPECT_NO_THROW(measure_one_execution_in(250));

    EXPECT_EQ(collect_report().environment.measure_one_in, 250U);
}

// Constructing a DeferredRecorder with a zero sampling interval throws invalid_argument, guarding the
// recorder against an impossible one-in-zero choice.
TEST_F(SamplingTest, DeferredRecorderZeroIntervalIsInvalid)
{
    Region& block = region("deferred.zero");
    EXPECT_THROW(DeferredRecorder(block, 0U), std::invalid_argument);
}

// A DeferredRecorder with interval one buffers the current sample, publishes it on the next call, and
// flush() releases any still-buffered one.
TEST_F(SamplingTest, DeferredRecorderPublishesOnNextCall)
{
    Region& block = region("deferred.pend");
    DeferredRecorder recorder(block, 1U);
    // Queue the first selected spin to check that it remains pending.
    EXPECT_TRUE(recorder.measure([] { spin(5); }));
    EXPECT_EQ(executions_of(measured("deferred.pend")), 0U);  // pending, not yet recorded
    // Select another call so the preceding observation becomes visible before the explicit flush.
    EXPECT_TRUE(recorder.measure([] { spin(5); }));
    EXPECT_EQ(executions_of(measured("deferred.pend")), 1U);  // previous recorded
    recorder.flush();
    EXPECT_EQ(executions_of(measured("deferred.pend")), 2U);  // last one flushed
}

// flush() can be called repeatedly without double-counting, and if a sample is pending at destruction the
// destructor publishes it.
TEST_F(SamplingTest, DeferredRecorderFlushIsIdempotentAndDestructorFlushes)
{
    Region& block = region("deferred.flush");
    {
        DeferredRecorder recorder(block, 1U);
        // Queue one sample for the repeated flush check.
        recorder.measure([] { spin(5); });
        recorder.flush();
        recorder.flush();  // idempotent
        EXPECT_EQ(executions_of(measured("deferred.flush")), 1U);
        // Leave the second sample for the destructor to publish.
        recorder.measure([] { spin(5); });  // leaves one pending
    }  // destructor flushes it
    EXPECT_EQ(executions_of(measured("deferred.flush")), 2U);
}

// A sample buffered inside a DeferredRecorder is discarded by a global reset, so a subsequent flush
// publishes nothing to the region.
TEST_F(SamplingTest, DeferredRecorderResetDropsPendingSample)
{
    Region& block = region("deferred.reset");
    DeferredRecorder recorder(block, 1U);
    // Queue work before reset so the flush must recognize a stale generation.
    recorder.measure([] { spin(5); });
    reset();
    recorder.flush();
    EXPECT_EQ(executions_of(measured("deferred.reset")), 0U);
}

// A throwing measurement bubbles the exception out, the sample is counted as discarded, and the recorder
// remains usable for subsequent measurements.
TEST_F(SamplingTest, DeferredRecorderPropagatesExceptionAndDiscardsSample)
{
    Region& block = region("deferred.throw");
    DeferredRecorder recorder(block, 1U);
    // Throw from a selected callback to test exception propagation and discarded-sample accounting.
    EXPECT_THROW(recorder.measure([] { throw std::runtime_error("boom"); }), std::runtime_error);
    recorder.flush();
    EXPECT_EQ(measured("deferred.throw").discarded_samples, 1U);
    // After a throw, the recorder is still usable for subsequent measurements.
    // Complete new work after the exception to confirm that the recorder is reusable.
    recorder.measure([] { spin(5); });
    recorder.flush();
    EXPECT_EQ(executions_of(measured("deferred.throw")), 1U);
}

// Under interval three, 30 calls through a DeferredRecorder end up either measured or skipped with the sum
// equal to 30.
TEST_F(SamplingTest, DeferredRecorderAccountsEveryCallAsMeasuredOrSkipped)
{
    Region& block = region("deferred.account");
    {
        DeferredRecorder recorder(block, 3U);
        for (int i = 0; i < 30; ++i)
            // Use one spin round for each invocation so the accounting check can sum measured and
            // skipped calls.
            recorder.measure([] { spin(1); });
    }  // destructor flushes any pending sample
    const RegionReport snap = measured("deferred.account");
    EXPECT_EQ(executions_of(snap) + snap.skipped_executions, 30U);
}

// Two threads each running 100 measurements via a DeferredRecorder for the same region together contribute
// 200 samples after both have exited.
TEST_F(SamplingTest, DeferredWorkersFlushToSameRegionBeforeThreadExit)
{
    auto& block = region("deferred.shared");
    // Give each participant its own recorder for the shared region and let destruction flush pending
    // samples before checking the merged count.
    auto work = [&]
    {
        DeferredRecorder recorder(block, 1);
        for (int i = 0; i < 100; ++i)
            // Repeat the same small computation in each worker to check the combined sample count
            // after the recorders drain.
            recorder.measure([] { spin(10); });
    };
    std::thread worker(work);
    work();
    worker.join();
    EXPECT_EQ(executions_of(measured("deferred.shared")), 200U);
}

// A DeferredRecorder refuses measurements from a thread other than its owner and refuses re-entry (into
// itself or another recorder) from within its own measure callback.
TEST_F(SamplingTest, DeferredRecorderRejectsWrongThreadAndReentry)
{
    DeferredRecorder recorder(region("deferred.owner"), 1);
    // Attempt a measurement on a foreign thread and require the recorder to reject it. Use an empty
    // payload to isolate the owner check from application work.
    std::thread worker([&] { EXPECT_THROW(recorder.measure([] {}), std::logic_error); });
    worker.join();
    DeferredRecorder another(region("deferred.second"), 1);
    // Attempt two nested recordings from an active callback to exercise both same-recorder and
    // cross-recorder reentry guards.
    recorder.measure(
        [&]
        {
            // Provide an empty inner operation to check that the active recorder rejects recursive
            // use.
            EXPECT_THROW(recorder.measure([] {}), std::logic_error);
            // Offer an empty operation to another recorder to check that the reentry guard covers the
            // entire worker.
            EXPECT_THROW(another.measure([] {}), std::logic_error);
        });
    recorder.flush();
    EXPECT_EQ(executions_of(measured("deferred.owner")), 1U);
}
// Constructing a bounded-capacity DeferredRecorder with capacity zero throws invalid_argument, forbidding a
// buffer that cannot hold even one pending sample.
TEST_F(SamplingTest, DeferredRecorderBoundedCapacityRejectsZero)
{
    Region& block = region("deferred.cap.zero");
    EXPECT_THROW(DeferredRecorder(block, 1U, 0U), std::invalid_argument);
}

// A capacity-two recorder keeps samples buffered until the ring fills, then each new measurement publishes
// the oldest, and flush empties the remainder exactly once.
TEST_F(SamplingTest, DeferredRecorderPublishesOnlyOldestWhenFull)
{
    Region& block = region("deferred.cap.full");
    DeferredRecorder recorder(block, 1U, 2U);
    // Fill the first of two pending slots without publishing.
    recorder.measure([] { spin(5); });
    // Fill the second slot so the next selected call must drain an entry.
    recorder.measure([] { spin(5); });
    EXPECT_EQ(executions_of(measured("deferred.cap.full")), 0U);  // still buffered
    // Add a third call and check that only the oldest buffered sample becomes visible.
    recorder.measure([] { spin(5); });
    EXPECT_EQ(executions_of(measured("deferred.cap.full")), 1U);
    recorder.flush();
    EXPECT_EQ(executions_of(measured("deferred.cap.full")), 3U);
    recorder.flush();  // idempotent
    EXPECT_EQ(executions_of(measured("deferred.cap.full")), 3U);
}

// A reset between buffered samples invalidates them, so only samples recorded after the reset survive to be
// published by the subsequent flush.
TEST_F(SamplingTest, DeferredRecorderBoundedCapacityDropsPendingOnGenerationChange)
{
    Region& block = region("deferred.cap.reset");
    DeferredRecorder recorder(block, 1U, 4U);
    for (int i = 0; i < 3; ++i)
        // Put three selected calls in the old generation so resetting must invalidate multiple pending
        // entries.
        recorder.measure([] { spin(5); });
    reset();  // The following sample must not resurrect the previous generation.
    // Queue work in the new generation so the final flush should publish only this entry.
    recorder.measure([] { spin(5); });
    recorder.flush();
    EXPECT_EQ(executions_of(measured("deferred.cap.reset")), 1U);
}

// After 20 sampled calls and one throwing call through bounded recorders, counter-eligible, discarded and
// skipped counts together equal 21 with at least one discard from the exception path.
TEST_F(SamplingTest, DeferredRecorderBoundedCapacityAccountsSkippedAndExceptions)
{
    Region& block = region("deferred.cap.account");
    {
        DeferredRecorder recorder(block, 3U, 4U);
        for (int i = 0; i < 20; ++i)
            // Run a small operation through interval sampling to exercise both skipped and buffered
            // accounting.
            recorder.measure([] { spin(1); });
        DeferredRecorder always(block, 1U, 4U);
        // Throw on an always-selected call to add a known discard to the sampled population.
        EXPECT_THROW(always.measure([] { throw std::runtime_error("boom"); }), std::runtime_error);
    }  // destructor flushes any surviving buffered samples
    const RegionReport snap = measured("deferred.cap.account");
    EXPECT_EQ(snap.counter_eligible_samples + snap.discarded_samples + snap.skipped_executions, 21U);
    EXPECT_GE(snap.discarded_samples, 1U);  // exception path accounted
}

// A bounded-capacity DeferredRecorder refuses a measurement attempted from a thread that does not own it,
// while the owner can still measure normally.
TEST_F(SamplingTest, DeferredRecorderBoundedCapacityRejectsWrongThread)
{
    DeferredRecorder recorder(region("deferred.cap.thread"), 1U, 2U);
    // Try to use the bounded recorder from a second thread and require an ownership error. Keep the
    // payload empty to isolate rejection of the foreign caller.
    std::thread worker([&] { EXPECT_THROW(recorder.measure([] {}), std::logic_error); });
    worker.join();
    // Record on the owner after rejection to check that the bounded recorder remains usable.
    recorder.measure([] { spin(5); });
    recorder.flush();
    EXPECT_EQ(executions_of(measured("deferred.cap.thread")), 1U);
}

}  // namespace
}  // namespace cyclemeter::test
