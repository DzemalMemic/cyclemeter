#pragma once

#include <cyclemeter/cyclemeter.h>

#include <cstdint>
#include <iosfwd>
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
};

struct EventSummary
{
    HardwareEvent event = HardwareEvent::cycles;
    RangeSummary range;
};

struct RegionReport
{
    /// The statistics of one event. They have no samples when the event was not chosen in Options::events or
    /// cannot be counted on this machine.
    RangeSummary event(HardwareEvent wanted) const noexcept;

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
};

/// What one begin/end pair costs by itself. It is measured once per thread and subtracted from every sample.
struct InstrumentCostSummary
{
    double latency_ns = 0;
    std::uint64_t cycles = 0;
    std::uint64_t instructions = 0;
};

struct WorkerEventReport
{
    HardwareEvent event;
    std::uint64_t samples;
    bool available;
};

/// Counter availability on one measuring thread, at report collection or thread exit.
struct WorkerCounterReport
{
    std::uint64_t worker_id = 0;  ///< unique within this process
    CounterAccess counter_access = CounterAccess::unavailable;
    bool kernel_mode_counted = false;
    std::vector<WorkerEventReport> events;
    std::uint64_t latency_samples = 0;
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
};

struct Report
{
    Environment environment;
    std::vector<RegionReport> regions;
};

/// Combines the samples of every thread, including threads that have already finished. Threads may keep
/// recording meanwhile; a sample that arrives during the call is either in the report or not.
Report collect_report();

void write_text_report(std::ostream& out, const Report& report);
void write_json_report(std::ostream& out, const Report& report);
}  // namespace cyclemeter
