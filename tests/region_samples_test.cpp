#include "region_samples.h"

#include <gtest/gtest.h>

#include <atomic>
#include <memory>
#include <thread>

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

TEST(RegionSamplesTest, MigrationAndScheduleChangeAreOneInterruption)
{
    const auto live = std::make_unique<RegionSamples>();
    const auto snapshot = std::make_unique<RegionSamples>();
    Sample sample = sample_counting(kCountedSlots);
    sample.cpu_observed = true;
    sample.cpu_migrated = true;
    live->record(sample, kCyclesSlot);
    sample.schedule_changed = true;
    live->record(sample, kCyclesSlot, kNoSlot, true);
    snapshot->merge(*live);
    live->clear();

    EXPECT_EQ(snapshot->cpu_observations.load(), 2U);
    EXPECT_EQ(snapshot->cpu_migrations.load(), 2U);
    EXPECT_EQ(snapshot->interrupted.load(), 2U);
    EXPECT_EQ(snapshot->counter_schedule_changes.load(), 1U);
    EXPECT_EQ(snapshot->discarded_samples.load(), 1U);
    EXPECT_EQ(snapshot->counter_eligible_samples.load(), 1U);
    EXPECT_EQ(snapshot->counters[kCyclesSlot].count.load(), 1U);
    EXPECT_EQ(live->cpu_migrations.load(), 0U);
    EXPECT_EQ(live->cpu_observations.load(), 0U);
    EXPECT_EQ(live->discarded_samples.load(), 0U);
}

TEST(RegionSamplesTest, LiveMergeKeepsEachSampleIntact)
{
    const auto live = std::make_unique<RegionSamples>(32, true);
    const auto snapshot = std::make_unique<RegionSamples>(32, true);
    const Sample sample = sample_counting(kCountedSlots);
    live->record(sample, kCyclesSlot, kInstructionsSlot);

    std::atomic<bool> stop{false};
    std::atomic<bool> started{false};
    std::thread writer(
        [&]
        {
            live->record(sample, kCyclesSlot, kInstructionsSlot);
            started.store(true, std::memory_order_release);
            while (!stop.load(std::memory_order_relaxed))
                live->record(sample, kCyclesSlot, kInstructionsSlot);
        });
    while (!started.load(std::memory_order_acquire))
        std::this_thread::yield();

    bool consistent = true;
    for (int attempt = 0; attempt < 500 && consistent; ++attempt)
    {
        snapshot->clear();
        RegionCounterCoverage coverage;
        snapshot->merge(*live, &coverage);
        const auto count = snapshot->latency_ticks.tally.count.load();
        const Tally& cycles = snapshot->counters[kCyclesSlot];
        consistent =
            coverage.eligible == count && coverage.latency == count &&
            coverage.event_samples[kInstructionsSlot] == count && cycles.count.load() == count &&
            cycles.sum.load() == count * sample.counters[kCyclesSlot] &&
            snapshot->kernel_cycles_histogram->value_at_quantile(0.5) ==
                Histogram::typical_value_of(Histogram::bucket_of(sample.counters[kInstructionsSlot]));
    }
    stop.store(true, std::memory_order_relaxed);
    writer.join();
    EXPECT_TRUE(consistent);
}

TEST(RegionSamplesTest, KernelCyclesUseTheirOwnDistributionAndCoverage)
{
    const auto samples = std::make_unique<RegionSamples>(2, true);
    const auto copy = std::make_unique<RegionSamples>(2, true);
    samples->record(sample_counting(kCountedSlots), kCyclesSlot, kInstructionsSlot);
    samples->record(sample_counting(bit_of(kCyclesSlot)), kCyclesSlot, kInstructionsSlot);

    RegionCounterCoverage coverage;
    copy->merge(*samples, &coverage);

    EXPECT_EQ(coverage.eligible, 2U);
    EXPECT_EQ(coverage.event_samples[kCyclesSlot], 2U);
    EXPECT_EQ(coverage.event_samples[kInstructionsSlot], 1U);
    EXPECT_EQ(copy->cycles_histogram.sorted_values(2), (std::vector<std::uint64_t>{400, 400}));
    ASSERT_NE(copy->kernel_cycles_histogram, nullptr);
    EXPECT_EQ(copy->kernel_cycles_histogram->sorted_values(1), (std::vector<std::uint64_t>{900}));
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
