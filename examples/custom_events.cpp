// Why the same instructions can cost very different numbers of cycles: this program reads the same values
// twice, once in memory order and once in a shuffled order, and counts cache and TLB misses for both.
#include <cyclemeter/cyclemeter.h>
#include <cyclemeter/report.h>

#include <algorithm>
#include <cstddef>
#include <cstdint>
#include <iostream>
#include <numeric>
#include <random>
#include <vector>

namespace
{
constexpr std::size_t kValueCount = std::size_t{1} << 23;  // 32 MiB of values, far more than the caches hold
constexpr std::size_t kValuesPerMeasurement = std::size_t{1} << 16;

/// Sum a fixed block of indexed reads in a separate function so both traversal orders exercise the same
/// loop.
__attribute__((noinline)) std::uint64_t sum_of(const std::vector<std::uint32_t>& values,
                                               const std::uint32_t* positions)
{
    std::uint64_t sum = 0;
    for (std::size_t visit = 0; visit < kValuesPerMeasurement; ++visit)
        sum += values[positions[visit]];
    return sum;
}
}  // namespace

/// Request cycle, instruction, cache and TLB events before sampling. Compare ordered and shuffled reads and
/// check that both visit the expected amount of data.
int main()
{
    cyclemeter::Options options;
    options.events = {cyclemeter::HardwareEvent::cycles, cyclemeter::HardwareEvent::instructions,
                      cyclemeter::HardwareEvent::cache_misses, cyclemeter::HardwareEvent::l1_data_misses,
                      cyclemeter::HardwareEvent::data_tlb_misses};
    cyclemeter::configure(options);

    const std::vector<std::uint32_t> values(kValueCount, 1);
    std::vector<std::uint32_t> in_memory_order(kValueCount);
    std::iota(in_memory_order.begin(), in_memory_order.end(), 0U);
    std::vector<std::uint32_t> shuffled = in_memory_order;
    std::shuffle(shuffled.begin(), shuffled.end(), std::mt19937(42));

    std::uint64_t checksum = 0;
    for (std::size_t first = 0; first < kValueCount; first += kValuesPerMeasurement)
    {
        {
            CYCLEMETER_SCOPE(read_in_memory_order);
            checksum += sum_of(values, &in_memory_order[first]);
        }
        {
            CYCLEMETER_SCOPE(read_in_shuffled_order);
            checksum += sum_of(values, &shuffled[first]);
        }
    }

    cyclemeter::write_text_report(std::cout, cyclemeter::collect_report());
    return checksum == 2 * kValueCount ? 0 : 1;
}
