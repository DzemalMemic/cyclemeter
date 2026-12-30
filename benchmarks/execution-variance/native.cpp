#include "native.h"
#include "guard.h"
#include "thread_switch_ring.h"
#include <immintrin.h>
#include <sys/mman.h>
#include <fstream>
#include <cstdio>
#include <memory>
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

#include <unistd.h>
#include <vector>

namespace
{
unsigned window_calls = 48;
constexpr unsigned kQuartets = 4;
constexpr unsigned kWindows = 4 * kQuartets;

/// Parses the entire string_view as an unsigned integer and throws when any character fails to consume so
/// argv handling fails fast on malformed input.
unsigned number(std::string_view text)
{
    unsigned result = 0;
    const auto parsed = std::from_chars(text.data(), text.data() + text.size(), result);
    if (parsed.ec != std::errc{} || parsed.ptr != text.data() + text.size())
        throw std::invalid_argument("expected an unsigned integer");
    return result;
}

/// Shuffle two ABBA and two BAAB quartets reproducibly. The native driver uses the first label as the
/// starting side of its mirrored schedule.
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

/// Enumerates the three reference workload families this benchmark drives, used to select pointer chase,
/// branch mix, or arithmetic reference code.
enum class Workload
{
    arithmetic,
    branch,
    memory
};

/// Maps a textual workload name onto the Workload enum and throws for unknown names so argv parsing rejects
/// unsupported workload selections early.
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

/// Owns the per-workload mutable state including the branch flag vector, the huge-page pointer chase arena,
/// cold-line probes, and a volatile sink for workload outputs.
class WorkloadState
{
public:
    /// Build branch flags or link a shuffled 2 MiB memory arena. For the arena, request a page policy and
    /// check the reported huge-page usage before measuring.
    explicit WorkloadState(Workload kind, bool control, bool huge)
    {
        std::mt19937 random(9137);
        if (kind == Workload::branch)
        {
            m_flags.resize(16384);
            for (auto& flag : m_flags)
                flag = static_cast<unsigned char>(random() & 1U);
            original_flags = m_flags;
            if (control)
                for (unsigned i = 0; i < m_flags.size(); ++i)
                    m_flags[i] = i & 1U;
        }
        else if (kind == Workload::memory)
        {
            const unsigned nodes = control ? 256 : 32768;
            // Private, aligned storage. Both treatments use the same node layout and input.
            constexpr std::size_t bytes = 2 * 1024 * 1024;
            if (nodes * sizeof(Node) != bytes)
                throw std::runtime_error("expected full pointer chase");
            auto* mapping = static_cast<char*>(
                mmap(nullptr, bytes * 2, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0));
            if (mapping == MAP_FAILED)
                throw std::runtime_error("mmap");
            m_storage.reset(mapping);
            const auto base = (reinterpret_cast<std::uintptr_t>(mapping) + bytes - 1) & ~(bytes - 1);
            auto* aligned = reinterpret_cast<void*>(base);
            if (madvise(aligned, bytes, huge ? MADV_HUGEPAGE : MADV_NOHUGEPAGE))
                throw std::runtime_error("madvise");
            m_nodes = new (aligned) Node[32768]{};
            std::vector<unsigned> order(nodes);
            std::iota(order.begin(), order.end(), 0U);
            // A single cycle covers 2 MiB, or 16 KiB for the small diagnostic control.
            std::shuffle(order.begin(), order.end(), random);
            for (std::size_t i = 0; i < order.size(); ++i)
                m_nodes[order[i]].next = order[(i + 1) % order.size()];
            unsigned slot = 0;
            for (auto& point : cold_lines)
            {
                point = &m_nodes[slot];
                for (unsigned step = 0; step < 97; ++step)
                    slot = m_nodes[slot].next;
            }
            std::ifstream maps("/proc/self/smaps");
            bool inside = false;
            long kib = -1;
            for (std::string line; std::getline(maps, line);)
            {
                unsigned long lo = 0, hi = 0;
                if (std::sscanf(line.c_str(), "%lx-%lx", &lo, &hi) == 2)
                    inside = lo <= base && hi >= base + bytes;
                if (inside && std::sscanf(line.c_str(), "AnonHugePages: %ld kB", &kib) == 1)
                    break;
            }
            if (kib != (huge ? 2048 : 0))
                throw std::runtime_error("page size not confirmed");
            std::cerr << "AnonHugePages " << kib << '\n';
        }
    }

    void branch(unsigned rounds) const { branch_range(0, rounds, 1); }
    void memory(unsigned rounds) const { memory_range(rounds, 0); }

    // Both halves resume the same loop at the next flag or node.
    void suffix(Workload kind, unsigned first, unsigned end) const
    {
        if (kind == Workload::branch)
            branch_range(first, end, m_sink);
        else
            memory_range(end - first, static_cast<unsigned>(m_sink));
    }

    /// For branch windows rewrites the first 512 flags to either the original random pattern or an
    /// alternating one, and for memory treatment evicts the recorded cold cache lines.
    void prepare_regression(Workload kind, bool treatment)
    {
        if (kind == Workload::branch)
        {
            for (unsigned j = 0; j < 512; ++j)
                m_flags[j] = treatment ? original_flags[j] : (j & 1U);
        }
        else if (treatment)
        {
            for (const auto* address : cold_lines)
                _mm_clflush(address);
            _mm_mfence();
        }
    }

private:
    // Keep one loop address across the intact window, prefix and suffix.
#if __has_attribute(noclone)
    __attribute__((noclone))
#endif
    __attribute__((noinline, aligned(4096))) void
    branch_range(unsigned first, unsigned end, std::uint64_t value) const
    {
        for (unsigned i = first; i < end; ++i)
        {
            // Distinct instructions on each path keep a real conditional branch.
            if (m_flags[i] != 0)
                asm volatile("addq $3, %0" : "+r"(value) : : "cc");
            else
                asm volatile("xorq $7, %0" : "+r"(value) : : "cc");
        }
        m_sink = value;
    }

#if __has_attribute(noclone)
    __attribute__((noclone))
#endif
    __attribute__((noinline, aligned(4096))) void
    memory_range(unsigned rounds, unsigned cursor) const
    {
        for (unsigned i = 0; i < rounds; ++i)
            cursor = m_nodes[cursor].next;
        m_sink = cursor;
    }

    std::array<const void*, 64> cold_lines{};
    std::vector<unsigned char> original_flags;
    /// Align each next-index entry to 64 bytes to space out successive memory locations in the pointer
    /// chase. Actual misses depend on cache state.
    struct alignas(64) Node
    {
        unsigned next = 0;
    };
    static_assert(sizeof(Node) == 64);
    std::vector<unsigned char> m_flags;
    /// Custom deleter that releases the oversized anonymous mapping backing the aligned pointer chase arena
    /// when the owning unique_ptr destructs.
    struct Unmap
    {
        /// Returns the 4 MiB oversized mapping requested at construction back to the kernel through munmap
        /// so no storage leaks when WorkloadState is destroyed.
        void operator()(char* address) const { munmap(address, 4 * 1024 * 1024); }
    };
    std::unique_ptr<char, Unmap> m_storage;
    Node* m_nodes = nullptr;
    mutable volatile std::uint64_t m_sink = 0;
};

/// Repeat the selected workload window_calls times so the driver controls work per window without changing
/// the capture path.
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

using cyclemeter_benchmark::ThreadSwitchRing;
// Same fixed sequence for A and B. No workload data, counter read or reference pass.
__attribute__((noinline)) void fixed_prelude()
{
    asm volatile(
        "mfence\n\t"
        "movl $256, %%ecx\n\t"
        "1: decl %%ecx\n\t"
        "jnz 1b\n\t"
        "lfence"
        :
        :
        : "ecx", "cc", "memory");
}

// Repeat a fixed mix of taken and untaken branches before the counter reads.
// No input or A/B label enters the sequence.
__attribute__((noinline)) void prepare_history()
{
    unsigned repeats = 16;
    unsigned pattern = 0x9e3779b9U;
    asm volatile(
        "1:\n\t"
        ".rept 64\n\t"
        "roll $1, %[pattern]\n\t"
        "jc 2f\n\t"
        "nop\n\t"
        "2:\n\t"
        ".endr\n\t"
        "dec %[repeats]\n\t"
        "jnz 1b"
        : [pattern] "+&r"(pattern), [repeats] "+r"(repeats)
        :
        : "cc", "memory");
}

using Events = std::array<std::array<std::uint32_t, 4>, 16>;
/// Leave the row untouched on invalid time, missing CPU observations, migration, a schedule change, read
/// failure, a coverage gap or cycles at or below overhead. A missing event or count above UINT32_MAX
/// throws. Only cycles have the calibrated cost subtracted.
void validate(const cyclemeter::detail::Sample& sample, std::uint64_t overhead, Events::value_type& output)
{
    if (!sample.valid_latency || !sample.cpu_observed || sample.cpu_migrated || sample.schedule_changed ||
        sample.counter_read_failed || sample.counter_coverage_gap || sample.counters[0] <= overhead)
        return;
    for (unsigned k = 0; k < 4U; ++k)
    {
        if (!sample.counts(k) || sample.counters[k] > UINT32_MAX)
            throw std::runtime_error("Missing PMU event or overflow");
        output[k] = static_cast<std::uint32_t>(sample.counters[k] - (k == 0 ? overhead : 0));
    }
}

/// Keep the switch ring with snapshot and prelude counts so the driver can check the number of boundaries
/// and reject spans with observed switches.
struct Checks
{
    unsigned calls = 0;
    unsigned preludes = 0;
    ThreadSwitchRing ring;

    /// Takes one scheduling snapshot for the guard by reading the current ring position and incrementing
    /// the call counter that the final expected count later verifies.
    Scheduling snapshot()
    {
        ++calls;
        return {ring.position(), 0};
    }
};
/// Measures one group of 16 windows in spans, wrapping each span with a SwitchGuard, and masks out any span
/// rejected because a context switch occurred inside.
template <bool Buffered, void (WorkloadState::*Direct)(unsigned) const = nullptr, bool Staged = false>
std::uint8_t capture_group(Workload kind, WorkloadState& workload, const Order& order,
                           const std::array<unsigned, 2>& rounds, unsigned span, bool regression, Events& row,
                           Checks& checks, bool fixed, bool probe, bool paired, bool history, Events* suffix)
{
    auto* thread = cyclemeter::detail::ThreadContext::current();
    if (!thread || thread->counters().access() != cyclemeter::CounterAccess::user_space)
        throw std::runtime_error("Requires RDPMC");
    auto& group = thread->counters();
    const auto calibration = thread->instrument_profile().cost;
    // The buffered variant keeps one group in worker-local scratch. Never carry
    // measurements across a group or skip validation on a switched span.
    alignas(64) std::array<cyclemeter::detail::Sample, kWindows> pending;
    alignas(64) std::array<cyclemeter::detail::Sample, Staged ? kWindows : 0> tails;
    std::uint8_t rejected = 0;
    for (unsigned first = 0; first < 16; first += span)
    {
        SwitchGuard guard(checks.snapshot());
        for (unsigned index = first; index < first + span; ++index)
        {
            // The paired preparation uses four AB and four BA pairs. Prepare the first slot only,
            // independent of its label. The switch guard also covers this work.
            if (fixed || (index == 6 && probe) || (paired && index % 2 == 0))
            {
                ++checks.preludes;
                fixed_prelude();
            }
            if (regression)
                workload.prepare_regression(kind, order[index]);
            if (history)
            {
                ++checks.preludes;
                prepare_history();
            }
            const unsigned count = rounds[order[index]];
            cyclemeter::Measurement start{};
            cyclemeter::detail::capture_before_block(group, start);
            // Resolve the one-call workload before the group, outside both counter boundaries.
            if constexpr (Staged)
            {
                constexpr unsigned prefix = 10000 - 64;
                work_window(kind, workload, prefix);
                cyclemeter::Measurement boundary{};
                cyclemeter::detail::capture_before_block(group, boundary);
                workload.suffix(kind, prefix, count);
                tails[index] = cyclemeter::detail::capture_after_block(
                    boundary, cyclemeter::detail::timestamp_after_block(), group);
            }
            else if constexpr (Direct != nullptr)
                (workload.*Direct)(count);
            else
                work_window(kind, workload, count);
            const auto sample = cyclemeter::detail::capture_after_block(
                start, cyclemeter::detail::timestamp_after_block(), group);
            if constexpr (Buffered)
                pending[index] = sample;
            else
                validate(sample, calibration.counters[0], row[index]);
        }
        if (!guard.close(checks.snapshot()))
        {
            if constexpr (!Buffered)
                std::fill_n(row.begin() + first, span, Events::value_type{});
            rejected |= ((1U << (span / 4)) - 1U) << (first / 4);
        }
    }
    if constexpr (Buffered)
    {
        for (unsigned i = 0; i < kWindows; ++i)
        {
            validate(pending[i], calibration.counters[0], row[i]);
            if (rejected & (1U << (i / 4)))
                row[i] = {};
            if constexpr (Staged)
            {
                // Keep the raw nested count. Subtracting a calibration here could censor short tails.
                auto& tail = (*suffix)[i];
                validate(tails[i], 0, tail);
                if (!row[i][0] || !tail[0])
                    row[i] = tail = {};
            }
        }
    }
    return rejected;
}

}  // namespace

/// Parse mode, workload, rounds, seed and treatment, then capture 48 groups. Write binary labels, flags and
/// events followed by switch diagnostics and the process estimate if available.
int main(int argc, char** argv)
try
{
    if (argc != 6)
        return 2;
    std::string_view mode(argv[1]);
    const bool retry_switches =
        mode == "retry-stage" || mode == "retry-crossover" || mode == "retry-alternate";
    if (retry_switches)
        mode.remove_prefix(6);
    const bool paired = mode == "paired";
    const bool direct = mode == "direct";
    const bool history = mode == "history";
    const bool staged = mode == "stage";
    const bool alternate = mode == "alternate";
    const bool crossover = mode == "crossover" || history || staged || alternate;
    const bool phase = mode == "phase";
    const bool buffered = mode == "buffered" || paired || direct || crossover || phase;
    const bool late = mode == "late" || buffered;
    if (mode != "control" && mode != "fixed" && mode != "probe" && !late)
        return 2;
    const auto kind = workload_type(argv[2]);
    if (retry_switches && kind != Workload::memory)
        return 2;
    if ((direct || staged) && kind == Workload::arithmetic)
        return 2;
    WorkloadState workload(kind, false, true);
    const bool positive = std::string_view(argv[5]) == "positive";
    const bool periodic = std::string_view(argv[5]) == "periodic";
    const bool reverse = staged && std::string_view(argv[5]) == "reverse";
    if (!positive && !periodic && !reverse && std::string_view(argv[5]) != "regular")
        return 2;
    std::array<unsigned, 2> rounds{10000, number(argv[3])};
    if (staged && (rounds[1] < 10000 || (reverse && rounds[1] != 10001)))
        return 2;
    if (rounds[1] > 16384 || (periodic && rounds[1] != 10000))
        return 2;
    const unsigned seed = number(argv[4]);
    // Sweep the entire chain once for memory. Run 48 warm-up calls, then restore one call per window.
    const auto warm_up = [&]
    {
        if (kind == Workload::memory)
            workload.memory(32768);
        window_calls = 48;
        work_window(kind, workload, rounds[0]);
        window_calls = 1;
    };
    if (!late)
        warm_up();
    cyclemeter::Options settings;
    settings.events = std::vector<cyclemeter::HardwareEvent>{
        cyclemeter::HardwareEvent::cycles, cyclemeter::HardwareEvent::instructions,
        cyclemeter::HardwareEvent::branch_misses, cyclemeter::HardwareEvent::cache_misses};
    settings.exact_samples_per_region = 1;
    cyclemeter::configure(settings);
    std::array<Order, 48> orders{};
    std::array<Counts, 48> results{};
    const unsigned span = kind == Workload::branch ? 16 : 4;
    std::array<std::uint8_t, 48> probes{}, rejected{};
    std::mt19937 random(seed ^ 0x51a5b171U);
    for (unsigned i = 0; i < 48; i += 2)
        probes[i + (random() & 1U)] = mode == "probe";
    for (unsigned i = 0; i < orders.size(); ++i)
    {
        // Balance both orientations for each position modulo eight. The six
        // sweeps also nearly balance early and late placement (sum 8 vs 7).
        unsigned anchor = i;
        bool invert = false;
        if (phase)
        {
            anchor = i % 8;
            const unsigned sweep = i / 8;
            invert = sweep == 1 || sweep == 2 || sweep == 4;
        }
        else if (crossover)
        {
            anchor = i - i % 24;
            invert = i % 24 >= 12;
        }
        const bool start = order_for(seed + anchor * 2654435761U).front() != invert;
        // Strict alternation keeps the middle transition. The 12-group reversal
        // above still balances which label occupies each position.
        for (unsigned j = 0; j < kWindows; ++j)
            orders[i][j] = start ^ (j & 1U) ^ (!alternate && j >= 8);
    }
    std::array<Events, 48> events{};
    Checks checks;
    if (late)
    {
        // Keep the same warm-up work, after allocating the ring, building the
        // schedule and opening/calibrating this thread's hardware counters.
        if (!cyclemeter::detail::ThreadContext::current())
            throw std::runtime_error("missing thread context");
        warm_up();
    }
    auto capture = buffered ? capture_group<true> : capture_group<false>;
    std::unique_ptr<std::array<Events, 48>> tails;
    if (staged)
    {
        if (reverse)
            std::swap(rounds[0], rounds[1]);
        tails = std::make_unique<std::array<Events, 48>>();
        capture = capture_group<true, nullptr, true>;
    }
    if (direct)
        capture = kind == Workload::branch ? capture_group<true, &WorkloadState::branch>
                                           : capture_group<true, &WorkloadState::memory>;
    // Same added work as one extra step in every B window, concentrated in six groups.
    constexpr std::array<unsigned, 2> burst{10000, 10008};
    std::array<std::uint8_t, 48> initial_masks{};
    unsigned retries = 0;
    for (unsigned g = 0; g < 48; ++g)
    {
        const auto& steps = periodic && g % 8 == 0 ? burst : rounds;
        const auto measure = [&]
        {
            return capture(kind, workload, orders[g], steps, span, positive, events[g], checks,
                           mode == "fixed", probes[g], paired, history, staged ? &(*tails)[g] : nullptr);
        };
        initial_masks[g] = rejected[g] = measure();
        // Two switched quartets already disqualify this group. Repeat it once
        // without changing its labels, periodic offset or counter requirements.
        if (retry_switches && __builtin_popcount(initial_masks[g]) >= 2)
        {
            ++retries;
            // validate() leaves an invalid slot untouched. Never inherit a first attempt.
            events[g] = {};
            if (staged)
                (*tails)[g] = {};
            rejected[g] = measure();
        }
        for (unsigned i = 0; i < 16; ++i)
            results[g][i] = events[g][i][0];
    }
    const auto switch_count = checks.ring.finish();
    const unsigned expected = 2 * (48 + retries) * 16 / span;
    unsigned expected_preludes = 0;
    if (history || mode == "fixed")
        expected_preludes = 768;
    else if (paired)
        expected_preludes = 384;
    else if (mode == "probe")
        expected_preludes = 24;
    if (checks.calls != expected || checks.preludes != expected_preludes)
        return 5;
    const double scale = kind == Workload::memory ? .003 : .015;
    const auto result = process_change(orders, results, scale, true);
    for (unsigned g = 0; g < 48; ++g)
    {
        std::uint16_t labels = 0;
        for (unsigned slot = 0; slot < 16; ++slot)
            labels |= unsigned(orders[g][slot]) << slot;
        if (std::fwrite(&labels, sizeof(labels), 1, stdout) != 1)
            return 3;
        if (std::putchar(probes[g]) == EOF || std::putchar(rejected[g]) == EOF)
            return 3;
        static_assert(sizeof(Events) == 256);
        if (std::fwrite(&events[g], sizeof(Events), 1, stdout) != 1)
            return 3;
    }
    if (staged && std::fwrite(tails->data(), sizeof(Events), tails->size(), stdout) != tails->size())
        return 3;
    if (retry_switches &&
        std::fwrite(initial_masks.data(), 1, initial_masks.size(), stdout) != initial_masks.size())
        return 3;
    std::printf("%u ring %u %llu ", checks.calls, checks.preludes,
                static_cast<unsigned long long>(switch_count));
    if (result)
        std::printf("%.17g\n", *result);
    else
        std::puts("unavailable");
    return std::fflush(stdout) != 0 ? 3 : 0;
}
catch (const std::exception& error)
{
    std::fprintf(stderr, "%s\n", error.what());
    return 2;
}
