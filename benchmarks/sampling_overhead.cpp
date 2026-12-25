// Compare identical synthetic tick work with and without instrumentation.
// Throughput has no per-tick clocks. Tail latencies use a separate timed pass.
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
constexpr unsigned kTicks = 500000;
constexpr unsigned kWarmup = 10000;
enum class Mode
{
    off,
    full,
    global,
    local,
};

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

template <Mode mode>
int run()
{
    using namespace cyclemeter;
    Options options;
    options.events = {HardwareEvent::cycles, HardwareEvent::instructions};
    options.measure_one_in = mode == Mode::global ? 100U : 1U;
    configure(options);
    auto& block = region("tick");
    std::uint64_t state = 1234567;
    const auto step = [&]
    {
        if constexpr (mode == Mode::off)
            state = tick(state);
        else if constexpr (mode == Mode::local)
        {
            const ScopedMeasurement scope(block, 100);
            state = tick(state);
        }
        else
        {
            const ScopedMeasurement scope(block);
            state = tick(state);
        }
    };
    for (unsigned i = 0; i < kWarmup; ++i)
        step();
    reset();
    const auto begin = Clock::now();
    for (unsigned i = 0; i < kTicks; ++i)
        step();
    const double elapsed = std::chrono::duration<double, std::nano>(Clock::now() - begin).count();
    std::vector<double> durations(kTicks);
    for (double& duration : durations)
    {
        const auto start = Clock::now();
        step();
        duration = std::chrono::duration<double, std::nano>(Clock::now() - start).count();
    }
    std::sort(durations.begin(), durations.end());
    const auto report = collect_report();
    const auto& result = report.regions.at(0);
    const auto measured = result.counter_eligible_samples + result.discarded_samples;
    if (mode != Mode::off && (measured + result.skipped_executions != 2 * kTicks || measured == 0))
        return 2;
#if defined(__linux__)
    if (mode != Mode::off &&
        (report.environment.counter_access != CounterAccess::user_space || result.cycles.samples == 0))
        return 2;
#endif
    std::printf(
        "%.4f,%.4f,%.2f,%.2f,%llu,%llu,%llu,%llu\n", elapsed / kTicks, 1000 * kTicks / elapsed,
        durations[kTicks * 99 / 100 - 1], durations[kTicks * 999 / 1000 - 1],
        static_cast<unsigned long long>(measured), static_cast<unsigned long long>(result.skipped_executions),
        static_cast<unsigned long long>(result.discarded_samples), static_cast<unsigned long long>(state));
    return 0;
}
}  // namespace

int main(int argc, char** argv)
{
    if (argc != 2)
        return 2;
    const std::string_view choice(argv[1]);
    if (choice == "off")
        return run<Mode::off>();
    if (choice == "full")
        return run<Mode::full>();
    if (choice == "global")
        return run<Mode::global>();
    if (choice == "local")
        return run<Mode::local>();
    return 2;
}
