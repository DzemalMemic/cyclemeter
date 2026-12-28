#pragma once

#include "histogram.h"
#include "sample.h"
#include "single_writer_value.h"
#include "statistics.h"

#include <array>
#include <atomic>
#include <memory>
#include <mutex>
#include <vector>

namespace cyclemeter::detail
{
inline constexpr std::size_t kCalibrationRegionCount = 2;

/// Collect accepted, timed and per-event counts from one worker's copy to diagnose missing coverage after
/// aggregation.
struct RegionCounterCoverage
{
    std::uint64_t eligible = 0;
    std::uint64_t latency = 0;
    CounterValues event_samples{};
};

/// Own one worker's distributions, per-slot counts and exclusion diagnostics for a single region. The
/// registry merges these tables when it collects a report.
struct RegionSamples
{
    /// Allocate separate distributions for admitted and discarded times. Reserve the extra cycle histogram
    /// only for kernel cycle requests.
    explicit RegionSamples(std::uint32_t exact_capacity = 0, bool count_kernel_cycles = false)
        : latency_ticks(exact_capacity)
        , discarded_latency_ticks(exact_capacity)
        , cycles_histogram(exact_capacity)
        , kernel_cycles_histogram(count_kernel_cycles ? std::make_unique<Histogram>(exact_capacity) : nullptr)
    {
    }
    /// Publishes one sample and its diagnostics together. Cycle slots also feed their respective histograms.
    void record(const Sample& sample, std::size_t cycles_slot, std::size_t kernel_cycles_slot = kNoSlot,
                bool discard_interrupted = false) noexcept
    {
        const Publication publication(*this);
        if (!sample.valid_latency)
            invalid_timestamps.add(1);
        if (sample.counter_read_failed)
            counter_read_failures.add(1);
        if (sample.counter_coverage_gap)
            counter_coverage_gaps.add(1);
        if (sample.cpu_observed)
            cpu_observations.add(1);
        if (sample.cpu_migrated)
            cpu_migrations.add(1);
        // Reasons can overlap. Count the interruption once, then decide whether to exclude it.
        const bool was_interrupted =
            sample.schedule_changed || sample.instrument_disturbed || sample.cpu_migrated;
        if (was_interrupted)
        {
            interrupted.add(1);
            if (sample.schedule_changed)
                counter_schedule_changes.add(1);
            if (sample.instrument_disturbed)
                instrument_disturbances.add(1);
        }
        // A partial batch has no common divisor with complete batches. Keep the region marked
        // incomplete even if the caller chooses to retain interrupted observations.
        if (!sample.operations_per_sample)
            operations_per_sample.store(0);
        if (!sample.operations_per_sample || (was_interrupted && discard_interrupted))
        {
            discarded_samples.add(1);
            if (sample.valid_latency)
                discarded_latency_ticks.record(sample.latency_ticks);
            return;
        }
        include_batch_size(sample.operations_per_sample);
        // Count the opportunity to measure each event before checking clock or PMU validity.
        // Otherwise a failed read would disappear from the denominator of its own coverage.
        counter_eligible_samples.add(1);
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
        if (kernel_cycles_slot != kNoSlot && kernel_cycles_histogram && sample.counts(kernel_cycles_slot))
            kernel_cycles_histogram->record(sample.counters[kernel_cycles_slot]);
    }

    /// Return a validated copy of this worker's table, optionally recording coverage from the same copy for
    /// its worker report.
    std::unique_ptr<RegionSamples> snapshot(RegionCounterCoverage* coverage) const;
    /// Add a consistent source snapshot to these totals without reading a second version of its coverage.
    void merge(const RegionSamples& other, RegionCounterCoverage* coverage = nullptr);
    /// Clear this generation's observations while preserving storage for the next recording phase.
    void clear() noexcept;

    /// The smallest value seen for each quantity, as if a single sample had achieved them all.
    InstrumentCost smallest_values() const noexcept;

    // Only the owner uses this countdown. Reports and merged samples never read it.
    std::uint32_t sampling_interval = 0;
    std::uint64_t executions_to_skip = 0;

    SingleWriterValue operations_per_sample{1};
    SingleWriterValue cpu_observations;
    SingleWriterValue cpu_migrations;
    SingleWriterValue discarded_samples;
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
    std::unique_ptr<Histogram> kernel_cycles_histogram;
    SingleWriterValue counter_eligible_samples;

private:
    /// Remember the first accepted batch size and mark mismatches with zero to prevent invalid
    /// per-operation normalization.
    void include_batch_size(std::uint64_t size) noexcept
    {
        const auto current = operations_per_sample.load();
        if (current && current != size)
            operations_per_sample.store(counter_eligible_samples.load() == 0 ? size : 0);
    }

    // One writer per region. Readers request a pause before copying. A writer already in flight
    // need not wait: an odd or changed version makes the reader discard that copy.
    class Publication
    {
    public:
        /// Wait for a requested copy if necessary, then announce an odd version before changing any part of
        /// the observation.
        explicit Publication(RegionSamples& owner) noexcept
            : m_owner(owner)
        {
            if (owner.m_copying.load(std::memory_order_acquire))
                owner.wait_for_copy();
            m_finished = owner.m_version.load(std::memory_order_relaxed) + 2;
            owner.m_version.store(m_finished - 1, std::memory_order_relaxed);
            // Pair with the collector's acquire fence through any updated atomic payload field.
            std::atomic_thread_fence(std::memory_order_release);
        }
        /// Publish the completed even version with release ordering, including when recording exits early
        /// after a discard.
        ~Publication() { m_owner.m_version.store(m_finished, std::memory_order_release); }

    private:
        RegionSamples& m_owner;
        std::uint64_t m_finished;
    };

    /// Wait for the current snapshot to release the table mutex before publishing another observation.
    void wait_for_copy() const;
    /// Combine the source's distributions and diagnostics, optionally exporting that source's unmerged
    /// counts.
    void merge_values(const RegionSamples& other, RegionCounterCoverage* coverage) noexcept;
    std::atomic<std::uint64_t> m_version{0};
    mutable std::atomic<bool> m_copying{false};
    /// Serialize table copies and clears with a scoped guard so early exits also release the mutex.
    std::lock_guard<std::mutex> lock() const { return std::lock_guard<std::mutex>(m_mutex); }
    mutable std::mutex m_mutex;
};

/// One slot per region, indexed by Region::index(); a slot stays empty until its region records a sample.
using SamplesByRegion = std::vector<std::unique_ptr<RegionSamples>>;

/// Merge matching region indices across workers, omitting hidden calibration samples and optionally
/// retaining per-worker coverage.
void merge_samples(const SamplesByRegion& from, SamplesByRegion& into,
                   std::vector<RegionCounterCoverage>* coverage = nullptr);
}  // namespace cyclemeter::detail
