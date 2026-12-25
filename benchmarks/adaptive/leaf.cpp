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

enum class Path
{
    off,
    standard,
    candidate,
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

    explicit Leaf(ThreadContext& context, unsigned seed)
        : group(context.counters())
        , cost(context.instrument_profile().cost)
        , random(seed | 1U)
    {
        draw();
    }
    void draw()
    {
        random ^= random << 13;
        random ^= random >> 7;
        random ^= random << 17;
        gap = ((random >> 33) * 199U) >> 31;
    }
    void publish(Sample sample)
    {
        sample.latency_ticks = saturating_subtract(sample.latency_ticks, cost.latency_ticks);
        for (unsigned i = 0; i < 2; ++i)
            sample.counters[i] = saturating_subtract(sample.counters[i], cost.counters[i]);
        totals.record(sample, 0, kNoSlot, true);
    }
    void drain()
    {
        if (dirty)
        {
            publish(pending);
            dirty = false;
        }
    }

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
    if constexpr (path == Path::candidate)
        recorder = std::make_unique<DeferredRecorder>(block, 100);
    std::uint64_t state = 1234567;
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
        else if constexpr (path == Path::candidate)
            return recorder->measure([&] { state = tick(state); });
        else
            return leaf.step<true>(state);
    };
    for (unsigned i = 0; i < warmup; ++i)
        step();
    if constexpr (path == Path::candidate)
        recorder->flush();
    leaf.drain();
    leaf.totals.clear();
    reset();
    unsigned measured = 0;
    const auto start = Clock::now();
    for (unsigned i = 0; i < trials; ++i)
        measured += step();
    if constexpr (path == Path::candidate)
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
    if constexpr (path == Path::candidate)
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
    if constexpr (path == Path::standard || path == Path::candidate)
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
    if (mode == "deferred")
        return run<Path::deferred>(seed);
    return 2;
}
