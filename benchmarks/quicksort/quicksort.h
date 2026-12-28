#pragma once

#include <algorithm>
#include <array>
#include <cstdint>
#include <utility>

namespace cyclemeter_quicksort
{
// Change which cache lines were written last while preserving element order.
inline void copy_reverse_blocks(const std::array<std::uint32_t, 10000>& input,
                                std::array<std::uint32_t, 10000>& working)
{
    constexpr std::size_t block = 64 / sizeof(std::uint32_t);
    static_assert(10000 % block == 0);
    for (auto end = input.size(); end != 0; end -= block)
        std::copy_n(input.begin() + (end - block), block, working.begin() + (end - block));
}

// Sort the half-open range. Recurse on the smaller partition to bound stack depth.
inline void quicksort(std::uint32_t* first, std::uint32_t* last)
{
    while (last - first > 1)
    {
        const auto pivot = first[(last - first) / 2];
        auto* left = first;
        auto* right = last;
        for (;;)
        {
            while (*left < pivot)
                ++left;
            do
                --right;
            while (*right > pivot);
            if (left >= right)
                break;
            std::swap(*left++, *right);
        }
        if (left - first < last - left)
        {
            quicksort(first, left);
            first = left;
        }
        else
        {
            quicksort(left, last);
            last = left;
        }
    }
}
}  // namespace cyclemeter_quicksort
