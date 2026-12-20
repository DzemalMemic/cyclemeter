#pragma once

#include <cyclemeter/cyclemeter.h>

#include <algorithm>
#include <array>
#include <chrono>
#include <stdexcept>

namespace cyclemeter
{
struct BatchPlan
{
    unsigned size;
    bool target_reached;
    bool stable;
};

namespace detail
{
void end_batch(Region& region, const Measurement& begin, unsigned operations) noexcept;

inline bool warmup_converged(const std::array<std::chrono::steady_clock::duration, 3>& medians)
{
    const auto bounds = std::minmax_element(medians.begin(), medians.end());
    return bounds.first->count() > 0 && *bounds.second - *bounds.first <= *bounds.first * 0.03;
}

inline bool stable_trials(const std::array<std::chrono::steady_clock::duration, 5>& sorted)
{
    // Require a tight central spread even when a single trial was interrupted.
    return sorted[2].count() > 0 && sorted[3] - sorted[1] <= sorted[2] / 20;
}
}  // namespace detail

/// Time repeatable work outside the recorded region. Stop increasing the workload after eight
/// target durations even if the host remains noisy. The caller can inspect the reason for stopping.
template <typename Operation>
BatchPlan plan_batch(Operation&& operation, std::chrono::nanoseconds target = std::chrono::microseconds(10),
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
        const auto median = trials[2];
        const bool stable = detail::stable_trials(trials);
        if (size == limit || (median >= target && (stable || median / 8 >= target)))
            return {size, median >= target, stable};
    }
}

template <typename Operation>
unsigned choose_batch_size(Operation&& operation,
                           std::chrono::nanoseconds target = std::chrono::microseconds(10),
                           unsigned limit = 65536)
{
    return plan_batch(operation, target, limit).size;
}

struct WarmupResult
{
    unsigned windows;
    bool stable;
};

/// Warm a repeatable batch until three consecutive window medians agree within 3%.
template <typename Operation>
WarmupResult warm_up(Operation&& batch, unsigned max_windows = 20)
{
    if (!max_windows)
        throw std::invalid_argument("cyclemeter: positive warm-up limit required");
    using Clock = std::chrono::steady_clock;
    std::array<Clock::duration, 3> recent{};
    for (unsigned window = 0; window < max_windows; ++window)
    {
        std::array<Clock::duration, 5> trials;
        for (auto& trial : trials)
        {
            const auto start = Clock::now();
            batch();
            trial = Clock::now() - start;
        }
        std::sort(trials.begin(), trials.end());
        recent[window % recent.size()] = trials[2];
        if (window >= 2 && detail::warmup_converged(recent))
            return {window + 1, true};
    }
    return {max_windows, false};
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
