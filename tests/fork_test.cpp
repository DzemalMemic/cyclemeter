#include "support.h"

#include <cyclemeter/cyclemeter.h>
#include <cyclemeter/report.h>

#include <gtest/gtest.h>

#include <sys/wait.h>
#include <unistd.h>

#include <atomic>
#include <chrono>
#include <thread>

namespace cyclemeter::test
{
namespace
{
/// Forks, runs `check` in the child, and tells whether the child finished normally and found it true.
template <typename Check>
bool holds_in_forked_child(Check&& check)
{
    const pid_t child = fork();
    if (child == 0)
        _exit(check() ? 0 : 1);

    int status = 0;
    waitpid(child, &status, 0);
    return WIFEXITED(status) && WEXITSTATUS(status) == 0;
}

/// Check the execution count first. If counters are available, also require instruction readings with a
/// mean above 3,000 to distinguish real work from a parent waiting in waitpid().
bool measured_own_work(const char* region_name, std::uint64_t executions)
{
    const RegionReport region = measured(region_name);
    if (executions_of(region) != executions)
        return false;
    if (collect_report().environment.counter_access == CounterAccess::unavailable)
        return true;

    // Counters that still belonged to the parent would show a thread that sits in waitpid(): nearly nothing.
    const RangeSummary instructions = region.event(HardwareEvent::instructions);
    return instructions.samples > 0 && instructions.mean > 3'000.0;
}

// Parent measures 50 samples, forked child measures 20 and sees only its own 20 counted with real
// instruction counts while the parent retains its own samples.
TEST(ForkTest, ChildMeasuresItsOwnWorkAndStartsWithoutSamples)
{
    reset();
    measure_spin("fork.simple", 1000, 50);

    // Record fresh observations in the child and verify that its report counts only its own work.
    const bool child_is_right = holds_in_forked_child(
        []
        {
            measure_spin("fork.simple", 1000, 20);
            return measured_own_work("fork.simple", 20);
        });

    EXPECT_TRUE(child_is_right);
    EXPECT_EQ(executions_of(measured("fork.simple")), 50U) << "the parent keeps its own samples";
}

// After forking a trivial child, the parent measures another batch and the region accumulates both batches,
// showing forking did not break the parent's counter setup.
TEST(ForkTest, ParentKeepsMeasuringAfterFork)
{
    reset();
    measure_spin("fork.parent", 1000, 10);

    // Return success immediately in the child so the parent can check what the fork itself changed.
    EXPECT_TRUE(holds_in_forked_child([] { return true; }));
    measure_spin("fork.parent", 1000, 10);

    EXPECT_TRUE(measured_own_work("fork.parent", 20));
}

// With another thread still alive and holding its region, the forked child measures its own region and sees
// the other thread's region empty, then the parent retains its sibling thread's samples.
TEST(ForkTest, ChildOfAMultiThreadedProcessCanMeasure)
{
    reset();
    std::atomic<bool> other_thread_measures{false};
    std::atomic<bool> may_finish{false};
    // Hold a worker alive after recording its samples so the child inherits a process with an attached
    // second thread.
    std::thread other_thread(
        [&]
        {
            measure_spin("fork.other_thread", 1000, 10);
            other_thread_measures = true;
            while (!may_finish.load())
                std::this_thread::sleep_for(std::chrono::milliseconds(1));
        });
    while (!other_thread_measures.load())
        std::this_thread::sleep_for(std::chrono::milliseconds(1));

    // Measure in the child and check that samples from the parent's other worker have been excluded.
    const bool child_is_right = holds_in_forked_child(
        []
        {
            measure_spin("fork.in_child", 1000, 20);
            return measured_own_work("fork.in_child", 20) &&
                   executions_of(measured("fork.other_thread")) == 0;
        });

    may_finish = true;
    other_thread.join();
    EXPECT_TRUE(child_is_right);
    EXPECT_EQ(executions_of(measured("fork.other_thread")), 10U);
}

// A measurement started before fork and ended in the child is counted as interrupted with no latency
// sample, because the span crossed the fork boundary.
TEST(ForkTest, BlockThatIsRunningDuringTheForkIsLeftOutInTheChild)
{
    SKIP_WITHOUT_HARDWARE_COUNTERS();
    reset();
    Region& block = region("fork.spanning");
    const Measurement begin = begin_measurement();

    // Close an inherited measurement in the child and check that the interruption suppresses retained
    // latency.
    const bool child_is_right = holds_in_forked_child(
        [&]
        {
            end_measurement(block, begin);
            const RegionReport spanning = measured("fork.spanning");
            return spanning.interrupted_samples == 1 && spanning.latency_ns.samples == 0;
        });
    end_measurement(block, begin);

    EXPECT_TRUE(child_is_right);
}

// With interrupted samples retained, a block spanning the fork keeps its latency sample in the child but
// drops its counter values since the start readings came from the parent's counters.
TEST(ForkTest, KeptSampleOfABlockThatSpansAForkHasNoCounterValues)
{
    SKIP_WITHOUT_HARDWARE_COUNTERS();
    reset();
    Options keep_interrupted;
    keep_interrupted.discard_interrupted_samples = false;
    configure(keep_interrupted);
    Region& block = region("fork.spanning_kept");
    const Measurement begin = begin_measurement();

    // Close the inherited block with interrupted samples enabled and check that latency survives
    // without inherited instruction counts.
    const bool child_is_right = holds_in_forked_child(
        [&]
        {
            end_measurement(block, begin);
            const RegionReport spanning = measured("fork.spanning_kept");
            // The readings from before the fork came from the parent's counters and cannot be subtracted.
            return spanning.latency_ns.samples == 1 &&
                   spanning.event(HardwareEvent::instructions).samples == 0;
        });
    end_measurement(block, begin);
    configure(Options{});

    EXPECT_TRUE(child_is_right);
}
}  // namespace
}  // namespace cyclemeter::test
