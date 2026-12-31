#pragma once

#include <cyclemeter/cyclemeter.h>

#include <chrono>
#include <cstdint>
#include <iosfwd>
#include <optional>
#include <string>
#include <string_view>
#include <vector>

namespace cyclemeter
{
/// Distinguish user-space reads, system calls and unavailable counters so the report can identify the
/// measurement path independently of event values.
enum class CounterAccess
{
    unavailable,  ///< the kernel offers no counters here; only latency is measured
    system_call,  ///< one read() per reading
    user_space,   ///< RDPMC, without entering the kernel
};

/// The name of an event in reports: "cycles", "branch_misses", "data_tlb_misses", ...
std::string_view name_of(HardwareEvent event) noexcept;

/// All values use the event's unit per measured block or batch. Check samples before using a value.
/// Zero samples means no readings. A positive sample count with mean zero is a measured result.
struct RangeSummary
{
    std::uint64_t samples = 0;
    double minimum = 0;
    double mean = 0;
    double maximum = 0;
};

/// Values are in nanoseconds for latency and counts for cycles. Exact percentiles use one-based
/// rank ceil(p * samples), so the median of an even population is its lower middle value.
/// If any values do not fit, percentiles use the histogram of the full population.
struct DistributionSummary
{
    std::uint64_t samples = 0;
    double minimum = 0;
    double mean = 0;
    double median = 0;
    double p90 = 0;
    double p99 = 0;
    double maximum = 0;
    bool percentiles_exact = false;
    /// Median absolute deviation and flagged observations, available with exact percentiles.
    double mad = 0;
    std::uint64_t outliers = 0;
    /// Conservative 95% median interval for independent samples, available from six observations.
    double median_low = 0;
    double median_high = 0;
    /// p50 is median. The upper tail can coincide with maximum on small populations.
    double p95 = 0;
    double p999 = 0;
    double p9999 = 0;
};

/// Pair the event identifier with its measured range so clients can look up counts without relying on slot
/// order.
struct EventSummary
{
    HardwareEvent event = HardwareEvent::cycles;
    RangeSummary range;
};

/// Residual empty-batch cost after normal compensation. Only set by benchmark callers.
struct BenchmarkDiagnostics
{
    unsigned warmup_windows = 0;
    bool warmup_stable = false;
    double before_cycles = 0;
    double after_cycles = 0;
    double minimum_reliable_cycles = 0;

    /// Set minimum_reliable_cycles to 20 * max(1, before.p90, after.p90) for a 5% overhead budget. If
    /// either window has fewer than 100 samples, set the threshold to zero.
    void calibrate(const DistributionSummary& before, const DistributionSummary& after);
};

/// Pool one named region across workers and retain exclusion counts so readers can distinguish missing
/// readings from measured zeros.
struct RegionReport
{
    /// The statistics of one event. They have no samples when the event was not chosen in Options::events or
    /// cannot be counted on this machine.
    RangeSummary event(HardwareEvent wanted) const noexcept;
    /// Search the separate kernel-only ranges for this event. A zero sample count means no usable readings
    /// in that scope.
    RangeSummary kernel_event(HardwareEvent wanted) const noexcept;

    /// Classify the region by the first failed completeness, resolution or stability check to help diagnose
    /// repeated workloads. This diagnostic gives no statistical confidence level.
    std::string_view quality() const noexcept;

    std::string name;

    /// Samples that were interrupted, see Options::discard_interrupted_samples. They are part of the
    /// statistics below only when that option is off.
    std::uint64_t interrupted_samples = 0;

    /// Executions that were counted but not measured, see Options::measure_one_in.
    std::uint64_t skipped_executions = 0;

    DistributionSummary latency_ns;

    /// Cycles with percentiles; without samples when cycles are not among the chosen events.
    DistributionSummary cycles;

    /// Every chosen event, cycles included, in the order of Options::events.
    std::vector<EventSummary> events;

    /// Valid times before exclusion, including interrupted and incomplete samples.
    /// Skipped calls and backward timestamps contribute to neither latency distribution.
    DistributionSummary all_latency_ns;

    /// A sample can contribute to more than one reason.
    std::uint64_t counter_schedule_changes = 0;
    std::uint64_t instrument_disturbances = 0;
    std::uint64_t counter_read_failures = 0;
    std::uint64_t counter_coverage_gaps = 0;
    std::uint64_t invalid_timestamps = 0;

    /// Denominator for each event's coverage. An accepted execution can lack a valid time,
    /// counter values, or both. Add discarded_samples to count published measurement attempts.
    std::uint64_t counter_eligible_samples = 0;
    DistributionSummary kernel_cycles;
    std::vector<EventSummary> kernel_events;
    /// Actual exclusions, counting each sample once even if several reasons apply.
    std::uint64_t discarded_samples = 0;
    /// Operations in one measured batch, or zero for mixed or incomplete batches. Values remain per batch.
    std::uint32_t operations_per_sample = 1;
    std::uint64_t cpu_migrations = 0;
    std::uint64_t cpu_observations = 0;
    std::optional<BenchmarkDiagnostics> benchmark = std::nullopt;
};

/// Selected fields from the first worker's empty-pair calibration. Each worker applies its own
/// estimates before aggregation. The caller should not subtract these values again.
struct InstrumentCostSummary
{
    double latency_ns = 0;
    std::uint64_t cycles = 0;
    std::uint64_t instructions = 0;
    std::uint64_t kernel_cycles = 0;
    std::uint64_t kernel_instructions = 0;
};

/// Keep the accumulated sample count separate from current availability. A worker can lose access after
/// recording valid data.
struct WorkerEventReport
{
    HardwareEvent event;
    std::uint64_t samples;
    bool available;
};

/// Attribute eligible calls and actual event counts to one worker and region so low coverage cannot hide in
/// a process total.
struct WorkerRegionReport
{
    std::string name;
    std::uint64_t counter_eligible_samples = 0;
    std::vector<WorkerEventReport> events;
    std::vector<WorkerEventReport> kernel_events;
};

/// Counter availability on one measuring thread, at report collection or thread exit.
struct WorkerCounterReport
{
    std::uint64_t worker_id = 0;  ///< unique within this process
    CounterAccess counter_access = CounterAccess::unavailable;
    bool kernel_mode_counted = false;
    std::vector<WorkerEventReport> events;
    std::uint64_t latency_samples = 0;
    std::vector<WorkerEventReport> kernel_events;
    std::vector<WorkerRegionReport> regions;
};

/// The scalar access, scope and compensated cost describe the first measuring thread.
struct Environment
{
    CounterAccess counter_access = CounterAccess::unavailable;

    /// Whether Options::count_kernel_mode was chosen, and whether the counters really cover the kernel.
    bool kernel_mode_requested = false;
    bool kernel_mode_counted = false;

    std::vector<HardwareEvent> events;

    /// Options::measure_one_in at the time of the report.
    std::uint32_t measure_one_in = 1;

    std::string timestamp_source;
    double nanoseconds_per_tick = 1;

    /// False when the processor does not promise one tick rate on all cores and in all power states.
    /// Latency is then only as good as that counter happens to be on this machine.
    bool invariant_timestamps = true;

    bool interrupted_samples_discarded = true;
    InstrumentCostSummary compensated_cost;

    /// Threads that have measured since the process started, finished ones included, and how many of them
    /// are without counters now (or were when they finished), because they could not open them or lost
    /// them. Samples taken without counters carry latency only, so regions those threads ran show fewer
    /// samples for the events than for latency.
    std::uint64_t measured_threads = 0;
    std::uint64_t threads_without_counters = 0;

    /// Maximum exact values per region and distribution on each worker and again after merging.
    /// Zero selects histograms only. Check percentiles_exact on each reported distribution.
    std::uint32_t exact_samples_per_region = 0;
    /// Live measuring threads and threads that finished since the last reset.
    std::vector<WorkerCounterReport> worker_counters;
    std::vector<HardwareEvent> kernel_events;
};

/// Own one environment description and the merged region summaries so both writers can render the same
/// collection.
struct Report
{
    Environment environment;
    std::vector<RegionReport> regions;
};

/// Takes a consistent snapshot of each thread's region and merges the results, including finished threads.
/// Threads may keep recording. The snapshots need not describe the same instant across threads or regions.
Report collect_report();

/// Poll from one telemetry thread. Returns cumulative snapshots at most once
/// per interval, starting with the first poll. No background worker or implicit reset.
class PeriodicReporter
{
public:
    using Clock = std::chrono::steady_clock;
    /// A nonpositive interval throws std::invalid_argument.
    explicit PeriodicReporter(Clock::duration interval);
    /// Returns nullopt before the next deadline or if that deadline would overflow.
    /// A late poll collects once and starts the next interval at now.
    std::optional<Report> poll(Clock::time_point now = Clock::now());

private:
    Clock::duration m_interval;
    std::optional<Clock::time_point> m_last;
};

/// Render a previously collected snapshot. Neither writer polls workers or flushes recorders.
void write_text_report(std::ostream& out, const Report& report);
/// Serialize this snapshot as one schema version 2 JSON document. Use a separate stream for diagnostics
/// read by humans.
void write_json_report(std::ostream& out, const Report& report);
}  // namespace cyclemeter
