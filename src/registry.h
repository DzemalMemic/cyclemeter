#pragma once

#include "event_list.h"
#include "region.h"
#include "region_samples.h"
#include "sample.h"
#include "timestamp_clock.h"

#include <cyclemeter/report.h>

#include <atomic>
#include <cstdint>
#include <deque>
#include <memory>
#include <mutex>
#include <optional>
#include <string>
#include <string_view>
#include <unordered_map>
#include <vector>

namespace cyclemeter::detail
{
/// Refer to attached worker contexts by address so the registry can track them without including their full
/// definition here.
class ThreadContext;

/// How a thread reads its counters, what they cover and what a reading costs.
struct InstrumentProfile
{
    CounterAccess counter_access = CounterAccess::unavailable;
    bool counts_kernel = false;
    InstrumentCost cost;
};

/// Associate a user-visible region label with an owned table of merged measurements, independent of live
/// worker lifetimes.
struct RegionTotals
{
    std::string name;
    std::unique_ptr<RegionSamples> samples;  // never null
};

/// Accumulate measured workers and workers without counters so thread exit does not erase process-level
/// coverage information.
struct ThreadCounts
{
    std::uint64_t measured = 0;
    std::uint64_t without_counters = 0;
};

/// The process-wide directory of regions and of the threads that measure them.
class Registry
{
public:
    /// Return the process-wide registry whose lifetime extends through worker and static object
    /// destruction.
    static Registry& instance() noexcept;

    /// Return a stable entry for this label, creating its permanent slot only on the first lookup.
    Region& region(std::string_view name);

    /// Hidden regions that threads use to measure the instrument itself: an empty block, and a block that
    /// contains nothing but other measurements.
    Region& calibration_region() noexcept { return m_regions[0]; }
    /// Use a second hidden region to isolate the overhead of nested measured and skipped pairs from
    /// empty-block calibration.
    Region& enclosing_calibration_region() noexcept { return m_regions[1]; }

    /// Chooses what threads count. Every thread must count the same, because their samples are added up
    /// slot by slot: throws std::logic_error when a thread already measures with a different choice.
    void choose_counting(const CountingChoice& choice);

    /// The choice, for a thread about to start measuring. From this call on it is final.
    CountingChoice counting_for_measuring_thread();
    /// Copy the counting policy for reporting without committing a new worker to that layout.
    CountingChoice counting();

    /// Register a calibrated context and assign the worker identity used for per-thread diagnostics.
    void attach(ThreadContext& thread);

    /// Keeps the samples of a thread that is about to finish.
    void detach(ThreadContext& thread) noexcept;

    /// Protect registration, worker membership, the counting choice and sample tables during growth or
    /// traversal. Ordinary writes to existing slots use the worker's single-writer protocol.
    std::unique_lock<std::mutex> lock() { return std::unique_lock<std::mutex>(m_mutex); }

    /// Samples of all threads, finished or not, for every user-visible region in registration order.
    std::vector<RegionTotals> merged_samples(std::vector<WorkerCounterReport>& workers);

    /// Starts a new generation of samples. Running threads notice on their next sample and clear their own
    /// tables; until then their old samples are simply not counted.
    void forget_samples();
    /// Read the current reset generation so workers and collectors can reject tables from earlier phases.
    std::uint64_t samples_generation() const noexcept
    {
        return m_samples_generation.load(std::memory_order_relaxed);
    }

    /// The profile of the first thread that measured anything; threads on one machine rarely differ.
    std::optional<InstrumentProfile> instrument_profile();

    /// How many threads have measured since the process started, and how many of them are without counters.
    ThreadCounts thread_counts();

    /// Publish the new interruption filter without reallocating any worker's event slots.
    void discard_interrupted_samples(bool discard) noexcept
    {
        m_discards_interrupted.store(discard, std::memory_order_relaxed);
    }
    /// Read the current filter when recording or queueing an observation so later changes do not reclassify
    /// it.
    bool discards_interrupted_samples() const noexcept
    {
        return m_discards_interrupted.load(std::memory_order_relaxed);
    }

    /// Set the global sampling interval. A value of one selects every execution unless a local policy
    /// overrides it.
    void measure_one_in(std::uint32_t executions) noexcept
    {
        m_measure_one_in.store(executions, std::memory_order_relaxed);
    }
    /// Read the configured average sampling interval for the environment summary.
    std::uint32_t measure_one_in() const noexcept { return m_measure_one_in.load(std::memory_order_relaxed); }
    /// Expose the interval's atomic source so calibration can temporarily substitute an always-measure
    /// setting.
    const std::atomic<std::uint32_t>& measure_one_in_source() const noexcept { return m_measure_one_in; }

    /// Share the process clock's calibration origin across report collections for timestamp conversion.
    const TimestampClock& clock() const noexcept { return m_clock; }

private:
    /// Initialize the hidden calibration regions and the process lifecycle hooks before serving the first
    /// caller.
    Registry();

    // fork() copies only the calling thread into the child. The lock is held across the fork so that the
    // child never inherits it from a thread that does not exist there.
    static void lock_before_fork() noexcept;
    /// Unlock the unchanged parent registry so other workers can resume after fork.
    static void unlock_in_parent_after_fork() noexcept;
    /// Rebuild child worker membership and counter ownership to exclude the parent's samples from the
    /// child's reports.
    static void continue_in_forked_child() noexcept;

    std::mutex m_mutex;
    std::deque<Region> m_regions;  // a deque never moves its elements, so references stay valid
    std::unordered_map<std::string_view, Region*> m_region_by_name;
    CountingChoice m_counting;
    bool m_counting_is_final = false;
    std::vector<ThreadContext*> m_threads;
    ThreadCounts m_finished_threads;
    std::uint64_t m_next_worker_id = 1;
    std::vector<WorkerCounterReport> m_finished_worker_counters;
    SamplesByRegion m_samples_of_finished_threads;
    std::optional<InstrumentProfile> m_instrument_profile;
    std::atomic<std::uint64_t> m_samples_generation{0};
    std::atomic<std::uint32_t> m_measure_one_in{1};
    std::atomic<bool> m_discards_interrupted{true};
    TimestampClock m_clock;
};
}  // namespace cyclemeter::detail
