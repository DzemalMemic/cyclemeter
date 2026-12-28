#ifdef NDEBUG
#undef NDEBUG
#endif

#include "branch_history.h"
#include "quicksort.h"

#include <algorithm>
#include <array>
#include <cassert>
#include <cstddef>
#include <cstdint>
#include <random>
#include <vector>

namespace
{
constexpr std::size_t kElementCount = 10000;

/// Returns a copy of the input sorted by std::sort, serving as the ground truth the quicksort
/// implementation is compared against.
std::vector<std::uint32_t> reference_sorted(std::vector<std::uint32_t> data)
{
    std::sort(data.begin(), data.end());
    return data;
}

/// Sorts the vector in place by passing a valid non-null pointer pair even when empty, protecting the
/// quicksort call from undefined behaviour on an empty container.
void sort_in_place(std::vector<std::uint32_t>& data)
{
    std::uint32_t dummy{};
    std::uint32_t* const first = data.empty() ? &dummy : data.data();
    std::uint32_t* const last = first + data.size();
    cyclemeter_quicksort::quicksort(first, last);
}

/// Sort a copy and compare it with the standard library result so all input patterns use the same
/// correctness check.
void expect_matches_std_sort(const std::vector<std::uint32_t>& input, const char* scenario)
{
    const std::vector<std::uint32_t> expected = reference_sorted(input);
    std::vector<std::uint32_t> actual = input;
    sort_in_place(actual);
    assert(actual.size() == expected.size() && scenario);
    assert(actual == expected && scenario);
}

/// Check that two full histories are reproducible, that the shuffled bit is balanced and that its pattern
/// differs from the alternating bit.
void balanced_branch_histories()
{
    using namespace cyclemeter_quicksort;
    const auto history = branch_history();
    assert(history == branch_history());
    unsigned shuffled_ones = 0, differences = 0;
    for (unsigned i = 0; i < history.size(); ++i)
    {
        const bool alternating = (history[i] & kAlternating) != 0;
        const bool shuffled = (history[i] & kShuffled) != 0;
        assert(alternating == (i % 2 != 0));
        shuffled_ones += shuffled;
        differences += shuffled != alternating;
    }
    assert(shuffled_ones == history.size() / 2);
    assert(differences > 0 && differences < history.size());
}

/// Generate compact history twice and check repeatability, balance and disagreement with the alternating
/// pattern over the active range.
void compact_history_is_balanced()
{
    using namespace cyclemeter_quicksort;
    const auto history = branch_history(true);
    assert(history == branch_history(true));
    unsigned ones = 0, differences = 0;
    for (unsigned i = 0; i < kCompactLength; ++i)
    {
        const bool shuffled = (history[i] & kShuffled) != 0;
        ones += shuffled;
        differences += shuffled != (i % 2 != 0);
    }
    assert(ones * 2 == kCompactLength);
    assert(differences > 0 && differences < kCompactLength);
}

/// Check reproducibility, equal numbers of zeros and ones, and distinct masks for the packed passes so each
/// pass exercises a different pattern.
void packed_passes_are_distinct_and_balanced()
{
    using namespace cyclemeter_quicksort;
    const auto history = packed_history();
    assert(history == packed_history());
    for (unsigned pass = 0; pass < kCompactPasses; ++pass)
    {
        unsigned ones = 0;
        std::array<unsigned, kCompactPasses> differences{};
        for (unsigned i = 0; i < kCompactLength; ++i)
        {
            const auto bit = (history[i] >> pass) & 1U;
            ones += bit;
            for (unsigned other = 0; other < pass; ++other)
                differences[other] += bit != ((history[i] >> other) & 1U);
        }
        assert(ones * 2 == kCompactLength);
        for (unsigned other = 0; other < pass; ++other)
            assert(differences[other] > 0);
    }
}

/// Check that the hybrid plan runs one full pass before four compact passes to preserve the intended
/// conditioning order.
void hybrid_plan_uses_both_histories_in_order()
{
    using namespace cyclemeter_quicksort;
    static_assert(kHybridPlan.size() == 2);
    assert(!kHybridPlan[0].compact && kHybridPlan[0].repetitions == 1);
    assert(kHybridPlan[1].compact && kHybridPlan[1].repetitions == 4);
}

/// Sort the seeded benchmark input and compare it with std::sort so the measured data distribution also
/// gets a correctness check.
void random_mt19937_scenario()
{
    std::mt19937 rng(20261226u);
    std::vector<std::uint32_t> input(kElementCount);
    for (auto& value : input)
    {
        value = static_cast<std::uint32_t>(rng());
    }
    expect_matches_std_sort(input, "mt19937(20261226) random 10000");
}

/// Compare duplicate-heavy and all-equal inputs with std::sort to exercise partitioning when many keys
/// coincide.
void duplicates_scenario()
{
    std::mt19937 rng(20261226u);
    std::vector<std::uint32_t> few_keys(kElementCount);
    for (auto& value : few_keys)
    {
        value = static_cast<std::uint32_t>(rng() % 7u);
    }
    expect_matches_std_sort(few_keys, "heavy duplicates (modulo 7)");

    const std::vector<std::uint32_t> all_identical(kElementCount, 42u);
    expect_matches_std_sort(all_identical, "all identical values");
}

/// Check that an ascending sequence stays sorted when the partition loop processes already ordered input.
void already_sorted_scenario()
{
    std::vector<std::uint32_t> input(kElementCount);
    for (std::size_t i = 0; i < kElementCount; ++i)
    {
        input[i] = static_cast<std::uint32_t>(i);
    }
    expect_matches_std_sort(input, "already sorted ascending");
}

/// Sort a descending sequence and compare with the reference to catch partition errors on reverse-ordered
/// input.
void descending_scenario()
{
    std::vector<std::uint32_t> input(kElementCount);
    for (std::size_t i = 0; i < kElementCount; ++i)
    {
        input[i] = static_cast<std::uint32_t>(kElementCount - i - 1);
    }
    expect_matches_std_sort(input, "strictly descending");
}

/// Exercise empty, singleton and two-element ranges, including ties, to verify that the base cases agree
/// with std::sort.
void boundary_scenario()
{
    std::vector<std::uint32_t> empty_input;
    expect_matches_std_sort(empty_input, "empty range");

    const std::vector<std::uint32_t> singleton{7u};
    expect_matches_std_sort(singleton, "single element");

    const std::vector<std::uint32_t> pair_sorted{1u, 2u};
    expect_matches_std_sort(pair_sorted, "two elements already sorted");

    const std::vector<std::uint32_t> pair_reversed{2u, 1u};
    expect_matches_std_sort(pair_reversed, "two elements reversed");

    const std::vector<std::uint32_t> equal_pair{5u, 5u};
    expect_matches_std_sort(equal_pair, "two equal elements");
}

/// Interleave many copies of the pivot with other values and compare with std::sort to check partition
/// progress across equal keys.
void mutation_guard_scenario()
{
    const std::vector<std::uint32_t> pivot_cluster{5u, 1u, 5u, 3u, 5u, 2u, 5u, 4u, 5u,
                                                   0u, 5u, 9u, 5u, 6u, 5u, 7u, 5u, 8u};
    expect_matches_std_sort(pivot_cluster, "mutation guard: pivot-equal distribution");
}
/// Restore descending input twice, sorting the destination in between, to verify that reverse block copying
/// preserves the source and resets all working values.
void reverse_copy_restores_all_blocks()
{
    std::array<std::uint32_t, kElementCount> input{}, working{};
    for (std::size_t i = 0; i < input.size(); ++i)
        input[i] = static_cast<std::uint32_t>(input.size() - i);
    const auto snapshot = input;
    cyclemeter_quicksort::copy_reverse_blocks(input, working);
    assert(working == snapshot);
    std::sort(working.begin(), working.end());
    cyclemeter_quicksort::copy_reverse_blocks(input, working);
    assert(working == snapshot);
    assert(input == snapshot);
}
}  // namespace

/// Test entry that invokes every scenario in sequence and returns zero, so any failed assert aborts the
/// process before success is reported.
int main()
{
    balanced_branch_histories();
    compact_history_is_balanced();
    packed_passes_are_distinct_and_balanced();
    hybrid_plan_uses_both_histories_in_order();
    random_mt19937_scenario();
    duplicates_scenario();
    already_sorted_scenario();
    descending_scenario();
    boundary_scenario();
    mutation_guard_scenario();
    reverse_copy_restores_all_blocks();
    return 0;
}
