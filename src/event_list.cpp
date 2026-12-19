#include "event_list.h"

#include <cyclemeter/report.h>

#include <algorithm>
#include <stdexcept>
#include <string>

namespace cyclemeter::detail
{
EventList::EventList(const std::vector<HardwareEvent>& events)
{
    if (events.size() > kMaxHardwareEvents)
    {
        throw std::invalid_argument("cyclemeter: " + std::to_string(events.size()) +
                                    " events requested, but a thread can count at most " +
                                    std::to_string(kMaxHardwareEvents));
    }
    for (const HardwareEvent event : events)
    {
        if (slot_of(event) != kNoSlot)
            throw std::invalid_argument("cyclemeter: event " + std::string(name_of(event)) +
                                        " requested twice");
        m_events[m_size++] = event;
    }
}

std::size_t EventList::slot_of(HardwareEvent event) const noexcept
{
    const HardwareEvent* found = std::find(begin(), end(), event);
    return found != end() ? static_cast<std::size_t>(found - begin()) : kNoSlot;
}

bool operator==(const EventList& left, const EventList& right) noexcept
{
    return std::equal(left.begin(), left.end(), right.begin(), right.end());
}
}  // namespace cyclemeter::detail
