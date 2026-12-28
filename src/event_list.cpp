#include "event_list.h"

#include <cyclemeter/report.h>

#include <algorithm>
#include <stdexcept>
#include <string>

namespace cyclemeter::detail
{
/// Lay out primary slots before kernel slots and reject duplicates within each scope to preserve an
/// unambiguous merge order.
EventList::EventList(const std::vector<HardwareEvent>& events,
                     const std::vector<HardwareEvent>& kernel_events)
    : m_kernel_start(events.size())
{
    if (events.size() > kMaxHardwareEvents || kernel_events.size() > kMaxHardwareEvents - events.size())
    {
        throw std::invalid_argument("cyclemeter: primary and kernel events use at most " +
                                    std::to_string(kMaxHardwareEvents));
    }
    // Add the requested events to one counting scope in order and reject duplicates within this scope
    // before assigning each slot.
    const auto append = [&](const std::vector<HardwareEvent>& selected, bool kernel_only)
    {
        for (const HardwareEvent event : selected)
        {
            if (slot_of(event, kernel_only) != kNoSlot)
                throw std::invalid_argument("cyclemeter: event " + std::string(name_of(event)) +
                                            " requested twice in the same scope");
            m_events[m_size++] = event;
        }
    };
    append(events, false);
    append(kernel_events, true);
}

/// Search only the requested section, including during construction when the primary prefix may still be
/// incomplete.
std::size_t EventList::slot_of(HardwareEvent event, bool kernel_only) const noexcept
{
    const HardwareEvent* split = begin() + std::min(m_kernel_start, m_size);
    const HardwareEvent* last = kernel_only ? end() : split;
    const HardwareEvent* found = std::find(kernel_only ? split : begin(), last, event);
    return found != last ? static_cast<std::size_t>(found - begin()) : kNoSlot;
}

/// Compare scope boundaries as well as ordered events so two different counting policies cannot share a
/// worker layout.
bool operator==(const EventList& left, const EventList& right) noexcept
{
    return left.m_kernel_start == right.m_kernel_start &&
           std::equal(left.begin(), left.end(), right.begin(), right.end());
}
}  // namespace cyclemeter::detail
