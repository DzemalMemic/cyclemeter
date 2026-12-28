#pragma once

#include <array>
#include <cstddef>
#include <cstdint>
#include <memory>
#include <string_view>
#include <vector>

/// Measure elapsed time on the calling thread and, where available, its hardware events.
/// The clock includes waiting. Counters cover execution in the selected counting scope.
///
///     CYCLEMETER_BEGIN(message_validation);
///     validate(message);
///     CYCLEMETER_END(message_validation);
///
///     cyclemeter::write_text_report(std::cout, cyclemeter::collect_report());   // <cyclemeter/report.h>
namespace cyclemeter
{
/// A named block of code. Samples from every thread accumulate under the same region.
class Region;

/// Returns the region with this name, creating it on first use. Thread-safe, but not free: look a region up
/// once and keep the reference, as the macros below do.
Region& region(std::string_view name);

/// Initialize the calling thread's counters and reserve this region's sample storage before a hot loop.
/// Call after configure() and outside timed blocks on each measuring thread. Like first measurement,
/// this fixes counter options. Repeated calls preserve samples and do not consume sampling decisions.
void prepare_region(Region& region) noexcept;

/// What a thread's hardware counters can count. Which of these exist depends on the processor and, in a
/// virtual machine, on the hypervisor; an event that cannot be counted is reported as not measured.
enum class HardwareEvent : std::uint8_t
{
    cycles,
    instructions,
    branches,
    branch_misses,
    cache_references,        ///< Linux generic cache references. The PMU determines the cache events.
    cache_misses,            ///< Linux generic cache misses. Check coverage before computing a rate.
    l1_data_misses,          ///< First-level data cache read misses.
    l1_instruction_misses,   ///< First-level instruction cache read misses.
    data_tlb_misses,         ///< Data address translation read misses.
    instruction_tlb_misses,  ///< Instruction address translation read misses.
    frontend_stall_cycles,   ///< Cycles attributed to front-end stalls by the PMU.
    ref_cycles,              ///< reference cycles, independent of frequency scaling when supported
};

/// A thread counts at most this many events at once: processors have few counters, often six.
inline constexpr std::size_t kMaxHardwareEvents = 6;

/// Entry snapshot for one invocation. Pass it unchanged to end_measurement() exactly once.
/// The clock, counter slots, CPU and scheduling metadata describe the entry boundary.
/// Nesting totals let the enclosing scope remove instrument work while keeping the inner user code.
struct Measurement
{
    std::uint64_t timestamp;
    std::array<std::uint64_t, kMaxHardwareEvents> counters;
    std::uint64_t entry_timestamp;
    std::uint64_t instrument_ticks;
    std::uint32_t completed_measurements;
    std::uint32_t skipped_measurements;
    std::uint32_t disturbances;
    std::uint32_t schedule_sequence;
    std::uint64_t counter_time_gap;
    bool has_counters;
    bool counter_read_failed;
    bool is_enclosed;
    bool is_skipped;
    int start_cpu;
};

/// Start a measurement on this thread. The caller still executes the block when sampling skips it.
/// Nested regions are inclusive. Compensation estimates the overhead of the inner measurements.
[[nodiscard]] Measurement begin_measurement() noexcept;

/// Stops measuring and adds one sample to the region. It must run on the thread that began the measurement;
/// counters belong to a thread, so a pair split across two threads produces a meaningless sample.
void end_measurement(Region& region, const Measurement& begin) noexcept;

/// Measures from construction to the end of the enclosing scope.
/// Close the region on scope exit, including early returns and exception unwinding.
/// Measured work up to an exception can enter the ordinary statistics. There is no success flag.
class ScopedMeasurement
{
public:
    /// Save the region and start a globally sampled observation. Destruction will close it on this thread.
    explicit ScopedMeasurement(Region& region) noexcept
        : m_region(region)
        , m_begin(begin_measurement())
    {
    }
    /// Overrides global sampling for this scope. The interval is tracked per thread and region.
    /// Changing it discards the previous gap. Zero throws std::invalid_argument.
    ScopedMeasurement(Region& region, std::uint32_t measure_one_in);

    /// Finish with the saved entry state even on an early return or exception, so nested accounting stays
    /// balanced.
    ~ScopedMeasurement() { end_measurement(m_region, m_begin); }

    /// Forbid copying because two destructors would close the same starting measurement twice.
    ScopedMeasurement(const ScopedMeasurement&) = delete;
    /// Keep the original region and entry state paired for the entire lifetime of the guard.
    ScopedMeasurement& operator=(const ScopedMeasurement&) = delete;

private:
    Region& m_region;
    Measurement m_begin;
};

/// Single-thread recorder for a non-nested hot loop. Construct, use and destroy on one thread.
/// By default the next call publishes the previous sample. Flush before collecting a report.
/// The interval belongs to this recorder and is independent of global sampling.
class DeferredRecorder
{
public:
    /// Both overloads require a positive interval and capacity (one by default).
    /// Invalid sizes throw std::invalid_argument. Construction during thread teardown can throw
    /// std::logic_error if the measuring context has already been destroyed.
    DeferredRecorder(Region& region, std::uint32_t measure_one_in);
    /// Buffer up to capacity selected samples. The next call after filling the buffer
    /// publishes only its oldest entry. Explicit flush and destruction publish all pending entries.
    DeferredRecorder(Region& region, std::uint32_t measure_one_in, std::size_t capacity);
    /// Flush on the owning thread before freeing the queue so the final selected calls can appear in
    /// reports.
    ~DeferredRecorder();
    /// Prevent two recorders from claiming the same worker and pending queue.
    DeferredRecorder(const DeferredRecorder&) = delete;
    /// Keep each recorder bound to its original worker and region until the last pending entry is drained.
    DeferredRecorder& operator=(const DeferredRecorder&) = delete;

    /// Execute once and return whether this invocation was selected, before publication or filtering.
    /// A different thread or an open measurement causes std::logic_error before the operation runs.
    /// A selected operation that throws queues an incomplete sample and propagates the exception.
    template <typename Operation>
    bool measure(Operation&& operation)
    {
        const bool selected = start();
        try
        {
            operation();
        }
        catch (...)
        {
            if (selected)
                finish(false);
            throw;
        }
        if (selected)
            finish(true);
        return selected;
    }

    /// Publish pending samples on the owner. A different thread cannot drain this queue.
    /// Entries from a previous reset generation are dropped.
    void flush() noexcept;

private:
    /// Hide the owner, sampling and pending queue details behind the recorder's exclusive pointer to keep
    /// the public header independent of runtime internals.
    struct State;
    std::unique_ptr<State> m_state;
    /// Publish up to the requested number of oldest entries after dropping any from an earlier generation.
    void drain(std::size_t limit) noexcept;
    /// Check ownership and nesting, make room in the queue, then decide whether the next callback needs
    /// boundary readings.
    bool start();
    /// End the selected window and queue its sample with the current filtering policy for later
    /// publication.
    void finish(bool completed) noexcept;
};

/// Configure process-wide recording. Workers share the slot layout and exact capacity so their
/// distributions can be merged.
struct Options
{
    /// Exclude samples with a changed schedule sequence, observed CPU migration or instrument
    /// disturbance. Their valid times still enter all_latency_ns. Turning this off retains interrupted
    /// samples but cannot restore missing counter values or make incomplete batches valid.
    bool discard_interrupted_samples = true;

    /// The events every measuring thread counts: at most kMaxHardwareEvents, none of them twice. Cycles are
    /// reported with percentiles, every other event with minimum, mean and maximum. Fewer events make each
    /// measurement cheaper. The choice is final once any thread has measured.
    std::vector<HardwareEvent> events = {HardwareEvent::cycles, HardwareEvent::instructions,
                                         HardwareEvent::branches, HardwareEvent::branch_misses};

    /// Also counts what the kernel does for the thread while a block runs: system calls, page faults,
    /// interrupt handlers. Latency always includes that time; with this option the events do too. Counting
    /// the kernel takes a privilege (perf_event_paranoid of 1 or less, or CAP_PERFMON). Where the kernel
    /// refuses, threads count user mode only and the report says so. The choice is final once any thread
    /// has measured.
    bool count_kernel_mode = false;

    /// Select about one in N ordinary calls using a randomized gap shared across regions on each
    /// thread. Other calls increment RegionReport::skipped_executions. The next ordinary begin
    /// picks up a new interval. Region overrides and deferred recorders have separate countdowns.
    std::uint32_t measure_one_in = 1;

    /// Retain up to this many values per region and thread for exact percentiles. The merged region also
    /// has this limit. Zero uses histograms only. Set the limit before any thread starts measuring.
    std::uint32_t exact_samples_per_region = 0;

    /// Independent kernel-only events. They share the slot limit with events, and use a separate slot
    /// even when the same event is in both lists. Leave events empty for kernel-only measurements.
    /// This option and count_kernel_mode are mutually exclusive.
    std::vector<HardwareEvent> kernel_events;
};

/// Apply a complete set of options. Zero sampling interval, repeated events within one scope,
/// more than six slots or combined and separate kernel counting together throw std::invalid_argument.
/// After the first worker initializes, changing event order, counting scope or exact capacity throws
/// std::logic_error. Sampling and interruption filtering remain configurable.
void configure(const Options& options);

/// Start a new sample generation. Keep names and configuration. Workers clear their own tables
/// lazily and drop older deferred entries. An open ordinary scope can finish in the new generation.
/// For a clean phase boundary, finish work and synchronize workers before resetting.
void reset();
}  // namespace cyclemeter

#if defined(CYCLEMETER_DISABLED)

/// Remove the opening marker in disabled builds so it performs no lookup or counter read.
#define CYCLEMETER_BEGIN(block) static_cast<void>(0)
/// Match a disabled opening marker without recording an observation.
#define CYCLEMETER_END(block) static_cast<void>(0)
/// Omit the scope guard entirely so disabled instrumentation adds no destructor work.
#define CYCLEMETER_SCOPE(block) static_cast<void>(0)

#else

/// Starts measuring the block named `block`. Pair it with CYCLEMETER_END(block) in the same scope, and make
/// sure the end is reached: where the block can return or throw early, use CYCLEMETER_SCOPE instead.
#define CYCLEMETER_BEGIN(block)                                                            \
    static ::cyclemeter::Region& cyclemeter_region_##block = ::cyclemeter::region(#block); \
    const ::cyclemeter::Measurement cyclemeter_begin_##block = ::cyclemeter::begin_measurement()

/// Pass the cached region and matching entry snapshot to the current thread for correction and publication.
#define CYCLEMETER_END(block) \
    ::cyclemeter::end_measurement(cyclemeter_region_##block, cyclemeter_begin_##block)

/// Measure to the end of this scope, including destruction of locals declared after the guard.
#define CYCLEMETER_SCOPE(block)                                                            \
    static ::cyclemeter::Region& cyclemeter_region_##block = ::cyclemeter::region(#block); \
    const ::cyclemeter::ScopedMeasurement cyclemeter_scope_##block(cyclemeter_region_##block)

#endif
