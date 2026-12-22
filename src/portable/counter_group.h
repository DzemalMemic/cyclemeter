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
    explicit CounterGroup(const CountingChoice&) noexcept {}

    CounterAccess access() const noexcept { return CounterAccess::unavailable; }
    bool counts_kernel() const noexcept { return false; }
    SlotSet counted_slots() const noexcept { return kNoSlots; }
    std::uint32_t schedule_sequence() const noexcept { return 0; }

    CounterRead read(CounterValues&, std::uint64_t&) noexcept { return CounterRead::unavailable; }

    bool read_cycles(std::uint64_t&, std::uint64_t&) noexcept { return false; }

    void abandon_after_fork() noexcept {}
    void reopen(const CountingChoice&) noexcept {}
};
}  // namespace cyclemeter::detail
