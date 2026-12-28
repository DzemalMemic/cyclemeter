#include "thread_context.h"

#include <cyclemeter/cyclemeter.h>
#include <cyclemeter/report.h>

#include <algorithm>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <string_view>
#include <vector>

namespace
{
using Clock = std::chrono::steady_clock;
using namespace cyclemeter;
using namespace cyclemeter::detail;
constexpr unsigned trials = 500000;
constexpr unsigned warmup = 10000;

/// Iterate the xorshift mixer 32 times to give each measured tick the same amount of arithmetic work.
[[gnu::noinline]] std::uint64_t tick(std::uint64_t state)
{
    for (int step = 0; step < 32; ++step)
    {
        state ^= state << 13;
        state ^= state >> 7;
        state ^= state << 17;
    }
    return state;
}

/// Selects which measurement path the leaf benchmark exercises, ranging from no instrumentation to the
/// deferred recorder, so one driver can compare their overheads.
enum class Path
{
    off,
    standard,
    candidate,
    buffered,
    deferred
};

// One owner, one leaf, fixed configuration. No nesting, resets or concurrent reports.
struct Leaf
{
    CounterGroup& group;
    InstrumentCost cost;
    RegionSamples totals{};
    Sample pending{};
    bool dirty = false;
    std::uint64_t random;
    std::uint64_t gap = 0;

    /// Use the thread's counter group and calibrated cost. Set the seed's low bit to make it odd, then
    /// draw the number of calls to skip before the first measurement.
    explicit Leaf(ThreadContext& context, unsigned seed)
        : group(context.counters())
        , cost(context.instrument_profile().cost)
        , random(seed | 1U)
    {
        draw();
    }
    /// Advance the xorshift state and scale its top 31 bits to a skip count from 0 through 198. The
    /// following call is selected, giving approximately one measurement per 100 calls on average.
    void draw()
    {
        random ^= random << 13;
        random ^= random >> 7;
        random ^= random << 17;
        gap = ((random >> 33) * 199U) >> 31;
    }
    /// Subtracts the calibrated instrument cost from the sample's latency and counters using saturating
    /// arithmetic, then records the corrected sample into the accumulating region totals.
    void publish(Sample sample)
    {
        sample.latency_ticks = saturating_subtract(sample.latency_ticks, cost.latency_ticks);
        for (unsigned i = 0; i < 2; ++i)
            sample.counters[i] = saturating_subtract(sample.counters[i], cost.counters[i]);
        totals.record(sample, 0, kNoSlot, true);
    }
    /// Flushes any sample buffered by the deferred path, recording it into totals and clearing the dirty
    /// flag so later steps start from a clean slate.
    void drain()
    {
        if (dirty)
        {
            publish(pending);
            dirty = false;
        }
    }

    /// Execute one tick using the selected path. Account for skips and, on the deferred path, drain the
    /// preceding sample before buffering a new measurement.
    template <bool deferred>
    bool step(std::uint64_t& state)
    {
        if constexpr (deferred)
            drain();
        if (gap != 0)
        {
            --gap;
            totals.skipped.add(1);
            state = tick(state);
            return false;
        }
        draw();
        Measurement start{};
        capture_before_block(group, start);
        state = tick(state);
        const auto sample = capture_after_block(start, timestamp_after_block(), group);
        if constexpr (deferred)
        {
            pending = sample;
            dirty = true;
        }
        else
            publish(sample);
        return true;
    }
};

/// Runs warmup, timed trials and per-call timing for the chosen path, cross-checks that samples, skips,
/// counter equality and valid-count bounds hold, then prints CSV statistics for later analysis.
template <Path path>
int run(unsigned seed)
{
    Options options;
    options.events = {HardwareEvent::cycles, HardwareEvent::instructions};
    options.measure_one_in = 100;
    configure(options);
    auto& block = region("tick");
    auto* thread = ThreadContext::current();
    if (!thread || thread->counters().access() != CounterAccess::user_space)
        return 2;
    Leaf leaf(*thread, seed);
    std::unique_ptr<DeferredRecorder> recorder;
    if constexpr (path == Path::candidate || path == Path::buffered)
        recorder = std::make_unique<DeferredRecorder>(block, 100, path == Path::buffered ? 64U : 1U);
    std::uint64_t state = 1234567;
    // Advance the workload once using the selected instrumentation path and report whether the invocation
    // was selected for measurement.
    auto step = [&]() -> bool
    {
        if constexpr (path == Path::off)
        {
            state = tick(state);
            return false;
        }
        else if constexpr (path == Path::standard)
        {
            const auto begin = begin_measurement();
            state = tick(state);
            end_measurement(block, begin);
            return !begin.is_skipped;
        }
        else if constexpr (path == Path::candidate || path == Path::buffered)
            // Update the tick state inside the recorder so selected and skipped calls advance the same
            // workload.
            return recorder->measure([&] { state = tick(state); });
        else
            return leaf.step<true>(state);
    };
    for (unsigned i = 0; i < warmup; ++i)
        step();
    if constexpr (path == Path::candidate || path == Path::buffered)
        recorder->flush();
    leaf.drain();
    leaf.totals.clear();
    reset();
    unsigned measured = 0;
    const auto start = Clock::now();
    for (unsigned i = 0; i < trials; ++i)
        measured += step();
    if constexpr (path == Path::candidate || path == Path::buffered)
        recorder->flush();
    leaf.drain();
    const auto elapsed = std::chrono::duration<double, std::nano>(Clock::now() - start).count();
    std::vector<double> times(trials);
    std::vector<double> observed;
    observed.reserve(trials);
    for (auto& value : times)
    {
        const auto before = Clock::now();
        bool active = step();
        value = std::chrono::duration<double, std::nano>(Clock::now() - before).count();
        if (active)
            observed.push_back(value);
    }
    if constexpr (path == Path::candidate || path == Path::buffered)
        recorder->flush();
    leaf.drain();
    measured += observed.size();
    std::sort(times.begin(), times.end());
    std::sort(observed.begin(), observed.end());
    auto& totals = leaf.totals;
    std::uint64_t good = totals.counter_eligible_samples.load(), bad = totals.discarded_samples.load(),
                  skips = totals.skipped.load(), cycles = totals.counters[0].count.load(),
                  instructions = totals.counters[1].count.load(),
                  latency = totals.latency_ticks.tally.count.load();
    if constexpr (path == Path::standard || path == Path::candidate || path == Path::buffered)
    {
        const auto report = collect_report();
        const auto& r = report.regions.at(0);
        good = r.counter_eligible_samples;
        bad = r.discarded_samples;
        skips = r.skipped_executions;
        cycles = r.cycles.samples;
        instructions = r.event(HardwareEvent::instructions).samples;
        latency = r.latency_ns.samples;
    }
    if constexpr (path != Path::off)
        if (!cycles || cycles != instructions || good + bad != measured || good != latency ||
            skips + measured != 2 * trials || observed.size() < 1000)
            return 3;
    std::printf("%.4f,%.0f,%.0f,%.0f,%zu,%.0f,%.0f,%u,%llu,%llu,%llu,%llu,%llu,%llu\n", elapsed / trials,
                times[494999], times[499499], times[499949], observed.size(),
                observed.empty() ? 0 : observed[observed.size() / 2],
                observed.empty() ? 0 : observed[(observed.size() * 90 + 99) / 100 - 1], measured,
                (unsigned long long)skips, (unsigned long long)bad, (unsigned long long)cycles,
                (unsigned long long)instructions, (unsigned long long)latency, (unsigned long long)state);
    return 0;
}
}  // namespace
/// Parse the seed with std::stoul and dispatch the selected tick mode. Wrong argument count or an
/// unknown mode with a valid seed returns 2. A seed with no numeric prefix or outside the unsigned long
/// range can throw before dispatch.
int main(int argc, char** argv)
{
    if (argc != 3)
        return 2;
    const std::string_view mode(argv[1]);
    const unsigned seed = std::stoul(argv[2]);
    if (mode == "off")
        return run<Path::off>(seed);
    if (mode == "standard")
        return run<Path::standard>(seed);
    if (mode == "candidate")
        return run<Path::candidate>(seed);
    if (mode == "buffered")
        return run<Path::buffered>(seed);
    if (mode == "deferred")
        return run<Path::deferred>(seed);
    return 2;
}
