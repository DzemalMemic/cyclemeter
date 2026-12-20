#pragma once

#include <cyclemeter/cyclemeter.h>

#include <algorithm>
#include <array>
#include <chrono>
#include <stdexcept>

namespace cyclemeter
{
namespace detail
{
void end_batch(Region& region, const Measurement& begin, unsigned operations) noexcept;
}

/// Probe a repeatable operation outside the recorded region. The operation must have observable effects.
/// Stop at the first batch whose median duration reaches the target, or at the supplied limit.
template <typename Operation>
unsigned choose_batch_size(Operation&& operation,
                           std::chrono::nanoseconds target = std::chrono::microseconds(10),
                           unsigned limit = 65536)
{
    if (limit == 0 || target.count() <= 0)
        throw std::invalid_argument("cyclemeter: positive batch limit and target required");

    using Clock = std::chrono::steady_clock;
    for (unsigned size = 1;; size = size > limit / 2 ? limit : 2 * size)
    {
        std::array<Clock::duration, 5> trials;
        for (auto& trial : trials)
        {
            const auto start = Clock::now();
            for (unsigned i = 0; i < size; ++i)
                operation();
            trial = Clock::now() - start;
        }
        std::sort(trials.begin(), trials.end());
        if (trials[trials.size() / 2] >= target || size == limit)
            return size;
    }
}

/// Record one sample for the whole batch. Keep the same size across all runs of a comparison.
template <typename Operation>
void measure_batch(Region& region, unsigned size, Operation&& operation)
{
    if (size == 0)
        throw std::invalid_argument("cyclemeter: batch size must be positive");
    const auto begin = begin_measurement();
    try
    {
        for (unsigned i = 0; i < size; ++i)
            operation();
    }
    catch (...)
    {
        detail::end_batch(region, begin, 0);
        throw;
    }
    detail::end_batch(region, begin, size);
}
}  // namespace cyclemeter
