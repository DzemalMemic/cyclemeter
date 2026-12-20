#include <cyclemeter/report.h>

#include "event_list.h"
#include "histogram.h"
#include "registry.h"
#include "sample.h"
#include "statistics.h"
#include "timestamp.h"

#include <algorithm>

namespace cyclemeter
{
namespace
{
using detail::EventList;
using detail::Histogram;
using detail::Tally;

RangeSummary summarize(const Tally& tally)
{
    RangeSummary summary;
    summary.samples = tally.count.load();
    if (summary.samples == 0)
        return summary;

    summary.minimum = static_cast<double>(tally.minimum.load());
    summary.mean = static_cast<double>(tally.sum.load()) / static_cast<double>(summary.samples);
    summary.maximum = static_cast<double>(tally.maximum.load());
    if (summary.maximum < summary.minimum)
        return {};  // the first live sample has not yet published its extrema
    return summary;
}

/// `unit` converts recorded values to reported ones, for example ticks to nanoseconds.
DistributionSummary summarize(const Tally& tally, const Histogram& histogram, double unit = 1.0)
{
    const RangeSummary range = summarize(tally);

    DistributionSummary summary;
    summary.samples = range.samples;
    if (summary.samples == 0)
        return summary;

    const auto sorted = histogram.sorted_values(range.samples);
    summary.percentiles_exact = !sorted.empty();
    const auto percentile = [&](std::uint64_t percent)
    {
        if (summary.percentiles_exact)
        {
            const std::uint64_t rank = (percent * range.samples + 99) / 100;
            return static_cast<double>(sorted[static_cast<std::size_t>(rank - 1)]) * unit;
        }
        const double estimate =
            static_cast<double>(histogram.value_at_quantile(static_cast<double>(percent) / 100));
        return std::clamp(estimate, range.minimum, range.maximum) * unit;
    };

    summary.minimum = range.minimum * unit;
    summary.mean = range.mean * unit;
    summary.median = percentile(50);
    summary.p90 = percentile(90);
    summary.p99 = percentile(99);
    summary.maximum = range.maximum * unit;
    return summary;
}

RegionReport summarize(const detail::RegionTotals& totals, const EventList& events,
                       double nanoseconds_per_tick)
{
    const detail::RegionSamples& samples = *totals.samples;

    RegionReport report;
    report.name = totals.name;
    report.operations_per_sample = static_cast<std::uint32_t>(samples.operations_per_sample.load());
    report.cpu_observations = samples.cpu_observations.load();
    report.cpu_migrations = samples.cpu_migrations.load();
    report.discarded_samples = samples.discarded_samples.load();
    report.interrupted_samples = samples.interrupted.load();
    report.skipped_executions = samples.skipped.load();
    report.counter_schedule_changes = samples.counter_schedule_changes.load();
    report.instrument_disturbances = samples.instrument_disturbances.load();
    report.counter_read_failures = samples.counter_read_failures.load();
    report.counter_coverage_gaps = samples.counter_coverage_gaps.load();
    report.invalid_timestamps = samples.invalid_timestamps.load();
    report.counter_eligible_samples = samples.counter_eligible_samples.load();
    report.latency_ns =
        summarize(samples.latency_ticks.tally, samples.latency_ticks.histogram, nanoseconds_per_tick);
    report.all_latency_ns = report.latency_ns;
    if (samples.discarded_latency_ticks.tally.count.load() != 0)
    {
        detail::Distribution combined(samples.latency_ticks.histogram.exact_capacity());
        combined.merge(samples.latency_ticks);
        combined.merge(samples.discarded_latency_ticks);
        report.all_latency_ns = summarize(combined.tally, combined.histogram, nanoseconds_per_tick);
    }

    for (std::size_t slot = 0; slot < events.size(); ++slot)
    {
        auto& scoped = events.kernel_only(slot) ? report.kernel_events : report.events;
        scoped.push_back({events[slot], summarize(samples.counters[slot])});
    }

    const std::size_t cycles_slot = events.slot_of(HardwareEvent::cycles);
    if (cycles_slot != detail::kNoSlot)
        report.cycles = summarize(samples.counters[cycles_slot], samples.cycles_histogram);
    const std::size_t kernel_cycles_slot = events.slot_of(HardwareEvent::cycles, true);
    if (kernel_cycles_slot != detail::kNoSlot && samples.kernel_cycles_histogram)
        report.kernel_cycles =
            summarize(samples.counters[kernel_cycles_slot], *samples.kernel_cycles_histogram);
    return report;
}

std::uint64_t cost_of(const detail::InstrumentCost& cost, const EventList& events, HardwareEvent event,
                      bool kernel_only = false)
{
    const std::size_t slot = events.slot_of(event, kernel_only);
    return slot != detail::kNoSlot ? cost.counters[slot] : 0;
}

Environment describe_environment(detail::Registry& registry, const detail::CountingChoice& counting,
                                 double nanoseconds_per_tick)
{
    const EventList& events = counting.events;

    Environment environment;
    for (std::size_t slot = 0; slot < events.size(); ++slot)
    {
        auto& scoped = events.kernel_only(slot) ? environment.kernel_events : environment.events;
        scoped.push_back(events[slot]);
    }
    environment.kernel_mode_requested = counting.includes_kernel;
    environment.measure_one_in = registry.measure_one_in();
    environment.exact_samples_per_region = counting.exact_samples_per_region;
    environment.timestamp_source = detail::kTimestampSource;
    environment.nanoseconds_per_tick = nanoseconds_per_tick;
    environment.invariant_timestamps = detail::timestamps_are_invariant();
    environment.interrupted_samples_discarded = registry.discards_interrupted_samples();

    const detail::ThreadCounts threads = registry.thread_counts();
    environment.measured_threads = threads.measured;
    environment.threads_without_counters = threads.without_counters;

    if (const auto profile = registry.instrument_profile())
    {
        environment.counter_access = profile->counter_access;
        environment.kernel_mode_counted = profile->counts_kernel;
        environment.compensated_cost.latency_ns =
            static_cast<double>(profile->cost.latency_ticks) * nanoseconds_per_tick;
        environment.compensated_cost.cycles = cost_of(profile->cost, events, HardwareEvent::cycles);
        environment.compensated_cost.instructions =
            cost_of(profile->cost, events, HardwareEvent::instructions);
        environment.compensated_cost.kernel_cycles =
            cost_of(profile->cost, events, HardwareEvent::cycles, true);
        environment.compensated_cost.kernel_instructions =
            cost_of(profile->cost, events, HardwareEvent::instructions, true);
    }
    return environment;
}
}  // namespace

RangeSummary RegionReport::event(HardwareEvent wanted) const noexcept
{
    for (const EventSummary& summary : events)
    {
        if (summary.event == wanted)
            return summary.range;
    }
    return {};
}

RangeSummary RegionReport::kernel_event(HardwareEvent wanted) const noexcept
{
    for (const EventSummary& summary : kernel_events)
    {
        if (summary.event == wanted)
            return summary.range;
    }
    return {};
}

std::string_view RegionReport::quality() const noexcept
{
    if (!operations_per_sample)
        return "incomplete";
    if (latency_ns.samples < 100)
        return "insufficient";
    const auto missing = [this](const EventSummary& summary)
    { return summary.range.samples < counter_eligible_samples; };
    if (invalid_timestamps || counter_read_failures || counter_coverage_gaps ||
        std::any_of(events.begin(), events.end(), missing) ||
        std::any_of(kernel_events.begin(), kernel_events.end(), missing))
        return "incomplete";

    const auto measured = counter_eligible_samples + discarded_samples;
    if (interrupted_samples > measured / 100 || latency_ns.median <= 0 ||
        latency_ns.p90 > 1.25 * latency_ns.median ||
        (cycles.samples && (cycles.median <= 0 || cycles.p90 > 1.25 * cycles.median)))
        return "noisy";
    return "stable";
}

Report collect_report()
{
    detail::Registry& registry = detail::Registry::instance();
    const double nanoseconds_per_tick = registry.clock().nanoseconds_per_tick();
    const detail::CountingChoice counting = registry.counting();

    Report report;
    report.environment = describe_environment(registry, counting, nanoseconds_per_tick);
    for (const detail::RegionTotals& totals : registry.merged_samples(report.environment.worker_counters))
        report.regions.push_back(summarize(totals, counting.events, nanoseconds_per_tick));
    return report;
}
}  // namespace cyclemeter
