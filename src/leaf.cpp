#include <cyclemeter/leaf.h>
#include "thread_context.h"
#include <chrono>

namespace cyclemeter
{
Options leaf_options(LeafMode mode)
{
    Options options;
    options.events.clear();
    if (mode != LeafMode::latency)
        options.events.push_back(HardwareEvent::cycles);
    if (mode == LeafMode::full || mode == LeafMode::cycles_instructions)
        options.events.push_back(HardwareEvent::instructions);
    return options;
}

namespace detail
{
LeafSample capture_leaf(LeafMode mode, void (*invoke)(void*), void* argument)
{
    using Clock = std::chrono::steady_clock;
    const bool timed = mode == LeafMode::latency || mode == LeafMode::full;
    // Use the registered per-thread group, including its existing fork handling.
    ThreadContext* worker = mode == LeafMode::latency ? nullptr : ThreadContext::current();
    Measurement begin{};
    if (worker)
    {
        begin.start_cpu = current_cpu();
        auto& counters = worker->counters();
        begin.schedule_sequence = counters.schedule_sequence();
        begin.has_counters = counters.read(begin.counters, begin.counter_time_gap) == CounterRead::valid;
#if CYCLEMETER_X86_64
        _mm_lfence();
#endif
    }
    const auto start = timed ? Clock::now() : Clock::time_point{};
    invoke(argument);
    const auto stop = timed ? Clock::now() : Clock::time_point{};
    LeafSample result;
    if (worker && begin.has_counters && worker == ThreadContext::of_calling_thread())
    {
        const auto sample = capture_after_block(begin, 0, worker->counters());
        if (sample.cpu_observed && !sample.cpu_migrated && !sample.schedule_changed &&
            !sample.counter_read_failed && !sample.counter_coverage_gap)
        {
            const auto cycles = worker->cycles_slot();
            const auto instructions = worker->instructions_slot();
            if (cycles != kNoSlot && sample.counts(cycles))
                result.cycles = sample.counters[cycles];
            if (mode != LeafMode::cycles && instructions != kNoSlot && sample.counts(instructions))
                result.instructions = sample.counters[instructions];
        }
    }
    if (timed && stop >= start)
        result.latency_ns = static_cast<std::uint64_t>(
            std::chrono::duration_cast<std::chrono::nanoseconds>(stop - start).count());
    return result;
}
}  // namespace detail
}  // namespace cyclemeter
