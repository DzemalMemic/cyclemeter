#pragma once

#include "histogram.h"
#include "single_writer_value.h"

#include <cyclemeter/report.h>

#include <cstdint>
#include <limits>

namespace cyclemeter::detail
{
/// Track the sum, sample count and extrema for one series so ranges and means can be merged without
/// retaining every observation.
struct Tally
{
    static constexpr std::uint64_t kNoMinimumYet = std::numeric_limits<std::uint64_t>::max();

    /// Add one reading to count and sum and update both extrema so the mean requires no sample history.
    void record(std::uint64_t value) noexcept
    {
        count.add(1);
        sum.add(value);
        minimum.lower_to(value);
        maximum.raise_to(value);
    }

    /// Combine counts, sums and extrema so the merged mean gives every observation equal weight across
    /// workers.
    void merge(const Tally& other) noexcept
    {
        count.add(other.count.load());
        sum.add(other.sum.load());
        minimum.lower_to(other.minimum.load());
        maximum.raise_to(other.maximum.load());
    }

    /// Restore the empty tally and minimum sentinel so the next recorded value establishes both extrema.
    void clear() noexcept
    {
        count.store(0);
        sum.store(0);
        minimum.store(kNoMinimumYet);
        maximum.store(0);
    }

    SingleWriterValue count;
    SingleWriterValue sum;
    SingleWriterValue minimum{kNoMinimumYet};
    SingleWriterValue maximum;
};

/// Combine a tally and a histogram to provide range statistics and percentile estimates for the same
/// observations.
struct Distribution
{
    /// Allocate the optional bounded exact values alongside the histogram and scalar tally.
    explicit Distribution(std::uint32_t exact_capacity = 0)
        : histogram(exact_capacity)
    {
    }

    /// Feed the same reading into both representations to keep the percentile population aligned with its
    /// range.
    void record(std::uint64_t value) noexcept
    {
        tally.record(value);
        histogram.record(value);
    }

    /// Combine the tally and histogram from another distribution so merged percentiles use all
    /// observations.
    void merge(const Distribution& other) noexcept
    {
        tally.merge(other.tally);
        histogram.merge(other.histogram);
    }

    /// Reset range statistics and histogram contents together for reuse after a generation change.
    void clear() noexcept
    {
        tally.clear();
        histogram.clear();
    }

    Tally tally;
    Histogram histogram;
};
/// Compute ranges and order statistics from matching populations, applying the output unit after selecting
/// raw values.
DistributionSummary summarize_distribution(const Tally& tally, const Histogram& histogram, double unit = 1.0);
}  // namespace cyclemeter::detail
