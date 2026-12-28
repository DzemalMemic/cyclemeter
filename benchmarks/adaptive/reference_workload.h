#pragma once

#include <cstdint>

namespace cyclemeter_reference
{
inline volatile std::uint64_t result;

// Run a fixed-seed xorshift loop and write the result to a volatile sink so each window has observable
// arithmetic work. Request page alignment and prevent inlining to reduce placement variation.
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
