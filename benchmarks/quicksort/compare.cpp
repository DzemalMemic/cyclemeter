#include <cyclemeter/benchmark.h>
#include <cyclemeter/report.h>

#include "branch_history.h"
#include "quicksort.h"

#include <benchmark/benchmark.h>
#include <likwid.h>
#include <papi.h>
#define ANKERL_NANOBENCH_IMPLEMENT
#include <nanobench.h>

#include <algorithm>
#include <array>
#include <charconv>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <iomanip>
#include <iostream>
#include <memory>
#include <numeric>
#include <random>
#include <stdexcept>
#include <string>
#include <string_view>
#include <poll.h>
#include <sys/resource.h>
#include <unistd.h>
#include <vector>

namespace
{

constexpr unsigned kWindows = 10;
constexpr unsigned kUnmeasured = ~0U;
using Names = std::array<std::string, kWindows>;
/// Holds the cycles and retired-instructions totals a single sort window contributed, used to report
/// per-window PMU results.
struct Counters
{
    double cycles = 0;
    double instructions = 0;
};
using Counts = std::array<Counters, kWindows>;
/// Parses an entire string_view as an unsigned integer and throws invalid_argument if any characters fail
/// to convert, used to decode perf stat control descriptors from the environment.
unsigned number(std::string_view text)
{
    unsigned result = 0;
    const auto parsed = std::from_chars(text.data(), text.data() + text.size(), result);
    if (parsed.ec != std::errc{} || parsed.ptr != text.data() + text.size())
        throw std::invalid_argument("expected an unsigned integer");
    return result;
}

/// Captures voluntary and involuntary context-switch counts at a point in time so a window can later tell
/// whether the thread was preempted.
struct Scheduling
{
    long voluntary;
    long involuntary;
};

/// Reads the calling thread's rusage context-switch counters and returns them, throwing if the kernel
/// refuses the query.
Scheduling switches()
{
    rusage measure{};
    if (getrusage(RUSAGE_THREAD, &measure) != 0)
        throw std::runtime_error("cannot read thread scheduling counters");
    return {measure.ru_nvcsw, measure.ru_nivcsw};
}

/// Returns true when neither voluntary nor involuntary context-switch count has advanced since the
/// snapshot, marking the window as scheduler-quiet.
bool quiet_since(const Scheduling& before)
{
    const auto now = switches();
    return now.voluntary == before.voluntary && now.involuntary == before.involuntary;
}

using Input = std::array<std::uint32_t, 10000>;
Input input, expected, working;
std::array<long long, kWindows> nanos{};
std::array<bool, kWindows> quiet{};

/// Sorts the working copy while recording elapsed nanoseconds and scheduler quietness for one window,
/// marked noinline so each window has a stable measured call frame.
__attribute__((noinline)) void measure(unsigned index)
{
    const auto before = switches();
    const auto start = std::chrono::steady_clock::now();
    cyclemeter_quicksort::quicksort(working.data(), working.data() + working.size());
    const auto stop = std::chrono::steady_clock::now();
    quiet[index] = quiet_since(before);
    nanos[index] = std::chrono::duration_cast<std::chrono::nanoseconds>(stop - start).count();
}

/// Confirms the just-sorted working buffer matches the precomputed reference and throws otherwise, catching
/// any mistake in the measured sort.
void verify()
{
    if (working != expected)
        throw std::runtime_error("incorrect QuickSort result");
}

/// Refills the working buffer from the pristine input, optionally via the block-reverse copy helper to
/// change which cache lines were written last.
void restore_input(bool reverse)
{
    if (reverse)
        cyclemeter_quicksort::copy_reverse_blocks(input, working);
    else
        working = input;
}

/// Restore the input and time one warm-up sort in window zero. Verify the result and clear the recorded
/// times so that warm-up does not enter the reported run.
void warm_up_sort(bool reverse = false)
{
    restore_input(reverse);
    measure(0);
    verify();
    nanos.fill(0);
}

/// Returns true for every method variant that needs branch-history warm-up rounds before measurement,
/// consolidating the list in one place.
bool extended_warmup(std::string_view method)
{
    return method == "packed" || method == "warm" || method == "alternating" || method == "shuffled" ||
           method == "compact" || method == "hybrid" || method == "aligned" || method == "reverse" ||
           method == "combined";
}

/// Drives the Cyclemeter measurement path by selecting the branch-conditioning strategy for the requested
/// method, performing warm-up rounds when needed, and collecting cycles and instructions per window from
/// the final report.
__attribute__((noinline)) Counts with_cyclemeter(const Names& names, std::string_view method)
{
    const bool extended = extended_warmup(method);
    const bool reverse = method == "reverse" || method == "combined";
    const bool compact = method == "compact" || method == "aligned" || reverse;
    const bool hybrid = method == "hybrid";
    const unsigned mask = method == "alternating"                       ? cyclemeter_quicksort::kAlternating
                          : (method == "shuffled" || compact || hybrid) ? cyclemeter_quicksort::kShuffled
                                                                        : 0;
    cyclemeter_quicksort::BranchHistory history, shorter;
    if (method == "packed")
        history = cyclemeter_quicksort::packed_history();
    else if (extended)
        history = cyclemeter_quicksort::branch_history(compact);
    if (hybrid)
        shorter = cyclemeter_quicksort::branch_history(true);
    // Apply the selected packed, hybrid or masked branch history before sorting so the comparison can vary
    // predictor preparation independently of the input.
    const auto condition = [&]
    {
        if (method == "packed")
        {
            for (unsigned pass = 0; pass < cyclemeter_quicksort::kCompactPasses; ++pass)
                cyclemeter_quicksort::condition_branches(history, 1U << pass, {true, 1});
        }
        else if (hybrid)
        {
            for (auto pattern : cyclemeter_quicksort::kHybridPlan)
                cyclemeter_quicksort::condition_branches(pattern.compact ? shorter : history, mask, pattern);
        }
        else if (mask)
            cyclemeter_quicksort::condition_branches(
                history, mask, {compact, compact ? cyclemeter_quicksort::kCompactPasses : 4U});
    };
    cyclemeter::Options settings;
    settings.events = {cyclemeter::HardwareEvent::cycles, cyclemeter::HardwareEvent::instructions};
    settings.exact_samples_per_region = 1;
    cyclemeter::configure(settings);
    std::array<cyclemeter::Region*, kWindows> regions{};
    for (unsigned index = 0; index < kWindows; ++index)
        regions[index] = &cyclemeter::region(names[index]);
    const bool deferred = method == "deferred";
    std::array<std::unique_ptr<cyclemeter::DeferredRecorder>, kWindows> recorders;
    if (deferred)
    {
        // One recorder per sort keeps all ten samples pending until the loop is complete.
        for (unsigned index = 0; index < kWindows; ++index)
            recorders[index] = std::make_unique<cyclemeter::DeferredRecorder>(*regions[index], 1);
    }
    if (method != "cyclemeter")
    {
        for (auto* region : regions)
            cyclemeter::prepare_region(*region);
        const unsigned rounds = extended ? 12 : 1;
        for (unsigned round = 0; round < rounds; ++round)
        {
            condition();
            warm_up_sort(reverse);
        }
    }
    for (unsigned index = 0; index < kWindows; ++index)
    {
        condition();
        restore_input(reverse);
        // Capture the current window index so both recording paths invoke the same measured sort.
        const auto sort = [&] { measure(index); };
        if (deferred)
            recorders[index]->measure(sort);
        else
            cyclemeter::measure_batch(*regions[index], 1, sort);
        verify();
    }
    if (deferred)
    {
        for (auto& recorder : recorders)
            recorder->flush();
    }
    const auto report = cyclemeter::collect_report();
    if (report.environment.counter_access != cyclemeter::CounterAccess::user_space)
        throw std::runtime_error("Cyclemeter did not use RDPMC");
    Counts counts{};
    for (unsigned index = 0; index < kWindows; ++index)
    {
        // Find the region assigned to this sort by name to recover its counters from the combined
        // report.
        const auto found = std::find_if(report.regions.begin(), report.regions.end(),
                                        [&](const auto& region) { return region.name == names[index]; });
        if (found != report.regions.end() && found->cycles.samples == 1 &&
            found->event(cyclemeter::HardwareEvent::instructions).samples == 1 && !found->discarded_samples &&
            !found->counter_read_failures && !found->counter_coverage_gaps && !found->cpu_migrations)
            counts[index] = {found->cycles.mean, found->event(cyclemeter::HardwareEvent::instructions).mean};
    }
    return counts;
}

// Keep a 4096-byte-aligned local anchor live across the call to the same measurement function in the
// aligned and combined variants.
__attribute__((noinline)) Counts with_aligned_stack(const Names& names, std::string_view method)
{
    alignas(4096) unsigned char anchor{};
    asm volatile("" : : "r"(&anchor) : "memory");
    const auto counts = with_cyclemeter(names, method);
    asm volatile("" : : "r"(&anchor) : "memory");
    return counts;
}

/// A Google Benchmark reporter that captures the CYCLES and INSTRUCTIONS counters for each named window and
/// flags duplicates or unexpected names.
class CounterReporter : public benchmark::BenchmarkReporter
{
public:
    /// Stores the window names so later ReportRuns calls can map each run back to its planned index.
    explicit CounterReporter(const std::array<std::string, kWindows>& names)
        : m_names(names)
    {
    }

    /// Overrides the context hook as a no-op that accepts every environment, since the reporter only needs
    /// per-run counter data.
    bool ReportContext(const Context&) override { return true; }

    /// Map each iteration report to its window and reject duplicates or unknown names. Keep both
    /// counters only for a single unskipped iteration with a positive instruction count.
    void ReportRuns(const std::vector<Run>& runs) override
    {
        for (const auto& run : runs)
        {
            if (run.run_type != Run::RT_Iteration)
                continue;
            const auto name = std::find(m_names.begin(), m_names.end(), run.run_name.function_name);
            if (name == m_names.end())
                throw std::runtime_error("unexpected Google Benchmark report name");
            const auto index = static_cast<std::size_t>(name - m_names.begin());
            if (seen[index])
                throw std::runtime_error("duplicate Google Benchmark report");
            seen[index] = true;
            const auto cycles = run.counters.find("CYCLES");
            const auto instructions = run.counters.find("INSTRUCTIONS");
            if (run.skipped == benchmark::internal::NotSkipped && run.iterations == 1 &&
                cycles != run.counters.end() && instructions != run.counters.end() &&
                instructions->second.value > 0)
                counts[index] = {cycles->second.value, instructions->second.value};
        }
    }

    Counts counts{};
    std::array<bool, kWindows> seen{};

private:
    const std::array<std::string, kWindows>& m_names;
};

/// Registers one single-iteration benchmark per window with Google Benchmark, runs them, and verifies each
/// window executed exactly once in planned order before returning the collected counts.
Counts with_google(const Names& names)
{
    char program[] = "same-process";
    char events[] = "--benchmark_perf_counters=CYCLES,INSTRUCTIONS";
    char* arguments[]{program, events, nullptr};
    int argc = 2;
    benchmark::Initialize(&argc, arguments);
    CounterReporter reporter(names);
    std::array<unsigned, kWindows> execution_order{};
    execution_order.fill(kUnmeasured);
    unsigned windows = 0;
    for (unsigned index = 0; index < kWindows; ++index)
    {
        // Capture the scheduled index by value, record actual execution order and restore the input
        // before sorting. Verify the result after the framework's iteration loop.
        benchmark::RegisterBenchmark(
            names[index],
            [&, index](benchmark::State& state)
            {
                if (windows >= kWindows)
                    throw std::runtime_error("Google Benchmark measured an unexpected extra window");
                execution_order[windows++] = index;
                working = input;
                for (auto unused : state)
                {
                    (void)unused;
                    measure(index);
                }
                verify();
            })
            ->Iterations(1)
            ->Repetitions(1);
    }
    if (benchmark::RunSpecifiedBenchmarks(&reporter) != kWindows || windows != kWindows)
        throw std::runtime_error("wrong number of Google Benchmark windows");
    benchmark::Shutdown();
    for (unsigned index = 0; index < kWindows; ++index)
    {
        if (!reporter.seen[index] || execution_order[index] != index)
            throw std::runtime_error("Google Benchmark omitted or reordered a planned window");
    }
    return reporter.counts;
}

/// Translates a PAPI status code into an exception carrying PAPI_strerror text when the call did not return
/// PAPI_OK.
void papi_check(int status)
{
    if (status != PAPI_OK)
        throw std::runtime_error(PAPI_strerror(status));
}

/// Measures each window with PAPI by starting a user-domain eventset with total cycles and instructions
/// around measure, then returns the per-window counter values.
Counts with_papi()
{
    if (PAPI_library_init(PAPI_VER_CURRENT) != PAPI_VER_CURRENT)
        throw std::runtime_error("PAPI initialization failed");
    papi_check(PAPI_set_domain(PAPI_DOM_USER));
    int events = PAPI_NULL;
    papi_check(PAPI_create_eventset(&events));
    papi_check(PAPI_add_event(events, static_cast<int>(PAPI_TOT_CYC)));
    papi_check(PAPI_add_event(events, static_cast<int>(PAPI_TOT_INS)));
    Counts counts{};
    for (unsigned index = 0; index < kWindows; ++index)
    {
        working = input;
        papi_check(PAPI_start(events));
        measure(index);
        long long counters[2]{};
        papi_check(PAPI_stop(events, counters));
        verify();
        if (counters[1] > 0)
            counts[index] = {static_cast<double>(counters[0]), static_cast<double>(counters[1])};
    }
    papi_check(PAPI_cleanup_eventset(events));
    papi_check(PAPI_destroy_eventset(&events));
    PAPI_shutdown();
    return counts;
}

/// Point LIKWID_PERF_PID at this process and mark each window. Retain cycles and instructions for a
/// region only if LIKWID reports one call, two events and a positive instruction count.
Counts with_likwid(const Names& names)
{
    const auto pid = std::to_string(getpid());
    if (setenv("LIKWID_PERF_PID", pid.c_str(), 1) != 0)
        throw std::runtime_error("cannot set LIKWID target");
    likwid_markerInit();
    likwid_markerThreadInit();
    for (const auto& name : names)
        if (likwid_markerRegisterRegion(name.c_str()) != 0)
            throw std::runtime_error("LIKWID marker registration failed");
    Counts counts{};
    for (unsigned index = 0; index < kWindows; ++index)
    {
        const auto* name = names[index].c_str();
        working = input;
        if (likwid_markerStartRegion(name) != 0)
            throw std::runtime_error("LIKWID marker start failed");
        measure(index);
        if (likwid_markerStopRegion(name) != 0)
            throw std::runtime_error("LIKWID marker stop failed");
        verify();
        int event_count = 2;
        double event_values[2]{};
        double seconds = 0;
        int calls = 0;
        likwid_markerGetRegion(name, &event_count, event_values, &seconds, &calls);
        if (calls == 1 && event_count == 2 && event_values[1] > 0)
            counts[index] = {event_values[0], event_values[1]};
    }
    likwid_markerClose();
    return counts;
}

/// Measures each window with ankerl nanobench configured for one epoch of one iteration and PMU counters,
/// verifying exactly one invocation and a positive instruction median per window.
Counts with_ankerl(const Names& names)
{
    using ankerl::nanobench::Result;
    ankerl::nanobench::Bench bench;
    bench.output(nullptr).epochs(1).epochIterations(1).warmup(0).performanceCounters(true);
    Counts counts{};
    for (unsigned index = 0; index < kWindows; ++index)
    {
        working = input;
        unsigned calls = 0;
        // Count invocations while sorting this window so the harness can reject extra iterations by
        // nanobench.
        bench.run(names[index],
                  [&]
                  {
                      ++calls;
                      measure(index);
                  });
        if (calls != 1)
            throw std::runtime_error("ankerl::nanobench window workload did not execute once");
        verify();
        const auto& result = bench.results().back();
        if (!result.has(Result::Measure::cpucycles) || !result.has(Result::Measure::instructions))
            throw std::runtime_error("ankerl::nanobench is missing PMU counters");
        if (result.median(Result::Measure::instructions) > 0)
            counts[index] = {result.median(Result::Measure::cpucycles),
                             result.median(Result::Measure::instructions)};
    }
    return counts;
}

/// Reads an environment variable holding a file descriptor number used to talk to an external perf stat
/// control channel, throwing when the variable is missing.
int control_descriptor(const char* name)
{
    const auto* value = std::getenv(name);
    if (value == nullptr)
        throw std::runtime_error("perf stat control descriptor missing");
    return static_cast<int>(number(value));
}

/// Sends a control command to perf stat and waits up to one second for an "ack" reply on the
/// acknowledgement descriptor, throwing on write, poll, or reply errors.
void perf_control(int command, int acknowledgement, std::string_view request)
{
    if (write(command, request.data(), request.size()) != static_cast<ssize_t>(request.size()))
        throw std::runtime_error("perf stat control write failed");
    pollfd ready{acknowledgement, POLLIN, 0};
    char response[16];
    if (poll(&ready, 1, 1000) != 1)
        throw std::runtime_error("perf stat control acknowledgement timed out");
    const auto count = read(acknowledgement, response, sizeof(response));
    if (count < 3 || std::string_view(response, 3) != "ack")
        throw std::runtime_error("perf stat control acknowledgement invalid");
}

/// Drives perf stat externally by enabling counting just around each measure call and disabling it
/// afterwards, using the control and acknowledgement descriptors from the environment.
void with_perf()
{
    const int command = control_descriptor("CYCLEMETER_PERF_COMMAND");
    const int acknowledgement = control_descriptor("CYCLEMETER_PERF_ACK");

    for (unsigned index = 0; index < kWindows; ++index)
    {
        working = input;
        perf_control(command, acknowledgement, "enable\n");
        measure(index);

        perf_control(command, acknowledgement, "disable\n");
        verify();
    }
}
}  // namespace
/// Program entry that seeds the input with mt19937(20261226), builds the reference sorted array and window
/// names, dispatches to the measurement backend selected by argv[1], and prints nanos cycles instructions
/// quiet for every window.
int main(int argc, char** argv)
try
{
    if (argc != 2)
        throw std::invalid_argument("expected method");
    const std::string_view method = argv[1];
    std::mt19937 rng(20261226);
    for (auto& n : input)
        n = rng();
    expected = input;
    std::sort(expected.begin(), expected.end());
    Names names;
    for (unsigned i = 0; i < kWindows; ++i)
        names[i] = "sort_" + std::to_string(i);
    const bool prepared = method == "prepared" || method == "deferred" || extended_warmup(method);
    if (!prepared)
        warm_up_sort();
    Counts counts{};
    if (method == "aligned" || method == "combined")
        counts = with_aligned_stack(names, method);
    else if (method == "cyclemeter" || prepared)
        counts = with_cyclemeter(names, method);
    else if (method == "papi")
        counts = with_papi();
    else if (method == "likwid")
        counts = with_likwid(names);
    else if (method == "google")
        counts = with_google(names);
    else if (method == "ankerl")
        counts = with_ankerl(names);
    else if (method == "perf")
        with_perf();
    else if (method == "clock")
    {
        for (unsigned i = 0; i < kWindows; ++i)
        {
            working = input;
            measure(i);
            verify();
        }
    }
    else
        throw std::invalid_argument("unknown method");
    std::cout << std::setprecision(17);
    for (unsigned i = 0; i < kWindows; ++i)
    {
        if (nanos[i] <= 0)
            throw std::runtime_error("missing sort");
        std::cout << nanos[i] << ' ' << counts[i].cycles << ' ' << counts[i].instructions << ' ' << quiet[i]
                  << '\n';
    }
}
catch (const std::exception& e)
{
    std::cerr << e.what() << '\n';
    return 2;
}
