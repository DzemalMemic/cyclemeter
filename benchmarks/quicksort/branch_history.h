#pragma once

#include <algorithm>
#include <array>
#include <random>

namespace cyclemeter_quicksort
{
using BranchHistory = std::array<unsigned char, 8192>;
constexpr unsigned kShuffled = 1;
constexpr unsigned kAlternating = 2;
constexpr unsigned kCompactLength = 3072;
constexpr unsigned kCompactPasses = 6;

/// Pairs a flag asking for the compact 3 KiB active range with a repetition count so condition_branches can
/// replay the same shuffled outcomes multiple times.
struct BranchPasses
{
    bool compact;
    unsigned repetitions;
};

constexpr std::array<BranchPasses, 2> kHybridPlan = {{
    {false, 1},
    {true, 4},
}};
static_assert(kCompactLength > 0 && kCompactLength % 2 == 0 && kCompactLength < BranchHistory{}.size());

// Both masks read the same bytes and select exactly half the outcomes.
inline BranchHistory branch_history(bool compact = false)
{
    BranchHistory history{};
    for (unsigned i = 0; i < history.size(); ++i)
        history[i] = i & 1U;
    std::mt19937 rng(72819);
    // Shuffle only the active range so a shorter history remains exactly balanced.
    const auto length = compact ? kCompactLength : history.size();
    std::shuffle(history.begin(), history.begin() + length, rng);
    for (unsigned i = 0; i < history.size(); ++i)
        history[i] |= (i & 1U) << 1;
    return history;
}

// Each pass sees a different balanced shuffle without enlarging the active 3 KiB range.
inline BranchHistory packed_history()
{
    static_assert(kCompactPasses <= 8);
    BranchHistory history{};
    std::array<unsigned char, kCompactLength> bits{};
    std::mt19937 rng(72819);
    for (unsigned pass = 0; pass < kCompactPasses; ++pass)
    {
        for (unsigned i = 0; i < bits.size(); ++i)
            bits[i] = i & 1U;
        std::shuffle(bits.begin(), bits.end(), rng);
        for (unsigned i = 0; i < bits.size(); ++i)
            history[i] |= static_cast<unsigned char>(bits[i] << pass);
    }
    return history;
}

// Keep both patterns at one branch site. Verify the generated branch for the study build.
#if defined(__GNUC__) && !defined(__clang__) && __GNUC__ >= 9
__attribute__((noipa))
#elif defined(__GNUC__)
__attribute__((noinline))
#endif
/// Walks the chosen range pattern.repetitions times and branches on the selected bit of each byte into two
/// volatile counters to prime the branch predictor. GCC 9 and later use noipa. The fallback for other
/// GNU-compatible compilers requests noinline only and does not rule out cloning.
inline void
condition_branches(const BranchHistory& history, unsigned mask, BranchPasses pattern)
{
    volatile unsigned left = 0, right = 0;
    const auto length = pattern.compact ? kCompactLength : history.size();
    for (unsigned pass = 0; pass < pattern.repetitions; ++pass)
        for (unsigned i = 0; i < length; ++i)
        {
            if (history[i] & mask)
                ++left;
            else
                ++right;
        }
}
}  // namespace cyclemeter_quicksort
