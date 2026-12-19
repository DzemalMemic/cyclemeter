#include "region_samples.h"

namespace cyclemeter::detail
{
namespace
{
std::uint64_t smallest_of(const Tally& tally) noexcept
{
    return tally.count.load() == 0 ? 0 : tally.minimum.load();
}
}  // namespace

void RegionSamples::merge(const RegionSamples& other) noexcept
{
    interrupted.add(other.interrupted.load());
    counter_schedule_changes.add(other.counter_schedule_changes.load());
    instrument_disturbances.add(other.instrument_disturbances.load());
    counter_read_failures.add(other.counter_read_failures.load());
    counter_coverage_gaps.add(other.counter_coverage_gaps.load());
    invalid_timestamps.add(other.invalid_timestamps.load());
    skipped.add(other.skipped.load());
    latency_ticks.merge(other.latency_ticks);
    discarded_latency_ticks.merge(other.discarded_latency_ticks);
    for (std::size_t slot = 0; slot < kMaxHardwareEvents; ++slot)
        counters[slot].merge(other.counters[slot]);
    cycles_histogram.merge(other.cycles_histogram);
}

void RegionSamples::clear() noexcept
{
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
}

InstrumentCost RegionSamples::smallest_values() const noexcept
{
    InstrumentCost smallest;
    smallest.latency_ticks = smallest_of(latency_ticks.tally);
    for (std::size_t slot = 0; slot < kMaxHardwareEvents; ++slot)
        smallest.counters[slot] = smallest_of(counters[slot]);
    return smallest;
}

void merge_samples(const SamplesByRegion& from, SamplesByRegion& into)
{
    if (into.size() < from.size())
        into.resize(from.size());
    for (std::size_t region = 0; region < from.size(); ++region)
    {
        if (from[region] == nullptr)
            continue;
        if (into[region] == nullptr)
            into[region] =
                std::make_unique<RegionSamples>(from[region]->latency_ticks.histogram.exact_capacity());
        into[region]->merge(*from[region]);
    }
}
}  // namespace cyclemeter::detail
