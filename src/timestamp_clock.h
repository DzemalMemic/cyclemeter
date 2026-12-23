#pragma once

#include <cstdint>

namespace cyclemeter::detail
{
struct TimestampReading
{
    std::uint64_t ticks;
    std::uint64_t nanoseconds;
    std::uint64_t bracket_ns;
    int cpu;
};

/// Bounds the relative endpoint error to 10 parts per million on one CPU.
constexpr bool can_use_short_timestamp_window(TimestampReading start, TimestampReading end) noexcept
{
    if (start.cpu < 0 || start.cpu != end.cpu || start.nanoseconds >= end.nanoseconds ||
        start.ticks >= end.ticks)
        return false;
    // If e is the sum of the two midpoint errors, the true interval is at least elapsed - e.
    // Requiring elapsed >= 100001 * e bounds e / (elapsed - e) to 1 / 100000.
    const auto budget = (end.nanoseconds - start.nanoseconds) / 100001;
    const auto start_error = start.bracket_ns / 2 + start.bracket_ns % 2;
    const auto end_error = end.bracket_ns / 2 + end.bracket_ns % 2;
    return start_error <= budget && end_error <= budget - start_error;
}

/// Converts timestamp ticks to nanoseconds.
class TimestampClock
{
public:
    /// Remembers the current instant as the start of the comparison window.
    TimestampClock() noexcept;

    /// Compares ticks with the monotonic clock over the time since construction. A call that comes too
    /// early waits unless an invariant clock has a sufficiently narrow same-CPU observation.
    double nanoseconds_per_tick() const noexcept;

private:
    static TimestampReading now() noexcept;

    TimestampReading m_start;
};
}  // namespace cyclemeter::detail
