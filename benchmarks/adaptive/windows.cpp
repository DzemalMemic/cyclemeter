#include <cyclemeter/benchmark.h>
#include <cyclemeter/report.h>

#include "reference_workload.h"
#include "thread_context.h"

#include <algorithm>
#include <array>
#include <charconv>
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
unsigned window_calls = 48;
constexpr unsigned kQuartets = 4;
constexpr unsigned kWindows = 4 * kQuartets;
using Order = std::array<bool, kWindows>;
using Counts = std::array<double, kWindows>;

/// Parses an entire string view as an unsigned integer, throwing invalid_argument when parsing fails or
/// leaves trailing characters, used to validate numeric command-line arguments.
unsigned number(std::string_view text)
{
    unsigned result = 0;
    const auto parsed = std::from_chars(text.data(), text.data() + text.size(), result);
    if (parsed.ec != std::errc{} || parsed.ptr != text.data() + text.size())
        throw std::invalid_argument("expected an unsigned integer");
    return result;
}

/// Builds a window ordering for a seed by shuffling four A or B quartet labels then expanding each quartet
/// into an ABBA or BAAB pattern so paired comparisons stay balanced.
Order order_for(unsigned seed)
{
    std::array<bool, kQuartets> first{false, false, true, true};
    std::mt19937 rng(seed);
    std::shuffle(first.begin(), first.end(), rng);
    Order order{};
    for (unsigned q = 0; q < kQuartets; ++q)
        for (unsigned position = 0; position < 4; ++position)
            order[4 * q + position] = first[q] != (position == 1 || position == 2);
    return order;
}

/// Names the three synthetic workload shapes the benchmark can drive, each exercising a different
/// microarchitectural resource.
enum class Workload
{
    arithmetic,
    branch,
    memory
};

/// Maps a textual workload name to the enum and throws invalid_argument for unrecognised names, used to
/// decode the command-line workload selector.
Workload workload_type(std::string_view name)
{
    if (name == "arithmetic")
        return Workload::arithmetic;
    if (name == "branch")
        return Workload::branch;
    if (name == "memory")
        return Workload::memory;
    throw std::invalid_argument("unknown workload");
}

/// Groups the input data needed by the branch and memory workloads so a single instance can be reused
/// across all windows without reallocating.
class WorkloadState
{
public:
    /// Fills random branch flags for the branch workload or builds a shuffled circular linked list covering
    /// the 2 MiB working set for the memory workload, using a fixed seed for reproducibility.
    explicit WorkloadState(Workload kind)
    {
        std::mt19937 random(9137);
        if (kind == Workload::branch)
        {
            m_flags.resize(16384);
            for (auto& flag : m_flags)
                flag = static_cast<unsigned char>(random() & 1U);
        }
        else if (kind == Workload::memory)
        {
            constexpr unsigned kNodes = 32768;
            m_nodes.resize(kNodes);
            std::vector<unsigned> order(kNodes);
            std::iota(order.begin(), order.end(), 0U);
            // A single cycle covers the 2 MiB working set.
            std::shuffle(order.begin(), order.end(), random);
            for (std::size_t i = 0; i < order.size(); ++i)
                m_nodes[order[i]].next = order[(i + 1) % order.size()];
        }
    }

    /// Select an add or xor instruction from each prepared flag to exercise branching while keeping the
    /// arithmetic result observable.
    __attribute__((noinline, aligned(4096))) void branch(unsigned rounds) const
    {
        std::uint64_t value = 1;
        for (unsigned i = 0; i < rounds; ++i)
        {
            // Distinct instructions on each path keep a real conditional branch.
            if (m_flags[i] != 0)
                asm volatile("addq $3, %0" : "+r"(value) : : "cc");
            else
                asm volatile("xorq $7, %0" : "+r"(value) : : "cc");
        }
        m_sink = value;
    }

    /// Follow dependent next indices around the shuffled ring and save the final position in a volatile
    /// sink to keep the memory accesses observable.
    __attribute__((noinline, aligned(4096))) void memory(unsigned rounds) const
    {
        unsigned cursor = 0;
        for (unsigned i = 0; i < rounds; ++i)
            cursor = m_nodes[cursor].next;
        m_sink = cursor;
    }

private:
    /// Align the next-index field to 64 bytes so adjacent nodes occupy separate lines on machines with
    /// 64-byte cache lines.
    struct alignas(64) Node
    {
        unsigned next = 0;
    };
    static_assert(sizeof(Node) == 64);
    std::vector<unsigned char> m_flags;
    std::vector<Node> m_nodes;
    mutable volatile std::uint64_t m_sink = 0;
};

/// Repeat the selected workload window_calls times in an aligned, out-of-line function to reduce
/// code-placement variation between runs.
__attribute__((noinline, aligned(4096))) void work_window(Workload kind, const WorkloadState& state,
                                                          unsigned rounds)
{
    switch (kind)
    {
        case Workload::arithmetic:
            for (unsigned i = 0; i < window_calls; ++i)
                cyclemeter_reference::workload(rounds);
            break;
        case Workload::branch:
            for (unsigned i = 0; i < window_calls; ++i)
                state.branch(rounds);
            break;
        case Workload::memory:
            for (unsigned i = 0; i < window_calls; ++i)
                state.memory(rounds);
            break;
    }
}

/// Snapshot of the thread's voluntary and involuntary context-switch counters, used to detect scheduling
/// interference across a measured window.
struct Scheduling
{
    long voluntary;
    long involuntary;
};

/// Reads RUSAGE_THREAD and returns the current voluntary and involuntary switch counts, throwing when the
/// system call fails so measurements can trust its value.
Scheduling switches()
{
    rusage measure{};
    if (getrusage(RUSAGE_THREAD, &measure) != 0)
        throw std::runtime_error("cannot read thread scheduling counters");
    return {measure.ru_nvcsw, measure.ru_nivcsw};
}

/// Compare both switch counters with their starting values so the driver can exclude windows with an
/// observed scheduling change.
bool quiet_since(const Scheduling& before)
{
    const auto now = switches();
    return now.voluntary == before.voluntary && now.involuntary == before.involuntary;
}

/// Drives the public Cyclemeter API across all windows, records each with measure_batch, requires
/// user-space RDPMC, and emits per-window mean cycles only when the window was quiet and the report shows
/// one clean sample.
Counts with_cyclemeter(Workload kind, const WorkloadState& workload, const Order& order,
                       const std::array<unsigned, 2>& rounds, const std::array<std::string, kWindows>& names)
{
    cyclemeter::Options settings;
    settings.events = {cyclemeter::HardwareEvent::cycles, cyclemeter::HardwareEvent::instructions};
    settings.exact_samples_per_region = 1;
    cyclemeter::configure(settings);
    std::array<cyclemeter::Region*, kWindows> regions{};
    for (unsigned index = 0; index < kWindows; ++index)
        regions[index] = &cyclemeter::region(names[index]);
    std::array<bool, kWindows> quiet{};
    for (unsigned index = 0; index < kWindows; ++index)
    {
        const auto before = switches();
        const auto count = rounds[order[index] ? 1 : 0];
        // Measure one complete workload window under its own region to retain the ordering of the
        // comparison.
        cyclemeter::measure_batch(*regions[index], 1, [&] { work_window(kind, workload, count); });
        quiet[index] = quiet_since(before);
    }
    const auto report = cyclemeter::collect_report();
    if (report.environment.counter_access != cyclemeter::CounterAccess::user_space)
        throw std::runtime_error("Cyclemeter did not use RDPMC");
    Counts counts{};
    for (unsigned index = 0; index < kWindows; ++index)
    {
        // Match the region name to the planned window before checking counter coverage.
        const auto found = std::find_if(report.regions.begin(), report.regions.end(),
                                        [&](const auto& region) { return region.name == names[index]; });
        if (quiet[index] && found != report.regions.end() && found->cycles.samples == 1 &&
            found->event(cyclemeter::HardwareEvent::instructions).samples == 1 && !found->discarded_samples &&
            !found->counter_read_failures && !found->counter_coverage_gaps && !found->cpu_migrations)
            counts[index] = found->cycles.mean;
    }
    return counts;
}

// Experimental single-thread, non-nested, one process per pair. No report or region registry.
Counts with_direct(Workload kind, const WorkloadState& workload, const Order& order,
                   const std::array<unsigned, 2>& rounds)
{
    auto* thread = cyclemeter::detail::ThreadContext::current();
    if (!thread || thread->counters().access() != cyclemeter::CounterAccess::user_space)
        throw std::runtime_error("Direct capture requires RDPMC");
    auto& group = thread->counters();
    const auto calibration = thread->instrument_profile().cost;
    Counts counts{};
    for (unsigned index = 0; index < kWindows; ++index)
    {
        const auto before = switches();
        const auto count = rounds[order[index] ? 1 : 0];
        cyclemeter::Measurement start{};
        cyclemeter::detail::capture_before_block(group, start);
        work_window(kind, workload, count);
        const auto sample = cyclemeter::detail::capture_after_block(
            start, cyclemeter::detail::timestamp_after_block(), group);
        if (quiet_since(before) && sample.valid_latency && sample.cpu_observed && !sample.cpu_migrated &&
            !sample.schedule_changed && !sample.counter_read_failed && !sample.counter_coverage_gap &&
            sample.counts(0) && sample.counts(1) && sample.counters[0] > calibration.counters[0])
            counts[index] = sample.counters[0] - calibration.counters[0];
    }
    return counts;
}

/// Prints the A or B order string, the raw per-window counts and the paired cycle change percent for the
/// quartets, returning the estimate or none when it could not be computed.
std::optional<double> print_pair(const Order& order, const Counts& counts)
{
    std::array<cyclemeter::CycleQuartet, kQuartets> groups{};
    for (unsigned i = 0; i < kWindows; ++i)
    {
        auto& group = groups[i / 4];
        if (i % 4 == 0 && order[i])
            group.order = cyclemeter::CycleQuartetOrder::baab;
        if (counts[i] > 0 && std::isfinite(counts[i]))
            group.cycles[i % 4] = counts[i];
        std::cout << (order[i] ? 'B' : 'A');
    }
    std::cout << std::setprecision(17);
    for (const double count : counts)
        std::cout << ' ' << count;
    const auto estimate = cyclemeter::paired_cycle_change_percent(groups);
    if (estimate)
        std::cout << ' ' << *estimate;
    else
        std::cout << " unavailable";
    std::cout << '\n';
    return estimate;
}
}  // namespace

/// Dispatches the benchmark driver handling the select subcommand that picks a window size from pilot
/// trials and the measurement modes using either the public API or the direct capture with optional trimmed
/// aggregation.
int main(int argc, char** argv)
{
    if (argc == 2 && std::string_view(argv[1]) == "select")
    {
        std::array<cyclemeter::CycleWindowTrials, 4> pilot{};
        for (auto& trial : pilot)
        {
            long long ns;
            if (!(std::cin >> ns))
                return 2;
            trial.elapsed = std::chrono::nanoseconds(ns);
            for (auto& value : trial.aa_change_percent)
            {
                std::string token;
                if (!(std::cin >> token))
                    return 2;
                if (token != "missing")
                    value = std::stod(token);
            }
        }
        std::cout << cyclemeter::choose_cycle_window(pilot).value_or(0) << '\n';
        return 0;
    }
    const bool trimmed = argc == 6 && std::string_view(argv[5]) == "trimmed";
    if (argc != 5 && !trimmed)
        return 2;
    const bool use_public = std::string_view(argv[1]) == "public";
    window_calls = use_public ? 48 : number(argv[1]);
    if (window_calls != 48 && window_calls != 12 && window_calls != 4 && window_calls != 1)
        return 2;
    const auto kind = workload_type(argv[2]);
    const WorkloadState workload(kind);
    const std::array<unsigned, 2> rounds{10000, number(argv[3])};
    const unsigned seed = number(argv[4]);
    if (kind == Workload::memory)
        workload.memory(32768);
    window_calls = 48;
    work_window(kind, workload, rounds[0]);
    window_calls = use_public ? 48 : number(argv[1]);
    if (use_public)
    {
        std::array<std::string, kWindows> names;
        for (unsigned i = 0; i < kWindows; ++i)
            names[i] = "window_" + std::to_string(i);
        const auto order = order_for(seed);
        const auto change = print_pair(order, with_cyclemeter(kind, workload, order, rounds, names));
        if (change)
            std::cout << *change << "\n";
        else
            std::cout << "unavailable\n";
        return 0;
    }
    cyclemeter::Options settings;
    settings.events = {cyclemeter::HardwareEvent::cycles, cyclemeter::HardwareEvent::instructions};
    settings.exact_samples_per_region = 1;
    cyclemeter::configure(settings);
    const unsigned groups = 48 / window_calls;
    std::array<Order, 48> orders{};
    std::array<Counts, 48> results{};
    for (unsigned i = 0; i < groups; ++i)
        orders[i] = order_for(seed + i * 2654435761U);
    for (unsigned i = 0; i < groups; ++i)
        results[i] = with_direct(kind, workload, orders[i], rounds);
    std::vector<std::optional<double>> changes;
    for (unsigned i = 0; i < groups; ++i)
        changes.push_back(print_pair(orders[i], results[i]));
    const auto result = trimmed ? cyclemeter::trimmed_cycle_groups_percent(changes)
                                : cyclemeter::paired_cycle_groups_percent(changes);
    if (result)
        std::cout << *result << "\n";
    else
        std::cout << "unavailable\n";
}
