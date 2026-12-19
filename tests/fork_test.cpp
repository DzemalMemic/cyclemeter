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

/// True when the region holds exactly `executions` samples whose instruction count is that of real work.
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

TEST(ForkTest, ChildMeasuresItsOwnWorkAndStartsWithoutSamples)
{
    reset();
    measure_spin("fork.simple", 1000, 50);

    const bool child_is_right = holds_in_forked_child(
        []
        {
            measure_spin("fork.simple", 1000, 20);
            return measured_own_work("fork.simple", 20);
        });

    EXPECT_TRUE(child_is_right);
    EXPECT_EQ(executions_of(measured("fork.simple")), 50U) << "the parent keeps its own samples";
}

TEST(ForkTest, ParentKeepsMeasuringAfterFork)
{
    reset();
    measure_spin("fork.parent", 1000, 10);

    EXPECT_TRUE(holds_in_forked_child([] { return true; }));
    measure_spin("fork.parent", 1000, 10);

    EXPECT_TRUE(measured_own_work("fork.parent", 20));
}

TEST(ForkTest, ChildOfAMultiThreadedProcessCanMeasure)
{
    reset();
    std::atomic<bool> other_thread_measures{false};
    std::atomic<bool> may_finish{false};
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

TEST(ForkTest, BlockThatIsRunningDuringTheForkIsLeftOutInTheChild)
{
    SKIP_WITHOUT_HARDWARE_COUNTERS();
    reset();
    Region& block = region("fork.spanning");
    const Measurement begin = begin_measurement();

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

TEST(ForkTest, KeptSampleOfABlockThatSpansAForkHasNoCounterValues)
{
    SKIP_WITHOUT_HARDWARE_COUNTERS();
    reset();
    Options keep_interrupted;
    keep_interrupted.discard_interrupted_samples = false;
    configure(keep_interrupted);
    Region& block = region("fork.spanning_kept");
    const Measurement begin = begin_measurement();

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
