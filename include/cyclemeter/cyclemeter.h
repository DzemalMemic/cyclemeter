#pragma once

#include <array>
#include <cstddef>
#include <cstdint>
#include <memory>
#include <string_view>
#include <vector>

/// Measures what a block of code costs the processor: core cycles, retired instructions, branches and
/// wall-clock latency, read from the hardware counters of the thread that runs the block.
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

/// What a thread's hardware counters can count. Which of these exist depends on the processor and, in a
/// virtual machine, on the hypervisor; an event that cannot be counted is reported as not measured.
enum class HardwareEvent : std::uint8_t
{
    cycles,
    instructions,
    branches,
    branch_misses,
    cache_references,  ///< memory accesses that reached the last-level cache
    cache_misses,      ///< memory accesses the last-level cache could not serve
    l1_data_misses,
    l1_instruction_misses,
    data_tlb_misses,
    instruction_tlb_misses,
    frontend_stall_cycles,
    ref_cycles,  ///< reference cycles, independent of frequency scaling when supported
};

/// A thread counts at most this many events at once: processors have few counters, often six.
inline constexpr std::size_t kMaxHardwareEvents = 6;

/// What begin_measurement() notes for end_measurement(). Callers only pass it on.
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

/// Starts measuring on the calling thread. Measurements may be nested: a block does not pay for the
/// measurements made inside it, only for the code they measure.
[[nodiscard]] Measurement begin_measurement() noexcept;

/// Stops measuring and adds one sample to the region. It must run on the thread that began the measurement;
/// counters belong to a thread, so a pair split across two threads produces a meaningless sample.
void end_measurement(Region& region, const Measurement& begin) noexcept;

/// Measures from construction to the end of the enclosing scope.
class ScopedMeasurement
{
public:
    explicit ScopedMeasurement(Region& region) noexcept
        : m_region(region)
        , m_begin(begin_measurement())
    {
    }
    /// Overrides global sampling for this scope. The interval is tracked per thread and region.
    /// Changing it discards the previous gap. Zero throws std::invalid_argument.
    ScopedMeasurement(Region& region, std::uint32_t measure_one_in);

    ~ScopedMeasurement() { end_measurement(m_region, m_begin); }

    ScopedMeasurement(const ScopedMeasurement&) = delete;
    ScopedMeasurement& operator=(const ScopedMeasurement&) = delete;

private:
    Region& m_region;
    Measurement m_begin;
};

/// Single-thread recorder for a non-nested hot loop. Construct, use and destroy on one thread.
/// Each call publishes the previous sample before starting work. Flush before collecting a report.
/// The interval belongs to this recorder and is independent of global sampling.
class DeferredRecorder
{
public:
    DeferredRecorder(Region& region, std::uint32_t measure_one_in);
    ~DeferredRecorder();
    DeferredRecorder(const DeferredRecorder&) = delete;
    DeferredRecorder& operator=(const DeferredRecorder&) = delete;

    /// Execute once. True means selected for measurement, even if the sample is later discarded.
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

    void flush() noexcept;

private:
    struct State;
    std::unique_ptr<State> m_state;
    bool start();
    void finish(bool completed) noexcept;
};

struct Options
{
    /// A sample is interrupted when its counter schedule changes, the thread changes CPUs, or the instrument
    /// has to do one-time setup inside it (the first use of a region inside the block, a fork). Such a
    /// sample says little about the block, so it is counted but kept out of the statistics by default.
    /// Turn this off for blocks that sleep or wait on purpose; the statistics then include whatever
    /// interrupted the block.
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

    /// Measures one execution in this many and only counts the others, so that a block on a hot path can
    /// stay instrumented at a fraction of the cost. Which executions are measured is random, with this as
    /// the average distance, so that a regular call pattern cannot fall in step with the sampling. It may
    /// change at any time and takes effect at once.
    std::uint32_t measure_one_in = 1;

    /// Retain up to this many values per region and thread for exact percentiles. The merged region also
    /// has this limit. Zero uses histograms only. Set the limit before any thread starts measuring.
    std::uint32_t exact_samples_per_region = 0;

    /// Independent kernel-only events. They share the slot limit with events, and use a separate slot
    /// even when the same event is in both lists. Leave events empty for kernel-only measurements.
    /// This option and count_kernel_mode are mutually exclusive.
    std::vector<HardwareEvent> kernel_events;
};

/// Throws std::invalid_argument when the event list is too long or repeats an event or measure_one_in is
/// zero, and std::logic_error when events or kernel mode differ from what threads already measure.
void configure(const Options& options);

/// Forgets every sample recorded so far, on all threads; regions stay registered.
void reset();
}  // namespace cyclemeter

#if defined(CYCLEMETER_DISABLED)

#define CYCLEMETER_BEGIN(block) static_cast<void>(0)
#define CYCLEMETER_END(block) static_cast<void>(0)
#define CYCLEMETER_SCOPE(block) static_cast<void>(0)

#else

/// Starts measuring the block named `block`. Pair it with CYCLEMETER_END(block) in the same scope, and make
/// sure the end is reached: where the block can return or throw early, use CYCLEMETER_SCOPE instead.
#define CYCLEMETER_BEGIN(block)                                                            \
    static ::cyclemeter::Region& cyclemeter_region_##block = ::cyclemeter::region(#block); \
    const ::cyclemeter::Measurement cyclemeter_begin_##block = ::cyclemeter::begin_measurement()

#define CYCLEMETER_END(block) \
    ::cyclemeter::end_measurement(cyclemeter_region_##block, cyclemeter_begin_##block)

/// Measures from this line to the end of the enclosing scope.
#define CYCLEMETER_SCOPE(block)                                                            \
    static ::cyclemeter::Region& cyclemeter_region_##block = ::cyclemeter::region(#block); \
    const ::cyclemeter::ScopedMeasurement cyclemeter_scope_##block(cyclemeter_region_##block)

#endif
