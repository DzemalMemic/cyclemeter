#pragma once

#include <cyclemeter/cyclemeter.h>

#include <algorithm>
#include <array>
#include <cstddef>
#include <cstdint>

namespace cyclemeter::detail
{
/// One value per counter slot. Which event a slot counts is decided by the process-wide EventList.
using CounterValues = std::array<std::uint64_t, kMaxHardwareEvents>;

inline constexpr std::size_t kNoSlot = kMaxHardwareEvents;

/// One bit per counter slot that is really counting. A processor or hypervisor may lack some events.
using SlotSet = std::uint8_t;

inline constexpr SlotSet kNoSlots = 0;

/// Convert a slot index into its mask bit so capture can represent missing events without compacting the
/// layout.
constexpr SlotSet bit_of(std::size_t slot) noexcept { return static_cast<SlotSet>(1U << slot); }

/// Distinguish a valid counter snapshot from an unavailable backend or failed read so callers can preserve
/// latency while reporting lost counter evidence.
enum class CounterRead
{
    unavailable,
    failed,
    valid,
};

/// Carry the elapsed ticks, counter differences, slot mask and disturbance flags from capture to the
/// worker's recording policy.
struct Sample
{
    /// Test the availability mask before reading a slot, distinguishing a measured zero from an unavailable
    /// event.
    bool counts(std::size_t slot) const noexcept { return (counted_slots & bit_of(slot)) != 0; }

    std::uint64_t latency_ticks;
    CounterValues counters;
    SlotSet counted_slots;
    bool schedule_changed;
    bool counter_read_failed;
    bool counter_coverage_gap;
    bool valid_latency = true;
    bool instrument_disturbed = false;
    bool cpu_migrated = false;
    bool cpu_observed = false;
    std::uint32_t operations_per_sample = 1;
};

/// What a begin/end pair around an empty block reports: the cost of measuring itself.
struct InstrumentCost
{
    std::uint64_t latency_ticks = 0;
    CounterValues counters{};
};

/// Clamp a negative corrected cost to zero so subtracting more than the observed value cannot wrap an
/// unsigned result.
constexpr std::uint64_t saturating_subtract(std::uint64_t value, std::uint64_t amount) noexcept
{
    return value - std::min(value, amount);  // no branch: the same instructions for every value
}
}  // namespace cyclemeter::detail
