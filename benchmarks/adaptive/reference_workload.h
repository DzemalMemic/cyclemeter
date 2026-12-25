#pragma once

#include <cstdint>

namespace cyclemeter_reference
{
inline volatile std::uint64_t result;

// Keep the inner loop at a stable page offset when the surrounding driver changes.
__attribute__((noinline, aligned(4096))) inline void workload(unsigned rounds)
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

}  // namespace cyclemeter_reference
