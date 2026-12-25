// Build this same driver against both libraries. Pin it to a CPU before running.
#include "capture.h"
#include "region_samples.h"
#include "thread_context.h"

#include <cyclemeter/report.h>

#include <algorithm>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <memory>

namespace
{
using namespace cyclemeter;
using namespace cyclemeter::detail;

template <class Operation>
double time_ns(Operation operation)
{
    for (unsigned i = 0; i < 2000; ++i)
        operation();
    constexpr unsigned iterations = 300000;
    const auto start = std::chrono::steady_clock::now();
    for (unsigned i = 0; i < iterations; ++i)
        operation();
    return std::chrono::duration<double, std::nano>(std::chrono::steady_clock::now() - start).count() /
           iterations;
}

template <class T>
void consume(const T& result)
{
    asm volatile("" : : "m"(result) : "memory");
}
}  // namespace

int main(int argc, char** argv)
{
    if (argc != 2)
        return 2;
    const int events = std::atoi(argv[1]);
    if (events != 1 && events != 2 && events != 4)
        return 2;
    Options options;
    options.events.erase(options.events.begin() + events, options.events.end());
    configure(options);
    auto& empty = region("empty");
    auto& group = ThreadContext::current()->counters();
    if (group.access() != CounterAccess::user_space || group.counted_slots() != (1U << events) - 1)
        return 2;

    const double clocks = time_ns(
        []
        {
            const auto start = timestamp_before_block();
            const auto delta = timestamp_after_block() - start;
            consume(delta);
        });
    const double snapshots = time_ns(
        [&]
        {
            CounterValues values;
            std::uint64_t gap = 0;
            for (int index = 0; index < 2; ++index)
            {
                const auto status = group.read(values, gap);
                consume(status);
                consume(values);
                consume(gap);
            }
        });
    const double capture = time_ns(
        [&]
        {
            Measurement start;
            capture_before_block(group, start);
            consume(capture_after_block(start, timestamp_after_block(), group));
        });
    auto samples = std::make_unique<RegionSamples>();
    Sample sample{};
    sample.latency_ticks = 100;
    sample.counters.fill(250);
    sample.counted_slots = group.counted_slots();
    sample.cpu_observed = true;
    const double record = time_ns([&] { samples->record(sample, 0); });
    const double pair = time_ns([&] { end_measurement(empty, begin_measurement()); });
    const auto report = collect_report();
    const auto& measured = report.regions.at(0);
    if (!measured.cycles.samples || measured.counter_read_failures || measured.counter_coverage_gaps)
        return 2;
    std::printf("%d,%.3f,%.3f,%.3f,%.3f,%.3f,%llu,%llu,%.2f\n", events, clocks, snapshots, capture, record,
                pair, static_cast<unsigned long long>(measured.cycles.samples),
                static_cast<unsigned long long>(measured.discarded_samples), measured.cycles.median);
}
