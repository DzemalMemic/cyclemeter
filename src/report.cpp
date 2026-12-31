#include <cyclemeter/report.h>

#include "event_list.h"
#include "histogram.h"
#include "registry.h"
#include "sample.h"
#include "statistics.h"
#include "timestamp.h"

#include <algorithm>
#include <cmath>
#include <stdexcept>

namespace cyclemeter
{
namespace
{
using detail::EventList;
using detail::Histogram;
using detail::Tally;

/// Read the atomic tally into a range. Return an empty range for no observations or an initial live update
/// with inverted extrema.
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

}  // namespace

/// Use nearest ranks and median absolute deviations when all values fit. Otherwise bound histogram
/// estimates by the observed range. Convert tick values to the requested unit after ranking.
DistributionSummary detail::summarize_distribution(const Tally& tally, const Histogram& histogram,
                                                   double unit)
{
    const RangeSummary range = summarize(tally);

    DistributionSummary summary;
    summary.samples = range.samples;
    if (summary.samples == 0)
        return summary;

    // The retained prefix can fit on each worker and still overflow the merged limit.
    // Use it only when it represents every tallied value in this distribution.
    const auto sorted = histogram.sorted_values(range.samples);
    summary.percentiles_exact = !sorted.empty();
    // Select the nearest rank from complete retained values or clamp a histogram estimate to the measured
    // extrema, then convert the units.
    const auto percentile = [&](std::uint64_t basis_points)
    {
        if (summary.percentiles_exact)
        {
            const std::uint64_t rank = (basis_points * range.samples + 9999) / 10000;
            return static_cast<double>(sorted[static_cast<std::size_t>(rank - 1)]) * unit;
        }
        const double estimate =
            static_cast<double>(histogram.value_at_quantile(static_cast<double>(basis_points) / 10000));
        return std::clamp(estimate, range.minimum, range.maximum) * unit;
    };

    summary.minimum = range.minimum * unit;
    summary.mean = range.mean * unit;
    summary.median = percentile(5000);
    summary.p90 = percentile(9000);
    summary.p95 = percentile(9500);
    summary.p99 = percentile(9900);
    summary.p999 = percentile(9990);
    summary.p9999 = percentile(9999);
    summary.maximum = range.maximum * unit;

    if (summary.percentiles_exact)
    {
        // Keep the existing nearest-rank percentile convention, including for the MAD.
        std::vector<std::uint64_t> deviations;
        const auto middle = (sorted.size() - 1) / 2;
        const auto center = sorted[middle];
        deviations.reserve(sorted.size());
        for (const auto value : sorted)
            deviations.push_back(value < center ? center - value : value - center);
        std::nth_element(deviations.begin(), deviations.begin() + static_cast<std::ptrdiff_t>(middle),
                         deviations.end());
        const auto mad = static_cast<double>(deviations[middle]);
        summary.mad = mad * unit;
        for (const auto deviation : deviations)
            if (static_cast<double>(deviation) > 3.5 * 1.4826 * mad)
                ++summary.outliers;
    }

    if (range.samples >= 6)
    {
        // The target is 0.025 per binomial tail. For n = 6 through 11 use the extremes.
        // At n = 12 the lower rank first reaches 2.
        const double n = static_cast<double>(range.samples);
        const auto rank =
            static_cast<std::uint64_t>(std::max(1.0, std::ceil(n / 2 - std::sqrt(n * std::log(40.0) / 2))));
        const auto upper = range.samples - rank + 1;
        const auto lower_value =
            summary.percentiles_exact ? sorted[rank - 1] : histogram.rank_bound(rank, false);
        const auto upper_value =
            summary.percentiles_exact ? sorted[upper - 1] : histogram.rank_bound(upper, true);
        summary.median_low = std::max(range.minimum, static_cast<double>(lower_value)) * unit;
        summary.median_high = std::min(range.maximum, static_cast<double>(upper_value)) * unit;
    }
    return summary;
}

namespace
{
using detail::summarize_distribution;

/// Build a region from merged totals. Combine retained and discarded times before ranking all latencies and
/// keep kernel-only events separate.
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
    report.latency_ns = summarize_distribution(samples.latency_ticks.tally, samples.latency_ticks.histogram,
                                               nanoseconds_per_tick);
    // Rebuild from both populations before computing percentiles. Their separate p99 values
    // cannot tell us the p99 of the union.
    report.all_latency_ns = report.latency_ns;
    if (samples.discarded_latency_ticks.tally.count.load() != 0)
    {
        detail::Distribution combined(samples.latency_ticks.histogram.exact_capacity());
        combined.merge(samples.latency_ticks);
        combined.merge(samples.discarded_latency_ticks);
        report.all_latency_ns =
            summarize_distribution(combined.tally, combined.histogram, nanoseconds_per_tick);
    }

    for (std::size_t slot = 0; slot < events.size(); ++slot)
    {
        auto& scoped = events.kernel_only(slot) ? report.kernel_events : report.events;
        scoped.push_back({events[slot], summarize(samples.counters[slot])});
    }

    const std::size_t cycles_slot = events.slot_of(HardwareEvent::cycles);
    if (cycles_slot != detail::kNoSlot)
        report.cycles = summarize_distribution(samples.counters[cycles_slot], samples.cycles_histogram);
    const std::size_t kernel_cycles_slot = events.slot_of(HardwareEvent::cycles, true);
    if (kernel_cycles_slot != detail::kNoSlot && samples.kernel_cycles_histogram)
        report.kernel_cycles =
            summarize_distribution(samples.counters[kernel_cycles_slot], *samples.kernel_cycles_histogram);
    return report;
}

/// Resolve the event and mode to an instrument-cost slot, returning zero when the event was not configured.
std::uint64_t cost_of(const detail::InstrumentCost& cost, const EventList& events, HardwareEvent event,
                      bool kernel_only = false)
{
    const std::size_t slot = events.slot_of(event, kernel_only);
    return slot != detail::kNoSlot ? cost.counters[slot] : 0;
}

/// Combine the requested settings with clock and counter observations so readers can tell which
/// measurements were available.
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

/// Look up a regular event by identity so callers need no slot index. A missing event returns an empty
/// range.
RangeSummary RegionReport::event(HardwareEvent wanted) const noexcept
{
    for (const EventSummary& summary : events)
    {
        if (summary.event == wanted)
            return summary.range;
    }
    return {};
}

/// Search only the kernel-only ranges to avoid substituting the regular count for an absent measurement.
RangeSummary RegionReport::kernel_event(HardwareEvent wanted) const noexcept
{
    for (const EventSummary& summary : kernel_events)
    {
        if (summary.event == wanted)
            return summary.range;
    }
    return {};
}

/// Use twenty times the larger residual p90, floored at one cycle before scaling, for a 5% overhead budget.
/// Zero marks insufficient calibration evidence.
void BenchmarkDiagnostics::calibrate(const DistributionSummary& before, const DistributionSummary& after)
{
    before_cycles = before.median;
    after_cycles = after.median;
    // Require the larger residual p90 to fit within a 5% budget. Never correct samples a second time.
    minimum_reliable_cycles =
        before.samples >= 100 && after.samples >= 100 ? 20 * std::max({1.0, before.p90, after.p90}) : 0;
}

/// Apply quality checks in priority order. Check completeness, sample size and usable resolution before
/// using warmup, interruptions and percentile spread to judge noise.
std::string_view RegionReport::quality() const noexcept
{
    // First match wins. A short run may still have diagnostic counters worth inspecting.
    if (!operations_per_sample)
        return "incomplete";
    if (latency_ns.samples < 100)
        return "insufficient";
    // Compare this event's sample count with eligible observations to identify gaps even when other events
    // are complete.
    const auto missing = [this](const EventSummary& summary)
    { return summary.range.samples < counter_eligible_samples; };
    if (invalid_timestamps || counter_read_failures || counter_coverage_gaps ||
        std::any_of(events.begin(), events.end(), missing) ||
        std::any_of(kernel_events.begin(), kernel_events.end(), missing))
        return "incomplete";

    if (benchmark && cycles.samples && benchmark->minimum_reliable_cycles == 0.0)
        return "incomplete";
    if (benchmark && cycles.samples && cycles.median < benchmark->minimum_reliable_cycles)
        return "below_resolution";
    if (benchmark && !benchmark->warmup_stable)
        return "noisy";
    const auto measured = counter_eligible_samples + discarded_samples;
    if (interrupted_samples > measured / 100 || latency_ns.median <= 0 ||
        latency_ns.p90 > 1.25 * latency_ns.median ||
        (cycles.samples && (cycles.median <= 0 || cycles.p90 > 1.25 * cycles.median)))
        return "noisy";
    return "stable";
}

/// Reject nonpositive polling intervals so subsequent reports have a positive minimum spacing.
PeriodicReporter::PeriodicReporter(Clock::duration interval)
    : m_interval(interval)
{
    if (interval <= Clock::duration::zero())
        throw std::invalid_argument("cyclemeter: reporting interval must be positive");
}

/// Collect immediately on first use, then only when due. Guard deadline overflow and advance the last poll
/// time after successful collection.
std::optional<Report> PeriodicReporter::poll(Clock::time_point now)
{
    if (m_last && (*m_last > Clock::time_point::max() - m_interval || now < *m_last + m_interval))
        return std::nullopt;
    auto report = collect_report();
    m_last = now;
    return report;
}

/// Read the registry settings and clock scale, merge worker samples, then summarize each region for both
/// output formats.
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
