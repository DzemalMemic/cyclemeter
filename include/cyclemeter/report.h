#pragma once

#include <cyclemeter/cyclemeter.h>

#include <cstdint>
#include <iosfwd>
#include <optional>
#include <string>
#include <string_view>
#include <vector>

namespace cyclemeter
{
/// How a thread reads its hardware counters.
enum class CounterAccess
{
    unavailable,  ///< the kernel offers no counters here; only latency is measured
    system_call,  ///< one read() per reading
    user_space,   ///< RDPMC, without entering the kernel
};

/// The name of an event in reports: "cycles", "branch_misses", "data_tlb_misses", ...
std::string_view name_of(HardwareEvent event) noexcept;

struct RangeSummary
{
    std::uint64_t samples = 0;
    double minimum = 0;
    double mean = 0;
    double maximum = 0;
};

/// Percentiles use all retained values when they fit, otherwise a histogram with 32 buckets per octave.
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
};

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

    void calibrate(const DistributionSummary& before, const DistributionSummary& after);
};

struct RegionReport
{
    /// The statistics of one event. They have no samples when the event was not chosen in Options::events or
    /// cannot be counted on this machine.
    RangeSummary event(HardwareEvent wanted) const noexcept;
    RangeSummary kernel_event(HardwareEvent wanted) const noexcept;

    /// A diagnostic for repeatable workloads, not a confidence level or a guarantee of accuracy.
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

    /// Latency of all measured executions, including those excluded by the interrupt filter.
    DistributionSummary all_latency_ns;

    /// A sample can contribute to more than one reason.
    std::uint64_t counter_schedule_changes = 0;
    std::uint64_t instrument_disturbances = 0;
    std::uint64_t counter_read_failures = 0;
    std::uint64_t counter_coverage_gaps = 0;
    std::uint64_t invalid_timestamps = 0;

    /// Executions admitted by the interrupt filter, including those with unavailable counters or timestamps.
    std::uint64_t counter_eligible_samples = 0;
    DistributionSummary kernel_cycles;
    std::vector<EventSummary> kernel_events;
    std::uint64_t discarded_samples = 0;
    /// Operations in one measured batch, or zero for mixed or incomplete batches. Values remain per batch.
    std::uint32_t operations_per_sample = 1;
    std::uint64_t cpu_migrations = 0;
    std::uint64_t cpu_observations = 0;
    std::optional<BenchmarkDiagnostics> benchmark = std::nullopt;
};

/// What one begin/end pair costs by itself. It is measured once per thread and subtracted from every sample.
struct InstrumentCostSummary
{
    double latency_ns = 0;
    std::uint64_t cycles = 0;
    std::uint64_t instructions = 0;
    std::uint64_t kernel_cycles = 0;
    std::uint64_t kernel_instructions = 0;
};

struct WorkerEventReport
{
    HardwareEvent event;
    std::uint64_t samples;
    bool available;
};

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

    std::uint32_t exact_samples_per_region = 0;
    /// Live measuring threads and threads that finished since the last reset.
    std::vector<WorkerCounterReport> worker_counters;
    std::vector<HardwareEvent> kernel_events;
};

struct Report
{
    Environment environment;
    std::vector<RegionReport> regions;
};

/// Takes a consistent snapshot of each thread's region and merges the results, including finished threads.
/// Threads may keep recording. The snapshots need not describe the same instant across threads or regions.
Report collect_report();

void write_text_report(std::ostream& out, const Report& report);
void write_json_report(std::ostream& out, const Report& report);
}  // namespace cyclemeter
