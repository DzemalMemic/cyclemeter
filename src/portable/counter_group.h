#pragma once

#include "../event_list.h"
#include "../sample.h"

#include <cyclemeter/report.h>

#include <cstdint>

namespace cyclemeter::detail
{
/// Stand-in for platforms without readable hardware counters: every reading reports that there is none.
class CounterGroup
{
public:
    /// Accept the same event selection as Linux without allocating hardware resources on a latency-only
    /// build.
    explicit CounterGroup(const CountingChoice&) noexcept {}

    /// Report unavailable access so the environment and benchmark callers can recognize a clock-only
    /// measurement.
    CounterAccess access() const noexcept { return CounterAccess::unavailable; }
    /// Return false because a clock-only worker cannot satisfy a request to count kernel events.
    bool counts_kernel() const noexcept { return false; }
    /// Return an empty mask so absent hardware events do not contribute measured zeros.
    SlotSet counted_slots() const noexcept { return kNoSlots; }
    /// Return a constant sequence because the portable backend has no perf scheduling metadata to inspect.
    std::uint32_t schedule_sequence() const noexcept { return 0; }

    /// Report an unavailable snapshot without modifying the output buffers, letting capture continue with
    /// timestamps alone.
    CounterRead read(CounterValues&, std::uint64_t&) noexcept { return CounterRead::unavailable; }

    /// Refuse cycles-only reads so an estimator cannot substitute clock ticks for hardware cycles.
    bool read_cycles(std::uint64_t&, std::uint64_t&) noexcept { return false; }

    /// Do nothing in the child because this backend owns no inherited counter descriptors.
    void abandon_after_fork() noexcept {}
    /// Preserve latency-only behavior after a fork without trying to acquire platform-specific counters.
    void reopen(const CountingChoice&) noexcept {}
};
}  // namespace cyclemeter::detail
