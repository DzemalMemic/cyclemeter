#include "support.h"

#include <cyclemeter/cyclemeter.h>
#include <cyclemeter/report.h>

#include <gtest/gtest.h>

#include <sys/resource.h>

#include <atomic>
#include <chrono>
#include <thread>
#include <vector>

namespace cyclemeter::test
{
namespace
{
constexpr int kThreads = 4;

/// Busy-waits in short sleeps until the atomic counter reaches `expected`, used by threads tests to
/// synchronise phases without condition variables.
void wait_until(const std::atomic<int>& counter, int expected)
{
    while (counter.load() < expected)
        std::this_thread::sleep_for(std::chrono::milliseconds(1));
}

// Four threads measure, pause, and then exit, and the report shows the combined sample count both while the
// threads are still alive and after they have joined.
TEST(ThreadsTest, SamplesOfRunningAndFinishedThreadsAreCombined)
{
    constexpr int kSamplesPerThread = 1000;
    reset();
    std::atomic<int> threads_done_measuring{0};
    std::atomic<bool> may_finish{false};

    std::vector<std::thread> threads;
    for (int thread = 0; thread < kThreads; ++thread)
    {
        // Measure a shared region and wait for permission to exit so the report can inspect attached
        // workers.
        threads.emplace_back(
            [&]
            {
                measure_spin("threads.shared", 10, kSamplesPerThread);
                ++threads_done_measuring;
                while (!may_finish.load())
                    std::this_thread::sleep_for(std::chrono::milliseconds(1));
            });
    }

    wait_until(threads_done_measuring, kThreads);
    const std::uint64_t while_threads_run = executions_of(measured("threads.shared"));

    may_finish = true;
    for (std::thread& thread : threads)
        thread.join();
    const std::uint64_t after_threads_finished = executions_of(measured("threads.shared"));

    EXPECT_EQ(while_threads_run, std::uint64_t{kThreads} * kSamplesPerThread);
    EXPECT_EQ(after_threads_finished, std::uint64_t{kThreads} * kSamplesPerThread);
}

// Collect successive reports while workers record the same region and check that its execution count does
// not go backwards.
TEST(ThreadsTest, ReportsCanBeCollectedWhileThreadsMeasure)
{
    reset();
    std::atomic<bool> stop{false};
    std::atomic<int> threads_started{0};

    std::vector<std::thread> threads;
    for (int thread = 0; thread < kThreads; ++thread)
    {
        // Keep producing samples while the reader collects reports to test live aggregation under
        // concurrent updates.
        threads.emplace_back(
            [&]
            {
                ++threads_started;
                while (!stop.load())
                    measure_spin("threads.busy", 10, 50);
            });
    }
    wait_until(threads_started, kThreads);

    std::uint64_t previous = 0;
    for (int collection = 0; collection < 20; ++collection)
    {
        const std::uint64_t executions = executions_of(measured("threads.busy"));
        EXPECT_GE(executions, previous);
        previous = executions;
    }

    stop = true;
    for (std::thread& thread : threads)
        thread.join();
    EXPECT_GE(executions_of(measured("threads.busy")), previous);
}

// Calling reset while a worker thread is still alive clears its previously recorded samples, and subsequent
// measurements in the same thread are counted from zero.
TEST(ThreadsTest, ResetAlsoForgetsSamplesOfThreadsThatKeepRunning)
{
    reset();
    std::atomic<int> phase{0};

    // Synchronize two bursts across a reset so the reader can check the old and new generations
    // separately.
    std::thread worker(
        [&]
        {
            measure_spin("threads.reset", 10, 100);
            phase = 1;
            wait_until(phase, 2);
            measure_spin("threads.reset", 10, 7);
            phase = 3;
            wait_until(phase, 4);
        });

    wait_until(phase, 1);
    reset();
    const std::uint64_t right_after_reset = executions_of(measured("threads.reset"));

    phase = 2;
    wait_until(phase, 3);
    const std::uint64_t after_more_work = executions_of(measured("threads.reset"));

    phase = 4;
    worker.join();

    EXPECT_EQ(right_after_reset, 0U);
    EXPECT_EQ(after_more_work, 7U);
    EXPECT_EQ(executions_of(measured("threads.reset")), 7U);
}

/// Helper whose destructor measures a region, used to simulate measurements that occur during thread-local
/// teardown after the thread's measurement context is gone.
struct MeasuresWhenDestroyed
{
    /// Records one short measurement in the `threads.during_teardown` region at the moment the thread-local
    /// instance is destroyed, driving the dropped-after-teardown scenario tested above.
    ~MeasuresWhenDestroyed() { measure_spin("threads.during_teardown", 1, 1); }
};

// A measurement issued from a thread-local destructor that runs after the measurement context is torn down
// is silently dropped, while the earlier normal measurement is retained.
TEST(ThreadsTest, MeasurementDuringThreadTeardownIsDropped)
{
    reset();
    region("threads.during_teardown");

    // Construct the thread-local teardown probe before using Cyclemeter so its destructor runs after
    // the worker context is gone.
    std::thread(
        []
        {
            // Constructed before the thread's first measurement, so destroyed after the thread's context.
            thread_local MeasuresWhenDestroyed measures_last;
            static_cast<void>(measures_last);
            measure_spin("threads.before_teardown", 1, 1);
        })
        .join();

    EXPECT_EQ(executions_of(measured("threads.before_teardown")), 1U);
    EXPECT_EQ(executions_of(measured("threads.during_teardown")), 0U);
}

// Closing the nested measurement makes this worker clear its old tables before the outer scope ends.
// That disturbance marks the outer sample as interrupted and the default filter excludes it from
// latency_ns.
TEST(ThreadsTest, ResetInsideABlockLeavesThatSampleOut)
{
    reset();
    Region& enclosing = region("threads.reset_inside");
    Region& inner = region("threads.reset_inside.inner");
    measure_spin("threads.reset_inside.inner", 10, 1);

    {
        const ScopedMeasurement whole(enclosing);
        reset();
        const ScopedMeasurement part(inner);
        spin(10);
    }

    const RegionReport disturbed = measured("threads.reset_inside");
    EXPECT_EQ(disturbed.interrupted_samples, 1U) << "the thread cleared its tables inside this sample";
    EXPECT_EQ(disturbed.latency_ns.samples, 0U);
}

// Look up the same name concurrently and compare the returned addresses to catch registration of duplicate
// regions.
TEST(ThreadsTest, ConcurrentLookupsAgreeOnOneRegion)
{
    std::vector<Region*> found(kThreads, nullptr);

    std::vector<std::thread> threads;
    for (int thread = 0; thread < kThreads; ++thread)
        // Store each lookup in the worker's own slot so the test can compare region identity across
        // threads.
        threads.emplace_back([&found, thread]
                             { found[static_cast<std::size_t>(thread)] = &region("threads.lookup"); });
    for (std::thread& thread : threads)
        thread.join();

    for (const Region* region_found : found)
        EXPECT_EQ(region_found, found.front());
}

// After four threads each measure once and exit, the environment's measured_threads counter grows by
// exactly four, confirming the report counts every measuring thread.
TEST(ThreadsTest, ReportCountsTheThreadsThatMeasured)
{
    const std::uint64_t before = collect_report().environment.measured_threads;

    std::vector<std::thread> threads;
    for (int thread = 0; thread < kThreads; ++thread)
        // Register a single sample from a worker that exits before thread totals are inspected.
        threads.emplace_back([] { measure_spin("threads.counted", 10, 1); });
    for (std::thread& thread : threads)
        thread.join();

    EXPECT_EQ(collect_report().environment.measured_threads, before + kThreads);
}

// 200 threads simultaneously measuring five samples contribute 1000 executions and are all counted in
// measured_threads, and when every thread could open counters the instruction sample count matches the
// latency sample count.
TEST(ThreadsTest, ManyThreadsCanMeasureAtTheSameTime)
{
    constexpr int kManyThreads = 200;
    constexpr int kSamplesPerThread = 5;
    reset();
    const Environment before = collect_report().environment;
    std::atomic<int> threads_done_measuring{0};
    std::atomic<bool> may_finish{false};

    std::vector<std::thread> threads;
    for (int thread = 0; thread < kManyThreads; ++thread)
    {
        // Hold each worker alive after the planned burst so collection can inspect all contributors
        // before detachment.
        threads.emplace_back(
            [&]
            {
                measure_spin("threads.many", 10, kSamplesPerThread);
                ++threads_done_measuring;
                while (!may_finish.load())
                    std::this_thread::sleep_for(std::chrono::milliseconds(1));
            });
    }
    wait_until(threads_done_measuring, kManyThreads);
    const Report while_all_hold_counters = collect_report();
    may_finish = true;
    for (std::thread& thread : threads)
        thread.join();

    const Environment& environment = while_all_hold_counters.environment;
    const RegionReport many = measured("threads.many");
    EXPECT_EQ(environment.measured_threads, before.measured_threads + kManyThreads);
    EXPECT_EQ(executions_of(many), std::uint64_t{kManyThreads} * kSamplesPerThread);

    // Every thread either counted its events or is reported as a thread without counters.
    const bool all_threads_counted = environment.threads_without_counters == before.threads_without_counters;
    if (environment.counter_access != CounterAccess::unavailable && all_threads_counted)
    {
        EXPECT_EQ(many.event(HardwareEvent::instructions).samples, many.latency_ns.samples);
    }
}

// A thread that drops its file descriptor limit to zero before measuring still records latency samples but
// no counter samples, and the environment's threads_without_counters counter increases by one.
TEST(ThreadsTest, ThreadThatCannotOpenCountersIsReported)
{
    SKIP_WITHOUT_HARDWARE_COUNTERS();
    reset();
    const std::uint64_t before = collect_report().environment.threads_without_counters;

    // Temporarily lower the file descriptor limit during first use to exercise reporting for a worker
    // unable to open hardware counters.
    std::thread(
        []
        {
            // With no descriptor left, this thread cannot open its counters when it first measures.
            rlimit descriptors{};
            getrlimit(RLIMIT_NOFILE, &descriptors);
            rlimit none_left = descriptors;
            none_left.rlim_cur = 0;
            setrlimit(RLIMIT_NOFILE, &none_left);
            measure_spin("threads.no_counters", 10, 5);
            setrlimit(RLIMIT_NOFILE, &descriptors);
        })
        .join();

    const RegionReport latency_only = measured("threads.no_counters");
    EXPECT_EQ(collect_report().environment.threads_without_counters, before + 1);
    EXPECT_EQ(latency_only.latency_ns.samples, 5U);
    EXPECT_EQ(latency_only.event(HardwareEvent::instructions).samples, 0U);
}
}  // namespace
}  // namespace cyclemeter::test
