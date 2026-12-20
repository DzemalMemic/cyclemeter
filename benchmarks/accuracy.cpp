// Run the same fixed workload with Cyclemeter, plain (for perf stat), or optional LIKWID markers.
#include <cyclemeter/cyclemeter.h>
#include <cyclemeter/report.h>

#ifdef LIKWID_PERFMON
#include <likwid-marker.h>
#endif

#include <charconv>
#include <chrono>
#include <cstdint>
#include <iostream>
#include <string_view>

namespace
{
volatile std::uint64_t result;

__attribute__((noinline)) void workload(unsigned rounds)
{
    std::uint64_t state = 88172645463325252ULL;
    for (unsigned round = 0; round < rounds; ++round)
    {
        state ^= state << 13;
        state ^= state >> 7;
        state ^= state << 17;
    }
    result = state;
}

bool positive(std::string_view text, unsigned& value)
{
    const auto end = text.data() + text.size();
    const auto parsed = std::from_chars(text.data(), end, value);
    return parsed.ec == std::errc{} && parsed.ptr == end && value > 0;
}
}  // namespace

int main(int argc, char** argv)
{
    unsigned rounds = 1000;
    unsigned samples = 2000;
    const std::string_view mode = argc > 3 ? argv[3] : "measure";
    if (argc > 4 || (argc > 1 && !positive(argv[1], rounds)) || (argc > 2 && !positive(argv[2], samples)) ||
        samples > 1'000'000)
    {
        std::cerr
            << "usage: cyclemeter_accuracy [rounds [samples (1..1000000) [measure|split|plain|likwid]]]\n";
        return 2;
    }
    for (int warmup = 0; warmup < 100; ++warmup)
        workload(rounds);
    if (mode == "plain")
    {
        for (unsigned i = 0; i < samples; ++i)
            workload(rounds);
        return 0;
    }
#ifdef LIKWID_PERFMON
    if (mode == "likwid")
    {
        LIKWID_MARKER_INIT;
        LIKWID_MARKER_THREADINIT;
        LIKWID_MARKER_REGISTER("work");
        const auto start = std::chrono::steady_clock::now();
        for (unsigned i = 0; i < samples; ++i)
        {
            LIKWID_MARKER_START("work");
            workload(rounds);
            LIKWID_MARKER_STOP("work");
        }
        const auto elapsed = std::chrono::steady_clock::now() - start;
        double events[2]{};
        int count = 0;
        int size = 2;
        double seconds = 0;
        LIKWID_MARKER_GET("work", &size, events, &seconds, &count);
        LIKWID_MARKER_CLOSE;
        if (count != static_cast<int>(samples) || size != 2 || events[0] <= 0 || events[1] <= 0)
            return 2;
        std::cout << "events per call " << events[0] / samples << ' ' << events[1] / samples
                  << ", wall ns per call "
                  << std::chrono::duration<double, std::nano>(elapsed).count() / samples << '\n';
        return 0;
    }
#endif
    if (mode != "measure" && mode != "split")
    {
        std::cerr << "unavailable benchmark mode: " << mode << '\n';
        return 2;
    }

    cyclemeter::Options options;
    options.events = {cyclemeter::HardwareEvent::cycles, cyclemeter::HardwareEvent::instructions};
    options.exact_samples_per_region = samples;
    if (mode == "split")
        options.kernel_events = options.events;
    cyclemeter::configure(options);
    auto& region = cyclemeter::region("work");
    {
        const cyclemeter::ScopedMeasurement warmup(region);
        workload(rounds);
    }
    cyclemeter::reset();
    const auto start = std::chrono::steady_clock::now();
    for (unsigned i = 0; i < samples; ++i)
    {
        const cyclemeter::ScopedMeasurement measure(region);
        workload(rounds);
    }
    const auto elapsed = std::chrono::steady_clock::now() - start;
    std::cerr << "wall ns per call " << std::chrono::duration<double, std::nano>(elapsed).count() / samples
              << '\n';
    cyclemeter::write_json_report(std::cout, cyclemeter::collect_report());
}
