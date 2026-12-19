#include "region_samples.h"

#include <gtest/gtest.h>

#include <memory>

namespace cyclemeter::detail
{
namespace
{
constexpr std::size_t kCyclesSlot = 0;
constexpr std::size_t kInstructionsSlot = 1;
constexpr std::size_t kUncountedSlot = 2;
constexpr SlotSet kCountedSlots = bit_of(kCyclesSlot) | bit_of(kInstructionsSlot);

Sample sample_counting(SlotSet counted_slots)
{
    Sample sample{};
    sample.latency_ticks = 100;
    sample.counters = {400, 900, 50};
    sample.counted_slots = counted_slots;
    return sample;
}

TEST(RegionSamplesTest, RecordsEveryCountedSlot)
{
    const auto samples = std::make_unique<RegionSamples>();

    samples->record(sample_counting(kCountedSlots), kCyclesSlot);

    EXPECT_EQ(samples->latency_ticks.tally.sum.load(), 100U);
    EXPECT_EQ(samples->counters[kCyclesSlot].sum.load(), 400U);
    EXPECT_EQ(samples->counters[kInstructionsSlot].sum.load(), 900U);
}

TEST(RegionSamplesTest, SlotTheProcessorDoesNotCountStaysUnmeasured)
{
    const auto samples = std::make_unique<RegionSamples>();

    samples->record(sample_counting(kCountedSlots), kCyclesSlot);

    EXPECT_EQ(samples->counters[kUncountedSlot].count.load(), 0U);
}

TEST(RegionSamplesTest, SampleWithoutCountersOnlyAddsLatency)
{
    const auto samples = std::make_unique<RegionSamples>();

    samples->record(sample_counting(kNoSlots), kCyclesSlot);

    EXPECT_EQ(samples->latency_ticks.tally.count.load(), 1U);
    EXPECT_EQ(samples->counters[kCyclesSlot].count.load(), 0U);
    EXPECT_EQ(samples->cycles_histogram.value_at_quantile(0.5), 0U);
}

TEST(RegionSamplesTest, OnlyTheCyclesSlotFeedsTheHistogram)
{
    const auto with_cycles = std::make_unique<RegionSamples>();
    const auto without_cycles = std::make_unique<RegionSamples>();

    with_cycles->record(sample_counting(kCountedSlots), kCyclesSlot);
    without_cycles->record(sample_counting(kCountedSlots), kNoSlot);

    EXPECT_NEAR(static_cast<double>(with_cycles->cycles_histogram.value_at_quantile(0.5)), 400.0, 400.0 / 32);
    EXPECT_EQ(without_cycles->cycles_histogram.value_at_quantile(0.5), 0U);
}

TEST(RegionSamplesTest, SmallestValuesAreTakenPerQuantity)
{
    const auto samples = std::make_unique<RegionSamples>();
    Sample quick_but_long = sample_counting(kCountedSlots);
    quick_but_long.latency_ticks = 10;
    quick_but_long.counters[kInstructionsSlot] = 5'000;

    samples->record(sample_counting(kCountedSlots), kCyclesSlot);
    samples->record(quick_but_long, kCyclesSlot);

    const InstrumentCost smallest = samples->smallest_values();
    EXPECT_EQ(smallest.latency_ticks, 10U);
    EXPECT_EQ(smallest.counters[kInstructionsSlot], 900U);
}

TEST(RegionSamplesTest, SmallestValuesOfNothingAreZero)
{
    const auto samples = std::make_unique<RegionSamples>();

    EXPECT_EQ(samples->smallest_values().latency_ticks, 0U);
    EXPECT_EQ(samples->smallest_values().counters[kCyclesSlot], 0U);
}
}  // namespace
}  // namespace cyclemeter::detail
