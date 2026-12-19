#pragma once

#include <cstdint>

namespace cyclemeter::detail
{
/// Converts timestamp ticks to nanoseconds.
class TimestampClock
{
public:
    /// Remembers the current instant as the start of the comparison window.
    TimestampClock() noexcept;

    /// Compares ticks with the monotonic clock over the time since construction. The longer that is, the more
    /// exact the result; a call that comes too early waits until the window is long enough.
    double nanoseconds_per_tick() const noexcept;

private:
    struct Instant
    {
        std::uint64_t ticks;
        std::uint64_t nanoseconds;
    };

    static Instant now() noexcept;

    Instant m_start;
};
}  // namespace cyclemeter::detail
