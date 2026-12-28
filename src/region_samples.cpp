#include "region_samples.h"

#include <thread>

namespace cyclemeter::detail
{
namespace
{
/// Return the minimum observed cost or zero when a calibration slot collected no values, avoiding the empty
/// sentinel.
std::uint64_t smallest_of(const Tally& tally) noexcept
{
    return tally.count.load() == 0 ? 0 : tally.minimum.load();
}
}  // namespace

/// Acquire the copy mutex briefly so a writer that noticed a collector resumes after the protected copy.
void RegionSamples::wait_for_copy() const { const auto guard = lock(); }

/// Snapshot the source before adding its statistics, keeping any requested worker coverage separate from
/// the merged totals.
void RegionSamples::merge(const RegionSamples& other, RegionCounterCoverage* coverage)
{
    auto snapshot = other.snapshot(coverage);
    merge_values(*snapshot, nullptr);
}

/// Copy a single worker's table under a pause request. Retry odd or changed versions so diagnostics match
/// the accepted observation.
std::unique_ptr<RegionSamples> RegionSamples::snapshot(RegionCounterCoverage* coverage) const
{
    auto copy = std::make_unique<RegionSamples>(latency_ticks.histogram.exact_capacity(),
                                                kernel_cycles_histogram != nullptr);
    {
        const auto guard = lock();
        m_copying.store(true, std::memory_order_release);
        for (;;)
        {
            const auto start = m_version.load(std::memory_order_acquire);
            if ((start & 1U) != 0)
            {
                std::this_thread::yield();
                continue;
            }
            copy->merge_values(*this, coverage);
            // If any relaxed load observed a new sample, the writer's release fence makes
            // its opening version visible before we validate the copy.
            std::atomic_thread_fence(std::memory_order_acquire);
            if (m_version.load(std::memory_order_relaxed) == start)
                break;
            copy->clear();
        }
        m_copying.store(false, std::memory_order_release);
    }
    return copy;
}

/// Combine diagnostics, counts and distributions while preserving mixed batch sizes. Extract the source's
/// own coverage if requested.
void RegionSamples::merge_values(const RegionSamples& other, RegionCounterCoverage* coverage) noexcept
{
    cpu_observations.add(other.cpu_observations.load());
    cpu_migrations.add(other.cpu_migrations.load());
    discarded_samples.add(other.discarded_samples.load());
    interrupted.add(other.interrupted.load());
    counter_schedule_changes.add(other.counter_schedule_changes.load());
    instrument_disturbances.add(other.instrument_disturbances.load());
    counter_read_failures.add(other.counter_read_failures.load());
    counter_coverage_gaps.add(other.counter_coverage_gaps.load());
    invalid_timestamps.add(other.invalid_timestamps.load());
    skipped.add(other.skipped.load());
    latency_ticks.merge(other.latency_ticks);
    discarded_latency_ticks.merge(other.discarded_latency_ticks);
    const auto batch_size = other.operations_per_sample.load();
    if (other.counter_eligible_samples.load() != 0 || batch_size == 0)
        include_batch_size(batch_size);
    counter_eligible_samples.add(other.counter_eligible_samples.load());
    if (coverage != nullptr)
    {
        coverage->eligible = other.counter_eligible_samples.load();
        coverage->latency = other.latency_ticks.tally.count.load();
    }
    for (std::size_t slot = 0; slot < kMaxHardwareEvents; ++slot)
    {
        counters[slot].merge(other.counters[slot]);
        if (coverage != nullptr)
            coverage->event_samples[slot] = other.counters[slot].count.load();
    }
    cycles_histogram.merge(other.cycles_histogram);
    if (kernel_cycles_histogram && other.kernel_cycles_histogram)
        kernel_cycles_histogram->merge(*other.kernel_cycles_histogram);
}

/// Reset the stored counts and distributions under the copy lock, keeping allocated capacity and the
/// sampling countdown.
void RegionSamples::clear() noexcept
{
    const auto guard = lock();
    operations_per_sample.store(1);
    cpu_observations.store(0);
    cpu_migrations.store(0);
    discarded_samples.store(0);
    interrupted.store(0);
    counter_schedule_changes.store(0);
    instrument_disturbances.store(0);
    counter_read_failures.store(0);
    counter_coverage_gaps.store(0);
    invalid_timestamps.store(0);
    skipped.store(0);
    latency_ticks.clear();
    discarded_latency_ticks.clear();
    for (Tally& counter : counters)
        counter.clear();
    cycles_histogram.clear();
    if (kernel_cycles_histogram)
        kernel_cycles_histogram->clear();
    counter_eligible_samples.store(0);
}

/// Read independent per-field minima for calibration. Different counters may have reached their minima in
/// different rounds.
InstrumentCost RegionSamples::smallest_values() const noexcept
{
    InstrumentCost smallest;
    smallest.latency_ticks = smallest_of(latency_ticks.tally);
    for (std::size_t slot = 0; slot < kMaxHardwareEvents; ++slot)
        smallest.counters[slot] = smallest_of(counters[slot]);
    return smallest;
}

/// Align allocated slots by region index and skip calibration regions. Merge into the caller's table,
/// which may hold a report snapshot or the registry's accumulated results for finished workers.
void merge_samples(const SamplesByRegion& from, SamplesByRegion& into,
                   std::vector<RegionCounterCoverage>* coverage)
{
    if (into.size() < from.size())
        into.resize(from.size());
    if (coverage != nullptr)
        coverage->resize(from.size());
    // Calibration is consumed and cleared by its owner, never included in reports.
    for (std::size_t region = kCalibrationRegionCount; region < from.size(); ++region)
    {
        if (from[region] == nullptr)
            continue;
        auto* counts = coverage != nullptr ? &(*coverage)[region] : nullptr;
        if (into[region] == nullptr)
            into[region] = from[region]->snapshot(counts);
        else
            into[region]->merge(*from[region], counts);
    }
}
}  // namespace cyclemeter::detail
