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
class ThreadContext;

inline constexpr std::size_t kCalibrationRegionCount = 2;

/// How a thread reads its counters, what they cover and what a reading costs.
struct InstrumentProfile
{
    CounterAccess counter_access = CounterAccess::unavailable;
    bool counts_kernel = false;
    InstrumentCost cost;
};

struct RegionTotals
{
    std::string name;
    std::unique_ptr<RegionSamples> samples;  // never null
};

struct ThreadCounts
{
    std::uint64_t measured = 0;
    std::uint64_t without_counters = 0;
};

/// The process-wide directory of regions and of the threads that measure them.
class Registry
{
public:
    static Registry& instance() noexcept;

    Region& region(std::string_view name);

    /// Hidden regions that threads use to measure the instrument itself: an empty block, and a block that
    /// contains nothing but other measurements.
    Region& calibration_region() noexcept { return m_regions[0]; }
    Region& enclosing_calibration_region() noexcept { return m_regions[1]; }

    /// Chooses what threads count. Every thread must count the same, because their samples are added up
    /// slot by slot: throws std::logic_error when a thread already measures with a different choice.
    void choose_counting(const CountingChoice& choice);

    /// The choice, for a thread about to start measuring. From this call on it is final.
    CountingChoice counting_for_measuring_thread();
    CountingChoice counting();

    void attach(ThreadContext& thread);

    /// Keeps the samples of a thread that is about to finish.
    void detach(ThreadContext& thread) noexcept;

    /// Held while a per-thread sample table changes shape and while another thread reads one.
    std::unique_lock<std::mutex> lock() { return std::unique_lock<std::mutex>(m_mutex); }

    /// Samples of all threads, finished or not, for every user-visible region in registration order.
    std::vector<RegionTotals> merged_samples(std::vector<WorkerCounterReport>& workers);

    /// Starts a new generation of samples. Running threads notice on their next sample and clear their own
    /// tables; until then their old samples are simply not counted.
    void forget_samples();
    std::uint64_t samples_generation() const noexcept
    {
        return m_samples_generation.load(std::memory_order_relaxed);
    }

    /// The profile of the first thread that measured anything; threads on one machine rarely differ.
    std::optional<InstrumentProfile> instrument_profile();

    /// How many threads have measured since the process started, and how many of them are without counters.
    ThreadCounts thread_counts();

    void discard_interrupted_samples(bool discard) noexcept
    {
        m_discards_interrupted.store(discard, std::memory_order_relaxed);
    }
    bool discards_interrupted_samples() const noexcept
    {
        return m_discards_interrupted.load(std::memory_order_relaxed);
    }

    /// Threads measure one execution in this many.
    void measure_one_in(std::uint32_t executions) noexcept
    {
        m_measure_one_in.store(executions, std::memory_order_relaxed);
    }
    std::uint32_t measure_one_in() const noexcept { return m_measure_one_in.load(std::memory_order_relaxed); }
    const std::atomic<std::uint32_t>& measure_one_in_source() const noexcept { return m_measure_one_in; }

    const TimestampClock& clock() const noexcept { return m_clock; }

private:
    Registry();

    // fork() copies only the calling thread into the child. The lock is held across the fork so that the
    // child never inherits it from a thread that does not exist there.
    static void lock_before_fork() noexcept;
    static void unlock_in_parent_after_fork() noexcept;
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
