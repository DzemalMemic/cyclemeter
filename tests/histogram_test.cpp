#include "histogram.h"

#include <gtest/gtest.h>

#include <cstdint>
#include <limits>
#include <memory>
#include <vector>

namespace cyclemeter::detail
{
namespace
{
// Confirms that values under 64 each occupy a dedicated bucket so that the typical value round trip through
// bucket_of and typical_value_of returns the original value exactly.
TEST(HistogramTest, SmallValuesHaveTheirOwnBucket)
{
    for (std::uint64_t value = 0; value < 64; ++value)
        EXPECT_EQ(Histogram::typical_value_of(Histogram::bucket_of(value)), value);
}

// For every power-of-two boundary and nearby offsets, checks that the bucket representative is within one
// part in sixty-four of the original value, bounding the relative quantisation error.
TEST(HistogramTest, BucketNeverMisplacesAValueByMoreThanOneSixtyFourth)
{
    for (unsigned bit = 6; bit < 64; ++bit)
    {
        const std::uint64_t power = std::uint64_t{1} << bit;
        for (const std::uint64_t value : {power - 1, power, power + 1, power + power / 3, power + power / 2})
        {
            const std::uint64_t typical = Histogram::typical_value_of(Histogram::bucket_of(value));
            const std::uint64_t distance = typical > value ? typical - value : value - typical;
            EXPECT_LE(distance, value / 64 + 1) << "value " << value;
        }
    }
}

// Walks consecutive integers and verifies bucket_of is monotonically non-decreasing so ordering of recorded
// values is preserved across the bucketing function.
TEST(HistogramTest, LargerValuesNeverLandInEarlierBuckets)
{
    std::size_t previous = 0;
    for (std::uint64_t value = 0; value < 100'000; ++value)
    {
        const std::size_t bucket = Histogram::bucket_of(value);
        EXPECT_GE(bucket, previous);
        previous = bucket;
    }
}

// Ensures the maximum representable std::uint64_t value maps into the final bucket, confirming the
// bucketing scheme covers the entire input range without overflow.
TEST(HistogramTest, LargestValueFitsInTheLastBucket)
{
    EXPECT_EQ(Histogram::bucket_of(std::numeric_limits<std::uint64_t>::max()), Histogram::kBucketCount - 1);
}

// A newly constructed histogram with no recorded samples must return zero for any quantile query, giving
// callers a safe neutral reading.
TEST(HistogramTest, EmptyHistogramHasNoQuantiles)
{
    const auto histogram = std::make_unique<Histogram>();
    EXPECT_EQ(histogram->value_at_quantile(0.5), 0U);
}

// Records ten thousand consecutive integers and checks that the median, p90 and p99 approximations land
// within about three percent of the analytic quantiles.
TEST(HistogramTest, QuantilesFollowTheRecordedValues)
{
    const auto histogram = std::make_unique<Histogram>();
    for (std::uint64_t value = 1; value <= 10'000; ++value)
        histogram->record(value);

    EXPECT_NEAR(static_cast<double>(histogram->value_at_quantile(0.50)), 5'000.0, 5'000.0 / 32);
    EXPECT_NEAR(static_cast<double>(histogram->value_at_quantile(0.90)), 9'000.0, 9'000.0 / 32);
    EXPECT_NEAR(static_cast<double>(histogram->value_at_quantile(0.99)), 9'900.0, 9'900.0 / 32);
}

// Records two disjoint populations into separate histograms then merges one into the other, confirming
// merge sums bucket counts so quantiles reflect the combined distribution.
TEST(HistogramTest, MergingAddsTheValuesOfBothHistograms)
{
    const auto low = std::make_unique<Histogram>();
    const auto high = std::make_unique<Histogram>();
    for (int repetition = 0; repetition < 100; ++repetition)
    {
        low->record(10);
        high->record(1'000);
    }

    low->merge(*high);

    EXPECT_EQ(low->value_at_quantile(0.25), 10U);
    EXPECT_NEAR(static_cast<double>(low->value_at_quantile(0.75)), 1'000.0, 1'000.0 / 32);
}

// Clear a populated histogram and check the top quantile to catch retained counts that would contaminate
// the next measurement.
TEST(HistogramTest, ClearingForgetsEverything)
{
    const auto histogram = std::make_unique<Histogram>();
    histogram->record(42);

    histogram->clear();

    EXPECT_EQ(histogram->value_at_quantile(1.0), 0U);
}

// With exact-value capacity three, two histograms that share bucket boundaries but differ by a single
// sample must expose the distinction through sorted_values even though the bucketed median agrees.
TEST(HistogramTest, ExactValuesDistinguishNumbersInTheSameBucket)
{
    auto lower = std::make_unique<Histogram>(3);
    auto higher = std::make_unique<Histogram>(3);
    for (const auto value : {900U, 1025U, 1100U})
        lower->record(value);
    for (const auto value : {900U, 1055U, 1100U})
        higher->record(value);

    EXPECT_EQ(lower->value_at_quantile(0.50), higher->value_at_quantile(0.50));
    EXPECT_EQ(lower->sorted_values(3), (std::vector<std::uint64_t>{900, 1025, 1100}));
    EXPECT_EQ(higher->sorted_values(3), (std::vector<std::uint64_t>{900, 1055, 1100}));
}

// After merging two partial histograms the exact list stays usable, but overflowing the capacity drops the
// exact list while leaving histogram-based quantiles accurate, and clear restores the exact path.
TEST(HistogramTest, MergedExactValuesRequireTheEntireDistributionToFit)
{
    auto finished_worker = std::make_unique<Histogram>(3);
    auto running_worker = std::make_unique<Histogram>(3);
    auto merged = std::make_unique<Histogram>(3);
    finished_worker->record(1055);
    running_worker->record(1025);
    running_worker->record(900);

    merged->merge(*finished_worker);
    merged->merge(*running_worker);
    EXPECT_EQ(merged->sorted_values(3), (std::vector<std::uint64_t>{900, 1025, 1055}));

    merged->record(1100);
    EXPECT_TRUE(merged->sorted_values(4).empty());
    EXPECT_GT(merged->value_at_quantile(0.99), 1090U);

    merged->clear();
    merged->record(42);
    EXPECT_EQ(merged->sorted_values(1), (std::vector<std::uint64_t>{42}));
}
}  // namespace
}  // namespace cyclemeter::detail
