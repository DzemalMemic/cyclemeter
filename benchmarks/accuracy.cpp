// Run a fixed workload under Cyclemeter, perf stat or optional LIKWID markers.
// Linux also supports controlled counter windows and timed reference runs.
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

// Keep the inner loop at a stable page offset when the surrounding driver changes.
__attribute__((noinline, aligned(4096))) void workload(unsigned rounds)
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

/// Drives cyclemeter benchmark_batches over the xorshift workload, validates the sample and batch
/// arguments, and prints the full estimate with per-run raw cycles as JSON.
int short_benchmark(unsigned rounds, unsigned samples, unsigned batch, bool automatic)
{
    cyclemeter::BenchmarkOptions options;
    const unsigned per_run = 4 * options.runs;
    if (samples < 3 * per_run || samples > 1000 * per_run || (!automatic && batch % 4 != 0))
    {
        std::cerr << "short requires 180..60000 samples and auto or a batch divisible by four\n";
        return 2;
    }
    options.samples_per_size = samples / per_run;
    options.fixed_batch_step = automatic ? 0 : batch / 4;
    options.retain_samples = true;
    // Run the number of operations selected by each slope trial while keeping the work per operation
    // fixed.
    const auto estimate =
        cyclemeter::benchmark_batches("work", [&](unsigned size) { run_batch(rounds, size); }, options);
    if (estimate.runs.empty())
    {
        std::cerr << "short requires a user-mode hardware cycle counter\n";
        return 2;
    }
    std::cout << std::setprecision(17) << "{\"backend\":\""
              << (estimate.access == cyclemeter::CounterAccess::user_space ? "user_space" : "system_call")
              << "\",\"quality\":\"" << estimate.quality << "\",\"samples\":" << estimate.samples
              << ",\"discarded\":" << estimate.discarded << ",\"step\":" << estimate.batch_step
              << ",\"cycles_per_operation\":" << estimate.cycles_per_operation << ",\"median_ci95\":["
              << estimate.interval.first << ',' << estimate.interval.second << ']'
              << ",\"mad\":" << estimate.mad << ",\"relative_residual\":" << estimate.relative_residual
              << ",\"relative_uncertainty\":" << estimate.relative_uncertainty
              << ",\"warmup_windows\":" << estimate.warmup_windows << ",\"warmup_stable\":" << std::boolalpha
              << estimate.warmup_stable << ",\"empty_before\":" << estimate.empty_before
              << ",\"empty_after\":" << estimate.empty_after
              << ",\"pilot_limited\":" << estimate.pilot_limited
              << ",\"largest_batch_median\":" << estimate.largest_batch_median
              << ",\"largest_batch_p99\":" << estimate.largest_batch_p99
              << ",\"calibration_drift\":" << estimate.calibration_drift << ",\"runs\":[";
    const char* separator = "";
    for (const auto& run : estimate.runs)
    {
        std::cout << separator << "{\"cycles_per_operation\":" << run.cycles_per_operation
                  << ",\"relative_residual\":" << run.relative_residual << ",\"raw_cycles\":[";
        const char* group_separator = "";
        for (const auto& group : run.raw_cycles)
        {
            std::cout << group_separator << '[';
            const char* comma = "";
            for (double value : group)
            {
                std::cout << comma << value;
                comma = ",";
            }
            std::cout << ']';
            group_separator = ",";
        }
        std::cout << "]}";
        separator = ",";
    }
    std::cout << "]}\n";
    return 0;
}

/// Parses an entire string_view as a strictly positive unsigned using from_chars, returning true only when
/// the whole input converted and the value is non-zero.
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

/// After warming up, runs the batch work for samples iterations, optionally gating each iteration with perf
/// enable/disable control messages, and prints wall nanoseconds per batch.
int time_reference_blocks(unsigned rounds, unsigned samples, unsigned batch, bool perf, char** argv)
{
    unsigned command = 0, ack = 0;
    if (perf && (!positive(argv[5], command) || !positive(argv[6], ack)))
        return 2;
    // Warm the same batch used in the timed loop before starting the wall clock.
    cyclemeter::warm_up([&] { run_batch(rounds, batch); });
    const auto start = std::chrono::steady_clock::now();
    if (perf)
    {
        for (unsigned i = 0; i < samples; ++i)
        {
            if (!control(static_cast<int>(command), static_cast<int>(ack), "enable\n"))
                return 2;
            run_batch(rounds, batch);
            if (!control(static_cast<int>(command), static_cast<int>(ack), "disable\n"))
                return 2;
        }
    }
    else
    {
        for (unsigned i = 0; i < samples; ++i)
            run_batch(rounds, batch);
    }
    const auto elapsed = std::chrono::steady_clock::now() - start;
    std::cout << std::setprecision(17) << std::chrono::duration<double, std::nano>(elapsed).count() / samples
              << '\n';
    return 0;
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

/// Dispatch the selected benchmark or the capabilities query. Linux timed-plain measures reference time.
/// The controlled and timed-perf modes also require a command descriptor and an acknowledgement
/// descriptor after the batch argument.
int main(int argc, char** argv)
{
    unsigned rounds = 1000;
    unsigned samples = 2000;
    const std::string_view mode = argc > 3 ? argv[3] : "measure";
    unsigned batch = 1;
    const bool automatic = argc > 4 && std::string_view(argv[4]) == "auto";
    if (((mode == "controlled" || mode == "timed-perf") ? argc != 7 : argc > 5) ||
        (argc > 4 && !automatic && !positive(argv[4], batch)) || batch > 65536 ||
        (argc > 1 && !positive(argv[1], rounds)) || (argc > 2 && !positive(argv[2], samples)) ||
        samples > 1'000'000)
    {
        std::cerr << "usage: cyclemeter_accuracy [rounds [samples (1..1000000) "
                     "[measure|short|split|frequency|plain|likwid|calibrate [batch|auto]]]]\n";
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
    if (mode == "short")
    {
        try
        {
            return short_benchmark(rounds, samples, batch, automatic || argc <= 4);
        }
        catch (const std::exception& error)
        {
            std::cerr << error.what() << '\n';
            return 2;
        }
    }
    if (automatic || mode == "calibrate")
        // Time one workload invocation so calibration can choose the number to repeat per batch.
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
    // Bind the chosen rounds and batch size to one callable so the reference loop replays the same work on
    // each invocation.
    const auto work = [&] { run_batch(rounds, batch); };
#if defined(__linux__)
    if (mode == "timed-plain" || mode == "timed-perf")
        return time_reference_blocks(rounds, samples, batch, mode == "timed-perf", argv);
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
