#pragma once

#include "counter_group.h"
#include "sample.h"
#include "timestamp.h"

#include <cyclemeter/cyclemeter.h>

namespace cyclemeter::detail
{
// The readings are nested so that each window contains only the block and the cheaper readings inside it:
//
//     schedule sequence | counters | timestamp | ... block ... | timestamp | counters | schedule sequence
//
// Reading the counters can take microseconds under a hypervisor; the timestamps sit inside them so that
// this cost never shows up as latency.

/// Fills in the readings of `begin`; whatever else the caller wants to note in it must be set before.
inline void capture_before_block(CounterGroup& counters, Measurement& begin) noexcept
{
    begin.schedule_sequence = counters.schedule_sequence();
    const CounterRead status = counters.read(begin.counters, begin.counter_time_gap);
    begin.has_counters = status == CounterRead::valid;
    begin.counter_read_failed = status == CounterRead::failed;
    if (!begin.has_counters)
    {
        begin.counters = {};
        begin.counter_time_gap = 0;
    }
    begin.timestamp = timestamp_before_block();
}

inline Sample capture_after_block(const Measurement& begin, std::uint64_t timestamp,
                                  CounterGroup& counters) noexcept
{
    CounterValues now;
    std::uint64_t time_gap;
    const CounterRead status = counters.read(now, time_gap);
    const bool has_counters = status == CounterRead::valid && begin.has_counters;

    Sample sample{};
    sample.valid_latency = timestamp >= begin.timestamp;
    sample.latency_ticks = saturating_subtract(timestamp, begin.timestamp);
    sample.schedule_changed = counters.schedule_sequence() != begin.schedule_sequence;
    sample.counter_read_failed =
        begin.counter_read_failed || status == CounterRead::failed || (begin.has_counters && !has_counters);
    sample.counter_coverage_gap = has_counters && time_gap != begin.counter_time_gap;
    if (has_counters && !sample.counter_coverage_gap)
    {
        for (std::size_t slot = 0; slot < kMaxHardwareEvents; ++slot)
            sample.counters[slot] = now[slot] - begin.counters[slot];
        sample.counted_slots = counters.counted_slots();
    }
    return sample;
}
}  // namespace cyclemeter::detail
