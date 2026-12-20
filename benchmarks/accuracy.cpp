// Run the same fixed workload with Cyclemeter, plain (for perf stat), or optional LIKWID markers.
#include <cyclemeter/benchmark.h>
#include <cyclemeter/report.h>

#ifdef LIKWID_PERFMON
#include <likwid-marker.h>
#endif

#if defined(__linux__)
#include <poll.h>
#include <unistd.h>
#endif

#include <charconv>
#include <chrono>
#include <cstdint>
#include <iomanip>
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

// Keep the instruction stream inside a batch identical for all three instruments.
__attribute__((noinline)) void run_batch(unsigned rounds, unsigned size)
{
    for (unsigned i = 0; i < size; ++i)
        workload(rounds);
}

bool positive(std::string_view text, unsigned& value)
{
    const auto end = text.data() + text.size();
    const auto parsed = std::from_chars(text.data(), end, value);
    return parsed.ec == std::errc{} && parsed.ptr == end && value > 0;
}

#if defined(__linux__)
// perf stat sends an acknowledgement only after changing the group's state.
bool control(int command, int acknowledgement, std::string_view request)
{
    if (::write(command, request.data(), request.size()) != static_cast<ssize_t>(request.size()))
        return false;
    pollfd response{acknowledgement, POLLIN, 0};
    char buffer[16];
    if (::poll(&response, 1, 5000) != 1)
        return false;
    const auto size = ::read(acknowledgement, buffer, sizeof(buffer));
    return size >= 3 && std::string_view(buffer, 3) == "ack";
}
#endif

// The standalone benchmark owns the registry. Keep both probes out of the workload report.
cyclemeter::DistributionSummary empty_batches(cyclemeter::Region& region)
{
    cyclemeter::reset();
    for (unsigned i = 0; i < 128; ++i)
    {
        const auto begin = cyclemeter::begin_measurement();
        cyclemeter::detail::end_batch(region, begin, 1);
    }
    const auto report = cyclemeter::collect_report();
    return report.regions.empty() ? cyclemeter::DistributionSummary{} : report.regions.front().cycles;
}
}  // namespace

int main(int argc, char** argv)
{
    unsigned rounds = 1000;
    unsigned samples = 2000;
    const std::string_view mode = argc > 3 ? argv[3] : "measure";
    unsigned batch = 1;
    const bool automatic = argc > 4 && std::string_view(argv[4]) == "auto";
    if ((mode == "controlled" ? argc != 7 : argc > 5) ||
        (argc > 4 && !automatic && !positive(argv[4], batch)) || batch > 65536 ||
        (argc > 1 && !positive(argv[1], rounds)) || (argc > 2 && !positive(argv[2], samples)) ||
        samples > 1'000'000)
    {
        std::cerr << "usage: cyclemeter_accuracy [rounds [samples (1..1000000) "
                     "[measure|split|frequency|plain|likwid|calibrate [batch|auto]]]]\n";
        return 2;
    }
    if (mode == "capabilities")
    {
#ifdef LIKWID_PERFMON
        if (init_configuration() == 0 && get_configuration() != nullptr &&
            get_configuration()->daemonMode == ACCESSMODE_PERF)
        {
            std::cout << "likwid-perf\n";
            return 0;
        }
#endif
        std::cout << "perf-only\n";
        return 0;
    }
    // In process-wide mode perf also counts this fixed warm-up.
    for (int warmup = 0; warmup < 100; ++warmup)
        workload(1000);
    if (automatic || mode == "calibrate")
        batch = cyclemeter::choose_batch_size([&] { workload(rounds); });
    if (mode == "calibrate")
    {
        std::cout << batch << '\n';
        return 0;
    }
    if (mode == "plain")
    {
        for (unsigned i = 0; i < samples; ++i)
            run_batch(rounds, batch);
        return 0;
    }
    const auto work = [&] { run_batch(rounds, batch); };
#if defined(__linux__)
    if (mode == "controlled")
    {
        cyclemeter::warm_up(work);
        unsigned command = 0, ack = 0;
        if (!positive(argv[5], command) || !positive(argv[6], ack) ||
            !control(static_cast<int>(command), static_cast<int>(ack), "enable\n"))
            return 2;
        for (unsigned i = 0; i < samples; ++i)
            run_batch(rounds, batch);
        if (!control(static_cast<int>(command), static_cast<int>(ack), "disable\n"))
            return 2;
        std::cout << "window complete\n";
        return 0;
    }
#endif
#ifdef LIKWID_PERFMON
    if (mode == "likwid")
    {
        LIKWID_MARKER_INIT;
        LIKWID_MARKER_THREADINIT;
        LIKWID_MARKER_REGISTER("work");
        cyclemeter::warm_up(work);
        const auto start = std::chrono::steady_clock::now();
        for (unsigned i = 0; i < samples; ++i)
        {
            LIKWID_MARKER_START("work");
            run_batch(rounds, batch);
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
        std::cout << std::setprecision(17) << "{\"samples\":" << count << ",\"batch_size\":" << batch
                  << ",\"instructions\":" << events[0] / samples << ",\"cycles\":" << events[1] / samples
                  << ",\"wall_ns\":" << std::chrono::duration<double, std::nano>(elapsed).count() / samples
                  << "}\n";
        return 0;
    }
#endif
    if (mode != "measure" && mode != "split" && mode != "frequency")
    {
        std::cerr << "unavailable benchmark mode: " << mode << '\n';
        return 2;
    }

    cyclemeter::Options options;
    options.events = {cyclemeter::HardwareEvent::cycles, cyclemeter::HardwareEvent::instructions};
    options.exact_samples_per_region = samples;
    if (mode == "frequency")
        options.events.push_back(cyclemeter::HardwareEvent::ref_cycles);
    if (mode == "split")
        options.kernel_events = options.events;
    cyclemeter::configure(options);
    auto& region = cyclemeter::region("work");
    const auto before = empty_batches(region);
    const auto warmup = cyclemeter::warm_up(work);
    cyclemeter::reset();
    const auto start = std::chrono::steady_clock::now();
    for (unsigned i = 0; i < samples; ++i)
    {
        const auto begin = cyclemeter::begin_measurement();
        run_batch(rounds, batch);
        cyclemeter::detail::end_batch(region, begin, batch);
    }
    const auto elapsed = std::chrono::steady_clock::now() - start;
    auto report = cyclemeter::collect_report();
    const auto after = empty_batches(region);
    if (report.regions.size() != 1)
        return 2;
    auto& diagnostics = report.regions.front().benchmark.emplace();
    diagnostics.warmup_windows = warmup.windows;
    diagnostics.warmup_stable = warmup.stable;
    diagnostics.calibrate(before, after);
    std::cerr << "wall ns per batch " << std::chrono::duration<double, std::nano>(elapsed).count() / samples
              << '\n';
    cyclemeter::write_json_report(std::cout, report);
}
