// Answers five questions about the instrument on the machine it runs on:
//   1. How long do a begin/end pair and a separate histogram update take?
//   2. How much of the instrument is left in a result after compensation?
//   3. Does measuring every call agree with measuring a thousand calls at once?
//   4. What does a block pay for the measurements made inside it?
//   5. What does an execution cost that sampling leaves unmeasured?
#include "histogram.h"

#include <cyclemeter/cyclemeter.h>
#include <cyclemeter/report.h>

#include <chrono>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <memory>
#include <string_view>

namespace
{
using Clock = std::chrono::steady_clock;

constexpr int kWorkloadRounds = 1000;
constexpr int kCallsPerBatch = 1000;

// Store workload and histogram results in a volatile sink to keep the calculations observable.
volatile std::uint64_t g_result;

/// Noinline xorshift loop that accumulates into a volatile sink so the optimizer cannot elide it, giving
/// each measurement a stable synthetic unit of work.
__attribute__((noinline)) void workload(int rounds) noexcept
{
    std::uint64_t state = 88172645463325252ULL;
    std::uint64_t sum = 0;
    for (int round = 0; round < rounds; ++round)
    {
        state ^= state << 13;
        state ^= state >> 7;
        state ^= state << 17;
        sum += state;
    }
    g_result = sum;
}

/// Convert elapsed steady-clock time to nanoseconds so the timing helpers can report costs in a common
/// unit.
double nanoseconds_since(Clock::time_point start)
{
    return std::chrono::duration<double, std::nano>(Clock::now() - start).count();
}

/// Runs begin/end pairs around nothing for at least a tenth of a second; returns nanoseconds per pair.
double time_empty_measurements()
{
    constexpr double kShortestRun = 100e6;
    constexpr int kPairsPerCheck = 1000;

    cyclemeter::Region& empty = cyclemeter::region("empty block");
    const Clock::time_point start = Clock::now();
    std::uint64_t pairs = 0;
    while (nanoseconds_since(start) < kShortestRun)
    {
        for (int pair = 0; pair < kPairsPerCheck; ++pair)
        {
            const cyclemeter::Measurement begin = cyclemeter::begin_measurement();
            cyclemeter::end_measurement(empty, begin);
        }
        pairs += kPairsPerCheck;
    }
    return nanoseconds_since(start) / static_cast<double>(pairs);
}

/// Set the global interval to 2^30 so nearly all empty pairs are skipped. Measure nanoseconds per pair
/// and restore the default Cyclemeter options before returning.
double time_skipped_measurements()
{
    constexpr std::uint32_t kPracticallyNever = 1U << 30;
    constexpr int kPairs = 20'000'000;

    cyclemeter::Options options;
    options.measure_one_in = kPracticallyNever;
    cyclemeter::configure(options);

    cyclemeter::Region& skipped = cyclemeter::region("skipped block");
    const Clock::time_point start = Clock::now();
    for (int pair = 0; pair < kPairs; ++pair)
    {
        const cyclemeter::Measurement begin = cyclemeter::begin_measurement();
        cyclemeter::end_measurement(skipped, begin);
    }
    const double per_pair = nanoseconds_since(start) / kPairs;

    cyclemeter::configure(cyclemeter::Options{});
    return per_pair;
}

/// Exercises the one_call region with CYCLEMETER_BEGIN and CYCLEMETER_END around every workload invocation
/// so the report shows what each individually measured call costs.
void measure_every_call(int calls)
{
    for (int call = 0; call < calls; ++call)
    {
        CYCLEMETER_BEGIN(one_call);
        workload(kWorkloadRounds);
        CYCLEMETER_END(one_call);
    }
}

/// Wraps a thousand workload calls inside one measured scope so the caller can compare its per-call
/// amortized cost against the per-call measurement from measure_every_call.
void measure_batches(int batches)
{
    for (int batch = 0; batch < batches; ++batch)
    {
        CYCLEMETER_BEGIN(batch_of_calls);
        for (int call = 0; call < kCallsPerBatch; ++call)
            workload(kWorkloadRounds);
        CYCLEMETER_END(batch_of_calls);
    }
}

/// Feeds twenty million xorshift-derived values into a Histogram and returns the average nanoseconds per
/// record so the report can show the histogram recording overhead.
double time_histogram_record()
{
    constexpr int kValues = 20'000'000;
    const auto histogram = std::make_unique<cyclemeter::detail::Histogram>();

    std::uint64_t value = 88172645463325252ULL;
    const Clock::time_point start = Clock::now();
    for (int recorded = 0; recorded < kValues; ++recorded)
    {
        value ^= value << 13;
        value ^= value >> 7;
        value ^= value << 17;
        histogram->record(value & 0xFFFFF);
    }
    const double per_value = nanoseconds_since(start) / kValues;
    g_result = histogram->value_at_quantile(0.5);
    return per_value;
}

/// Scans the region reports for the named entry and aborts with an error message if the region is missing,
/// giving later printing code a valid reference.
const cyclemeter::RegionReport& find(const cyclemeter::Report& report, std::string_view name)
{
    for (const cyclemeter::RegionReport& region : report.regions)
    {
        if (region.name == name)
            return region;
    }
    std::fprintf(stderr, "region %.*s was never measured\n", static_cast<int>(name.size()), name.data());
    std::exit(1);
}

/// Maps a CounterAccess enumerator to a human-readable label so the final summary can state whether RDPMC,
/// a system call, or no counter is in use.
const char* describe(cyclemeter::CounterAccess access)
{
    switch (access)
    {
        case cyclemeter::CounterAccess::user_space:
            return "user space (RDPMC)";
        case cyclemeter::CounterAccess::system_call:
            return "system call";
        case cyclemeter::CounterAccess::unavailable:
            break;
    }
    return "unavailable";
}
}  // namespace

/// Compare equal workloads in flat_block and enclosing_block. Only the latter wraps each of its ten
/// calls in inner_block, exposing the cost of nested instrumentation.
void measure_nested_blocks(int repetitions)
{
    constexpr int kInnerBlocks = 10;
    for (int repetition = 0; repetition < repetitions; ++repetition)
    {
        {
            CYCLEMETER_SCOPE(flat_block);
            for (int block = 0; block < kInnerBlocks; ++block)
                workload(kWorkloadRounds / kInnerBlocks);
        }
        {
            CYCLEMETER_SCOPE(enclosing_block);
            for (int block = 0; block < kInnerBlocks; ++block)
            {
                CYCLEMETER_SCOPE(inner_block);
                workload(kWorkloadRounds / kInnerBlocks);
            }
        }
    }
}

/// Run the timing experiments and format the collected measurements to compare empty pairs, skipped calls,
/// recording, batching and nested scopes.
int main()
{
    const double pair_cost = time_empty_measurements();
    measure_every_call(20'000);
    measure_batches(200);
    measure_nested_blocks(2'000);
    const double histogram_cost = time_histogram_record();
    const double skipped_pair_cost = time_skipped_measurements();

    const cyclemeter::Report report = cyclemeter::collect_report();
    const cyclemeter::RegionReport& empty = find(report, "empty block");
    const cyclemeter::RegionReport& one_call = find(report, "one_call");
    const cyclemeter::RegionReport& batch = find(report, "batch_of_calls");

    std::printf("cyclemeter instrument benchmark\n");
    std::printf("  counters read through          %s\n", describe(report.environment.counter_access));
    std::printf("  timestamps from                %s\n\n", report.environment.timestamp_source.c_str());

    std::printf("1. one begin/end pair takes      %10.1f ns of wall-clock time\n", pair_cost);
    std::printf("   recording into a histogram    %10.2f ns per value\n\n", histogram_cost);

    std::printf("2. compensated per measurement   %10.1f ns %8llu cycles %6llu instructions\n",
                report.environment.compensated_cost.latency_ns,
                static_cast<unsigned long long>(report.environment.compensated_cost.cycles),
                static_cast<unsigned long long>(report.environment.compensated_cost.instructions));
    std::printf(
        "   left in an empty block        %10.1f ns %8.0f cycles %6.1f instructions   (median, median, "
        "mean)\n\n",
        empty.latency_ns.median, empty.cycles.median,
        empty.event(cyclemeter::HardwareEvent::instructions).mean);

    std::printf("3. workload of %d rounds       every call      batch of %d, per call\n", kWorkloadRounds,
                kCallsPerBatch);
    std::printf("   latency ns   (median)         %10.1f      %10.1f\n", one_call.latency_ns.median,
                batch.latency_ns.median / kCallsPerBatch);
    std::printf("   cycles       (median)         %10.1f      %10.1f\n", one_call.cycles.median,
                batch.cycles.median / kCallsPerBatch);
    std::printf("   instructions (mean)           %10.1f      %10.1f\n",
                one_call.event(cyclemeter::HardwareEvent::instructions).mean,
                batch.event(cyclemeter::HardwareEvent::instructions).mean / kCallsPerBatch);
    std::printf("   interrupted samples           %10llu      %10llu\n",
                static_cast<unsigned long long>(one_call.interrupted_samples),
                static_cast<unsigned long long>(batch.interrupted_samples));

    const cyclemeter::RegionReport& flat = find(report, "flat_block");
    const cyclemeter::RegionReport& enclosing = find(report, "enclosing_block");
    std::printf("\n4. block with 10 measured blocks inside   as one block   with the inner measurements\n");
    std::printf("   latency ns   (median)                 %10.1f      %10.1f\n", flat.latency_ns.median,
                enclosing.latency_ns.median);
    std::printf("   cycles       (median)                 %10.1f      %10.1f\n", flat.cycles.median,
                enclosing.cycles.median);
    std::printf("   instructions (mean)                   %10.1f      %10.1f\n",
                flat.event(cyclemeter::HardwareEvent::instructions).mean,
                enclosing.event(cyclemeter::HardwareEvent::instructions).mean);

    constexpr double kSamplingInterval = 100;
    std::printf("\n5. a begin/end pair that sampling skips  %10.1f ns of wall-clock time\n",
                skipped_pair_cost);
    std::printf("   average pair, one in %.0f measured     %10.1f ns\n", kSamplingInterval,
                (pair_cost + (kSamplingInterval - 1) * skipped_pair_cost) / kSamplingInterval);
    return 0;
}
