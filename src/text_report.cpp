#include <cyclemeter/report.h>

#include <algorithm>
#include <cstdio>
#include <iomanip>
#include <ostream>
#include <string>

namespace cyclemeter
{
namespace
{
constexpr int kLabelWidth = 24;
constexpr int kValueWidth = 11;

/// Format a fixed number of decimal places and group integer digits in threes to make large measurements
/// easier to scan.
std::string grouped(double value, int decimals = 0)
{
    char digits[64];
    std::snprintf(digits, sizeof(digits), "%.*f", decimals, value);
    std::string text = digits;

    const std::size_t decimal_point = text.find('.');
    const std::size_t integer_end = decimal_point == std::string::npos ? text.size() : decimal_point;
    for (std::size_t position = integer_end; position > 3; position -= 3)
        text.insert(position - 3, ",");
    return text;
}

/// Send integer counts through the same grouping routine with zero decimal places for consistent report
/// columns.
std::string grouped(std::uint64_t value) { return grouped(static_cast<double>(value)); }

/// Replace underscores in the event's public name with spaces for a human-readable label.
std::string label_of(HardwareEvent event)
{
    std::string label(name_of(event));
    std::replace(label.begin(), label.end(), '_', ' ');
    return label;
}

/// Describe the actual counter read path so a latency-only run is recognizable in the report header.
const char* describe(CounterAccess access)
{
    switch (access)
    {
        case CounterAccess::user_space:
            return "read in user space (RDPMC)";
        case CounterAccess::system_call:
            return "read with a system call";
        case CounterAccess::unavailable:
            break;
    }
    return "unavailable, latency only";
}

/// Which part of the thread's work the counters cover; nothing to say when there are no counters.
const char* describe_counted_modes(const Environment& environment)
{
    if (environment.counter_access == CounterAccess::unavailable)
        return "";
    if (!environment.kernel_events.empty())
        return environment.events.empty() ? ", kernel-only events requested"
                                          : ", separate user and kernel events requested";
    if (environment.kernel_mode_counted)
        return ", user and kernel mode";
    return environment.kernel_mode_requested ? ", user mode only (the kernel refused to count kernel mode)"
                                             : ", user mode";
}

/// Build one aligned row in the output stream. Its lifetime supplies the final newline even when a writer
/// returns early.
class Line
{
public:
    /// Start the row with a left-aligned label and switch to right alignment for the numeric fields.
    Line(std::ostream& out, const std::string& label)
        : m_out(out)
    {
        m_out << "    " << std::left << std::setw(kLabelWidth) << label << std::right;
    }
    /// Finish the row when its local builder goes out of scope, including paths with no data.
    ~Line() { m_out << '\n'; }

    /// Append a named value in a fixed-width column and return the row so callers can chain fields.
    Line& field(const char* name, const std::string& value)
    {
        m_out << "  " << name << ' ' << std::setw(kValueWidth) << value;
        return *this;
    }

    /// Append free-form context without forcing it into a numeric column and keep the row available for
    /// more fields.
    Line& note(const std::string& text)
    {
        m_out << "  " << text;
        return *this;
    }

private:
    std::ostream& m_out;
};

/// Print the range and percentiles or mark missing samples. Include exact-only diagnostics and the median
/// interval when available.
void write_distribution(std::ostream& out, const std::string& label, const DistributionSummary& summary)
{
    Line line(out, label);
    if (summary.samples == 0)
    {
        line.note("not measured");
        return;
    }
    line.field("min", grouped(summary.minimum))
        .field("median", grouped(summary.median))
        .field("p90", grouped(summary.p90))
        .field("p95", grouped(summary.p95))
        .field("p99", grouped(summary.p99))
        .field("p99.9", grouped(summary.p999))
        .field("p99.99", grouped(summary.p9999))
        .field("max", grouped(summary.maximum))
        .field("mean", grouped(summary.mean, 1));
    if (summary.percentiles_exact)
        line.note("(exact percentiles)")
            .note("MAD " + grouped(summary.mad, 2))
            .note("outliers " + grouped(summary.outliers));
    if (summary.samples >= 6)
        line.note("median 95% CI [" + grouped(summary.median_low, 2) + ", " +
                  grouped(summary.median_high, 2) + "]");
}

/// What an event means next to another one, such as misses as a share of all branches; empty when the
/// other event was not measured.
std::string relation_to_other_events(const RegionReport& region, const EventSummary& summary)
{
    // Divide the event mean by the related total mean and format the percentage only for a positive
    // denominator.
    const auto share_of = [&](HardwareEvent whole, const char* whole_name) -> std::string
    {
        const double total = region.event(whole).mean;
        return total > 0 ? grouped(100.0 * summary.range.mean / total, 2) + " % of " + whole_name : "";
    };

    switch (summary.event)
    {
        case HardwareEvent::ref_cycles:
            if (summary.range.samples == region.cycles.samples && summary.range.mean > 0)
                return grouped(region.cycles.mean / summary.range.mean, 3) + " cycles per reference cycle";
            return "";
        case HardwareEvent::instructions:
            return region.cycles.mean > 0 ? grouped(summary.range.mean / region.cycles.mean, 2) + " per cycle"
                                          : "";
        case HardwareEvent::branch_misses:
            return share_of(HardwareEvent::branches, "branches");
        case HardwareEvent::cache_misses:
            return share_of(HardwareEvent::cache_references, "cache references");
        default:
            return "";
    }
}

/// Print an event's range, identifying kernel-only rows and limiting derived ratios to regular events.
void write_event(std::ostream& out, const RegionReport& region, const EventSummary& summary,
                 bool kernel_only = false)
{
    Line line(out, (kernel_only ? "kernel " : "") + label_of(summary.event));
    if (summary.range.samples == 0)
    {
        line.note("not measured");
        return;
    }
    line.field("min", grouped(summary.range.minimum))
        .field("mean", grouped(summary.range.mean, 1))
        .field("max", grouped(summary.range.maximum));

    if (!kernel_only)
    {
        const std::string relation = relation_to_other_events(region, summary);
        if (!relation.empty())
            line.note(relation);
    }
}

/// Describe the clock, counter access and sampling policy before displaying numbers that depend on them.
void write_environment(std::ostream& out, const Environment& environment)
{
    out << "cyclemeter report\n";
    out << "    counters      " << describe(environment.counter_access) << describe_counted_modes(environment)
        << '\n';
    if (environment.measure_one_in > 1)
    {
        out << "    sampling      one execution in " << grouped(std::uint64_t{environment.measure_one_in})
            << " is measured, chosen at random\n";
    }
    out << "    threads       " << grouped(environment.measured_threads) << " measured";
    if (environment.threads_without_counters > 0)
    {
        out << ", " << grouped(environment.threads_without_counters)
            << " of them without hardware counters (latency only)";
    }
    out << '\n';
    out << "    timestamps    " << environment.timestamp_source;
    if (environment.nanoseconds_per_tick != 1.0)
        out << ", " << grouped(1000.0 / environment.nanoseconds_per_tick, 1) << " MHz";
    if (!environment.invariant_timestamps)
        out << " (not marked invariant by the processor)";
    out << '\n';
    // A cost of zero would read as a measurement, so name only the events that are being counted.
    const auto is_chosen = [&](HardwareEvent event)
    {
        return std::find(environment.events.begin(), environment.events.end(), event) !=
               environment.events.end();
    };
    out << "    compensated   " << grouped(environment.compensated_cost.latency_ns, 1) << " ns";
    if (is_chosen(HardwareEvent::cycles))
        out << ", " << grouped(environment.compensated_cost.cycles) << " cycles";
    if (is_chosen(HardwareEvent::instructions))
        out << ", " << grouped(environment.compensated_cost.instructions) << " instructions";
    for (HardwareEvent event : environment.kernel_events)
    {
        if (event == HardwareEvent::cycles)
            out << ", " << grouped(environment.compensated_cost.kernel_cycles) << " kernel cycles";
        if (event == HardwareEvent::instructions)
            out << ", " << grouped(environment.compensated_cost.kernel_instructions)
                << " kernel instructions";
    }
    out << " per measurement\n";
}

/// Group a region's quality, timing, counters and sample diagnostics so the reader can judge the reported
/// values together.
void write_region(std::ostream& out, const RegionReport& region, bool interrupted_samples_discarded)
{
    out << '\n' << region.name << '\n';
    {
        Line samples(out, "samples");
        samples.field("   ", grouped(region.latency_ns.samples));
        if (!region.operations_per_sample)
            samples.note("mixed or incomplete batches");
        else if (region.operations_per_sample > 1)
            samples.note(grouped(std::uint64_t{region.operations_per_sample}) + " operations per sample");
        if (region.interrupted_samples > 0)
        {
            samples.note("interrupted " + grouped(region.interrupted_samples) +
                         (interrupted_samples_discarded ? " (not in the statistics)" : " (included)"));
        }
        if (region.skipped_executions > 0)
            samples.note("skipped " + grouped(region.skipped_executions) + " (counted, not measured)");
    }
    out << "    quality       " << region.quality() << ", CPU migrations ";
    if (region.cpu_observations)
        out << region.cpu_migrations << " in " << region.cpu_observations << " observations\n";
    else
        out << "unavailable\n";
    if (region.benchmark)
    {
        const auto& b = *region.benchmark;
        Line line(out, "benchmark");
        line.note("warm-up windows " + std::to_string(b.warmup_windows))
            .note(b.warmup_stable ? "converged" : "limit reached");
        if (b.minimum_reliable_cycles != 0.0)
            line.note("empty cycles before/after " + grouped(b.before_cycles) + "/" + grouped(b.after_cycles))
                .note("minimum reliable cycles " + grouped(b.minimum_reliable_cycles));
        else
            line.note("cycle calibration unavailable");
    }
    if (region.counter_schedule_changes || region.instrument_disturbances || region.counter_read_failures ||
        region.counter_coverage_gaps || region.invalid_timestamps)
    {
        Line(out, "sample quality")
            .note("schedule changes " + grouped(region.counter_schedule_changes))
            .note("instrument disturbances " + grouped(region.instrument_disturbances))
            .note("counter read failures " + grouped(region.counter_read_failures))
            .note("counter coverage gaps " + grouped(region.counter_coverage_gaps))
            .note("invalid timestamps " + grouped(region.invalid_timestamps));
    }
    if (region.all_latency_ns.samples > region.latency_ns.samples)
        write_distribution(out, "all measured latency ns", region.all_latency_ns);
    if (region.latency_ns.samples == 0 && region.counter_eligible_samples == 0 &&
        region.kernel_events.empty())
        return;

    write_distribution(out, "latency ns", region.latency_ns);
    for (const EventSummary& summary : region.events)
    {
        if (summary.event == HardwareEvent::cycles)
            write_distribution(out, "cycles", region.cycles);
        else
            write_event(out, region, summary);
    }
    for (const EventSummary& summary : region.kernel_events)
    {
        if (summary.event == HardwareEvent::cycles)
            write_distribution(out, "kernel cycles", region.kernel_cycles);
        else
            write_event(out, region, summary, true);
    }
}
}  // namespace

/// Write the environment once followed by the region rows to present the supplied snapshot without taking
/// new measurements.
void write_text_report(std::ostream& out, const Report& report)
{
    const std::ios_base::fmtflags flags = out.flags();

    write_environment(out, report.environment);
    for (const RegionReport& region : report.regions)
        write_region(out, region, report.environment.interrupted_samples_discarded);

    out.flags(flags);
}
}  // namespace cyclemeter
