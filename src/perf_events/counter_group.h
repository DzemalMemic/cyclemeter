#pragma once

#include "../event_list.h"
#include "../platform.h"
#include "../sample.h"

#include <cyclemeter/report.h>

#include <linux/perf_event.h>

#include <array>
#include <atomic>
#include <cstddef>
#include <cstdint>

#if CYCLEMETER_X86_64
#include <x86intrin.h>
#endif

namespace cyclemeter::detail
{
enum class PerfScope
{
    user_only,
    kernel_only,
    combined,
};

perf_event_attr perf_attributes(HardwareEvent event, bool group_leader, PerfScope scope) noexcept;

/// The calling thread's hardware counters, one per chosen event. They count while the thread runs in user
/// mode, and in the kernel too when that was chosen and is permitted. The counters never stop; callers
/// subtract two readings.
class CounterGroup
{
public:
    /// Opens the counters and picks the cheaper way to read them. The group stays unavailable when the
    /// kernel refuses (no PMU, perf_event_paranoid, seccomp, no free descriptors); single events the
    /// processor lacks are skipped.
    explicit CounterGroup(const CountingChoice& choice) noexcept;
    ~CounterGroup();

    CounterGroup(const CounterGroup&) = delete;
    CounterGroup& operator=(const CounterGroup&) = delete;

    /// Other threads may ask, for reports; only the owning thread reads the counters.
    CounterAccess access() const noexcept { return m_access.load(std::memory_order_relaxed); }

    /// Whether the counters also count kernel work. False when that was not chosen or was refused.
    bool counts_kernel() const noexcept { return m_counts_kernel; }

    /// The slots that really count; empty when the group is unavailable.
    SlotSet counted_slots() const noexcept { return m_counted_slots.load(std::memory_order_relaxed); }

    /// Sequence of the kernel's counter metadata page. A change flags an update; an equal sequence does
    /// not establish that execution was free of interrupts.
    std::uint32_t schedule_sequence() const noexcept
    {
        return m_leader_page != nullptr ? m_leader_page->lock : 0;
    }

    // Keep the calibrated access method for both snapshots. A failed RDPMC snapshot invalidates
    // the counters for that sample without entering the kernel between the snapshots.
    CounterRead read(CounterValues& values, std::uint64_t& time_gap) noexcept
    {
        const CounterAccess method = access();
        if (method == CounterAccess::unavailable)
            return CounterRead::unavailable;
        const bool valid = method == CounterAccess::user_space ? read_in_user_space(values, time_gap)
                                                               : read_with_system_call(values, time_gap);
        return valid ? CounterRead::valid : CounterRead::failed;
    }

    // Only for a group opened with cycles as its sole event in slot zero.
    bool read_cycles(std::uint64_t& cycles, std::uint64_t& gap) noexcept
    {
        CounterValues values;
        const bool ok = access() == CounterAccess::user_space ? read_page(m_leader_page, values[0], &gap)
                                                              : read_with_system_call(values, gap);
        if (ok)
            cycles = values[0];
        return ok;
    }

    /// For the child of a fork(): the inherited descriptors still count the parent's threads, and the state
    /// pages are not mapped in the child. Lets go of both without touching the pages.
    void abandon_after_fork() noexcept;

    /// Opens fresh counters for the calling thread, after abandon_after_fork().
    void reopen(const CountingChoice& choice) noexcept;

private:
    // The kernel rewrites this page whenever it reschedules the counter, so every access must be a fresh
    // load.
    using Page = const volatile perf_event_mmap_page;

    struct Counter
    {
        int descriptor = -1;
        Page* page = nullptr;
    };

    static bool read_page(Page* page, std::uint64_t& value, std::uint64_t* leader_gap) noexcept;
    bool read_in_user_space(CounterValues& values, std::uint64_t& time_gap) const noexcept;
    bool read_with_system_call(CounterValues& values, std::uint64_t& time_gap) noexcept;

    void open(const CountingChoice& choice) noexcept;
    void open_counters(const EventList& events, bool open_kernel_only = true) noexcept;
    bool can_read_in_user_space() const noexcept;
    bool user_space_reads_are_faster() noexcept;
    void give_up() noexcept;
    void close_counters() noexcept;
    void forget_counters() noexcept;

    std::array<Counter, kMaxHardwareEvents> m_counters;
    std::array<std::size_t, kMaxHardwareEvents> m_slots_in_group_order{};
    std::size_t m_opened_count = 0;
    int m_leader_descriptor = -1;
    Page* m_leader_page = nullptr;
    std::atomic<SlotSet> m_counted_slots{kNoSlots};
    bool m_counts_kernel = false;
    std::atomic<CounterAccess> m_access{CounterAccess::unavailable};
};

#if CYCLEMETER_X86_64

inline bool CounterGroup::read_page(Page* page, std::uint64_t& value, std::uint64_t* leader_gap) noexcept
{
    // The kernel may reschedule the counter while we read; its sequence number tells us to try again.
    std::uint32_t sequence = 0;
    do
    {
        sequence = page->lock;
        if ((sequence & 1U) != 0)
            return false;
        const std::uint32_t hardware_counter = page->index;
        const unsigned width = page->pmc_width;
        if (hardware_counter == 0 || page->cap_user_rdpmc == 0 || width == 0 || width > 64)
            return false;

        const unsigned unused_bits = 64U - width;
        // RDPMC can execute out of order. Give each counter a defined position in the snapshot.
        _mm_lfence();
        const std::uint64_t raw = static_cast<std::uint64_t>(__rdpmc(static_cast<int>(hardware_counter - 1)));
        const std::int64_t since_last_update = static_cast<std::int64_t>(raw << unused_bits) >> unused_bits;
        value = static_cast<std::uint64_t>(page->offset) + static_cast<std::uint64_t>(since_last_update);
        if (leader_gap != nullptr)
            *leader_gap = page->time_enabled - page->time_running;
    } while (page->lock != sequence);
    return true;
}

inline bool CounterGroup::read_in_user_space(CounterValues& values, std::uint64_t& time_gap) const noexcept
{
    // User-space access requires a mapped page for every opened slot. With a dense prefix
    // the first page leads the group and no secondary counter needs to read timing data.
    constexpr SlotSet one = bit_of(0);
    constexpr SlotSet two = one | bit_of(1);
    constexpr SlotSet four = two | bit_of(2) | bit_of(3);
    const auto slots = counted_slots();
    values = {};
    if (slots == one || slots == two || slots == four)
    {
        if (!read_page(m_leader_page, values[0], &time_gap))
            return false;
        if (slots == one)
            return true;
        if (!read_page(m_counters[1].page, values[1], nullptr))
            return false;
        return slots == two || (read_page(m_counters[2].page, values[2], nullptr) &&
                                read_page(m_counters[3].page, values[3], nullptr));
    }
    for (std::size_t index = 0; index < m_opened_count; ++index)
    {
        const auto slot = m_slots_in_group_order[index];
        if (!read_page(m_counters[slot].page, values[slot], index == 0 ? &time_gap : nullptr))
            return false;
    }
    return true;
}

#else

inline bool CounterGroup::read_page(Page*, std::uint64_t&, std::uint64_t*) noexcept { return false; }

inline bool CounterGroup::read_in_user_space(CounterValues&, std::uint64_t&) const noexcept { return false; }

#endif
}  // namespace cyclemeter::detail
