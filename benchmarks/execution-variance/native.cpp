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

unsigned number(std::string_view text)
{
    unsigned result = 0;
    const auto parsed = std::from_chars(text.data(), text.data() + text.size(), result);
    if (parsed.ec != std::errc{} || parsed.ptr != text.data() + text.size())
        throw std::invalid_argument("expected an unsigned integer");
    return result;
}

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

enum class Workload
{
    arithmetic,
    branch,
    memory
};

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

class WorkloadState
{
public:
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

    __attribute__((noinline, aligned(4096))) void memory(unsigned rounds) const
    {
        unsigned cursor = 0;
        for (unsigned i = 0; i < rounds; ++i)
            cursor = m_nodes[cursor].next;
        m_sink = cursor;
    }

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
    std::array<const void*, 64> cold_lines{};
    std::vector<unsigned char> original_flags;
    struct alignas(64) Node
    {
        unsigned next = 0;
    };
    static_assert(sizeof(Node) == 64);
    std::vector<unsigned char> m_flags;
    struct Unmap
    {
        void operator()(char* address) const { munmap(address, 4 * 1024 * 1024); }
    };
    std::unique_ptr<char, Unmap> m_storage;
    Node* m_nodes = nullptr;
    mutable volatile std::uint64_t m_sink = 0;
};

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

using Events = std::array<std::array<std::uint32_t, 4>, 16>;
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

struct Checks
{
    unsigned calls = 0;
    unsigned preludes = 0;
    ThreadSwitchRing ring;

    Scheduling snapshot()
    {
        ++calls;
        return {ring.position(), 0};
    }
};
std::uint8_t capture_group(Workload kind, WorkloadState& workload, const Order& order,
                           const std::array<unsigned, 2>& rounds, unsigned span, bool regression, Events& row,
                           Checks& checks, bool fixed, bool probe)
{
    auto* thread = cyclemeter::detail::ThreadContext::current();
    if (!thread || thread->counters().access() != cyclemeter::CounterAccess::user_space)
        throw std::runtime_error("Requires RDPMC");
    auto& group = thread->counters();
    const auto calibration = thread->instrument_profile().cost;
    std::uint8_t rejected = 0;
    for (unsigned first = 0; first < 16; first += span)
    {
        SwitchGuard guard(checks.snapshot());
        for (unsigned index = first; index < first + span; ++index)
        {
            if (fixed || (index == 6 && probe))
            {
                ++checks.preludes;
                fixed_prelude();
            }
            if (regression)
                workload.prepare_regression(kind, order[index]);
            const unsigned count = rounds[order[index]];
            cyclemeter::Measurement start{};
            cyclemeter::detail::capture_before_block(group, start);
            work_window(kind, workload, count);
            const auto sample = cyclemeter::detail::capture_after_block(
                start, cyclemeter::detail::timestamp_after_block(), group);
            validate(sample, calibration.counters[0], row[index]);
        }
        if (!guard.close(checks.snapshot()))
        {
            std::fill_n(row.begin() + first, span, Events::value_type{});
            rejected |= ((1U << (span / 4)) - 1U) << (first / 4);
        }
    }
    return rejected;
}

}  // namespace

int main(int argc, char** argv)
try
{
    if (argc != 6)
        return 2;
    const std::string_view mode(argv[1]);
    if (mode != "control" && mode != "fixed" && mode != "probe")
        return 2;
    const auto kind = workload_type(argv[2]);
    WorkloadState workload(kind, false, true);
    const bool positive = std::string_view(argv[5]) == "positive";
    if (!positive && std::string_view(argv[5]) != "regular")
        return 2;
    const std::array<unsigned, 2> rounds{10000, number(argv[3])};
    if (rounds[1] > 16384)
        return 2;
    const unsigned seed = number(argv[4]);
    if (kind == Workload::memory)
        workload.memory(32768);
    window_calls = 48;
    work_window(kind, workload, rounds[0]);
    window_calls = 1;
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
        const bool start = order_for(seed + i * 2654435761U).front();
        for (unsigned j = 0; j < kWindows; ++j)
            orders[i][j] = start ^ (j & 1U) ^ (j >= 8);
    }
    std::array<Events, 48> events{};
    Checks checks;
    for (unsigned g = 0; g < 48; ++g)
    {
        rejected[g] = capture_group(kind, workload, orders[g], rounds, span, positive, events[g], checks,
                                    mode == "fixed", probes[g]);
        for (unsigned i = 0; i < 16; ++i)
            results[g][i] = events[g][i][0];
    }
    const auto switch_count = checks.ring.finish();
    const unsigned expected = 2 * 48 * 16 / span;
    if (checks.calls != expected || checks.preludes != (mode == "fixed" ? 768U : mode == "probe" ? 24U : 0U))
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
