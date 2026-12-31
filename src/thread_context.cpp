#include "thread_context.h"

#include <cyclemeter/cyclemeter.h>

#include <memory>
#include <utility>

namespace cyclemeter::detail
{
namespace
{
constexpr int kEmptyBlockRounds = 256;
constexpr int kEnclosingBlockRounds = 64;
constexpr std::atomic<std::uint32_t> kEveryExecution{1};

/// Exercise the public begin and end calls with no user work to measure their residual cost on this worker.
CYCLEMETER_ALWAYS_INLINE void measure_empty_block(Region& region)
{
    const Measurement begin = begin_measurement();
    end_measurement(region, begin);
}

/// Written out one by one and inlined: a loop or a call would add its own instructions to the count.
CYCLEMETER_ALWAYS_INLINE void measure_eight_empty_blocks(Region& region)
{
    measure_empty_block(region);
    measure_empty_block(region);
    measure_empty_block(region);
    measure_empty_block(region);
    measure_empty_block(region);
    measure_empty_block(region);
    measure_empty_block(region);
    measure_empty_block(region);
}

/// Expand eight groups of eight empty calls inline to estimate skipped-pair overhead without adding loop
/// control.
CYCLEMETER_ALWAYS_INLINE void measure_sixty_four_empty_blocks(Region& region)
{
    measure_eight_empty_blocks(region);
    measure_eight_empty_blocks(region);
    measure_eight_empty_blocks(region);
    measure_eight_empty_blocks(region);
    measure_eight_empty_blocks(region);
    measure_eight_empty_blocks(region);
    measure_eight_empty_blocks(region);
    measure_eight_empty_blocks(region);
}
static_assert(kCalibratedSkippedPairs == 64);

/// Mix the context address with the timestamp to vary the sampling sequence across workers. Force the
/// low bit to produce an odd, nonzero seed.
std::uint64_t seed_for(const ThreadContext* context) noexcept
{
    return (reinterpret_cast<std::uintptr_t>(context) ^ read_timestamp()) | 1U;
}
}  // namespace

/// Acquire the registry's frozen counting choice before constructing counters and storage on this thread.
ThreadContext::ThreadContext()
    : ThreadContext(Registry::instance().counting_for_measuring_thread())
{
}

/// Derive both cycle slots and retention limits from the shared layout, then initialize the thread's
/// sampler and generation.
ThreadContext::ThreadContext(const CountingChoice& counting)
    : m_registry(Registry::instance())
    , m_counters(counting)
    , m_cycles_slot(counting.events.slot_of(HardwareEvent::cycles))
    , m_instructions_slot(counting.events.slot_of(HardwareEvent::instructions))
    , m_kernel_cycles_slot(counting.events.slot_of(HardwareEvent::cycles, true))
    , m_exact_samples_per_region(counting.exact_samples_per_region)
    , m_measure_one_in_source(&m_registry.measure_one_in_source())
    , m_random(seed_for(this))
    , m_samples_generation(m_registry.samples_generation())
{
}

/// Clear the thread-local pointer and prevent recreation before detaching so later destructors cannot
/// publish into a dead context.
ThreadContext::~ThreadContext()
{
    t_current = nullptr;
    t_destroyed = true;
    m_registry.detach(*this);
}

/// Merge only current-generation tables. Combine their coverage with live slot availability to retain
/// evidence of earlier readings.
WorkerCounterReport ThreadContext::merge_for_report(const EventList& events, std::uint64_t generation,
                                                    const std::deque<Region>& regions,
                                                    SamplesByRegion& totals) const
{
    WorkerCounterReport report;
    report.worker_id = m_worker_id;
    report.counter_access = m_counters.access();
    report.kernel_mode_counted = m_counters.counts_kernel();
    CounterValues event_samples{};
    const SlotSet counted =
        report.counter_access == CounterAccess::unavailable ? kNoSlots : m_counters.counted_slots();
    if (samples_generation() == generation)
    {
        std::vector<RegionCounterCoverage> coverage;
        merge_samples(m_samples, totals, &coverage);
        for (std::size_t index = kCalibrationRegionCount; index < coverage.size(); ++index)
        {
            const RegionCounterCoverage& sample = coverage[index];
            if (sample.eligible == 0)
                continue;
            WorkerRegionReport& region = report.regions.emplace_back();
            region.name = regions[index].name();
            region.counter_eligible_samples = sample.eligible;
            report.latency_samples += sample.latency;
            for (std::size_t slot = 0; slot < events.size(); ++slot)
            {
                const bool available = (counted & bit_of(slot)) != 0;
                const auto samples = sample.event_samples[slot];
                auto& scoped = events.kernel_only(slot) ? region.kernel_events : region.events;
                scoped.push_back({events[slot], samples, available});
                event_samples[slot] += samples;
            }
        }
    }
    for (std::size_t slot = 0; slot < events.size(); ++slot)
    {
        const bool available = (counted & bit_of(slot)) != 0;
        if (available || event_samples[slot] != 0)
        {
            auto& scoped = events.kernel_only(slot) ? report.kernel_events : report.events;
            scoped.push_back({events[slot], event_samples[slot], available});
        }
    }
    return report;
}

/// Set the thread-local pointer before measuring empty blocks so calibration reuses this context. Attach
/// only the calibrated worker.
CYCLEMETER_COLD ThreadContext* ThreadContext::create_for_calling_thread()
{
    if (t_destroyed)
        return nullptr;

    thread_local std::unique_ptr<ThreadContext> owner;
    owner = std::make_unique<ThreadContext>();
    t_current = owner.get();

    owner->measure_instrument_cost();
    owner->m_registry.attach(*owner);
    return owner.get();
}

/// Reopen the child's counters, mark pre-fork snapshots incompatible and recalibrate because the new access
/// method can differ.
void ThreadContext::continue_in_forked_child(const CountingChoice& counting) noexcept
{
    m_counters.reopen(counting);
    m_disturbance_that_reopened_counters = ++m_disturbances;

    // The new counters may be read another way than the old ones, at another cost.
    measure_instrument_cost();
}

/// Allocate a stable table for first use, then install it under the registry lock so collectors cannot race
/// vector growth.
CYCLEMETER_COLD RegionSamples& ThreadContext::add_samples_for(const Region& region)
{
    // Allocating is not the work of whatever block this happens to run inside.
    disturb_open_measurements();
    const std::uint32_t exact_capacity =
        region.index() < kCalibrationRegionCount ? 0 : m_exact_samples_per_region;
    auto samples = std::make_unique<RegionSamples>(exact_capacity, m_kernel_cycles_slot != kNoSlot);

    const auto guard = m_registry.lock();
    if (m_samples.size() <= region.index())
        m_samples.resize(region.index() + 1);
    m_samples[region.index()] = std::move(samples);
    return *m_samples[region.index()];
}

/// Clear the owner's tables before publishing the new generation. Mark enclosing work as disturbed by the
/// reset cost.
CYCLEMETER_COLD void ThreadContext::start_generation(std::uint64_t generation) noexcept
{
    // Clearing is not the work of whatever block this happens to run inside.
    disturb_open_measurements();

    // Only the owning thread ever writes its tables, so clearing here cannot collide with recording.
    for (const std::unique_ptr<RegionSamples>& samples : m_samples)
    {
        if (samples != nullptr)
            samples->clear();
    }
    m_samples_generation.store(generation, std::memory_order_release);
}

/// Repeat the calibration set if a reset overlaps it. Take each field's smallest retained value and clear
/// the hidden table.
template <typename Round>
InstrumentCost ThreadContext::smallest_result_of(Region& region, int rounds, Round&& round)
{
    std::uint64_t generation = 0;
    do
    {
        // A reset() on another thread discards the rounds made so far; make a full set again.
        generation = m_registry.samples_generation();
        for (int repetition = 0; repetition < rounds; ++repetition)
            round();
    } while (generation != m_registry.samples_generation());

    RegionSamples& results = samples_for(region);
    const InstrumentCost smallest = results.smallest_values();
    results.clear();
    return smallest;
}

/// Temporarily force full sampling and measure empty, nested and skipped costs independently before
/// restoring the caller's state.
void ThreadContext::measure_instrument_cost()
{
    // Calibration measures every round, in blocks that are inside no other block, whatever sampling is
    // configured and whatever the thread has open right now, and starts from no compensation at all.
    // It goes through the public functions, as callers do.
    const std::uint32_t open_measurements = std::exchange(m_open_measurements, 0);
    const std::uint64_t executions_to_skip = std::exchange(m_executions_to_skip, 0);
    const std::uint32_t measure_one_in = std::exchange(m_measure_one_in, 1);
    m_measure_one_in_source = &kEveryExecution;
    m_instrument_cost = InstrumentCost{};
    m_enclosed_pair_cost = CounterValues{};
    m_skipped_pairs_cost = InstrumentCost{};

    Region& empty_block = m_registry.calibration_region();
    Region& enclosing_block = m_registry.enclosing_calibration_region();

    // Measure a single empty pair repeatedly to estimate the base cost of the instrumentation.
    m_instrument_cost =
        smallest_result_of(empty_block, kEmptyBlockRounds, [&] { measure_empty_block(empty_block); });

    // With its own instrument cost already taken out, all that an otherwise empty enclosing block still
    // counts is what was put inside it: first one measured pair, then several skipped ones.
    // Wrap one measured empty block to isolate the counter cost charged to an enclosing observation.
    const InstrumentCost enclosed_pair = smallest_result_of(enclosing_block, kEnclosingBlockRounds,
                                                            [&]
                                                            {
                                                                const Measurement begin = begin_measurement();
                                                                measure_empty_block(empty_block);
                                                                end_measurement(enclosing_block, begin);
                                                            });
    m_enclosed_pair_cost = enclosed_pair.counters;

    // Force the inner batch to take the skip path and measure its aggregate cost inside one outer
    // observation.
    m_skipped_pairs_cost = smallest_result_of(enclosing_block, kEnclosingBlockRounds,
                                              [&]
                                              {
                                                  const Measurement begin = begin_measurement();
                                                  m_executions_to_skip = kCalibratedSkippedPairs;
                                                  measure_sixty_four_empty_blocks(empty_block);
                                                  end_measurement(enclosing_block, begin);
                                              });

    samples_for(empty_block).clear();
    m_measure_one_in_source = &m_registry.measure_one_in_source();
    m_measure_one_in = measure_one_in;
    m_executions_to_skip = executions_to_skip;
    m_open_measurements = open_measurements;
}
}  // namespace cyclemeter::detail
