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
    EventList() = default;

    /// Throws std::invalid_argument when there are more events than slots or an event appears twice.
    explicit EventList(const std::vector<HardwareEvent>& events,
                       const std::vector<HardwareEvent>& kernel_events = {});

    std::size_t size() const noexcept { return m_size; }
    bool has_both_scopes() const noexcept { return m_kernel_start > 0 && m_kernel_start < m_size; }
    HardwareEvent operator[](std::size_t slot) const noexcept { return m_events[slot]; }

    const HardwareEvent* begin() const noexcept { return m_events.data(); }
    const HardwareEvent* end() const noexcept { return m_events.data() + m_size; }

    /// The slot that counts the event, or kNoSlot when the event is not in the list.
    std::size_t slot_of(HardwareEvent event, bool kernel_only = false) const noexcept;
    bool kernel_only(std::size_t slot) const noexcept { return slot >= m_kernel_start; }

    friend bool operator==(const EventList& left, const EventList& right) noexcept;
    friend bool operator!=(const EventList& left, const EventList& right) noexcept
    {
        return !(left == right);
    }

private:
    std::array<HardwareEvent, kMaxHardwareEvents> m_events{};
    std::size_t m_size = 0;
    std::size_t m_kernel_start = 0;
};

/// What every measuring thread of the process counts.
struct CountingChoice
{
    EventList events;
    bool includes_kernel = false;
    std::uint32_t exact_samples_per_region = 0;

    friend bool operator==(const CountingChoice& left, const CountingChoice& right) noexcept
    {
        return left.events == right.events && left.includes_kernel == right.includes_kernel &&
               left.exact_samples_per_region == right.exact_samples_per_region;
    }
    friend bool operator!=(const CountingChoice& left, const CountingChoice& right) noexcept
    {
        return !(left == right);
    }
};
}  // namespace cyclemeter::detail
