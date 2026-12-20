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

struct RegionCounterCoverage
{
    std::uint64_t eligible = 0;
    std::uint64_t latency = 0;
    CounterValues event_samples{};
};

/// Everything one thread has recorded for one region.
struct RegionSamples
{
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
        if (sample.schedule_changed || sample.instrument_disturbed)
        {
            interrupted.add(1);
            if (sample.schedule_changed)
                counter_schedule_changes.add(1);
            if (sample.instrument_disturbed)
                instrument_disturbances.add(1);
            if (discard_interrupted)
            {
                if (sample.valid_latency)
                    discarded_latency_ticks.record(sample.latency_ticks);
                return;
            }
        }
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

    std::unique_ptr<RegionSamples> snapshot(RegionCounterCoverage* coverage) const;
    void merge(const RegionSamples& other, RegionCounterCoverage* coverage = nullptr);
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
    std::unique_ptr<Histogram> kernel_cycles_histogram;
    SingleWriterValue counter_eligible_samples;

private:
    // One writer per region. Readers request a pause before copying. A writer already in flight
    // need not wait: an odd or changed version makes the reader discard that copy.
    class Publication
    {
    public:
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
        ~Publication() { m_owner.m_version.store(m_finished, std::memory_order_release); }

    private:
        RegionSamples& m_owner;
        std::uint64_t m_finished;
    };

    void wait_for_copy() const;
    void merge_values(const RegionSamples& other, RegionCounterCoverage* coverage) noexcept;
    std::atomic<std::uint64_t> m_version{0};
    mutable std::atomic<bool> m_copying{false};
    std::lock_guard<std::mutex> lock() const { return std::lock_guard<std::mutex>(m_mutex); }
    mutable std::mutex m_mutex;
};

/// One slot per region, indexed by Region::index(); a slot stays empty until its region records a sample.
using SamplesByRegion = std::vector<std::unique_ptr<RegionSamples>>;

void merge_samples(const SamplesByRegion& from, SamplesByRegion& into,
                   std::vector<RegionCounterCoverage>* coverage = nullptr);
}  // namespace cyclemeter::detail
