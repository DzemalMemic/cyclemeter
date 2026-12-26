#pragma once

#include <cstdint>
#include <utility>

namespace cyclemeter_quicksort
{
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
