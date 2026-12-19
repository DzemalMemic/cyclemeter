#pragma once

#include "histogram.h"
#include "sample.h"
#include "single_writer_value.h"
#include "statistics.h"

#include <array>
#include <memory>
#include <vector>

namespace cyclemeter::detail
{
/// Everything one thread has recorded for one region.
struct RegionSamples
{
    explicit RegionSamples(std::uint32_t exact_capacity = 0)
        : latency_ticks(exact_capacity)
        , discarded_latency_ticks(exact_capacity)
        , cycles_histogram(exact_capacity)
    {
    }
    /// `cycles_slot` is the counter slot whose values also feed the cycle histogram, or kNoSlot.
    void record(const Sample& sample, std::size_t cycles_slot) noexcept
    {
        if (sample.valid_latency)
            latency_ticks.record(sample.latency_ticks);
        if (sample.counted_slots == kNoSlots)
            return;

        // A slot the processor does not count must stay "not measured" rather than become a measured zero.
        for (std::size_t slot = 0; slot < kMaxHardwareEvents; ++slot)
        {
            if (sample.counts(slot))
                counters[slot].record(sample.counters[slot]);
        }
        if (cycles_slot != kNoSlot && sample.counts(cycles_slot))
            cycles_histogram.record(sample.counters[cycles_slot]);
    }

    void merge(const RegionSamples& other) noexcept;
    void clear() noexcept;

    /// The smallest value seen for each quantity, as if a single sample had achieved them all.
    InstrumentCost smallest_values() const noexcept;

    SingleWriterValue interrupted;
    SingleWriterValue counter_schedule_changes;
    SingleWriterValue instrument_disturbances;
    SingleWriterValue counter_read_failures;
    SingleWriterValue counter_coverage_gaps;
    SingleWriterValue invalid_timestamps;
    SingleWriterValue skipped;  // executions that sampling chose not to measure
    Distribution latency_ticks;
    Distribution discarded_latency_ticks;
    std::array<Tally, kMaxHardwareEvents> counters;
    Histogram cycles_histogram;
};

/// One slot per region, indexed by Region::index(); a slot stays empty until its region records a sample.
using SamplesByRegion = std::vector<std::unique_ptr<RegionSamples>>;

void merge_samples(const SamplesByRegion& from, SamplesByRegion& into);
}  // namespace cyclemeter::detail
