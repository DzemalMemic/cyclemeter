#pragma once

#include "capture.h"
#include "counter_group.h"
#include "platform.h"
#include "region.h"
#include "region_samples.h"
#include "registry.h"
#include "sample.h"
#include "timestamp.h"

#include <atomic>
#include <cstdint>

namespace cyclemeter::detail
{
/// A skipped begin/end pair costs too little to calibrate alone, so this many are calibrated together.
inline constexpr std::uint32_t kCalibratedSkippedPairs = 64;

/// What one thread needs to measure: its counters, the cost of reading them, and its own sample tables, so
/// that recording a sample never touches memory another thread writes to.
class ThreadContext
{
public:
    /// The calling thread's context, created on first use. Null once the thread has destroyed its context
    /// on the way out: thread-local destructors that run after that point can no longer be measured.
    static ThreadContext* current() noexcept
    {
        ThreadContext* context = t_current;
        return context != nullptr ? context : create_for_calling_thread();
    }

    /// The calling thread's context if it has one; never creates it.
    static ThreadContext* of_calling_thread() noexcept { return t_current; }

    /// Construct this worker from the registry's fixed event layout and current sample generation.
    ThreadContext();
    /// Retire the thread-local context and retain its current-generation statistics when the worker exits.
    ~ThreadContext();

    /// Prohibit copying because only the registered owner may publish to this worker's tables.
    ThreadContext(const ThreadContext&) = delete;
    /// Keep the registered worker identity and counter ownership fixed for the lifetime of this thread.
    ThreadContext& operator=(const ThreadContext&) = delete;

    /// Follow pending resets and allocate this worker's region storage without consuming a sampling
    /// decision.
    void prepare_region(const Region& region) noexcept
    {
        follow_resets();
        samples_for(region);
    }

    /// Give the owning capture path access to the group whose read cost was calibrated for this thread.
    CounterGroup& counters() noexcept { return m_counters; }
    std::size_t cycles_slot() const noexcept { return m_cycles_slot; }
    std::size_t instructions_slot() const noexcept { return m_instructions_slot; }
    /// Let reporting code inspect the worker's access and slot availability without taking a new sample.
    const CounterGroup& counters() const noexcept { return m_counters; }

    /// Advance the ordinary per-thread countdown. Return a skip marker or draw the next gap and take the
    /// opening readings.
    CYCLEMETER_ALWAYS_INLINE Measurement begin() noexcept
    {
        follow_sampling_interval();
        if (m_executions_to_skip > 0)
        {
            --m_executions_to_skip;
            Measurement skipped{};
            skipped.is_skipped = true;
            return skipped;
        }
        m_executions_to_skip = executions_to_skip_next(m_measure_one_in);

        return start_measurement();
    }

    /// Keep a countdown on this worker's region, replacing it when the override changes without consuming
    /// the global countdown.
    Measurement begin_sampled(const Region& region, std::uint32_t interval) noexcept
    {
        auto& samples = samples_for(region);
        if (samples.sampling_interval != interval)
        {
            samples.sampling_interval = interval;
            samples.executions_to_skip = executions_to_skip_next(interval);
        }
        if (samples.executions_to_skip != 0)
        {
            --samples.executions_to_skip;
            Measurement skipped{};
            skipped.is_skipped = true;
            return skipped;
        }
        samples.executions_to_skip = executions_to_skip_next(interval);
        return start_measurement();
    }

    /// Finish the counter window, compensate nested instrumentation and publish the sample before charging
    /// enclosing scopes for exit work. Pass the timestamp taken immediately after the measured block.
    void end(const Region& region, const Measurement& begin, std::uint64_t timestamp,
             unsigned operations) noexcept
    {
        Sample sample = capture_after_block(begin, timestamp, m_counters);
        sample.operations_per_sample = operations;
        sample.instrument_disturbed = begin.disturbances != m_disturbances;
        if (sample.instrument_disturbed && begin.disturbances < m_disturbance_that_reopened_counters)
            sample.counted_slots = kNoSlots;
        // Nested pairs always take the calibrated path. An outermost leaf has no parent
        // charging for its instructions and no children whose costs need subtracting.
        if (begin.is_enclosed || begin.completed_measurements != m_completed_measurements ||
            begin.skipped_measurements != m_skipped_measurements ||
            begin.instrument_ticks != m_instrument_ticks)
            leave_out_enclosed_measurements(sample, begin);
        record(region, sample);

        if (m_open_measurements > 0)
            --m_open_measurements;
        ++m_completed_measurements;
        if (begin.is_enclosed)
        {
            const std::uint64_t before_block = saturating_subtract(begin.timestamp, begin.entry_timestamp);
            const std::uint64_t after_block = saturating_subtract(approximate_timestamp(), timestamp);
            m_instrument_ticks += before_block + after_block;
        }
    }

    /// Counts an execution that sampling chose not to measure.
    void end_skipped(const Region& region) noexcept
    {
        ++m_skipped_measurements;
        follow_resets();
        samples_for(region).skipped.add(1);
    }

    /// Tells the measurements now open on this thread that something happened inside them which is not the
    /// block's own work, such as one-time setup of the instrument. Their samples count as interrupted.
    void disturb_open_measurements() noexcept { ++m_disturbances; }

    /// For the child of a fork(), on the thread that forked: measure again, with counters of this process.
    /// It runs inside a fork handler, where nothing could catch an exception.
    void continue_in_forked_child(const CountingChoice& counting) noexcept;

    /// Package this worker's access method, effective scope and calibrated overhead for the first-worker
    /// environment summary.
    InstrumentProfile instrument_profile() const noexcept
    {
        return {m_counters.access(), m_counters.counts_kernel(), m_instrument_cost};
    }

    /// Other threads use the tables only when this generation matches the registry's.
    std::uint64_t samples_generation() const noexcept
    {
        return m_samples_generation.load(std::memory_order_acquire);
    }

private:
    friend class cyclemeter::DeferredRecorder;
    friend class Registry;

    /// Save nesting totals and disturbances before capture so exit can identify overhead introduced by
    /// other measurements.
    CYCLEMETER_ALWAYS_INLINE Measurement start_measurement() noexcept
    {
        Measurement measurement;
        measurement.is_skipped = false;
        measurement.instrument_ticks = m_instrument_ticks;
        measurement.completed_measurements = m_completed_measurements;
        measurement.skipped_measurements = m_skipped_measurements;
        measurement.disturbances = m_disturbances;

        // Only a measurement inside another one has to time the instrument, for the benefit of the outer one.
        measurement.is_enclosed = m_open_measurements++ > 0;
        measurement.entry_timestamp = measurement.is_enclosed ? approximate_timestamp() : 0;

        capture_before_block(m_counters, measurement);
        return measurement;
    }

    /// Build the counter group and slot indices from one frozen choice to keep this worker compatible with
    /// the registry.
    explicit ThreadContext(const CountingChoice& counting);

    /// Create and calibrate a worker on first use, returning null during late thread-local teardown to
    /// avoid resurrecting it.
    static ThreadContext* create_for_calling_thread();
    /// Merge matching tables and return a worker profile with its own coverage so partial event access
    /// remains visible.
    WorkerCounterReport merge_for_report(const EventList& events, std::uint64_t generation,
                                         const std::deque<Region>& regions, SamplesByRegion& totals) const;

    /// A new sampling interval takes effect at once: what is left of the gap drawn for the old one is
    /// dropped and a gap for the new one begins. A thread adopts its first interval the same way, so its
    /// first execution is no more likely to be measured than any other.
    void follow_sampling_interval() noexcept
    {
        const std::uint32_t measure_one_in = m_measure_one_in_source->load(std::memory_order_relaxed);
        if (measure_one_in != m_measure_one_in)
        {
            m_measure_one_in = measure_one_in;
            m_executions_to_skip = executions_to_skip_next(m_measure_one_in);
        }
    }

    /// Draw a gap near a mean of one_in - 1 to reduce alignment with periodic workloads. Scale the top
    /// 31 random bits into the allowed range without a branch. Rounding can give gaps slightly different
    /// probabilities.
    std::uint64_t executions_to_skip_next(std::uint64_t one_in) noexcept
    {
        m_random ^= m_random << 13;
        m_random ^= m_random >> 7;
        m_random ^= m_random << 17;
        const std::uint64_t choices = 2 * one_in - 1;  // upper bound on the gap is 2 * (one_in - 1)
        return ((m_random >> 33) * choices) >> 31;
    }

    /// A block must not pay for the measurements made inside it. Takes out the time the instrument ran
    /// there, which was clocked for measured pairs, and what every measured or skipped begin/end pair adds
    /// otherwise. Keep this work constant for all nested pairs so a block around one can
    /// subtract the same calibrated cost.
    void leave_out_enclosed_measurements(Sample& sample, const Measurement& begin) const noexcept
    {
        const std::uint32_t measured = m_completed_measurements - begin.completed_measurements;
        const std::uint32_t skipped = m_skipped_measurements - begin.skipped_measurements;

        const std::uint64_t instrument_ticks =
            (m_instrument_ticks - begin.instrument_ticks) +
            cost_of_skipped_pairs(skipped, m_skipped_pairs_cost.latency_ticks);
        sample.latency_ticks = saturating_subtract(sample.latency_ticks, instrument_ticks);
        for (std::size_t slot = 0; slot < kMaxHardwareEvents; ++slot)
        {
            const std::uint64_t instrument_count =
                measured * m_enclosed_pair_cost[slot] +
                cost_of_skipped_pairs(skipped, m_skipped_pairs_cost.counters[slot]);
            sample.counters[slot] = saturating_subtract(sample.counters[slot], instrument_count);
        }
    }

    /// What `pairs` skipped pairs cost, rounded, given the cost of kCalibratedSkippedPairs of them.
    static std::uint64_t cost_of_skipped_pairs(std::uint64_t pairs,
                                               std::uint64_t cost_of_calibrated_pairs) noexcept
    {
        return (pairs * cost_of_calibrated_pairs + kCalibratedSkippedPairs / 2) / kCalibratedSkippedPairs;
    }

    /// Follow resets and resolve storage before applying the current interruption policy to an ordinary
    /// observation.
    void record(const Region& region, Sample sample) noexcept
    {
        follow_resets();

        publish(samples_for(region), sample, m_registry.discards_interrupted_samples());
    }

    /// Subtract the worker's own empty-window cost with a zero floor, then publish the corrected sample and
    /// diagnostics together.
    void publish(RegionSamples& samples, Sample sample, bool discard_interrupted) noexcept
    {
        sample.latency_ticks = saturating_subtract(sample.latency_ticks, m_instrument_cost.latency_ticks);
        // Correct only active counters on the common dense two-event path.
        const auto correct = [&](std::size_t slot)
        {
            sample.counters[slot] =
                saturating_subtract(sample.counters[slot], m_instrument_cost.counters[slot]);
        };
        if (sample.counted_slots == (bit_of(0) | bit_of(1)))
        {
            correct(0);
            correct(1);
        }
        else if (sample.counted_slots != kNoSlots)
            for (std::size_t slot = 0; slot < kMaxHardwareEvents; ++slot)
                correct(slot);
        samples.record(sample, m_cycles_slot, m_kernel_cycles_slot, discard_interrupted);
    }

    /// Starts with empty tables after a reset() on any thread.
    void follow_resets() noexcept
    {
        const std::uint64_t generation = m_registry.samples_generation();
        if (generation != m_samples_generation.load(std::memory_order_relaxed))
            start_generation(generation);
    }

    /// Use the stable region index for a fast lookup, allocating the worker's table only on its first
    /// access.
    RegionSamples& samples_for(const Region& region) noexcept
    {
        const std::size_t index = region.index();
        if (index < m_samples.size() && m_samples[index] != nullptr)
            return *m_samples[index];
        return add_samples_for(region);
    }

    /// Allocate and register a worker-owned region table while flagging setup inside any enclosing
    /// measurement.
    RegionSamples& add_samples_for(const Region& region);
    /// Clear old observations on their owning thread and announce the new generation only after all tables
    /// are ready.
    void start_generation(std::uint64_t generation) noexcept;

    /// Calibrate this worker's empty and nested overhead through the public measurement path before
    /// exposing its profile.
    void measure_instrument_cost();
    /// Measure complete calibration rounds within one generation to estimate a separate minimum for each
    /// observation field.
    template <typename Round>
    InstrumentCost smallest_result_of(Region& region, int rounds, Round&& round);

    inline static thread_local ThreadContext* t_current = nullptr;
    inline static thread_local bool t_destroyed = false;

    Registry& m_registry;
    std::uint64_t m_worker_id = 0;
    CounterGroup m_counters;
    std::size_t m_cycles_slot;
    std::size_t m_instructions_slot;
    std::size_t m_kernel_cycles_slot;
    std::uint32_t m_exact_samples_per_region;

    InstrumentCost m_instrument_cost;      // what a measured begin/end pair leaves in its own sample
    CounterValues m_enclosed_pair_cost{};  // what a whole measured pair adds to a measurement around it
    InstrumentCost m_skipped_pairs_cost;  // what kCalibratedSkippedPairs skipped pairs add to one around them

    std::uint32_t m_open_measurements = 0;
    std::uint32_t m_completed_measurements = 0;
    std::uint32_t m_skipped_measurements = 0;
    std::uint64_t m_instrument_ticks = 0;  // time in measured begin/end calls made inside another measurement

    // Where to read the sampling interval: the configured one, or "every execution" during calibration.
    // Calibration swaps the source rather than asking "am I calibrating?" on every begin, so that the pairs
    // it measures execute exactly what later pairs do.
    const std::atomic<std::uint32_t>* m_measure_one_in_source;
    std::uint32_t m_measure_one_in = 0;  // the interval the current gap was drawn for; none before the first
    std::uint64_t m_executions_to_skip = 0;
    std::uint64_t m_random;

    std::uint32_t m_disturbances = 0;
    // Value of m_disturbances at the last counter reopen. A measurement that started
    // earlier cannot subtract the old counter readings from the new ones.
    std::uint32_t m_disturbance_that_reopened_counters = 0;

    SamplesByRegion m_samples;
    std::atomic<std::uint64_t> m_samples_generation;
};
}  // namespace cyclemeter::detail
