#include <cyclemeter/benchmark.h>
#include <cyclemeter/report.h>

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
struct Counters
{
    double cycles = 0;
    double instructions = 0;
};
using Counts = std::array<Counters, kWindows>;
unsigned number(std::string_view text)
{
    unsigned result = 0;
    const auto parsed = std::from_chars(text.data(), text.data() + text.size(), result);
    if (parsed.ec != std::errc{} || parsed.ptr != text.data() + text.size())
        throw std::invalid_argument("expected an unsigned integer");
    return result;
}

struct Scheduling
{
    long voluntary;
    long involuntary;
};

Scheduling switches()
{
    rusage measure{};
    if (getrusage(RUSAGE_THREAD, &measure) != 0)
        throw std::runtime_error("cannot read thread scheduling counters");
    return {measure.ru_nvcsw, measure.ru_nivcsw};
}

bool quiet_since(const Scheduling& before)
{
    const auto now = switches();
    return now.voluntary == before.voluntary && now.involuntary == before.involuntary;
}

using Input = std::array<std::uint32_t, 10000>;
Input input, expected, working;
std::array<long long, kWindows> nanos{};
std::array<bool, kWindows> quiet{};

__attribute__((noinline)) void measure(unsigned index)
{
    const auto before = switches();
    const auto start = std::chrono::steady_clock::now();
    cyclemeter_quicksort::quicksort(working.data(), working.data() + working.size());
    const auto stop = std::chrono::steady_clock::now();
    quiet[index] = quiet_since(before);
    nanos[index] = std::chrono::duration_cast<std::chrono::nanoseconds>(stop - start).count();
}

void verify()
{
    if (working != expected)
        throw std::runtime_error("incorrect QuickSort result");
}
Counts with_cyclemeter(const Names& names)
{
    cyclemeter::Options settings;
    settings.events = {cyclemeter::HardwareEvent::cycles, cyclemeter::HardwareEvent::instructions};
    settings.exact_samples_per_region = 1;
    cyclemeter::configure(settings);
    std::array<cyclemeter::Region*, kWindows> regions{};
    for (unsigned index = 0; index < kWindows; ++index)
        regions[index] = &cyclemeter::region(names[index]);
    for (unsigned index = 0; index < kWindows; ++index)
    {
        working = input;
        cyclemeter::measure_batch(*regions[index], 1, [&] { measure(index); });
        verify();
    }
    const auto report = cyclemeter::collect_report();
    if (report.environment.counter_access != cyclemeter::CounterAccess::user_space)
        throw std::runtime_error("Cyclemeter did not use RDPMC");
    Counts counts{};
    for (unsigned index = 0; index < kWindows; ++index)
    {
        const auto found = std::find_if(report.regions.begin(), report.regions.end(),
                                        [&](const auto& region) { return region.name == names[index]; });
        if (found != report.regions.end() && found->cycles.samples == 1 &&
            found->event(cyclemeter::HardwareEvent::instructions).samples == 1 && !found->discarded_samples &&
            !found->counter_read_failures && !found->counter_coverage_gaps && !found->cpu_migrations)
            counts[index] = {found->cycles.mean, found->event(cyclemeter::HardwareEvent::instructions).mean};
    }
    return counts;
}

class CounterReporter : public benchmark::BenchmarkReporter
{
public:
    explicit CounterReporter(const std::array<std::string, kWindows>& names)
        : m_names(names)
    {
    }

    bool ReportContext(const Context&) override { return true; }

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

void papi_check(int status)
{
    if (status != PAPI_OK)
        throw std::runtime_error(PAPI_strerror(status));
}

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

int control_descriptor(const char* name)
{
    const auto* value = std::getenv(name);
    if (value == nullptr)
        throw std::runtime_error("perf stat control descriptor missing");
    return static_cast<int>(number(value));
}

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
    working = input;
    measure(0);
    verify();
    nanos.fill(0);
    Counts counts{};
    if (method == "cyclemeter")
        counts = with_cyclemeter(names);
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
