#include "support.h"

#include <gtest/gtest.h>

#include <unistd.h>

#include <cstdint>

namespace cyclemeter::test
{
namespace
{
/// Makes the compiler treat `value` as used, so the work that produced it is not optimised away.
void keep(std::uint64_t value) noexcept { __asm__ volatile("" : : "r,m"(value) : "memory"); }
}  // namespace

__attribute__((noinline)) void spin(int rounds) noexcept
{
    std::uint64_t state = 88172645463325252ULL;
    std::uint64_t sum = 0;
    for (int round = 0; round < rounds; ++round)
    {
        state ^= state << 13;
        state ^= state >> 7;
        state ^= state << 17;
        sum += state;
    }
    keep(sum);
}

void make_system_calls(int calls) noexcept
{
    for (int call = 0; call < calls; ++call)
        keep(static_cast<std::uint64_t>(::getppid()));
}

void measure_spin(std::string_view region_name, int rounds, int samples)
{
    Region& block = region(region_name);
    for (int sample = 0; sample < samples; ++sample)
    {
        const Measurement begin = begin_measurement();
        spin(rounds);
        end_measurement(block, begin);
    }
}

RegionReport measured(std::string_view region_name)
{
    for (const RegionReport& candidate : collect_report().regions)
    {
        if (candidate.name == region_name)
            return candidate;
    }
    ADD_FAILURE() << "no region named " << region_name;
    return {};
}

std::uint64_t executions_of(const RegionReport& region)
{
    const bool discarded = collect_report().environment.interrupted_samples_discarded;
    return region.latency_ns.samples + (discarded ? region.interrupted_samples : 0);
}

bool has_hardware_counters()
{
    measure_spin("support.counter_probe", 1, 1);
    return collect_report().environment.counter_access != CounterAccess::unavailable;
}
}  // namespace cyclemeter::test
