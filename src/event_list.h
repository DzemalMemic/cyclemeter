#pragma once

#include "sample.h"

#include <cyclemeter/cyclemeter.h>

#include <array>
#include <cstddef>
#include <vector>

namespace cyclemeter::detail
{
/// The events a thread counts. The position of an event in the list is its counter slot.
class EventList
{
public:
    /// Start with no active slots for configurations that have not selected any events.
    EventList() = default;

    /// Append primary and kernel-only requests in order. Excess capacity or a repeat within one scope
    /// throws std::invalid_argument.
    explicit EventList(const std::vector<HardwareEvent>& events,
                       const std::vector<HardwareEvent>& kernel_events = {});

    /// Return the number of requested slots, including requests a particular worker could not open.
    std::size_t size() const noexcept { return m_size; }
    /// Detect a nonempty list on each side of the split so the Linux backend can probe joint
    /// schedulability.
    bool has_both_scopes() const noexcept { return m_kernel_start > 0 && m_kernel_start < m_size; }
    /// Read an event by its validated slot index when translating counter arrays to named results.
    HardwareEvent operator[](std::size_t slot) const noexcept { return m_events[slot]; }

    /// Start iteration at the primary prefix, or the kernel section for a kernel-only selection.
    const HardwareEvent* begin() const noexcept { return m_events.data(); }
    /// Stop at the number of requests so unused fixed-capacity storage never becomes an event.
    const HardwareEvent* end() const noexcept { return m_events.data() + m_size; }

    /// Return the event slot in the requested scope or kNoSlot if it is absent there. An event in the
    /// opposite scope occupies a different slot.
    std::size_t slot_of(HardwareEvent event, bool kernel_only = false) const noexcept;
    /// Compare a valid slot with the scope boundary to select the correct counter policy and report
    /// section.
    bool kernel_only(std::size_t slot) const noexcept { return slot >= m_kernel_start; }

    /// Require identical ordered event slots and scope boundaries when deciding whether existing workers
    /// can share a configuration.
    friend bool operator==(const EventList& left, const EventList& right) noexcept;
    /// Negate layout equality so the registry detects any change to an already frozen event selection.
    friend bool operator!=(const EventList& left, const EventList& right) noexcept
    {
        return !(left == right);
    }

private:
    std::array<HardwareEvent, kMaxHardwareEvents> m_events{};
    std::size_t m_size = 0;
    std::size_t m_kernel_start = 0;
};

/// Group the process-wide event list, kernel-mode policy and retention capacity so measuring threads use
/// compatible counter slots and histogram settings.
struct CountingChoice
{
    EventList events;
    bool includes_kernel = false;
    std::uint32_t exact_samples_per_region = 0;

    /// Compare layout, primary counting scope and exact capacity together because all three affect worker
    /// storage or interpretation.
    friend bool operator==(const CountingChoice& left, const CountingChoice& right) noexcept
    {
        return left.events == right.events && left.includes_kernel == right.includes_kernel &&
               left.exact_samples_per_region == right.exact_samples_per_region;
    }
    /// Report incompatible counting choices using the same definition of equality as worker initialization.
    friend bool operator!=(const CountingChoice& left, const CountingChoice& right) noexcept
    {
        return !(left == right);
    }
};
}  // namespace cyclemeter::detail
