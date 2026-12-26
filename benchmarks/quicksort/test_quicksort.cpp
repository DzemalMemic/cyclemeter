#ifdef NDEBUG
#undef NDEBUG
#endif

#include "quicksort.h"

#include <algorithm>
#include <cassert>
#include <cstddef>
#include <cstdint>
#include <random>
#include <vector>

namespace
{
constexpr std::size_t kElementCount = 10000;

std::vector<std::uint32_t> reference_sorted(std::vector<std::uint32_t> data)
{
    std::sort(data.begin(), data.end());
    return data;
}

void sort_in_place(std::vector<std::uint32_t>& data)
{
    std::uint32_t dummy{};
    std::uint32_t* const first = data.empty() ? &dummy : data.data();
    std::uint32_t* const last = first + data.size();
    cyclemeter_quicksort::quicksort(first, last);
}

void expect_matches_std_sort(const std::vector<std::uint32_t>& input, const char* scenario)
{
    const std::vector<std::uint32_t> expected = reference_sorted(input);
    std::vector<std::uint32_t> actual = input;
    sort_in_place(actual);
    assert(actual.size() == expected.size() && scenario);
    assert(actual == expected && scenario);
}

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

void already_sorted_scenario()
{
    std::vector<std::uint32_t> input(kElementCount);
    for (std::size_t i = 0; i < kElementCount; ++i)
    {
        input[i] = static_cast<std::uint32_t>(i);
    }
    expect_matches_std_sort(input, "already sorted ascending");
}

void descending_scenario()
{
    std::vector<std::uint32_t> input(kElementCount);
    for (std::size_t i = 0; i < kElementCount; ++i)
    {
        input[i] = static_cast<std::uint32_t>(kElementCount - i - 1);
    }
    expect_matches_std_sort(input, "strictly descending");
}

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

void mutation_guard_scenario()
{
    const std::vector<std::uint32_t> pivot_cluster{5u, 1u, 5u, 3u, 5u, 2u, 5u, 4u, 5u,
                                                   0u, 5u, 9u, 5u, 6u, 5u, 7u, 5u, 8u};
    expect_matches_std_sort(pivot_cluster, "mutation guard: pivot-equal distribution");
}
}  // namespace

int main()
{
    random_mt19937_scenario();
    duplicates_scenario();
    already_sorted_scenario();
    descending_scenario();
    boundary_scenario();
    mutation_guard_scenario();
    return 0;
}
