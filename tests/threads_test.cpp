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

void wait_until(const std::atomic<int>& counter, int expected)
{
    while (counter.load() < expected)
        std::this_thread::sleep_for(std::chrono::milliseconds(1));
}

TEST(ThreadsTest, SamplesOfRunningAndFinishedThreadsAreCombined)
{
    constexpr int kSamplesPerThread = 1000;
    reset();
    std::atomic<int> threads_done_measuring{0};
    std::atomic<bool> may_finish{false};

    std::vector<std::thread> threads;
    for (int thread = 0; thread < kThreads; ++thread)
    {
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

TEST(ThreadsTest, ReportsCanBeCollectedWhileThreadsMeasure)
{
    reset();
    std::atomic<bool> stop{false};
    std::atomic<int> threads_started{0};

    std::vector<std::thread> threads;
    for (int thread = 0; thread < kThreads; ++thread)
    {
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

TEST(ThreadsTest, ResetAlsoForgetsSamplesOfThreadsThatKeepRunning)
{
    reset();
    std::atomic<int> phase{0};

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

struct MeasuresWhenDestroyed
{
    ~MeasuresWhenDestroyed() { measure_spin("threads.during_teardown", 1, 1); }
};

TEST(ThreadsTest, MeasurementDuringThreadTeardownIsDropped)
{
    reset();
    region("threads.during_teardown");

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

TEST(ThreadsTest, ConcurrentLookupsAgreeOnOneRegion)
{
    std::vector<Region*> found(kThreads, nullptr);

    std::vector<std::thread> threads;
    for (int thread = 0; thread < kThreads; ++thread)
        threads.emplace_back([&found, thread]
                             { found[static_cast<std::size_t>(thread)] = &region("threads.lookup"); });
    for (std::thread& thread : threads)
        thread.join();

    for (const Region* region_found : found)
        EXPECT_EQ(region_found, found.front());
}

TEST(ThreadsTest, ReportCountsTheThreadsThatMeasured)
{
    const std::uint64_t before = collect_report().environment.measured_threads;

    std::vector<std::thread> threads;
    for (int thread = 0; thread < kThreads; ++thread)
        threads.emplace_back([] { measure_spin("threads.counted", 10, 1); });
    for (std::thread& thread : threads)
        thread.join();

    EXPECT_EQ(collect_report().environment.measured_threads, before + kThreads);
}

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

TEST(ThreadsTest, ThreadThatCannotOpenCountersIsReported)
{
    SKIP_WITHOUT_HARDWARE_COUNTERS();
    reset();
    const std::uint64_t before = collect_report().environment.threads_without_counters;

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
