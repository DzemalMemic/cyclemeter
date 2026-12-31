// Linux x86-64 RDPMC study. Keep execution and setup separate from the application.
#include <cyclemeter/leaf.h>
#include <cyclemeter/report.h>
#include <immintrin.h>

#include <algorithm>
#include <atomic>
#include <charconv>
#include <chrono>
#include <iostream>
#include <map>
#include <numeric>
#include <random>
#include <stdexcept>
#include <string>
#include <unordered_map>

namespace
{
using namespace cyclemeter;
using Clock = std::chrono::steady_clock;
using namespace std::chrono_literals;
volatile std::uint64_t sink;
using Index = std::uint32_t;

// Keep each input allocation alive for the entire process. Offset the base in
// four-byte increments across sessions, with the same layout for A and B.
struct Fixture
{
    std::vector<Index> storage;
    Index* data;
    std::unordered_map<Index, Index> prices;
    std::map<Index, Index> book;
    std::array<Index, 256> slots{};
    alignas(64) std::atomic<Index> head{0};
    alignas(64) std::atomic<Index> tail{0};

    Fixture(Index seed, Index entries)
        : storage(entries + 1024)
        , data(storage.data() + seed % 1024)
    {
        std::mt19937 rng(seed);
        std::vector<Index> links(entries);
        std::iota(links.begin(), links.end(), 0U);
        std::shuffle(links.begin(), links.end(), rng);
        for (Index i = 0; i < entries; ++i)
            data[links[i]] = links[(i + 1) % entries];
        for (Index i = 0; i < 1024; ++i)
        {
            prices.emplace(i, data[i]);
            book.emplace(i, data[i]);
        }
    }

    // Exercise a bounded single-producer/single-consumer queue with an immediate local dequeue.
    Index round_trip(Index value)
    {
        const auto write = tail.load(std::memory_order_relaxed);
        const auto read = head.load(std::memory_order_acquire);
        if (write - read >= slots.size())
            throw std::runtime_error("queue full");
        slots[write % slots.size()] = value;
        tail.store(write + 1, std::memory_order_release);
        if (read == tail.load(std::memory_order_acquire))
            throw std::runtime_error("queue empty");
        auto result = slots[read % slots.size()];
        head.store(read + 1, std::memory_order_release);
        return result;
    }
};
static_assert(std::atomic<Index>::is_always_lock_free);

enum class Work
{
    branch,
    predictable,
    memory,
    scalar,
    simd,
    json,
    fix,
    hash,
    book,
    queue,
    allocation
};
const std::map<std::string, Work> cases{
    {"contended", Work::branch}, {"branch", Work::branch}, {"predictable", Work::predictable},
    {"l1", Work::memory},        {"l2", Work::memory},     {"l3", Work::memory},
    {"ram", Work::memory},       {"scalar", Work::scalar}, {"simd", Work::simd},
    {"json", Work::json},        {"fix", Work::fix},       {"hash", Work::hash},
    {"book", Work::book},        {"queue", Work::queue},   {"allocation", Work::allocation}};

/// Parse one integer tag from a known message shape. No complete protocol decoder is implied.
Index parse(std::string_view field, char separator, char end)
{
    const auto start = field.find(separator);
    const auto stop = field.find(end, start + 1);
    Index value = 0;
    if (start == field.npos || stop == field.npos)
        throw std::runtime_error("invalid fixture");
    const auto parsed = std::from_chars(field.data() + start + 1, field.data() + stop, value);
    if (parsed.ec != std::errc{} || parsed.ptr != field.data() + stop)
        throw std::runtime_error("invalid number");
    return value;
}

__attribute__((noinline)) void execute(Work work, Fixture& f, Index count)
{
    Index result = 1;
    auto* data = f.data;
    switch (work)
    {
        case Work::branch:
        case Work::predictable:
            for (Index i = 0; i < count; ++i)
            {
                // A compiler barrier on one side prevents if-conversion.
                if (data[i] & 1U)
                {
                    asm volatile("" : "+r"(result));
                    result = result * 33 + 7;
                }
                else
                    result = result * 17 + 3;
            }
            break;
        case Work::memory:
            for (Index i = 0; i < count; ++i)
                result = data[result];
            break;
        case Work::scalar:
            for (Index i = 0; i < count; ++i)
            {
                result += data[i];
                asm volatile("" : "+r"(result));
            }
            break;
        case Work::simd:
        {
            auto sum = _mm_setzero_si128();
            Index i = 0;
            for (; i + 4 <= count; i += 4)
                sum = _mm_add_epi32(sum, _mm_loadu_si128(reinterpret_cast<const __m128i*>(data + i)));
            sum = _mm_add_epi32(sum, _mm_srli_si128(sum, 8));
            sum = _mm_add_epi32(sum, _mm_srli_si128(sum, 4));
            result += static_cast<Index>(_mm_cvtsi128_si32(sum));
            for (; i < count; ++i)
                result += data[i];
            break;
        }
        case Work::json:
        case Work::fix:
            for (Index i = 0; i < count; ++i)
            {
                asm volatile("" ::: "memory");
                const bool high = (data[i] & 1U) != 0;
                result += work == Work::json ? parse(high ? "{\"qty\":175}" : "{\"qty\":42}", ':', '}')
                                             : parse(high ? "38=175\001" : "38=42\001", '=', '\001');
            }
            break;
        case Work::hash:
            for (Index i = 0; i < count; ++i)
                result += f.prices.at(data[i] & 1023);
            break;
        case Work::book:
            for (Index i = 0; i < count; ++i)
            {
                auto& qty = f.book.at(data[i] & 1023);
                const auto saved = qty;
                qty ^= i;
                asm volatile("" ::: "memory");
                result += qty;
                qty = saved;
            }
            break;
        case Work::queue:
            for (Index i = 0; i < count; ++i)
                result += f.round_trip(data[i]);
            break;
        case Work::allocation:
            for (Index i = 0; i < count; ++i)
            {
                auto* bytes = new Index[16];
                bytes[0] = data[i];
                asm volatile("" : : "r"(bytes) : "memory");
                result += bytes[0];
                delete[] bytes;
            }
            break;
    }
    sink = result;
}

void workload(const std::string& name, Index seed, Index extra, double seconds)
{
    const auto kind = cases.at(name);
    Index size = 16384;
    if (name == "l1")
        size = 4096;
    if (name == "l2")
        size = 32768;
    if (name == "l3")
        size = 524288;
    if (name == "ram")
        size = 16777216;
    Fixture fixture(seed, size);
    if (kind == Work::predictable)
        for (Index i = 0; i < size; ++i)
            fixture.data[i] &= ~1U;
    auto collect = [&](Index n)
    {
        fixture.head.store(0);
        fixture.tail.store(0);
        return measure_leaf(LeafMode::full, [&] { execute(kind, fixture, n); });
    };
    for (int i = 0; i < 12; ++i)
        collect(10000);
    if (collect_report().environment.counter_access != CounterAccess::user_space)
        throw std::runtime_error("RDPMC unavailable");
    std::mt19937 order(seed ^ 0x91a7U);
    const auto begin = Clock::now();
    unsigned attempts = 0, rejected = 0;
    // One line per temporal block. Never count individual loop iterations as independent trials.
    for (int block = 1; block <= 36; ++block)
    {
        auto until = begin + std::chrono::duration<double>(seconds * block / 36);
        std::uint64_t cycles[2]{}, instructions[2]{}, ns[2]{};
        unsigned accepted = 0;
        while (Clock::now() < until)
        {
            const auto first = order() & 1U;
            LeafSample q[4];
            bool valid = true;
            for (unsigned i = 0; i < 4; ++i)
            {
                const auto side = first ^ (i == 1 || i == 2);
                q[i] = collect(10000U + (side ? extra : 0U));
                if (!q[i].cycles || !*q[i].cycles || !q[i].instructions || !*q[i].instructions ||
                    !q[i].latency_ns || !*q[i].latency_ns)
                    valid = false;
            }
            ++attempts;
            if (!valid)
            {
                ++rejected;
                continue;
            }
            for (unsigned i = 0; i < 4; ++i)
            {
                const auto side = first ^ (i == 1 || i == 2);
                cycles[side] += *q[i].cycles;
                instructions[side] += *q[i].instructions;
                ns[side] += *q[i].latency_ns;
            }
            ++accepted;
        }
        std::cout << block << ' ' << accepted;
        for (auto values : {cycles, instructions, ns})
            std::cout << ' ' << values[0] << ' ' << values[1];
        std::cout << '\n';
    }
    std::cout << "done " << attempts << ' ' << rejected << ' '
              << std::chrono::duration<double>(Clock::now() - begin).count() << '\n';
}

void overhead(const std::string& name, LeafMode mode, double seconds)
{
    auto& scope = region("empty");
    prepare_region(scope);
    const bool publish = name == "region" || name == "sampled";
    if (mode != LeafMode::latency && collect_report().environment.counter_access != CounterAccess::user_space)
        throw std::runtime_error("RDPMC unavailable");
    unsigned long long valid = 0;
    auto call = [&]
    {
        if (publish)
        {
            const auto start = begin_measurement();
            asm volatile("" ::: "memory");
            end_measurement(scope, start);
        }
        else
        {
            auto sample = measure_leaf(mode, [] { asm volatile("" ::: "memory"); });
            valid += (mode == LeafMode::latency
                          ? sample.latency_ns.has_value()
                          : sample.cycles && (mode == LeafMode::cycles || sample.instructions));
        }
    };
    for (int i = 0; i < 2048; ++i)
        call();
    reset();
    valid = 0;
    constexpr unsigned batch = 512;
    auto start = Clock::now();
    unsigned long long batches = 0;
    std::vector<double> costs;
    costs.reserve(5000000);
    std::vector<std::uint64_t> individual;
    individual.reserve(200000);
    do
    {
        auto before = Clock::now();
        for (unsigned i = 0; i < batch; ++i)
            call();
        auto after = Clock::now();
        costs.push_back(std::chrono::duration<double, std::nano>(after - before).count() / batch);
        if (++batches % 16 == 0)
        {
            const auto first = Clock::now();
            call();
            const auto last = Clock::now();
            individual.push_back(static_cast<std::uint64_t>(
                std::chrono::duration_cast<std::chrono::nanoseconds>(last - first).count()));
        }
    } while (std::chrono::duration<double>(Clock::now() - start).count() < seconds);
    const auto elapsed = std::chrono::duration<double>(Clock::now() - start).count();
    if (publish)
    {
        auto report = collect_report();
        for (const auto& r : report.regions)
            if (r.name == "empty")
                valid = std::min(r.cycles.samples, r.event(HardwareEvent::instructions).samples);
    }
    if (!valid)
        throw std::runtime_error("no valid samples");
    std::sort(costs.begin(), costs.end());
    if (individual.empty())
        throw std::runtime_error("no timing samples");
    std::sort(individual.begin(), individual.end());
    std::cout << "overhead " << batches * batch + batches / 16 << ' ' << valid << ' ' << elapsed << ' '
              << costs[(batches - 1) / 2] << ' ' << costs[batches - 1 - batches / 1000] << ' ' << costs.back()
              << ' ' << individual.size() << ' '
              << individual[individual.size() - 1 - individual.size() / 1000] << '\n';
}
}  // namespace
int main(int argc, char** argv)
{
    if (argc != 5)
        return 2;
    const std::string name = argv[1];
    if (name == "burn")
    {
        std::uint64_t value = 1;
        while (true)
        {
            value = value * 33 + 5;
            sink = value;
        }
    }
    const auto seed = static_cast<Index>(std::stoul(argv[2]));
    const auto extra = static_cast<Index>(std::stoul(argv[3]));
    const double seconds = std::stod(argv[4]);
    if ((extra != 0 && extra != 1) || !(seconds > 0 && seconds <= 18))
        return 2;
    auto mode = LeafMode::full;
    if (name == "cycles")
        mode = LeafMode::cycles;
    if (name == "dual")
        mode = LeafMode::cycles_instructions;
    if (name == "latency")
        mode = LeafMode::latency;
    auto options = leaf_options(mode);
    if (name == "sampled")
        options.measure_one_in = 100;
    configure(options);
    if (cases.count(name))
        workload(name, seed, extra, seconds);
    else if (name == "cycles" || name == "dual" || name == "latency" || name == "full" || name == "region" ||
             name == "sampled")
        overhead(name, mode, seconds);
    else
        return 2;
}
