#pragma once

#include "histogram.h"
#include "single_writer_value.h"

#include <cyclemeter/report.h>

#include <cstdint>
#include <limits>

namespace cyclemeter::detail
{
/// Count, sum and extremes of a series of values.
struct Tally
{
    static constexpr std::uint64_t kNoMinimumYet = std::numeric_limits<std::uint64_t>::max();

    void record(std::uint64_t value) noexcept
    {
        count.add(1);
        sum.add(value);
        minimum.lower_to(value);
        maximum.raise_to(value);
    }

    void merge(const Tally& other) noexcept
    {
        count.add(other.count.load());
        sum.add(other.sum.load());
        minimum.lower_to(other.minimum.load());
        maximum.raise_to(other.maximum.load());
    }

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

/// A tally that can also answer percentile questions.
struct Distribution
{
    explicit Distribution(std::uint32_t exact_capacity = 0)
        : histogram(exact_capacity)
    {
    }

    void record(std::uint64_t value) noexcept
    {
        tally.record(value);
        histogram.record(value);
    }

    void merge(const Distribution& other) noexcept
    {
        tally.merge(other.tally);
        histogram.merge(other.histogram);
    }

    void clear() noexcept
    {
        tally.clear();
        histogram.clear();
    }

    Tally tally;
    Histogram histogram;
};
DistributionSummary summarize_distribution(const Tally& tally, const Histogram& histogram, double unit = 1.0);
}  // namespace cyclemeter::detail
